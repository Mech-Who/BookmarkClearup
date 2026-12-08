"""Safe Chromium bookmark JSON I/O and backup management."""
import json, os, re  # os kept for monkeypatching os.replace / os.link in tests
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from src.entity import BookmarkFolder
from src.functional import dump_json_folder, merge, parse_json_item
from src.safe_file import atomic_write

SUPPORTED_ROOTS = ("bookmark_bar", "other", "synced")
_BACKUP_RE = re.compile(r"^.+\.(\d{8}_\d{6})_bookmark_backup(?:_\d+)?\.bak$")


def _read_roots(path: Path) -> tuple[dict, dict]:
    try:
        with path.open("r", encoding="utf-8") as s:
            doc = json.load(s)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in bookmark file: {path}") from exc
    roots = doc.get("roots") if isinstance(doc, dict) else None
    if not isinstance(roots, dict):
        raise ValueError(f"bookmark file roots must be an object: {path}")
    return doc, roots


def load_chromium_file(path: Path | str) -> tuple[dict, dict[str, BookmarkFolder]]:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"bookmark file does not exist: {path}")
    doc, roots = _read_roots(path)
    parsed: dict[str, BookmarkFolder] = {}
    for name in SUPPORTED_ROOTS:
        if name not in roots:
            continue
        if not isinstance(roots[name], dict):
            raise ValueError(f"roots.{name} must be an object: {path}")
        try:
            rd = {"date_modified": "0", "date_added": "0", "date_last_used": "0", **roots[name]}
            parsed[name] = parse_json_item(rd)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid roots.{name} in {path}: {exc}") from exc
    if not parsed:
        raise ValueError(f"bookmark file must contain at least one supported root: {path}")
    return doc, parsed


def _validate_chromium_json(path: Path) -> None:
    _, roots = _read_roots(path)
    if not any(isinstance(roots[n], dict) and roots[n].get("type") == "folder" and isinstance(roots[n].get("children"), list) for n in SUPPORTED_ROOTS if n in roots):
        raise ValueError(f"bookmark file must contain at least one supported root: {path}")


def merge_documents(*root_sets: dict[str, BookmarkFolder], strategy: str = "exact-url", cross_folder: bool = False, group_domain_min: int = 0) -> dict[str, BookmarkFolder]:
    merged = {n: merge(*(r[n] for r in root_sets if n in r), strategy=strategy, cross_folder=cross_folder) for n in SUPPORTED_ROOTS if any(n in r for r in root_sets)}
    if group_domain_min > 0:
        from src.domain_ops import group_by_domain
        merged = {n: group_by_domain(root, min_count=group_domain_min) for n, root in merged.items()}
    return merged


def output_documents(inputs: list[tuple[dict, dict[str, BookmarkFolder]]], merged: dict[str, BookmarkFolder]) -> list[dict]:
    results = []
    for doc, _ in inputs:
        orig = doc.get("roots", {})
        roots = {k: deepcopy(v) for k, v in orig.items() if k not in merged} if isinstance(orig, dict) else {}
        roots.update({n: dump_json_folder(r) for n, r in merged.items()})
        results.append({**{k: deepcopy(v) for k, v in doc.items() if k != "roots"}, "roots": roots})
    return results


def write_bookmark_file(path: Path | str, document: dict, *, output: bool = False, in_place: bool = False, confirm: bool = False) -> tuple[Path, Path | None]:
    target = Path(path)
    return target, atomic_write(target, json.dumps(document, ensure_ascii=False, indent=4), _validate_chromium_json, output=output, in_place=in_place, confirm=confirm)


def list_backups(directory: Path | str, start: datetime | None = None, end: datetime | None = None) -> list[Path]:
    directory = Path(directory)
    if not directory.is_dir():
        raise NotADirectoryError(f"backup directory does not exist: {directory}")
    out = []
    for p in directory.iterdir():
        if p.is_file() and (m := _BACKUP_RE.match(p.name)):
            try:
                stamp = datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
            except ValueError:
                continue
            if (start is None or stamp >= start) and (end is None or stamp <= end):
                out.append(p)
    return sorted(out)


def clean_backups(directory: Path | str, *, start: datetime | None = None, end: datetime | None = None, dry_run: bool = True, confirm: bool = False) -> list[Path]:
    backups = list_backups(directory, start, end)
    if not dry_run and confirm:
        for p in backups:
            p.unlink()
    return backups
