"""What every test shares: none reads the Mac's keychain (a token or a key the owner stored there
would change what the harvester does, and a test must never send it anywhere). And the GitHub
side's D1 database (night phase 01): `forge_d1`, an SQLite database made from migrations/d1-forge/,
behind the Mac's D1 interface (oscr/community.py SqliteD1), for the tests of oscr/forgejobs.py and
oscr/forgelayer.py."""
import sqlite3
from pathlib import Path

import pytest

from oscr import (
    aiimport,
    community,
    cycles,
    net,
    nightly,
    preflight,
    reconcile,
    retry,
    scriptlots,
    textarchive,
    watchdog,
)

FORGE_MIGRATIONS = sorted((Path(__file__).resolve().parents[1] / "migrations" / "d1-forge").glob("[0-9][0-9][0-9][0-9]_*.sql"))


#: The Mac's real run-state: the publications' cycles, the nightly's attempts and its lock. No test
#: may touch them (they once filled cycles.db with zero-second "nightlies" the dashboard showed).
REAL_STATE = [cycles.DB, *(Path(__file__).resolve().parents[1] / p for p in (watchdog.STATE, watchdog.LOCK))]


def state_fingerprint() -> list[tuple[int, int] | None]:
    return [(p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in REAL_STATE]


@pytest.fixture(autouse=True)
def no_real_ai_database(monkeypatch, tmp_path):
    """The nightly copies the AI harvester's papers from its database, their files' facts to the external
    disk (oscr/aiimport.py): never in a test, which would copy the owner's real papers."""
    monkeypatch.setattr(aiimport, "DEFAULT_HOME", str(tmp_path / "no-ai-harvester"))
    monkeypatch.setattr(aiimport, "DEFAULT_HEAVY", str(tmp_path / "no-external-disk"))


def no_real_text_archive(monkeypatch):
    """No test finds the Mac's external disk through website/public: the text archive and the double
    copy have nowhere to go unless the test gives them a folder of its own."""
    monkeypatch.setattr(textarchive, "default_root", lambda cfg=None, website=None: None)
    monkeypatch.setattr(textarchive, "_root_from_settings", lambda: None)


@pytest.fixture(autouse=True)
def no_wait_between_retries(monkeypatch):
    monkeypatch.setattr(retry, "sleep", lambda seconds: None)


#: The real checks, for tests/test_nightly.py: the others have no disk, network or login to look at.
REAL_PREFLIGHT = preflight.run
#: The real end of the night (the next 04:17, less the margin), for its own test: the others get twelve
#: hours, whatever the hour they run at.
REAL_NIGHT_END = nightly.night_end


@pytest.fixture(autouse=True)
def build_and_deploy_through_subprocess_run(monkeypatch):
    """The build and the deploy run through publish.run_group (a process group killed whole at its
    timeout); the tests fake subprocess.run, so it goes through subprocess.run here. Its own test
    calls publish._run_in_group."""
    import subprocess

    from oscr import publish
    monkeypatch.setattr(publish, "run_group", lambda step, cwd, env, timeout: subprocess.run(
        step, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout))


@pytest.fixture(autouse=True)
def nightly_stays_on_this_test(monkeypatch):
    monkeypatch.setattr(preflight, "run", lambda cfg, dataset, cloudflare, **kw: [])
    monkeypatch.setattr(nightly, "stay_awake", lambda: None)
    monkeypatch.setattr(nightly, "night_end", lambda now: now + 12 * 3600)
    monkeypatch.setattr(reconcile, "run", lambda cfg: "reconciled")
    monkeypatch.setattr(watchdog, "alert", lambda message: None)


#: The Mac's real output folders that only `oscr nightly` writes, through paths relative to the
#: working directory (Path("data/outreach"), ...). On 2026-11-07 at 00:33 a run of the suite from the
#: repository rewrote data/outreach and data/linkfeeds with a test's empty files. Every test now runs
#: in its own working directory, and the session fails if one of these changed anyway.
ROOT = Path(__file__).resolve().parents[1]
REAL_OUTPUTS = [ROOT / "data" / d for d in ("outreach", "linkfeeds", "public", "d1", "community", "scripts", "contacts")]


def outputs_fingerprint() -> list[tuple[str, int, int]]:
    seen = []
    for folder in REAL_OUTPUTS:
        if not folder.is_dir() or folder.is_symlink():
            continue
        for p in sorted(folder.rglob("*")):
            if p.is_file() and not p.is_symlink():
                st = p.stat()
                seen.append((str(p), st.st_mtime_ns, st.st_size))
    return seen


def real_nightly_running() -> bool:
    """The Mac's own publication holds its lock: it may write these folders itself meanwhile."""
    import fcntl
    lock = ROOT / watchdog.LOCK
    if not lock.exists():
        return False
    with open(lock) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
    return False


@pytest.fixture(autouse=True, scope="session")
def real_outputs_untouched():
    """Fails the run when a test wrote the Mac's real nightly outputs under data/ (unless the Mac's
    own publication was running, which writes them itself)."""
    before = outputs_fingerprint()
    yield
    if real_nightly_running():
        return
    changed = sorted({a for a, *_ in set(before) ^ set(outputs_fingerprint())})
    assert not changed, f"a test wrote the Mac's real outputs: {changed[:10]}"


@pytest.fixture(autouse=True)
def own_working_directory(tmp_path_factory, monkeypatch):
    """Each test runs in an empty working directory of its own: a relative path the code writes
    (Path("data/outreach"), Path("data/linkfeeds"), ...) lands there, never in the repository's data/."""
    monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))


#: The nightly's scripts' text lots live on the external disk, beside website/public
#: (oscr/scriptlots.py): the real site_store is kept for its own test, every other test gets its own.
REAL_SITE_STORE = scriptlots.site_store


@pytest.fixture(autouse=True)
def isolated_script_lots(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.mktemp("script-lots")
    monkeypatch.setattr(scriptlots, "site_store", lambda website, cfg=None: scriptlots.Store.at(base))
    monkeypatch.setattr(scriptlots, "heavy_folder", lambda website, cfg=None: None)


@pytest.fixture(autouse=True)
def isolated_run_state(tmp_path_factory, monkeypatch):
    """Every test records its cycles, attempts and lock in its own folder (beside its tmp_path, which
    some tests expect empty)."""
    state = tmp_path_factory.mktemp("run-state")
    monkeypatch.setattr(cycles, "DB", state / "cycles.db")
    monkeypatch.setattr(watchdog, "STATE", state / "nightly.json")
    monkeypatch.setattr(watchdog, "LOCK", state / "nightly.lock")


#: The credentials and accounts a real upload would use. On 2026-10-30 a test ran `oscr nightly` with the
#: Mac's settings and published an empty catalogue (the site, D1 and Hugging Face).
SECRET_ENV = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GITHUB_TOKEN")
#: Commands that publish or reach an account: a test fakes them, it never runs them.
SENDING_COMMANDS = ("npx", "npm", "wrangler", "hf", "huggingface-cli", "gh")


class RealSendAttempted(AssertionError):
    pass


@pytest.fixture(autouse=True)
def no_real_settings_or_sends(tmp_path_factory, monkeypatch):
    """Every test runs with an empty home: no settings file (so no dataset, no Cloudflare project, no
    D1 push), no Hugging Face or wrangler login, no token in the environment. A command that would
    publish, and a Hugging Face upload, fail the test unless the test fakes them itself."""
    import subprocess

    from oscr import cli
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HF_HOME", str(home / ".cache" / "huggingface"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    for name in SECRET_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli, "SETTINGS", home / ".config" / "oscr" / "settings")

    class GuardedPopen(subprocess.Popen):
        def __init__(self, args, *a, **kw):
            argv = [args] if isinstance(args, (str, bytes, Path)) else list(args)
            if argv and Path(str(argv[0]).split()[0]).name in SENDING_COMMANDS:
                raise RealSendAttempted(f"a test ran {' '.join(map(str, argv[:4]))} for real")
            super().__init__(args, *a, **kw)
    monkeypatch.setattr(subprocess, "Popen", GuardedPopen)   # subprocess.run starts its commands through it
    try:
        import huggingface_hub
    except ImportError:
        return
    for method in ("upload_folder", "upload_file", "create_commit", "create_repo", "delete_file", "delete_folder",
                   "super_squash_history"):
        if hasattr(huggingface_hub.HfApi, method):
            monkeypatch.setattr(huggingface_hub.HfApi, method, lambda self, *a, _m=method, **kw: (_ for _ in ()).throw(
                RealSendAttempted(f"a test called HfApi.{_m} for real")))


@pytest.fixture(autouse=True, scope="session")
def real_run_state_untouched():
    """Fails the run (an error at the session's end) when a test wrote the Mac's real run-state."""
    before = state_fingerprint()
    yield
    assert state_fingerprint() == before, f"a test wrote the real run-state: {REAL_STATE}"


@pytest.fixture(autouse=True)
def no_keychain_github_token(monkeypatch):
    monkeypatch.setattr(net, "_keychain_github_token", lambda: "")


@pytest.fixture(autouse=True)
def no_keychain_openalex_key(monkeypatch):
    monkeypatch.setattr(net, "_keychain_openalex_key", lambda: "")
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)


def forge_database() -> sqlite3.Connection:
    """A fresh oscr_forge, in memory, at the schema of its migrations (in order)."""
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")
    for migration in FORGE_MIGRATIONS:
        con.executescript(migration.read_text())
    return con


@pytest.fixture
def forge_d1() -> community.SqliteD1:
    """The oscr_forge database as the Mac reaches it (`query`, `run`), target 'local'; its SQLite
    connection is `forge_d1.con`."""
    return community.SqliteD1(forge_database())
