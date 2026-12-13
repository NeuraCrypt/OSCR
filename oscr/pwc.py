"""Papers with Code's frozen links, checked again (phase 7 of the second harvester, docs/AI_HARVESTER.md).

**Why.** Papers with Code, the reference list of "this paper's code is there" for machine learning,
shut down in July 2025. Its last links were saved by Hugging Face as the public dataset
`pwc-archive/links-between-paper-and-code` (about 300,000 links between arXiv papers and
repositories). Nobody checks them any more. OSCR checks them again: does each repository still
answer? The share of links that no longer answer, per year of the paper, is a figure no one else has.

**Import** (`oscr arxiv pwc-import`): the dataset's Parquet files, listed by the Hugging Face API
(`/api/datasets/<id>/parquet`), read with pyarrow, or a local file (Parquet, JSON or JSON lines, the
format of the old `links-between-papers-and-code.json`). Each row keeps the arXiv id, the repository
(normalized by `links.normalize`), and Papers with Code's own flags: `is_official`,
`mentioned_in_paper`, `mentioned_in_github`, `framework`. Rows without an arXiv id or a repository are
skipped. Imported again, a row keeps its check.

**Check** (`oscr arxiv pwc-check`): `git ls-remote` only, the way the harvest checks a repository: no
GitHub API request, so no quota. One repository every `PACE_S` seconds (1 s), official links first,
never-checked first, then those checked more than `RECHECK_DAYS` ago. A repository linked from many
papers is checked once. A network outage is `unreachable`, never `dead`.

**Figures** (`oscr arxiv pwc-stats`): per year of the paper (from the arXiv id), the links checked,
alive, dead; official links apart.
"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from . import links
from .net import Client

DATASET = "pwc-archive/links-between-paper-and-code"
HF_PARQUET = "https://huggingface.co/api/datasets/{}/parquet"
PACE_S = 1.0
RECHECK_DAYS = 90
MAX_PARQUET = 500_000_000

_NEW_ID = re.compile(r"^(\d{2})(\d{2})\.\d{4,5}$")
_OLD_ID = re.compile(r"^[a-z.-]+/(\d{2})(\d{2})\d{3}$", re.I)


def year_of(arxiv_id: str) -> int | None:
    """The year an arXiv id was given: 2501.01234 is January 2025; hep-th/9901001 is 1999."""
    m = _NEW_ID.match(arxiv_id) or _OLD_ID.match(arxiv_id)
    if not m:
        return None
    yy = int(m.group(1))
    return (1900 if yy >= 91 else 2000) + yy


def _flag(v) -> int:
    if isinstance(v, str):
        return int(v.strip().lower() in ("1", "true", "yes"))
    return int(bool(v))


def row_of(raw: dict) -> dict | None:
    """One Papers with Code link, normalized; None when it has no arXiv id or no repository."""
    arxiv_id = str(raw.get("paper_arxiv_id") or raw.get("arxiv_id") or "").strip()
    arxiv_id = re.sub(r"v\d+$", "", arxiv_id.removeprefix("arXiv:"))
    url = str(raw.get("repo_url") or raw.get("repository_url") or "").strip()
    if not arxiv_id or not url:
        return None
    link = links.normalize(url)
    if link is None or not link.is_git_repo:
        return None
    return {"arxiv_id": arxiv_id, "repo": link.repo, "url": link.url, "is_official": _flag(raw.get("is_official")),
            "mentioned_in_paper": _flag(raw.get("mentioned_in_paper")),
            "mentioned_in_github": _flag(raw.get("mentioned_in_github")),
            "framework": str(raw.get("framework") or "")[:40], "title": str(raw.get("paper_title") or "")[:500]}


def read_file(path: Path) -> Iterator[dict]:
    """The rows of a local file: Parquet, a JSON list, or JSON lines (optionally gzipped)."""
    name = path.name.lower()
    if name.endswith(".parquet"):
        yield from _parquet(path.read_bytes())
        return
    import gzip
    raw = path.read_bytes()
    if name.endswith(".gz"):
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8")
    if text.lstrip().startswith("["):
        yield from json.loads(text)
    else:
        for line in text.splitlines():
            if line.strip():
                yield json.loads(line)


def _parquet(data: bytes) -> Iterator[dict]:
    import pyarrow.parquet as pq
    table = pq.read_table(io.BytesIO(data))
    for batch in table.to_batches(max_chunksize=10_000):
        yield from batch.to_pylist()


def fetch(client: Client, dataset: str = DATASET) -> Iterator[dict]:
    """The rows of the dataset on Hugging Face, file by file."""
    r = client.get(HF_PARQUET.format(dataset), ttl_s=86400)
    if not r.ok:
        raise RuntimeError(f"Hugging Face did not list {dataset}: HTTP {r.status}")
    listing = r.json() or []
    urls = listing if isinstance(listing, list) else [u for v in listing.values() for u in
                                                       (v.values() if isinstance(v, dict) else v)]
    flat: list[str] = []
    for u in urls:
        flat += u if isinstance(u, list) else [u]
    for url in flat:
        data = client.download(url, MAX_PARQUET)
        if data is None:
            raise RuntimeError(f"could not download {url}")
        yield from _parquet(data)


def import_rows(con: sqlite3.Connection, rows: Iterable[dict], now: float | None = None) -> dict[str, int]:
    now = time.time() if now is None else now
    counts = {"read": 0, "kept": 0, "skipped": 0}
    for raw in rows:
        counts["read"] += 1
        r = row_of(raw)
        if r is None:
            counts["skipped"] += 1
            continue
        con.execute(
            "INSERT INTO pwc_link (arxiv_id, repo, url, is_official, mentioned_in_paper, mentioned_in_github, framework, "
            "title, year, imported_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(arxiv_id, repo) DO UPDATE SET "
            "url = excluded.url, is_official = excluded.is_official, mentioned_in_paper = excluded.mentioned_in_paper, "
            "mentioned_in_github = excluded.mentioned_in_github, framework = excluded.framework, title = excluded.title, "
            "year = excluded.year",
            (r["arxiv_id"], r["repo"], r["url"], r["is_official"], r["mentioned_in_paper"], r["mentioned_in_github"],
             r["framework"], r["title"], year_of(r["arxiv_id"]), now))
        counts["kept"] += 1
        if counts["kept"] % 10_000 == 0:
            con.commit()
    con.commit()
    return counts


# --------------------------------------------------------------------------------------------
# The check
# --------------------------------------------------------------------------------------------

def ls_remote(url: str) -> tuple[str, str]:
    """(state, commit): alive with its HEAD, dead, or unreachable (a network failure). Same reading as
    repos.verify_git."""
    from . import repos
    link = links.normalize(url)
    if link is None:
        return "dead", ""
    try:
        r = repos._git(["ls-remote", "--symref", link.git_url, "HEAD"], timeout=45)
    except subprocess.TimeoutExpired:
        return "unreachable", ""
    if r.returncode != 0:
        return ("unreachable" if repos._network_outage(r.stderr) else "dead"), ""
    sha = next((line.split()[0] for line in r.stdout.splitlines() if line.endswith("\tHEAD")
                and not line.startswith("ref:")), "")
    return "alive", sha


def due(con: sqlite3.Connection, limit: int, now: float | None = None) -> list[tuple[str, str]]:
    """Repositories to check, once each: never checked first, official links first."""
    cutoff = (time.time() if now is None else now) - RECHECK_DAYS * 86400
    return [(r[0], r[1]) for r in con.execute(
        "SELECT repo, MIN(url) FROM pwc_link GROUP BY repo HAVING MAX(COALESCE(checked_at, 0)) < ? "
        "ORDER BY MAX(checked_at IS NOT NULL), MAX(is_official) DESC, repo LIMIT ?", (cutoff, limit))]


def check(con: sqlite3.Connection, *, limit: int = 1000, deadline: float | None = None,
          probe: Callable[[str], tuple[str, str]] = ls_remote, sleep: Callable[[float], None] = time.sleep,
          pace: float = PACE_S, report=print) -> dict[str, int]:
    counts = {"checked": 0, "alive": 0, "dead": 0, "unreachable": 0}
    for repo, url in due(con, limit):
        if deadline is not None and time.time() >= deadline:
            break
        state, sha = probe(url)
        if state == "unreachable":
            counts["unreachable"] += 1
            # A network failure says nothing about the repository: it stays due, and the check rests a
            # minute before the next one.
            sleep(60.0)
            continue
        con.execute("UPDATE pwc_link SET state = ?, commit_id = ?, checked_at = ? WHERE repo = ?",
                    (state, sha, time.time(), repo))
        con.commit()
        counts["checked"] += 1
        counts[state] += 1
        sleep(pace)
    report(f"Papers with Code: {counts['checked']} repositories checked, {counts['alive']} alive, "
           f"{counts['dead']} gone, {counts['unreachable']} unreachable (left for later)")
    return counts


def stats(con: sqlite3.Connection) -> list[dict]:
    """Per year of the paper: links, links checked, alive, gone, and the official ones apart."""
    out = []
    for r in con.execute(
            "SELECT year, COUNT(*) AS links, SUM(state != '') AS checked, SUM(state = 'alive') AS alive, "
            "SUM(state = 'dead') AS dead, SUM(is_official) AS official, "
            "SUM(is_official AND state = 'dead') AS official_dead, SUM(is_official AND state != '') AS official_checked "
            "FROM pwc_link GROUP BY year ORDER BY year"):
        d = dict(r)
        d["dead_share"] = round(d["dead"] / d["checked"], 4) if d["checked"] else None
        d["official_dead_share"] = round(d["official_dead"] / d["official_checked"], 4) if d["official_checked"] else None
        out.append(d)
    return out
