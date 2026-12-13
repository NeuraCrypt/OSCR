"""The AI and computer science harvest: arXiv's papers through the same five steps.

The second harvester (the plan of 2026-12-13) reads arXiv instead of Europe PMC, in its own
database on the external disk. Only the first step differs: the list comes from arXiv's OAI-PMH
and the text from arXiv's web page or LaTeX source, written as JATS (`sources/arxiv.py`). Then
`harvest.scan_article` judges the links, verifies the repositories, concludes, aligns and enriches
exactly as for Europe PMC's papers.

**A paper is read again only when it changes.** arXiv's list is asked by datestamp, which moves
when a new version appears; a paper whose latest version was already read is skipped at no cost.
A paper withdrawn by its authors on arXiv (a "deleted" record) is marked, never read.

**The cursor** is per category (`arxiv:<category>` in `cursor`): the pass starts one day before the
last one ended, since arXiv updates its sets after its evening announcement.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path

from . import aipaper, db, harvest
from .net import Client, Outage
from .sources import arxiv


def already_read(con, art: arxiv.ArxivArticle) -> bool:
    """The paper's latest version was read and scanned."""
    row = con.execute(
        "SELECT r.version, a.scanned_at FROM arxiv_record r JOIN article a ON a.id = r.article_id "
        "WHERE r.article_id = ?", (art.id,)).fetchone()
    return bool(row and row["scanned_at"] and row["version"] >= art.version)


def scan(con, client: Client, art: arxiv.ArxivArticle, opts: harvest.Options, *,
         tally: harvest.Tally | None = None, sources: Path | None = None) -> str:
    """Read one arXiv paper and run it through the harvest. Returns its status."""
    if art.deleted:
        db.log_event(con, "arxiv_deleted", article=art.id)
        con.commit()
        return "withdrawn_on_arxiv"
    xml, via = arxiv.fulltext(client, art, sources=sources)
    db.save_article(con, art.as_dict())
    arxiv.save_record(con, art, via)
    # Where it was published, from what the authors wrote (no request; Crossref and DBLP later,
    # `oscr arxiv venues`).
    aipaper.from_record(con, art.id)
    con.commit()
    if xml is None:
        # No web page and no readable source: the metadata (DataCite, Crossref, GitHub, Hugging
        # Face) still speaks. scan_article asks the text door, which has nothing cached for it.
        db.log_event(con, "fulltext_unavailable", article=art.id, error="arXiv: no web page and no readable source")
    return harvest.scan_article(con, client, art, opts, xml=xml, tally=tally)


def scan_many(con, client: Client, papers: Iterable[arxiv.ArxivArticle], opts: harvest.Options, *,
              deadline: float | None = None, sources: Path | None = None,
              report: Callable[[str], None] = print) -> harvest.Tally:
    tally = harvest.Tally()
    seen: set[str] = set()
    for art in papers:
        if deadline is not None and time.time() >= deadline:
            tally.interrupted = True
            break
        # A paper listed in several of the categories comes once per category.
        if art.arxiv_id in seen or (not art.deleted and already_read(con, art)):
            seen.add(art.arxiv_id)
            continue
        seen.add(art.arxiv_id)
        try:
            status = scan(con, client, art, opts, tally=tally, sources=sources)
        except Outage:
            con.rollback()
            raise
        except Exception as e:
            tally.errors += 1
            db.log_event(con, "article_error", article=art.id, error=f"{type(e).__name__}: {e}")
            con.commit()
            report(f"  ! {art.arxiv_id}: {type(e).__name__}: {e}")
            continue
        tally.articles += 1
        tally.statuses[status] = tally.statuses.get(status, 0) + 1
        if status.startswith("code_"):
            tally.with_code += 1
        if tally.articles % 25 == 0:
            report(f"  … {tally}")
    return tally


def run_pass(con, client: Client, categories: Iterable[str], opts: harvest.Options, *,
             initial_days: int = 7, maximum: int | None = None, deadline: float | None = None,
             sources: Path | None = None, report: Callable[[str], None] = print) -> harvest.Tally:
    """The incremental pass over arXiv's categories, from each one's cursor to today."""
    today = date.today().isoformat()
    total = harvest.Tally()
    for category in categories:
        key = f"arxiv:{category}"
        since = db.cursor(con, key, (date.today() - timedelta(days=initial_days)).isoformat())
        since = (date.fromisoformat(since) - timedelta(days=1)).isoformat()
        report(f"arXiv {category} from {since} to {today}")
        t = scan_many(con, client, arxiv.list_records(client, category, since, maximum=maximum), opts,
                      deadline=deadline, sources=sources, report=report)
        if not t.interrupted:
            db.set_cursor(con, key, today)
        db.log_event(con, "arxiv_pass", category=category, since=since, articles=t.articles,
                     with_code=t.with_code, errors=t.errors, requests=client.requests)
        con.commit()
        _add(total, t)
        if t.interrupted:
            break
    return total


def _add(total: harvest.Tally, t: harvest.Tally) -> None:
    total.articles += t.articles
    total.with_code += t.with_code
    total.verified += t.verified
    total.errors += t.errors
    total.interrupted = total.interrupted or t.interrupted
    for k, v in t.statuses.items():
        total.statuses[k] = total.statuses.get(k, 0) + v
