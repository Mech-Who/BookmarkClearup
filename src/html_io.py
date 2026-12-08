"""Netscape Bookmark HTML import and export."""
from __future__ import annotations

import html, time
from pathlib import Path
from lxml import etree

from src.entity import BookmarkFolder, BookmarkPage
from src.functional import _fast_folder, _fast_page
from src.safe_file import atomic_write

UNIX_EPOCH_MAX = 253402300799
_EPOCH_OFFSET = 11644473600
_ESCAPE = html.escape


def html_seconds_to_chromium(value: str | int | None) -> str | None:
    if value in (None, ""):
        return None
    try:
        seconds = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid HTML timestamp: {value!r}") from exc
    if not 0 <= seconds <= UNIX_EPOCH_MAX:
        raise ValueError(f"HTML timestamp out of range: {value!r}")
    return str((seconds + _EPOCH_OFFSET) * 1000000)


def chromium_to_html_seconds(value: str | int | None) -> str | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid Chromium timestamp: {value!r}") from exc
    seconds = number if number < 1000000000000 else number // 1000000 - _EPOCH_OFFSET
    if not 0 <= seconds <= UNIX_EPOCH_MAX:
        raise ValueError(f"Chromium timestamp out of range: {value!r}")
    return str(seconds)


def _iter_direct_dts(container: etree._Element):
    for child in container:
        tag = child.tag
        if isinstance(tag, str):
            low = tag.lower()
            if low == "dt":
                yield child
                yield from _iter_direct_dts(child)
            elif low != "dl":
                yield from _iter_direct_dts(child)


def _parse_dl(dl: etree._Element, folder: BookmarkFolder, next_id: list[int], now: str) -> None:
    children = folder.children
    for dt in _iter_direct_dts(dl):
        node = next((it for it in dt if isinstance(it.tag, str) and it.tag.upper() in ("H3", "A")), None)
        if node is None:
            continue
        title = "".join(node.itertext())
        da = html_seconds_to_chromium(node.get("add_date") or node.get("ADD_DATE")) or now
        lm = html_seconds_to_chromium(node.get("last_modified") or node.get("LAST_MODIFIED")) or now
        if node.tag.upper() == "H3":
            sub = _fast_folder(title, folder, str(next_id[0]), None, da, now, lm, "unknown source", "folder", [])
            next_id[0] += 1
            sib = dt.getnext()
            while sib is not None and isinstance(sib.tag, str) and sib.tag.lower() == "p":
                sib = sib.getnext()
            child_dl = sib if (sib is not None and isinstance(sib.tag, str) and sib.tag.lower() == "dl") else next((it for it in dt if isinstance(it.tag, str) and it.tag.lower() == "dl"), None)
            if child_dl is not None:
                _parse_dl(child_dl, sub, next_id, now)
            children.append(sub)
        elif url := (node.get("href") or node.get("HREF")):
            children.append(_fast_page(url, title, folder, str(next_id[0]), None, da, lm, "unknown source", "url", {"power_bookmark_meta": ""}, 0, False))
            next_id[0] += 1


def parse_html(source: str | Path) -> BookmarkFolder:
    path = Path(source)
    tree = etree.HTML(path.read_bytes(), etree.HTMLParser(encoding="utf-8", recover=True))
    if tree is None:
        raise ValueError(f"invalid HTML bookmark file: {path}")
    if (dl := tree.find(".//dl")) is None:
        raise ValueError(f"HTML bookmark file has no DL: {path}")
    now = str(int(time.time()))
    heading = tree.xpath("string((//h1 | //title)[1])").strip() or "Bookmarks"
    root = _fast_folder(heading, None, "1", None, now, now, now, "unknown source", "folder", [])
    _parse_dl(dl, root, [2], now)
    return root


def _render(folder: BookmarkFolder, lines: list[str], depth: int = 0) -> None:
    indent = "    " * depth
    lines.append(f"{indent}<DL><p>")
    for c in folder.children:
        if isinstance(c, BookmarkFolder):
            added, mod = chromium_to_html_seconds(c.date_added) or "0", chromium_to_html_seconds(c.date_modified)
            lines.append(f'{indent}<DT><H3 ADD_DATE="{added}"{f" LAST_MODIFIED={chr(34)}{mod}{chr(34)}" if mod is not None else ""}>{_ESCAPE(c.name, True)}</H3>')
            _render(c, lines, depth + 1)
        elif isinstance(c, BookmarkPage):
            added, mod = chromium_to_html_seconds(c.date_added) or "0", chromium_to_html_seconds(c.date_last_used)
            lines.append(f'{indent}<DT><A HREF="{_ESCAPE(c.url, True)}" ADD_DATE="{added}"{f" LAST_MODIFIED={chr(34)}{mod}{chr(34)}" if mod is not None else ""}>{_ESCAPE(c.name, True)}</A>')
    lines.append(f"{indent}</DL><p>")


def dumps_html(folder: BookmarkFolder) -> str:
    t = _ESCAPE(folder.name or "Bookmarks", True)
    lines = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>", '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">', f"<TITLE>{t}</TITLE>", f"<H1>{t}</H1>"]
    _render(folder, lines)
    return "\n".join(lines) + "\n"


dump_html = lambda folder, destination: write_html_file(destination, folder, output=True)


def write_html_file(path: str | Path, folder: BookmarkFolder, *, output: bool = False, in_place: bool = False, confirm: bool = False) -> tuple[Path, Path | None]:
    target = Path(path)
    return target, atomic_write(target, dumps_html(folder), parse_html, output=output, in_place=in_place, confirm=confirm)
