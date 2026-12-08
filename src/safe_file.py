"""Shared atomic file writing primitives."""
from __future__ import annotations

import logging, os, tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)


def backup_path(path: Path) -> Path:
    stamp, index = datetime.now().strftime("%Y%m%d_%H%M%S"), 0
    while True:
        cand = path.with_name(f"{path.name}.{stamp}_bookmark_backup{f'_{index}' if index else ''}.bak")
        try:
            os.link(path, cand)
            return cand
        except FileExistsError:
            index += 1


def atomic_write(path: Path | str, data: str | bytes, validator: Callable[[Path], None], *, output: bool, in_place: bool, confirm: bool = False) -> Path | None:
    target = Path(path)
    if output == in_place:
        raise ValueError("exactly one of output or in_place is required")
    if output and target.exists():
        raise FileExistsError(f"output file already exists: {target}")
    if in_place and not target.is_file():
        raise FileNotFoundError(f"bookmark file does not exist: {target}")
    if in_place and not confirm:
        raise PermissionError("explicit confirmation required")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".bookmarkclearup-", suffix=".tmp", dir=target.parent)
    tmp = Path(name)
    try:
        if isinstance(data, bytes):
            with os.fdopen(fd, "wb") as s:
                s.write(data)
                s.flush()
                os.fsync(s.fileno())
        else:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as s:
                s.write(data)
                s.flush()
                os.fsync(s.fileno())
        validator(tmp)
        if in_place:
            backup = backup_path(target)
            os.replace(tmp, target)
            return backup
        os.link(tmp, target)
        tmp.unlink()
        return None
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("cannot clean temporary file %s: %s", tmp, exc)
        raise
