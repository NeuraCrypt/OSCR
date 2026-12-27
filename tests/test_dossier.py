"""OSCR Journals, phase 3: the review dossier of one paper (oscr/dossier.py) and its score.

The machine checks the values; the human answers questions of judgement (the owner's decision, 2026-12-14)."""
from __future__ import annotations

import json

import pytest
from test_findings import harvest  # noqa: F401  (the fixture: one EEG paper, one script, one aligned pair)

from oscr import dossier, findings, secondread


@pytest.fixture
def reviewed(harvest, tmp_path):  # noqa: F811
    path, cache = harvest
    src = findings.open_source(path)
    out = findings.open_out(tmp_path / "f.db")
    findings.run(src, out, cache, modalities=[])
    return src, out, cache


def test_the_machine_checks_the_values_and_the_human_judges(reviewed):
    src, out, cache = reviewed
    d, key = dossier.build(out, src, cache, "10.1/EEG")
    assert d["format"] == dossier.FORMAT and d["method"] == findings.METHOD and d["paper"]["doi"] == "10.1/EEG"
    gap = [f for f in d["facts"] if f["status"] == "gap"]
    assert len(gap) == 1  # the pair's gap and the paper's not_found of the same values: one fact
    f = gap[0]
    assert f["setting"] == "High-pass filter" and f["paper"]["says"] == "0.1 Hz" and f["code"]["sets"] == "1 Hz"
    assert "0.1 and 40 Hz" in f["paper"]["sentence"]  # the paper's own sentence, its case kept
    assert f["code"]["path"] == "pre.py" and f["code"]["line"] == 2
    assert any(line["n"] == 2 and "raw.filter(1., 40.)" in line["text"] for line in f["code"]["lines"])
    assert f["model"] is None and "not read it yet" in f["model_words"]
    # No question asks a human to compare two numbers: the cards are questions of judgement.
    assert [c["type"] for c in d["cards"]] == ["impact", "missing", "method", "reproducible"]
    assert d["cards"][0]["fact"] == f["id"]
    for c in d["cards"]:
        assert c["options"] and any(o["points"] is None for o in c["options"])  # "I cannot tell"
    assert d["repositories"][0]["repo"] == "github.com/x/y"
    assert [f["path"] for f in d["repositories"][0]["files"]] == ["pre.py"]
    # The page never needs the machine's row numbers: they are the key's, in its own file.
    assert all("finding" not in x for x in d["facts"]) and set(key["facts"]) == {x["id"] for x in d["facts"]}


def test_a_difference_the_local_model_ruled_out_is_not_asked(reviewed):
    src, out, cache = reviewed
    gap = out.execute("SELECT id FROM finding WHERE verdict = 'gap'").fetchone()["id"]
    out.executescript(secondread.SCHEMA)
    ins = "INSERT INTO second_read (finding_id, model, prompt_version, verdict, at) VALUES (?, ?, 'p1', ?, ?)"
    out.execute(ins, (gap, secondread.DEFAULT_MODEL, "same", 1.0))
    out.execute(ins, (gap, "other:1b", "different", 2.0))  # later, but not the default model
    out.commit()
    d, _ = dossier.build(out, src, cache, "10.1/eeg")
    assert "impact" not in [c["type"] for c in d["cards"]]
    assert next(f for f in d["facts"] if f["status"] == "gap")["model"] == "same"


def test_a_paper_without_findings_is_said(reviewed):
    src, out, cache = reviewed
    with pytest.raises(ValueError, match="no finding"):
        dossier.build(out, src, cache, "10.9/none")


def test_email_addresses_in_the_code_are_masked(harvest, tmp_path):  # noqa: F811
    path, cache = harvest
    import sqlite3
    con = sqlite3.connect(path)
    con.execute("UPDATE file SET text = ? WHERE path = 'pre.py'",
                ("import mne\nraw.filter(1., 40.)  # ask jane.doe@example.org\n"
                 "epochs = mne.Epochs(raw, events, tmin=-0.2, tmax=0.8)\n",))
    con.commit()
    con.close()
    src = findings.open_source(path)
    out = findings.open_out(tmp_path / "f.db")
    findings.run(src, out, cache, modalities=[])
    d, _ = dossier.build(out, src, cache, "10.1/eeg")
    assert "jane.doe@example.org" not in json.dumps(d)


def _card(kind, cid):
    c = dossier._card(kind)
    c["id"] = cid
    return c


def test_score_and_coverage():
    d = {"facts": [{"status": "match"}, {"status": "match"}, {"status": "gap"}],
         "cards": [_card("impact", "c01"), _card("missing", "c02"), _card("method", "c03"), _card("reproducible", "c04")]}
    # 2 matches (2 points) + impact "detail" (1 x 0.5) + missing "nothing" (3 x 1) + method "cannot tell" (out)
    # + reproducible "no" (3 x 0): 5.5 of 9 points; 7 of the 10 weights judged.
    s = dossier.score(d, {"c01": "detail", "c02": "nothing", "c03": "cannot_tell", "c04": "no"})
    assert s == {"score": 61, "coverage": 70, "matches": 2, "judged": 7, "of": 10}
    assert dossier.score(d, {"c01": "machine_wrong"})["coverage"] == 0
    assert dossier.score({"facts": [], "cards": []}, {})["score"] is None


def test_the_command_line(harvest, tmp_path, capsys):  # noqa: F811
    from oscr import cli
    path, cache = harvest
    base = ["--db", str(path), "--cache", str(cache), "findings"]
    out = ["--findings-db", str(tmp_path / "f.db")]
    assert cli.main(base + ["run", *out]) == 0
    target = tmp_path / "d.json"
    assert cli.main(base + ["dossier", *out, "--doi", "10.1/eeg", "--out", str(target)]) == 0
    assert json.loads(target.read_text())["format"] == dossier.FORMAT
    assert (tmp_path / "d.key.json").is_file()


def test_the_dossier_names_the_authors_orcid_ids(harvest, tmp_path):  # noqa: F811
    # The online journals let the paper's own authors answer the findings first: by their ORCID iD only.
    import sqlite3
    path, cache = harvest
    con = sqlite3.connect(path)
    con.execute("INSERT INTO paper_author (article_id, position, name, orcid) VALUES ('PMC1', 1, 'A', "
                "'https://orcid.org/0000-0002-1825-0097')")
    con.execute("INSERT INTO paper_author (article_id, position, name, orcid) VALUES ('PMC1', 2, 'B', '')")
    con.execute("INSERT INTO paper_author (article_id, position, name, orcid) VALUES ('PMC1', 3, 'C', "
                "'0000-0002-1825-0097')")
    con.commit()
    con.close()
    src = findings.open_source(path)
    out = findings.open_out(tmp_path / "f.db")
    findings.run(src, out, cache, modalities=[])
    d, _ = dossier.build(out, src, cache, "10.1/eeg")
    assert d["paper"]["authors_orcid"] == ["0000-0002-1825-0097"]


def test_a_value_the_paper_states_is_never_called_undocumented(reviewed):
    src, out, cache = reviewed
    row = dict(out.execute("SELECT * FROM finding WHERE verdict = 'match' AND kind = 'lowpass'").fetchone())
    del row["id"]
    row |= {"verdict": "undocumented", "paper_value": "", "paper_phrase": ""}
    out.execute(f"INSERT INTO finding ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    row |= {"code_value": "99"}
    out.execute(f"INSERT INTO finding ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    d, _ = dossier.build(out, src, cache, "10.1/eeg")
    assert [f["code"]["sets"] for f in d["facts"] if f["status"] == "undocumented"] == ["99 Hz"]


def test_a_second_value_of_a_matched_setting_is_not_shown_as_a_difference(reviewed):
    """The paper gives the amplifier's low-pass, then the analysis's: the code of the second is not compared to the first."""
    src, out, cache = reviewed
    row = dict(out.execute("SELECT * FROM finding WHERE verdict = 'match' AND kind = 'lowpass'").fetchone())
    del row["id"]
    row |= {"verdict": "not_found", "paper_value": "200"}
    out.execute(f"INSERT INTO finding ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    d, _ = dossier.build(out, src, cache, "10.1/eeg")
    f = next(f for f in d["facts"] if f["paper"]["says"] == "200 Hz")
    assert f["status"] == "missing" and f["code"]["sets"] == "" and f["code"]["line"] is None and f["code"]["lines"] == []


def test_half_of_alpha_is_said(reviewed):
    src, out, cache = reviewed
    row = dict(out.execute("SELECT * FROM finding WHERE verdict = 'match' AND kind = 'lowpass'").fetchone())
    del row["id"]
    row |= {"kind": "alpha", "unit": "p", "paper_value": "0.05", "code_value": "0.025"}
    out.execute(f"INSERT INTO finding ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    d, _ = dossier.build(out, src, cache, "10.1/eeg")
    f = next(f for f in d["facts"] if f["paper"]["says"] == "0.05")
    assert f["status"] == "match" and f["words"] == dossier.HALF_ALPHA
