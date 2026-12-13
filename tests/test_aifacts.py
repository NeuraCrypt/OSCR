"""What the registry says of an AI paper's code (oscr/aifacts.py): the promise of code and what became
of it, the time to code, and the Hugging Face models and datasets. No test reaches the network."""
import json
import xml.etree.ElementTree as ET

from test_aipaper import Venues

from oscr import aifacts, db, net
from oscr import jatsbuild as jb


def jats(*paragraphs: str, footnote: str = "") -> str:
    art, body, _ = jb.new_article()
    for t in paragraphs:
        ET.SubElement(body, "p").text = t
    if footnote:
        ET.SubElement(ET.SubElement(body, "p"), "fn").text = footnote
    return jb.to_string(art)


def test_a_promise_is_found_and_a_fact_is_not_one():
    assert aifacts.promise(jats("Our method is fast.", "Code and models will be made publicly available upon acceptance."))\
        .startswith("Code and models will be made publicly available")
    assert aifacts.promise(jats("We will release the code soon.")) == "We will release the code soon."
    assert aifacts.promise(jats("Results.", footnote="The implementation is coming soon.")) == "The implementation is coming soon."
    # Code available now, code released by others, and a future with no code: no promise.
    assert aifacts.promise(jats("Code is available at https://github.com/a/b.")) == ""
    assert aifacts.promise(jats("The code of [3] has been released by its authors.")) == ""
    assert aifacts.promise(jats("We will release a longer version of this paper.")) == ""
    assert aifacts.promise(None) == ""


def paper(con, status: str, v1: str = "2025-01-10"):
    db.save_article(con, {"id": "doi:10.48550/arxiv.1", "doi": "10.48550/arxiv.1", "title": "T"})
    con.execute("UPDATE article SET status = ? WHERE id = 'doi:10.48550/arxiv.1'", (status,))
    con.execute("INSERT INTO arxiv_record (article_id, arxiv_id, created, fetched_at) VALUES "
                "('doi:10.48550/arxiv.1', '2501.00001', ?, 0)", (v1,))


def code_link(con, repo: str, state: str = "alive", created: str = "", commit_date: str = ""):
    con.execute("INSERT INTO repository (repo, url, host, kind, state, created, commit_date) VALUES (?,?,?,?,?,?,?)",
                (repo, "https://" + repo, "github.com", "forge", state, created, commit_date))
    con.execute("INSERT INTO link (article_id, repo, url, host, kind, role, confidence, found_by) VALUES "
                "('doi:10.48550/arxiv.1', ?, ?, 'github.com', 'forge', 'code', 0.9, 'text')", (repo, "https://" + repo))


def test_what_became_of_the_promise_and_the_time_to_code(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    con = db.open_db(tmp_path / "cs.db")
    paper(con, "code_empty")
    code_link(con, "github.com/a/b", commit_date="2025-03-01T10:00:00Z")
    client = Venues(tmp_path, {"https://api.github.com/repos/a/b": {"created_at": "2025-02-09T08:00:00Z"}})
    f = aifacts.compute(con, client, "doi:10.48550/arxiv.1", jats("Code will be released."))
    assert f["promise_state"] == "empty" and f["repo"] == "github.com/a/b"
    assert (f["repo_created"], f["days_to_code"], f["days_to_last_commit"]) == ("2025-02-09", 30, 50)
    # The creation day is kept on the repository: GitHub is not asked again.
    assert con.execute("SELECT created FROM repository").fetchone()[0] == "2025-02-09"
    client.asked.clear()
    aifacts.compute(con, client, "doi:10.48550/arxiv.1", jats("Code will be released."))
    assert client.asked == []
    row = con.execute("SELECT * FROM ai_fact").fetchone()
    assert row["promise_state"] == "empty" and row["days_to_code"] == 30


def test_a_promise_without_any_repository_is_missing(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    paper(con, "none")
    f = aifacts.compute(con, None, "doi:10.48550/arxiv.1", jats("Our code will be open-sourced."))
    assert f["promise_state"] == "missing" and f["repo"] == "" and f["days_to_code"] is None
    paper_without = aifacts.compute(con, None, "doi:10.48550/arxiv.1", jats("Nothing promised."))
    assert paper_without["promise"] == "" and paper_without["promise_state"] == ""


def test_hugging_face_models_and_datasets_citing_the_paper(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    paper(con, "code_verified")
    models = [{"id": f"lab/model-{i}"} for i in range(25)]
    client = Venues(tmp_path, {aifacts.HF_API + "models": models, aifacts.HF_API + "datasets": [{"id": "lab/data"}]})
    counts = aifacts.hf_pass(con, client, report=lambda m: None)
    assert counts == {"asked": 1, "with_models": 1, "with_datasets": 1}
    row = con.execute("SELECT * FROM ai_fact").fetchone()
    assert row["hf_models"] == 25 and len(json.loads(row["hf_model_names"])) == aifacts.TOP
    assert row["hf_datasets"] == 1 and json.loads(row["hf_dataset_names"]) == ["lab/data"]
    # Asked again only after a month; a later compute keeps these columns.
    assert aifacts.hf_due(con, 10) == []
    aifacts.compute(con, None, "doi:10.48550/arxiv.1", jats("x"))
    assert con.execute("SELECT hf_models FROM ai_fact").fetchone()[0] == 25


def test_hugging_face_silent_leaves_the_paper_due(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    paper(con, "none")
    counts = aifacts.hf_pass(con, Venues(tmp_path, {}), report=lambda m: None)
    assert counts["asked"] == 0 and aifacts.hf_due(con, 10) == [("doi:10.48550/arxiv.1", "2501.00001")]


def test_the_public_database_waits_for_phase_8():
    from oscr import catalog
    assert "ai_fact" in catalog.PUBLIC_DB_DROPPED


README = """# DeepThing
Pretrained weights are on https://huggingface.co/alice/deepthing.

Download the dataset with `scripts/get_data.sh` before training.

```
pip install -r requirements.txt
python train.py --config configs/base.yaml
```
"""


def test_the_reproducibility_facts_of_a_repository(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    files = ["README.md", "LICENSE", "requirements.txt", "train.py", "configs/base.yaml", "tests/test_model.py"]
    con.execute("INSERT INTO repository (repo, url, host, kind, state, license, files) VALUES "
                "('github.com/a/b', 'u', 'github.com', 'forge', 'alive', 'MIT', ?)", (json.dumps(files),))
    db.save_contents(con, "github.com/a/b", "c", [
        {"path": "README.md", "kind": "doc", "text": README},
        {"path": "train.py", "kind": "script", "text": "import torch\ntorch.manual_seed(0)\n"}])
    r = aifacts.reproducibility(con, "github.com/a/b")
    assert set(r) == set(aifacts.REPRO_KEYS) and all(r.values()), r
    # A bare repository: none of them.
    con.execute("INSERT INTO repository (repo, url, host, kind, state, files) VALUES "
                "('github.com/a/c', 'u', 'github.com', 'forge', 'alive', '[\"main.py\"]')")
    db.save_contents(con, "github.com/a/c", "c", [{"path": "main.py", "kind": "script", "text": "print(1)\n"}])
    assert not any(aifacts.reproducibility(con, "github.com/a/c").values())


def test_the_score_is_written_with_the_paper(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    paper(con, "code_verified")
    code_link(con, "github.com/a/b", created="2025-01-01")
    con.execute("UPDATE repository SET files = ?, license = 'MIT'", (json.dumps(["LICENSE", "setup.py", "x.py"]),))
    f = aifacts.compute(con, None, "doi:10.48550/arxiv.1", jats("x"))
    assert f["repro_score"] == 2 and f["repro"]["environment"] and f["repro"]["license"]
    row = con.execute("SELECT repro, repro_score FROM ai_fact").fetchone()
    assert row["repro_score"] == 2 and json.loads(row["repro"])["environment"] is True
