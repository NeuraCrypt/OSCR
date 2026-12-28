"""The AI and computer science papers copied into the main database (oscr/aiimport.py, phase 8)."""
import hashlib
import sqlite3
import time

from oscr import aiimport, catalog, db, entities


def _ai_world(path):
    """An AI harvester's database: one paper with code, its arXiv categories, a repository with two files
    (one with its text), an author, and its on-topic row."""
    con = db.open_db(path)
    now = time.time()
    text = "print('hello')\n"
    con.execute("INSERT INTO article (id, doi, fulltext_id, title, journal, published, source, status, families, "
                "methods, scanned_at, updated_at, on_topic, classified_at) VALUES "
                "('doi:10.48550/arxiv.2612.00001', '10.48550/arxiv.2612.00001', 'arxiv:2612.00001', 'A model', "
                "'arXiv', '2026-12-20', 'arxiv', 'code_verified', '[]', '[]', ?, ?, 'yes', ?)", (now, now, now))
    con.execute("INSERT INTO repository (repo, url, host, kind, state, license, commit_id, n_scripts) VALUES "
                "('github.com/lab/model', 'https://github.com/lab/model', 'github.com', 'forge', 'alive', 'MIT', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 1)")
    con.execute("INSERT INTO link (article_id, repo, url, host, kind, role, confidence, found_by) VALUES "
                "('doi:10.48550/arxiv.2612.00001', 'github.com/lab/model', 'https://github.com/lab/model', 'github.com', "
                "'forge', 'code', 'high', 'text')")
    con.execute("INSERT INTO file (repo, path, language, kind, size, lines, digest, text) VALUES "
                "('github.com/lab/model', 'train.py', 'Python', 'script', ?, 1, ?, ?)",
                (len(text), hashlib.sha256(text.encode()).hexdigest(), text))
    con.execute("INSERT INTO file (repo, path, language, kind, size, lines, digest, text, note) VALUES "
                "('github.com/lab/model', 'weights.bin', '', 'script', 10, NULL, ?, NULL, 'binary file')", ("0" * 64,))
    con.execute("INSERT INTO paper_category (article_id, facet, value, confidence, method) VALUES "
                "('doi:10.48550/arxiv.2612.00001', 'arxiv_area', 'cs.LG', 1.0, 'rule'), "
                "('doi:10.48550/arxiv.2612.00001', 'on_topic', 'yes', 1.0, 'rule')")
    con.execute("INSERT INTO author (orcid, name) VALUES ('0000-0001-0000-0001', 'Ada')")
    con.execute("INSERT INTO paper_author (article_id, position, name, orcid) VALUES "
                "('doi:10.48550/arxiv.2612.00001', 1, 'Ada', '0000-0001-0000-0001')")
    con.execute("INSERT INTO contact (article_id, position, given, family, found_at) VALUES "
                "('doi:10.48550/arxiv.2612.00001', 1, 'Ada', 'L', 1)")
    con.commit()
    return con, text


def test_a_paper_is_copied_with_its_files_facts_but_never_their_text(tmp_path):
    ai, text = _ai_world(tmp_path / "ai.db")
    ai.close()
    main = db.open_db(tmp_path / "main.db")
    # Two days later than the paper's last change: the next import's overlap (a day) is past it.
    counts = aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None, now=time.time() + 2 * 86400)
    assert counts["papers"] == 1 and counts["repositories"] == 1 and counts["files"] == 2
    a = main.execute("SELECT * FROM article").fetchone()
    assert a["source"] == "arxiv" and a["on_topic"] == "yes" and a["status"] == "code_verified"
    # The files' facts are in their own database next to the AI one (the external disk), none in the
    # main one (the internal disk must not grow with them).
    assert main.execute("SELECT COUNT(*) FROM file").fetchone()[0] == 0
    facts = sqlite3.connect(tmp_path / aiimport.FILES_NAME)
    files = facts.execute("SELECT path, digest, text FROM file ORDER BY path").fetchall()
    assert [f[0] for f in files] == ["train.py", "weights.bin"]
    assert all(f[2] is None for f in files)
    assert files[0][1] == hashlib.sha256(text.encode()).hexdigest()
    facts.close()
    # The owner put them in scope: the neuroscience classifier never takes them off the site.
    assert main.execute("SELECT value FROM paper_category WHERE facet = 'on_topic' AND method = 'owner'").fetchone()[0] == "yes"
    assert main.execute("SELECT value FROM paper_category WHERE facet = 'arxiv_area'").fetchone()[0] == "cs.LG"
    # The contacts stay where they were collected.
    assert main.execute("SELECT COUNT(*) FROM contact").fetchone()[0] == 0
    assert main.execute("SELECT name FROM author").fetchone()[0] == "Ada"
    # A second import with nothing changed copies nothing.
    assert aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)["papers"] == 0


def test_the_site_shows_the_files_from_their_source_checked_by_their_digest(tmp_path):
    ai, text = _ai_world(tmp_path / "ai.db")
    ai.close()
    main = db.open_db(tmp_path / "main.db")
    aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    with aiimport.files_attached(main, tmp_path / aiimport.FILES_NAME, report=lambda m: None) as there:
        assert there
        entry = catalog.script_lots(main, public=True)[catalog.lot_of("github.com/lab/model")]["github.com/lab/model"]
    # Outside, the main database's own table again.
    assert main.execute("SELECT COUNT(*) FROM file").fetchone()[0] == 0
    by = {f["path"]: f for f in entry["files"]}
    assert by["train.py"]["from_source"] is True
    assert by["train.py"]["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert by["train.py"]["text"] is None and "text_lot" not in by["train.py"]
    assert "sha256" not in by["weights.bin"]  # a binary file is not fetched
    assert entry["source"]["via"]  # the reader's browser can fetch it
    # Nothing to put in the digest lots: the registry keeps no copy.
    assert catalog._digest_texts({0: {"github.com/lab/model": entry}}) == {}


def test_a_neuroscience_paper_wins(tmp_path):
    ai, _ = _ai_world(tmp_path / "ai.db")
    ai.close()
    main = db.open_db(tmp_path / "main.db")
    main.execute("INSERT INTO article (id, doi, title, source, status, families, methods, scanned_at, updated_at, "
                 "on_topic) VALUES ('PMC1', '10.1/neuro', 'Neuro', 'europepmc', 'none', '[]', '[]', 1, 1, 'yes')")
    main.execute("UPDATE article SET preprint_id = 'arxiv:2612.00001' WHERE id = 'PMC1'")
    main.commit()
    counts = aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    assert counts["papers"] == 0 and counts["skipped_known"] == 1


def test_a_removal_and_a_correction_made_on_the_site_outlive_the_next_copy(tmp_path):
    ai, _ = _ai_world(tmp_path / "ai.db")
    main = db.open_db(tmp_path / "main.db")
    aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    main.execute("UPDATE article SET withdrawn = 'removal request' WHERE id = 'doi:10.48550/arxiv.2612.00001'")
    main.execute("INSERT INTO link_edit (article_id, repo, op, source, actor, created_at) VALUES "
                 "('doi:10.48550/arxiv.2612.00001', 'github.com/lab/model', 'remove', 'author', 'x', 1)")
    main.commit()
    ai.execute("UPDATE article SET title = 'A better model', updated_at = ?", (time.time() + 10,))
    ai.commit()
    aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    a = main.execute("SELECT title, withdrawn FROM article").fetchone()
    assert a["title"] == "A better model" and a["withdrawn"] == "removal request"
    assert main.execute("SELECT COUNT(*) FROM link WHERE role = 'code'").fetchone()[0] == 0


def test_the_arxiv_categories_are_named():
    assert entities._category_name("arxiv_area", "cs.LG") == "Machine Learning (cs.LG)"
    assert entities._category_name("arxiv_area", "quant-ph") == "quant-ph"


def test_an_unplugged_external_disk_copies_nothing_and_makes_no_folder(tmp_path):
    ai, _ = _ai_world(tmp_path / "ai.db")
    ai.close()
    main = db.open_db(tmp_path / "main.db")
    said = []
    gone = tmp_path / "Volumes" / "Expansion" / "cs" / aiimport.FILES_NAME
    assert aiimport.import_papers(main, tmp_path / "ai.db", files=gone, report=said.append)["papers"] == 0
    assert "not there" in said[0] and not (tmp_path / "Volumes").exists()


def test_an_ai_database_that_is_not_there_copies_nothing(tmp_path):
    main = db.open_db(tmp_path / "main.db")
    said = []
    assert aiimport.import_papers(main, tmp_path / "missing.db", report=said.append)["papers"] == 0
    assert "not there" in said[0]


def test_a_commit_no_forge_serves_is_dropped():
    row = {"kind": "forge", "commit_id": "f" * 64}
    aiimport._git_commit(row)
    assert row["commit_id"] == ""
    row = {"kind": "forge", "commit_id": "a" * 40}
    aiimport._git_commit(row)
    assert row["commit_id"] == "a" * 40
    row = {"kind": "archive", "commit_id": "f" * 64}  # an archive's version is not a git commit
    aiimport._git_commit(row)
    assert row["commit_id"] == "f" * 64


def test_the_export_lists_nothing_of_theirs_when_the_disk_is_unplugged(tmp_path):
    main = db.open_db(tmp_path / "main.db")
    said = []
    with aiimport.files_attached(main, tmp_path / "missing.db", report=said.append) as there:
        assert not there
    assert "not there" in said[0]
    assert main.execute("SELECT COUNT(*) FROM file").fetchone()[0] == 0


def test_a_repository_a_neuroscience_paper_takes_leaves_the_facts(tmp_path):
    ai, _ = _ai_world(tmp_path / "ai.db")
    main = db.open_db(tmp_path / "main.db")
    aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    main.execute("INSERT INTO article (id, doi, title, source, status, families, methods, scanned_at, updated_at, "
                 "on_topic) VALUES ('PMC1', '10.1/neuro', 'Neuro', 'europepmc', 'code_verified', '[]', '[]', 1, 1, 'yes')")
    main.execute("INSERT INTO link (article_id, repo, url, host, kind, role, confidence, found_by) VALUES "
                 "('PMC1', 'github.com/lab/model', 'https://github.com/lab/model', 'github.com', 'forge', 'code', "
                 "'high', 'text')")
    main.commit()
    ai.execute("UPDATE article SET updated_at = ?", (time.time() + 10,))
    ai.commit()
    aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    facts = sqlite3.connect(tmp_path / aiimport.FILES_NAME)
    assert facts.execute("SELECT COUNT(*) FROM file").fetchone()[0] == 0


def test_a_repository_keeps_only_its_root_names_but_a_zenodo_record_its_whole_list():
    row = {"kind": "forge", "host": "github.com", "commit_id": "a" * 40, "files": '["README.md", "src/a.py", "LICENSE"]'}
    aiimport._fit_repository(row)
    assert row["files"] == '["README.md", "LICENSE"]'
    row = {"kind": "archive", "host": "zenodo.org", "commit_id": "", "files": '["data/x.py"]'}
    aiimport._fit_repository(row)
    assert row["files"] == '["data/x.py"]'


def test_a_paper_already_copied_is_not_taken_for_a_neuroscience_paper(tmp_path):
    """Its own row names its arXiv preprint: until 2026-12-28 the second night found itself there and
    never brought its changes."""
    ai, _ = _ai_world(tmp_path / "ai.db")
    ai.execute("UPDATE article SET preprint_id = 'arxiv:2612.00001'")
    ai.commit()
    main = db.open_db(tmp_path / "main.db")
    aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    ai.execute("UPDATE article SET title = 'A better model', updated_at = ?", (time.time() + 10,))
    ai.commit()
    counts = aiimport.import_papers(main, tmp_path / "ai.db", report=lambda m: None)
    assert counts["papers"] == 1 and counts["skipped_known"] == 0
    assert main.execute("SELECT title FROM article").fetchone()[0] == "A better model"
