"""The journals' private files: worked on the internal disk, copied once a night to the external one.

**Why** (the owner's rule, 2026-12-27). The external disk (Expansion, a hard disk) is not kept busy all
day: it is written once a night, together with the site's other nightly work. The journals' findings were
on it, and `oscr journals intake` opened them there every hour, so the disk never rested.

**How.** The findings, the hand-labelled sample and the submissions' keys live in one folder of the
internal disk (the main checkout's data/review). `oscr journals intake`, every hour, calls `night`: while
the nightly publication runs, and only once per night (`DUE_S`), what changed is copied to the same names
in the external folder. If no publication ran for `OVERDUE_S`, the copy is made anyway. The hour of the
last copy is kept on the internal disk (`STAMP`), so asking whether a copy is due never wakes the other
disk. Nothing is removed on either side; the external disk unplugged costs the copy and nothing else.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from .secondread import nightly_holds

#: The hour of the last copy, a file of the internal folder.
STAMP = "last-copy"
#: Once a night: the publication starts at 04:17 and may be resumed in the day.
DUE_S = 18 * 3600.0
OVERDUE_S = 48 * 3600.0


def due(live: Path, publishing: bool, now: float) -> bool:
    """Whether the copy is made now. Reads the internal disk only."""
    try:
        age = now - float((live / STAMP).read_text())
    except (FileNotFoundError, ValueError):
        age = DUE_S  # never copied: at the next publication
    return age >= OVERDUE_S or (publishing and age >= DUE_S)


def _changed(path: Path, target: Path) -> bool:
    # Two seconds of tolerance: a disk may keep its files' hours to the second only.
    return not target.exists() or abs(target.stat().st_mtime - path.stat().st_mtime) >= 2


def _results(live: Path) -> list[Path]:
    """The files worth a copy: neither a submission being read (`tmp*`, deleted at its end), nor SQLite's
    side files, nor the hour of the last copy."""
    return [p for p in sorted(live.rglob("*"))
            if p.is_file() and p.name != STAMP and not p.name.endswith(("-wal", "-shm", "-journal"))
            and not any(part.startswith("tmp") for part in p.relative_to(live).parts[:-1])]


def copy(live: Path, external: Path) -> tuple[int, int]:
    """What changed in `live`, copied under the same names in `external`: (files, bytes). A database is
    copied by SQLite itself, whole even while another task writes it. Each file is written beside its
    place, then renamed: a copy cut short leaves the one of the night before."""
    if not external.is_dir():
        raise FileNotFoundError(f"{external} is not there (the external disk is not mounted?)")
    files = size = 0
    for path in _results(live):
        target = external / path.relative_to(live)
        if not _changed(path, target):
            continue
        seen = path.stat()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".copying")
        tmp.unlink(missing_ok=True)
        if path.suffix == ".db":
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as src, closing(sqlite3.connect(tmp)) as dst:
                src.backup(dst)
                if (said := dst.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
                    raise OSError(f"{path.name}: the copy is damaged ({said})")
            os.utime(tmp, ns=(seen.st_atime_ns, seen.st_mtime_ns))
        else:
            shutil.copy2(path, tmp)
        os.replace(tmp, target)
        files += 1
        size += seen.st_size
    return files, size


def night(live: Path | str, external: Path | str, lock: Path | str, *, now: Callable[[], float] = time.time,
          report: Callable[[str], None] = print) -> bool:
    """The night's copy, when it is due. A failure is said and tried again the next hour, nothing lost."""
    live, external = Path(live), Path(external)
    if not due(live, nightly_holds(Path(lock)), now()):
        return False
    try:
        files, size = copy(live, external)
    except (OSError, sqlite3.Error) as e:
        report(f"copy to the external disk: not made ({e}), tried again in an hour")
        return False
    (live / STAMP).write_text(repr(now()))
    report(f"copy to the external disk: {files} files, {size / 1e6:.1f} MB")
    return True
