"""An unchanged repository is not cloned again (repos.verify_git `known_commit`): one ls-remote
says its HEAD is the commit whose files are stored, and the stored files stay. No git runs here."""
import subprocess

from oscr import db, harvest, links, repos

SHA = "a" * 40


def fake_git(calls):
    def run(args, cwd=None, timeout=0):
        calls.append(args[0])
        if args[0] == "ls-remote":
            return subprocess.CompletedProcess(args, 0, stdout=f"ref: refs/heads/main\tHEAD\n{SHA}\tHEAD\n", stderr="")
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="clone refused in the test")
    return run


def test_the_same_commit_is_not_cloned_again(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(repos, "_git", fake_git(calls))
    link = links.normalize("https://github.com/alice/deepthing")
    r = repos.verify_git(link, None, tmp_path, known_commit=SHA)
    assert r == {"state": "alive", "commit_id": SHA} and calls == ["ls-remote"]
    # A new commit is cloned as before.
    calls.clear()
    r = repos.verify_git(link, None, tmp_path, known_commit="b" * 40)
    assert "clone" in calls and r["state"] == "alive"


def test_the_stored_files_stay_and_only_a_read_repository_is_skipped(tmp_path):
    con = db.open_db(tmp_path / "t.db")
    con.execute("INSERT INTO repository (repo, url, host, kind) VALUES ('github.com/a/b', 'u', 'github.com', 'forge')")
    db.save_repository(con, "github.com/a/b", {"state": "alive", "commit_id": SHA, "license": "MIT", "_contents": [
        {"path": "train.py", "language": "Python", "kind": "script", "size": 3, "lines": 1, "digest": "d", "text": "x=1"}]})
    db.save_repository(con, "github.com/a/b", {"state": "alive", "commit_id": SHA})
    row = con.execute("SELECT state, license, scripts_read, commit_id AS stored_commit FROM repository").fetchone()
    assert row["license"] == "MIT" and row["scripts_read"] == 1
    assert con.execute("SELECT text FROM file").fetchone()[0] == "x=1"
    opts = harvest.Options(db=tmp_path / "t.db", cache=tmp_path / "c")
    assert harvest._known_commit(row, opts) == SHA
    opts.contents = False
    assert harvest._known_commit(row, opts) == ""
    con.execute("UPDATE repository SET scripts_read = NULL")
    opts.contents = True
    assert harvest._known_commit(con.execute(
        "SELECT state, scripts_read, commit_id AS stored_commit FROM repository").fetchone(), opts) == ""
