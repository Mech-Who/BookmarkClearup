import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

import src.gui as gui


@pytest.fixture(scope="module")
def app():
    """Provide one offscreen Qt application for GUI tests."""
    instance = QApplication.instance() or QApplication([])
    yield instance


@pytest.fixture
def window(app):
    """Create and dispose the main window for each test."""
    widget = gui.MainWindow()
    yield widget
    widget.close()


def _inputs(window, directory: Path) -> tuple[Path, Path]:
    base = directory / "base.json"
    source = directory / "source.json"
    base.write_text("{}", encoding="utf-8")
    source.write_text("{}", encoding="utf-8")
    window.base_edit.setText(str(base))
    window.add_source_path(source)
    return base, source


def test_default_mode_builds_dry_run_arguments(window, repo_temp_dir):
    base, source = _inputs(window, repo_temp_dir)

    assert window.output_combo.currentData() == "preview"
    assert window.build_arguments() == ["--base", str(base), "--source", str(source)]


@pytest.mark.parametrize(
    ("mode", "flag", "destination"),
    (("single", "--output", "merged.json"), ("directory", "--output-dir", "results")),
)
def test_output_modes_build_expected_arguments(window, repo_temp_dir, mode, flag, destination):
    _inputs(window, repo_temp_dir)
    window.output_combo.setCurrentIndex(window.output_combo.findData(mode))
    target = repo_temp_dir / destination
    window.destination_edit.setText(str(target))
    window.format_combo.setCurrentIndex(window.format_combo.findData("json"))

    arguments = window.build_arguments()

    assert arguments[-4:] == ["--output-format", "json", flag, str(target)]


def test_profile_mode_builds_browser_arguments(window):
    window.profile_radio.setChecked(True)
    window.base_profile.clear()
    window.source_profile.clear()
    window.base_profile.addItem("Default", "Default")
    window.source_profile.addItem("Profile 1", "Profile 1")

    assert window.build_arguments() == [
        "--base-browser", "chrome", "--base-profile", "Default",
        "--source-browser", "edge", "--source-profile", "Profile 1",
    ]


def test_in_place_requires_confirmation(window, repo_temp_dir, monkeypatch):
    _inputs(window, repo_temp_dir)
    window.output_combo.setCurrentIndex(window.output_combo.findData("inplace"))
    started = []

    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeThread:
        def __init__(self, arguments, parent):
            self.arguments = arguments
            self.completed = FakeSignal()

        def start(self):
            started.append(self.arguments)

    monkeypatch.setattr(gui, "CommandThread", FakeThread)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    window._run()
    assert started == []

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window._run()
    assert started and started[0][-2:] == ["--in-place", "--yes"]


def test_completed_renders_cli_statistics(window):
    window._completed(0, "base=4 sources=5 new=3 result=7\n", "")

    assert {key: label.text() for key, label in window.stat_values.items()} == {
        "base": "4", "sources": "5", "added": "3", "result": "7",
    }
    assert window.status_text.text() == "操作完成"


def test_backup_scan_and_confirmed_cleanup(window, repo_temp_dir, monkeypatch):
    backup = repo_temp_dir / "Bookmarks.20260922_120000_bookmark_backup.bak"
    backup.write_text("backup", encoding="utf-8")
    window.backup_dir.setText(str(repo_temp_dir))
    window.scan_backups()

    assert window.backup_list.count() == 1
    assert window.clean_button.isEnabled()

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    window.clean_scanned_backups()
    assert backup.exists()

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.clean_scanned_backups()
    assert not backup.exists()


def test_command_thread_captures_cli_output(app, monkeypatch):
    monkeypatch.setattr(gui, "cli_main", lambda arguments: print("base=1 sources=2 new=2 result=3") or 0)
    result = []
    thread = gui.CommandThread(["--base", "base"])
    thread.completed.connect(lambda *values: result.append(values))

    thread.run()

    assert result == [(0, "base=1 sources=2 new=2 result=3\n", "")]


def test_merge_preview_renders_tree_flat_and_filter(window, repo_temp_dir):
    import json
    from src.cli import preview_merged_roots

    base = repo_temp_dir / "base.json"
    src = repo_temp_dir / "src.json"
    base.write_text(json.dumps({"roots": {"bookmark_bar": {
        "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
        "children": [{"type": "folder", "name": "Work", "id": "2", "date_added": "1", "date_last_used": "0", "date_modified": "1",
                      "children": [{"type": "url", "name": "Docs", "url": "https://docs.example", "id": "3", "date_added": "1", "date_last_used": "1"}]}],
    }}}), encoding="utf-8")
    src.write_text(json.dumps({"roots": {"bookmark_bar": {
        "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
        "children": [{"type": "url", "name": "GitHub", "url": "https://github.com/org", "id": "4", "date_added": "1", "date_last_used": "2"}],
    }}}), encoding="utf-8")

    merged = preview_merged_roots(["--base", str(base), "--source", str(src)])
    assert merged is not None
    window.populate_merge_preview(merged)

    # Tree view shows folder + root bookmark; flat view shows all 2 bookmarks with URL & folder
    assert window.preview_tree.topLevelItemCount() == 2
    assert window.preview_flat.topLevelItemCount() == 2
    assert "共 2 条" in window.preview_count_label.text()

    # Switch to flat mode and filter
    window.set_preview_mode("flat")
    assert window.preview_stack.currentIndex() == 1
    window.preview_filter_edit.setText("github")
    assert window.preview_flat.topLevelItemCount() == 1
    assert window.preview_flat.topLevelItem(0).text(1) == "https://github.com/org"
    assert "1 / 2" in window.preview_count_label.text()


def test_ai_classify_tab_preview_save_and_overwrite(window, repo_temp_dir, monkeypatch):
    import json
    from src.ai_classify import apply_ai_classification
    from src.bookmark_io import load_chromium_file
    from src.cli import _load_input

    src = repo_temp_dir / "Bookmarks"
    src.write_text(json.dumps({"version": 1, "roots": {"bookmark_bar": {
        "type": "folder", "name": "Bookmarks", "id": "1", "date_added": "1", "date_last_used": "0", "date_modified": "1",
        "children": [
            {"type": "url", "name": "GitHub", "url": "https://github.com/org", "id": "2", "date_added": "1", "date_last_used": "2"},
            {"type": "url", "name": "Python Docs", "url": "https://docs.python.org", "id": "3", "date_added": "1", "date_last_used": "1"},
        ],
    }}}), encoding="utf-8")

    # Preset switching updates base URL, model & API protocol
    window.ai_preset_combo.setCurrentIndex(window.ai_preset_combo.findData("claude"))
    assert window.ai_format_combo.currentData() == "anthropic"
    assert "anthropic" in window.ai_base_url_edit.text()

    window.ai_preset_combo.setCurrentIndex(window.ai_preset_combo.findData("gemini"))
    assert window.ai_format_combo.currentData() == "gemini"
    assert "generativelanguage.googleapis.com" in window.ai_base_url_edit.text()

    window.ai_preset_combo.setCurrentIndex(window.ai_preset_combo.findData("deepseek"))
    assert window.ai_format_combo.currentData() == "openai"
    assert "deepseek" in window.ai_base_url_edit.text()
    assert window.ai_model_edit.text() == "deepseek-chat"

    # Config save roundtrip
    cfg_file = repo_temp_dir / "cfg.json"
    window.save_current_ai_config(cfg_file)
    assert cfg_file.is_file()

    # Load file and populate AI preview
    window._set_manual_ai_file(str(src))
    window._ai_doc = _load_input(src)
    res = apply_ai_classification(
        window._ai_doc.roots,
        {("bookmark_bar", 1): ("开发", "代码"), ("bookmark_bar", 2): ("学习", "文档")},
    )
    window.populate_ai_preview(res)

    assert window.ai_save_btn.isEnabled()
    assert window.ai_overwrite_btn.isEnabled()
    assert window.ai_preview_flat.topLevelItemCount() == 2
    assert "共 2 条" in window.ai_count_label.text()

    # Filter works on new folder name
    window.set_ai_preview_mode("flat")
    window.ai_filter_edit.setText("代码")
    assert window.ai_preview_flat.topLevelItemCount() == 1
    assert window.ai_preview_flat.topLevelItem(0).text(0) == "GitHub"

    # Save as separate file
    out_file = repo_temp_dir / "ai_out.json"
    assert window.save_ai_result(out_file) == out_file
    assert out_file.is_file()

    # Overwrite cancels when user declines, succeeds with backup when user confirms
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    assert window.overwrite_ai_result() is None

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: QMessageBox.StandardButton.Ok)
    backup = window.overwrite_ai_result()
    assert backup is not None and backup.is_file()
    _, reloaded = load_chromium_file(src)
    assert reloaded["bookmark_bar"].children[0].name == "开发"
