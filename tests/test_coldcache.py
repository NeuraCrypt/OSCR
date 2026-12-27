"""The harvester's cache: recent answers on the internal disk, old ones moved once a night (oscr/coldcache.py)."""
import os
import time

import pytest

from oscr import coldcache, nightly
from oscr.net import Cache, Client, Response


def _aged(cache, key, text, days):
    cache.write(key, Response(url="u", status=200, text=text))
    p = cache._path(key)
    for f in (p, p.with_suffix(".meta")):
        os.utime(f, (time.time() - days * 86400,) * 2)


def test_only_the_old_answers_leave_and_can_be_read_where_they_went(tmp_path):
    live, cold = Cache(tmp_path / "ssd" / "cache"), Cache(tmp_path / "hdd" / "cache")
    (tmp_path / "hdd").mkdir()
    _aged(live, "old", "old answer", 10)
    _aged(live, "new", "new answer", 1)
    moved = coldcache.move_old(live.folder, cold.folder)
    assert moved.files == 2 and not moved.unfinished  # the answer and its .meta
    assert live.read("old", None) is None and cold.read("old", None).text == "old answer"
    assert live.read("new", None).text == "new answer"
    assert not list(tmp_path.rglob("*.moving"))


def test_a_deadline_leaves_the_rest_for_the_next_night(tmp_path):
    live = Cache(tmp_path / "cache")
    (tmp_path / "hdd").mkdir()
    _aged(live, "old", "x", 10)
    moved = coldcache.move_old(live.folder, tmp_path / "hdd" / "cache", deadline=time.time() - 1)
    assert moved.unfinished and live.read("old", None) is not None


def test_an_unplugged_disk_gets_no_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        coldcache.move_old(tmp_path / "cache", tmp_path / "gone" / "cache")
    assert not (tmp_path / "gone").exists()


def test_the_night_moves_it_beside_the_heavy_files_and_never_stops_for_it(tmp_path):
    said = []
    client = Client(Cache(tmp_path / "cache"))
    _aged(client.cache, "old", "x", 10)
    nightly._old_cache(client, tmp_path / "gone" / "public", said.append)
    assert "not moved tonight" in said[0]
    (tmp_path / "data" / "public").mkdir(parents=True)
    nightly._old_cache(client, tmp_path / "data" / "public", said.append)
    assert Cache(tmp_path / "data" / "cache").read("old", None).text == "x"
