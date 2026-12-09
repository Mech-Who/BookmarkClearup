"""Functional operations for parsing, merging, and serializing bookmark trees."""
from __future__ import annotations
import json, time, uuid
from copy import deepcopy
from pathlib import Path
from typing import Generator
from src.entity import BookmarkBase, BookmarkFolder, BookmarkPage

_SCALAR = (str, int, float, bool, type(None))

def _fast_page(url, name, parent, id_, guid, da, dlu, src, typ, meta, vc, si, path=None) -> BookmarkPage:
    p = BookmarkPage.__new__(BookmarkPage)
    p.url, p.name, p.parent, p._path, p.id, p._guid, p.date_added, p.date_last_used, p.source, p.type, p.meta_info, p.visit_count, p.show_icon = url, name, parent, path, id_, guid, da, dlu, src, typ, meta, vc, si
    return p

def _fast_folder(name, parent, id_, guid, da, dlu, dm, src, typ, children, path=None) -> BookmarkFolder:
    f = BookmarkFolder.__new__(BookmarkFolder)
    f.name, f.parent, f._path, f.id, f._guid, f.date_added, f.date_last_used, f.date_modified, f.source, f.type, f.children = name, parent, path, id_, guid, da, dlu, dm, src, typ, children
    return f

def parse_json_item(d: dict, parent: BookmarkBase | None = None) -> BookmarkFolder | BookmarkPage:
    now, fp, ff = "", _fast_page, _fast_folder
    def _parse(item: dict, par: BookmarkBase | None):
        nonlocal now
        t = item["type"]
        if "id" in item:
            id_ = item["id"]
            if type(id_) is int and id_ >= BookmarkBase.count_n: BookmarkBase.count_n = id_ + 1
        else: id_, BookmarkBase.count_n = BookmarkBase.count_n, BookmarkBase.count_n + 1
        da, dlu = item.get("date_added"), item.get("date_last_used")
        if da is None or dlu is None: now = now or str(int(time.time())); da, dlu = (now if da is None else da), (now if dlu is None else dlu)
        name, src, guid = item.get("name", "Unknown"), item.get("source", "unknown source"), item.get("guid")
        if t == "url":
            return fp(item["url"], name, par, id_, guid, da, dlu, src, t, {"power_bookmark_meta": ""} if (m := item.get("meta_info")) is None else m, item.get("visit_count", 0), item.get("show_icon", False))
        if t == "folder":
            f = ff(name, par, id_, guid, da, dlu, item["date_modified"], src, t, []); f.children = [_parse(c, f) for c in item["children"]]; return f
        raise ValueError(f"Unknown bookmark type: {t}")
    return _parse(d, parent)

def _newer_key(p: BookmarkPage) -> tuple[int, int]:
    try: u = int(p.date_last_used)
    except (TypeError, ValueError): u = 0
    try: a = int(p.date_added)
    except (TypeError, ValueError): a = 0
    return u, a
def _dir_tuple(page: BookmarkPage) -> tuple[str, ...]:
    if page.parent is None: return tuple(p.strip() for p in page.path.parts[1:-1])
    parts, cur = [], page.parent
    while cur is not None and cur.parent is not None: parts.append(cur.name.strip()); cur = cur.parent
    return tuple(reversed(parts))
def copy_page(p: BookmarkPage, parent: BookmarkFolder | None = None) -> BookmarkPage:
    m = p.meta_info
    meta = ({"power_bookmark_meta": m["power_bookmark_meta"]} if (len(m) == 1 and "power_bookmark_meta" in m and type(m["power_bookmark_meta"]) is str) else {k: (v if isinstance(v, _SCALAR) else deepcopy(v)) for k, v in m.items()}) if type(m) is dict else deepcopy(m)
    return _fast_page(p.url, p.name, p.parent if parent is None else parent, p.id, p._guid, p.date_added, p.date_last_used, p.source, p.type, meta, p.visit_count, p.show_icon, p._path if parent is None else None)
def _alloc_id(cand, used: set[str], nxt: list[int]) -> str:
    s = cand if type(cand) is str else str(cand)
    if s not in used: used.add(s); return s
    n = nxt[0]
    while (out := str(n)) in used: n += 1
    nxt[0] = n + 1; used.add(out); return out

def merge(*bmfs: BookmarkFolder, strategy: str = "exact-url", cross_folder: bool = False) -> BookmarkFolder:
    if not bmfs: raise ValueError("merge requires at least one bookmark tree")
    if strategy == "exact-url": key_fn = None
    elif strategy == "normalized-url": from src.domain_ops import normalize_url; key_fn = normalize_url
    else: raise ValueError(f"unsupported merge strategy: {strategy}")
    index, folders, used, nxt, ts, Page, Folder, alloc, cp = {}, {}, set(), [1], "", BookmarkPage, BookmarkFolder, _alloc_id, copy_page
    def put_page(child: BookmarkPage, dkey: tuple[str, ...], raw: tuple[str, ...], target: BookmarkFolder | None) -> None:
        nonlocal ts
        u = child.url if key_fn is None else key_fn(child.url)
        key = u if cross_folder else (dkey, u)
        if (hit := index.get(key)) is None:
            if target is None and (target := folders.get(dkey)) is None:
                ts, cur, prefix = ts or str(int(time.time())), res, ()
                for norm, rname in zip(dkey, raw):
                    prefix += (norm,)
                    if (sub := folders.get(prefix)) is None: sub = folders[prefix] = _fast_folder(rname, cur, alloc(nxt[0], used, nxt), None, ts, ts, ts, "unknown", "folder", []); cur.children.append(sub)
                    cur = sub
                target = cur
            p = cp(child, target); p.id = alloc(p.id, used, nxt); index[key] = [target, len(target.children), None]; target.children.append(p)
        else:
            existing_nk = hit[2] if hit[2] is not None else _newer_key(hit[0].children[hit[1]]); hit[2] = existing_nk
            if (nk := _newer_key(child)) > existing_nk: p = cp(child, hit[0]); p.id = alloc(p.id, used, nxt); hit[0].children[hit[1]], hit[2] = p, nk
    def walk(src: BookmarkFolder, parent: BookmarkFolder | None, dkey: tuple[str, ...], raw: tuple[str, ...], is_base: bool) -> BookmarkFolder | None:
        f = _fast_folder(src.name, parent, alloc(src.id, used, nxt), src._guid, src.date_added, src.date_last_used, src.date_modified, src.source, src.type, []) if is_base else None
        if f is not None: folders.setdefault(dkey, f)
        for c in src.children:
            if type(c) is Page or not isinstance(c, Folder): put_page(c, dkey, dkey if is_base else raw, f)
            elif (sub := walk(c, f, dkey + (c.name.strip(),), raw + (c.name,), is_base)) is not None and f is not None: f.children.append(sub)
        return f
    res = walk(bmfs[0], None, (), (), True)
    for src in bmfs[1:]: walk(src, None, (), (), False)
    return res  # type: ignore[return-value]

merge_two = lambda bmf1, bmf2: merge(bmf1, bmf2)
dump_html = lambda bmf, save_name: __import__("src.html_io", fromlist=["dump_html"]).dump_html(bmf, save_name)
dump_json_page = lambda bmp: {"date_added": bmp.date_added, "date_last_used": bmp.date_last_used, "guid": bmp.guid, "id": bmp.id, "name": bmp.name, "source": bmp.source, "type": bmp.type, "meta_info": bmp.meta_info, "show_icon": bmp.show_icon, "visit_count": bmp.visit_count, "url": bmp.url}

def deduplication(bmf1: BookmarkFolder, bmf2: BookmarkFolder) -> list[BookmarkPage]:
    seen, pos, result = {(_dir_tuple(p), p.url): p for p in visit(bmf1)}, {}, []
    for p in visit(bmf2):
        key = (_dir_tuple(p), p.url)
        if key not in seen: seen[key], pos[key] = p, len(result); result.append(p)
        elif key in pos and _newer_key(p) > _newer_key(seen[key]): seen[key] = result[pos[key]] = p
    return result

def insert(bmf: BookmarkFolder, bmp: BookmarkPage) -> None:
    cur = bmf
    for seg in _dir_tuple(bmp):
        if (found := next((c for c in cur.children if isinstance(c, BookmarkFolder) and c.name.strip() == seg), None)) is None:
            ts = str(int(time.time())); found = BookmarkFolder(name=seg, parent=cur, type="folder", source="unknown", date_modified=ts, date_added=ts, date_last_used=ts); cur.children.append(found)
        cur = found
    bmp.parent, bmp._path = cur, None; cur.children.append(bmp)

def dump_json_folder(bmf: BookmarkFolder) -> dict:
    Folder, Page, uuid4 = BookmarkFolder, BookmarkPage, uuid.uuid4
    def _dump(folder: BookmarkFolder) -> dict:
        out = []; append = out.append
        for c in folder.children:
            if type(c) is Page or isinstance(c, Page):
                if (g := c._guid) is None: g = c._guid = str(uuid4())
                append({"date_added": c.date_added, "date_last_used": c.date_last_used, "guid": g, "id": c.id, "name": c.name, "source": c.source, "type": c.type, "meta_info": c.meta_info, "show_icon": c.show_icon, "visit_count": c.visit_count, "url": c.url})
            elif isinstance(c, Folder): append(_dump(c))
            else: raise TypeError(f"Unknown type of child: {type(c)}")
        if (g := folder._guid) is None: g = folder._guid = str(uuid4())
        return {"date_added": folder.date_added, "date_last_used": folder.date_last_used, "guid": g, "id": folder.id, "name": folder.name, "source": folder.source, "type": folder.type, "date_modified": folder.date_modified, "children": out}
    return _dump(bmf)

def dump_json(bmf: BookmarkFolder, save_path: Path | str) -> None:
    with open(save_path, "w", encoding="utf-8") as f: json.dump(dump_json_folder(bmf), f, indent=4)
def visit(bmf: BookmarkFolder) -> Generator[BookmarkPage, None, None]:
    Folder, Page = BookmarkFolder, BookmarkPage
    for item in bmf.children:
        if type(item) is Page or isinstance(item, Page): yield item
        elif isinstance(item, Folder): yield from visit(item)
        else: raise TypeError(f"Unknown type: {type(item)}")
