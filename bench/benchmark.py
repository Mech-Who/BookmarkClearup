"""Reproducible micro- and end-to-end benchmarks for BookmarkClearup."""
from __future__ import annotations

import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.bookmark_io import load_chromium_file, merge_documents, output_documents, write_bookmark_file
from src.functional import dump_json_folder, merge, parse_json_item
from src.html_io import dumps_html, parse_html


def _page_dict(idx: int, url: str, stamp: int) -> dict:
    return {
        "date_added": str(stamp),
        "date_last_used": str(stamp),
        "guid": f"00000000-0000-4000-8000-{idx:012d}",
        "id": str(idx),
        "name": f"Page {idx}",
        "type": "url",
        "url": url,
    }


def _folder_dict(name: str, idx: int, children: list[dict]) -> dict:
    return {
        "children": children,
        "date_added": "13370000000000000",
        "date_last_used": "0",
        "date_modified": "13370000000000000",
        "guid": f"10000000-0000-4000-8000-{idx:012d}",
        "id": str(idx),
        "name": name,
        "type": "folder",
    }


def make_flat_json(n: int, *, url_prefix: str = "https://example.com/p/", stamp_offset: int = 0) -> dict:
    children = [_page_dict(i + 2, f"{url_prefix}{i}", 13370000000000000 + i + stamp_offset) for i in range(n)]
    return _folder_dict("Bookmarks", 1, children)


def make_deep_json(n: int, depth: int = 8, *, stamp_offset: int = 0) -> dict:
    """Create a balanced nested tree of given depth with ~n pages."""
    counter = [2]
    per_leaf = max(1, n // (2 ** (depth - 1)))

    def build(level: int, prefix: str) -> dict:
        idx = counter[0]
        counter[0] += 1
        if level == depth:
            pages = []
            for j in range(per_leaf):
                pidx = counter[0]
                counter[0] += 1
                pages.append(_page_dict(pidx, f"https://deep.test/{prefix}/{j}", 13370000000000000 + pidx + stamp_offset))
            return _folder_dict(f"Leaf_{prefix}", idx, pages)
        return _folder_dict(f"Dir_{level}_{prefix}", idx, [build(level + 1, f"{prefix}0"), build(level + 1, f"{prefix}1")])

    return _folder_dict("Bookmarks", 1, [build(1, "r")])


def make_many_folders_json(num_folders: int, pages_per_folder: int = 2, *, offset: int = 0) -> dict:
    """Many sibling folders at root — stresses insert() folder lookup."""
    children = []
    idx = 2
    for f in range(num_folders):
        pages = []
        for p in range(pages_per_folder):
            pages.append(_page_dict(idx, f"https://folder.test/{f + offset}/{p}", 13370000000000000 + idx))
            idx += 1
        children.append(_folder_dict(f"Folder_{f + offset}", idx, pages))
        idx += 1
    return _folder_dict("Bookmarks", 1, children)


def bench(fn, repeats: int = 5) -> float:
    """Return median elapsed milliseconds over repeats."""
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(times)


def run_all() -> dict[str, float]:
    results: dict[str, float] = {}

    # 1. Deep HTML parse (depth=8, ~2048 pages) — previously O(n * depth) XPath
    deep_tree = parse_json_item(make_deep_json(2048, depth=8))
    deep_html_str = dumps_html(deep_tree)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        deep_html = tmp_path / "deep.html"
        deep_html.write_text(deep_html_str, encoding="utf-8")

        results["html_parse_deep_2k"] = bench(lambda: parse_html(deep_html), repeats=3)
        results["html_dump_deep_2k"] = bench(lambda: dumps_html(deep_tree), repeats=5)

        # 2. Conflict-heavy flat merge (3000 pages, 100% same-dir newer conflicts)
        base_flat = parse_json_item(make_flat_json(3000, stamp_offset=0))
        src_flat = parse_json_item(make_flat_json(3000, stamp_offset=10000))
        results["merge_conflict_flat_3k"] = bench(lambda: merge(base_flat, src_flat), repeats=3)

        # 3. Many-folders insert merge (1500 folders x 2 pages, all new folders)
        base_dirs = parse_json_item(make_many_folders_json(100, 2, offset=0))
        src_dirs = parse_json_item(make_many_folders_json(1500, 2, offset=100))
        results["merge_many_folders_1500"] = bench(lambda: merge(base_dirs, src_dirs), repeats=3)

        # 4. General 10k JSON parse + dump
        flat_10k_dict = make_flat_json(10000)
        results["json_parse_10k"] = bench(lambda: parse_json_item(flat_10k_dict), repeats=5)
        tree_10k = parse_json_item(flat_10k_dict)
        results["json_dump_dict_10k"] = bench(lambda: dump_json_folder(tree_10k), repeats=5)

        # 5. End-to-end JSON file load -> merge -> output_documents -> write_bookmark_file (2x 5k)
        doc1 = {"version": 1, "checksum": "c1", "roots": {"bookmark_bar": make_flat_json(5000, stamp_offset=0)}}
        doc2 = {"version": 1, "checksum": "c2", "roots": {"bookmark_bar": make_flat_json(5000, stamp_offset=5000)}}
        f1, f2 = tmp_path / "b1.json", tmp_path / "b2.json"
        f1.write_text(json.dumps(doc1), encoding="utf-8")
        f2.write_text(json.dumps(doc2), encoding="utf-8")

        counter = [0]

        def e2e_json():
            counter[0] += 1
            in1 = load_chromium_file(f1)
            in2 = load_chromium_file(f2)
            merged = merge_documents(in1[1], in2[1])
            outs = output_documents([in1, in2], merged)
            write_bookmark_file(tmp_path / f"out_{counter[0]}.json", outs[0], output=True)

        results["e2e_json_5k_conflict"] = bench(e2e_json, repeats=3)

    return results


if __name__ == "__main__":
    print(f"Python {platform.python_version()} on {platform.platform()}")
    res = run_all()
    print(f"{'Benchmark':<28} {'Median (ms)':>12}")
    print("-" * 42)
    for k, v in res.items():
        print(f"{k:<28} {v:>12.2f}")
