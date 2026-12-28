"""The scripts' text archive on the external disk: the internal disk keeps the live engine only.

**Why** (the owner's rule, 2026-10-15 and 2026-12-04). The internal disk (SSD) holds only what the
harvester writes all day. What is heavy and finished goes to the external disk (Expansion, a hard
disk), which is touched once a night, never all day: writing to a hard disk without a pause wore the
previous one out. On 2026-12-03, half of `oscr.db` (20.9 of 41.9 GB) was the text of the authors'
scripts (`file.text`), written once and read again only by the nightly export.

**How.** Every night (`oscr nightly`, step `archive`, before the export), the texts fetched more than
`MIN_AGE_DAYS` ago leave the database:

1. Each text is keyed by the SHA-256 of its UTF-8 bytes (`scriptstore.text_digest`), so a text kept
   by many repositories is stored once (`text_archive`, the table of what is already archived).
2. New texts are compressed (zstd, through pyarrow, already a dependency) into a SEGMENT: a small
   SQLite file `segments/NNNNN.db` of rows (sha256, zstd bytes, raw size). A segment is written in one
   night and **never changes once sealed**: its own SHA-256 is written beside it
   (`NNNNN.db.sha256`), and every copy of it (Hugging Face, another disk) is checked against that.
3. Every row of a segment is read back from the disk, decompressed and hashed **before** anything is
   removed from the database: a text whose read-back does not give its SHA-256 stays where it was.
4. Then, and only then, the row's text is set to NULL and `file.archived` says where it is:
   `"<segment>:<sha256>"`. A row the harvester replaced meanwhile (another `fetched_at`) is left alone.

**Reading.** Every reader of `file.text` asks `file_text(text, archived)`, an SQL function each
connection opened by `db.open_db` knows (`register`), and "has a copy" is `HELD`: a text in the row
or in the archive. A text in the archive is read from its sealed segment (read-only, `immutable`).
If the external disk is missing, reading an archived text raises `Unavailable`: the nightly stops on
it instead of publishing a site without the code (the preflight already checks the disk).

**Rebuilding.** The segments hold their keys, so `text_archive` can always be rebuilt from them
(`rebuild_index`); the database's `file.archived` names the segment, so a lost index costs nothing.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: A text leaves the database this many days after it was fetched: the harvester aligns a new paper
#: with its code within hours, so what it reads during the day stays on the internal disk.
MIN_AGE_DAYS = 7
#: Raw bytes per night by default (about 1.5 GB compressed): the first nights move the stock
#: (20.9 GB on 2026-12-03) in a few runs, each a short burst for the external disk.
NIGHT_BUDGET_BYTES = 8 * 2**30
#: A segment is sealed past this many compressed bytes, so that each file sent to Hugging Face
#: stays small enough to send again on a bad night.
SEGMENT_MAX_BYTES = 1 * 2**30
#: zstd level: 9 compresses source code about 3.3 times at tens of MB/s (19 is barely better and
#: ten times slower).
ZSTD_LEVEL = 9
#: Where the segments are made, on the internal disk, before they are sent whole (`send`).
OUTGOING = Path("data/archive-outgoing")
#: Rows moved per transaction of the database (short transactions: the harvester keeps writing).
BATCH = 500

#: "This row has a text", in the row or in the archive. With a table alias: `held("f")`.
HELD = "(text IS NOT NULL OR archived != '')"


def held(alias: str) -> str:
    return f"({alias}.text IS NOT NULL OR {alias}.archived != '')"


#: A non-empty text, in the row or in the archive (an empty text is never archived).
HELD_NONEMPTY = "((text IS NOT NULL AND text != '') OR archived != '')"


SCHEMA = """
CREATE TABLE IF NOT EXISTS blob (
    sha256 TEXT PRIMARY KEY,
    z      BLOB NOT NULL,
    size   INTEGER NOT NULL
) WITHOUT ROWID;
"""

_KEY = re.compile(r"^(\d+):([0-9a-f]{64})$")


class Unavailable(RuntimeError):
    """An archived text cannot be read: the external disk is missing, or a segment is damaged."""


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _codec():
    import pyarrow as pa
    return pa.Codec("zstd", compression_level=ZSTD_LEVEL)


def default_root(cfg: dict[str, str] | None = None, website: Path | None = None) -> Path | None:
    """Where the archive lives: `OSCR_TEXT_ARCHIVE` when set ("0" turns the archive off), otherwise
    `archive/texts` on the external disk when `website/public` points there (as `scriptlots`
    finds it); None when there is no external disk to write to."""
    chosen = (cfg or {}).get("OSCR_TEXT_ARCHIVE", "").strip()
    if chosen == "0":
        return None
    if chosen:
        return Path(chosen)
    public = (website or Path("website")) / "public"
    return public.resolve().parent.parent / "archive" / "texts" if public.is_symlink() else None


def segment_name(number: int) -> str:
    return f"{number:05d}.db"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(2**20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Reader:
    """Reads archived texts from sealed segments; a segment is opened once, read-only."""
    root: Path | None
    _open: dict[int, sqlite3.Connection] = field(default_factory=dict)

    def get(self, key: str) -> str:
        m = _KEY.match(key or "")
        if not m:
            raise Unavailable(f"not an archive key: {key!r}")
        number, sha = int(m.group(1)), m.group(2)
        if self.root is None:
            raise Unavailable("the text archive has no folder (OSCR_TEXT_ARCHIVE, or website/public on the external disk)")
        seg = self._open.get(number)
        if seg is None:
            path = self.root / "segments" / segment_name(number)
            if not path.exists() and (here := OUTGOING / "segments" / segment_name(number)).exists():
                path = here             # made here, not sent yet
            if not path.exists():
                raise Unavailable(f"archive segment missing: {path} (is the external disk connected?)")
            # immutable: a SEALED segment never changes, so no lock or journal is looked for. One a
            # stopped night left unsealed is read with the usual locks.
            sealed = (path.parent / (path.name + ".sha256")).exists()
            seg = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro{'&immutable=1' if sealed else ''}", uri=True,
                                  check_same_thread=False)
            self._open[number] = seg
        row = seg.execute("SELECT z, size FROM blob WHERE sha256 = ?", (sha,)).fetchone()
        if row is None:
            raise Unavailable(f"text {sha} is not in segment {number}")
        text = _codec().decompress(row[0], decompressed_size=row[1], asbytes=True).decode("utf-8")
        if digest(text) != sha:
            raise Unavailable(f"text {sha} read back from segment {number} does not match its SHA-256")
        return text

    def close(self) -> None:
        for seg in self._open.values():
            seg.close()
        self._open.clear()


_READERS: dict[str, Reader] = {}


def reader(root: Path | None) -> Reader:
    key = str(root)
    if key not in _READERS:
        _READERS[key] = Reader(root)
    return _READERS[key]


def register(con: sqlite3.Connection, root: Path | None = None) -> None:
    """Teach a connection `file_text(text, archived)`: the row's text, or the archived one."""
    found: list[Path | None] = [root] if root is not None else []

    def file_text(text: Any, archived: Any) -> Any:
        if text is not None or not archived:
            return text
        if not found:
            # Read once per connection, at the first archived text (most connections never need it).
            found.append(_root_from_settings())
        return reader(found[0]).get(archived)
    con.create_function("file_text", 2, file_text, deterministic=True)


def _root_from_settings() -> Path | None:
    try:
        from .cli import settings
        cfg = settings()
    except Exception:  # noqa: BLE001, no settings: the default place
        cfg = {}
    return default_root(cfg)


def ensure_schema(con: sqlite3.Connection) -> None:
    """`file.archived` (where a text is, empty while it is in the row) and the archive's index."""
    if "archived" not in {r[1] for r in con.execute("PRAGMA table_info(file)")}:
        con.execute("ALTER TABLE file ADD COLUMN archived TEXT NOT NULL DEFAULT ''")
    con.execute("CREATE TABLE IF NOT EXISTS text_archive (sha256 TEXT PRIMARY KEY, segment INTEGER NOT NULL, "
                "size INTEGER NOT NULL, stored_at REAL NOT NULL) WITHOUT ROWID")


@dataclass
class Tally:
    rows: int = 0            # file rows whose text left the database
    new_texts: int = 0       # texts written to a segment (the others were already archived)
    raw_bytes: int = 0
    stored_bytes: int = 0
    segments: list[str] = field(default_factory=list)
    refused: int = 0         # read back wrong: left in the database

    def __str__(self) -> str:
        return (f"text archive: {self.rows} rows moved out of the database ({self.new_texts} new texts, "
                f"{self.raw_bytes / 1e9:.2f} GB of text, {self.stored_bytes / 1e9:.2f} GB on disk), "
                f"segments {', '.join(self.segments) or 'none'}"
                + (f", {self.refused} refused at read-back" if self.refused else ""))


class Writer:
    """Fills the open segment; `seal` writes its checksum file and closes it for good."""

    def __init__(self, root: Path, con: sqlite3.Connection, after: int = 0):
        self.root = root
        (root / "segments").mkdir(parents=True, exist_ok=True)
        sealed = [int(p.name[:5]) for p in (root / "segments").glob("[0-9]" * 5 + ".db.sha256")]
        started = [int(p.name[:5]) for p in (root / "segments").glob("[0-9]" * 5 + ".db")]
        # A segment begun and not sealed (a night stopped) is reused: its rows are checked again.
        unsealed = sorted(set(started) - set(sealed))
        self.number = unsealed[0] if unsealed else max([after, *sealed, *started]) + 1
        self.path = root / "segments" / segment_name(self.number)
        self.seg = sqlite3.connect(self.path)
        self.seg.execute("PRAGMA journal_mode = DELETE")
        self.seg.execute("PRAGMA synchronous = FULL")
        self.seg.executescript(SCHEMA)
        self.codec = _codec()
        self.con = con
        self.rows = self.seg.execute("SELECT COUNT(*) FROM blob").fetchone()[0]

    def bytes(self) -> int:
        return self.path.stat().st_size

    def put(self, items: list[tuple[str, str]]) -> list[tuple[str, int, int]]:
        """Write (sha256, text) pairs, commit, read them back; returns (sha256, raw, stored) of those
        whose read-back gave the same SHA-256."""
        rows = []
        for sha, text in items:
            raw = text.encode("utf-8")
            rows.append((sha, self.codec.compress(raw, asbytes=True), len(raw)))
        self.seg.executemany("INSERT OR IGNORE INTO blob (sha256, z, size) VALUES (?, ?, ?)", rows)
        # The commit syncs the file (rollback journal, synchronous FULL): what is read back is on disk.
        self.seg.commit()
        self.rows += len(rows)
        ok = []
        check = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            for sha, _, size in rows:
                got = check.execute("SELECT z, size FROM blob WHERE sha256 = ?", (sha,)).fetchone()
                if got is None:
                    continue
                text = self.codec.decompress(got[0], decompressed_size=got[1], asbytes=True)
                if hashlib.sha256(text).hexdigest() == sha:
                    ok.append((sha, size, len(got[0])))
        finally:
            check.close()
        return ok

    def close_empty(self) -> None:
        """A segment that received nothing is removed (no empty files to send or check)."""
        self.seg.close()
        self.path.unlink(missing_ok=True)

    def seal(self) -> str:
        self.seg.execute("VACUUM")
        self.seg.close()
        sha = file_sha256(self.path)
        (self.path.parent / (self.path.name + ".sha256")).write_text(f"{sha}  {self.path.name}\n")
        return self.path.name


def candidates(con: sqlite3.Connection, now: float, min_age_days: float) -> Iterable[list[tuple[str, str, float]]]:
    """The rows whose text may leave (a text, fetched long enough ago), a batch at a time, in key
    order: millions of rows are never held in memory at once."""
    last = ("", "")
    while True:
        batch = [(r[0], r[1], r[2]) for r in con.execute(
            "SELECT repo, path, fetched_at FROM file WHERE (repo, path) > (?, ?) AND text IS NOT NULL AND text != '' "
            "AND archived = '' AND fetched_at IS NOT NULL AND fetched_at < ? ORDER BY repo, path LIMIT ?",
            (*last, now - min_age_days * 86400, BATCH))]
        if not batch:
            return
        last = batch[-1][:2]
        if (leaving := [b for b in batch if not stays(b[1])]):
            yield leaving


_LICENSE_FILE = re.compile(r"(licen[cs]e|copying|unlicense)", re.I)


def stays(path: str) -> bool:
    """A license file near the root stays in the database: every night's export reads each repository's
    (`scriptstore.verified_license`), and they weigh little."""
    return path.count("/") <= 1 and _LICENSE_FILE.search(path.rsplit("/", 1)[-1]) is not None


def last_segment(con: sqlite3.Connection, root: Path) -> int:
    """The last segment number used, in the index or on the external disk."""
    ensure_schema(con)
    used = con.execute("SELECT COALESCE(MAX(segment), 0) FROM text_archive").fetchone()[0]
    return max([used, *(int(p.name[:5]) for p in (root / "segments").glob("[0-9]" * 5 + ".db"))])


def send(outgoing: Path, root: Path) -> int:
    """The sealed segments made in `outgoing` (the internal disk), each sent to the archive in one piece,
    checked there against its SHA-256, and only then removed from here. A hard disk writes one long file
    in seconds, the same rows one by one in an hour."""
    target = root / "segments"
    sent = 0
    for check in sorted((outgoing / "segments").glob("*.db.sha256")):
        target.mkdir(parents=True, exist_ok=True)
        segment = check.with_suffix("")
        want = check.read_text().split()[0]
        there = target / segment.name
        if there.exists() and file_sha256(there) != want:
            raise OSError(f"{there} is another segment of the same number")
        if not there.exists():
            tmp = target / (segment.name + ".sending")
            with segment.open("rb") as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst, 8 * 2**20)
                dst.flush()
                os.fsync(dst.fileno())
            if file_sha256(tmp) != want:
                tmp.unlink()
                raise OSError(f"{segment.name} read back from the external disk differs from what was sent")
            os.replace(tmp, there)
        shutil.copy2(check, target / check.name)
        segment.unlink()
        check.unlink()
        sent += 1
    return sent


def archive(con: sqlite3.Connection, root: Path, *, outgoing: Path | None = None, **options: Any) -> Tally:
    """`run`, its segments made on the internal disk, then sent whole to `root` on the external one."""
    outgoing = OUTGOING if outgoing is None else outgoing
    if not root.parent.parent.is_dir():
        # Never made: under an unplugged disk's name, the folder would fill the internal one.
        raise OSError(f"{root.parent.parent} is not there (the external disk unplugged?)")
    send(outgoing, root)                # those a stopped night left
    try:
        return run(con, outgoing, after=last_segment(con, root), **options)
    finally:
        send(outgoing, root)


def warm(root: Path | None = None) -> int:
    """Read every segment from end to end, so that the texts then asked for one by one come from memory.
    The bytes read; nothing when there is no archive."""
    root = _root_from_settings() if root is None else root
    n = 0
    for path in sorted((root / "segments").glob("*.db")) if root is not None else []:
        with path.open("rb") as f:
            while chunk := f.read(8 * 2**20):
                n += len(chunk)
    return n


def _chain(first, rest):
    yield first
    yield from rest


def run(con: sqlite3.Connection, root: Path, *, budget_bytes: int = NIGHT_BUDGET_BYTES,
        min_age_days: float = MIN_AGE_DAYS, now: float | None = None,
        deadline: float | None = None, after: int = 0,
        report: Callable[[str], None] = lambda m: None) -> Tally:
    """Move old texts out of the database into the archive, within a budget of raw bytes. `after`: the
    last segment number already used elsewhere (segments made in one folder, then moved to another)."""
    ensure_schema(con)
    now = time.time() if now is None else now
    tally = Tally()
    batches = candidates(con, now, min_age_days)
    first = next(batches, None)
    if first is None:
        return tally
    writer = Writer(root, con, after)
    try:
        for chunk in _chain(first, batches):
            if tally.raw_bytes >= budget_bytes or (deadline is not None and time.time() > deadline):
                break
            rows = []
            for repo, path, fetched in chunk:
                r = con.execute("SELECT text FROM file WHERE repo = ? AND path = ? AND fetched_at = ? AND text IS NOT NULL",
                                (repo, path, fetched)).fetchone()
                if r is not None:
                    rows.append((repo, path, fetched, r[0], digest(r[0])))
            known = {}
            for _, _, _, _, sha in rows:
                if sha not in known:
                    seen = con.execute("SELECT segment FROM text_archive WHERE sha256 = ?", (sha,)).fetchone()
                    if seen is not None:
                        known[sha] = seen[0]
            new = {sha: text for _, _, _, text, sha in rows if sha not in known}
            stored = writer.put(list(new.items())) if new else []
            for sha, size, z in stored:
                known[sha] = writer.number
                tally.new_texts += 1
                tally.raw_bytes += size
                tally.stored_bytes += z
            tally.refused += len(new) - len(stored)
            # The archive's index first, then the rows: a row is never emptied for a text not indexed.
            con.executemany("INSERT OR IGNORE INTO text_archive (sha256, segment, size, stored_at) VALUES (?, ?, ?, ?)",
                            [(sha, writer.number, size, now) for sha, size, _ in stored])
            moved = con.executemany(
                "UPDATE file SET text = NULL, archived = ? WHERE repo = ? AND path = ? AND fetched_at = ? "
                "AND text IS NOT NULL",
                [(f"{known[sha]}:{sha}", repo, path, fetched) for repo, path, fetched, _, sha in rows if sha in known])
            con.commit()
            tally.rows += moved.rowcount
            if writer.bytes() >= SEGMENT_MAX_BYTES:
                tally.segments.append(writer.seal())
                report(f"text archive: segment {tally.segments[-1]} sealed")
                writer = Writer(root, con, after)
    finally:
        # Sealed even when the night stops on an error: its rows were checked, rows were emptied.
        if writer.rows:
            tally.segments.append(writer.seal())
        else:
            writer.close_empty()
    return tally


def verify(root: Path) -> list[str]:
    """Every sealed segment against its checksum file; returns the problems (none: an empty list)."""
    problems = []
    for check in sorted((root / "segments").glob("*.db.sha256")):
        seg = check.with_suffix("")
        want = check.read_text().split()[0]
        if not seg.exists():
            problems.append(f"{seg.name}: missing")
        elif file_sha256(seg) != want:
            problems.append(f"{seg.name}: its SHA-256 differs from {check.name}")
    return problems


def rebuild_index(con: sqlite3.Connection, root: Path) -> int:
    """Fill `text_archive` again from the sealed segments' own keys."""
    ensure_schema(con)
    n = 0
    for check in sorted((root / "segments").glob("*.db.sha256")):
        seg_path = check.with_suffix("")
        number = int(seg_path.name[:5])
        seg = sqlite3.connect(f"{seg_path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            rows = [(sha, number, size, time.time()) for sha, size in seg.execute("SELECT sha256, size FROM blob")]
        finally:
            seg.close()
        n += con.executemany("INSERT OR IGNORE INTO text_archive (sha256, segment, size, stored_at) "
                             "VALUES (?, ?, ?, ?)", rows).rowcount
    con.commit()
    return n


def status(con: sqlite3.Connection, root: Path) -> str:
    """Where the texts are: in the database, in the archive, and what the archive weighs."""
    ensure_schema(con)
    in_db, in_db_bytes = con.execute("SELECT COUNT(*), COALESCE(SUM(length(CAST(text AS BLOB))), 0) FROM file "
                                     "WHERE text IS NOT NULL").fetchone()
    archived = con.execute("SELECT COUNT(*) FROM file WHERE archived != ''").fetchone()[0]
    texts, raw = con.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM text_archive").fetchone()
    segments = sorted((root / "segments").glob("*.db")) if (root / "segments").exists() else []
    on_disk = sum(p.stat().st_size for p in segments)
    sealed = sum(1 for p in segments if (p.parent / (p.name + ".sha256")).exists())
    return (f"in the database: {in_db} texts ({in_db_bytes / 1e9:.2f} GB); archived: {archived} rows, "
            f"{texts} unique texts ({raw / 1e9:.2f} GB of text, {on_disk / 1e9:.2f} GB on disk, "
            f"{len(segments)} segments, {sealed} sealed) in {root}")


def release(con: sqlite3.Connection) -> int:
    """Give the pages the archived texts left back to the disk: the database file shrinks by them when
    it was made with `auto_vacuum = INCREMENTAL` (set once, when the database was compacted); otherwise SQLite
    keeps them for its own later writes and nothing happens. The bytes given back."""
    if con.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
        return 0
    page = con.execute("PRAGMA page_size").fetchone()[0]
    free = con.execute("PRAGMA freelist_count").fetchone()[0]
    # executescript steps the pragma to its end: execute() frees one page a step (one page in all).
    con.executescript("PRAGMA incremental_vacuum;")
    return (free - con.execute("PRAGMA freelist_count").fetchone()[0]) * page

