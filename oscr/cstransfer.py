"""The AI harvester's nightly transfer: it works on the internal disk, and sends what is heavy to the
external one once a night.

**Why** (the owner's rule, 2026-12-27). The AI harvester works all the time. Its database, cache and
clones were on the external disk (Expansion, a hard disk), which then never rested. Now they are on the
internal disk (`OSCR_CS_HOME`, the main checkout's data/cs), and the external disk (`OSCR_CS_HEAVY`) is
written once a night, while the site's nightly publication works it too and the AI harvester waits anyway
(`arxivharvest.critical_moment`).

**What the transfer does**, in this order:

1. every script's text leaves the database for a sealed segment (oscr/textarchive.py), each one read back
   and checked before it is removed; the segment is made on the internal disk (`outgoing/`), then sent in
   one piece to `archive/texts/segments/NNNNN.db`, checked there against its SHA-256, and only then
   removed from here: a hard disk writes one long file in seconds, and the same rows one by one in an
   hour; the database's file gives the room back to the internal disk;
2. the cache's answers older than `coldcache.KEEP_DAYS` go to `cache/`;
3. the papers whose code was archived before they were aligned are aligned, while that disk is awake;
4. a checked copy of the database goes to `backup/` (oscr/backup.py, the two latest are kept).

**When.** At the first critical moment of the nightly more than `DUE_S` after the last transfer. If no
publication ran for `OVERDUE_S`, it is done anyway: the internal disk must not fill. Under `FLOOR_BYTES`
of free space the harvester waits instead of harvesting. The external disk unplugged costs nothing but
the transfer: the harvest goes on, and the texts leave the next night.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from . import backup, coldcache, db, harvest, textarchive
from .net import Client

DEFAULT_HEAVY = "/Volumes/Expansion/OSCR-heavy/cs"
#: When the last transfer was finished (table `meta`).
META_KEY = "cs_transfer_at"
#: Once a night: the publication starts at 04:17 and may be resumed in the day.
DUE_S = 18 * 3600.0
OVERDUE_S = 48 * 3600.0
#: After a transfer that failed, the next try waits this long.
RETRY_S = 3600.0
#: The internal disk's free space under which nothing more is harvested.
FLOOR_BYTES = 20 * 10**9
#: Raw text moved in one night at most, and how long each part may last.
BUDGET_BYTES = 40 * 2**30
WORK_S = 3600.0
ALIGN_S = 1800.0


def heavy_folder(cfg: dict[str, str] | None = None) -> Path:
    """Where the transfer writes: `OSCR_CS_HEAVY` (the task's environment, then the settings)."""
    return Path(os.environ.get("OSCR_CS_HEAVY", "") or (cfg or {}).get("OSCR_CS_HEAVY", "") or DEFAULT_HEAVY)


def texts_root(heavy: Path) -> Path:
    return heavy / "archive" / "texts"


class Transfer:
    def __init__(self, con: sqlite3.Connection, client: Client, live: Path, cache: Path, heavy: Path, *,
                 report: Callable[[str], None] = print, now: Callable[[], float] = time.time,
                 free: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free) -> None:
        self.con, self.client, self.live, self.cache, self.heavy = con, client, live, cache, heavy
        self.report, self.now, self.free = report, now, free
        self.outgoing = live / "outgoing"
        self._tried_at = float("-inf")
        # The texts this database archived are read from its own segments, never the main database's.
        textarchive.register(con, texts_root(heavy))

    def age(self) -> float:
        """Seconds since the last transfer; infinite when there was none."""
        row = self.con.execute("SELECT value FROM meta WHERE name = ?", (META_KEY,)).fetchone()
        return self.now() - float(row[0]) if row else float("inf")

    def night(self) -> bool:
        """At a critical moment of the nightly: the transfer, once a night."""
        return self.age() >= DUE_S and self._try()

    def day(self) -> bool:
        """Between the nightly's critical moments: whether the harvest may go on."""
        row = self.con.execute("SELECT value FROM meta WHERE name = ?", (META_KEY,)).fetchone()
        if row is not None and self.age() >= OVERDUE_S:
            self.report("no publication for two days: the transfer to the external disk is done now")
            self._try()
        if (left := self.free(self.live)) < FLOOR_BYTES:
            self.report(f"{left / 1e9:.0f} GB free on the internal disk, under {FLOOR_BYTES / 1e9:.0f}: "
                        "the AI harvester waits for the next transfer")
            return self._try() and self.free(self.live) >= FLOOR_BYTES
        return True

    def _try(self) -> bool:
        if self.now() - self._tried_at < RETRY_S:
            return False
        self._tried_at = self.now()
        try:
            self.run()
            return True
        except (sqlite3.Error, OSError, textarchive.Unavailable) as e:
            self.con.rollback()
            self.report(f"transfer to the external disk: failed ({e}), nothing lost, tried again later")
            return False

    def send_segments(self) -> int:
        """The sealed segments made here, each sent whole, checked on the external disk, then removed."""
        target = texts_root(self.heavy) / "segments"
        target.mkdir(parents=True, exist_ok=True)
        sent = 0
        for check in sorted((self.outgoing / "segments").glob("*.db.sha256")):
            segment = check.with_suffix("")
            want = check.read_text().split()[0]
            if (there := target / segment.name).exists() and textarchive.file_sha256(there) != want:
                raise OSError(f"{there} is another segment of the same number")
            if not there.exists():
                tmp = target / (segment.name + ".sending")
                with segment.open("rb") as src, tmp.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 8 * 2**20)
                    dst.flush()
                    os.fsync(dst.fileno())
                if textarchive.file_sha256(tmp) != want:
                    tmp.unlink()
                    raise OSError(f"{segment.name} read back from the external disk differs from what was sent")
                os.replace(tmp, there)
            shutil.copy2(check, target / check.name)
            segment.unlink()
            check.unlink()
            sent += 1
        return sent

    def run(self) -> None:
        if not self.heavy.is_dir():
            raise FileNotFoundError(f"{self.heavy} is not there (the external disk is not mounted?)")
        started = time.time()
        self.send_segments()  # those a stopped night left
        textarchive.ensure_schema(self.con)
        last = self.con.execute("SELECT COALESCE(MAX(segment), 0) FROM text_archive").fetchone()[0]
        last = max([last, *(int(p.name[:5]) for p in (texts_root(self.heavy) / "segments").glob("[0-9]" * 5 + ".db"))])
        tally = textarchive.run(self.con, self.outgoing, budget_bytes=BUDGET_BYTES, min_age_days=0, after=last,
                                deadline=started + WORK_S, report=self.report)
        self.report(str(tally))
        self.send_segments()
        if given := textarchive.release(self.con):
            self.report(f"{given / 1e9:.2f} GB given back to the internal disk")
        self.report(str(coldcache.move_old(self.cache, self.heavy / "cache", deadline=time.time() + WORK_S)))
        aligned = harvest.align_pending(self.con, self.client, deadline=time.time() + ALIGN_S,
                                        report=lambda _: None, archived=True)
        self.con.commit()
        # Dated before the copy, so that the copy knows it too.
        self.con.execute("INSERT OR REPLACE INTO meta (name, value) VALUES (?, ?)", (META_KEY, repr(self.now())))
        self.con.commit()
        backup.snapshot(self.con, self.heavy / "backup", report=self.report)
        db.log_event(self.con, "cs_transfer", rows=tally.rows, texts=tally.new_texts, stored=tally.stored_bytes,
                     refused=tally.refused, aligned=aligned)
        self.con.commit()
        self.report(f"transfer to the external disk done in {(time.time() - started) / 60:.0f} min "
                    f"({aligned} papers aligned with archived code)")
