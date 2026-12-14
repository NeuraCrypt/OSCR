"""OSCR Journals, phase 3: the review dossier of one paper (oscr/dossier.py) and its score."""
from __future__ import annotations

import csv
import json

import pytest
from test_findings import harvest  # noqa: F401  (the fixture: one EEG paper, one script, one aligned pair)

from oscr import dossier, findings


@pytest.fixture
def reviewed(harvest, tmp_path):  # noqa: F811
    path, cache = harvest
    src = findings.open_source(path)
    out = findings.open_out(tmp_path / "f.db")
    findings.run(src, out, cache, modalities=[])
    return src, out, cache


def test_the_dossier_holds_the_cards_and_never_the_finding_ids(reviewed):
    src, out, cache = reviewed
    d, key = dossier.build(out, src, cache, "10.1/EEG")
    assert d["format"] == dossier.FORMAT and d["method"] == findings.METHOD
    assert d["paper"]["doi"] == "10.1/EEG"
    gap = [c for c in d["cards"] if c["machine"]["verdict"] == "gap"]
    assert len(gap) == 1
    c = gap[0]
    assert c["setting"] == "High-pass filter" and c["type"] == "check"
    assert c["paper"]["says"] == "0.1 Hz" and c["code"]["sets"] == "1 Hz"
    assert "0.1 and 40 Hz" in c["paper"]["sentence"]  # the paper's own sentence, its case kept
    assert c["code"]["path"] == "pre.py" and c["code"]["line"] == 2
    assert any(l["n"] == 2 and "raw.filter(1., 40.)" in l["text"] for l in c["code"]["lines"])
    assert [x["id"] for x in d["cards"]] == [f"c{n:02d}" for n in range(1, len(d["cards"]) + 1)]
    # The page never learns which finding a card is: that is the key's, kept in its own file.
    assert all("finding" not in x for x in d["cards"])
    assert set(key["findings"]) == {x["id"] for x in d["cards"]}


def test_the_order_is_drawn_from_the_paper_and_is_the_same_each_time(reviewed):
    src, out, cache = reviewed
    a, _ = dossier.build(out, src, cache, "10.1/eeg")
    b, _ = dossier.build(out, src, cache, "10.1/eeg")
    assert [c["setting"] for c in a["cards"]] == [c["setting"] for c in b["cards"]]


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


def test_score_and_coverage():
    d = {"cards": [
        {"id": "c01", "type": "check", "weight": 1}, {"id": "c02", "type": "check", "weight": 3},
        {"id": "c03", "type": "check", "weight": 1}, {"id": "c04", "type": "undocumented", "weight": 1}]}
    # "cannot tell" lowers the coverage, never the score; an undocumented card is not in the score.
    s = dossier.score(d, {"c01": "yes", "c02": "no", "c03": "cannot_tell", "c04": "no"})
    assert s == {"score": 25, "coverage": 80, "checked": 4, "of": 5}
    assert dossier.score(d, {})["score"] is None
    # With the key, the control cards (other papers) leave the paper's score.
    key = {"controls": {"c02": "yes"}}
    assert dossier.score(d, {"c01": "yes", "c02": "no"}, key)["score"] == 100
    assert dossier.controls_passed(key, {"c02": "no"}) == {"right": 0, "wrong": 1, "cannot_tell": 0}


def test_control_cards_come_from_labelled_findings_of_other_papers(reviewed, tmp_path):
    src, out, cache = reviewed
    # The only paper of the fixture plays "another paper": its labelled gap becomes a control of a
    # paper that has a finding of its own (copied under another DOI).
    gap = out.execute("SELECT * FROM finding WHERE verdict = 'gap'").fetchone()
    sheet = tmp_path / "labels.csv"
    with sheet.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["finding", "doi", "verdict", "label"])
        w.writeheader()
        w.writerow({"finding": gap["id"], "doi": "10.1/eeg", "verdict": "gap", "label": "right"})
    cols = [r[1] for r in out.execute("PRAGMA table_info(finding)") if r[1] != "id"]
    out.execute(f"INSERT INTO finding ({', '.join(cols)}) SELECT {', '.join('?' if c == 'doi' else c for c in cols)} "
                "FROM finding WHERE verdict = 'match' LIMIT 1", ("10.2/other",))
    out.commit()
    d, key = dossier.build(out, src, cache, "10.2/other", sheet)
    assert len(key["controls"]) == 1
    cid, truth = next(iter(key["controls"].items()))
    assert truth == "no"  # a right gap: the code does not do what the paper says
    control = next(c for c in d["cards"] if c["id"] == cid)
    assert control["machine"]["verdict"] == "gap"  # its own reading, like any card: nothing tells it apart
    p, k = dossier.write(d, key, tmp_path / "out" / "d.json")
    assert "controls" not in p.read_text() and json.loads(k.read_text())["controls"] == key["controls"]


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
