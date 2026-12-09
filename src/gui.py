"""PySide6 desktop interface for BookmarkClearup — airy, low-density progressive disclosure."""
from __future__ import annotations

import io, re
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime, QSize, Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDateTimeEdit, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSpinBox,
    QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from src.ai_classify import AIConfig, ClassificationResult, DEFAULT_CUSTOM_PROMPT, PROVIDER_PRESETS, check_ai_connection, classify_bookmark_roots, fetch_available_models, load_ai_config, save_ai_config
from src.bookmark_io import clean_backups, list_backups
from src.chromium import discover_browser_sources, discover_profiles
from src.cli import InputDocument, _load_input, _path_format, _write_one, main as cli_main, preview_merged_roots
from src.domain_ops import apply_domain_selections, find_same_domain_groups
from src.entity import BookmarkFolder
from src.ui.theme import build_stylesheet, svg_icon, svg_pixmap
from src.ui.widgets import BookmarkPreviewWidget, CollapsibleSection, card, combo, empty_state, field, icon_btn, pack, page_shell, row_widget, scroll_column, seg_frame, set_active, step_header, tool_btn

_STATS = re.compile(r"base=(?P<base>\d+)\s+sources=(?P<sources>\d+)\s+new=(?P<added>-?\d+)\s+result=(?P<result>\d+)")
_BM_FILTER, _SAVE_FILTER = "书签文件 (Bookmarks *.json *.html *.htm *.plist);;所有文件 (*)", "JSON (*.json);;HTML (*.html *.htm);;Safari Plist (*.plist)"


class CommandThread(QThread):
    completed = Signal(int, str, str)
    def __init__(self, arguments: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent); self.arguments, self.merged_roots = arguments, None
    def run(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err): code = cli_main(self.arguments)
            if code == 0:
                try: self.merged_roots = preview_merged_roots(self.arguments)
                except (OSError, ValueError, SystemExit): self.merged_roots = None
        except SystemExit as exc: code = int(exc.code or 0)
        except Exception as exc: code, _ = 1, err.write(f"error: {exc}\n")
        self.completed.emit(code, out.getvalue(), err.getvalue())


class AIClassifyThread(QThread):
    progress, finished_result, failed = Signal(int, int, str), Signal(object), Signal(str)
    def __init__(self, roots: dict[str, BookmarkFolder], config: AIConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent); self.roots, self.config = roots, config
    def run(self) -> None:
        try: self.finished_result.emit(classify_bookmark_roots(self.roots, self.config, progress_callback=lambda d, t, m: self.progress.emit(d, t, m)))
        except Exception as exc: self.failed.emit(str(exc))

class AIConnectionTestThread(QThread):
    completed = Signal(bool, str)
    def __init__(self, config: AIConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent); self.config = config
    def run(self) -> None:
        try: self.completed.emit(True, check_ai_connection(self.config))
        except Exception as exc: self.completed.emit(False, str(exc))

class AIModelListThread(QThread):
    completed = Signal(bool, object)
    def __init__(self, config: AIConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent); self.config = config
    def run(self) -> None:
        try: self.completed.emit(True, fetch_available_models(self.config))
        except Exception as exc: self.completed.emit(False, str(exc))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.command_thread = self.ai_thread = self.ai_test_thread = self.ai_models_thread = None
        self._domain_doc = self._ai_doc = self._ai_result = self._merged_roots = None; self._ai_use_merged = False
        self.setWindowTitle("BookmarkClearup"); self.resize(1240, 800); self.setMinimumSize(1020, 680); self.setStyleSheet(build_stylesheet())
        self._build(); self.refresh_detected_browsers(); self._input_changed(); self._output_changed(); self._status("就绪 · 默认仅预览")

    def _warn(self, title: str, msg: str) -> None: self._status(msg, True); QMessageBox.warning(self, title, msg)
    def _confirm(self, title: str, msg: str) -> bool: return QMessageBox.question(self, title, msg, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes
    def _pick_file(self, title: str, cb) -> None:
        if path := QFileDialog.getOpenFileName(self, title, "", _BM_FILTER)[0]: cb(path)

    def _build(self) -> None:
        root, sidebar = QWidget(objectName="root"), QFrame(objectName="sidebar"); sidebar.setFixedWidth(236)
        logo = QLabel(); logo.setPixmap(svg_pixmap("logo", 28))
        brand = pack(QVBoxLayout, [
            pack(QHBoxLayout, [logo, QLabel("BookmarkClearup", objectName="brandTitle"), None, QLabel("0.1", objectName="brandVersion")], spacing=8),
            QLabel("多浏览器书签安全整理工具", objectName="brandTagline"),
        ], spacing=6)
        self._nav_buttons: list[QPushButton] = []
        for idx, (ico, label, tip) in enumerate((
            ("merge", "合并书签", "合并多个浏览器或导出的书签并自动去重"),
            ("sparkles", "AI 分类", "用大模型按主题自动重组混乱的书签目录"),
            ("globe", "同域名对比", "查找同一网站下多个相近链接并手动筛选"),
            ("archive", "备份管理", "查看并按时间清理覆盖前自动生成的备份"),
        )):
            btn = QPushButton(f"  {label}", objectName="navItem", toolTip=tip); btn.setIconSize(QSize(16, 16)); btn.setProperty("iconName", ico)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i)); self._nav_buttons.append(btn)
        self.sidebar_browsers_card, self.sidebar_browsers_label = QFrame(objectName="sidebarCard"), QLabel("正在检测本机浏览器…", objectName="muted", wordWrap=True)
        pack(QVBoxLayout, [QLabel("本机已识别", objectName="field"), self.sidebar_browsers_label], self.sidebar_browsers_card, margins=(14, 12, 14, 12), spacing=5)
        self.status_text = QLabel(objectName="muted", wordWrap=True)
        pack(QVBoxLayout, [brand, QLabel("功能", objectName="navSection"), *self._nav_buttons, None, self.sidebar_browsers_card, QLabel("● 安全模式 · 默认仅预览", objectName="safePill"), self.status_text], sidebar, margins=(16, 22, 16, 18), spacing=6)
        self.pages = self.tabs = QStackedWidget()
        for builder in (self._merge_tab, self._ai_tab, self._domain_tab, self._backup_tab): self.pages.addWidget(builder())
        pack(QHBoxLayout, [sidebar, (self.pages, 1)], root, margins=(0, 0, 0, 0), spacing=0)
        self.setCentralWidget(root); self._switch_page(0)

    def _switch_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons): set_active(btn, i == index, btn.property("iconName"), 16)

    def _merge_tab(self) -> QWidget:
        self.detect_fill_btn = icon_btn("radar", "自动识别本机浏览器", "扫描本机 Chrome / Edge / Safari 书签并自动填入", self.auto_fill_detected_browsers)

        # Step 1: Bookmarks source
        self.file_radio, self.profile_radio = QRadioButton("本地文件", objectName="segBtn", checked=True), QRadioButton("浏览器配置", objectName="segBtn")
        grp = QButtonGroup(self); [grp.addButton(b) for b in (self.file_radio, self.profile_radio)]
        seg = seg_frame([(self.file_radio, 1), (self.profile_radio, 1)])
        self.input_stack = QStackedWidget(); self.input_stack.addWidget(self._file_inputs()); self.input_stack.addWidget(self._profile_inputs())
        step1_card = card([step_header("1", "选择要合并的书签"), seg, self.input_stack], spacing=12)

        # Step 2: Output action (primary)
        self.output_combo = combo((("仅预览（不写入）", "preview"), ("保存单一结果", "single"), ("生成独立结果", "directory"), ("覆盖基准文件", "inplace")))
        self.destination_edit = QLineEdit(placeholderText="选择保存文件或目录")
        self.destination_label, self.destination_box = QLabel("保存位置", objectName="field"), QWidget()
        pack(QVBoxLayout, [self.destination_label, pack(QHBoxLayout, [(self.destination_edit, 1), tool_btn("folder", "选择输出位置", self._browse_output)], spacing=8)], self.destination_box, margins=(0, 0, 0, 0), spacing=6)
        self.warning = QLabel("覆盖前会自动生成时间命名备份，并弹窗要求再次确认。", objectName="warning", wordWrap=True)
        step2_card = card([step_header("2", "选择输出方式"), self.output_combo, self.destination_box, self.warning], spacing=10)

        # Collapsible advanced options (collapsed by default)
        self.strategy_combo = combo((("精确 URL 去重", "exact-url"), ("归一化 URL 去重", "normalized-url")))
        self.cross_folder_check, self.group_domain_check = QCheckBox("跨目录去重"), QCheckBox("按域名归类 ≥")
        self.group_domain_spin = QSpinBox(minimum=2, maximum=99, value=2, enabled=False); self.group_domain_spin.setFixedWidth(60)
        self.group_domain_check.toggled.connect(self.group_domain_spin.setEnabled)
        self.format_combo = combo((("自动识别", None), ("JSON", "json"), ("HTML", "html")))
        self.merge_adv_section = CollapsibleSection(
            "高级选项",
            [
                field("去重策略", self.strategy_combo),
                pack(QHBoxLayout, [self.cross_folder_check, self.group_domain_check, self.group_domain_spin, None], spacing=10),
                field("输出格式", self.format_combo),
            ],
            summary="精确去重 · 自动格式",
            expanded=False,
        )

        self.run_button = icon_btn("play", "预览合并", "执行书签合并", self._run, primary=True)
        left_col = scroll_column([step1_card, step2_card, self.merge_adv_section], self.run_button)

        # Right panel: compact stats strip + clean underline tabs + calm preview
        metric_bar = QFrame(objectName="metricBar"); metric_bar.setFixedHeight(62)
        self.stat_values, m_items = {}, []
        for idx, (k, label, accent) in enumerate((("base", "基准书签", False), ("sources", "来源书签", False), ("added", "预计新增", True), ("result", "合并后总计", False))):
            if idx: m_items.append(QFrame(objectName="vdivider"))
            self.stat_values[k] = val = QLabel("—", objectName="statValueAccent" if accent else "statValue")
            m_items.append((pack(QVBoxLayout, [QLabel(label, objectName="statName"), val], margins=(16, 8, 16, 8), spacing=1), 1))
        pack(QHBoxLayout, m_items, metric_bar, margins=(0, 4, 0, 4), spacing=0)

        self._sub_btns = [QPushButton(t, objectName="ghostTab") for t in ("书签预览", "当前配置", "运行日志")]
        self.merge_preview = BookmarkPreviewWidget(
            tree_headers=["名称 / 目录", "链接 (URL)", "所在目录"], flat_headers=["名称", "链接 (URL)", "所在目录"],
            filter_placeholder="按名称、链接或目录筛选…", empty_icon="merge",
            empty_title="尚未生成合并预览",
            empty_desc="在左侧选择基准与来源书签，点击「预览合并」即可在此查看去重后的完整目录，不会改动原文件。",
            col_widths=(190, 220),
        )
        self.preview_tree, self.preview_flat, self.preview_stack, self.preview_filter_edit, self.preview_count_label, self.preview_tree_btn, self.preview_flat_btn = (
            self.merge_preview.tree, self.merge_preview.flat, self.merge_preview.stack,
            self.merge_preview.filter_edit, self.merge_preview.count_label, self.merge_preview.tree_btn, self.merge_preview.flat_btn,
        )
        self.summary = QTreeWidget(rootIsDecorated=False, alternatingRowColors=True); self.summary.setHeaderLabels(["配置项", "当前值"])
        self.log = QPlainTextEdit(readOnly=True, objectName="logView", placeholderText="运行后的统计与命令行输出将显示在这里")
        self._sub_stack = QStackedWidget()
        for w in (self.merge_preview, self.summary, self.log): self._sub_stack.addWidget(w)
        for idx, b in enumerate(self._sub_btns): b.clicked.connect(lambda _=False, i=idx: self._switch_subtab(i))
        self._switch_subtab(0)

        right_col = card([
            metric_bar,
            pack(QHBoxLayout, [*self._sub_btns, None], spacing=18),
            QFrame(objectName="hairline"),
            (self._sub_stack, 1),
        ], margins=(20, 18, 20, 18), spacing=12, name="surfacePanel")

        self.file_radio.toggled.connect(self._input_changed); self.output_combo.currentIndexChanged.connect(self._output_changed)
        for sig in (self.format_combo.currentIndexChanged, self.strategy_combo.currentIndexChanged, self.cross_folder_check.toggled, self.group_domain_check.toggled, self.base_edit.textChanged, self.destination_edit.textChanged):
            sig.connect(self._summary)
        return page_shell("合并书签", "将多个浏览器或导出的书签安全合二为一，自动去重并保留原有目录", self.detect_fill_btn, [(pack(QHBoxLayout, [left_col, (right_col, 1)], spacing=24), 1)])

    def _switch_subtab(self, idx: int) -> None:
        self._sub_stack.setCurrentIndex(idx)
        for i, b in enumerate(self._sub_btns): set_active(b, i == idx)
    def set_preview_mode(self, mode: str) -> None: self.merge_preview.set_mode(mode)
    def populate_merge_preview(self, roots: dict[str, BookmarkFolder]) -> None:
        self._merged_roots = roots; self.merge_preview.set_data(roots); self._switch_subtab(0)

    def _file_inputs(self) -> QWidget:
        self.base_edit = QLineEdit(placeholderText="选择基准书签（Bookmarks / JSON / HTML / Plist）")
        self.source_list = QListWidget(minimumHeight=82, maximumHeight=120, alternatingRowColors=True)
        w = QWidget()
        pack(QVBoxLayout, [
            field("基准书签", row_widget([(self.base_edit, 1), tool_btn("folder", "选择基准文件", lambda: self._pick_file("选择基准书签", self.base_edit.setText))])),
            pack(QHBoxLayout, [QLabel("来源书签", objectName="field"), None, tool_btn("plus", "添加来源文件", lambda: [self.add_source_path(p) for p in QFileDialog.getOpenFileNames(self, "添加来源书签", "", _BM_FILTER)[0]], "添加"), tool_btn("trash", "移除选中来源", self._remove_sources)], spacing=6),
            self.source_list,
        ], w, margins=(0, 2, 0, 0), spacing=10)
        return w

    def _profile_inputs(self) -> QWidget:
        w, browsers = QWidget(), (("Chrome", "chrome"), ("Edge", "edge"), ("Safari", "safari"))
        grid = QGridLayout(w); grid.setContentsMargins(0, 2, 0, 0); grid.setHorizontalSpacing(10); grid.setVerticalSpacing(8)
        self.base_browser, self.source_browser, self.base_profile, self.source_profile = combo(browsers, 0), combo(browsers, 1), QComboBox(), QComboBox()
        for r, c, wid in ((0, 0, QLabel("基准浏览器", objectName="field")), (0, 1, QLabel("基准 Profile", objectName="field")), (1, 0, self.base_browser), (1, 1, self.base_profile), (2, 0, QLabel("来源浏览器", objectName="field")), (2, 1, QLabel("来源 Profile", objectName="field")), (3, 0, self.source_browser), (3, 1, self.source_profile)):
            grid.addWidget(wid, r, c)
        grid.addWidget(icon_btn("refresh", "刷新本机 Profile", "重新扫描本机浏览器 Profile", self.refresh_profiles), 4, 0, 1, 2)
        self.base_browser.currentIndexChanged.connect(self.refresh_profiles); self.source_browser.currentIndexChanged.connect(self.refresh_profiles); return w

    def _ai_tab(self) -> QWidget:
        self.ai_test_btn = icon_btn("radar", "测试连接", "验证当前 API 地址、Key 与模型是否可用", self.test_ai_model_connection)
        self.ai_source_combo = QComboBox()
        self.ai_source_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ai_source_combo.setMinimumContentsLength(12)
        self.ai_source_combo.currentIndexChanged.connect(self._ai_source_changed)
        self.ai_file_edit = QLineEdit(placeholderText="或选择本地书签文件（Bookmarks/.json/.html/.plist）")
        self.ai_use_merged_btn = icon_btn("merge", "使用当前合并预览结果", "直接对「合并书签」页的预览结果进行 AI 分类", self.use_merged_for_ai)
        step1_card = card([
            step_header("1", "选择待整理书签"),
            pack(QHBoxLayout, [(self.ai_source_combo, 1), tool_btn("refresh", "重新检测本机浏览器", self.refresh_detected_browsers)], spacing=8),
            pack(QHBoxLayout, [(self.ai_file_edit, 1), tool_btn("folder", "选择本地书签文件", lambda: self._pick_file("选择待分类书签", self._set_manual_ai_file), "浏览")], spacing=8),
            self.ai_use_merged_btn,
        ], spacing=10)

        cfg = load_ai_config()
        self.ai_preset_combo = combo((("OpenAI", "openai"), ("Claude (Anthropic)", "claude"), ("Gemini (Google)", "gemini"), ("DeepSeek", "deepseek"), ("通义千问 (DashScope)", "qwen"), ("智谱 GLM", "zhipu"), ("Ollama (本地)", "ollama"), ("自定义", "custom")))
        if (i := self.ai_preset_combo.findData(cfg.preset)) >= 0: self.ai_preset_combo.setCurrentIndex(i)
        self.ai_preset_combo.currentIndexChanged.connect(self._ai_preset_changed)
        self.ai_format_combo = combo((("OpenAI 兼容", "openai"), ("Anthropic Claude", "anthropic"), ("Google Gemini", "gemini")))
        if (i := self.ai_format_combo.findData(cfg.api_format)) >= 0: self.ai_format_combo.setCurrentIndex(i)
        self.ai_base_url_edit = QLineEdit(cfg.base_url, placeholderText="https://api.openai.com/v1")
        self.ai_api_key_edit = QLineEdit(cfg.api_key, placeholderText="sk-...（本地 Ollama 可留空）"); self.ai_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.ai_key_toggle_btn = QToolButton(text="显示", toolTip="显示或隐藏 API Key"); self.ai_key_toggle_btn.clicked.connect(self._toggle_ai_key_visibility)
        self.ai_model_edit = QLineEdit(cfg.model, placeholderText="gpt-4o-mini / claude-sonnet-4-5 / gemini-2.5-flash")
        self.ai_fetch_models_btn = QToolButton(text="拉取模型", toolTip="从当前 API 地址拉取可用模型列表"); self.ai_fetch_models_btn.clicked.connect(self.fetch_ai_models)
        self.ai_batch_spin = QSpinBox(minimum=5, maximum=200, value=cfg.batch_size); self.ai_batch_spin.setFixedWidth(78)
        self.ai_prompt_edit = QPlainTextEdit(cfg.custom_prompt or DEFAULT_CUSTOM_PROMPT); self.ai_prompt_edit.setMinimumHeight(88); self.ai_prompt_edit.setMaximumHeight(110)
        self.ai_save_cfg_btn = icon_btn("save", "保存配置", "将当前模型配置保存到本机", self.save_current_ai_config)

        step2_card = card([
            step_header("2", "分类偏好（提示词）"),
            self.ai_prompt_edit,
        ], spacing=10)

        # Collapsible model/API plumbing: expanded only if unconfigured (no key & not ollama)
        needs_setup = not cfg.api_key.strip() and cfg.preset != "ollama"
        self.ai_cfg_section = CollapsibleSection(
            "模型与接口配置",
            [
                pack(QHBoxLayout, [(field("服务商预设", self.ai_preset_combo), 1), (field("API 协议", self.ai_format_combo), 1)], spacing=10),
                field("API 地址 (Base URL)", self.ai_base_url_edit),
                field("API Key", row_widget([(self.ai_api_key_edit, 1), self.ai_key_toggle_btn])),
                pack(QHBoxLayout, [(field("模型名称", row_widget([(self.ai_model_edit, 1), self.ai_fetch_models_btn])), 1), field("每批条数", self.ai_batch_spin)], spacing=10),
                pack(QHBoxLayout, [None, self.ai_save_cfg_btn]),
            ],
            summary=cfg.model or "未配置模型",
            expanded=needs_setup,
        )
        self.ai_model_edit.textChanged.connect(self._update_ai_cfg_summary)
        self.ai_preset_combo.currentIndexChanged.connect(self._update_ai_cfg_summary)
        self._update_ai_cfg_summary()

        self.ai_run_btn = icon_btn("sparkles", "开始 AI 分类", "调用模型整理书签并在右侧预览结果", self.run_ai_classification, primary=True)
        left_col = scroll_column([step1_card, step2_card, self.ai_cfg_section], self.ai_run_btn)

        self.ai_preview = BookmarkPreviewWidget(
            tree_headers=["名称 / 新目录", "链接 (URL)", "新目录", "原目录"], flat_headers=["名称", "链接 (URL)", "新目录", "原目录"],
            filter_placeholder="按名称、链接、新目录或原目录筛选…", empty_icon="sparkles",
            empty_title="准备就绪，等待 AI 整理",
            empty_desc="AI 会按主题重新规划书签目录。结果会先在此展示新旧目录对比，确认无误后再另存为或覆盖原文件。",
            col_widths=(170, 180, 115), show_origin=True,
        )
        self.ai_preview_tree, self.ai_preview_flat, self.ai_preview_stack, self.ai_filter_edit, self.ai_count_label, self.ai_tree_btn, self.ai_flat_btn = (
            self.ai_preview.tree, self.ai_preview.flat, self.ai_preview.stack,
            self.ai_preview.filter_edit, self.ai_preview.count_label, self.ai_preview.tree_btn, self.ai_preview.flat_btn,
        )
        self.ai_result_label = QLabel("预览确认无误后，可另存为书签文件或安全覆盖原文件", objectName="muted", wordWrap=True)
        self.ai_save_btn = icon_btn("download", "另存为文件", "将 AI 整理后的书签单独保存为 JSON / HTML / Plist 文件", self.save_ai_result, primary=True); self.ai_save_btn.setEnabled(False)
        self.ai_overwrite_btn = QPushButton("覆盖原文件", objectName="danger", enabled=False, toolTip="直接覆盖当前选择的书签文件（覆盖前自动生成 .bak 备份并再次确认）"); self.ai_overwrite_btn.clicked.connect(self.overwrite_ai_result)
        right_col = card([(self.ai_preview, 1), QFrame(objectName="hairline"), pack(QHBoxLayout, [(self.ai_result_label, 1), self.ai_save_btn, self.ai_overwrite_btn], spacing=10)], margins=(20, 18, 20, 18), spacing=14, name="surfacePanel")
        return page_shell("AI 分类", "用大模型按主题自动整理杂乱书签，先对比预览，再决定保存或覆盖", self.ai_test_btn, [(pack(QHBoxLayout, [left_col, (right_col, 1)], spacing=24), 1)])

    def _update_ai_cfg_summary(self) -> None:
        if hasattr(self, "ai_cfg_section"):
            self.ai_cfg_section.set_summary(self.ai_model_edit.text().strip() or "未配置模型")
    def _toggle_ai_key_visibility(self) -> None:
        hidden = self.ai_api_key_edit.echoMode() == QLineEdit.EchoMode.Password
        self.ai_api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password); self.ai_key_toggle_btn.setText("隐藏" if hidden else "显示")
    def _ai_preset_changed(self) -> None:
        if (preset := self.ai_preset_combo.currentData()) in PROVIDER_PRESETS and preset != "custom":
            url, model, fmt = PROVIDER_PRESETS[preset]; self.ai_base_url_edit.setText(url); self.ai_model_edit.setText(model)
            if (i := self.ai_format_combo.findData(fmt)) >= 0: self.ai_format_combo.setCurrentIndex(i)
    def _set_manual_ai_file(self, path: str) -> None: self._ai_use_merged = False; self.ai_source_combo.setCurrentIndex(0); self.ai_file_edit.setText(path)
    def _ai_source_changed(self) -> None:
        if hasattr(self, "ai_file_edit") and (d := self.ai_source_combo.currentData()): self._ai_use_merged = False; self.ai_file_edit.setText(str(d))
    def use_merged_for_ai(self) -> None:
        if not self._merged_roots: return self._status("请先在「合并书签」页执行一次预览合并", True)
        self._ai_use_merged, self._ai_doc = True, InputDocument(Path("merged_bookmarks.json"), "json", None, self._merged_roots)
        self.ai_source_combo.setCurrentIndex(0); self.ai_file_edit.setText("[当前合并预览结果]"); self._status("已载入当前合并预览结果，可点击「开始 AI 分类」")
    def current_ai_config(self) -> AIConfig:
        return AIConfig(base_url=self.ai_base_url_edit.text().strip(), api_key=self.ai_api_key_edit.text().strip(), model=self.ai_model_edit.text().strip(), api_format=str(self.ai_format_combo.currentData() or "openai"), batch_size=self.ai_batch_spin.value(), custom_prompt=self.ai_prompt_edit.toPlainText().strip() or DEFAULT_CUSTOM_PROMPT, preset=str(self.ai_preset_combo.currentData() or "custom"))
    def _validated_ai_config(self) -> AIConfig | None:
        cfg = self.current_ai_config()
        try: cfg.validate(); return cfg
        except ValueError as exc:
            self.ai_cfg_section.set_expanded(True)
            self._warn("模型配置不完整", str(exc)); return None
    def save_current_ai_config(self, path: Path | str | None = None) -> Path:
        saved = save_ai_config(self.current_ai_config(), path=path); self._status(f"模型配置已保存：{saved.name}"); return saved
    def set_ai_preview_mode(self, mode: str) -> None: self.ai_preview.set_mode(mode)

    def test_ai_model_connection(self) -> None:
        if (cfg := self._validated_ai_config()) is None: return
        self.ai_test_btn.setEnabled(False); self._status(f"正在测试连接 {cfg.model}…")
        self.ai_test_thread = AIConnectionTestThread(cfg, self); self.ai_test_thread.completed.connect(self._ai_connection_tested); self.ai_test_thread.start()
    def _ai_connection_tested(self, ok: bool, detail: str) -> None:
        self.ai_test_btn.setEnabled(True); self.ai_test_thread = None
        self._status("模型连接成功" if ok else f"连接失败：{detail}", not ok)
        (QMessageBox.information if ok else QMessageBox.warning)(self, "连接成功" if ok else "连接失败", f"模型响应正常：{detail[:120]}" if ok else detail)
    def fetch_ai_models(self) -> None:
        cfg = self.current_ai_config()
        if not cfg.base_url.strip(): return self._warn("配置不完整", "请先配置模型 API 地址 (Base URL)")
        self.ai_fetch_models_btn.setEnabled(False); self._status("正在拉取可用模型列表…")
        self.ai_models_thread = AIModelListThread(cfg, self); self.ai_models_thread.completed.connect(self._ai_models_fetched); self.ai_models_thread.start()
    def _ai_models_fetched(self, ok: bool, payload: object) -> None:
        self.ai_fetch_models_btn.setEnabled(True); self.ai_models_thread = None
        if not ok: return self._warn("拉取模型失败", str(payload))
        models = payload if isinstance(payload, list) else []
        if not models: return self._warn("未找到可用模型", "当前协议下未返回可用模型，请检查 API 地址、协议或 Key。")
        cur = self.ai_model_edit.text().strip()
        idx = models.index(cur) if cur in models else 0
        chosen, accepted = QInputDialog.getItem(self, "选择可用模型", f"当前协议下共找到 {len(models)} 个模型：", models, idx, False)
        if accepted and chosen: self.ai_model_edit.setText(chosen); self._status(f"已选择模型：{chosen}")

    def run_ai_classification(self) -> None:
        if (cfg := self._validated_ai_config()) is None: return
        if self._ai_use_merged and self._merged_roots:
            self._ai_doc = InputDocument(Path("merged_bookmarks.json"), "json", None, self._merged_roots)
        else:
            raw = self.ai_file_edit.text().strip() or (self.ai_source_combo.currentData() or "")
            if not raw or not Path(raw).is_file(): return self._warn("未选择书签", "请选择有效的本机浏览器书签或本地书签文件")
            try: self._ai_doc = _load_input(raw)
            except (OSError, ValueError) as exc: return self._warn("读取书签失败", str(exc))
        save_ai_config(cfg)
        for btn in (self.ai_run_btn, self.ai_save_btn, self.ai_overwrite_btn): btn.setEnabled(False)
        self._status(f"正在使用 {cfg.model} 进行 AI 分类…")
        self.ai_thread = AIClassifyThread(self._ai_doc.roots, cfg, self)
        self.ai_thread.progress.connect(lambda _d, _t, msg: self._status(msg))
        self.ai_thread.finished_result.connect(self._ai_classification_completed)
        self.ai_thread.failed.connect(self._ai_classification_failed); self.ai_thread.start()

    def _ai_classification_completed(self, result: ClassificationResult) -> None:
        self.ai_run_btn.setEnabled(True); self.ai_thread = None; self.populate_ai_preview(result)
        self._status(f"AI 分类完成：共 {result.total_bookmarks} 条，调整 {result.moved_bookmarks} 条")
    def _ai_classification_failed(self, error: str) -> None:
        self.ai_run_btn.setEnabled(True); self.ai_thread = None; self._warn("AI 分类失败", error)
    def populate_ai_preview(self, result: ClassificationResult) -> None:
        self._ai_result = result; self.ai_preview.set_data(result.roots, origin_map=result.origin_map, total=result.total_bookmarks)
        self.ai_save_btn.setEnabled(True); self.ai_overwrite_btn.setEnabled(self._ai_doc is not None and not self._ai_use_merged and self._ai_doc.path.is_file())
        self.ai_result_label.setText(f"共整理 {result.total_bookmarks} 条 · 归入 {result.folder_count} 个目录 · 调整 {result.moved_bookmarks} 条")

    def save_ai_result(self, destination: str | Path | None = None) -> Path | None:
        if self._ai_result is None or self._ai_doc is None or (destination is None and not (destination := QFileDialog.getSaveFileName(self, "另存为 AI 分类结果", "", _SAVE_FILTER)[0])): return None
        target = Path(destination)
        try: _write_one(target, _path_format(target) or self._ai_doc.format, self._ai_doc, self._ai_result.roots, output=True)
        except (OSError, ValueError, FileExistsError) as exc: self._warn("保存失败", str(exc)); return None
        self._status(f"已保存 AI 分类结果：{target.name}"); return target

    def overwrite_ai_result(self) -> Path | None:
        if self._ai_result is None or self._ai_doc is None or self._ai_use_merged or not self._ai_doc.path.is_file():
            return self._status("当前来源不支持直接覆盖，请使用「另存为文件」", True)
        target = self._ai_doc.path
        if not self._confirm("确认覆盖原书签文件", f"即将使用 AI 分类结果覆盖以下书签文件：\n{target}\n\n覆盖前会自动生成时间命名的 .bak 备份文件。建议先关闭对应浏览器后再继续，是否确定覆盖？"):
            return self._status("已取消覆盖原书签文件")
        try: _, backup = _write_one(target, self._ai_doc.format, self._ai_doc, self._ai_result.roots, output=False, in_place=True, confirm=True)
        except (OSError, ValueError, PermissionError) as exc: self._warn("覆盖失败", str(exc)); return None
        self._status(f"已覆盖原书签，备份：{backup.name if backup else '无'}")
        QMessageBox.information(self, "覆盖成功", f"已成功写入：{target}\n自动备份：{backup}"); return backup

    def _domain_tab(self) -> QWidget:
        self.domain_source_combo = QComboBox()
        self.domain_source_combo.currentIndexChanged.connect(lambda: hasattr(self, "domain_file_edit") and (d := self.domain_source_combo.currentData()) and self.domain_file_edit.setText(str(d)))
        self.domain_file_edit = QLineEdit(placeholderText="或手动选择书签文件（Bookmarks / .json / .html / .plist）")
        newest_btn, all_btn = QPushButton("每组仅留最新"), QPushButton("全部保留")
        newest_btn.clicked.connect(self.keep_newest_per_domain); all_btn.clicked.connect(self.keep_all_domains)
        toolbar = card([
            pack(QHBoxLayout, [(self.domain_source_combo, 1), tool_btn("refresh", "重新检测本机浏览器", self.refresh_detected_browsers), tool_btn("folder", "手动选择书签文件", lambda: self._pick_file("选择书签文件", lambda p: (self.domain_source_combo.setCurrentIndex(0), self.domain_file_edit.setText(p))), "浏览"), newest_btn, all_btn], spacing=8),
            self.domain_file_edit,
        ], margins=(18, 14, 18, 14), spacing=10)
        self.domain_tree = QTreeWidget(alternatingRowColors=True); self.domain_tree.setUniformRowHeights(True)
        self.domain_tree.setHeaderLabels(["域名 / 书签（勾选=保留）", "子路径", "所在目录", "完整 URL", "归入域名目录"])
        self._domain_stack = QStackedWidget()
        self._domain_stack.addWidget(empty_state("globe", "查找同一网站下的重复收藏", "点击右上角「扫描同域名」，找出同域名但路径不同的书签，按需勾选保留或归入独立目录。"))
        self._domain_stack.addWidget(self.domain_tree)
        self.domain_summary_label = QLabel("勾选需要保留的书签，取消勾选即在导出时移除", objectName="muted")
        self.domain_export_btn = icon_btn("download", "导出整理结果", "安全导出为新文件", self.export_domain_decisions, primary=True); self.domain_export_btn.setEnabled(False)
        return page_shell("同域名对比", "找出同一网站下收藏的多个相近页面，自主决定保留、移除或归入同一文件夹", icon_btn("search", "扫描同域名", "扫描同域名不同后缀书签", self.scan_same_domains, primary=True), [toolbar, (self._domain_stack, 1), pack(QHBoxLayout, [self.domain_summary_label, None, self.domain_export_btn])])

    def refresh_detected_browsers(self) -> list:
        sources = discover_browser_sources()
        if hasattr(self, "sidebar_browsers_label"):
            self.sidebar_browsers_label.setText("<br>".join(f"<span style='color:#10B981'>●</span> {s.label}" for s in sources) if sources else "未检测到本地浏览器")
        for attr, edit_attr, label, skip in (("domain_source_combo", "domain_file_edit", "手动指定文件 / 基准书签", False), ("ai_source_combo", "ai_file_edit", "手动指定书签文件", self._ai_use_merged)):
            if hasattr(self, attr):
                cb = getattr(self, attr); cb.blockSignals(True); cb.clear(); cb.addItem(label, None)
                for s in sources: cb.addItem(f"{s.label} ({s.path.name})", str(s.path))
                if sources and not skip: cb.setCurrentIndex(1); getattr(self, edit_attr).setText(str(sources[0].path))
                cb.blockSignals(False)
        return sources
    def auto_fill_detected_browsers(self) -> None:
        if not (sources := self.refresh_detected_browsers()): return self._status("未检测到本机 Chrome / Edge / Safari 书签文件", True)
        self.file_radio.setChecked(True); self.base_edit.setText(str(sources[0].path)); self.source_list.clear()
        for src in sources[1:]: self.add_source_path(src.path)
        self._summary(); self._status(f"已自动识别 {len(sources)} 个本机浏览器书签")

    def scan_same_domains(self) -> None:
        raw = self.domain_file_edit.text().strip() or (self.domain_source_combo.currentData() or "") or self.base_edit.text().strip()
        if not raw or not Path(raw).is_file(): return self._status("请选择有效的书签文件", True)
        try: self._domain_doc = _load_input(raw)
        except (OSError, ValueError) as exc: return self._status(str(exc), True)
        top_items, total_items = [], 0
        for rname, root in self._domain_doc.roots.items():
            for grp in find_same_domain_groups(root):
                total_items += len(grp.entries)
                p = QTreeWidgetItem([f"{grp.domain}  ({len(grp.entries)} 条)", "", rname, "", "归入目录"])
                p.setFlags(p.flags() | Qt.ItemFlag.ItemIsUserCheckable); p.setCheckState(4, Qt.CheckState.Unchecked); p.setData(0, Qt.ItemDataRole.UserRole, (rname, grp.domain))
                for e in grp.entries:
                    c = QTreeWidgetItem(p, [e.name, e.suffix, e.folder, e.url, ""])
                    c.setFlags(c.flags() | Qt.ItemFlag.ItemIsUserCheckable); c.setCheckState(0, Qt.CheckState.Checked); c.setData(0, Qt.ItemDataRole.UserRole, (rname, e.id, e.date_last_used, e.date_added))
                top_items.append(p)
        self.domain_tree.setUpdatesEnabled(False); self.domain_tree.clear(); self.domain_tree.addTopLevelItems(top_items); self.domain_tree.expandAll()
        for col in range(4): self.domain_tree.resizeColumnToContents(col)
        self.domain_tree.setUpdatesEnabled(True); self._domain_stack.setCurrentIndex(1)
        self.domain_summary_label.setText(f"发现 {len(top_items)} 组同域名书签，共 {total_items} 条")
        self.domain_export_btn.setEnabled(bool(top_items)); self._status("同域名扫描完成")
    def keep_newest_per_domain(self) -> None:
        _ts = lambda it: tuple(int(v) if str(v).isdigit() else 0 for v in it.data(0, Qt.ItemDataRole.UserRole)[2:4])
        for i in range(self.domain_tree.topLevelItemCount()):
            grp = self.domain_tree.topLevelItem(i); children = [grp.child(j) for j in range(grp.childCount())]
            if children:
                best = max(children, key=_ts)
                for c in children: c.setCheckState(0, Qt.CheckState.Checked if c is best else Qt.CheckState.Unchecked)
    def keep_all_domains(self) -> None:
        for i in range(self.domain_tree.topLevelItemCount()):
            grp = self.domain_tree.topLevelItem(i)
            for j in range(grp.childCount()): grp.child(j).setCheckState(0, Qt.CheckState.Checked)
    def collect_domain_decisions(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        rem, grp_map = {}, {}
        for i in range(self.domain_tree.topLevelItemCount()):
            grp = self.domain_tree.topLevelItem(i); rname, domain = grp.data(0, Qt.ItemDataRole.UserRole)
            if grp.checkState(4) == Qt.CheckState.Checked: grp_map.setdefault(rname, set()).add(domain)
            for j in range(grp.childCount()):
                if (c := grp.child(j)).checkState(0) == Qt.CheckState.Unchecked: rem.setdefault(rname, set()).add(c.data(0, Qt.ItemDataRole.UserRole)[1])
        return rem, grp_map
    def export_domain_decisions(self, destination: str | Path | None = None) -> Path | None:
        if self._domain_doc is None or (destination is None and not (destination := QFileDialog.getSaveFileName(self, "导出同域名整理结果", "", _SAVE_FILTER)[0])): return None
        target, (rem, grp) = Path(destination), self.collect_domain_decisions()
        updated = {r: apply_domain_selections(root, remove_ids=rem.get(r), group_domains=grp.get(r)) for r, root in self._domain_doc.roots.items()}
        try: _write_one(target, _path_format(target) or self._domain_doc.format, self._domain_doc, updated, output=True)
        except (OSError, ValueError, FileExistsError) as exc: return self._status(str(exc), True)
        self._status(f"已导出整理结果：{target.name}"); return target

    def _backup_tab(self) -> QWidget:
        self.backup_dir = QLineEdit(placeholderText="选择存放书签备份（.bak）的目录")
        self.start_check, self.end_check = QCheckBox("起始时间"), QCheckBox("结束时间")
        self.start_time, self.end_time = QDateTimeEdit(QDateTime.currentDateTime().addMonths(-1)), QDateTimeEdit(QDateTime.currentDateTime())
        for chk, dt in ((self.start_check, self.start_time), (self.end_check, self.end_time)):
            dt.setDisplayFormat("yyyy-MM-dd HH:mm:ss"); dt.setCalendarPopup(True); dt.setEnabled(False); chk.toggled.connect(dt.setEnabled)
        bar = card([
            pack(QHBoxLayout, [(self.backup_dir, 1), tool_btn("folder", "选择备份目录", lambda: (p := QFileDialog.getExistingDirectory(self, "选择备份目录")) and self.backup_dir.setText(p), "选择目录")], spacing=10),
            pack(QHBoxLayout, [self.start_check, self.start_time, self.end_check, self.end_time, None], spacing=12),
        ], margins=(18, 16, 18, 16), spacing=12)
        self.backup_list = QListWidget(selectionMode=QListWidget.SelectionMode.NoSelection, alternatingRowColors=True)
        self._backup_stack = QStackedWidget()
        self._backup_stack.addWidget(empty_state("archive", "尚未扫描备份文件", "每次覆盖原书签前都会自动生成时间命名的 .bak 备份。选择目录后点击右上角「扫描备份」即可查看或清理。"))
        self._backup_stack.addWidget(self.backup_list)
        self.backup_count, self.clean_button = QLabel("尚未扫描", objectName="muted"), QPushButton("清理列表中的备份", objectName="danger", enabled=False)
        self.clean_button.setIcon(svg_icon("trash", 14, "#E11D48")); self.clean_button.clicked.connect(self.clean_scanned_backups)
        return page_shell("备份管理", "管理覆盖书签前自动生成的安全备份，支持按时间范围筛选和清理", icon_btn("search", "扫描备份", "扫描目录中的备份文件", self.scan_backups, primary=True), [bar, (self._backup_stack, 1), pack(QHBoxLayout, [self.backup_count, None, self.clean_button])])

    def add_source_path(self, path: str | Path) -> None:
        v = str(Path(path))
        if v not in {self.source_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.source_list.count())}:
            it = QListWidgetItem(Path(v).name or v); it.setData(Qt.ItemDataRole.UserRole, v); it.setToolTip(v); self.source_list.addItem(it)
        self._summary()
    def _remove_sources(self) -> None:
        for it in self.source_list.selectedItems(): self.source_list.takeItem(self.source_list.row(it))
        self._summary()
    def _browse_output(self) -> None:
        if p := (QFileDialog.getSaveFileName(self, "保存结果", "", _SAVE_FILTER)[0] if self.output_combo.currentData() == "single" else QFileDialog.getExistingDirectory(self, "选择输出目录")): self.destination_edit.setText(p)
    def _input_changed(self) -> None:
        self.input_stack.setCurrentIndex(0 if self.file_radio.isChecked() else 1)
        if self.profile_radio.isChecked(): self.refresh_profiles()
        self._summary()
    def _output_changed(self) -> None:
        m = self.output_combo.currentData()
        self.destination_box.setVisible(m in {"single", "directory"}); self.warning.setVisible(m == "inplace")
        self.run_button.setText({"preview": "预览合并", "single": "生成结果", "directory": "生成独立结果", "inplace": "确认并覆盖"}[m])
        self.destination_label.setText("保存文件" if m == "single" else "保存目录"); self._summary()
    def refresh_profiles(self) -> None:
        for br, pr in ((self.base_browser, self.base_profile), (self.source_browser, self.source_profile)):
            pr.clear()
            try:
                for name in discover_profiles(br.currentData()): pr.addItem(name, name)
            except (OSError, ValueError) as exc: pr.addItem("未找到 Profile", None); pr.setToolTip(str(exc))
        self._summary()

    def build_arguments(self) -> list[str]:
        args: list[str] = []
        if self.file_radio.isChecked():
            base = Path(self.base_edit.text().strip())
            if not base.is_file(): raise ValueError("请选择有效的基准书签文件")
            sources = [Path(self.source_list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.source_list.count())]
            if not sources: raise ValueError("请至少添加一个来源书签文件")
            if missing := next((p for p in sources if not p.is_file()), None): raise ValueError(f"来源文件不存在：{missing}")
            args.extend(["--base", str(base), "--source", *(str(p) for p in sources)])
        else:
            bp, sp = self.base_profile.currentData(), self.source_profile.currentData()
            if not bp or not sp: raise ValueError("请选择有效的基准和来源 Profile")
            args.extend(["--base-browser", self.base_browser.currentData(), "--base-profile", bp, "--source-browser", self.source_browser.currentData(), "--source-profile", sp])
        if (strat := self.strategy_combo.currentData()) and strat != "exact-url": args.extend(["--strategy", strat])
        if self.cross_folder_check.isChecked(): args.append("--cross-folder")
        if self.group_domain_check.isChecked(): args.extend(["--group-by-domain", str(self.group_domain_spin.value())])
        if fmt := self.format_combo.currentData(): args.extend(["--output-format", fmt])
        if (mode := self.output_combo.currentData()) in {"single", "directory"}:
            if not (dest := self.destination_edit.text().strip()): raise ValueError("请选择输出位置")
            args.extend(["--output" if mode == "single" else "--output-dir", dest])
        elif mode == "inplace": args.append("--in-place")
        return args

    def _run(self) -> None:
        try: args = self.build_arguments()
        except ValueError as exc: return self._warn("输入不完整", str(exc))
        if self.output_combo.currentData() == "inplace":
            if not self._confirm("确认覆盖", "将覆盖基准书签并生成备份。是否继续？"): return self._status("已取消覆盖")
            args.append("--yes")
        self._summary(); self.log.clear(); self.log.appendPlainText("$ bookmarkclearup " + " ".join(args))
        self.run_button.setEnabled(False); self._status("正在处理…")
        self.command_thread = CommandThread(args, self); self.command_thread.completed.connect(self._completed); self.command_thread.start()
    def _completed(self, code: int, stdout: str, stderr: str) -> None:
        for text in (stdout.strip(), stderr.strip()):
            if text: self.log.appendPlainText(text)
        if m := _STATS.search(stdout):
            for k in self.stat_values: self.stat_values[k].setText(m.group(k))
        if code == 0 and self.command_thread is not None and self.command_thread.merged_roots: self.populate_merge_preview(self.command_thread.merged_roots)
        self._status("操作完成" if code == 0 else f"操作失败（退出码 {code}）", code != 0); self.run_button.setEnabled(True); self.command_thread = None
    def _summary(self) -> None:
        if hasattr(self, "merge_adv_section"):
            parts = ["归一化去重" if self.strategy_combo.currentData() == "normalized-url" else "精确去重"]
            if self.cross_folder_check.isChecked(): parts.append("跨目录")
            if self.group_domain_check.isChecked(): parts.append(f"域名归类≥{self.group_domain_spin.value()}")
            parts.append(self.format_combo.currentText())
            self.merge_adv_section.set_summary(" · ".join(parts))
        if not hasattr(self, "summary"): return
        self.summary.clear(); is_f = self.file_radio.isChecked()
        rows = [("输入方式", "本地文件" if is_f else "浏览器配置"), ("基准", (self.base_edit.text().strip() or "未选择") if is_f else f"{self.base_browser.currentText()} / {self.base_profile.currentText()}"), ("来源", f"{self.source_list.count()} 个文件" if is_f else f"{self.source_browser.currentText()} / {self.source_profile.currentText()}"), ("去重策略", self.strategy_combo.currentText()), ("操作方式", self.output_combo.currentText()), ("输出格式", self.format_combo.currentText())]
        if self.output_combo.currentData() in {"single", "directory"}: rows.append(("目标位置", self.destination_edit.text().strip() or "未选择"))
        self.summary.addTopLevelItems([QTreeWidgetItem([k, v]) for k, v in rows]); self.summary.resizeColumnToContents(0)
    def _status(self, text: str, error: bool = False) -> None:
        self.status_text.setText(text); self.status_text.setStyleSheet(f"color:{'#E11D48' if error else '#71717A'};font-size:11px;font-weight:500")
    def _range(self) -> tuple[datetime | None, datetime | None]:
        return (self.start_time.dateTime().toPython() if self.start_check.isChecked() else None, self.end_time.dateTime().toPython() if self.end_check.isChecked() else None)
    def scan_backups(self) -> None:
        d = Path(self.backup_dir.text().strip())
        if not d.is_dir(): return self._status("请选择有效的备份目录", True)
        try: backups = list_backups(d, *self._range())
        except (OSError, ValueError) as exc: return self._status(str(exc), True)
        self.backup_list.clear()
        for p in backups:
            it = QListWidgetItem(p.name); it.setData(Qt.ItemDataRole.UserRole, str(p)); it.setToolTip(str(p)); self.backup_list.addItem(it)
        self._backup_stack.setCurrentIndex(1)
        self.backup_count.setText(f"找到 {len(backups)} 个备份"); self.clean_button.setEnabled(bool(backups)); self._status("备份扫描完成")
    def clean_scanned_backups(self) -> None:
        if not self.backup_list.count(): return
        if not self._confirm("确认清理", f"将删除 {self.backup_list.count()} 个备份。是否继续？"): return self._status("已取消备份清理")
        try: s, e = self._range(); clean_backups(Path(self.backup_dir.text().strip()), start=s, end=e, dry_run=False, confirm=True)
        except (OSError, ValueError) as exc: return self._status(str(exc), True)
        self.scan_backups(); self._status("备份清理完成")


def main() -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("BookmarkClearup"); app.setStyle("Fusion"); app.setFont(QFont("Microsoft YaHei UI", 10))
    w = MainWindow(); w.show(); return app.exec()
