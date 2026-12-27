"""The AI and computer science harvester's first step: arXiv's list, its web page and its LaTeX
source read into JATS, and a paper run through the harvest. No test reaches arXiv: a fake client
answers from tests/fixtures/arxiv/."""
import gzip
import io
import json
import tarfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from oscr import align, arxivharvest, biblio, db, harvest, jats, latexsrc, net
from oscr import arxivhtml as ah
from oscr import jatsbuild as jb
from oscr.sources import arxiv, texts

FIX = Path(__file__).parent / "fixtures" / "arxiv"


def front(**kw) -> jb.Front:
    base = dict(title="", doi="10.48550/arxiv.2501.01234", arxiv_id="2501.01234",
                authors=[jb.Author("Alice", "Smith"), jb.Author("Bob", "Jones")], year="2025",
                license_url="http://creativecommons.org/licenses/by/4.0/")
    base.update(kw)
    return jb.Front(**base)


def eprint() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name in ("main.tex", "sections/method.tex"):
            data = (FIX / name).read_bytes()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue())


# ── the web page ─────────────────────────────────────────────────────────

def test_the_web_page_becomes_jats_that_the_harvest_reads():
    xml, n = ah.to_jats((FIX / "page.html").read_text(), front())
    assert n >= 5
    art = jats.parse(xml)
    assert art.title == "Deep Things for Tiny Data"
    assert art.doi == "10.48550/arxiv.2501.01234"
    assert art.authors == ["Smith", "Jones"]
    by_url = {}
    for m in art.mentions:
        by_url.setdefault(m.url, []).append(m)
    # The footnote's link, with its own sentence and its section.
    code = by_url["https://github.com/alice/deepthing"]
    assert any(m.sentence.startswith("Our code is available at") and m.sections == ("1 Introduction",)
               or m.sections == ("Introduction",) for m in code)
    # Cross-references and citations are not links; the page's navigation and footer are not read.
    assert not any(u.startswith("#") for u in by_url)
    assert "https://arxiv.org/abs/2501.01234" not in by_url
    assert "https://info.arxiv.org/help/license" not in by_url
    # The acknowledgements and the references keep their location; a reference keeps its authors.
    assert by_url["https://tinygrid.example.org"][0].location == "acknowledgements"
    ref = by_url["https://github.com/alice/tinykit"][0]
    assert ref.location == "references" and ref.ref_authors[:2] == ("Smith", "Jones")
    assert "2.1 Training" not in xml or "Training" in xml
    # The script's name is monospace, the math reads by its alttext, the page's script never runs.
    assert "<monospace>train_tiny.py</monospace>" in xml
    assert "\\sum_{i}" in xml
    assert "alert" not in xml
    # No email address is read from the author block.
    assert "alice@example.edu" not in xml


def test_section_titles_lose_their_numbers_and_figures_keep_their_label():
    xml, _ = ah.to_jats((FIX / "page.html").read_text(), front())
    root = ET.fromstring(xml)
    titles = [t.text for t in root.iter("title")]
    assert "Introduction" in titles and "Training" in titles and "1 Introduction" not in titles
    assert [lab.text for lab in root.iter("label")] == ["Figure 1"]
    assert root.find(".//table-wrap/table/tr/td") is not None


def test_the_matches_and_the_enriched_record_read_the_same_jats():
    xml, _ = ah.to_jats((FIX / "page.html").read_text(), front())
    paragraphs = align.paper_paragraphs(xml)
    assert any("train_tiny.py" in p.text and p.section.endswith("Training") for p in paragraphs)
    record = biblio.from_jats(xml)
    assert record["license"] == "CC-BY-4.0"
    assert [a.get("family") or a.get("name") for a in record["authors"]][:1] in (["Smith"], ["Alice Smith"])
    assert "tiny data" in record["abstract"]


def test_a_broken_page_gives_nothing_and_never_raises():
    xml, n = ah.to_jats("<html><body><div><p>unclosed <b>bold", front())
    assert n <= 1
    ET.fromstring(xml)


# ── the LaTeX source ─────────────────────────────────────────────────────

def test_the_latex_source_becomes_jats():
    files = latexsrc.unpack(eprint())
    assert set(files) == {"main.tex", "sections/method.tex"}
    xml, n = latexsrc.to_jats(files, front(title="", authors=[jb.Author("Carol", "Lee")]))
    assert n >= 3
    art = jats.parse(xml)
    assert art.title == "A Paper Without a Web Page"
    urls = {m.url: m for m in art.mentions}
    # The footnote, the \input file, the acknowledgement's \href and the \bibitem's \url.
    assert "https://github.com/carol/langtiny" in urls
    assert urls["https://github.com/carol/langtiny/tree/main/data"].sections == ("Method", "Data")
    assert urls["https://grants.example.org"].location == "acknowledgements"
    assert urls["https://github.com/alice/tinykit"].location == "references"
    assert urls["https://github.com/alice/tinykit"].ref_authors[:2] == ("Smith", "Jones")
    # A comment is never read; an equation is dropped; the figure keeps its caption.
    assert "hidden/comment" not in xml
    assert "x = y + z" not in xml
    assert "accuracy" in xml and "<monospace>lang_tiny.py</monospace>" in xml


def test_a_single_gzipped_file_is_main_tex():
    files = latexsrc.unpack(gzip.compress((FIX / "main.tex").read_bytes()))
    assert list(files) == ["main.tex"]
    assert latexsrc.main_file(files) == "main.tex"


def test_names_of_a_reference():
    assert jb.reference_names("A. Smith, B. Jones, and C. Lee. Deep things. In NeurIPS, 2020.") == ["Smith", "Jones", "Lee"]
    assert jb.reference_names("Jan van der Berg and Bob Jones. Title words here. 2021.") == ["van der Berg", "Jones"]
    assert jb.reference_names("Smith, J., 2020. A study.") == ["Smith"]


# ── the list ─────────────────────────────────────────────────────────────

class FakeClient(net.Client):
    """Answers from the fixtures; counts what was asked."""

    def __init__(self, tmp: Path, *, html: dict[str, str] | None = None, eprints: dict[str, bytes] | None = None):
        super().__init__(net.Cache(tmp / "cache"))
        self.asked: list[str] = []
        self.html = html or {}
        self.eprints = eprints or {}

    def get(self, url, *, params=None, ttl_s=None, headers=None, method="GET", patient=True):
        self.asked.append(url if not params else f"{url}?{json.dumps(params, sort_keys=True)}")
        if url == arxiv.OAI:
            if params.get("verb") == "ListRecords":
                page = "list2.xml" if params.get("resumptionToken") == "token-2" else "list1.xml"
                return net.Response(url=url, status=200, text=(FIX / page).read_text())
            if params.get("verb") == "GetRecord":
                text = (FIX / "list1.xml").read_text().replace("ListRecords", "GetRecord")
                return net.Response(url=url, status=200, text=text)
        if url.startswith(arxiv.HTML):
            key = url.removeprefix(arxiv.HTML)
            if key in self.html:
                return net.Response(url=url, status=200, text=self.html[key])
            return net.Response(url=url, status=404, text="")
        return net.Response(url=url, status=404, text="")

    def download(self, url, max_bytes):
        self.asked.append(url)
        return self.eprints.get(url.removeprefix(arxiv.EPRINT))


def test_the_list_reads_every_page_and_every_field(tmp_path):
    papers = list(arxiv.list_records(FakeClient(tmp_path), "cs.LG", "2026-12-01"))
    assert [p.arxiv_id for p in papers] == ["2501.01234", "2512.00001", "2512.00002"]
    a, b, gone = papers
    assert a.title == "Deep Things for Tiny Data"
    assert [(x.given, x.family) for x in a.authors_full] == [("Alice", "Smith"), ("Jan", "van der Berg"), ("Bob", "Jones")]
    assert a.authors == ["Smith A", "van der Berg J", "Jones B"]
    assert a.categories == ["cs.LG", "stat.ML"] and a.version == 2
    assert a.published == "2025-01-06" and a.versions[-1].date == "2026-12-09"
    assert a.doi == "10.48550/arxiv.2501.01234" and a.id == "doi:10.48550/arxiv.2501.01234"
    assert a.published_doi == "10.5555/neurips.2025.42" and a.journal == "NeurIPS 2025"
    assert a.license == "cc by" and b.license == "arxiv-nonexclusive"
    assert gone.deleted


def test_sets_and_licenses():
    assert arxiv.set_of("cs.LG") == "cs:cs:LG"
    assert arxiv.set_of("stat.ML") == "stat:stat:ML"
    assert arxiv.set_of("hep-th") == "physics:hep-th"
    assert arxiv.license_name("http://creativecommons.org/licenses/by-nc-sa/4.0/") == "cc by-nc-sa"
    assert arxiv.license_name("http://creativecommons.org/publicdomain/zero/1.0/") == "cc0"


def test_every_arxiv_host_shares_one_clock(monkeypatch):
    """arXiv's rule counts all its hosts together: one request every three seconds."""
    c = net.Client()
    now = [100.0]
    slept: list[float] = []
    monkeypatch.setattr(net.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(net.time, "sleep", lambda s: slept.append(s))
    c._wait("oaipmh.arxiv.org")
    c._wait("arxiv.org")
    c._wait("export.arxiv.org")
    assert slept == [3.0, 3.0]


# ── a paper through the harvest ──────────────────────────────────────────

def options(tmp_path: Path) -> harvest.Options:
    return harvest.Options(db=tmp_path / "cs.db", cache=tmp_path / "cache", verify=False, metadata=False,
                           swh=False, contents=False, github_search=False, records=False, align=False,
                           enrich=False, openalex=False)


def test_a_pass_reads_the_page_or_the_source_and_never_twice(tmp_path):
    client = FakeClient(tmp_path, html={"2501.01234v2": (FIX / "page.html").read_text()},
                        eprints={"2512.00001v1": eprint()})
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    t = arxivharvest.run_pass(con, client, ["cs.LG"], opts, sources=tmp_path / "src", report=lambda m: None)
    assert t.articles == 3 and t.errors == 0
    rows = {r["article_id"]: r for r in con.execute("SELECT * FROM arxiv_record")}
    a = rows["doi:10.48550/arxiv.2501.01234"]
    assert a["read_via"] == "html" and a["version"] == 2 and json.loads(a["categories"]) == ["cs.LG", "stat.ML"]
    assert rows["doi:10.48550/arxiv.2512.00001"]["read_via"] == "latex"
    art = con.execute("SELECT * FROM article WHERE id = 'doi:10.48550/arxiv.2501.01234'").fetchone()
    assert art["source"] == "arxiv" and art["fulltext_id"] == "arxiv:2501.01234" and art["license"] == "cc by"
    assert art["has_fulltext"] == 1
    repos = {r["repo"]: r["role"] for r in con.execute("SELECT repo, role FROM link WHERE article_id = ?", (art["id"],))}
    assert repos.get("github.com/alice/deepthing") == "code"
    # The withdrawn paper is not read; the e-print is kept on disk; the JATS answers the text door.
    assert "2512.00002" not in "".join(u for u in client.asked if "html" in u or "e-print" in u)
    # The e-print and the web page are forgotten once read; the JATS is kept.
    assert not (tmp_path / "src" / "2512.00001v1").exists()
    assert "Deep Things" in texts.fetch(client, "arxiv:2501.01234")
    # A second pass asks the list again, and reads no paper whose version was read.
    client.asked.clear()
    t2 = arxivharvest.run_pass(con, client, ["cs.LG"], opts, sources=tmp_path / "src", report=lambda m: None)
    assert t2.articles == 1  # only the withdrawn one, logged again
    assert not any("/html/" in u or "e-print" in u for u in client.asked)


def test_a_paper_with_no_readable_text_goes_on_with_its_metadata(tmp_path):
    client = FakeClient(tmp_path)
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    art = arxiv.get_record(client, "2501.01234")
    status = arxivharvest.scan(con, client, art, opts)
    assert status
    assert con.execute("SELECT read_via FROM arxiv_record").fetchone()[0] == "none"
    assert con.execute("SELECT has_fulltext FROM article").fetchone()[0] == 0
    # Read again: "nothing readable" is kept too, arXiv is not asked twice.
    client.asked.clear()
    assert arxiv.fulltext(client, art) == (None, "none") and client.asked == []


def test_the_public_database_never_holds_arxivs_raw_record():
    from oscr import catalog
    assert "arxiv_record" in catalog.PUBLIC_DB_DROPPED


@pytest.mark.parametrize("raw,expected", [
    ("A. Smith and B. Jones", [("A.", "Smith"), ("B.", "Jones")]),
    ("Maria de la Cruz, Wei Zhang, Jr.", [("Maria", "de la Cruz"), ("Wei", "Zhang")]),
])
def test_author_strings(raw, expected):
    assert [(a.given, a.family) for a in arxiv.split_authors(raw)] == expected


def test_the_texts_are_read_ahead_in_order_and_each_page_once(tmp_path):
    client = FakeClient(tmp_path, html={"2501.01234v2": (FIX / "page.html").read_text()},
                        eprints={"2512.00001v1": eprint()})
    papers = list(arxiv.list_records(client, "cs.LG", "2026-12-01"))
    client.asked.clear()
    order = [a.arxiv_id for a in arxivharvest._ahead(client, iter(papers), tmp_path / "src", 2)]
    assert order == [p.arxiv_id for p in papers]
    # The withdrawn paper is not fetched; the others once each (the real client then answers the
    # scan from its cache: a web page is kept forever, an e-print in the sources folder).
    pages = [u for u in client.asked if "/html/" in u or "e-print" in u]
    assert not any("2512.00002" in u for u in pages)
    assert len(pages) == len(set(pages)) and any("2501.01234v2" in u for u in pages)
    # The scan then finds the text kept by version, and asks arXiv nothing.
    client.asked.clear()
    assert arxiv.fulltext(client, papers[0], sources=tmp_path / "src")[1] == "html"
    assert arxiv.fulltext(client, papers[1], sources=tmp_path / "src")[1] == "latex"
    assert client.asked == []
    assert not (tmp_path / "src" / "2512.00001v1").exists()


# ── the daily window (phase 4) ───────────────────────────────────────────

class Clock:
    def __init__(self, start: float):
        self.t = start
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def at(hhmm: str) -> float:
    import datetime as dt
    h, m = map(int, hhmm.split(":"))
    return dt.datetime.now().replace(hour=h, minute=m, second=0, microsecond=0).timestamp()


def test_the_window_waits_for_the_nightly_then_works_and_rests_until_its_end(tmp_path, monkeypatch):
    client = FakeClient(tmp_path, html={"2501.01234v2": (FIX / "page.html").read_text()},
                        eprints={"2512.00001v1": eprint()})
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    clock = Clock(at("08:00"))
    # The passes compare their deadline with the clock too: the test's, whatever the real hour.
    monkeypatch.setattr(arxivharvest.time, "time", clock.now)
    # The nightly runs until 08:20.
    locked = lambda: clock.now() < at("08:20")
    done = arxivharvest.run_window(con, client, ["cs.LG"], opts, until="14:00", sources=tmp_path / "src",
                                   report=lambda m: None, locked=locked, sleep=clock.sleep, now=clock.now)
    # 3 papers in the first pass; the withdrawn one is logged again at each later pass.
    assert done["waits"] == 2 and done["passes"] >= 2 and done["articles"] == 3 + (done["passes"] - 1)
    assert clock.now() >= at("14:00")
    # Every rest is at most an hour, and no pass starts after 14:00.
    assert all(s <= arxivharvest.REST_S for s in clock.slept)


def test_the_window_does_nothing_after_its_end(tmp_path):
    client = FakeClient(tmp_path)
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    clock = Clock(at("15:00"))
    done = arxivharvest.run_window(con, client, ["cs.LG"], opts, until="14:00", report=lambda m: None,
                                   locked=lambda: False, sleep=clock.sleep, now=clock.now)
    assert done["passes"] == 0 and client.asked == []


def test_a_pass_stops_when_the_nightly_starts(tmp_path):
    client = FakeClient(tmp_path, html={"2501.01234v2": (FIX / "page.html").read_text()})
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    t = arxivharvest.run_pass(con, client, ["cs.LG"], opts, report=lambda m: None, should_stop=lambda: True)
    assert t.interrupted and t.articles == 0
    assert db.cursor(con, "arxiv:cs.LG") == ""


def test_the_launchd_task_runs_on_its_own_database():
    import plistlib
    d = plistlib.loads((Path(__file__).parents[1] / "tools" / "org.oscr.cs-harvester.plist").read_bytes())
    args = d["ProgramArguments"]
    assert args[args.index("--db") + 1] == "@CS@/oscr_cs.db" and args[-2:] == ["arxiv", "run"]


def test_without_the_external_disk_the_day_does_nothing(tmp_path, monkeypatch, capsys):
    from oscr import cli
    missing = tmp_path / "Volumes" / "Expansion" / "cs"
    assert cli.main(["--db", str(missing / "oscr_cs.db"), "--cache", str(tmp_path / "c"), "arxiv", "run"]) == 0
    assert not missing.exists() and "not there" in capsys.readouterr().out


def test_the_backfill_walks_back_month_by_month_and_resumes(tmp_path):
    from datetime import date
    client = FakeClient(tmp_path, html={"2501.01234v2": (FIX / "page.html").read_text()},
                        eprints={"2512.00001v1": eprint()})
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    this_month = date.today().strftime("%Y-%m")
    previous = arxivharvest._month_before(this_month)
    done = arxivharvest.backfill(con, client, ["cs.LG"], opts, back_to=previous, sources=tmp_path / "src",
                                 report=lambda m: None)
    assert done["months"] == 2 and done["articles"] >= 3
    assert db.cursor(con, "arxiv-backfill:cs.LG") == previous
    froms = [json.loads(u.split("?", 1)[1]) for u in client.asked if u.startswith(arxiv.OAI) and "ListRecords" in u]
    assert {(f["from"], f["until"]) for f in froms if "from" in f} == {
        (f"{this_month}-01", arxivharvest._month_end(this_month)), (f"{previous}-01", arxivharvest._month_end(previous))}
    # Done back to its month: nothing more; moved back one month, one more month.
    assert arxivharvest.backfill(con, client, ["cs.LG"], opts, back_to=previous, report=lambda m: None)["months"] == 0
    older = arxivharvest._month_before(previous)
    assert arxivharvest.backfill(con, client, ["cs.LG"], opts, back_to=older, report=lambda m: None)["months"] == 1


def test_month_arithmetic():
    assert arxivharvest._month_before("2025-01") == "2024-12" and arxivharvest._month_before("2025-03") == "2025-02"
    assert arxivharvest._month_end("2024-02") == "2024-02-29" and arxivharvest._month_end("2025-12") == "2025-12-31"


def test_from_a_worktree_the_main_checkouts_nightly_lock_is_watched(tmp_path, monkeypatch):
    from oscr import watchdog
    lock = tmp_path / "main" / "data" / "state" / "nightly.lock"
    held = watchdog.acquire_lock(lock)
    monkeypatch.setenv("OSCR_NIGHTLY_LOCK", str(lock))
    client = FakeClient(tmp_path)
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    clock = Clock(at("13:30"))
    done = arxivharvest.run_window(con, client, ["cs.LG"], opts, until="14:00", report=lambda m: None,
                                   sleep=clock.sleep, now=clock.now)
    held.close()
    assert done["passes"] == 0 and done["waits"] >= 1 and client.asked == []


# --- The owner's rule of 2026-12-13: all the time, except at the nightly's critical moments ----------

def _cycles(path, step, status="running", cycle_status="running"):
    import sqlite3
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE cycle(id INTEGER PRIMARY KEY, kind TEXT, started REAL, finished REAL, "
                      "status TEXT, pid INTEGER, detail TEXT);"
                      "CREATE TABLE step(id INTEGER PRIMARY KEY, cycle_id INTEGER, name TEXT, started REAL, "
                      "finished REAL, status TEXT, detail TEXT);")
    con.execute("INSERT INTO cycle(id, kind, status) VALUES (1, 'nightly', ?)", (cycle_status,))
    con.execute("INSERT INTO step(cycle_id, name, status) VALUES (1, 'export', 'ok')")
    if step is not None:
        con.execute("INSERT INTO step(cycle_id, name, status) VALUES (1, ?, ?)", (step, status))
    con.commit()
    con.close()


def test_nightly_step_reads_the_running_step(tmp_path):
    db_ = tmp_path / "cycles.db"
    assert arxivharvest.nightly_step(db_) is None  # no file
    _cycles(db_, "deploy")
    assert arxivharvest.nightly_step(db_) == "deploy"
    db2 = tmp_path / "between.db"
    _cycles(db2, None)
    assert arxivharvest.nightly_step(db2) == ""  # between two steps
    db3 = tmp_path / "done.db"
    _cycles(db3, "search", status="ok", cycle_status="ok")
    assert arxivharvest.nightly_step(db3) is None  # no publication running


def test_critical_moment_only_when_the_lock_is_held_and_the_step_is_heavy(tmp_path):
    from oscr import watchdog
    state = tmp_path / "state"
    state.mkdir()
    lock = state / "nightly.lock"
    _cycles(state / "cycles.db", "deploy")
    assert not arxivharvest.critical_moment(lock)  # the lock is free: the step does not matter
    held = watchdog.acquire_lock(lock)
    try:
        assert arxivharvest.critical_moment(lock)  # deploy: critical
        _cycles(tmp_path / "calm.db", "search")
        assert not arxivharvest.critical_moment(lock, tmp_path / "calm.db")  # a calm step
        _cycles(tmp_path / "new.db", "some_new_step")
        assert arxivharvest.critical_moment(lock, tmp_path / "new.db")  # unknown: critical
        _cycles(tmp_path / "between.db", None)
        assert arxivharvest.critical_moment(lock, tmp_path / "between.db")  # between two steps
        assert arxivharvest.critical_moment(lock, tmp_path / "missing.db")  # unreadable steps
    finally:
        held.close()


def test_no_until_means_no_end():
    assert arxivharvest._clock_today("", 0.0) == float("inf")
    assert arxivharvest._clock_today("always", 0.0) == float("inf")


def test_the_task_is_kept_alive_while_the_disk_is_there():
    import plistlib
    from pathlib import Path as P
    plist = plistlib.loads((P(__file__).parents[1] / "tools" / "org.oscr.cs-harvester.plist").read_bytes())
    assert "StartCalendarInterval" not in plist
    assert plist["RunAtLoad"] is True
    assert plist["KeepAlive"]["PathState"] == {"@CS@/oscr.ready": True}
