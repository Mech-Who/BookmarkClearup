"""Tests for URL normalization, domain grouping, and same-domain comparison/manual merge."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from hypothesis import given, strategies as st
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import src.gui as gui
from src.bookmark_io import load_chromium_file
from src.cli import main as cli_main
from src.domain_ops import (
    apply_domain_selections,
    extract_domain,
    find_same_domain_groups,
    group_by_domain,
    normalize_url,
)
from src.functional import merge, parse_json_item, visit


def _page(pid: str, name: str, url: str, lu: str = "1", da: str = "1") -> dict:
    return {"type": "url", "id": pid, "name": name, "url": url, "date_added": da, "date_last_used": lu}


def _folder(fid: str, name: str, children: list[dict]) -> dict:
    return {"type": "folder", "id": fid, "name": name, "date_added": "1", "date_last_used": "0", "date_modified": "1", "children": children}


def test_normalize_url_and_extract_domain():
    assert extract_domain("https://WWW.GitHub.com/user/repo") == "github.com"
    assert extract_domain("javascript:void(0)") == ""
    assert normalize_url("http://www.example.com:80/docs/?b=2&utm_source=x&a=1#top") == normalize_url("https://example.com/docs?a=1&b=2&fbclid=123")
    assert normalize_url("https://example.com/a/") == normalize_url("https://example.com/a")
    assert normalize_url("chrome://settings") == "chrome://settings"


@given(
    scheme=st.sampled_from(["http", "https"]),
    prefix=st.sampled_from(["", "www."]),
    path=st.sampled_from(["/docs", "/docs/"]),
    frag=st.sampled_from(["", "#sec1", "#top"]),
    utm=st.sampled_from(["", "utm_source=mail&", "fbclid=abc&"]),
)
def test_normalize_url_is_idempotent_and_canonical(scheme: str, prefix: str, path: str, frag: str, utm: str):
    url = f"{scheme}://{prefix}Example.COM{path}?{utm}k=1{frag}"
    norm = normalize_url(url)
    assert norm == "https://example.com/docs?k=1"
    assert normalize_url(norm) == norm


def test_merge_normalized_url_and_cross_folder():
    base = parse_json_item(_folder("1", "Bookmarks", [
        _folder("2", "Work", [_page("3", "Old", "http://www.example.com/a/?utm_source=x#top", lu="10")]),
    ]))
    src = parse_json_item(_folder("1", "Bookmarks", [
        _folder("4", "Other", [_page("5", "New", "https://example.com/a", lu="20")]),
    ]))
    # Same-folder normalized keeps both because directories differ
    same_dir = merge(base, src, strategy="normalized-url", cross_folder=False)
    assert len(list(visit(same_dir))) == 2
    # Cross-folder normalized merges into the newer record
    cross = merge(base, src, strategy="normalized-url", cross_folder=True)
    pages = list(visit(cross))
    assert len(pages) == 1
    assert pages[0].name == "New"
    # Inputs untouched
    assert next(visit(base)).name == "Old"


def test_group_by_domain_respects_threshold_and_preserves_unique_ids():
    root = parse_json_item(_folder("1", "Bookmarks", [
        _folder("2", "Dev", [
            _page("3", "Repo A", "https://github.com/org/a"),
            _page("4", "Solo", "https://solo.example/page"),
        ]),
        _page("5", "Repo B", "https://www.github.com/org/b"),
    ]))
    grouped = group_by_domain(root, min_count=2)
    top_folders = {c.name: c for c in grouped.children if hasattr(c, "children")}
    assert "github.com" in top_folders
    assert {p.url for p in visit(top_folders["github.com"])} == {"https://github.com/org/a", "https://www.github.com/org/b"}
    # Solo domain stayed in Dev
    assert [p.url for p in visit(top_folders["Dev"])] == ["https://solo.example/page"]
    # Input not mutated
    assert [c.name for c in root.children] == ["Dev", "Repo B"]


def test_find_same_domain_groups_and_apply_selections():
    root = parse_json_item(_folder("1", "Bookmarks", [
        _page("10", "GH Issues", "https://github.com/org/repo/issues", lu="5"),
        _page("11", "GH Pulls", "https://github.com/org/repo/pulls", lu="9"),
        _page("12", "Docs Home", "https://docs.example/home", lu="3"),
        _page("13", "Docs API", "https://docs.example/api", lu="7"),
        _page("14", "Unique", "https://unique.example/x", lu="1"),
    ]))
    groups = find_same_domain_groups(root)
    assert {g.domain for g in groups} == {"github.com", "docs.example"}
    gh = next(g for g in groups if g.domain == "github.com")
    assert {e.suffix for e in gh.entries} == {"/org/repo/issues", "/org/repo/pulls"}

    # User decides: remove id="10" (keep pulls), and group docs.example into a folder while keeping both suffixes
    updated = apply_domain_selections(root, remove_ids={"10"}, group_domains={"docs.example"})
    urls = {p.url for p in visit(updated)}
    assert urls == {"https://github.com/org/repo/pulls", "https://docs.example/home", "https://docs.example/api", "https://unique.example/x"}
    docs_folder = next(c for c in updated.children if hasattr(c, "children") and c.name == "docs.example")
    assert len(list(visit(docs_folder))) == 2


def test_cli_inspect_domains_and_strategy_flags(repo_temp_dir, capsys):
    base = repo_temp_dir / "base.json"
    src = repo_temp_dir / "src.json"
    out = repo_temp_dir / "out.json"
    base.write_text(json.dumps({"roots": {"bookmark_bar": _folder("1", "Bookmarks", [
        _page("2", "GH A", "https://github.com/a?utm_source=t", lu="1"),
        _page("3", "GH B", "https://github.com/b", lu="2"),
    ])}}), encoding="utf-8")
    src.write_text(json.dumps({"roots": {"bookmark_bar": _folder("1", "Bookmarks", [
        _page("4", "GH A Clean", "https://github.com/a", lu="5"),
    ])}}), encoding="utf-8")

    # Standalone --inspect-domains with only --base
    assert cli_main(["--base", str(base), "--inspect-domains"]) == 0
    stdout = capsys.readouterr().out
    assert "[github.com]" in stdout and "/b" in stdout

    # Normalized URL + group-by-domain output
    assert cli_main(["--base", str(base), "--source", str(src), "--strategy", "normalized-url", "--group-by-domain", "2", "--output", str(out)]) == 0
    _, roots = load_chromium_file(out)
    bar = roots["bookmark_bar"]
    gh_folder = next(c for c in bar.children if hasattr(c, "children") and c.name == "github.com")
    assert {p.name for p in visit(gh_folder)} == {"GH A Clean", "GH B"}


def test_gui_domain_comparison_tab_and_strategy_args(repo_temp_dir, monkeypatch):
    _ = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "discover_browser_sources", lambda: [])
    w = gui.MainWindow()
    try:
        base = repo_temp_dir / "base.json"
        src = repo_temp_dir / "src.json"
        doc = {"version": "1", "roots": {"bookmark_bar": _folder("1", "Bookmarks", [
            _page("2", "Old Suffix", "https://site.example/a", lu="1"),
            _page("3", "New Suffix", "https://site.example/b", lu="10"),
            _page("4", "Other", "https://other.example/x", lu="5"),
        ])}}
        base.write_text(json.dumps(doc), encoding="utf-8")
        src.write_text(json.dumps(doc), encoding="utf-8")
        w.base_edit.setText(str(base))
        w.add_source_path(src)

        # Strategy / cross-folder / group-by-domain args
        w.strategy_combo.setCurrentIndex(w.strategy_combo.findData("normalized-url"))
        w.cross_folder_check.setChecked(True)
        w.group_domain_check.setChecked(True)
        w.group_domain_spin.setValue(3)
        args = w.build_arguments()
        assert "--strategy" in args and "normalized-url" in args
        assert "--cross-folder" in args
        assert "--group-by-domain" in args and "3" in args

        # Same-domain comparison tab: scan -> keep newest -> group -> export
        w.scan_same_domains()
        assert w.domain_tree.topLevelItemCount() == 1
        top = w.domain_tree.topLevelItem(0)
        assert top.childCount() == 2
        w.keep_newest_per_domain()
        assert top.child(0).checkState(0) == Qt.CheckState.Unchecked
        assert top.child(1).checkState(0) == Qt.CheckState.Checked
        top.setCheckState(4, Qt.CheckState.Checked)

        exported = repo_temp_dir / "curated.json"
        assert w.export_domain_decisions(exported) == exported
        _, roots = load_chromium_file(exported)
        pages = list(visit(roots["bookmark_bar"]))
        assert {p.url for p in pages} == {"https://site.example/b", "https://other.example/x"}
        assert any(hasattr(c, "children") and c.name == "site.example" for c in roots["bookmark_bar"].children)
    finally:
        w.close()
