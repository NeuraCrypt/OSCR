"""The AI and computer science papers join the site (phase 8 of the second harvester, decided by the
owner on 2026-12-27, who wanted to see their categories and papers on the site).

The AI harvester (`oscr arxiv run`, docs/AI_HARVESTER.md) keeps its own database
(`OSCR_CS_HOME`/oscr_cs.db) and never opens the neuroscience one. Every night, just before the export,
this module copies its papers into the main database, so that the whole publication (the catalogue, the
pages, the lists, the categories, the search, the API) handles them as it handles the others, unchanged.

What is copied, and what is not:

- **The paper's record**: the article and every table keyed by it (links, scripts, statements, matches,
  authors, references, topics, datasets, categories, OpenAlex's record). Its arXiv categories are its
  `paper_category` rows of the facet `arxiv_area` (written by the AI harvester, `oscr/aipaper.py` on its
  branch), shown on the site as the facet "arXiv category".
- **The repositories**, into the main database. **Their files' facts** (path, language, size, lines,
  digest) go to a database of their own on the external disk (`files_database`, about 260 MB for the
  first 6,139 papers), never into the main one on the internal disk (the owner's rule of 2026-11-07:
  only the external disk grows); the export reads them through `files_attached`. Never the files'
  TEXT: 4.8 GB for the first 6,139 papers, about 0.5 GB a day. The site shows those files from where
  their authors published them, at the pinned commit, checked against their SHA-256 (the reader's
  existing fallback, `catalog.script_lots`, `src/lib/source.ts`). They never leave as a copy.
- **Never**: the contact details (`contact`, `contact_suppressed`), the AI harvester's own tables
  (`arxiv_record`, `ai_venue`, `ai_fact`, `pwc_link`, `text_archive`, `cursor`, `log`), the scripts'
  texts.

A paper already in the main database (the same id, or a neuroscience paper whose preprint is this arXiv
paper) is left as the main database has it: the neuroscience record wins. Each copied paper gets an
`on_topic` row of the method `owner`, so the neuroscience classifier (`enrich.enrich_article`) never
takes it off the site: the owner put the AI papers in scope.

The AI database is opened read only; the AI harvester keeps writing to it meanwhile (WAL).
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

#: Where the AI harvester keeps its database by default (tools/org.oscr.cs-harvester.plist): on the
#: internal disk, in the main checkout's data folder, since the external one is written once a night.
DEFAULT_HOME = "data/cs"
#: Its folder on the external disk, where its nightly transfer goes (`OSCR_CS_HEAVY`).
DEFAULT_HEAVY = "/Volumes/Expansion/OSCR-heavy/cs"

#: The facet of the arXiv categories (`aipaper.FACET` on the AI harvester's branch).
FACET = "arxiv_area"

#: The source the AI harvester writes in `article.source`.
SOURCE = "arxiv"

#: The tables keyed by a paper, copied whole for each paper copied (its rows replaced).
ARTICLE_TABLES: tuple[str, ...] = (
    "link", "script", "statement", "alignment", "paper_author", "paper_reference", "paper_topic",
    "paper_dataset", "paper_category", "paper_subject", "paper_rrid", "paper_work", "funder",
    "grant_award", "openalex_record", "integrity_notice", "field_provenance",
)

#: The tables of shared things, keyed by their own id: a row the main database lacks is added, a row it
#: has is left alone (the neuroscience harvester's is the reference).
SHARED_TABLES: tuple[str, ...] = ("author", "institution", "journal", "topic", "tool", "dataset")

#: Never copied (CLAUDE.md: the contacts stay where they are collected; the rest is the AI harvester's).
NEVER: frozenset[str] = frozenset({
    "contact", "contact_suppressed", "arxiv_record", "ai_venue", "ai_fact", "pwc_link", "text_archive",
    "cursor", "log", "meta", "version", "link_edit", "validation", "card_doi", "epmc_record", "withheld",
})

#: The reasons written on the `on_topic` row that keeps a copied paper on the site.
IN_SCOPE_REASON = '["AI and computer science paper from arXiv, in scope by the owner\'s decision of 2026-12-27"]'

#: The main database's meta key: when the last import began (the AI database's clock).
META_KEY = "ai_import_at"
#: The files' facts database's name, next to the AI database (`files_database`).
FILES_NAME = "site_files.db"

#: A paper changed in the AI database this long before the last import is copied again (clock drift,
#: a pass still writing when the last import read).
OVERLAP_S = 86400.0

#: Rows written between two commits: the neuroscience harvester writes to the same database meanwhile.
BATCH = 200


#: arXiv's category names (https://arxiv.org/category_taxonomy, read 2026-12-13), the same table as the
#: AI harvester's `aipaper.AREAS` on its branch: the site names a category by them.
AREAS: dict[str, str] = {
    "cs.AI": "Artificial Intelligence", "cs.AR": "Hardware Architecture",
    "cs.CC": "Computational Complexity", "cs.CE": "Computational Engineering, Finance, and Science",
    "cs.CG": "Computational Geometry", "cs.CL": "Computation and Language",
    "cs.CR": "Cryptography and Security", "cs.CV": "Computer Vision and Pattern Recognition",
    "cs.CY": "Computers and Society", "cs.DB": "Databases",
    "cs.DC": "Distributed, Parallel, and Cluster Computing", "cs.DL": "Digital Libraries",
    "cs.DM": "Discrete Mathematics", "cs.DS": "Data Structures and Algorithms",
    "cs.ET": "Emerging Technologies", "cs.FL": "Formal Languages and Automata Theory",
    "cs.GL": "General Literature", "cs.GR": "Graphics", "cs.GT": "Computer Science and Game Theory",
    "cs.HC": "Human-Computer Interaction", "cs.IR": "Information Retrieval", "cs.IT": "Information Theory",
    "cs.LG": "Machine Learning", "cs.LO": "Logic in Computer Science", "cs.MA": "Multiagent Systems",
    "cs.MM": "Multimedia", "cs.MS": "Mathematical Software", "cs.NA": "Numerical Analysis",
    "cs.NE": "Neural and Evolutionary Computing", "cs.NI": "Networking and Internet Architecture",
    "cs.OH": "Other Computer Science", "cs.OS": "Operating Systems", "cs.PF": "Performance",
    "cs.PL": "Programming Languages", "cs.RO": "Robotics", "cs.SC": "Symbolic Computation",
    "cs.SD": "Sound", "cs.SE": "Software Engineering", "cs.SI": "Social and Information Networks",
    "cs.SY": "Systems and Control",
    "stat.ML": "Machine Learning (Statistics)", "stat.ME": "Methodology", "stat.CO": "Computation",
    "eess.AS": "Audio and Speech Processing", "eess.IV": "Image and Video Processing",
    "eess.SP": "Signal Processing", "eess.SY": "Systems and Control (EESS)",
    "q-bio.NC": "Neurons and Cognition", "math.OC": "Optimization and Control",
}


def area_name(category: str) -> str:
    """A category's name on the site: "Machine Learning (cs.LG)"; the code alone when arXiv's table here
    lacks it."""
    name = AREAS.get(category, "")
    return f"{name} ({category})" if name else category


def database(cfg: dict[str, str]) -> Path:
    """The AI harvester's database, from the settings (`OSCR_CS_HOME`)."""
    return Path(cfg.get("OSCR_CS_HOME") or DEFAULT_HOME) / "oscr_cs.db"


def files_database(cfg: dict[str, str]) -> Path:
    """Where the AI papers' files' facts are kept: on the external disk, in the AI harvester's folder there
    (`OSCR_AI_FILES` to put it elsewhere). Never in the main database, on the internal disk, which must
    not grow with them (the owner's rule of 2026-11-07: only the external disk grows)."""
    return Path(cfg.get("OSCR_AI_FILES") or Path(cfg.get("OSCR_CS_HEAVY") or DEFAULT_HEAVY) / FILES_NAME)


def open_files(con: sqlite3.Connection, path: Path) -> tuple[sqlite3.Connection, bool]:
    """The files' facts database, its `file` table made like the main database's. Returns it, and True
    when its table was (re)made: empty, it needs every paper's files again."""
    fcon = sqlite3.connect(path, timeout=30)
    fcon.execute("PRAGMA journal_mode = WAL")
    fcon.execute("PRAGMA synchronous = NORMAL")
    made = False
    if _columns(fcon, "file") != _columns(con, "file"):
        made = True
        fcon.execute("DROP TABLE IF EXISTS file")
        for (sql,) in con.execute("SELECT sql FROM sqlite_master WHERE tbl_name = 'file' AND sql IS NOT NULL "
                                  "ORDER BY type = 'index'"):
            fcon.execute(sql)
        fcon.commit()
    return fcon, made


@contextmanager
def files_attached(con: sqlite3.Connection, path: Path, report: Callable[[str], None] = print) -> Iterator[bool]:
    """While inside, `file` in `con` is the main database's files and the AI papers' files' facts
    together (a temporary view over both), so the export reads them as one table; nothing is copied.
    Read only: a write to `file` inside fails. Yields False, and changes nothing, when the facts are not
    there (the external disk unplugged)."""
    if not path.exists():
        report(f"AI papers: {path} is not there (the external disk unplugged?): their files are not listed")
        yield False
        return
    con.commit()
    con.execute("ATTACH DATABASE ? AS ai_files", (str(path),))
    try:
        cols = _columns(con, "file")
        theirs = {r[1] for r in con.execute("PRAGMA ai_files.table_info(file)")}
        picked = ", ".join(_q(c) if c in theirs else f"{chr(39) * 2 if c == 'archived' else 'NULL'} AS {_q(c)}" for c in cols)
        names = ", ".join(map(_q, cols))
        con.execute(f"CREATE TEMP VIEW file AS SELECT {names} FROM main.file "
                    f"UNION ALL SELECT {picked} FROM ai_files.file")
        try:
            yield True
        finally:
            con.commit()
            con.execute("DROP VIEW IF EXISTS temp.file")
    finally:
        con.commit()
        con.execute("DETACH DATABASE ai_files")


def _columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in con.execute(f"PRAGMA table_info({_q(table)})")]


def _tables(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class _Copy:
    """The databases: `src`, the AI one (read only), `con`, the main one, `fcon`, the files' facts."""

    def __init__(self, con: sqlite3.Connection, src: sqlite3.Connection, fcon: sqlite3.Connection) -> None:
        self.con, self.src, self.fcon = con, src, fcon
        self.mine, self.theirs = _tables(con), _tables(src)
        self._common: dict[str, list[str]] = {}
        #: The writes of the batch being gathered (`later`, `put`), run by `flush`.
        self.ops: list[Callable[[], Any]] = []

    def common(self, table: str) -> list[str]:
        """The columns both databases have for `table`, in the main database's order."""
        if table not in self._common:
            theirs = set(_columns(self.src, table))
            self._common[table] = [c for c in _columns(self.con, table) if c in theirs]
        return self._common[table]

    def both(self, table: str) -> bool:
        return table in self.mine and table in self.theirs

    def rows(self, table: str, cols: list[str], where: str, args: list[str]) -> list[tuple]:
        return [tuple(r) for r in self.src.execute(
            f"SELECT {', '.join(map(_q, cols))} FROM {_q(table)} WHERE {where}", args)]

    def put(self, table: str, where: str, args: list[str], *, how: str = "INSERT OR IGNORE",
            skip: tuple[str, ...] = (), upsert: dict[str, str] | None = None,
            fix: Callable[[dict[str, Any]], None] | None = None, into: sqlite3.Connection | None = None) -> int:
        """Copy the AI database's rows of `table` matching `where`. `upsert`: added, or updated in place
        (never deleted and inserted again, which would cascade to the main database's own rows, such as a
        person's correction); its values are column -> SQL deciding the new value (default: theirs)."""
        cols = [c for c in self.common(table) if c not in skip]
        rows = self.rows(table, cols, where, args)
        if not rows:
            return 0
        if fix is not None:
            fixed = []
            for r in rows:
                d = dict(zip(cols, r, strict=True))
                fix(d)
                fixed.append(tuple(d[c] for c in cols))
            rows = fixed
        names, marks = ", ".join(map(_q, cols)), ", ".join("?" * len(cols))
        if upsert is not None:
            sets = ", ".join(f"{_q(c)} = {upsert.get(c, 'excluded.' + _q(c))}" for c in cols)
            sql = f"INSERT INTO {_q(table)} ({names}) VALUES ({marks}) ON CONFLICT DO UPDATE SET {sets}"
        else:
            sql = f"{how} INTO {_q(table)} ({names}) VALUES ({marks})"
        target = into or self.con
        self.ops.append(lambda: target.executemany(sql, rows))
        return len(rows)

    def later(self, sql: str, args: Iterable[Any] = (), many: bool = False, into: sqlite3.Connection | None = None) -> None:
        """A write, kept for `flush`."""
        args = list(args)
        target = into or self.con
        self.ops.append(lambda: target.executemany(sql, args) if many else target.execute(sql, args))

    def flush(self) -> None:
        """The writes gathered, in one short transaction: every read of the AI database happened
        before it, so the neuroscience harvester, writing to the same database, never waits long."""
        ops, self.ops = self.ops, []
        try:
            for op in ops:
                op()
            # The facts first: a paper whose files' facts are there before it is harmless (and the next
            # import copies it again, its watermark not moved).
            self.fcon.commit()
            self.con.commit()
        except BaseException:
            self.fcon.rollback()
            self.con.rollback()
            raise


def import_papers(con: sqlite3.Connection, ai_db: Path, *, files: Path | None = None, everything: bool = False,
                  report: Callable[[str], None] = print, now: float | None = None) -> dict[str, int]:
    """Copy the AI harvester's papers into `con` (the main database), their files' facts into `files`
    (default: next to `ai_db`). Only the papers changed since the last import (and
    those the main database lacks), unless `everything`. Returns the counts."""
    counts = {"papers": 0, "skipped_known": 0, "repositories": 0, "files": 0, "shared": 0}
    if not ai_db.exists():
        report(f"AI papers: {ai_db} is not there: nothing copied tonight")
        return counts
    files = files or ai_db.parent / FILES_NAME
    if not files.parent.is_dir():
        # Never made: under an unplugged disk's name, the folder would fill the internal one.
        report(f"AI papers: {files.parent} is not there (the external disk unplugged?): nothing copied tonight")
        return counts
    started = time.time() if now is None else now
    uri = "file:" + quote(str(ai_db)) + "?mode=ro"
    src = sqlite3.connect(uri, uri=True, timeout=30)
    fcon, made = open_files(con, files)
    try:
        con.commit()
        _import(_Copy(con, src, fcon), everything or made, counts, report)
        con.execute("INSERT OR REPLACE INTO meta (name, value) VALUES (?, ?)", (META_KEY, repr(started)))
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        src.close()
        fcon.close()
    report("AI papers: {papers} copied ({repositories} repositories, {files} files' facts, {shared} shared "
           "rows); {skipped_known} already known as neuroscience papers".format(**counts))
    return counts


def _import(cp: _Copy, everything: bool, counts: dict[str, int], report: Callable[[str], None]) -> None:
    con, src = cp.con, cp.src
    if "article" not in cp.theirs:
        report("AI papers: the AI database has no papers yet")
        return
    row = con.execute("SELECT value FROM meta WHERE name = ?", (META_KEY,)).fetchone()
    since = 0.0 if everything or row is None else float(row[0]) - OVERLAP_S
    # The neuroscience papers win: the same id, or the one whose preprint is this arXiv paper.
    known_preprints = {r[0].lower() for r in con.execute(
        "SELECT preprint_id FROM article WHERE preprint_id LIKE 'arxiv:%' AND source != ?", (SOURCE,))}
    in_main = {r[0]: r[1] for r in con.execute("SELECT id, source FROM article")}
    candidates = src.execute(
        "SELECT id, doi, updated_at FROM article WHERE scanned_at IS NOT NULL AND withdrawn = '' "
        "AND on_topic = 'yes'").fetchall()
    todo: list[str] = []
    for aid, doi, updated in candidates:
        if aid in in_main and in_main[aid] != SOURCE:
            counts["skipped_known"] += 1
            continue
        arxiv_id = (doi or "").lower().removeprefix("10.48550/arxiv.")
        if arxiv_id and f"arxiv:{arxiv_id}" in known_preprints:
            counts["skipped_known"] += 1
            continue
        if aid in in_main and (updated or 0) < since:
            continue  # copied before, unchanged since
        todo.append(aid)
    shared = [t for t in SHARED_TABLES if cp.both(t)]
    per_article = [t for t in ARTICLE_TABLES if cp.both(t) and t not in NEVER and "article_id" in cp.common(t)]
    # The shared things the papers name (authors, journals...), when the main database lacks them: first,
    # since the papers' rows point to them.
    if todo:
        for t in shared:
            counts["shared"] += _add_missing(cp, t)
        con.commit()
    for start in range(0, len(todo), BATCH):
        _copy_batch(cp, todo[start:start + BATCH], per_article, counts)
    # A paper withdrawn or taken out of scope in the AI database leaves the main one too.
    gone = [(r[1], r[2], r[0]) for r in src.execute(
        "SELECT id, withdrawn, on_topic FROM article WHERE withdrawn != '' OR on_topic != 'yes'")
            if in_main.get(r[0]) == SOURCE]
    con.executemany("UPDATE article SET withdrawn = CASE WHEN withdrawn != '' THEN withdrawn ELSE ? END, "
                    "on_topic = ? WHERE id = ?", gone)
    con.commit()


def _copy_batch(cp: _Copy, ids: list[str], per_article: Iterable[str], counts: dict[str, int]) -> None:
    """One batch of papers: everything read first (the AI database, the main one), then written at once."""
    from . import db
    marks = ",".join("?" * len(ids))
    # The paper: added or updated in place. A removal the main database applied (`withdrawn`) stays.
    cp.put("article", f"id IN ({marks})", ids,
           upsert={"withdrawn": "CASE WHEN article.withdrawn != '' THEN article.withdrawn ELSE excluded.withdrawn END"})
    counts["papers"] += len(ids)
    # The repositories the papers link to: one the main database already knows from a neuroscience paper
    # keeps its row and its files (that harvester verified it); the others come with their files' facts.
    repos = sorted({r[0] for r in cp.src.execute(
        f"SELECT repo FROM link WHERE article_id IN ({marks}) UNION SELECT repo FROM script "
        f"WHERE article_id IN ({marks})", ids + ids)})
    ours = _owned_repos(cp, repos)
    # A repository a neuroscience paper now owns: its facts here would be listed twice.
    theirs = sorted(set(repos) - set(ours))
    for start in range(0, len(theirs), 500):
        part = theirs[start:start + 500]
        cp.later(f"DELETE FROM file WHERE repo IN ({','.join('?' * len(part))})", part, into=cp.fcon)
    for start in range(0, len(ours), 500):
        part = ours[start:start + 500]
        rmarks = ",".join("?" * len(part))
        cp.put("repository", f"repo IN ({rmarks})", part, upsert={}, fix=_fit_repository)
        counts["repositories"] += len(part)
        # The files' facts, never their text (the module's docstring), in their own database on the
        # external disk; the list replaced whole. None stays in the main one.
        cp.later(f"DELETE FROM file WHERE repo IN ({rmarks})", part)
        cp.later(f"DELETE FROM file WHERE repo IN ({rmarks})", part, into=cp.fcon)
        counts["files"] += cp.put("file", f"repo IN ({rmarks})", part, how="INSERT OR REPLACE",
                                  skip=("text", "archived"),
                                  into=cp.fcon)
        for t in ("repo_tool", "repo_feature"):
            if cp.both(t) and "repo" in cp.common(t):
                cp.later(f"DELETE FROM {_q(t)} WHERE repo IN ({rmarks})", part)
                cp.put(t, f"repo IN ({rmarks})", part)
    # The rows keyed by the papers, replaced whole; the owner's own labels stay.
    for t in per_article:
        owner_kept = " AND method != 'owner'" if t == "paper_category" else ""
        cp.later(f"DELETE FROM {_q(t)} WHERE article_id IN ({marks}){owner_kept}", ids)
        cp.put(t, f"article_id IN ({marks})", ids)
    # In scope by the owner's decision: the neuroscience classifier never takes them off the site.
    cp.later("INSERT OR REPLACE INTO paper_category (article_id, facet, value, confidence, method, reasons, "
             "ambiguous) VALUES (?, 'on_topic', 'yes', 1.0, 'owner', ?, 0)", [(a, IN_SCOPE_REASON) for a in ids],
             many=True)
    cp.later(f"UPDATE article SET on_topic = 'yes', source = ? WHERE id IN ({marks})", [SOURCE, *ids])
    # The corrections people made on the site to these papers' links outlive the copy, as they outlive
    # a rescan (db.apply_link_edits).
    cp.ops.extend((lambda a=aid: db.apply_link_edits(cp.con, a)) for aid in ids)
    cp.flush()


#: A git commit as the forges name it (SHA-1). The AI harvester wrote a SHA-256 digest of a downloaded
#: archive for a few GitHub repositories (7 of 3,268 on 2026-12-27): no forge serves a file at such an
#: "commit", so the site would link to nothing; it is dropped, and the repository is shown without one.
_GIT_COMMIT = re.compile(r"[0-9a-f]{40}")


def _git_commit(row: dict[str, Any]) -> None:
    if row.get("kind") == "forge" and row.get("commit_id") and not _GIT_COMMIT.fullmatch(row["commit_id"].lower()):
        row["commit_id"] = ""


def _fit_repository(row: dict[str, Any]) -> None:
    """A repository's row as the main database keeps it: a commit a forge serves (`_git_commit`), and
    of its file list (`files`, 75 MB for the first 6,139 papers) only the names at its root, where the
    site looks for its README (`paperpage._readme`); every path is in the files' facts. A Zenodo
    record keeps its whole list: the reader checks a file is in the record by it (`catalog.script_lots`)."""
    _git_commit(row)
    if row.get("files") and "zenodo" not in (row.get("host") or ""):
        try:
            names = json.loads(row["files"])
        except ValueError:
            return
        if isinstance(names, list):
            row["files"] = json.dumps([n for n in names if isinstance(n, str) and "/" not in n])


def _add_missing(cp: _Copy, table: str) -> int:
    """The rows of a shared table the main database lacks, added (its own rows are the reference)."""
    key = cp.common(table)[0]
    have = {r[0] for r in cp.con.execute(f"SELECT {_q(key)} FROM {_q(table)}")}
    cols = cp.common(table)
    rows = [r for r in cp.src.execute(f"SELECT {', '.join(map(_q, cols))} FROM {_q(table)}") if r[0] not in have]
    if rows:
        cp.con.executemany(f"INSERT OR IGNORE INTO {_q(table)} ({', '.join(map(_q, cols))}) "
                           f"VALUES ({', '.join('?' * len(cols))})", rows)
    return len(rows)


def _owned_repos(cp: _Copy, repos: list[str]) -> list[str]:
    """The repositories whose row the AI papers own: unknown to the main database, or linked there only
    from papers copied from the AI database."""
    out = []
    for repo in repos:
        known = cp.con.execute("SELECT 1 FROM repository WHERE repo = ?", (repo,)).fetchone()
        if known and cp.con.execute(
                "SELECT 1 FROM link l JOIN article a ON a.id = l.article_id "
                "WHERE l.repo = ? AND a.source != ? LIMIT 1", (repo, SOURCE)).fetchone():
            continue  # a neuroscience paper's repository: that harvester's row wins
        if cp.src.execute("SELECT 1 FROM repository WHERE repo = ?", (repo,)).fetchone():
            out.append(repo)
    return out


def ai_repos(con: sqlite3.Connection) -> set[str]:
    """The repositories whose files the main database knows without their text (copied from the AI
    database): the site shows those files from their source, checked by their digest."""
    return {r[0] for r in con.execute(
        "SELECT DISTINCT l.repo FROM link l JOIN article a ON a.id = l.article_id WHERE a.source = ? "
        "AND l.repo NOT IN (SELECT l2.repo FROM link l2 JOIN article a2 ON a2.id = l2.article_id "
        "WHERE a2.source != ?)", (SOURCE, SOURCE))}
