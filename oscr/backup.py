"""The double copy (the owner's rule, 2026-12-04): what the Mac holds is kept twice, checked, on the
external disk and in a PRIVATE Hugging Face dataset of its own.

- **The text archive** (oscr/textarchive.py): its sealed segments are already on the external disk;
  each night the segments Hugging Face lacks are sent, and each one sent is checked against its own
  SHA-256 (the `.sha256` beside it, and the SHA-256 Hugging Face's storage gives back). A sealed
  segment never changes, so it is sent once.
- **The database** (`oscr.db`, the live engine, without the archived texts): once a week
  (`OSCR_BACKUP_EVERY_DAYS`, 7) a consistent copy (SQLite's online backup) is written to the external
  disk, compressed (zstd) in parts of `PART_RAW_BYTES`, each part with its SHA-256 in `MANIFEST.json`.
  The two latest copies stay on the external disk. Hugging Face receives the parts it lacks; a slow
  night sends what it can and the next night goes on. Once a newer copy is whole there, the older one
  is deleted from the dataset and its files are deleted for good (`permanently_delete_lfs_files`), so
  that the storage holds one copy, not one per week.

It holds the authors' private contact details (`contact`): it goes ONLY to a private dataset. The
dataset is refused when it is public. It is NOT the contacts' dataset (`OSCR_CONTACTS_DATASET`): an
erasure there deletes every file but the current contacts, which would delete the backup too.

**Restoring**: `oscr backup restore <folder> <target.db>` joins the parts after checking each one,
then the whole copy against the manifest.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import retry, textarchive

#: Raw bytes per compressed part (each part is one zstd frame, compressed in memory).
PART_RAW_BYTES = 256 * 2**20
ZSTD_LEVEL = 9
#: The copies of the database kept on the external disk.
KEEP_LOCAL = 2
DEFAULT_DATASET = "OpenScientificCodeRegistry/Backup"


def _codec():
    import pyarrow as pa
    return pa.Codec("zstd", compression_level=ZSTD_LEVEL)


def sha256_of(path: Path) -> str:
    return textarchive.file_sha256(path)


def root_for(archive_root: Path) -> Path:
    """The database copies sit beside the text archive: `<archive>/../db`."""
    return archive_root.parent / "db"


def due(folder: Path, every_days: float, now: float | None = None) -> bool:
    """Whether the last whole copy is older than `every_days` (or there is none)."""
    now = time.time() if now is None else now
    copies = whole_copies(folder)
    if not copies:
        return True
    made = json.loads((copies[-1] / "MANIFEST.json").read_text())["made_at"]
    return now - made >= every_days * 86400 - 3600


def whole_copies(folder: Path) -> list[Path]:
    """The finished copies, oldest first (a copy is finished once its MANIFEST.json is written)."""
    if not folder.exists():
        return []
    return sorted(p.parent for p in folder.glob("oscr-*/MANIFEST.json"))


def snapshot(con: sqlite3.Connection, folder: Path, *, now: float | None = None,
             report: Callable[[str], None] = lambda m: None) -> Path:
    """A consistent copy of the database, compressed in checked parts, in `folder/oscr-<stamp>/`."""
    now = time.time() if now is None else now
    stamp = time.strftime("%Y%m%d-%H%M", time.localtime(now))
    target = folder / f"oscr-{stamp}"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    raw = target / "oscr.db.tmp"
    con.commit()
    copy = sqlite3.connect(raw)
    try:
        # One step: the whole database as it is at one moment (the harvester keeps writing in WAL).
        con.backup(copy)
    finally:
        copy.close()
    whole = hashlib.sha256()
    parts = []
    codec = _codec()
    with raw.open("rb") as f:
        n = 0
        while chunk := f.read(PART_RAW_BYTES):
            whole.update(chunk)
            z = codec.compress(chunk, asbytes=True)
            name = f"part-{n:04d}.zst"
            (target / name).write_bytes(z)
            parts.append({"name": name, "raw": len(chunk), "sha256": hashlib.sha256(z).hexdigest()})
            n += 1
    raw_size = raw.stat().st_size
    raw.unlink()
    manifest = {"format": "oscr-db-backup/1", "made_at": now, "raw_bytes": raw_size,
                "raw_sha256": whole.hexdigest(), "zstd_level": ZSTD_LEVEL, "parts": parts}
    # Written last: a copy without its manifest is unfinished and never sent nor kept.
    (target / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    for old in whole_copies(folder)[:-KEEP_LOCAL]:
        shutil.rmtree(old)
    for unfinished in folder.glob("oscr-*"):
        if unfinished.is_dir() and not (unfinished / "MANIFEST.json").exists() and unfinished != target:
            shutil.rmtree(unfinished)
    report(f"backup: {raw_size / 1e9:.2f} GB copied into {len(parts)} parts "
           f"({sum((target / p['name']).stat().st_size for p in parts) / 1e9:.2f} GB) in {target}")
    return target


def check_local(copy: Path) -> list[str]:
    """Each part against the manifest; returns the problems."""
    manifest = json.loads((copy / "MANIFEST.json").read_text())
    problems = []
    for p in manifest["parts"]:
        path = copy / p["name"]
        if not path.exists():
            problems.append(f"{copy.name}/{p['name']}: missing")
        elif sha256_of(path) != p["sha256"]:
            problems.append(f"{copy.name}/{p['name']}: its SHA-256 differs from the manifest")
    return problems


def restore(copy: Path, target: Path) -> str:
    """Join a copy's parts into `target`, every part and then the whole checked."""
    if problems := check_local(copy):
        raise SystemExit("; ".join(problems))
    manifest = json.loads((copy / "MANIFEST.json").read_text())
    codec = _codec()
    whole = hashlib.sha256()
    tmp = target.with_suffix(".restoring")
    with tmp.open("wb") as out:
        for p in manifest["parts"]:
            chunk = codec.decompress((copy / p["name"]).read_bytes(), decompressed_size=p["raw"], asbytes=True)
            whole.update(chunk)
            out.write(chunk)
    if whole.hexdigest() != manifest["raw_sha256"]:
        tmp.unlink()
        raise SystemExit(f"{copy.name}: the joined copy does not match its SHA-256: nothing restored")
    tmp.rename(target)
    return f"{target} restored from {copy.name} ({manifest['raw_bytes'] / 1e9:.2f} GB, checked)"


# ---------------------------------------------------------------------------------------------------
# Hugging Face


def _api():
    from huggingface_hub import HfApi

    from .scriptstore import token
    return HfApi(token=token())


def _private_dataset(api: Any, dataset: str, contacts_dataset: str = "") -> None:
    if dataset == contacts_dataset:
        raise SystemExit(f"refusing to back up into {dataset}: an erasure there deletes every file but the contacts")
    try:
        info = api.dataset_info(dataset)
    except Exception:  # noqa: BLE001, the dataset does not exist yet: made private
        api.create_repo(dataset, repo_type="dataset", private=True, exist_ok=True)
        info = api.dataset_info(dataset)
    if info.private is not True:
        raise SystemExit(f"refusing to send the database: {dataset} is not a private dataset")


def _remote(api: Any, dataset: str) -> dict[str, str]:
    """Each path, with the SHA-256 Hugging Face's storage holds for it ("" for a small file kept in git itself)."""
    out = {}
    for f in api.list_repo_tree(dataset, repo_type="dataset", recursive=True):
        if not hasattr(f, "blob_id"):
            continue                    # a folder
        lfs = getattr(f, "lfs", None)
        out[f.path] = (lfs.sha256 if hasattr(lfs, "sha256") else lfs["sha256"]) if lfs is not None else ""
    return out


def send(archive_root: Path, dataset: str, *, contacts_dataset: str = "", deadline: float | None = None,
         database: bool = False, api: Any = None, report: Callable[[str], None] = lambda m: None) -> str:
    """Send what the dataset lacks (sealed text segments, the latest database copy's parts), each one
    checked against its SHA-256 once there; then the older database copy is deleted from the dataset."""
    api = api or _api()
    _private_dataset(api, dataset, contacts_dataset)
    remote = _remote(api, dataset)
    wanted: list[tuple[Path, str, str]] = []
    for check in sorted((archive_root / "segments").glob("*.db.sha256")):
        seg = check.with_suffix("")
        wanted.append((seg, f"texts/{seg.name}", check.read_text().split()[0]))
        wanted.append((check, f"texts/{check.name}", ""))
    copies = whole_copies(root_for(archive_root))
    # The database holds the authors' private contacts, which go to their own dataset only (CLAUDE.md):
    # its copy stays on the external disk unless the owner says otherwise (OSCR_BACKUP_DB_HF=1).
    latest = copies[-1] if copies and database else None
    if latest is not None:
        manifest = json.loads((latest / "MANIFEST.json").read_text())
        for p in manifest["parts"]:
            wanted.append((latest / p["name"], f"db/{latest.name}/{p['name']}", p["sha256"]))
    sent, failed = 0, []
    for path, name, sha in wanted:
        if deadline is not None and time.time() > deadline:
            break
        if name in remote and (not sha or remote[name] == sha):
            continue
        if name in remote:
            failed.append(f"{name}: on Hugging Face with another SHA-256, sent again")
        retry.call(lambda path=path, name=name: api.upload_file(
            path_or_fileobj=str(path), path_in_repo=name, repo_id=dataset, repo_type="dataset",
            commit_message=f"Backup {time.strftime('%Y-%m-%d')}: {name}"), f"Hugging Face backup {name}")
        sent += 1
    remote = _remote(api, dataset)
    missing = [n for _, n, s in wanted if s and remote.get(n) != s]
    said = f"backup on Hugging Face ({dataset}, private): {sent} files sent"
    if missing:
        return f"{said}; {len(missing)} not there yet or not matching (the next night goes on)" + (
            f"; {'; '.join(failed)}" if failed else "")
    # The latest copy is whole there: the older copies leave the dataset, for good.
    if latest is not None:
        old = sorted({n.split("/")[1] for n in remote if n.startswith("db/") and n.split("/")[1] != latest.name})
        if old:
            from huggingface_hub import CommitOperationDelete
            api.create_commit(dataset, repo_type="dataset",
                              operations=[CommitOperationDelete(path_in_repo=f"db/{o}/", is_folder=True) for o in old],
                              commit_message=f"Backup {time.strftime('%Y-%m-%d')}: older database copies removed")
            keep = set(remote[n] for n in remote if not (n.startswith("db/") and n.split("/")[1] in old))
            stale = [f for f in api.list_lfs_files(dataset, repo_type="dataset") if f.file_oid not in keep and f.oid not in keep]
            if stale:
                api.permanently_delete_lfs_files(dataset, stale, repo_type="dataset", rewrite_history=True)
            said += f"; {len(old)} older database copy(ies) deleted"
    return said + "; every file there matches its SHA-256"


def night(con: sqlite3.Connection, cfg: dict[str, str], archive_root: Path, *, deadline: float | None = None,
          report: Callable[[str], None] = lambda m: None) -> list[str]:
    """The nightly part: a database copy when one is due, then what Hugging Face lacks."""
    said = []
    folder = root_for(archive_root)
    if due(folder, float(cfg.get("OSCR_BACKUP_EVERY_DAYS", "7"))):
        copy = snapshot(con, folder, report=report)
        if problems := check_local(copy):
            raise SystemExit("backup copy damaged as written: " + "; ".join(problems))
        said.append(f"backup: database copied to {copy}")
    dataset = cfg.get("OSCR_BACKUP_DATASET", DEFAULT_DATASET).strip()
    if dataset and dataset != "0":
        said.append(send(archive_root, dataset, contacts_dataset=cfg.get("OSCR_CONTACTS_DATASET", ""),
                         deadline=deadline, database=cfg.get("OSCR_BACKUP_DB_HF") == "1", report=report))
    return said
