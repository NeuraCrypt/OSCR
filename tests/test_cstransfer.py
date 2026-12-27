"""The AI harvester's nightly transfer to the external disk (oscr/cstransfer.py, oscr/coldcache.py)."""
import hashlib
import os
import time

import pytest

from oscr import aifacts, arxivharvest, backup, coldcache, cstransfer, db, textarchive
from oscr.net import Cache, Response

TEXT = "import torch\ntorch.manual_seed(0)\n"


def world(tmp_path, **kw):
    live, heavy = tmp_path / "ssd", tmp_path / "hdd" / "cs"
    live.mkdir()
    heavy.mkdir(parents=True)
    con = db.open_db(live / "oscr_cs.db")
    con.execute("INSERT INTO repository (repo, url, host, kind, state) VALUES "
                "('github.com/a/b', 'https://github.com/a/b', 'github.com', 'forge', 'alive')")
    con.execute("INSERT INTO file (repo, path, language, kind, size, lines, digest, text, fetched_at) VALUES "
                "('github.com/a/b', 'train.py', 'Python', 'script', ?, 2, ?, ?, ?)",
                (len(TEXT), hashlib.sha256(TEXT.encode()).hexdigest(), TEXT, time.time() - 60))
    con.commit()
    said = []
    kw.setdefault("free", lambda p: 100 * 10**9)
    t = cstransfer.Transfer(con, None, live, live / "cache", heavy, report=said.append, **kw)
    return con, t, heavy, said


def test_the_texts_the_old_cache_and_a_copy_leave_once_a_night(tmp_path):
    con, t, heavy, said = world(tmp_path)
    cache = Cache(t.cache)
    cache.write("old", Response(url="u", status=200, text="old answer"))
    for f in list(t.cache.rglob("*")):
        if f.is_file():
            os.utime(f, (time.time() - 10 * 86400,) * 2)
    cache.write("new", Response(url="u", status=200, text="new answer"))
    assert t.night()
    row = con.execute("SELECT text, archived, digest FROM file").fetchone()
    assert row["text"] is None and row["archived"].endswith(row["digest"])
    # Read back from this database's own segments.
    assert con.execute("SELECT file_text(text, archived) FROM file").fetchone()[0] == TEXT
    assert textarchive.verify(cstransfer.texts_root(heavy)) == []
    assert cache.read("old", None) is None and cache.read("new", None).text == "new answer"
    assert Cache(heavy / "cache").read("old", None).text == "old answer"
    copies = backup.whole_copies(heavy / "backup")
    assert len(copies) == 1 and backup.check_local(copies[0]) == []
    # The same night, nothing more.
    assert not t.night() and len(list((heavy / "archive" / "texts" / "segments").glob("*.db"))) == 1


def test_a_segment_a_stopped_night_left_here_is_sent_first_and_numbers_never_repeat(tmp_path):
    con, t, heavy, said = world(tmp_path)
    textarchive.run(con, t.outgoing, min_age_days=0)  # stopped before it was sent
    con.execute("INSERT INTO file (repo, path, language, kind, digest, text, fetched_at) VALUES "
                "('github.com/a/b', 'b.py', 'Python', 'script', 'x', 'print(2)', ?)", (time.time() - 60,))
    con.commit()
    t.run()
    names = sorted(p.name for p in (heavy / "archive" / "texts" / "segments").glob("*.db"))
    assert names == ["00001.db", "00002.db"] and textarchive.verify(cstransfer.texts_root(heavy)) == []
    assert not list((t.outgoing / "segments").iterdir())
    assert {r[0] for r in con.execute("SELECT file_text(text, archived) FROM file")} == {TEXT, "print(2)"}


def test_a_segment_damaged_on_the_way_stays_here(tmp_path, monkeypatch):
    con, t, heavy, said = world(tmp_path)
    textarchive.run(con, t.outgoing, min_age_days=0)
    real = textarchive.file_sha256
    monkeypatch.setattr(textarchive, "file_sha256", lambda p: "0" * 64 if p.name.endswith(".sending") else real(p))
    with pytest.raises(OSError, match="differs"):
        t.send_segments()
    assert (t.outgoing / "segments" / "00001.db").exists()
    assert not list((heavy / "archive" / "texts" / "segments").iterdir())


def test_the_disk_unplugged_costs_only_the_transfer(tmp_path):
    con, t, heavy, said = world(tmp_path)
    heavy.rmdir()
    heavy.parent.rmdir()
    assert not t.night() and not heavy.parent.exists()  # no folder made under its name
    assert con.execute("SELECT text FROM file").fetchone()[0] == TEXT
    assert t.day()  # the harvest goes on
    assert "not there" in said[0]


def test_the_harvest_waits_when_the_internal_disk_is_nearly_full(tmp_path):
    con, t, heavy, said = world(tmp_path, free=lambda p: 5 * 10**9)
    assert not t.day()
    assert any("GB free on the internal disk" in s for s in said)


def test_two_days_without_a_publication_the_transfer_is_done_anyway(tmp_path):
    con, t, heavy, said = world(tmp_path)
    con.execute("INSERT OR REPLACE INTO meta (name, value) VALUES (?, ?)", (cstransfer.META_KEY, repr(time.time() - 3 * 86400)))
    con.commit()
    assert t.day()
    assert con.execute("SELECT text FROM file").fetchone()[0] is None


def test_the_window_transfers_while_the_nightly_works(tmp_path):
    con, t, heavy, said = world(tmp_path)
    clock = {"t": arxivharvest._clock_today("08:00", time.time())}
    calls = []

    class Night:
        def night(self):
            calls.append("night")

        def day(self):
            calls.append("day")
            return False

    def sleep(s):
        clock["t"] += s
    arxivharvest.run_window(con, None, ["cs.LG"], None, until="08:30", report=lambda m: None, transfer=Night(),
                            locked=lambda: clock["t"] < arxivharvest._clock_today("08:15", clock["t"]),
                            sleep=sleep, now=lambda: clock["t"])
    assert calls == ["night", "night", "day"]


def test_the_facts_of_an_archived_repository_are_those_already_found(tmp_path):
    con, t, heavy, said = world(tmp_path)
    facts = aifacts.reproducibility(con, "github.com/a/b")
    assert facts["seed"]
    con.execute("INSERT INTO ai_fact (article_id, repo, repro, computed_at) VALUES ('p1', 'github.com/a/b', ?, 1)",
                (__import__("json").dumps(facts),))
    con.execute("UPDATE file SET text = NULL, archived = '1:' || digest")
    assert aifacts.reproducibility(con, "github.com/a/b") == facts


def test_the_cache_never_makes_the_external_disks_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        coldcache.move_old(tmp_path / "live", tmp_path / "gone" / "cs" / "cache")
    assert not (tmp_path / "gone").exists()
