"""The scripts' text archive (oscr/textarchive.py): the internal disk keeps the live engine only, the
old texts go to sealed segments on the external disk, written once a night. Nothing the registry
shows or publishes may change because a text moved: every output is compared before and after."""
import sqlite3
import time

import pytest
from test_catalog_source import _world

from oscr import catalog, db, harvest, scriptstore, textarchive

OLD = time.time() - 30 * 86400


def _aged(con: sqlite3.Connection) -> None:
    con.execute("UPDATE file SET fetched_at = ?", (OLD,))
    con.commit()


@pytest.fixture
def archive(tmp_path, monkeypatch):
    root = tmp_path / "external" / "archive" / "texts"
    monkeypatch.setattr(textarchive, "_root_from_settings", lambda: root)
    return root


def _texts(con: sqlite3.Connection) -> dict:
    return {(r[0], r[1]): r[2] for r in con.execute("SELECT repo, path, file_text(text, archived) FROM file")}


def test_texts_leave_the_database_and_read_back_the_same(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    before = _texts(con)
    tally = textarchive.run(con, archive)
    # Every non-empty text left the row; the binary file (no text) stays as it was.
    # The license file too: every night's export reads it.
    assert tally.rows == sum(1 for (_, path), t in before.items() if t and path != "LICENSE")
    assert [r[0] for r in con.execute("SELECT path FROM file WHERE text IS NOT NULL AND text != ''")] == ["LICENSE"]
    assert con.execute("SELECT archived FROM file WHERE path = 'fig.mlx'").fetchone()[0] == ""
    assert _texts(con) == before
    assert tally.segments == ["00001.db"] and (archive / "segments" / "00001.db.sha256").exists()
    assert textarchive.verify(archive) == []


def test_a_recent_text_stays_and_a_text_kept_twice_is_stored_once(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    con.execute("UPDATE file SET text = 'z = 3\n' WHERE path = 'an.R'")      # the same text as ok.py
    con.execute("UPDATE file SET fetched_at = ? WHERE path = 'run.py'", (time.time(),))
    con.commit()
    tally = textarchive.run(con, archive)
    assert con.execute("SELECT text IS NOT NULL FROM file WHERE path = 'run.py'").fetchone()[0] == 1
    keys = dict(con.execute("SELECT path, archived FROM file WHERE path IN ('an.R', 'ok.py')").fetchall())
    assert keys["an.R"] == keys["ok.py"] and tally.new_texts == tally.rows - 1


def test_a_row_the_harvester_replaced_meanwhile_is_left_alone(tmp_path, archive, monkeypatch):
    con = _world(tmp_path)
    _aged(con)
    real_put = textarchive.Writer.put

    def put_then_harvest(self, items):
        stored = real_put(self, items)
        # The harvester verified the repository again between the read and the update.
        con.execute("UPDATE file SET text = 'new = 1\n', fetched_at = ? WHERE path = 'ok.py'", (time.time(),))
        return stored

    monkeypatch.setattr(textarchive.Writer, "put", put_then_harvest)
    textarchive.run(con, archive)
    assert tuple(con.execute("SELECT text, archived FROM file WHERE path = 'ok.py'").fetchone()) == ("new = 1\n", "")


def test_a_text_that_does_not_read_back_stays_in_the_database(tmp_path, archive, monkeypatch):
    con = _world(tmp_path)
    _aged(con)
    monkeypatch.setattr(textarchive.Writer, "put", lambda self, items: [])
    tally = textarchive.run(con, archive)
    assert tally.rows == 0 and tally.refused > 0
    assert con.execute("SELECT COUNT(*) FROM file WHERE archived != ''").fetchone()[0] == 0


def test_a_damaged_or_missing_segment_is_said_and_never_read_as_empty(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    textarchive.run(con, archive)
    seg = archive / "segments" / "00001.db"
    data = bytearray(seg.read_bytes())
    data[-10] ^= 0xFF
    seg.write_bytes(bytes(data))
    assert textarchive.verify(archive) == ["00001.db: its SHA-256 differs from 00001.db.sha256"]
    seg.unlink()
    textarchive._READERS.clear()
    with pytest.raises(sqlite3.OperationalError):
        _texts(con)


def test_the_index_is_rebuilt_from_the_segments(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    textarchive.run(con, archive)
    n = con.execute("SELECT COUNT(*) FROM text_archive").fetchone()[0]
    con.execute("DELETE FROM text_archive")
    assert textarchive.rebuild_index(con, archive) == n


def test_the_next_night_adds_a_new_segment_and_never_touches_a_sealed_one(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    textarchive.run(con, archive)
    first = (archive / "segments" / "00001.db").read_bytes()
    con.execute("INSERT INTO file (repo, path, version, language, kind, size, lines, digest, text, fetched_at) "
                "VALUES ('github.com/lab/open', 'more.py', '', 'Python', 'script', 6, 1, '', 'w = 9\n', ?)", (OLD,))
    con.commit()
    tally = textarchive.run(con, archive)
    assert tally.segments == ["00002.db"]
    assert (archive / "segments" / "00001.db").read_bytes() == first


def test_the_export_and_the_public_database_are_the_same_after_archiving(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    lots_before = catalog.script_lots(con, public=True)
    catalog.public_db(con, tmp_path / "before.db", report=lambda m: None)
    textarchive.run(con, archive)
    assert catalog.script_lots(con, public=True) == lots_before
    catalog.public_db(con, tmp_path / "after.db", report=lambda m: None)

    def files(path):
        c = sqlite3.connect(path)
        try:
            return sorted(c.execute("SELECT repo, path, text, note, archived FROM file").fetchall())
        finally:
            c.close()

    assert files(tmp_path / "after.db") == files(tmp_path / "before.db")
    tables = {r[0] for r in sqlite3.connect(tmp_path / "after.db").execute("SELECT name FROM sqlite_master")}
    assert "text_archive" not in tables


def test_licence_files_and_the_scripts_dataset_read_archived_texts(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    open_repo = con.execute("SELECT * FROM repository WHERE repo = 'github.com/lab/open'").fetchone()
    before = scriptstore.verified_license(con, open_repo), scriptstore.audit(con)
    textarchive.run(con, archive)
    assert (scriptstore.verified_license(con, open_repo), scriptstore.audit(con)) == before


def test_the_harvester_never_reads_the_archive_during_the_day(tmp_path, archive, monkeypatch):
    con = _world(tmp_path)
    _aged(con)
    textarchive.run(con, archive)
    read = []
    monkeypatch.setattr(textarchive.Reader, "get", lambda self, key: read.append(key) or "")
    assert harvest.align_article(con, client=None, article_id="doi:10.1/a", xml="<article/>", archived=False) == 0
    assert read == []
    assert harvest.align_pending(con, client=None, archived=False, report=lambda _: None) == 0
    assert read == []


def test_the_ai_harvester_s_papers_are_never_aligned_here(tmp_path, monkeypatch):
    con = _world(tmp_path)
    asked = []
    monkeypatch.setattr(harvest, "_align_quietly", lambda con, client, i, **k: asked.append(i))
    con.execute("UPDATE article SET status = 'code_verified'")
    harvest.align_pending(con, client=None, report=lambda _: None)
    assert "doi:10.1/a" in asked
    asked.clear()
    con.execute("UPDATE article SET source = 'arxiv'")
    assert harvest.align_pending(con, client=None, report=lambda _: None) == 0
    assert asked == []


def test_an_old_database_gains_the_column_and_the_table(tmp_path):
    con = db.open_db(tmp_path / "x.db")
    cols = [r[1] for r in con.execute("PRAGMA table_info(file)")]
    assert "archived" in cols
    assert con.execute("SELECT name FROM sqlite_master WHERE name = 'text_archive'").fetchone()


def test_the_pages_the_texts_left_are_given_back_once_incremental(tmp_path, archive):
    con = _world(tmp_path)
    con.execute("UPDATE file SET text = text || ? ", ("x = 1\n" * 4000,))
    _aged(con)
    assert textarchive.release(con) == 0                     # not incremental: SQLite keeps its pages
    con.execute("PRAGMA auto_vacuum = INCREMENTAL")
    con.execute("VACUUM")
    textarchive.run(con, archive)
    assert textarchive.release(con) > 0
    assert con.execute("PRAGMA freelist_count").fetchone()[0] == 0


def test_segments_are_made_here_sent_whole_and_their_numbers_never_repeat(tmp_path, archive):
    archive.parent.parent.mkdir()
    here = tmp_path / "outgoing"
    con = _world(tmp_path)
    con.execute("UPDATE file SET fetched_at = ? WHERE path = 'ok.py'", (OLD,))
    con.commit()
    before = _texts(con)
    textarchive.run(con, here)          # a night stopped before it was sent
    _aged(con)
    textarchive.archive(con, archive, outgoing=here)
    assert sorted(p.name for p in (archive / "segments").glob("*.db")) == ["00001.db", "00002.db"]
    assert not list((here / "segments").iterdir())
    assert _texts(con) == before and textarchive.verify(archive) == []
    assert textarchive.warm(archive) > 0


def test_a_segment_damaged_on_the_way_stays_here(tmp_path, archive, monkeypatch):
    here = tmp_path / "outgoing"
    con = _world(tmp_path)
    _aged(con)
    before = _texts(con)
    textarchive.run(con, here)
    real = textarchive.file_sha256
    monkeypatch.setattr(textarchive, "file_sha256", lambda p: "0" * 64 if p.name.endswith(".sending") else real(p))
    with pytest.raises(OSError, match="differs"):
        textarchive.send(here, archive)
    assert not list((archive / "segments").iterdir())
    monkeypatch.setattr(textarchive, "OUTGOING", here)      # read from here meanwhile
    assert _texts(con) == before


def test_an_unplugged_disk_moves_nothing(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    before = con.execute("SELECT COUNT(*) FROM file WHERE text IS NOT NULL").fetchone()
    with pytest.raises(OSError, match="unplugged"):
        textarchive.archive(con, archive, outgoing=tmp_path / "outgoing")
    assert con.execute("SELECT COUNT(*) FROM file WHERE text IS NOT NULL").fetchone() == before
    assert not archive.parent.parent.exists()


def test_the_script_copies_do_not_read_again_an_archived_text_already_stored(tmp_path, archive):
    con = _world(tmp_path)
    _aged(con)
    first = scriptstore.build(con, tmp_path / "store")
    assert first["new_files"]
    textarchive.run(con, archive)
    textarchive._READERS.clear()
    for p in (archive / "segments").glob("*"):
        p.unlink()                      # any read would now fail
    again = scriptstore.build(con, tmp_path / "store")
    assert again["new_files"] == 0 and again["repositories"] == first["repositories"] and not again["withdrawn"]


def test_the_facts_of_the_files_come_from_the_index_alone(tmp_path):
    con = db.open_db(tmp_path / "x.db")
    plan = " ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN " + catalog._FACTS_SQL, ("x",)))
    assert "COVERING INDEX file_facts" in plan
