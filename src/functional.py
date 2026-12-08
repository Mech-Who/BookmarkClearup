"""Functional operations for parsing, merging, and serializing bookmark trees."""
from __future__ import annotations

import json, time
from copy import deepcopy
from pathlib import Path
from typing import Generator

from src.entity import BookmarkBase, BookmarkFolder, BookmarkPage

_SCALAR = (str, int, float, bool, type(None))


def _fast_page(url, name, parent, id_, guid, da, dlu, src, typ, meta, vc, si, path=None) -> BookmarkPage:
    p = BookmarkPage.__new__(BookmarkPage)
    p.url, p.name, p.parent, p._path = url, name, parent, path
    p.id, p._guid, p.date_added, p.date_last_used = id_, guid, da, dlu
    p.source, p.type, p.meta_info, p.visit_count, p.show_icon = src, typ, meta, vc, si
    return p


def _fast_folder(name, parent, id_, guid, da, dlu, dm, src, typ, children, path=None) -> BookmarkFolder:
    f = BookmarkFolder.__new__(BookmarkFolder)
    f.name, f.parent, f._path, f.id, f._guid = name, parent, path, id_, guid
    f.date_added, f.date_last_used, f.date_modified = da, dlu, dm
    f.source, f.type, f.children = src, typ, children
    return f


def _next_id_from(d: dict):
    if "id" in d:
        id_ = d["id"]
        if isinstance(id_, int) and id_ >= BookmarkBase.count_n:
            BookmarkBase.count_n = id_ + 1
        return id_
    id_ = BookmarkBase.count_n
    BookmarkBase.count_n += 1
    return id_


def parse_json_item(d: dict, parent: BookmarkBase | None = None) -> BookmarkFolder | BookmarkPage:
    t = d["type"]
    name = d.get("name", "Unknown")
    now = str(int(time.time())) if ("date_added" not in d or "date_last_used" not in d) else ""
    da, dlu, src, guid, id_ = d.get("date_added", now), d.get("date_last_used", now), d.get("source", "unknown source"), d.get("guid"), _next_id_from(d)
    if t == "folder":
        folder = _fast_folder(name, parent, id_, guid, da, dlu, d["date_modified"], src, t, [])
        folder.children = [parse_json_item(c, folder) for c in d["children"]]
        return folder
    if t == "url":
        meta = d.get("meta_info")
        return _fast_page(d["url"], name, parent, id_, guid, da, dlu, src, t, {"power_bookmark_meta": ""} if meta is None else meta, d.get("visit_count", 0), d.get("show_icon", False))
    raise ValueError(f"Unknown bookmark type: {t}")


def _newer_key(p: BookmarkPage) -> tuple[int, int]:
    try:
        u = int(p.date_last_used)
    except (TypeError, ValueError):
        u = 0
    try:
        a = int(p.date_added)
    except (TypeError, ValueError):
        a = 0
    return u, a


def _dir_tuple(page: BookmarkPage) -> tuple[str, ...]:
    if page.parent is None:
        return tuple(p.strip() for p in page.path.parts[1:-1])
    parts, cur = [], page.parent
    while cur is not None and cur.parent is not None:
        parts.append(cur.name.strip())
        cur = cur.parent
    parts.reverse()
    return tuple(parts)


def copy_page(p: BookmarkPage, parent: BookmarkFolder | None = None) -> BookmarkPage:
    m = p.meta_info
    meta = {k: (v if isinstance(v, _SCALAR) else deepcopy(v)) for k, v in m.items()} if isinstance(m, dict) else deepcopy(m)
    return _fast_page(p.url, p.name, p.parent if parent is None else parent, p.id, p._guid, p.date_added, p.date_last_used, p.source, p.type, meta, p.visit_count, p.show_icon, p._path if parent is None else None)


def _alloc_id(cand, used: set[str], nxt: list[int]) -> str:
    s = str(cand)
    if s not in used:
        used.add(s)
        return s
    n = nxt[0]
    while str(n) in used:
        n += 1
    nxt[0] = n + 1
    out = str(n)
    used.add(out)
    return out


def _put_page(child: BookmarkPage, dkey: tuple[str, ...], raw: tuple[str, ...], root: BookmarkFolder, target: BookmarkFolder | None, index: dict, folders: dict, used: set[str], nxt: list[int], key_fn, cross_folder: bool) -> None:
    key = (() if cross_folder else dkey, key_fn(child.url))
    hit = index.get(key)
    if hit is None:
        if target is None:
            target = folders.get(dkey)
            if target is None:
                cur, prefix, ts = root, (), str(int(time.time()))
                for norm, rname in zip(dkey, raw):
                    prefix += (norm,)
                    if (sub := folders.get(prefix)) is None:
                        sub = _fast_folder(rname, cur, _alloc_id(nxt[0], used, nxt), None, ts, ts, ts, "unknown", "folder", [])
                        cur.children.append(sub)
                        folders[prefix] = sub
                    cur = sub
                target = cur
        p = copy_page(child, target)
        p.id = _alloc_id(p.id, used, nxt)
        index[key] = (target, len(target.children), _newer_key(child))
        target.children.append(p)
    else:
        nk = _newer_key(child)
        if nk > hit[2]:
            p = copy_page(child, hit[0])
            p.id = _alloc_id(p.id, used, nxt)
            hit[0].children[hit[1]] = p
            index[key] = (hit[0], hit[1], nk)


def _clone_and_coalesce(src: BookmarkFolder, parent: BookmarkFolder | None, dkey: tuple[str, ...], index: dict, folders: dict, used: set[str], nxt: list[int], key_fn, cross_folder: bool) -> BookmarkFolder:
    folder = _fast_folder(src.name, parent, _alloc_id(src.id, used, nxt), src._guid, src.date_added, src.date_last_used, src.date_modified, src.source, src.type, [])
    folders.setdefault(dkey, folder)
    for c in src.children:
        if isinstance(c, BookmarkFolder):
            folder.children.append(_clone_and_coalesce(c, folder, dkey + (c.name.strip(),), index, folders, used, nxt, key_fn, cross_folder))
        else:
            _put_page(c, dkey, dkey, folder, folder, index, folders, used, nxt, key_fn, cross_folder)
    return folder


def _merge_source(src: BookmarkFolder, dkey: tuple[str, ...], raw: tuple[str, ...], root: BookmarkFolder, index: dict, folders: dict, used: set[str], nxt: list[int], key_fn, cross_folder: bool) -> None:
    for c in src.children:
        if isinstance(c, BookmarkFolder):
            _merge_source(c, dkey + (c.name.strip(),), raw + (c.name,), root, index, folders, used, nxt, key_fn, cross_folder)
        else:
            _put_page(c, dkey, raw, root, None, index, folders, used, nxt, key_fn, cross_folder)


def merge(*bmfs: BookmarkFolder, strategy: str = "exact-url", cross_folder: bool = False) -> BookmarkFolder:
    if not bmfs:
        raise ValueError("merge requires at least one bookmark tree")
    if strategy == "exact-url":
        key_fn = lambda u: u
    elif strategy == "normalized-url":
        from src.domain_ops import normalize_url
        key_fn = normalize_url
    else:
        raise ValueError(f"unsupported merge strategy: {strategy}")
    index, folders, used, nxt = {}, {}, set(), [1]
    res = _clone_and_coalesce(bmfs[0], None, (), index, folders, used, nxt, key_fn, cross_folder)
    for src in bmfs[1:]:
        _merge_source(src, (), (), res, index, folders, used, nxt, key_fn, cross_folder)
    return res


merge_two = lambda bmf1, bmf2: merge(bmf1, bmf2)


def deduplication(bmf1: BookmarkFolder, bmf2: BookmarkFolder) -> list[BookmarkPage]:
    seen = {(_dir_tuple(p), p.url): p for p in visit(bmf1)}
    pos, result = {}, []
    for p in visit(bmf2):
        key = (_dir_tuple(p), p.url)
        if key not in seen:
            seen[key], pos[key] = p, len(result)
            result.append(p)
        elif key in pos and _newer_key(p) > _newer_key(seen[key]):
            seen[key] = result[pos[key]] = p
    return result


def insert(bmf: BookmarkFolder, bmp: BookmarkPage) -> None:
    cur = bmf
    for seg in _dir_tuple(bmp):
        if (found := next((c for c in cur.children if isinstance(c, BookmarkFolder) and c.name.strip() == seg), None)) is None:
            ts = str(int(time.time()))
            found = BookmarkFolder(name=seg, parent=cur, type="folder", source="unknown", date_modified=ts, date_added=ts, date_last_used=ts)
            cur.children.append(found)
        cur = found
    bmp.parent, bmp._path = cur, None
    cur.children.append(bmp)


dump_html = lambda bmf, save_name: __import__("src.html_io", fromlist=["dump_html"]).dump_html(bmf, save_name)


def dump_json_page(bmp: BookmarkPage) -> dict:
    return {"date_added": bmp.date_added, "date_last_used": bmp.date_last_used, "guid": bmp.guid, "id": bmp.id, "name": bmp.name, "source": bmp.source, "type": bmp.type, "meta_info": bmp.meta_info, "show_icon": bmp.show_icon, "visit_count": bmp.visit_count, "url": bmp.url}


def dump_json_folder(bmf: BookmarkFolder) -> dict:
    children = [dump_json_folder(c) if isinstance(c, BookmarkFolder) else dump_json_page(c) if isinstance(c, BookmarkPage) else (_ for _ in ()).throw(TypeError(f"Unknown type of child: {type(c)}")) for c in bmf.children]
    return {"date_added": bmf.date_added, "date_last_used": bmf.date_last_used, "guid": bmf.guid, "id": bmf.id, "name": bmf.name, "source": bmf.source, "type": bmf.type, "date_modified": bmf.date_modified, "children": children}


def dump_json(bmf: BookmarkFolder, save_path: Path | str) -> None:
    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(dump_json_folder(bmf), f, indent=4)


def visit(bmf: BookmarkFolder) -> Generator[BookmarkPage, None, None]:
    for item in bmf.children:
        if isinstance(item, BookmarkPage):
            yield item
        elif isinstance(item, BookmarkFolder):
            yield from visit(item)
        else:
            raise TypeError(f"Unknown type: {type(item)}")
