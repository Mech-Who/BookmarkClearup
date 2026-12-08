"""Domain extraction, URL normalization, domain grouping, and same-domain comparison."""
from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.entity import BookmarkFolder, BookmarkPage
from src.functional import _alloc_id, _dir_tuple, _fast_folder, _newer_key, copy_page, visit

_TRACKING_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset({"fbclid", "gclid", "yclid", "mc_cid", "mc_eid", "spm", "ref", "igshid", "msclkid"})


@dataclass(frozen=True)
class DomainEntry:
    id: str
    name: str
    url: str
    suffix: str
    folder: str
    date_added: str
    date_last_used: str


@dataclass(frozen=True)
class DomainGroup:
    domain: str
    entries: tuple[DomainEntry, ...]


def extract_domain(url: str, *, strip_www: bool = True) -> str:
    """Return normalized lowercase domain for HTTP(S) URLs, or empty string."""
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname.lower().rstrip(".")
    if strip_www and host.startswith("www.") and host.count(".") >= 2:
        host = host[4:]
    return host


def normalize_url(url: str, *, strip_www: bool = True) -> str:
    """Canonicalize HTTP(S) URLs for deduplication (scheme, host, port, slash, tracking params, fragment)."""
    raw = url.strip()
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return raw
    host = extract_domain(raw, strip_www=strip_www)
    port = parts.port
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if (port is None or default_port) else f"{host}:{port}"
    path = parts.path.rstrip("/")
    query_items = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith(_TRACKING_PREFIXES)
    ]
    query_items.sort()
    return urlunsplit(("https", netloc, path, urlencode(query_items, doseq=True), ""))


def url_suffix(url: str) -> str:
    """Return the path + query + fragment portion of a URL for side-by-side comparison."""
    parts = urlsplit(url.strip())
    suffix = parts.path or "/"
    if parts.query:
        suffix += f"?{parts.query}"
    if parts.fragment:
        suffix += f"#{parts.fragment}"
    return suffix


def find_same_domain_groups(root: BookmarkFolder, *, strip_www: bool = True, distinct_urls_only: bool = True) -> list[DomainGroup]:
    """Find domains that appear multiple times (optionally only those with distinct URLs/suffixes)."""
    buckets: dict[str, list[DomainEntry]] = {}
    for page in visit(root):
        domain = extract_domain(page.url, strip_www=strip_www)
        if not domain:
            continue
        folder_str = "/" + "/".join(_dir_tuple(page))
        buckets.setdefault(domain, []).append(
            DomainEntry(
                id=str(page.id),
                name=page.name,
                url=page.url,
                suffix=url_suffix(page.url),
                folder=folder_str,
                date_added=page.date_added,
                date_last_used=page.date_last_used,
            )
        )
    groups: list[DomainGroup] = []
    for domain, entries in buckets.items():
        if len(entries) < 2:
            continue
        if distinct_urls_only and len({e.url for e in entries}) < 2:
            continue
        groups.append(DomainGroup(domain=domain, entries=tuple(entries)))
    groups.sort(key=lambda g: (-len(g.entries), g.domain))
    return groups


def _clone_filtered(
    src: BookmarkFolder,
    parent: BookmarkFolder | None,
    remove_ids: set[str],
    move_domains: set[str],
    strip_www: bool,
    moved: dict[str, list[BookmarkPage]],
    used: set[str],
    nxt: list[int],
) -> BookmarkFolder:
    folder = _fast_folder(src.name, parent, _alloc_id(src.id, used, nxt), src._guid, src.date_added, src.date_last_used, src.date_modified, src.source, src.type, [])
    for child in src.children:
        if isinstance(child, BookmarkFolder):
            folder.children.append(_clone_filtered(child, folder, remove_ids, move_domains, strip_www, moved, used, nxt))
        else:
            if str(child.id) in remove_ids:
                continue
            dom = extract_domain(child.url, strip_www=strip_www)
            if dom and dom in move_domains:
                moved.setdefault(dom, []).append(child)
            else:
                p = copy_page(child, folder)
                p.id = _alloc_id(p.id, used, nxt)
                folder.children.append(p)
    return folder


def apply_domain_selections(
    root: BookmarkFolder,
    *,
    remove_ids: set[str] | None = None,
    group_domains: set[str] | None = None,
    strip_www: bool = True,
) -> BookmarkFolder:
    """Return a new tree with user-deselected page IDs removed and chosen domains grouped into folders."""
    drop = {str(i) for i in (remove_ids or ())}
    move = {d.lower() for d in (group_domains or ())}
    moved: dict[str, list[BookmarkPage]] = {}
    used: set[str] = set()
    nxt = [1]
    res = _clone_filtered(root, None, drop, move, strip_www, moved, used, nxt)
    if not moved:
        return res
    existing_top = {c.name.strip().lower(): c for c in res.children if isinstance(c, BookmarkFolder)}
    ts = str(int(time.time()))
    for dom, pages in moved.items():
        target = existing_top.get(dom)
        if target is None:
            target = _fast_folder(dom, res, _alloc_id(nxt[0], used, nxt), None, ts, ts, ts, "unknown", "folder", [])
            res.children.append(target)
            existing_top[dom] = target
        seen_urls: dict[str, int] = {c.url: idx for idx, c in enumerate(target.children) if isinstance(c, BookmarkPage)}
        for page in pages:
            slot = seen_urls.get(page.url)
            if slot is None:
                p = copy_page(page, target)
                p.id = _alloc_id(p.id, used, nxt)
                seen_urls[page.url] = len(target.children)
                target.children.append(p)
            elif _newer_key(page) > _newer_key(target.children[slot]):
                p = copy_page(page, target)
                p.id = _alloc_id(p.id, used, nxt)
                target.children[slot] = p
    return res


def group_by_domain(root: BookmarkFolder, *, min_count: int = 2, strip_www: bool = True) -> BookmarkFolder:
    """Group bookmarks sharing a domain with at least min_count items into top-level <domain> folders."""
    if min_count < 1:
        raise ValueError("min_count must be at least 1")
    counts: dict[str, int] = {}
    for page in visit(root):
        if dom := extract_domain(page.url, strip_www=strip_www):
            counts[dom] = counts.get(dom, 0) + 1
    eligible = {dom for dom, cnt in counts.items() if cnt >= min_count}
    return apply_domain_selections(root, group_domains=eligible, strip_www=strip_www)


def format_domain_report(groups: list[DomainGroup]) -> str:
    """Render a concise human-readable comparison report of same-domain groups."""
    if not groups:
        return "No same-domain multi-URL bookmark groups found."
    lines = [f"Found {len(groups)} same-domain group(s):"]
    for g in groups:
        lines.append(f"\n[{g.domain}] ({len(g.entries)} bookmarks)")
        for e in g.entries:
            lines.append(f"  - id={e.id} | {e.name} | dir={e.folder} | suffix={e.suffix} | {e.url}")
    return "\n".join(lines)
