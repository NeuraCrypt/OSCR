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
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import aifacts, aipaper, db, harvest, pwc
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
    status = harvest.scan_article(con, client, art, opts, xml=xml, tally=tally)
    # The promise of code and the time to code (oscr/aifacts.py), once the links are judged.
    aifacts.compute(con, client if opts.verify else None, art.id, xml)
    con.commit()
    return status


#: How many papers ahead the reading thread fetches arXiv's pages and sources.
PREFETCH = 3


def _to_read(con, papers: Iterable[arxiv.ArxivArticle]) -> Iterator[arxiv.ArxivArticle]:
    """The papers to scan: once each (a paper listed in several categories comes once per category),
    never a version already read. Runs in the main thread (the database is its own)."""
    seen: set[str] = set()
    for art in papers:
        if art.arxiv_id in seen or (not art.deleted and already_read(con, art)):
            seen.add(art.arxiv_id)
            continue
        seen.add(art.arxiv_id)
        yield art


def _warm(client: Client, art: arxiv.ArxivArticle, sources: Path | None) -> None:
    """Fetch a paper's page or source into the cache, so its scan finds them there. A failure is
    left for the scan, which raises or logs it as it always did."""
    try:
        arxiv.fulltext(client, art, sources=sources)
    except Exception:
        pass  # the scan meets the same error and reports it


def _ahead(client: Client, papers: Iterator[arxiv.ArxivArticle], sources: Path | None,
           depth: int) -> Iterator[arxiv.ArxivArticle]:
    """Yield the papers in order while one thread reads the next `depth` papers' texts from arXiv.

    The scan of a paper spends most of its time elsewhere (git clones, GitHub, Crossref, Software
    Heritage), and arXiv's three seconds between two requests used to add to it. Now they overlap.
    The client's clock is shared by both threads, so arXiv still sees one request every 3 seconds.
    The scan waits for its own paper's fetch to finish, so the same page is never asked twice."""
    if depth <= 0 or client.cache is None or sources is None:
        # Without the cache and the sources folder, what the thread read would be read again.
        yield from papers
        return
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="arxiv-ahead")
    window: deque = deque()
    try:
        for art in papers:
            window.append((art, None if art.deleted else pool.submit(_warm, client, art, sources)))
            if len(window) > depth:
                first, fut = window.popleft()
                if fut is not None:
                    fut.result()
                yield first
        while window:
            first, fut = window.popleft()
            if fut is not None:
                fut.result()
            yield first
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def scan_many(con, client: Client, papers: Iterable[arxiv.ArxivArticle], opts: harvest.Options, *,
              deadline: float | None = None, sources: Path | None = None,
              report: Callable[[str], None] = print, prefetch: int = PREFETCH,
              should_stop: Callable[[], bool] | None = None) -> harvest.Tally:
    """`should_stop`: asked before each paper; True interrupts the pass like the deadline (the
    nightly publication started, `run_window`)."""
    tally = harvest.Tally()
    queue = _ahead(client, _to_read(con, papers), sources, prefetch)
    try:
        for art in queue:
            if (deadline is not None and time.time() >= deadline) or (should_stop is not None and should_stop()):
                tally.interrupted = True
                break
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
    finally:
        queue.close()
    return tally


def run_pass(con, client: Client, categories: Iterable[str], opts: harvest.Options, *,
             initial_days: int = 7, maximum: int | None = None, deadline: float | None = None,
             sources: Path | None = None, report: Callable[[str], None] = print,
             should_stop: Callable[[], bool] | None = None) -> harvest.Tally:
    """The incremental pass over arXiv's categories, from each one's cursor to today."""
    today = date.today().isoformat()
    total = harvest.Tally()
    for category in categories:
        key = f"arxiv:{category}"
        since = db.cursor(con, key, (date.today() - timedelta(days=initial_days)).isoformat())
        since = (date.fromisoformat(since) - timedelta(days=1)).isoformat()
        report(f"arXiv {category} from {since} to {today}")
        t = scan_many(con, client, arxiv.list_records(client, category, since, maximum=maximum), opts,
                      deadline=deadline, sources=sources, report=report, should_stop=should_stop)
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


# --------------------------------------------------------------------------------------------
# The backfill (phase 7): the papers before the first pass, month by month, back to `back_to`
# --------------------------------------------------------------------------------------------

def _month_before(ym: str) -> str:
    y, m = (int(x) for x in ym.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _month_end(ym: str) -> str:
    y, m = (int(x) for x in ym.split("-"))
    nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def backfill(con, client: Client, categories: Iterable[str], opts: harvest.Options, *, back_to: str = "2025-01",
             deadline: float | None = None, sources: Path | None = None, report: Callable[[str], None] = print,
             should_stop: Callable[[], bool] | None = None, months: int | None = None) -> dict[str, int]:
    """Walk back month by month (arXiv's datestamp, the day a paper last changed), from this month to
    `back_to` (YYYY-MM: 2025 first, the owner's order, then older when `back_to` is moved back). One
    cursor per category, `arxiv-backfill:<category>`, the month done last: an interrupted month is
    read again. A paper already read is skipped at no cost (`already_read`). Returns what was done."""
    done = {"months": 0, "articles": 0, "with_code": 0}
    for category in categories:
        key = f"arxiv-backfill:{category}"
        while months is None or done["months"] < months:
            last = db.cursor(con, key, "")
            month = _month_before(last) if last else date.today().strftime("%Y-%m")
            if month < back_to:
                break
            if (deadline is not None and time.time() >= deadline) or (should_stop is not None and should_stop()):
                return done
            report(f"arXiv backfill {category} {month}")
            t = scan_many(con, client, arxiv.list_records(client, category, f"{month}-01", _month_end(month)), opts,
                          deadline=deadline, sources=sources, report=report, should_stop=should_stop)
            done["articles"] += t.articles
            done["with_code"] += t.with_code
            if t.interrupted:
                return done
            db.set_cursor(con, key, month)
            db.log_event(con, "arxiv_backfill", category=category, month=month, articles=t.articles,
                         with_code=t.with_code, errors=t.errors)
            con.commit()
            done["months"] += 1
    return done


# --------------------------------------------------------------------------------------------
# The daily window (phase 4)
# --------------------------------------------------------------------------------------------

#: After a pass that reached today, the next one waits this long: arXiv updates its sets once a day.
REST_S = 3600.0
#: While the nightly publication runs, the window is checked again after this long.
NIGHTLY_WAIT_S = 600.0
#: The nightly's lock is looked at most this often during a pass.
LOCK_CHECK_S = 60.0


#: The nightly's steps the AI harvester leaves alone (decided 2026-12-13 by the owner: "it works all the
#: time, except at the critical moments"): the export (both disks, the memory) and the deployment (the
#: site's build, the line). Since 2026-12-27 the harvest works on the internal disk only, so the steps
#: that only work the external disk or send files (dataset, scripts) no longer stop it. A step not named
#: in CALM_STEPS counts as critical, so a new step is safe.
CALM_STEPS = frozenset({"reconcile", "search", "community", "contacts", "forge", "linkfeeds", "dataset", "scripts",
                        "outreach", "swh", "backup"})


def nightly_step(cycles_db: Path) -> str | None:
    """The step the nightly publication is running now, read from its cycles.db (read only); "" between
    two steps, None when no publication is running or the file cannot be read."""
    import sqlite3
    if not cycles_db.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{cycles_db}?mode=ro", uri=True, timeout=5)
        try:
            c = con.execute("SELECT id FROM cycle WHERE status = 'running' ORDER BY id DESC LIMIT 1").fetchone()
            if not c:
                return None
            s = con.execute("SELECT name FROM step WHERE cycle_id = ? AND status = 'running' ORDER BY id DESC "
                            "LIMIT 1", (c[0],)).fetchone()
            return s[0] if s else ""
        finally:
            con.close()
    except sqlite3.Error:
        return None


def critical_moment(lock: Path, cycles_db: Path | None = None) -> bool:
    """Whether the AI harvester must wait now: the nightly publication holds its lock AND runs a step
    outside CALM_STEPS (between two steps, or with its steps unreadable, it counts as critical)."""
    from . import watchdog
    if not watchdog.locked(lock):
        return False
    step = nightly_step(cycles_db or lock.parent / "cycles.db")
    return step not in CALM_STEPS


def _clock_today(hhmm: str, now: float) -> float:
    """Today's `hhmm` (local time) as a time; no end at all when `hhmm` is empty ("always")."""
    if not hhmm or hhmm == "always":
        return float("inf")
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime.fromtimestamp(now).replace(hour=h, minute=m, second=0, microsecond=0).timestamp()


def _lock_watch(locked: Callable[[], bool]) -> Callable[[], bool]:
    """`locked`, asked at most every LOCK_CHECK_S seconds."""
    last = {"at": 0.0, "value": False}

    def ask() -> bool:
        now = time.monotonic()
        if now - last["at"] >= LOCK_CHECK_S:
            last["at"], last["value"] = now, locked()
        return last["value"]
    return ask


def run_window(con, client: Client, categories: Iterable[str], opts: harvest.Options, *,
               until: str = "", initial_days: int = 7, venues: int = 500, back_to: str = "2025-01",
               sources: Path | None = None, report: Callable[[str], None] = print,
               locked: Callable[[], bool] | None = None, sleep: Callable[[float], None] = time.sleep,
               now: Callable[[], float] = time.time, transfer: Any = None) -> dict[str, int]:
    """`oscr arxiv run`: the AI harvester, kept alive by launchd (tools/org.oscr.cs-harvester.plist).
    The owner's rule (2026-12-13): it works all the time, except at the nightly publication's critical
    moments (`critical_moment`: the lock held and a step outside CALM_STEPS). `until` (local time,
    "HH:MM") ends the work at that hour instead; empty, the default, it never ends by itself.

    `transfer` (oscr/cstransfer.py): the harvest works on the internal disk; at the night's first critical
    moment what is heavy goes to the external disk, once, while the publication works that disk too.

    While a critical moment lasts, wait; otherwise one pass over the categories (interrupted at `until`
    or when a critical moment begins), then the published venues of up to `venues` papers (Crossref,
    DBLP), then their Hugging Face models and datasets, then an hour for the older papers and Papers with
    Code's frozen links (oscr/pwc.py), or resting when none is due.
    Returns what was done."""
    from . import aipaper
    if locked is None:
        import os

        from . import watchdog
        # Run from a worktree of its own (tools/install_mac.sh --cs), the nightly's lock is the main
        # checkout's: OSCR_NIGHTLY_LOCK names it.
        lock = Path(os.environ.get("OSCR_NIGHTLY_LOCK", "") or watchdog.LOCK)
        locked = lambda: critical_moment(lock)  # noqa: E731
    stop_nightly = _lock_watch(locked)
    categories = list(categories)
    done = {"passes": 0, "articles": 0, "with_code": 0, "venues": 0, "hugging_face": 0, "backfill_articles": 0,
            "pwc_checked": 0, "waits": 0}
    while True:
        end = _clock_today(until, now())
        if now() >= end:
            report(f"arXiv window closed at {until}: {done}")
            return done
        if locked():
            if transfer is not None:
                transfer.night()
            done["waits"] += 1
            report("the nightly publication is at a critical step: the AI harvester waits")
            sleep(min(NIGHTLY_WAIT_S, max(1.0, end - now())))
            continue
        if transfer is not None and not transfer.day():
            sleep(min(NIGHTLY_WAIT_S, max(1.0, end - now())))
            continue
        t = run_pass(con, client, categories, opts, initial_days=initial_days, deadline=end,
                     sources=sources, report=report, should_stop=stop_nightly)
        done["passes"] += 1
        done["articles"] += t.articles
        done["with_code"] += t.with_code
        if now() < end and not stop_nightly():
            done["venues"] += aipaper.venues_pass(con, client, limit=venues, deadline=end, report=report)["asked"]
        if now() < end and not stop_nightly():
            done["hugging_face"] += aifacts.hf_pass(con, client, limit=venues, deadline=end, report=report)["asked"]
        if now() < end and not t.interrupted:
            # The hour before the next pass goes to the older papers (the backfill, back to `back_to`),
            # then to Papers with Code's frozen links (oscr/pwc.py), then rests for what is left of it.
            rest_end = min(end, now() + REST_S)
            if not stop_nightly():
                b = backfill(con, client, categories, opts, back_to=back_to, deadline=rest_end, sources=sources,
                             report=report, should_stop=stop_nightly)
                done["backfill_articles"] += b["articles"]
            if now() < rest_end and not stop_nightly():
                done["pwc_checked"] += pwc.check(con, limit=100_000, deadline=rest_end, report=report)["checked"]
            if now() < rest_end:
                sleep(max(1.0, rest_end - now()))
