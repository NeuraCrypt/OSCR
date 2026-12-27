"""The journals' files: on the internal disk, copied once a night to the external one (oscr/journalstransfer.py)."""
import fcntl
import os
import plistlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from oscr import cli, findings, journalsintake
from oscr import journalstransfer as jt

HOUR = 3600.0


@pytest.fixture
def folders(tmp_path):
    live, external = tmp_path / "ssd" / "review", tmp_path / "hdd" / "review"
    external.mkdir(parents=True)
    with closing(findings.open_out(live / "findings.db")) as out:
        findings.save(out, "a1", "10.1/a", "reviewed", [])
        out.commit()
    (live / "submissions").mkdir()
    (live / "submissions" / "submission-1.key.json").write_text("{}")
    (live / "sample.csv").write_text("id,right\n")
    return live, external


@pytest.fixture
def publishing(tmp_path):
    """The nightly publication, holding its lock."""
    lock = tmp_path / "nightly.lock"
    with lock.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield lock


def reviewed(path: Path) -> int:
    with closing(sqlite3.connect(path)) as con:
        return con.execute("SELECT COUNT(*) FROM reviewed").fetchone()[0]


def test_the_copy_is_made_once_a_night_while_the_publication_runs(folders, publishing):
    live, external = folders
    said: list[str] = []
    assert jt.night(live, external, publishing, now=lambda: 0.0, report=said.append)
    assert reviewed(external / "findings.db") == 1
    assert (external / "submissions" / "submission-1.key.json").exists() and (external / "sample.csv").exists()
    assert not (external / jt.STAMP).exists() and "3 files" in said[0]
    # The next hour, the publication still running: nothing more until the next night.
    assert not jt.night(live, external, publishing, now=lambda: HOUR, report=said.append)
    assert jt.night(live, external, publishing, now=lambda: 24 * HOUR, report=said.append)
    assert "0 files" in said[1], "what did not change is not written again"


def test_the_external_disk_is_not_even_looked_at_out_of_the_publication(folders, tmp_path, monkeypatch):
    live, external = folders
    monkeypatch.setattr(jt, "copy", lambda *_: pytest.fail("the external disk was touched"))
    idle = tmp_path / "idle.lock"
    idle.touch()
    assert not jt.night(live, external, idle, now=lambda: 0.0)
    (live / jt.STAMP).write_text("0.0")
    assert not jt.night(live, external, idle, now=lambda: 47 * HOUR)


def test_two_days_without_a_publication_the_copy_is_made_anyway(folders, tmp_path):
    live, external = folders
    (live / jt.STAMP).write_text("0.0")
    assert jt.night(live, external, tmp_path / "no.lock", now=lambda: 48 * HOUR)
    assert reviewed(external / "findings.db") == 1


def test_an_unplugged_disk_gets_no_folder_and_the_copy_waits(folders, publishing, tmp_path):
    live, _ = folders
    said: list[str] = []
    assert not jt.night(live, tmp_path / "gone" / "review", publishing, report=said.append)
    assert "not made" in said[0] and not (tmp_path / "gone").exists() and not (live / jt.STAMP).exists()


def test_what_is_being_read_or_belongs_to_sqlite_is_not_copied(folders):
    live, external = folders
    (live / "submissions" / "tmpabc").mkdir()
    (live / "submissions" / "tmpabc" / "paper.pdf").write_text("x")
    (live / "old.db-wal").write_text("x")
    jt.copy(live, external)
    assert sorted(p.name for p in external.rglob("*") if p.is_file()) == ["findings.db", "sample.csv", "submission-1.key.json"]


def test_a_changed_database_replaces_the_copy_whole(folders):
    live, external = folders
    jt.copy(live, external)
    with closing(findings.open_out(live / "findings.db")) as out:
        findings.save(out, "a2", "10.1/b", "reviewed", [])
        out.commit()
    os.utime(live / "findings.db", (2e9, 2e9))
    assert jt.copy(live, external)[0] == 1
    assert reviewed(external / "findings.db") == 2 and not list(external.rglob("*.copying"))


def test_the_hourly_command_reads_submissions_first_then_copies(folders, publishing, tmp_path, monkeypatch):
    live, external = folders
    order = []
    monkeypatch.setattr(cli, "settings", lambda *a, **k: {"OSCR_JOURNALS_FIGURES": "0"})
    monkeypatch.setattr(journalsintake, "intake", lambda url, db, work: order.append((str(db), str(work))) or {})
    monkeypatch.setattr(jt, "copy", lambda a, b: order.append((str(a), str(b))) or (0, 0))
    assert cli.main(["--db", str(tmp_path / "oscr.db"), "--cache", str(tmp_path / "cache"), "journals", "intake",
                     "--findings-db", str(live / "findings.db"), "--external", str(external),
                     "--nightly-lock", str(publishing)]) == 0
    assert order == [(str(live / "findings.db"), str(live / "submissions")), (str(live), str(external))]


def test_the_two_tasks_work_on_the_internal_disk():
    tools = Path(__file__).parent.parent / "tools"
    intake = plistlib.loads((tools / "org.oscr.journals-intake.plist").read_bytes())["ProgramArguments"]
    assert intake[intake.index("--findings-db") + 1] == "@REVIEW@/findings.db"
    assert intake[intake.index("--external") + 1] == "@EXTERNAL@"
    night = plistlib.loads((tools / "org.oscr.journals.plist").read_bytes())
    assert night["EnvironmentVariables"]["OSCR_REVIEW_DIR"] == "@REVIEW@"
