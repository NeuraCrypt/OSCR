"""Papers with Code's frozen links checked again (oscr/pwc.py). No test reaches Hugging Face or a forge."""
import json

from oscr import db, pwc

ROWS = [
    {"paper_arxiv_id": "1706.03762", "paper_title": "Attention Is All You Need", "repo_url": "https://github.com/tensorflow/tensor2tensor",
     "is_official": True, "mentioned_in_paper": True, "mentioned_in_github": False, "framework": "tf"},
    {"paper_arxiv_id": "2001.00001v2", "repo_url": "https://github.com/gone/away", "is_official": "True"},
    {"paper_arxiv_id": "2001.00002", "repo_url": "https://github.com/gone/away", "is_official": False},
    {"paper_arxiv_id": "hep-th/9901001", "repo_url": "https://gitlab.com/old/thing", "is_official": 0},
    {"paper_arxiv_id": "", "repo_url": "https://github.com/no/paper"},
    {"paper_arxiv_id": "2101.00003", "repo_url": "https://example.org/not-a-forge"},
]


def test_the_year_of_an_arxiv_id():
    assert pwc.year_of("1706.03762") == 2017 and pwc.year_of("2501.01234") == 2025
    assert pwc.year_of("hep-th/9901001") == 1999 and pwc.year_of("cs/0112017") == 2001
    assert pwc.year_of("nonsense") is None


def test_the_import_keeps_forge_links_with_an_arxiv_id(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    assert pwc.import_rows(con, ROWS) == {"read": 6, "kept": 4, "skipped": 2}
    r = con.execute("SELECT * FROM pwc_link WHERE arxiv_id = '1706.03762'").fetchone()
    assert r["repo"] == "github.com/tensorflow/tensor2tensor" and r["is_official"] == 1 and r["year"] == 2017
    assert r["framework"] == "tf" and r["title"] == "Attention Is All You Need"
    assert con.execute("SELECT is_official FROM pwc_link WHERE arxiv_id = '2001.00001'").fetchone()[0] == 1
    # Imported again: the check stays.
    con.execute("UPDATE pwc_link SET state = 'alive', checked_at = 1")
    pwc.import_rows(con, ROWS)
    assert {r[0] for r in con.execute("SELECT state FROM pwc_link")} == {"alive"}


def test_a_local_file_in_every_format(tmp_path):
    import gzip

    import pyarrow as pa
    import pyarrow.parquet as pq
    (tmp_path / "l.json").write_text(json.dumps(ROWS))
    (tmp_path / "l.jsonl.gz").write_bytes(gzip.compress("\n".join(json.dumps(r) for r in ROWS).encode()))
    pq.write_table(pa.Table.from_pylist([{k: str(v) for k, v in r.items()} for r in ROWS]), tmp_path / "l.parquet")
    for name in ("l.json", "l.jsonl.gz", "l.parquet"):
        assert len(list(pwc.read_file(tmp_path / name))) == 6, name


def test_each_repository_is_checked_once_and_a_network_failure_says_nothing(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    pwc.import_rows(con, ROWS)
    asked = []
    answers = {"github.com/gone/away": ("dead", ""), "github.com/tensorflow/tensor2tensor": ("alive", "a" * 40),
               "gitlab.com/old/thing": ("unreachable", "")}

    def probe(url):
        from oscr import links
        repo = links.normalize(url).repo
        asked.append(repo)
        return answers[repo]
    counts = pwc.check(con, probe=probe, sleep=lambda s: None, report=lambda m: None)
    assert counts == {"checked": 2, "alive": 1, "dead": 1, "unreachable": 1}
    assert sorted(asked) == sorted(answers)
    # Official links first.
    assert asked[0] in ("github.com/gone/away", "github.com/tensorflow/tensor2tensor")
    # The unreachable one stays due; the others not before 90 days.
    assert pwc.due(con, 10) == [("gitlab.com/old/thing", "https://gitlab.com/old/thing")]
    assert {r[0] for r in con.execute("SELECT state FROM pwc_link WHERE repo = 'github.com/gone/away'")} == {"dead"}


def test_the_figures_per_year(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    pwc.import_rows(con, ROWS)
    con.execute("UPDATE pwc_link SET state = 'dead', checked_at = 1 WHERE repo = 'github.com/gone/away'")
    con.execute("UPDATE pwc_link SET state = 'alive', checked_at = 1 WHERE year = 2017")
    by_year = {d["year"]: d for d in pwc.stats(con)}
    assert by_year[2020]["links"] == 2 and by_year[2020]["dead_share"] == 1.0
    assert by_year[2020]["official_dead_share"] == 1.0
    assert by_year[2017]["dead_share"] == 0.0 and by_year[1999]["dead_share"] is None


def test_the_dataset_is_read_from_hugging_faces_parquet_listing(tmp_path):
    import io

    import pyarrow as pa
    import pyarrow.parquet as pq

    from oscr import net
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pylist([{k: str(v) for k, v in r.items()} for r in ROWS[:2]]), buf)

    class HF(net.Client):
        def get(self, url, **kw):
            return net.Response(url=url, status=200, text=json.dumps({"default": {"train": ["https://hf/x.parquet"]}}))

        def download(self, url, max_bytes):
            return buf.getvalue()
    assert [r["paper_arxiv_id"] for r in pwc.fetch(HF())] == ["1706.03762", "2001.00001v2"]
