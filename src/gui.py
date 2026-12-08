"""PySide6 desktop interface for BookmarkClearup — Linear / Apple minimalist aesthetic."""
from __future__ import annotations

import io, re, tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QByteArray, QDateTime, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDateTimeEdit, QFileDialog,
    QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout, QLabel, QLayout,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSpinBox,
    QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from src.bookmark_io import clean_backups, list_backups, output_documents, write_bookmark_file
from src.chromium import discover_browser_sources, discover_profiles
from src.cli import _load_input, _path_format, main as cli_main, preview_merged_roots
from src.domain_ops import apply_domain_selections, find_same_domain_groups
from src.entity import BookmarkFolder
from src.functional import _dir_tuple, visit
from src.html_io import write_html_file
from src.safari_io import build_safari_plist, write_safari_file

_STATS = re.compile(r"base=(?P<base>\d+)\s+sources=(?P<sources>\d+)\s+new=(?P<added>-?\d+)\s+result=(?P<result>\d+)")

# Crisp 1.75px-stroke Lucide-style inline SVG icons
_ICONS = {
    "logo": '<svg viewBox="0 0 24 24" fill="none"><rect width="24" height="24" rx="6" fill="#18181B"/><path d="M7.5 6.5h9a1 1 0 0 1 1 1v10l-5.5-3.2L6.5 17.5v-10a1 1 0 0 1 1-1Z" stroke="#FFFFFF" stroke-width="1.8" stroke-linejoin="round"/></svg>',
    "merge": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 3 7.5 12 12l9-4.5L12 3Z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/></svg>',
    "globe": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8"/><path d="M12 3a13.5 13.5 0 0 1 0 18 13.5 13.5 0 0 1 0-18Z"/></svg>',
    "archive": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/></svg>',
    "radar": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a10 10 0 1 0 10 10"/><path d="M12 6a6 6 0 1 0 6 6"/><circle cx="12" cy="12" r="2"/><path d="m13.4 10.6 6.2-6.2"/></svg>',
    "folder": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/></svg>',
    "plus": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
    "trash": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3"/></svg>',
    "refresh": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>',
    "play": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 4 20 12 6 20 6 4" fill="{c}"/></svg>',
    "search": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    "download": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m0 0-4-4m4 4 4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg>',
    "list": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>',
    "tree": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3v12a3 3 0 0 0 3 3h9"/><path d="M6 9h12"/><circle cx="18" cy="9" r="2"/><circle cx="18" cy="18" r="2"/></svg>',
    "link": '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>',
}


def _svg_pixmap(name: str, size: int = 16, color: str = "#52525B") -> QPixmap:
    svg = _ICONS[name].replace("{c}", color).encode("utf-8")
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg)).render(p)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


def _svg_icon(name: str, size: int = 16, color: str = "#52525B") -> QIcon:
    return QIcon(_svg_pixmap(name, size, color))


def _ensure_qss_assets() -> tuple[str, str]:
    """Write two tiny vector SVGs for QComboBox chevron and QCheckBox checkmark."""
    d = Path(tempfile.gettempdir()) / "bookmarkclearup_ui_assets"
    d.mkdir(exist_ok=True)
    chev = d / "chevron.svg"
    chk = d / "check.svg"
    if not chev.exists():
        chev.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none"><path d="m4.5 6.5 3.5 3.5 3.5-3.5" stroke="#71717A" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>', encoding="utf-8")
    if not chk.exists():
        chk.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none"><path d="m3.5 8.2 3 3 6-6.2" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>', encoding="utf-8")
    return chev.as_posix(), chk.as_posix()


def _build_stylesheet() -> str:
    chev, chk = _ensure_qss_assets()
    return f"""
* {{ outline: none; }}
QMainWindow, QWidget#root {{ background: #FFFFFF; color: #09090B; }}
QWidget {{
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 13px;
    color: #18181B;
}}
QFrame#sidebar {{
    background: #F5F5F7;
    border-right: 1px solid #E6E6EA;
}}
QLabel#brandTitle {{ font-size: 14px; font-weight: 700; color: #09090B; }}
QLabel#brandVersion {{
    font-size: 10px; font-weight: 600; color: #71717A;
    background: #EAEAEF; border-radius: 4px; padding: 1px 5px;
}}
QLabel#navSection {{ font-size: 11px; font-weight: 600; color: #8E8E93; padding: 6px 10px 4px 10px; }}
QPushButton#navItem {{
    text-align: left;
    padding: 9px 12px;
    border-radius: 8px;
    border: 1px solid transparent;
    background: transparent;
    color: #52525B;
    font-weight: 500;
    font-size: 13px;
}}
QPushButton#navItem:hover {{ background: #EBEBF0; color: #09090B; }}
QPushButton#navItem[active="true"] {{
    background: #FFFFFF;
    border: 1px solid #E4E4E8;
    color: #09090B;
    font-weight: 600;
}}
QFrame#sidebarCard {{
    background: #FFFFFF;
    border: 1px solid #E6E6EA;
    border-radius: 10px;
}}
QLabel#pageTitle {{ font-size: 22px; font-weight: 700; color: #09090B; }}
QLabel#pageSub {{ font-size: 12px; color: #71717A; }}
QLabel#kicker {{ font-size: 11px; font-weight: 700; color: #71717A; }}
QLabel#field {{ font-size: 12px; font-weight: 600; color: #3F3F46; }}
QLabel#muted {{ font-size: 12px; color: #71717A; }}
QLabel#safePill {{
    background: #EBEBEF; color: #3F3F46;
    border: 0; border-radius: 8px;
    padding: 6px 10px; font-size: 11px; font-weight: 600;
}}
QFrame#hairline {{ background: #EFEFF2; max-height: 1px; min-height: 1px; border: 0; }}
QFrame#vdivider {{ background: #EAEAEF; max-width: 1px; min-width: 1px; border: 0; }}
QFrame#metricBar, QFrame#groupBox {{
    background: #FAFAFB;
    border: 1px solid #EBEBEF;
    border-radius: 12px;
}}
QLabel#statName {{ font-size: 11px; font-weight: 500; color: #71717A; }}
QLabel#statValue {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 22px; font-weight: 700; color: #09090B;
}}
QLabel#statValueAccent {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 22px; font-weight: 700; color: #2563EB;
}}
QFrame#segmented {{
    background: #F4F4F6;
    border-radius: 9px;
    padding: 3px;
}}
QRadioButton#segBtn {{
    background: transparent;
    color: #71717A;
    border-radius: 7px;
    padding: 6px 14px;
    font-weight: 500;
    font-size: 12px;
}}
QRadioButton#segBtn::indicator {{ width: 0px; height: 0px; }}
QRadioButton#segBtn:hover {{ color: #18181B; }}
QRadioButton#segBtn:checked {{
    background: #FFFFFF;
    color: #09090B;
    font-weight: 600;
}}
QPushButton#subTab {{
    background: transparent;
    border: 0;
    border-radius: 7px;
    padding: 5px 12px;
    color: #71717A;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#subTab[active="true"] {{
    background: #FFFFFF;
    color: #09090B;
    font-weight: 600;
}}
QLineEdit, QComboBox, QDateTimeEdit, QSpinBox {{
    background: #FFFFFF;
    border: 1px solid #E4E4E7;
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 20px;
    color: #09090B;
}}
QLineEdit:hover, QComboBox:hover, QDateTimeEdit:hover, QSpinBox:hover {{ border-color: #D4D4D8; }}
QLineEdit:focus, QComboBox:focus, QDateTimeEdit:focus, QSpinBox:focus {{ border: 1.5px solid #2563EB; }}
QComboBox::drop-down, QDateTimeEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
    border: 0;
    background: transparent;
}}
QComboBox::down-arrow, QDateTimeEdit::down-arrow {{
    image: url({chev});
    width: 14px;
    height: 14px;
}}
QSpinBox::up-button, QSpinBox::down-button {{ border: 0; width: 16px; background: transparent; }}
QComboBox QAbstractItemView {{
    background: #FFFFFF;
    border: 1px solid #E4E4E7;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #F4F4F5;
    selection-color: #09090B;
}}
QListWidget, QTreeWidget {{
    background: #FFFFFF;
    border: 1px solid #EBEBEF;
    border-radius: 10px;
    padding: 4px;
    alternate-background-color: #FAFAFB;
}}
QListWidget::item, QTreeWidget::item {{
    padding: 7px 8px;
    border-radius: 6px;
}}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: #F4F4F6; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: #EFF6FF; color: #1D4ED8; }}
QHeaderView::section {{
    background: #FAFAFB;
    color: #71717A;
    font-size: 11px;
    font-weight: 600;
    padding: 8px 10px;
    border: 0;
    border-bottom: 1px solid #EBEBEF;
}}
QPlainTextEdit {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    background: #FAFAFB;
    border: 1px solid #EBEBEF;
    border-radius: 10px;
    padding: 12px;
    color: #3F3F46;
}}
QPushButton {{
    min-height: 32px;
    padding: 4px 12px;
    border: 1px solid #E4E4E7;
    border-radius: 8px;
    background: #FFFFFF;
    color: #27272A;
    font-weight: 500;
    font-size: 12px;
}}
QPushButton:hover {{ background: #F4F4F5; border-color: #D4D4D8; color: #09090B; }}
QPushButton:disabled {{ background: #FAFAFA; color: #A1A1AA; border-color: #EBEBEF; }}
QPushButton#primary {{
    min-height: 38px;
    padding: 4px 16px;
    background: #18181B;
    color: #FFFFFF;
    border: 0;
    border-radius: 9px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton#primary:hover {{ background: #27272A; }}
QPushButton#primary:pressed {{ background: #09090B; }}
QPushButton#primary:disabled {{ background: #A1A1AA; color: #F4F4F5; }}
QPushButton#danger {{
    min-height: 34px;
    background: #FFF1F2;
    color: #E11D48;
    border: 1px solid #FECDD3;
    border-radius: 8px;
    font-weight: 600;
}}
QPushButton#danger:hover {{ background: #E11D48; color: #FFFFFF; border-color: #E11D48; }}
QPushButton#danger:disabled {{ background: #FAFAFA; color: #A1A1AA; border-color: #EBEBEF; }}
QToolButton {{
    min-width: 30px; min-height: 30px;
    padding: 0 8px;
    border: 1px solid #E4E4E7;
    border-radius: 8px;
    background: #FFFFFF;
    color: #52525B;
    font-size: 12px; font-weight: 500;
}}
QToolButton:hover {{ background: #F4F4F5; border-color: #D4D4D8; color: #09090B; }}
QCheckBox {{ spacing: 7px; color: #3F3F46; font-size: 12px; }}
QCheckBox::indicator {{
    width: 15px; height: 15px;
    border: 1.5px solid #D4D4D8;
    border-radius: 4px;
    background: #FFFFFF;
}}
QCheckBox::indicator:hover {{ border-color: #2563EB; }}
QCheckBox::indicator:checked {{
    border-color: #18181B;
    background: #18181B;
    image: url({chk});
}}
QLabel#warning {{
    background: #FFFBEB; color: #92400E;
    border: 1px solid #FDE68A; border-radius: 8px;
    padding: 9px 11px; font-size: 12px;
}}
QScrollArea#cleanScroll, QWidget#cleanScrollContent {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #D4D4D8; border-radius: 3px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #A1A1AA; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 6px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #D4D4D8; border-radius: 3px; min-width: 28px; }}
"""


def _pack(cls, items, parent=None, *, margins=None, spacing=None):
    lay = cls(parent) if parent is not None else cls()
    if margins is not None:
        lay.setContentsMargins(*margins)
    if spacing is not None:
        lay.setSpacing(spacing)
    for item in items:
        if item is None:
            lay.addStretch()
        elif isinstance(item, tuple):
            (lay.addLayout if isinstance(item[0], QLayout) else lay.addWidget)(*item)
        else:
            (lay.addLayout if isinstance(item, QLayout) else lay.addWidget)(item)
    return lay


def _combo(items, idx: int = 0) -> QComboBox:
    c = QComboBox()
    for text, data in items:
        c.addItem(text, data)
    c.setCurrentIndex(idx)
    return c


class CommandThread(QThread):
    completed = Signal(int, str, str)

    def __init__(self, arguments: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.arguments = arguments
        self.merged_roots: dict[str, BookmarkFolder] | None = None

    def run(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = cli_main(self.arguments)
            if code == 0:
                try:
                    self.merged_roots = preview_merged_roots(self.arguments)
                except (OSError, ValueError, SystemExit):
                    self.merged_roots = None
        except SystemExit as exc:
            code = int(exc.code or 0)
        except Exception as exc:
            code, _ = 1, err.write(f"error: {exc}\n")
        self.completed.emit(code, out.getvalue(), err.getvalue())


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.command_thread: CommandThread | None = None
        self._domain_doc = None
        self.setWindowTitle("BookmarkClearup")
        self.resize(1220, 780)
        self.setMinimumSize(1020, 680)
        self.setStyleSheet(_build_stylesheet())
        self._build()
        self.refresh_detected_browsers()
        self._input_changed()
        self._output_changed()
        self._status("就绪 · 默认安全预览")

    def _icon_btn(self, icon_name: str, text: str, tip: str, cb, *, primary: bool = False) -> QPushButton:
        color = "#FFFFFF" if primary else "#52525B"
        b = QPushButton(text, objectName="primary" if primary else "")
        b.setIcon(_svg_icon(icon_name, 15, color))
        b.setIconSize(QSize(15, 15))
        b.setToolTip(tip)
        b.clicked.connect(cb)
        return b

    def _tool(self, icon_name: str, tip: str, cb, text: str = "") -> QToolButton:
        b = QToolButton(text=text, toolTip=tip)
        b.setIcon(_svg_icon(icon_name, 14, "#52525B"))
        b.setIconSize(QSize(14, 14))
        if text:
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.clicked.connect(cb)
        return b

    def _field(self, text: str, widget: QWidget) -> QWidget:
        box = QWidget()
        _pack(QVBoxLayout, [QLabel(text, objectName="field"), widget], box, margins=(0, 0, 0, 0), spacing=4)
        return box

    def _build(self) -> None:
        root = QWidget(objectName="root")
        sidebar = QFrame(objectName="sidebar")
        sidebar.setFixedWidth(224)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(_svg_pixmap("logo", 26))
        brand = _pack(QHBoxLayout, [logo_lbl, QLabel("BookmarkClearup", objectName="brandTitle"), None, QLabel("0.1", objectName="brandVersion")], spacing=8)

        self._nav_buttons: list[QPushButton] = []
        nav_items = (("merge", "合并书签"), ("globe", "同域名对比"), ("archive", "备份管理"))
        nav_widgets = []
        for idx, (icon_name, label) in enumerate(nav_items):
            btn = QPushButton(f"  {label}", objectName="navItem")
            btn.setIcon(_svg_icon(icon_name, 16, "#18181B" if idx == 0 else "#71717A"))
            btn.setIconSize(QSize(16, 16))
            btn.setProperty("iconName", icon_name)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            self._nav_buttons.append(btn)
            nav_widgets.append(btn)

        # Sidebar detected-browsers card
        self.sidebar_browsers_card = QFrame(objectName="sidebarCard")
        self.sidebar_browsers_label = QLabel("正在检测本机浏览器…", objectName="muted", wordWrap=True)
        _pack(QVBoxLayout, [
            QLabel("本机已识别", objectName="kicker"),
            self.sidebar_browsers_label,
        ], self.sidebar_browsers_card, margins=(12, 10, 12, 10), spacing=4)

        self.status_text = QLabel(objectName="muted", wordWrap=True)

        _pack(QVBoxLayout, [
            brand,
            QLabel("工作区", objectName="navSection"),
            *nav_widgets,
            None,
            self.sidebar_browsers_card,
            QLabel("● 安全模式 · 默认仅预览", objectName="safePill"),
            self.status_text,
        ], sidebar, margins=(14, 18, 14, 16), spacing=6)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._merge_tab())
        self.pages.addWidget(self._domain_tab())
        self.pages.addWidget(self._backup_tab())
        self.tabs = self.pages  # compatibility alias

        _pack(QHBoxLayout, [sidebar, (self.pages, 1)], root, margins=(0, 0, 0, 0), spacing=0)
        self.setCentralWidget(root)
        self._switch_page(0)

    def _switch_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            active = i == index
            btn.setProperty("active", "true" if active else "false")
            btn.setIcon(_svg_icon(btn.property("iconName"), 16, "#09090B" if active else "#71717A"))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _merge_tab(self) -> QWidget:
        page = QWidget()
        self.detect_fill_btn = self._icon_btn("radar", "自动识别本机浏览器", "扫描本机 Chrome / Edge / Safari 书签并自动填入", self.auto_fill_detected_browsers)
        header = _pack(QHBoxLayout, [
            _pack(QVBoxLayout, [QLabel("合并书签", objectName="pageTitle"), QLabel("安全合并 Chrome、Edge、Safari 与导出的书签文件，自动去重并保留目录结构", objectName="pageSub")], spacing=2),
            None,
            self.detect_fill_btn,
        ])

        # Unified Linear-style horizontal metric strip
        metric_bar = QFrame(objectName="metricBar")
        metric_bar.setFixedHeight(74)
        self.stat_values = {}
        metric_items = []
        for idx, (k, label, accent) in enumerate((("base", "基准书签", False), ("sources", "来源书签", False), ("added", "预计新增", True), ("result", "合并后总计", False))):
            if idx:
                metric_items.append(QFrame(objectName="vdivider"))
            val = QLabel("—", objectName="statValueAccent" if accent else "statValue")
            self.stat_values[k] = val
            metric_items.append((_pack(QVBoxLayout, [QLabel(label, objectName="statName"), val], margins=(18, 10, 18, 10), spacing=2), 1))
        _pack(QHBoxLayout, metric_items, metric_bar, margins=(0, 6, 0, 6), spacing=0)

        # Left column: Segmented source switcher + grouped settings + Obsidian CTA
        left_col = QWidget()
        left_col.setFixedWidth(410)
        seg = QFrame(objectName="segmented")
        self.file_radio = QRadioButton("本地文件", objectName="segBtn", checked=True)
        self.profile_radio = QRadioButton("浏览器配置", objectName="segBtn")
        grp = QButtonGroup(self)
        for b in (self.file_radio, self.profile_radio):
            grp.addButton(b)
        _pack(QHBoxLayout, [(self.file_radio, 1), (self.profile_radio, 1)], seg, margins=(3, 3, 3, 3), spacing=4)

        self.input_stack = QStackedWidget()
        self.input_stack.addWidget(self._file_inputs())
        self.input_stack.addWidget(self._profile_inputs())

        # Grouped settings card (Apple Settings style)
        settings_card = QFrame(objectName="groupBox")
        self.strategy_combo = _combo((("精确 URL 去重", "exact-url"), ("归一化 URL 去重", "normalized-url")))
        self.cross_folder_check = QCheckBox("跨目录去重")
        self.group_domain_check = QCheckBox("按域名归类 ≥")
        self.group_domain_spin = QSpinBox(minimum=2, maximum=99, value=2, enabled=False)
        self.group_domain_spin.setFixedWidth(58)
        self.group_domain_check.toggled.connect(self.group_domain_spin.setEnabled)

        self.output_combo = _combo((("仅预览（不写入）", "preview"), ("保存单一结果", "single"), ("生成独立结果", "directory"), ("覆盖基准文件", "inplace")))
        self.format_combo = _combo((("自动识别", None), ("JSON", "json"), ("HTML", "html")))
        self.destination_edit = QLineEdit(placeholderText="选择保存文件或目录")
        self.destination_label, self.destination_box = QLabel("输出位置", objectName="field"), QWidget()
        _pack(QVBoxLayout, [
            self.destination_label,
            _pack(QHBoxLayout, [(self.destination_edit, 1), self._tool("folder", "选择输出位置", self._browse_output)], spacing=6),
        ], self.destination_box, margins=(0, 0, 0, 0), spacing=4)
        self.warning = QLabel("覆盖前会自动生成时间命名备份，并需要再次确认。", objectName="warning", wordWrap=True)

        _pack(QVBoxLayout, [
            self._field("去重策略", self.strategy_combo),
            _pack(QHBoxLayout, [self.cross_folder_check, self.group_domain_check, self.group_domain_spin, None], spacing=8),
            QFrame(objectName="hairline"),
            _pack(QHBoxLayout, [(self._field("操作方式", self.output_combo), 1), (self._field("输出格式", self.format_combo), 1)], spacing=10),
            self.destination_box,
            self.warning,
        ], settings_card, margins=(14, 12, 14, 12), spacing=9)

        self.run_button = self._icon_btn("play", "预览合并", "执行书签合并", self._run, primary=True)

        scroll = QScrollArea(objectName="cleanScroll", widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        scroll_inner = QWidget(objectName="cleanScrollContent")
        _pack(QVBoxLayout, [seg, self.input_stack, settings_card, None], scroll_inner, margins=(0, 0, 4, 4), spacing=12)
        scroll.setWidget(scroll_inner)
        _pack(QVBoxLayout, [(scroll, 1), self.run_button], left_col, margins=(0, 0, 0, 0), spacing=10)

        # Right column: Segmented Preview / Summary / Logs view
        right_col = QFrame(objectName="groupBox")
        sub_seg = QFrame(objectName="segmented")
        self._sub_btns = [
            QPushButton("书签预览", objectName="subTab"),
            QPushButton("操作摘要", objectName="subTab"),
            QPushButton("运行记录", objectName="subTab"),
        ]
        _pack(QHBoxLayout, self._sub_btns, sub_seg, margins=(2, 2, 2, 2), spacing=2)
        self._sub_stack = QStackedWidget()
        self._merged_roots: dict[str, BookmarkFolder] | None = None
        self._sub_stack.addWidget(self._build_preview_panel())
        self.summary = QTreeWidget(rootIsDecorated=False, alternatingRowColors=True)
        self.summary.setHeaderLabels(["配置项", "当前值"])
        self.log = QPlainTextEdit(readOnly=True, placeholderText="点击左下角按钮后，运行统计与日志将在此展示")
        self._sub_stack.addWidget(self.summary)
        self._sub_stack.addWidget(self.log)
        for idx, b in enumerate(self._sub_btns):
            b.clicked.connect(lambda _=False, i=idx: self._switch_subtab(i))
        self._switch_subtab(1)
        _pack(QVBoxLayout, [
            _pack(QHBoxLayout, [sub_seg, None]),
            (self._sub_stack, 1),
        ], right_col, margins=(14, 12, 14, 14), spacing=10)

        _pack(QVBoxLayout, [
            header,
            QFrame(objectName="hairline"),
            metric_bar,
            (_pack(QHBoxLayout, [left_col, (right_col, 1)], spacing=18), 1),
        ], page, margins=(32, 24, 32, 24), spacing=16)

        self.file_radio.toggled.connect(self._input_changed)
        self.output_combo.currentIndexChanged.connect(self._output_changed)
        for sig in (self.format_combo.currentIndexChanged, self.strategy_combo.currentIndexChanged, self.base_edit.textChanged, self.destination_edit.textChanged):
            sig.connect(self._summary)
        return page

    def _switch_subtab(self, idx: int) -> None:
        self._sub_stack.setCurrentIndex(idx)
        for i, b in enumerate(self._sub_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def _build_preview_panel(self) -> QWidget:
        panel = QWidget()
        mode_seg = QFrame(objectName="segmented")
        self.preview_tree_btn = QPushButton("树形", objectName="subTab")
        self.preview_tree_btn.setIcon(_svg_icon("tree", 13, "#09090B"))
        self.preview_flat_btn = QPushButton("平铺", objectName="subTab")
        self.preview_flat_btn.setIcon(_svg_icon("list", 13, "#71717A"))
        _pack(QHBoxLayout, [self.preview_tree_btn, self.preview_flat_btn], mode_seg, margins=(2, 2, 2, 2), spacing=2)
        self.preview_filter_edit = QLineEdit(placeholderText="按名称、链接或目录筛选…")
        self.preview_filter_edit.textChanged.connect(self._render_merge_preview)
        self.preview_count_label = QLabel("点击「预览合并」后在此查看结果", objectName="muted")

        self.preview_stack = QStackedWidget()
        self.preview_tree = QTreeWidget(alternatingRowColors=True)
        self.preview_tree.setHeaderLabels(["名称 / 目录", "链接 (URL)", "所在目录"])
        self.preview_flat = QTreeWidget(rootIsDecorated=False, alternatingRowColors=True)
        self.preview_flat.setSortingEnabled(True)
        self.preview_flat.setHeaderLabels(["名称", "链接 (URL)", "所在目录"])
        self.preview_stack.addWidget(self.preview_tree)
        self.preview_stack.addWidget(self.preview_flat)

        self.preview_tree_btn.clicked.connect(lambda: self.set_preview_mode("tree"))
        self.preview_flat_btn.clicked.connect(lambda: self.set_preview_mode("flat"))
        self.set_preview_mode("tree")

        _pack(QVBoxLayout, [
            _pack(QHBoxLayout, [mode_seg, (self.preview_filter_edit, 1), self.preview_count_label], spacing=8),
            (self.preview_stack, 1),
        ], panel, margins=(0, 0, 0, 0), spacing=8)
        return panel

    def set_preview_mode(self, mode: str) -> None:
        is_tree = mode == "tree"
        self.preview_stack.setCurrentIndex(0 if is_tree else 1)
        for btn, active, icon_name in ((self.preview_tree_btn, is_tree, "tree"), (self.preview_flat_btn, not is_tree, "list")):
            btn.setProperty("active", "true" if active else "false")
            btn.setIcon(_svg_icon(icon_name, 13, "#09090B" if active else "#71717A"))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def populate_merge_preview(self, roots: dict[str, BookmarkFolder]) -> None:
        """Store merged roots and render both tree and flat bookmark previews."""
        self._merged_roots = roots
        self._render_merge_preview()
        self._switch_subtab(0)

    def _render_merge_preview(self) -> None:
        self.preview_tree.clear()
        self.preview_flat.clear()
        if not self._merged_roots:
            return
        kw = self.preview_filter_edit.text().strip().lower()
        folder_icon, link_icon = _svg_icon("folder", 13, "#71717A"), _svg_icon("link", 13, "#2563EB")
        multi = len(self._merged_roots) > 1
        shown = 0

        def _folder_str(rname: str, parts: tuple[str, ...]) -> str:
            prefix = f"{rname}/" if multi else "/"
            return prefix + "/".join(parts) if parts else (rname if multi else "/")

        def _build_tree(folder: BookmarkFolder, parent_item, rname: str, parts: tuple[str, ...]) -> int:
            nonlocal shown
            matched = 0
            for c in folder.children:
                if isinstance(c, BookmarkFolder):
                    sub_parts = parts + (c.name.strip(),)
                    f_item = QTreeWidgetItem([c.name, "", _folder_str(rname, sub_parts)])
                    f_item.setIcon(0, folder_icon)
                    sub_cnt = _build_tree(c, f_item, rname, sub_parts)
                    if not kw or sub_cnt > 0 or kw in c.name.lower():
                        f_item.setText(0, f"{c.name} ({sub_cnt})")
                        (parent_item.addChild if parent_item is not None else self.preview_tree.addTopLevelItem)(f_item)
                        f_item.setExpanded(True)
                        matched += sub_cnt
                else:
                    loc = _folder_str(rname, parts)
                    if kw and kw not in c.name.lower() and kw not in c.url.lower() and kw not in loc.lower():
                        continue
                    p_item = QTreeWidgetItem([c.name, c.url, loc])
                    p_item.setIcon(0, link_icon)
                    p_item.setToolTip(1, c.url)
                    (parent_item.addChild if parent_item is not None else self.preview_tree.addTopLevelItem)(p_item)
                    flat_it = QTreeWidgetItem(self.preview_flat, [c.name, c.url, loc])
                    flat_it.setIcon(0, link_icon)
                    flat_it.setToolTip(1, c.url)
                    matched += 1
                    shown += 1
            return matched

        self.preview_flat.setSortingEnabled(False)
        for rname, root in self._merged_roots.items():
            if multi:
                top = QTreeWidgetItem([rname, "", rname])
                top.setIcon(0, folder_icon)
                cnt = _build_tree(root, top, rname, ())
                if not kw or cnt > 0:
                    top.setText(0, f"{rname} ({cnt})")
                    self.preview_tree.addTopLevelItem(top)
                    top.setExpanded(True)
            else:
                _build_tree(root, None, rname, ())
        self.preview_flat.setSortingEnabled(True)
        for tw in (self.preview_tree, self.preview_flat):
            tw.setColumnWidth(0, 170)
            tw.setColumnWidth(1, 200)
        total = sum(sum(1 for _ in visit(r)) for r in self._merged_roots.values())
        self.preview_count_label.setText(f"显示 {shown} / {total} 条" if kw else f"共 {total} 条书签")

    def _file_inputs(self) -> QWidget:
        box = QFrame(objectName="groupBox")
        self.base_edit = QLineEdit(placeholderText="选择 Bookmarks、JSON、HTML 或 Plist")
        self.source_list = QListWidget(minimumHeight=76, maximumHeight=116, alternatingRowColors=True)
        _pack(QVBoxLayout, [
            QLabel("基准书签", objectName="field"),
            _pack(QHBoxLayout, [(self.base_edit, 1), self._tool("folder", "选择基准文件", lambda: (p := QFileDialog.getOpenFileName(self, "选择基准书签", "", "书签文件 (Bookmarks *.json *.html *.htm *.plist);;所有文件 (*)")[0]) and self.base_edit.setText(p))], spacing=6),
            _pack(QHBoxLayout, [
                QLabel("来源书签", objectName="field"), None,
                self._tool("plus", "添加来源文件", lambda: [self.add_source_path(p) for p in QFileDialog.getOpenFileNames(self, "添加来源书签", "", "书签文件 (Bookmarks *.json *.html *.htm *.plist);;所有文件 (*)")[0]], "添加"),
                self._tool("trash", "移除选中来源", self._remove_sources),
            ], spacing=6),
            self.source_list,
        ], box, margins=(14, 12, 14, 12), spacing=7)
        return box

    def _profile_inputs(self) -> QWidget:
        box, browsers = QFrame(objectName="groupBox"), (("Chrome", "chrome"), ("Edge", "edge"), ("Safari", "safari"))
        grid = QGridLayout(box)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)
        self.base_browser, self.source_browser = _combo(browsers, 0), _combo(browsers, 1)
        self.base_profile, self.source_profile = QComboBox(), QComboBox()
        for r, c, w in ((0, 0, QLabel("基准浏览器", objectName="field")), (0, 1, QLabel("基准 Profile", objectName="field")), (1, 0, self.base_browser), (1, 1, self.base_profile), (2, 0, QLabel("来源浏览器", objectName="field")), (2, 1, QLabel("来源 Profile", objectName="field")), (3, 0, self.source_browser), (3, 1, self.source_profile)):
            grid.addWidget(w, r, c)
        refresh = self._icon_btn("refresh", "刷新本机 Profile", "重新扫描本机浏览器 Profile", self.refresh_profiles)
        grid.addWidget(refresh, 4, 0, 1, 2)
        self.base_browser.currentIndexChanged.connect(self.refresh_profiles)
        self.source_browser.currentIndexChanged.connect(self.refresh_profiles)
        return box

    def _domain_tab(self) -> QWidget:
        page = QWidget()
        scan_btn = self._icon_btn("search", "扫描同域名", "扫描同域名不同后缀书签", self.scan_same_domains, primary=True)
        header = _pack(QHBoxLayout, [
            _pack(QVBoxLayout, [QLabel("同域名对比", objectName="pageTitle"), QLabel("列出相同域名但路径或端口不同的书签，由你自主决定保留、合并或归类", objectName="pageSub")], spacing=2),
            None,
            scan_btn,
        ])

        toolbar = QFrame(objectName="groupBox")
        self.domain_source_combo = QComboBox()
        self.domain_source_combo.currentIndexChanged.connect(self._domain_source_changed)
        self.domain_file_edit = QLineEdit(placeholderText="或手动选择书签文件（Bookmarks / .json / .html / .plist）")
        newest_btn = QPushButton("仅保留每组最新")
        newest_btn.clicked.connect(self.keep_newest_per_domain)
        all_btn = QPushButton("全部保留")
        all_btn.clicked.connect(self.keep_all_domains)
        _pack(QVBoxLayout, [
            _pack(QHBoxLayout, [
                QLabel("本机浏览器", objectName="field"), (self.domain_source_combo, 1),
                self._tool("refresh", "重新检测本机浏览器", self.refresh_detected_browsers),
                newest_btn, all_btn,
            ], spacing=8),
            _pack(QHBoxLayout, [
                (self.domain_file_edit, 1),
                self._tool("folder", "手动选择书签文件", lambda: (p := QFileDialog.getOpenFileName(self, "选择书签文件", "", "书签文件 (Bookmarks *.json *.html *.htm *.plist);;所有文件 (*)")[0]) and self._set_manual_domain_file(p), "浏览"),
            ], spacing=8),
        ], toolbar, margins=(14, 12, 14, 12), spacing=8)

        self.domain_tree = QTreeWidget(alternatingRowColors=True)
        self.domain_tree.setHeaderLabels(["域名 / 书签（勾选=保留）", "路径后缀", "所在目录", "完整 URL", "归入域名目录"])
        self.domain_summary_label = QLabel("勾选要保留的书签，取消勾选即合并移除；顶层第 5 列可选择是否归入域名文件夹", objectName="muted")
        self.domain_export_btn = self._icon_btn("download", "导出整理结果", "安全导出为新文件", self.export_domain_decisions, primary=True)
        self.domain_export_btn.setEnabled(False)

        _pack(QVBoxLayout, [
            header,
            QFrame(objectName="hairline"),
            toolbar,
            (self.domain_tree, 1),
            _pack(QHBoxLayout, [self.domain_summary_label, None, self.domain_export_btn]),
        ], page, margins=(32, 24, 32, 24), spacing=14)
        return page

    def _set_manual_domain_file(self, path: str) -> None:
        self.domain_source_combo.setCurrentIndex(0)
        self.domain_file_edit.setText(path)

    def _domain_source_changed(self) -> None:
        if hasattr(self, "domain_file_edit") and (detected := self.domain_source_combo.currentData()):
            self.domain_file_edit.setText(str(detected))

    def refresh_detected_browsers(self) -> list:
        """Scan installed Chrome, Edge, and Safari bookmark files on this machine."""
        sources = discover_browser_sources()
        if hasattr(self, "sidebar_browsers_label"):
            if sources:
                lines = [f"<span style='color:#10B981'>●</span> {s.label}" for s in sources]
                self.sidebar_browsers_label.setText("<br>".join(lines))
            else:
                self.sidebar_browsers_label.setText("未检测到本地浏览器")
        if hasattr(self, "domain_source_combo"):
            self.domain_source_combo.blockSignals(True)
            self.domain_source_combo.clear()
            self.domain_source_combo.addItem("手动指定文件 / 基准书签", None)
            for src in sources:
                self.domain_source_combo.addItem(f"{src.label} ({src.path.name})", str(src.path))
            if sources:
                self.domain_source_combo.setCurrentIndex(1)
                self.domain_file_edit.setText(str(sources[0].path))
            self.domain_source_combo.blockSignals(False)
        return sources

    def auto_fill_detected_browsers(self) -> None:
        """Auto-detect installed Chrome/Edge/Safari bookmarks and fill base + sources."""
        sources = self.refresh_detected_browsers()
        if not sources:
            return self._status("未检测到本机 Chrome / Edge / Safari 书签文件", True)
        self.file_radio.setChecked(True)
        self.base_edit.setText(str(sources[0].path))
        self.source_list.clear()
        for src in sources[1:]:
            self.add_source_path(src.path)
        self._summary()
        self._status(f"已自动识别 {len(sources)} 个本机浏览器书签")

    def scan_same_domains(self) -> None:
        raw = self.domain_file_edit.text().strip() or (self.domain_source_combo.currentData() or "") or self.base_edit.text().strip()
        if not raw or not Path(raw).is_file():
            return self._status("请选择有效的书签文件", True)
        try:
            self._domain_doc = _load_input(raw)
        except (OSError, ValueError) as exc:
            return self._status(str(exc), True)
        self.domain_tree.clear()
        total_groups, total_items = 0, 0
        for rname, root in self._domain_doc.roots.items():
            for grp in find_same_domain_groups(root):
                total_groups += 1
                total_items += len(grp.entries)
                parent_it = QTreeWidgetItem(self.domain_tree, [f"{grp.domain}  ({len(grp.entries)} 条)", "", rname, "", "归入目录"])
                parent_it.setFlags(parent_it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                parent_it.setCheckState(4, Qt.CheckState.Unchecked)
                parent_it.setData(0, Qt.ItemDataRole.UserRole, (rname, grp.domain))
                for e in grp.entries:
                    child = QTreeWidgetItem(parent_it, [e.name, e.suffix, e.folder, e.url, ""])
                    child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0, Qt.CheckState.Checked)
                    child.setData(0, Qt.ItemDataRole.UserRole, (rname, e.id, e.date_last_used, e.date_added))
                parent_it.setExpanded(True)
        for col in range(4):
            self.domain_tree.resizeColumnToContents(col)
        self.domain_summary_label.setText(f"发现 {total_groups} 个同域名不同后缀分组，共 {total_items} 条书签")
        self.domain_export_btn.setEnabled(total_groups > 0)
        self._status("同域名扫描完成")

    def keep_newest_per_domain(self) -> None:
        def _ts(item: QTreeWidgetItem) -> tuple[int, int]:
            _, _, lu, da = item.data(0, Qt.ItemDataRole.UserRole)
            return (int(lu) if str(lu).isdigit() else 0, int(da) if str(da).isdigit() else 0)
        for i in range(self.domain_tree.topLevelItemCount()):
            grp = self.domain_tree.topLevelItem(i)
            children = [grp.child(j) for j in range(grp.childCount())]
            if not children:
                continue
            best = max(children, key=_ts)
            for c in children:
                c.setCheckState(0, Qt.CheckState.Checked if c is best else Qt.CheckState.Unchecked)

    def keep_all_domains(self) -> None:
        for i in range(self.domain_tree.topLevelItemCount()):
            grp = self.domain_tree.topLevelItem(i)
            for j in range(grp.childCount()):
                grp.child(j).setCheckState(0, Qt.CheckState.Checked)

    def collect_domain_decisions(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        remove_by_root: dict[str, set[str]] = {}
        group_by_root: dict[str, set[str]] = {}
        for i in range(self.domain_tree.topLevelItemCount()):
            grp = self.domain_tree.topLevelItem(i)
            rname, domain = grp.data(0, Qt.ItemDataRole.UserRole)
            if grp.checkState(4) == Qt.CheckState.Checked:
                group_by_root.setdefault(rname, set()).add(domain)
            for j in range(grp.childCount()):
                c = grp.child(j)
                if c.checkState(0) == Qt.CheckState.Unchecked:
                    _, pid, _, _ = c.data(0, Qt.ItemDataRole.UserRole)
                    remove_by_root.setdefault(rname, set()).add(pid)
        return remove_by_root, group_by_root

    def export_domain_decisions(self, destination: str | Path | None = None) -> Path | None:
        if self._domain_doc is None:
            return None
        if destination is None:
            destination = QFileDialog.getSaveFileName(self, "导出同域名整理结果", "", "JSON (*.json);;HTML (*.html *.htm);;Safari Plist (*.plist)")[0]
            if not destination:
                return None
        target = Path(destination)
        remove_by_root, group_by_root = self.collect_domain_decisions()
        updated = {
            rname: apply_domain_selections(root, remove_ids=remove_by_root.get(rname), group_domains=group_by_root.get(rname))
            for rname, root in self._domain_doc.roots.items()
        }
        fmt = _path_format(target) or self._domain_doc.format
        try:
            if fmt == "html":
                write_html_file(target, updated["bookmark_bar"], output=True)
            elif fmt == "plist":
                write_safari_file(target, build_safari_plist(self._domain_doc.shell if self._domain_doc.format == "plist" else None, updated), output=True)
            else:
                doc = output_documents([(self._domain_doc.shell, self._domain_doc.roots)], updated)[0] if (self._domain_doc.shell is not None and self._domain_doc.format == "json") else {"version": "1", "roots": {"bookmark_bar": updated["bookmark_bar"].dumps_json()}}
                write_bookmark_file(target, doc, output=True)
        except (OSError, ValueError, FileExistsError) as exc:
            self._status(str(exc), True)
            return None
        self._status(f"已导出整理结果：{target.name}")
        return target

    def _backup_tab(self) -> QWidget:
        page = QWidget()
        scan = self._icon_btn("search", "扫描备份", "扫描目录中的备份文件", self.scan_backups, primary=True)
        header = _pack(QHBoxLayout, [
            _pack(QVBoxLayout, [QLabel("备份管理", objectName="pageTitle"), QLabel("按时间范围筛选并安全清理自动生成的 *_bookmark_backup.bak 文件", objectName="pageSub")], spacing=2),
            None,
            scan,
        ])
        bar = QFrame(objectName="groupBox")
        self.backup_dir = QLineEdit(placeholderText="选择包含 *_bookmark_backup.bak 的目录")
        self.start_check, self.end_check = QCheckBox("起始时间"), QCheckBox("结束时间")
        self.start_time, self.end_time = QDateTimeEdit(QDateTime.currentDateTime().addMonths(-1)), QDateTimeEdit(QDateTime.currentDateTime())
        for chk, dt in ((self.start_check, self.start_time), (self.end_check, self.end_time)):
            dt.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            dt.setCalendarPopup(True)
            dt.setEnabled(False)
            chk.toggled.connect(dt.setEnabled)
        _pack(QVBoxLayout, [
            _pack(QHBoxLayout, [(self.backup_dir, 1), self._tool("folder", "选择备份目录", lambda: (p := QFileDialog.getExistingDirectory(self, "选择备份目录")) and self.backup_dir.setText(p), "选择目录")], spacing=8),
            _pack(QHBoxLayout, [self.start_check, self.start_time, self.end_check, self.end_time, None], spacing=10),
        ], bar, margins=(14, 12, 14, 12), spacing=8)

        self.backup_list = QListWidget(selectionMode=QListWidget.SelectionMode.NoSelection, alternatingRowColors=True)
        self.backup_count = QLabel("尚未扫描", objectName="muted")
        self.clean_button = QPushButton("清理列表中的备份", objectName="danger", enabled=False)
        self.clean_button.setIcon(_svg_icon("trash", 14, "#E11D48"))
        self.clean_button.clicked.connect(self.clean_scanned_backups)
        _pack(QVBoxLayout, [
            header,
            QFrame(objectName="hairline"),
            bar,
            (self.backup_list, 1),
            _pack(QHBoxLayout, [self.backup_count, None, self.clean_button]),
        ], page, margins=(32, 24, 32, 24), spacing=14)
        return page

    def add_source_path(self, path: str | Path) -> None:
        v = str(Path(path))
        if v not in {self.source_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.source_list.count())}:
            it = QListWidgetItem(Path(v).name or v)
            it.setData(Qt.ItemDataRole.UserRole, v)
            it.setToolTip(v)
            self.source_list.addItem(it)
        self._summary()

    def _remove_sources(self) -> None:
        for it in self.source_list.selectedItems():
            self.source_list.takeItem(self.source_list.row(it))
        self._summary()

    def _browse_output(self) -> None:
        if p := (QFileDialog.getSaveFileName(self, "保存结果", "", "JSON (*.json);;HTML (*.html *.htm);;Safari Plist (*.plist)")[0] if self.output_combo.currentData() == "single" else QFileDialog.getExistingDirectory(self, "选择输出目录")):
            self.destination_edit.setText(p)

    def _input_changed(self) -> None:
        self.input_stack.setCurrentIndex(0 if self.file_radio.isChecked() else 1)
        if self.profile_radio.isChecked():
            self.refresh_profiles()
        self._summary()

    def _output_changed(self) -> None:
        m = self.output_combo.currentData()
        self.destination_box.setVisible(m in {"single", "directory"})
        self.warning.setVisible(m == "inplace")
        self.run_button.setText({"preview": "预览合并", "single": "生成结果", "directory": "生成独立结果", "inplace": "确认并覆盖"}[m])
        self.destination_label.setText("输出文件" if m == "single" else "输出目录")
        self._summary()

    def refresh_profiles(self) -> None:
        for br, pr in ((self.base_browser, self.base_profile), (self.source_browser, self.source_profile)):
            pr.clear()
            try:
                for name in discover_profiles(br.currentData()):
                    pr.addItem(name, name)
            except (OSError, ValueError) as exc:
                pr.addItem("未找到 Profile", None)
                pr.setToolTip(str(exc))
        self._summary()

    def build_arguments(self) -> list[str]:
        args: list[str] = []
        if self.file_radio.isChecked():
            base = Path(self.base_edit.text().strip())
            if not base.is_file():
                raise ValueError("请选择有效的基准书签文件")
            sources = [Path(self.source_list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.source_list.count())]
            if not sources:
                raise ValueError("请至少添加一个来源书签文件")
            if missing := next((p for p in sources if not p.is_file()), None):
                raise ValueError(f"来源文件不存在：{missing}")
            args.extend(["--base", str(base), "--source", *(str(p) for p in sources)])
        else:
            bp, sp = self.base_profile.currentData(), self.source_profile.currentData()
            if not bp or not sp:
                raise ValueError("请选择有效的基准和来源 Profile")
            args.extend(["--base-browser", self.base_browser.currentData(), "--base-profile", bp, "--source-browser", self.source_browser.currentData(), "--source-profile", sp])
        if (strat := self.strategy_combo.currentData()) and strat != "exact-url":
            args.extend(["--strategy", strat])
        if self.cross_folder_check.isChecked():
            args.append("--cross-folder")
        if self.group_domain_check.isChecked():
            args.extend(["--group-by-domain", str(self.group_domain_spin.value())])
        if fmt := self.format_combo.currentData():
            args.extend(["--output-format", fmt])
        mode = self.output_combo.currentData()
        if mode in {"single", "directory"}:
            if not (dest := self.destination_edit.text().strip()):
                raise ValueError("请选择输出位置")
            args.extend(["--output" if mode == "single" else "--output-dir", dest])
        elif mode == "inplace":
            args.append("--in-place")
        return args

    def _run(self) -> None:
        try:
            args = self.build_arguments()
        except ValueError as exc:
            self._status(str(exc), True)
            return QMessageBox.warning(self, "输入不完整", str(exc))
        if self.output_combo.currentData() == "inplace":
            if QMessageBox.question(self, "确认覆盖", "将覆盖基准书签并生成备份。是否继续？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return self._status("已取消覆盖")
            args.append("--yes")
        self._summary()
        self.log.clear()
        self.log.appendPlainText("$ bookmarkclearup " + " ".join(args))
        self.run_button.setEnabled(False)
        self._status("正在处理…")
        self.command_thread = CommandThread(args, self)
        self.command_thread.completed.connect(self._completed)
        self.command_thread.start()

    def _completed(self, code: int, stdout: str, stderr: str) -> None:
        for text in (stdout.strip(), stderr.strip()):
            if text:
                self.log.appendPlainText(text)
        if m := _STATS.search(stdout):
            for k in self.stat_values:
                self.stat_values[k].setText(m.group(k))
        if code == 0 and self.command_thread is not None and self.command_thread.merged_roots:
            self.populate_merge_preview(self.command_thread.merged_roots)
        self._status("操作完成" if code == 0 else f"操作失败（退出码 {code}）", code != 0)
        self.run_button.setEnabled(True)
        self.command_thread = None

    def _summary(self) -> None:
        if not hasattr(self, "summary"):
            return
        self.summary.clear()
        is_f = self.file_radio.isChecked()
        rows = [("输入方式", "本地文件" if is_f else "浏览器配置"), ("基准", (self.base_edit.text().strip() or "未选择") if is_f else f"{self.base_browser.currentText()} / {self.base_profile.currentText()}"), ("来源", f"{self.source_list.count()} 个文件" if is_f else f"{self.source_browser.currentText()} / {self.source_profile.currentText()}"), ("去重策略", self.strategy_combo.currentText()), ("操作方式", self.output_combo.currentText()), ("输出格式", self.format_combo.currentText())]
        if self.output_combo.currentData() in {"single", "directory"}:
            rows.append(("目标位置", self.destination_edit.text().strip() or "未选择"))
        for k, v in rows:
            QTreeWidgetItem(self.summary, [k, v])
        self.summary.resizeColumnToContents(0)

    def _status(self, text: str, error: bool = False) -> None:
        self.status_text.setText(text)
        self.status_text.setStyleSheet(f"color:{'#E11D48' if error else '#71717A'};font-size:11px;font-weight:500")

    def _range(self) -> tuple[datetime | None, datetime | None]:
        return (self.start_time.dateTime().toPython() if self.start_check.isChecked() else None, self.end_time.dateTime().toPython() if self.end_check.isChecked() else None)

    def scan_backups(self) -> None:
        d = Path(self.backup_dir.text().strip())
        if not d.is_dir():
            return self._status("请选择有效的备份目录", True)
        try:
            backups = list_backups(d, *self._range())
        except (OSError, ValueError) as exc:
            return self._status(str(exc), True)
        self.backup_list.clear()
        for p in backups:
            it = QListWidgetItem(p.name)
            it.setData(Qt.ItemDataRole.UserRole, str(p))
            it.setToolTip(str(p))
            self.backup_list.addItem(it)
        self.backup_count.setText(f"找到 {len(backups)} 个备份")
        self.clean_button.setEnabled(bool(backups))
        self._status("备份扫描完成")

    def clean_scanned_backups(self) -> None:
        if not self.backup_list.count():
            return
        if QMessageBox.question(self, "确认清理", f"将删除 {self.backup_list.count()} 个备份。是否继续？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return self._status("已取消备份清理")
        try:
            s, e = self._range()
            clean_backups(Path(self.backup_dir.text().strip()), start=s, end=e, dry_run=False, confirm=True)
        except (OSError, ValueError) as exc:
            return self._status(str(exc), True)
        self.scan_backups()
        self._status("备份清理完成")


def main() -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("BookmarkClearup")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    w = MainWindow()
    w.show()
    return app.exec()
