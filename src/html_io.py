"""Netscape Bookmark HTML import and export."""
from __future__ import annotations
import html, time
from pathlib import Path
from lxml import etree
from src.entity import BookmarkFolder, BookmarkPage
from src.functional import _fast_folder, _fast_page
from src.safe_file import atomic_write

UNIX_EPOCH_MAX, _EPOCH_OFFSET, _ESCAPE = 253402300799, 11644473600, html.escape

def _ts(value: str | int | None, to_chromium: bool) -> str | None:
    if value is None or value == "": return None
    label = "HTML" if to_chromium else "Chromium"
    try: n = int(value)
    except (TypeError, ValueError) as exc: raise ValueError(f"invalid {label} timestamp: {value!r}") from exc
    sec = n if (to_chromium or n < 1000000000000) else n // 1000000 - _EPOCH_OFFSET
    if not 0 <= sec <= UNIX_EPOCH_MAX: raise ValueError(f"{label} timestamp out of range: {value!r}")
    return str((sec + _EPOCH_OFFSET) * 1000000 if to_chromium else sec)

html_seconds_to_chromium, chromium_to_html_seconds = (lambda v: _ts(v, True)), (lambda v: _ts(v, False))
def _iter_direct_dts(container: etree._Element):
    for child in container:
        if isinstance(tag := child.tag, str):
            low = tag.lower()
            if low == "dt": yield child; yield from _iter_direct_dts(child)
            elif low != "dl": yield from _iter_direct_dts(child)
def _parse_dl(dl: etree._Element, folder: BookmarkFolder, next_id: list[int], now: str) -> None:
    for dt in _iter_direct_dts(dl):
        if (node := next((it for it in dt if isinstance(it.tag, str) and it.tag.upper() in ("H3", "A")), None)) is None: continue
        title, da, lm = "".join(node.itertext()), _ts(node.get("add_date") or node.get("ADD_DATE"), True) or now, _ts(node.get("last_modified") or node.get("LAST_MODIFIED"), True) or now
        if node.tag.upper() == "H3":
            sub = _fast_folder(title, folder, str(next_id[0]), None, da, now, lm, "unknown source", "folder", []); next_id[0] += 1; sib = dt.getnext()
            while sib is not None and isinstance(sib.tag, str) and sib.tag.lower() == "p": sib = sib.getnext()
            child_dl = sib if (sib is not None and isinstance(sib.tag, str) and sib.tag.lower() == "dl") else next((it for it in dt if isinstance(it.tag, str) and it.tag.lower() == "dl"), None)
            if child_dl is not None: _parse_dl(child_dl, sub, next_id, now)
            folder.children.append(sub)
        elif url := (node.get("href") or node.get("HREF")):
            folder.children.append(_fast_page(url, title, folder, str(next_id[0]), None, da, lm, "unknown source", "url", {"power_bookmark_meta": ""}, 0, False)); next_id[0] += 1
def parse_html(source: str | Path) -> BookmarkFolder:
    path = Path(source)
    if (tree := etree.HTML(path.read_bytes(), etree.HTMLParser(encoding="utf-8", recover=True))) is None: raise ValueError(f"invalid HTML bookmark file: {path}")
    if (dl := tree.find(".//dl")) is None: raise ValueError(f"HTML bookmark file has no DL: {path}")
    now = str(int(time.time()))
    root = _fast_folder(tree.xpath("string((//h1 | //title)[1])").strip() or "Bookmarks", None, "1", None, now, now, now, "unknown source", "folder", [])
    _parse_dl(dl, root, [2], now); return root

def dumps_html(folder: BookmarkFolder) -> str:
    esc, ts, Page, Folder = _ESCAPE, _ts, BookmarkPage, BookmarkFolder
    t = esc(folder.name or "Bookmarks", True)
    lines = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>", '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">', f"<TITLE>{t}</TITLE>", f"<H1>{t}</H1>"]
    append = lines.append
    def _render(cur: BookmarkFolder, depth: int) -> None:
        indent = "    " * depth; append(f"{indent}<DL><p>")
        for c in cur.children:
            if type(c) is Page or isinstance(c, Page):
                added, mod = ts(c.date_added, False) or "0", ts(c.date_last_used, False)
                append(f'{indent}<DT><A HREF="{esc(c.url, True)}" ADD_DATE="{added}"{"" if mod is None else f" LAST_MODIFIED={chr(34)}{mod}{chr(34)}"}>{esc(c.name, True)}</A>')
            elif isinstance(c, Folder):
                added, mod = ts(c.date_added, False) or "0", ts(c.date_modified, False)
                append(f'{indent}<DT><H3 ADD_DATE="{added}"{"" if mod is None else f" LAST_MODIFIED={chr(34)}{mod}{chr(34)}"}>{esc(c.name, True)}</H3>')
                _render(c, depth + 1)
        append(f"{indent}</DL><p>")
    _render(folder, 0); return "\n".join(lines) + "\n"

dump_html = lambda folder, destination: write_html_file(destination, folder, output=True)
write_html_file = lambda path, folder, *, output=False, in_place=False, confirm=False: (Path(path), atomic_write(Path(path), dumps_html(folder), parse_html, output=output, in_place=in_place, confirm=confirm))
