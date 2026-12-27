"""`oscr journals pick`: the papers a reviewer can judge without waiting for the authors."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import httpx
import pytest
from test_findings import harvest  # noqa: F401  (the fixture: one EEG paper, one script, one aligned pair)

from oscr import align, db, findings, journalspick
from oscr.net import Cache, Response
from oscr.sources import europepmc

MIT = ("MIT License\n\nCopyright (c) 2026\n\nPermission is hereby granted, free of charge, to any person obtaining a copy "
       "of this software and associated documentation files (the \"Software\"), to deal in the Software without "
       "restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, "
       "sublicense, and/or sell copies of the Software.\n")
CODE = """import mne
from scipy import stats
raw.filter(0.1, 40.)
raw.resample(250)
epochs = mne.Epochs(raw, events, tmin=-0.2, tmax=0.8, baseline=(-0.2, 0))
"""
JATS = """<?xml version="1.0"?><article><body><sec><title>Methods</title>
<p>EEG was band-pass filtered between 0.1 and 40 Hz with an FIR filter, resampled to 250 Hz, and epochs were extracted
from -200 to 800 ms around stimulus onset with the mne Epochs class, with a baseline from -200 to 0 ms.</p>
<p>Statistical analysis: conditions were compared with a cluster-based permutation test (1000 permutations, alpha = 0.05)
and with a paired t-test, corrected for multiple comparisons.</p>
</sec></body></article>"""


def paper(con, cache, n: int, *, journal: str = "NeuroImage", licence: str = "cc by", owner: str = ""):
    """One paper that passes every rule."""
    aid, doi, repo = f"PMC{n}", f"10.1/p{n}", f"github.com/{owner or f'lab{n}'}/code{n}"
    db.save_article(con, {"id": aid, "doi": doi, "pmcid": aid, "fulltext_id": aid, "published": "2025-03-01"})
    con.execute("UPDATE article SET type = 'research-article', license = ?, journal = ?, title = ?, on_topic = 'yes' "
                "WHERE id = ?", (licence, journal, f"Paper {n}", aid))
    con.execute("INSERT INTO repository (repo, url, host, kind, state, license, redistributable) "
                "VALUES (?, ?, 'github.com', 'repo', 'alive', 'MIT', 'yes')", (repo, f"https://{repo}"))
    con.execute("INSERT INTO link (article_id, repo, url, host, kind, role, confidence, found_by) "
                "VALUES (?, ?, ?, 'github.com', 'repo', 'code', 'high', 't')", (aid, repo, f"https://{repo}"))
    for path, language, kind, text in (("pre.py", "Python", "script", CODE), ("stats.py", "Python", "script", "import mne\n"),
                                       ("README.md", "", "doc", "# How to run\n"), ("LICENSE", "", "doc", MIT)):
        con.execute("INSERT INTO file (repo, path, language, kind, lines, text) VALUES (?, ?, ?, ?, ?, ?)",
                    (repo, path, language, kind, text.count("\n"), text))
    con.execute("INSERT INTO paper_category (article_id, facet, value, confidence) VALUES (?, 'modality', 'eeg', 0.9)", (aid,))
    con.execute("INSERT INTO paper_author (article_id, position, name, family, orcid) VALUES (?, 1, 'A B', ?, "
                "'0000-0002-1825-0097')", (aid, f"B{n}"))
    db.save_alignment(con, aid, [align.Pair(1, 0, "Methods", repo, "pre.py", 3, 5, "", 0.8, ("filter",))], align.METHOD)
    Cache(cache).write(f"{europepmc.BASE}/{aid}/fullTextXML", Response(url="u", status=200, text=JATS))
    return aid, doi, repo


@pytest.fixture
def stock(harvest):  # noqa: F811
    path, cache = harvest
    con = db.open_db(path)
    yield con, path, cache
    con.close()


def picked(stock, tmp_path, **options):
    con, path, cache = stock
    con.commit()
    out, source = findings.open_out(tmp_path / "f.db"), findings.open_source(path)
    findings.run(source, out, cache, modalities=[])
    counts = journalspick.pick(out, source, cache, tmp_path / "picked", report=lambda m: None, **options)
    out.close()
    source.close()
    rows = list(csv.DictReader((tmp_path / "picked" / "picked.csv").open()))
    return counts, rows


def test_a_paper_that_answers_by_itself_is_picked_with_its_dossier_and_its_sheet(stock, tmp_path):
    con, _, cache = stock
    paper(con, cache, 2)
    counts, rows = picked(stock, tmp_path)
    assert counts["picked"] == 1 and [r["doi"] for r in rows] == ["10.1/p2"]
    # The fixture's own paper has no licence: turned away, with the reason counted.
    assert counts["rejected"] == {"paper not under CC BY or CC0": 1}
    r = rows[0]
    assert r["language"] == "Python" and int(r["matches"]) >= 3 and int(r["scripts"]) == 2
    d = json.loads((tmp_path / "picked" / r["file"]).read_text())
    assert d["paper"]["doi"] == "10.1/p2" and d["profile"]["languages"] == ["Python"]
    assert next(c for c in d["cards"] if c["type"] == "method")["paragraphs"]
    # The key (what the machine itself decided) is written apart: it never goes to a reviewer.
    assert (tmp_path / "picked" / r["file"]).with_suffix(".key.json").exists()


@pytest.mark.parametrize(("sql", "why"), [
    ("UPDATE article SET license = 'cc by-nc' WHERE id = 'PMC2'", "paper not under CC BY or CC0"),
    ("UPDATE article SET license = 'cc by-nd' WHERE id = 'PMC2'", "paper not under CC BY or CC0"),
    ("UPDATE article SET type = 'review-article' WHERE id = 'PMC2'", "not a research article"),
    ("UPDATE article SET published = '2019-01-01' WHERE id = 'PMC2'", "published before 2021-01-01"),
    ("UPDATE article SET withdrawn = 1 WHERE id = 'PMC2'", "out of the registry"),
    ("INSERT INTO integrity_notice (article_id, kind) VALUES ('PMC2', 'concern')", "retraction, concern or correction"),
    ("UPDATE repository SET state = 'dead'", "a code repository is not online"),
    ("DELETE FROM file WHERE path = 'README.md'", "no README"),
    ("UPDATE file SET lines = 90000 WHERE path = 'pre.py'", "too little or too much code to read"),
    ("UPDATE file SET language = 'C++'", "code in another language"),
    ("INSERT INTO withheld (scope, article_id, created_at) VALUES ('map', 'PMC2', 1)", "withheld at a removal request"),
])
def test_each_rule_turns_a_paper_away(stock, tmp_path, sql, why):
    con, _, cache = stock
    paper(con, cache, 2)
    con.execute(sql)
    counts, rows = picked(stock, tmp_path)
    assert rows == [] and counts["rejected"].get(why)


def test_code_without_a_licence_is_reviewed_where_it_is_and_ranked_lower(stock, tmp_path):
    con, _, cache = stock
    paper(con, cache, 2)
    paper(con, cache, 3)
    con.execute("DELETE FROM file WHERE path = 'LICENSE' AND repo LIKE '%code2'")
    _, rows = picked(stock, tmp_path)
    assert [(r["doi"], r["reusable"]) for r in rows] == [("10.1/p3", "True"), ("10.1/p2", "False")]


@pytest.mark.parametrize(("url", "asked", "ok"), [("/10.5281/zenodo.1", "https://doi.org/10.5281/zenodo.1", True),
                                                  ("https://github.com/x/gone", "https://github.com/x/gone", False),
                                                  ("http://host:port/", "", False)])
def test_whether_a_repository_answers_now(stock, url, asked, ok):
    con, _, _ = stock
    con.execute("INSERT INTO repository (repo, url, host, kind) VALUES ('r', ?, '', 'repo')", (url,))
    seen = []

    def answer(request):
        seen.append(str(request.url))
        return httpx.Response(404 if "gone" in str(request.url) else 403)  # 403: a refusal to a robot
    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        assert journalspick.online("r", con, http) is ok
    assert seen == ([asked] if asked else [])


@pytest.mark.parametrize(("slow", "ok"), [(journalspick.TRIES - 1, True), (journalspick.TRIES, False)])
def test_a_slow_answer_is_no_absence(stock, slow, ok):
    con, _, _ = stock
    con.execute("INSERT INTO repository (repo, url, host, kind) VALUES ('r', 'https://zenodo.org/1', '', 'repo')")
    left = [slow]

    def answer(request):
        left[0] -= 1
        if left[0] >= 0:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200)
    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        assert journalspick.online("r", con, http) is ok


def test_a_toolbox_several_papers_link_to_is_not_a_papers_own_code(stock, tmp_path):
    con, _, cache = stock
    _, _, repo = paper(con, cache, 2)
    con.execute("INSERT INTO link (article_id, repo, url, host, kind, role, confidence, found_by) "
                "VALUES ('PMC1', ?, '', 'github.com', 'repo', 'code', 'high', 't')", (repo,))
    counts, _ = picked(stock, tmp_path)
    assert counts["picked"] == 0 and counts["rejected"]["code shared by several papers"] == 1


def test_an_editors_paper_and_a_paper_already_held_are_left_out(stock, tmp_path):
    con, _, cache = stock
    paper(con, cache, 2)
    counts, _ = picked(stock, tmp_path, editors=frozenset({"0000-0002-1825-0097"}))
    assert counts["rejected"]["an editor is an author"] == 1
    counts, _ = picked(stock, tmp_path, skip=frozenset({"10.1/p2"}))
    assert counts["rejected"]["already in the journals"] == 1


def test_a_repository_gone_since_is_replaced_by_the_next_paper(stock, tmp_path):
    con, _, cache = stock
    paper(con, cache, 2)
    paper(con, cache, 3)
    counts, rows = picked(stock, tmp_path, size=1, alive=lambda repo: "code2" not in repo)
    assert [r["doi"] for r in rows] == ["10.1/p3"] and counts["rejected"]["repository gone since it was read"] == 1


def test_no_journal_and_no_lab_takes_the_whole_list():
    def p(n, journal, lab, score, language="Python"):
        return {"doi": f"10.1/{n:03}", "journal": journal, "lab": lab, "language": language, "last_author": f"a{n}", "score": score}
    many = [p(n, "A", f"lab{n}", 50) for n in range(40)] + [p(100 + n, f"J{n}", f"other{n}", 10, "MATLAB") for n in range(40)]
    ten = journalspick.spread(many, 20)
    assert len(ten) == 20 and sum(x["journal"] == "A" for x in ten) <= 6  # 15 % of 20, widened by the languages' share
    # The shares give way when nothing else is left; the lab's limit never does.
    assert len(journalspick.spread([p(n, "A", f"lab{n}", 5) for n in range(10)], 10)) == 10
    assert len(journalspick.spread([p(n, f"J{n}", "one", 5) for n in range(10)], 10)) == journalspick.MAX_PER_LAB


@pytest.mark.parametrize(("licence", "ok"), [("cc by", True), ("CC-BY-4.0", True), ("cc0", True), ("CC0 1.0", True),
                                             ("cc by-nc", False), ("cc-by-nc-nd", False), ("cc by-sa", False), ("", False)])
def test_open_licence_is_cc_by_or_cc0_only(licence, ok):
    assert journalspick.open_licence(licence) is ok


def test_the_languages_are_the_forms():
    form = json.loads((Path(__file__).resolve().parent.parent / "journals/ui/application.json").read_text())
    assert tuple(form["languages"]) == journalspick.READABLE


def test_a_paper_processed_in_python_and_tested_in_r_needs_both(stock, tmp_path):
    con, _, cache = stock
    paper(con, cache, 2)
    repo = con.execute("SELECT repo FROM link WHERE article_id = 'PMC2'").fetchone()[0]
    con.execute("INSERT INTO file (repo, path, language, kind, lines, text) VALUES (?, 'stats.R', 'R', 'script', 900, 'library(lme4)')", (repo,))
    _, rows = picked(stock, tmp_path)
    assert rows[0]["language"] == "Python R" and rows[0]["languages"] == "R Python"
    assert json.loads((tmp_path / "picked" / rows[0]["file"]).read_text())["profile"]["language"] == "Python R"
