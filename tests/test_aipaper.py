"""The record of an AI paper (oscr/aipaper.py): its arXiv areas, where it was published (the authors'
words, Crossref, DBLP), and the AI tools found in its code. No test reaches the network."""
import json
from pathlib import Path

from test_arxiv import FIX, FakeClient, options

from oscr import aipaper, arxivharvest, db, enrich, net, repofeatures
from oscr.sources import arxiv

# ── the areas ─────────────────────────────────────────────────────────────

def test_a_paper_in_a_harvested_category_is_on_topic_with_every_area():
    r = aipaper.classify(["cs.CV", "cs.LG"], ("cs.LG", "cs.AI"))
    assert r["on_topic"]["values"][0]["value"] == "yes"
    assert [v["value"] for v in r[aipaper.FACET]["values"]] == ["cs.CV", "cs.LG"]
    assert r[aipaper.FACET]["values"][0]["reasons"] == ["primary arXiv category"]
    assert aipaper.classify(["math.PR"], ("cs.LG",))["on_topic"]["values"][0]["value"] == "no"
    assert aipaper.area_name("cs.CL") == "Computation and Language"
    assert aipaper.area_name("cs.XX") == "cs.XX"


def test_the_harvested_categories_come_from_the_setting(monkeypatch):
    monkeypatch.setenv("OSCR_ARXIV_CATEGORIES", "cs.RO, cs.SE")
    assert aipaper.harvested_categories() == ("cs.RO", "cs.SE")
    monkeypatch.delenv("OSCR_ARXIV_CATEGORIES")
    assert aipaper.harvested_categories() == arxiv.WAVE_1


def test_an_arxiv_paper_is_classified_by_its_categories_not_by_the_neuroscience_rules(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    db.save_article(con, {"id": "doi:10.48550/arxiv.1", "title": "Spiking neurons in a transformer",
                          "doi": "10.48550/arxiv.1"})
    con.execute("INSERT INTO arxiv_record (article_id, arxiv_id, categories, fetched_at) VALUES (?, '1', ?, 0)",
                ("doi:10.48550/arxiv.1", json.dumps(["cs.NE", "cs.LG"])))
    a = con.execute("SELECT * FROM article").fetchone()
    result = enrich._classify(con, a["id"], a, {}, 1.0)
    assert result["on_topic"]["values"][0]["value"] == "yes"
    assert con.execute("SELECT on_topic FROM article").fetchone()[0] == "yes"
    rows = {(r["facet"], r["value"]) for r in con.execute("SELECT facet, value FROM paper_category")}
    assert rows == {("on_topic", "yes"), ("arxiv_area", "cs.NE"), ("arxiv_area", "cs.LG")}
    # The owner's label still wins.
    con.execute("INSERT INTO paper_category (article_id, facet, value, method) VALUES (?, 'on_topic', 'no', 'owner')",
                (a["id"],))
    enrich._classify(con, a["id"], a, {}, 2.0)
    assert con.execute("SELECT on_topic FROM article").fetchone()[0] == "no"


# ── the venue, from the authors' words ───────────────────────────────────

def test_the_comments_name_the_venue_its_year_and_how_sure_it_is():
    cases = {
        "Accepted at NeurIPS 2024. 12 pages": ("NeurIPS", 2024, "accepted", "conference"),
        "CVPR'23 camera ready, code at github": ("CVPR", 2023, "accepted", "conference"),
        "To appear in ICLR2025": ("ICLR", 2025, "accepted", "conference"),
        "Published in Transactions on Machine Learning Research (09/2024)": ("TMLR", 2024, "accepted", "journal"),
        "ICML 2024 Workshop on Foundation Models": ("ICML", 2024, "workshop", "conference"),
        "Under review at ICLR 2026": ("ICLR", 2026, "submitted", "conference"),
        "Accepted to Findings of EMNLP 2024": ("Findings of EMNLP", 2024, "accepted", "conference"),
        "NeurIPS 2024 Datasets and Benchmarks Track": ("NeurIPS Datasets and Benchmarks", 2024, "accepted", "conference"),
        "Accepted by ACL 2025 main conference": ("ACL", 2025, "accepted", "conference"),
    }
    for text, (venue, year, status, kind) in cases.items():
        v = aipaper.from_text(text)
        assert v is not None, text
        assert (v.venue, v.year, v.status, v.kind, v.source) == (venue, year, status, kind, "comments"), text


def test_a_comment_without_a_venue_or_only_a_mention_gives_nothing():
    assert aipaper.from_text("15 pages, 6 figures") is None
    assert aipaper.from_text("") is None
    # A venue named without a year nor a word of acceptance is not a claim ("we compare to ICML baselines").
    assert aipaper.from_text("Extends the baselines used by the NeurIPS community") is None


def test_the_accepted_venue_wins_over_an_earlier_workshop():
    v = aipaper.from_text("Earlier version at the ICML 2023 workshop; accepted at NeurIPS 2024")
    assert (v.venue, v.status, v.year) == ("NeurIPS", "accepted", 2024)


def test_the_journal_reference_is_a_publication():
    v = aipaper.from_text("Accepted at NeurIPS 2025", "Proceedings of ICML 2024, PMLR 235:1-20")
    assert (v.venue, v.year, v.status, v.source) == ("ICML", 2024, "published", "journal_ref")
    v = aipaper.from_text("", "Journal of Obscure Results 12 (2023) 4-9")
    assert (v.venue, v.year, v.status, v.kind) == ("Journal of Obscure Results", 2023, "published", "")


# ── the venue, from Crossref and DBLP ────────────────────────────────────

class Venues(net.Client):
    def __init__(self, tmp: Path, answers: dict[str, object]):
        super().__init__(net.Cache(tmp / "cache"))
        self.answers = answers
        self.asked: list[str] = []

    def get(self, url, *, params=None, ttl_s=None, headers=None, method="GET", patient=True):
        self.asked.append(url)
        for prefix, body in self.answers.items():
            if url.startswith(prefix):
                return net.Response(url=url, status=200, text=json.dumps(body))
        return net.Response(url=url, status=404, text="")


def dblp_hits(*infos):
    return {"result": {"hits": {"hit": [{"info": i} for i in infos]}}}


ATTENTION = {"title": "Attention Is All You Need.", "venue": "NIPS", "year": "2017",
             "type": "Conference and Workshop Papers", "doi": "10.5555/3295222.3295349",
             "key": "conf/nips/VaswaniSPUJGKP17",
             "authors": {"author": [{"text": "Ashish Vaswani"}, {"text": "Noam Shazeer"}]}}
CORR = dict(ATTENTION, venue="CoRR", type="Informal and Other Publications", key="journals/corr/VaswaniSPUJGKP17")


def test_dblp_finds_the_published_version_and_skips_its_arxiv_copy(tmp_path):
    client = Venues(tmp_path, {aipaper.DBLP: dblp_hits(CORR, ATTENTION)})
    v = aipaper.dblp(client, "Attention is all you need", "Vaswani A")
    assert (v.venue, v.year, v.status, v.source) == ("NeurIPS", 2017, "published", "dblp")
    assert v.published_doi == "10.5555/3295222.3295349" and v.dblp_key == "conf/nips/VaswaniSPUJGKP17"


def test_dblp_needs_the_same_title_and_the_same_first_author(tmp_path):
    client = Venues(tmp_path, {aipaper.DBLP: dblp_hits(ATTENTION)})
    assert aipaper.dblp(client, "Attention is all you need", "Smith J") is None
    assert aipaper.dblp(client, "Attention is almost all you need", "Vaswani A") is None
    only_corr = Venues(tmp_path, {aipaper.DBLP: dblp_hits(CORR)})
    assert aipaper.dblp(only_corr, "Attention is all you need", "Vaswani A") is None


def test_crossref_reads_the_published_doi_the_authors_gave(tmp_path):
    from oscr.sources import metadata
    msg = {"message": {"container-title": ["Transactions on Machine Learning Research"], "type": "journal-article",
                       "published": {"date-parts": [[2024, 5]]}}}
    client = Venues(tmp_path, {metadata.CROSSREF: msg})
    v = aipaper.crossref(client, "10.1/TMLR.X")
    assert (v.venue, v.kind, v.year, v.source, v.published_doi) == ("TMLR", "journal", 2024, "crossref", "10.1/tmlr.x")


def test_a_pass_reads_the_authors_words_then_the_network_only_for_what_is_due(tmp_path):
    client = FakeClient(tmp_path, html={"2501.01234v2": (FIX / "page.html").read_text()})
    opts = options(tmp_path)
    con = db.open_db(opts.db)
    arxivharvest.run_pass(con, client, ["cs.LG"], opts, sources=tmp_path / "src", report=lambda m: None)
    rows = {r["article_id"]: r for r in con.execute("SELECT * FROM ai_venue")}
    first = rows["doi:10.48550/arxiv.2501.01234"]
    # The fixture's journal reference says "NeurIPS 2025": published, from the authors' record, no request.
    assert (first["venue"], first["year"], first["status"], first["source"]) == ("NeurIPS", 2025, "published", "journal_ref")
    assert not any("dblp" in u or "crossref" in u for u in client.asked)
    # The network pass skips it (a publication is settled) and asks DBLP about the others, once a month.
    due = aipaper.due(con, 10)
    assert "doi:10.48550/arxiv.2501.01234" not in due and due
    found = dict(ATTENTION, title=con.execute("SELECT title FROM article WHERE id = ?", (due[0],)).fetchone()[0])
    first_author = aipaper._first_author(con, due[0])
    found["authors"] = {"author": [{"text": first_author.split()[0] + " 0001"}]}
    net_client = Venues(tmp_path, {aipaper.DBLP: dblp_hits(found)})
    counts = aipaper.venues_pass(con, net_client, limit=10, report=lambda m: None)
    assert counts["asked"] == len(due) and counts["published"] >= 1
    row = con.execute("SELECT * FROM ai_venue WHERE article_id = ?", (due[0],)).fetchone()
    assert (row["source"], row["venue"]) == ("dblp", "NeurIPS")
    assert aipaper.due(con, 10) == []
    # A new version's comments never undo what the network found.
    assert aipaper.from_record(con, due[0]) is None
    assert con.execute("SELECT source FROM ai_venue WHERE article_id = ?", (due[0],)).fetchone()[0] == "dblp"


def test_the_public_database_waits_for_phase_8():
    from oscr import catalog
    assert "ai_venue" in catalog.PUBLIC_DB_DROPPED


# ── the AI tools in the code ─────────────────────────────────────────────

def test_the_ai_tools_are_found_in_the_scripts():
    script = ("import torch\nfrom transformers import AutoModel\nfrom peft import LoraConfig\nimport wandb\n"
              "from datasets import load_dataset\nimport hydra\nfrom vllm import LLM\nimport flash_attn\n")
    found = {t["tool"] for t in repofeatures.detect_tools([("train.py", "Python", script)])}
    assert {"pytorch", "transformers", "peft", "wandb", "hf-datasets", "hydra", "vllm", "flash-attn"} <= found


def test_the_vocabulary_stays_consistent():
    assert repofeatures.check_vocabulary(repofeatures.vocabulary()) == []


def test_a_journal_reference_the_vocabulary_does_not_know():
    cases = {
        "In2021 International Joint Conference on Neural Networks": ("IJCNN", 2021),
        "In 2022 IEEE Conference on Decision and Control, pp 1-8": ("IEEE Conference on Decision and Control", 2022),
        "Ann. Statist. 52 (2024) 1-30": ("Ann. Statist", 2024),
        "SIAM Journal on Scientific Computing 46 (2024)": ("SIAM Journal on Scientific Computing", 2024),
    }
    for ref, (venue, year) in cases.items():
        v = aipaper.from_text("", ref)
        assert (v.venue, v.year, v.status) == (venue, year, "published"), ref
    # A first piece that names no journal: the whole reference.
    assert aipaper.from_text("", "Maier, Schmidt and Lee, unpublished").venue == "Maier, Schmidt and Lee, unpublished"


def test_the_venues_pass_reads_the_authors_words_again_first(tmp_path):
    con = db.open_db(tmp_path / "cs.db")
    db.save_article(con, {"id": "doi:10.48550/arxiv.9", "doi": "10.48550/arxiv.9", "title": "T"})
    con.execute("INSERT INTO arxiv_record (article_id, arxiv_id, journal_ref, fetched_at) VALUES "
                "('doi:10.48550/arxiv.9', '9', 'In2021 International Joint Conference on Neural Networks', 0)")
    aipaper.save(con, "doi:10.48550/arxiv.9", aipaper.Venue("In2021 International", "", None, "published", "journal_ref"))
    aipaper.venues_pass(con, Venues(tmp_path, {}), report=lambda m: None)
    assert con.execute("SELECT venue, year FROM ai_venue").fetchone()[:] == ("IJCNN", 2021)
