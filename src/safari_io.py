"""Safari Bookmarks.plist import and safe export."""
from __future__ import annotations

import plistlib, time
from copy import deepcopy
from pathlib import Path

from src.entity import BookmarkFolder, BookmarkPage
from src.functional import _fast_folder, _fast_page
from src.safe_file import atomic_write

_SAFARI_ROOT_MAP = {"BookmarksBar": "bookmark_bar", "BookmarksMenu": "other"}
_REVERSE_ROOT_MAP = {v: k for k, v in _SAFARI_ROOT_MAP.items()}


def _parse_safari_list(node: dict, parent: BookmarkFolder | None, next_id: list[int], now: str) -> BookmarkFolder:
    folder = _fast_folder(
        str(node.get("Title", "Bookmarks")), parent, str(next_id[0]),
        node.get("WebBookmarkUUID"), now, now, now, "safari", "folder", [],
    )
    next_id[0] += 1
    for child in node.get("Children", ()):
        if not isinstance(child, dict):
            continue
        btype = child.get("WebBookmarkType")
        if btype == "WebBookmarkTypeList":
            folder.children.append(_parse_safari_list(child, folder, next_id, now))
        elif btype == "WebBookmarkTypeLeaf" and (url := child.get("URLString")):
            title = (child.get("URIDictionary") or {}).get("title") or url
            folder.children.append(_fast_page(
                str(url), str(title), folder, str(next_id[0]),
                child.get("WebBookmarkUUID"), now, now, "safari", "url",
                {"power_bookmark_meta": ""}, 0, False,
            ))
            next_id[0] += 1
    return folder


def load_safari_file(path: Path | str) -> tuple[dict, dict[str, BookmarkFolder]]:
    """Read Safari Bookmarks.plist and map BookmarksBar/BookmarksMenu to supported roots."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Safari bookmark file does not exist: {target}")
    try:
        doc = plistlib.loads(target.read_bytes())
    except Exception as exc:
        raise ValueError(f"invalid Safari plist bookmark file: {target}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("Children"), list):
        raise ValueError(f"invalid Safari plist structure: {target}")
    now, next_id = str(int(time.time())), [1]
    roots: dict[str, BookmarkFolder] = {}
    for child in doc["Children"]:
        if isinstance(child, dict) and child.get("WebBookmarkType") == "WebBookmarkTypeList":
            mapped = _SAFARI_ROOT_MAP.get(child.get("Title", ""))
            if mapped:
                roots[mapped] = _parse_safari_list(child, None, next_id, now)
    if not roots:
        roots["bookmark_bar"] = _parse_safari_list(doc, None, next_id, now)
    return doc, roots


def _dump_safari_node(node: BookmarkFolder | BookmarkPage) -> dict:
    if isinstance(node, BookmarkFolder):
        return {
            "WebBookmarkType": "WebBookmarkTypeList",
            "Title": node.name,
            "WebBookmarkUUID": node.guid.upper(),
            "Children": [_dump_safari_node(c) for c in node.children],
        }
    return {
        "WebBookmarkType": "WebBookmarkTypeLeaf",
        "URLString": node.url,
        "URIDictionary": {"title": node.name},
        "WebBookmarkUUID": node.guid.upper(),
    }


def build_safari_plist(shell: dict | None, merged: dict[str, BookmarkFolder]) -> dict:
    """Build a Safari plist dict preserving unknown top-level entries from shell."""
    doc = deepcopy(shell) if isinstance(shell, dict) else {"WebBookmarkType": "WebBookmarkTypeList", "WebBookmarkFileVersion": 1, "Children": []}
    children = doc.setdefault("Children", [])
    by_title = {c.get("Title"): idx for idx, c in enumerate(children) if isinstance(c, dict) and c.get("WebBookmarkType") == "WebBookmarkTypeList"}
    for rname, title in _REVERSE_ROOT_MAP.items():
        if rname not in merged:
            continue
        dumped = _dump_safari_node(merged[rname])
        dumped["Title"] = title
        if title in by_title:
            children[by_title[title]] = dumped
        else:
            children.append(dumped)
    return doc


def write_safari_file(path: Path | str, document: dict, *, output: bool = False, in_place: bool = False, confirm: bool = False) -> tuple[Path, Path | None]:
    target = Path(path)
    payload = plistlib.dumps(document, fmt=plistlib.FMT_BINARY)
    return target, atomic_write(target, payload, load_safari_file, output=output, in_place=in_place, confirm=confirm)
