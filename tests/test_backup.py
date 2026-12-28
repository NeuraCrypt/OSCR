"""The double copy (oscr/backup.py): the database once a week and the text archive's segments, on the
external disk and in a PRIVATE Hugging Face dataset of their own, every file checked by its SHA-256.
Hugging Face is a fake here: nothing leaves this machine."""
import hashlib
import json
import sqlite3
import time
from types import SimpleNamespace

import pytest
from test_catalog_source import _world

from oscr import backup, textarchive


class FakeHub:
    def __init__(self, private=True, exists=True):
        self.private, self.exists = private, exists
        self.files: dict[str, bytes] = {}
        self.stored: set[str] = set()      # every file the storage keeps, history included
        self.uploads = 0

    def dataset_info(self, dataset):
        if not self.exists:
            raise FileNotFoundError(dataset)
        return SimpleNamespace(private=self.private)

    def create_repo(self, dataset, repo_type, private, exist_ok):
        self.exists, self.private = True, private

    def upload_file(self, path_or_fileobj, path_in_repo, repo_id, repo_type, commit_message):
        with open(path_or_fileobj, "rb") as f:
            self.files[path_in_repo] = f.read()
        if not path_in_repo.endswith(".sha256"):    # a small text file stays in git, not in the storage
            self.stored.add(hashlib.sha256(self.files[path_in_repo]).hexdigest())
        self.uploads += 1

    def list_repo_tree(self, dataset, repo_type, recursive):
        for name, data in self.files.items():
            lfs = None if name.endswith(".sha256") else SimpleNamespace(sha256=hashlib.sha256(data).hexdigest())
            yield SimpleNamespace(path=name, blob_id="x", lfs=lfs)

    def create_commit(self, dataset, repo_type, operations, commit_message):
        for op in operations:
            for name in [n for n in self.files if n.startswith(op.path_in_repo)]:
                self.files.pop(name)

    def list_lfs_files(self, dataset, repo_type):
        return [SimpleNamespace(oid=h, file_oid=h) for h in self.stored]

    def permanently_delete_lfs_files(self, dataset, stale, repo_type, rewrite_history):
        self.stored -= {s.oid for s in stale}


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "external" / "archive" / "texts"
    monkeypatch.setattr(textarchive, "_root_from_settings", lambda: root)
    monkeypatch.setattr(backup, "PART_RAW_BYTES", 4096)
    con = _world(tmp_path)
    con.execute("UPDATE file SET fetched_at = ?", (time.time() - 30 * 86400,))
    con.commit()
    textarchive.run(con, root)
    return con, root


def test_a_copy_is_made_in_checked_parts_and_restores_the_same_database(tmp_path, world):
    con, root = world
    copy = backup.snapshot(con, backup.root_for(root))
    manifest = json.loads((copy / "MANIFEST.json").read_text())
    assert len(manifest["parts"]) > 1 and backup.check_local(copy) == []
    said = backup.restore(copy, tmp_path / "back.db")
    assert "checked" in said
    back = sqlite3.connect(tmp_path / "back.db")
    assert back.execute("SELECT COUNT(*) FROM file").fetchone()[0] == con.execute("SELECT COUNT(*) FROM file").fetchone()[0]


def test_a_damaged_part_is_found_and_nothing_is_restored(tmp_path, world):
    con, root = world
    copy = backup.snapshot(con, backup.root_for(root))
    part = copy / "part-0000.zst"
    part.write_bytes(part.read_bytes()[:-1] + b"\0")
    assert backup.check_local(copy) == [f"{copy.name}/part-0000.zst: its SHA-256 differs from the manifest"]
    with pytest.raises(SystemExit):
        backup.restore(copy, tmp_path / "back.db")
    assert not (tmp_path / "back.db").exists()


def test_two_copies_stay_on_the_external_disk(world):
    con, root = world
    folder = backup.root_for(root)
    for i in range(3):
        backup.snapshot(con, folder, now=time.time() + i * 3600)
    assert len(backup.whole_copies(folder)) == 2
    assert not backup.due(folder, 7)
    assert backup.due(folder, 7, now=time.time() + 8 * 86400)


def test_everything_is_sent_once_checked_and_the_older_copy_deleted_for_good(world):
    con, root = world
    folder = backup.root_for(root)
    hub = FakeHub()
    backup.snapshot(con, folder, now=time.time() - 3600)
    said = backup.send(root, "lab/Backup", database=True, api=hub)
    assert "every file there matches" in said
    assert any(n.startswith("texts/00001.db") for n in hub.files)
    first = hub.uploads
    assert "0 files sent" in backup.send(root, "lab/Backup", database=True, api=hub) and hub.uploads == first
    backup.snapshot(con, folder)
    said = backup.send(root, "lab/Backup", database=True, api=hub)
    assert "1 older database copy(ies) deleted" in said
    assert len({n.split("/")[1] for n in hub.files if n.startswith("db/")}) == 1
    # The storage keeps what the dataset shows now, nothing of the older copy.
    assert hub.stored == {hashlib.sha256(d).hexdigest() for n, d in hub.files.items() if not n.endswith(".sha256")}


def test_a_slow_night_sends_what_it_can_and_the_next_one_goes_on(world):
    con, root = world
    backup.snapshot(con, backup.root_for(root))
    hub = FakeHub()
    said = backup.send(root, "lab/Backup", database=True, api=hub, deadline=time.time() - 1)
    assert "not there yet" in said and hub.uploads == 0
    assert "every file there matches" in backup.send(root, "lab/Backup", database=True, api=hub)


def test_never_a_public_dataset_nor_the_contacts_one(world):
    _, root = world
    with pytest.raises(SystemExit, match="not a private dataset"):
        backup.send(root, "lab/Backup", database=True, api=FakeHub(private=False))
    with pytest.raises(SystemExit, match="erasure"):
        backup.send(root, "lab/Private", contacts_dataset="lab/Private", api=FakeHub())
    hub = FakeHub(exists=False)
    backup.send(root, "lab/Backup", database=True, api=hub)
    assert hub.private is True


def test_the_database_stays_on_the_external_disk_unless_asked(tmp_path, monkeypatch):
    """It holds the authors' private contacts, which go to their own dataset only."""
    asked = []
    monkeypatch.setattr(backup, "due", lambda *a, **k: False)
    monkeypatch.setattr(backup, "send", lambda *a, **k: asked.append(k["database"]) or "sent")
    backup.night(None, {}, tmp_path / "archive" / "texts")
    backup.night(None, {"OSCR_BACKUP_DB_HF": "1"}, tmp_path / "archive" / "texts")
    assert asked == [False, True]
