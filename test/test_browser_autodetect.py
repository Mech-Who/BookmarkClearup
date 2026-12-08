"""Tests for Chrome / Edge / Safari auto-discovery and Safari Bookmarks.plist I/O."""
from __future__ import annotations

import json
import os
import plistlib
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import src.gui as gui
from src.chromium import BookmarkSource, discover_browser_sources, discover_profiles, profile_bookmarks_path
from src.cli import main as cli_main
from src.functional import visit
from src.safari_io import build_safari_plist, load_safari_file, write_safari_file


def _safari_plist_bytes() -> bytes:
    payload = {
        "WebBookmarkType": "WebBookmarkTypeList",
        "WebBookmarkFileVersion": 1,
        "Children": [
            {
                "WebBookmarkType": "WebBookmarkTypeList",
                "Title": "BookmarksBar",
                "WebBookmarkUUID": "BAR-UUID",
                "Children": [
                    {
                        "WebBookmarkType": "WebBookmarkTypeLeaf",
                        "URLString": "https://apple.example/mac",
                        "URIDictionary": {"title": "Apple Mac"},
                        "WebBookmarkUUID": "LEAF-1",
                    },
                    {
                        "WebBookmarkType": "WebBookmarkTypeList",
                        "Title": "Dev",
                        "WebBookmarkUUID": "DEV-UUID",
                        "Children": [
                            {
                                "WebBookmarkType": "WebBookmarkTypeLeaf",
                                "URLString": "https://apple.example/dev",
                                "URIDictionary": {"title": "Apple Dev"},
                                "WebBookmarkUUID": "LEAF-2",
                            }
                        ],
                    },
                ],
            },
            {
                "WebBookmarkType": "WebBookmarkTypeList",
                "Title": "BookmarksMenu",
                "WebBookmarkUUID": "MENU-UUID",
                "Children": [
                    {
                        "WebBookmarkType": "WebBookmarkTypeLeaf",
                        "URLString": "https://menu.example/item",
                        "URIDictionary": {"title": "Menu Item"},
                        "WebBookmarkUUID": "LEAF-3",
                    }
                ],
            },
            {
                "WebBookmarkType": "WebBookmarkTypeList",
                "Title": "com.apple.ReadingList",
                "WebBookmarkUUID": "RL-UUID",
                "Children": [],
            },
        ],
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_BINARY)


def _chrome_json(url: str) -> str:
    return json.dumps({
        "version": 1,
        "roots": {
            "bookmark_bar": {
                "type": "folder", "name": "Bookmarks", "id": "1",
                "date_added": "1", "date_last_used": "0", "date_modified": "1",
                "children": [{"type": "url", "name": "Chrome", "url": url, "id": "2", "date_added": "1", "date_last_used": "1"}],
            }
        },
    })


def test_safari_plist_load_merge_and_safe_write_roundtrip(repo_temp_dir):
    plist_path = repo_temp_dir / "Bookmarks.plist"
    plist_path.write_bytes(_safari_plist_bytes())
    shell, roots = load_safari_file(plist_path)
    assert set(roots) == {"bookmark_bar", "other"}
    assert {p.url for p in visit(roots["bookmark_bar"])} == {"https://apple.example/mac", "https://apple.example/dev"}
    assert [p.url for p in visit(roots["other"])] == ["https://menu.example/item"]

    out_plist = repo_temp_dir / "out.plist"
    rebuilt = build_safari_plist(shell, roots)
    write_safari_file(out_plist, rebuilt, output=True)
    reloaded_shell, reloaded_roots = load_safari_file(out_plist)
    assert any(c.get("Title") == "com.apple.ReadingList" for c in reloaded_shell["Children"])
    assert {p.url for p in visit(reloaded_roots["bookmark_bar"])} == {"https://apple.example/mac", "https://apple.example/dev"}


def test_discover_browser_sources_macos_and_windows(repo_temp_dir):
    # macOS with Chrome + Edge + Safari
    home = repo_temp_dir / "mac_home"
    chrome = home / "Library/Application Support/Google/Chrome/Default/Bookmarks"
    edge = home / "Library/Application Support/Microsoft Edge/Profile 1/Bookmarks"
    safari = home / "Library/Safari/Bookmarks.plist"
    for p, content in ((chrome, _chrome_json("https://c.test")), (edge, _chrome_json("https://e.test"))):
        p.parent.mkdir(parents=True)
        p.write_text(content, encoding="utf-8")
    safari.parent.mkdir(parents=True)
    safari.write_bytes(_safari_plist_bytes())

    found = discover_browser_sources(platform="darwin", home=home, environ={})
    assert [(s.browser, s.profile, s.format) for s in found] == [
        ("chrome", "Default", "json"),
        ("edge", "Profile 1", "json"),
        ("safari", "Default", "plist"),
    ]
    assert discover_profiles("safari", platform="darwin", home=home, environ={}) == ["Default"]
    assert profile_bookmarks_path("safari", "Default", platform="darwin", home=home, environ={}) == safari

    # Linux gracefully skips Safari
    linux_found = discover_browser_sources(platform="linux", home=repo_temp_dir / "empty_linux", environ={})
    assert linux_found == []


def test_cli_detect_browsers_and_safari_chrome_merge(repo_temp_dir, monkeypatch, capsys):
    local = repo_temp_dir / "local"
    appdata = repo_temp_dir / "roaming"
    chrome = local / "Google/Chrome/User Data/Default/Bookmarks"
    safari = appdata / "Apple Computer/Safari/Bookmarks.plist"
    chrome.parent.mkdir(parents=True)
    chrome.write_text(_chrome_json("https://chrome.example/home"), encoding="utf-8")
    safari.parent.mkdir(parents=True)
    safari.write_bytes(_safari_plist_bytes())
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(appdata))

    assert cli_main(["--detect-browsers"]) == 0
    detected_out = capsys.readouterr().out
    assert "chrome\tDefault" in detected_out
    assert "safari\tDefault" in detected_out

    # Inspect same-domain groups directly from Safari browser profile
    assert cli_main(["--base-browser", "safari", "--base-profile", "Default", "--inspect-domains"]) == 0
    inspect_out = capsys.readouterr().out
    assert "[apple.example]" in inspect_out

    # Merge Chrome + Safari into JSON output
    out = repo_temp_dir / "merged.json"
    assert cli_main(["--base-browser", "chrome", "--base-profile", "Default", "--source-browser", "safari", "--source-profile", "Default", "--output", str(out)]) == 0
    assert out.is_file()


def test_gui_auto_detect_and_domain_source_combo(repo_temp_dir, monkeypatch):
    _ = QApplication.instance() or QApplication([])
    chrome = repo_temp_dir / "Chrome_Bookmarks"
    safari = repo_temp_dir / "Bookmarks.plist"
    chrome.write_text(_chrome_json("https://chrome.example/home"), encoding="utf-8")
    safari.write_bytes(_safari_plist_bytes())
    fake_sources = [
        BookmarkSource("chrome", "Default", chrome, "json"),
        BookmarkSource("safari", "Default", safari, "plist"),
    ]
    monkeypatch.setattr(gui, "discover_browser_sources", lambda: fake_sources)

    w = gui.MainWindow()
    try:
        # Domain tab combo auto-populated with detected browsers
        assert w.domain_source_combo.count() == 3  # manual + chrome + safari
        # Select Safari in domain tab and scan same-domain groups directly
        w.domain_source_combo.setCurrentIndex(2)
        w.scan_same_domains()
        assert w.domain_tree.topLevelItemCount() == 1
        assert "apple.example" in w.domain_tree.topLevelItem(0).text(0)

        # Auto-fill in merge tab populates base + source
        w.auto_fill_detected_browsers()
        assert Path(w.base_edit.text()) == chrome
        assert w.source_list.count() == 1
    finally:
        w.close()
