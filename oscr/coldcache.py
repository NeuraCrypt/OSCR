"""The harvesters' HTTP cache: the recent answers on the internal disk, the old ones on the external one.

**Why** (the owner's rule, 2026-12-04 and 2026-12-27). The external disk (Expansion, a hard disk) is
written once a night, together with the site's other nightly work, never all day. A harvester's cache
(`net.Cache`, one small file per address) was on it: every request, day and night, wrote two files there.

**How.** A harvester reads and writes the cache on the internal disk only. Once a night, `move_old` sends
the answers older than `KEEP_DAYS` to the same tree on the external disk. Nothing reads them there during
the day: an address asked again after that is simply asked to its site again.
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

#: An answer stays on the internal disk this many days (a few hundred megabytes a day at most).
KEEP_DAYS = 3.0


@dataclass
class Moved:
    files: int = 0
    bytes: int = 0
    unfinished: bool = False

    def __str__(self) -> str:
        return (f"cache: {self.files} files ({self.bytes / 1e6:.0f} MB) moved to the external disk"
                + (", the rest the next night" if self.unfinished else ""))


def move_old(live: Path, cold: Path, *, keep_days: float = KEEP_DAYS, now: float | None = None,
             deadline: float | None = None) -> Moved:
    """Move the answers of `live` older than `keep_days` into `cold`. Each file is copied whole beside its
    place, then renamed, and only then removed from `live`; one rewritten meanwhile stays. `cold`'s parent
    must be there: a folder made under an unmounted disk's name would fill the internal one."""
    done = Moved()
    if not cold.parent.is_dir():
        raise FileNotFoundError(f"{cold.parent} is not there (the external disk is not mounted?)")
    limit = (time.time() if now is None else now) - keep_days * 86400
    # The two-letter folders of net.Cache only: whatever else is kept beside them stays.
    for folder in sorted(live.glob("[0-9a-f][0-9a-f]")):
        for path in sorted(folder.iterdir()):
            if deadline is not None and time.time() > deadline:
                done.unfinished = True
                return done
            seen = path.stat()
            if not path.is_file() or seen.st_mtime > limit:
                continue
            target = cold / folder.name / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".moving")
            shutil.copy2(path, tmp)
            if tmp.stat().st_size != seen.st_size or path.stat().st_mtime_ns != seen.st_mtime_ns:
                tmp.unlink()
                continue
            os.replace(tmp, target)
            path.unlink()
            done.files += 1
            done.bytes += seen.st_size
    return done
