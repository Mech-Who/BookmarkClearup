"""Property-based tests for all fixed bugs and formal invariant checks (INV1-INV9)."""
from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from src.bookmark_io import list_backups, merge_documents, output_documents
from src.chromium import browser_user_data_dir, profile_bookmarks_path
from src.entity import BookmarkBase, BookmarkFolder, BookmarkPage
from src.functional import deduplication, insert, merge, parse_json_item, visit
from src.html_io import (
    UNIX_EPOCH_MAX,
    chromium_to_html_seconds,
    dumps_html,
    html_seconds_to_chromium,
    parse_html,
)

# ---------------------------------------------------------------------------
# Hypothesis strategies for bookmark trees
# ---------------------------------------------------------------------------

safe_name = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "Zs"), blacklist_characters="\r\n\t"),
    min_size=1,
    max_size=12,
).filter(lambda s: s.strip() != "")

url_st = st.from_regex(r"https://[a-z]{1,6}\.example/[a-z0-9]{1,8}", fullmatch=True)
ts_st = st.integers(min_value=0, max_value=10**9).map(str)
maybe_invalid_ts = st.one_of(ts_st, st.sampled_from(["bad", "", "not-a-time", None]))


def page_dict_st(url_pool=url_st):
    return st.fixed_dictionaries(
        {
            "type": st.just("url"),
            "name": safe_name,
            "url": url_pool,
            "id": st.integers(min_value=1, max_value=9999).map(str),
            "date_added": ts_st,
            "date_last_used": ts_st,
        }
    )


def tree_dict_st(max_depth: int = 2, url_pool=url_st):
    def _build(depth: int):
        leaf = page_dict_st(url_pool)
        if depth <= 0:
            children = st.lists(leaf, max_size=4)
        else:
            children = st.lists(st.one_of(leaf, _build(depth - 1)), max_size=4)
        return st.fixed_dictionaries(
            {
                "type": st.just("folder"),
                "name": safe_name,
                "id": st.integers(min_value=1, max_value=9999).map(str),
                "date_added": ts_st,
                "date_last_used": ts_st,
                "date_modified": ts_st,
                "children": children,
            }
        )

    return _build(max_depth)


def _dir_tuple(node: BookmarkBase) -> tuple[str, ...]:
    parts: list[str] = []
    cur = node.parent
    while cur is not None and cur.parent is not None:
        parts.append(cur.name.strip())
        cur = cur.parent
    parts.reverse()
    return tuple(parts)


def _key_max_ts(root: BookmarkFolder) -> dict[tuple[tuple[str, ...], str], tuple[int, int]]:
    out: dict[tuple[tuple[str, ...], str], tuple[int, int]] = {}
    for p in visit(root):
        key = (_dir_tuple(p), p.url)
        ts = (int(p.date_last_used), int(p.date_added))
        if key not in out or ts > out[key]:
            out[key] = ts
    return out


def _all_nodes(folder: BookmarkFolder) -> list[BookmarkBase]:
    nodes: list[BookmarkBase] = [folder]
    for child in folder.children:
        if isinstance(child, BookmarkFolder):
            nodes.extend(_all_nodes(child))
        else:
            nodes.append(child)
    return nodes


def _snapshot(folder: BookmarkFolder) -> tuple:
    items = []
    for child in folder.children:
        if isinstance(child, BookmarkFolder):
            items.append(("F", child.name, _snapshot(child)))
        else:
            items.append(("P", child.name, child.url, child.date_added, child.date_last_used, dict(child.meta_info)))
    return tuple(items)


# ===========================================================================
# PART 1: Property-based tests for every fixed bug in git history
# ===========================================================================


@given(n=st.integers(min_value=2, max_value=10))
def test_bug_d5f78f5_defaults_never_shared(n: int):
    """Fixed in d5f78f5: mutable defaults & guid must be isolated per instance."""
    pages = [BookmarkPage(name=f"p{i}", url=f"https://e.test/{i}") for i in range(n)]
    folders = [BookmarkFolder(name=f"f{i}") for i in range(n)]
    pages[0].meta_info["k"] = "v"
    folders[0].children.append(pages[0])
    assert all("k" not in p.meta_info for p in pages[1:])
    assert all(len(f.children) == 0 for f in folders[1:])
    assert len({p.guid for p in pages}) == n


@given(payload=tree_dict_st(max_depth=2))
def test_bug_d5f78f5_parse_preserves_id_and_does_not_mutate_payload(payload: dict):
    """Fixed in d5f78f5: parse_json_item preserves explicit IDs and never mutates input."""
    before = copy.deepcopy(payload)
    root = parse_json_item(payload)
    assert root.id == payload["id"]
    assert payload == before


@given(bad_type=st.text(min_size=1, max_size=15).filter(lambda s: s not in {"folder", "url"}))
def test_bug_d5f78f5_unknown_type_raises_value_error(bad_type: str):
    """Fixed in d5f78f5: unknown bookmark types always raise ValueError."""
    with pytest.raises(ValueError, match="Unknown bookmark type"):
        parse_json_item({"name": "x", "type": bad_type})


@given(other=st.one_of(st.integers(), st.text(), st.none(), st.lists(st.integers())))
def test_bug_d5f78f5_page_equality_safe_with_arbitrary_objects(other):
    """Fixed in d5f78f5: BookmarkPage.__eq__ safely returns False for non-BookmarkPage."""
    page = BookmarkPage(name="p", url="https://e.test")
    assert (page == other) is False
    assert (page != other) is True


@given(
    url=url_st,
    ts1=st.integers(min_value=1, max_value=10**9),
    ts2=st.integers(min_value=1, max_value=10**9),
)
def test_bug_496ef74_same_dir_newer_timestamp_wins(url: str, ts1: int, ts2: int):
    """Fixed in 496ef74: same-directory URL conflict keeps the newer record."""
    base = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "Base", "url": url, "id": "2", "date_added": "1", "date_last_used": str(ts1)}],
        }
    )
    src = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "Src", "url": url, "id": "3", "date_added": "1", "date_last_used": str(ts2)}],
        }
    )
    merged = merge(base, src)
    pages = list(visit(merged))
    assert len(pages) == 1
    expected_name = "Src" if ts2 > ts1 else "Base"
    assert pages[0].name == expected_name


@given(
    url=url_st,
    valid_ts=st.integers(min_value=1, max_value=10**9),
    bad_ts=st.text(min_size=1, max_size=10).filter(lambda s: not s.lstrip("+-").isdigit()),
)
def test_bug_496ef74_invalid_timestamp_never_beats_valid(url: str, valid_ts: int, bad_ts: str):
    """Fixed in 496ef74: invalid timestamps evaluate to 0 and never overwrite valid ones."""
    base = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "Valid", "url": url, "id": "2", "date_added": "1", "date_last_used": str(valid_ts)}],
        }
    )
    src = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "Invalid", "url": url, "id": "3", "date_added": bad_ts, "date_last_used": bad_ts}],
        }
    )
    assert next(visit(merge(base, src))).name == "Valid"


@given(seconds=st.integers(min_value=0, max_value=UNIX_EPOCH_MAX))
def test_bug_d9ad60a_inv9_html_timestamp_bijection(seconds: int):
    """Fixed in d9ad60a / INV9: html_seconds <-> chromium_microseconds is a bijection on [0, UNIX_EPOCH_MAX]."""
    chromium = html_seconds_to_chromium(seconds)
    assert chromium is not None
    assert chromium_to_html_seconds(chromium) == str(seconds)


@given(bad=st.one_of(st.integers(max_value=-1), st.integers(min_value=UNIX_EPOCH_MAX + 1)))
def test_bug_d9ad60a_html_timestamp_out_of_range_rejected(bad: int):
    """Fixed in d9ad60a: out-of-range HTML timestamps raise ValueError."""
    with pytest.raises(ValueError):
        html_seconds_to_chromium(bad)


@settings(max_examples=40)
@given(
    folder_name=st.text(alphabet='abc&<>"\' ', min_size=1, max_size=12).filter(lambda s: s.strip() != ""),
    page_name=st.text(alphabet='xyz&<>"\' ', min_size=1, max_size=12).filter(lambda s: s.strip() != ""),
    query=st.text(alphabet="abc123&=", min_size=1, max_size=10),
)
def test_bug_d9ad60a_html_escape_roundtrip(tmp_path_factory, folder_name: str, page_name: str, query: str):
    """Fixed in d9ad60a: HTML special characters round-trip losslessly."""
    tmp = tmp_path_factory.mktemp("html_rt")
    url = f"https://example.test/?q={query}"
    root = BookmarkFolder(name="Bookmarks")
    sub = BookmarkFolder(name=folder_name, parent=root)
    page = BookmarkPage(name=page_name, url=url, parent=sub, type="url", date_added="13370000000000000", date_last_used="13370000000000000")
    sub.children.append(page)
    root.children.append(sub)
    out = tmp / "rt.html"
    out.write_text(dumps_html(root), encoding="utf-8")
    parsed = parse_html(out)
    pages = list(visit(parsed))
    assert len(pages) == 1
    assert pages[0].url == url
    assert pages[0].name == page_name
    assert pages[0].parent.name == folder_name


@given(bad_profile=st.sampled_from(["", "..", "a/b", "a\\b", "../Default", "Profile/1"]))
def test_bug_887c23f_profile_rejects_traversal(bad_profile: str):
    """Fixed in 887c23f: profile_bookmarks_path rejects traversal and empty names."""
    with pytest.raises(ValueError, match="invalid Chromium profile"):
        profile_bookmarks_path("chrome", bad_profile, platform="linux", home="/tmp", environ={})


@given(
    browser=st.sampled_from(["chrome", "edge"]),
    plat=st.sampled_from(["win32", "darwin", "linux"]),
)
def test_bug_d9ad60a_cross_platform_browser_dir_deterministic(browser: str, plat: str):
    """Fixed in d9ad60a: browser_user_data_dir is deterministic across platforms."""
    env = {"LOCALAPPDATA": "C:/Local", "XDG_CONFIG_HOME": "/xdg", "HOME": "/home/u"}
    p1 = browser_user_data_dir(browser, platform=plat, environ=env, home="/home/u")
    p2 = browser_user_data_dir(browser, platform=plat, environ=env, home="/home/u")
    assert p1 == p2


@given(
    stamps=st.lists(
        st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2030, 12, 31)),
        min_size=1,
        max_size=6,
    ),
    bound_a=st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2030, 12, 31)),
    bound_b=st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2030, 12, 31)),
)
def test_bug_496ef74_list_backups_time_bounds(tmp_path_factory, stamps, bound_a, bound_b):
    """Fixed in 496ef74: list_backups filters strictly by inclusive [start, end] and ignores unrelated files."""
    d = tmp_path_factory.mktemp("baks")
    start, end = sorted((bound_a, bound_b))
    expected = set()
    for i, dt in enumerate(stamps):
        dt_sec = dt.replace(microsecond=0)
        p = d / f"f{i}.json.{dt_sec.strftime('%Y%m%d_%H%M%S')}_bookmark_backup.bak"
        p.write_text("x", encoding="utf-8")
        if start.replace(microsecond=0) <= dt_sec <= end.replace(microsecond=0):
            expected.add(p)
    (d / "unrelated.bak").write_text("x", encoding="utf-8")
    found = set(list_backups(d, start.replace(microsecond=0), end.replace(microsecond=0)))
    assert found == expected


# ===========================================================================
# PART 2: Implicit Invariants (INV1 - INV8)
# ===========================================================================


@given(url=url_st, n1=safe_name, n2=safe_name)
def test_inv1_page_hash_equality_contract(url: str, n1: str, n2: str):
    """INV1: a == b => hash(a) == hash(b) for BookmarkPage."""
    a = BookmarkPage(name=n1, url=url, path=Path("/dir1") / n1)
    b = BookmarkPage(name=n2, url=url, path=Path("/dir2") / n2)
    assert a == b
    assert hash(a) == hash(b)


def test_inv2a_folder_name_with_slash_does_not_collide_with_nested_path():
    """INV2a: folder named 'a/b' at root must NOT collide with folder 'b' inside 'a'."""
    base = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [
                {
                    "type": "folder", "name": "a/b", "id": "2", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                    "children": [{"type": "url", "name": "Flat", "url": "https://same.example", "id": "3", "date_added": "1", "date_last_used": "10"}],
                }
            ],
        }
    )
    src = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [
                {
                    "type": "folder", "name": "a", "id": "4", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                    "children": [
                        {
                            "type": "folder", "name": "b", "id": "5", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                            "children": [{"type": "url", "name": "Nested", "url": "https://same.example", "id": "6", "date_added": "1", "date_last_used": "20"}],
                        }
                    ],
                }
            ],
        }
    )
    merged = merge(base, src)
    assert len(list(visit(merged))) == 2


def test_inv2b_folder_name_with_dot_is_preserved_by_insert():
    """INV2b: folder names containing dots (e.g. 'v1.0') must not be truncated by Path.stem."""
    base = parse_json_item(
        {"type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1", "children": []}
    )
    src = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [
                {
                    "type": "folder", "name": "v1.0", "id": "2", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                    "children": [{"type": "url", "name": "Release", "url": "https://v1.example", "id": "3", "date_added": "1", "date_last_used": "1"}],
                }
            ],
        }
    )
    merged = merge(base, src)
    assert [c.name for c in merged.children] == ["v1.0"]


def test_inv3_merged_tree_has_unique_ids():
    """INV3: every node in a merged tree must have a unique id."""
    base = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "A", "url": "https://a.example", "id": "2", "date_added": "1", "date_last_used": "1"}],
        }
    )
    src = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "B", "url": "https://b.example", "id": "2", "date_added": "1", "date_last_used": "1"}],
        }
    )
    merged = merge(base, src)
    ids = [str(n.id) for n in _all_nodes(merged)]
    assert len(ids) == len(set(ids))


def test_inv4_insert_does_not_collide_folder_with_same_named_page():
    """INV4: inserting under folder 'Docs' when a page named 'Docs' exists must not crash."""
    base = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [{"type": "url", "name": "Docs", "url": "https://docs.example", "id": "2", "date_added": "1", "date_last_used": "1"}],
        }
    )
    src = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [
                {
                    "type": "folder", "name": "Docs", "id": "3", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                    "children": [{"type": "url", "name": "Child", "url": "https://child.example", "id": "4", "date_added": "1", "date_last_used": "1"}],
                }
            ],
        }
    )
    merged = merge(base, src)
    pages = list(visit(merged))
    assert {p.url for p in pages} == {"https://docs.example", "https://child.example"}


def test_inv5_mixed_json_html_whitespace_folder_deduplicates(tmp_path: Path):
    """INV5: JSON and HTML normalize folder names consistently so mixed merge deduplicates."""
    html_file = tmp_path / "b.html"
    html_file.write_text(
        '<!DOCTYPE NETSCAPE-Bookmark-file-1><TITLE>Bookmarks</TITLE><H1>Bookmarks</H1>'
        '<DL><p><DT><H3 ADD_DATE="1"> Work </H3><DL><p>'
        '<DT><A HREF="https://same.example" ADD_DATE="1" LAST_MODIFIED="20">HTML</A>'
        '</DL><p></DL><p>',
        encoding="utf-8",
    )
    json_root = parse_json_item(
        {
            "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
            "children": [
                {
                    "type": "folder", "name": " Work ", "id": "2", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                    "children": [{"type": "url", "name": "JSON", "url": "https://same.example", "id": "3", "date_added": "1", "date_last_used": "1"}],
                }
            ],
        }
    )
    html_root = parse_html(html_file)
    merged = merge(json_root, html_root)
    pages = list(visit(merged))
    assert len(pages) == 1
    assert pages[0].name == "HTML"


@settings(max_examples=50)
@given(
    a_dict=tree_dict_st(max_depth=2, url_pool=st.sampled_from(["https://a.test", "https://b.test", "https://c.test"])),
    b_dict=tree_dict_st(max_depth=2, url_pool=st.sampled_from(["https://a.test", "https://b.test", "https://c.test"])),
    c_dict=tree_dict_st(max_depth=2, url_pool=st.sampled_from(["https://a.test", "https://b.test", "https://c.test"])),
)
def test_inv6_and_inv7_merge_algebra_and_integrity(a_dict: dict, b_dict: dict, c_dict: dict):
    """INV6 (idempotence, key-set commutativity & associativity) + INV7 (parent integrity & input immutability)."""
    a, b, c = parse_json_item(a_dict), parse_json_item(b_dict), parse_json_item(c_dict)
    snap_a, snap_b, snap_c = _snapshot(a), _snapshot(b), _snapshot(c)

    # Idempotence
    ma = merge(a)
    mma = merge(ma)
    assert _key_max_ts(ma) == _key_max_ts(mma)

    # Commutativity of (dir, url) -> max_ts
    mab = merge(a, b)
    mba = merge(b, a)
    assert _key_max_ts(mab) == _key_max_ts(mba)

    # Associativity of (dir, url) -> max_ts
    m_ab_c = merge(mab, c)
    m_a_bc = merge(a, merge(b, c))
    assert _key_max_ts(m_ab_c) == _key_max_ts(m_a_bc)

    # INV7: Non-mutation of inputs
    assert _snapshot(a) == snap_a
    assert _snapshot(b) == snap_b
    assert _snapshot(c) == snap_c

    # INV7: Referential integrity (parent pointers, no shared node objects, unique IDs)
    input_ids = {id(n) for t in (a, b, c) for n in _all_nodes(t)}
    for tree in (ma, mab, m_ab_c):
        assert tree.parent is None
        seen_objs = set()
        for node in _all_nodes(tree):
            assert id(node) not in input_ids
            assert id(node) not in seen_objs
            seen_objs.add(id(node))
            if isinstance(node, BookmarkFolder):
                for child in node.children:
                    assert child.parent is node


def test_inv8_html_parse_is_history_independent(tmp_path: Path):
    """INV8: parsing the same HTML twice must yield identical IDs regardless of prior parses."""
    html_file = tmp_path / "p.html"
    html_file.write_text(
        '<!DOCTYPE NETSCAPE-Bookmark-file-1><TITLE>B</TITLE><H1>B</H1>'
        '<DL><p><DT><A HREF="https://a.test" ADD_DATE="1">A</A></DL><p>',
        encoding="utf-8",
    )
    first = parse_html(html_file)
    second = parse_html(html_file)
    first_ids = [str(n.id) for n in _all_nodes(first)]
    second_ids = [str(n.id) for n in _all_nodes(second)]
    assert first_ids == second_ids
