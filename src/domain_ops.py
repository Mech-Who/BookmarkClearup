"""Domain extraction, URL normalization, domain grouping, and same-domain comparison."""
from __future__ import annotations
import re, time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit
from src.entity import BookmarkFolder, BookmarkPage
from src.functional import _alloc_id, _fast_folder, _newer_key, copy_page

_TRACKING_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset({"fbclid", "gclid", "yclid", "mc_cid", "mc_eid", "spm", "ref", "igshid", "msclkid"})
_HTTP_RE = re.compile(r"^(https?)://([^/?#@\[\]\s]+)(.*)$", re.IGNORECASE)
_SAFE_QUERY_RE = re.compile(r"^[A-Za-z0-9_.\-=&~]*$")

@dataclass(frozen=True)
class DomainEntry: id: str; name: str; url: str; suffix: str; folder: str; date_added: str; date_last_used: str
@dataclass(frozen=True)
class DomainGroup: domain: str; entries: tuple[DomainEntry, ...]

_clean_host = lambda host, sw: h[4:] if ((h := host.lower().rstrip(".")) and sw and h.startswith("www.") and h.count(".") >= 2) else h
def _parse_http(url: str, strip_www: bool = True) -> tuple[str, str, int | None, str] | None:
    s = url.strip()
    if m := _HTTP_RE.match(s):
        scheme, auth, tail = m.group(1).lower(), m.group(2), m.group(3)
        if ":" in auth:
            host, ps = auth.split(":", 1)
            if not ps: port = None
            elif ps.isascii() and ps.isdigit() and (port := int(ps)) <= 65535: pass
            else: return None
        else: host, port = auth, None
        return (scheme, h, port, tail) if (h := _clean_host(host, strip_www)) else None
    if "://" not in s[:10]: return None
    p = urlsplit(s)
    if (scheme := p.scheme.lower()) not in ("http", "https") or not p.hostname: return None
    return scheme, _clean_host(p.hostname, strip_www), p.port, (p.path or "") + (f"?{p.query}" if p.query else "") + (f"#{p.fragment}" if p.fragment else "")
extract_domain = lambda url, *, strip_www=True: "" if (p := _parse_http(url, strip_www)) is None else p[1]

def normalize_url(url: str, *, strip_www: bool = True) -> str:
    if (parsed := _parse_http(url, strip_www)) is None: return url.strip()
    scheme, host, port, tail = parsed
    netloc = host if (port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443)) else f"{host}:{port}"
    if (frag := tail.find("#")) != -1: tail = tail[:frag]
    if (qpos := tail.find("?")) == -1: return f"https://{netloc}{tail.rstrip('/')}"
    path, query = tail[:qpos].rstrip("/"), tail[qpos + 1:]
    if not query: return f"https://{netloc}{path}"
    safe = bool(_SAFE_QUERY_RE.match(query))
    pairs = ((p.partition("=")[0], p.partition("=")[2]) for p in query.split("&") if p) if safe else parse_qsl(query, keep_blank_values=True)
    items = sorted((k, v) for k, v in pairs if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith(_TRACKING_PREFIXES))
    return f"https://{netloc}{path}" if not items else f"https://{netloc}{path}?{'&'.join(f'{k}={v}' for k, v in items) if safe else urlencode(items, doseq=True)}"

def url_suffix(url: str) -> str:
    if (p := _parse_http(url, False)) is not None: return p[3] if p[3].startswith("/") else f"/{p[3]}"
    sp = urlsplit(url.strip())
    return (sp.path or "/") + (f"?{sp.query}" if sp.query else "") + (f"#{sp.fragment}" if sp.fragment else "")

def find_same_domain_groups(root: BookmarkFolder, *, strip_www: bool = True, distinct_urls_only: bool = True) -> list[DomainGroup]:
    buckets, Page, Entry, parse = {}, BookmarkPage, DomainEntry, _parse_http
    def _walk(folder: BookmarkFolder, fstr: str) -> None:
        for c in folder.children:
            if type(c) is Page or not isinstance(c, BookmarkFolder):
                if (p := parse(c.url, strip_www)) is not None:
                    t = p[3]; buckets.setdefault(p[1], []).append(Entry(str(c.id), c.name, c.url, t if t.startswith("/") else f"/{t}", fstr, c.date_added, c.date_last_used))
            else: sub = c.name.strip(); _walk(c, f"/{sub}" if fstr == "/" else f"{fstr}/{sub}")
    _walk(root, "/")
    return sorted((DomainGroup(d, tuple(es)) for d, es in buckets.items() if len(es) >= 2 and (not distinct_urls_only or len({e.url for e in es}) >= 2)), key=lambda g: (-len(g.entries), g.domain))

def _apply_selections(root: BookmarkFolder, drop: set[str], move: set[str], strip_www: bool, dom_cache: dict[int, str] | None = None) -> BookmarkFolder:
    moved, used, nxt, Page, Folder = {}, set(), [1], BookmarkPage, BookmarkFolder
    def _clone(src: BookmarkFolder, parent: BookmarkFolder | None) -> BookmarkFolder:
        folder = _fast_folder(src.name, parent, _alloc_id(src.id, used, nxt), src._guid, src.date_added, src.date_last_used, src.date_modified, src.source, src.type, [])
        for c in src.children:
            if type(c) is Page or not isinstance(c, Folder):
                if drop and str(c.id) in drop: continue
                dom = dom_cache.get(id(c), "") if dom_cache is not None else (extract_domain(c.url, strip_www=strip_www) if move else "")
                if move and dom in move: moved.setdefault(dom, []).append(c)
                else: p = copy_page(c, folder); p.id = _alloc_id(p.id, used, nxt); folder.children.append(p)
            else: folder.children.append(_clone(c, folder))
        return folder
    res = _clone(root, None)
    if not moved: return res
    existing_top, ts = {c.name.strip().lower(): c for c in res.children if isinstance(c, Folder)}, str(int(time.time()))
    for dom, pages in moved.items():
        if (target := existing_top.get(dom)) is None:
            target = existing_top[dom] = _fast_folder(dom, res, _alloc_id(nxt[0], used, nxt), None, ts, ts, ts, "unknown", "folder", []); res.children.append(target)
        seen = {c.url: i for i, c in enumerate(target.children) if isinstance(c, Page)}
        for page in pages:
            if (slot := seen.get(page.url)) is None or _newer_key(page) > _newer_key(target.children[slot]):
                p = copy_page(page, target); p.id = _alloc_id(p.id, used, nxt)
                if slot is None: seen[page.url] = len(target.children); target.children.append(p)
                else: target.children[slot] = p
    return res

apply_domain_selections = lambda root, *, remove_ids=None, group_domains=None, strip_www=True: _apply_selections(root, {str(i) for i in (remove_ids or ())}, {d.lower() for d in (group_domains or ())}, strip_www)
def group_by_domain(root: BookmarkFolder, *, min_count: int = 2, strip_www: bool = True) -> BookmarkFolder:
    if min_count < 1: raise ValueError("min_count must be at least 1")
    counts, dom_cache, Page = {}, {}, BookmarkPage
    def _count(folder: BookmarkFolder) -> None:
        for c in folder.children:
            if type(c) is Page or not isinstance(c, BookmarkFolder):
                if dom := extract_domain(c.url, strip_www=strip_www): dom_cache[id(c)] = dom; counts[dom] = counts.get(dom, 0) + 1
            else: _count(c)
    _count(root); return _apply_selections(root, set(), {d for d, n in counts.items() if n >= min_count}, strip_www, dom_cache)
format_domain_report = lambda groups: "No same-domain multi-URL bookmark groups found." if not groups else "\n".join([f"Found {len(groups)} same-domain group(s):", *(line for g in groups for line in (f"\n[{g.domain}] ({len(g.entries)} bookmarks)", *(f"  - id={e.id} | {e.name} | dir={e.folder} | suffix={e.suffix} | {e.url}" for e in g.entries)))])
