"""Airy, low-density minimalist QSS theme and cached SVG icon helpers."""
from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_W = '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">%s</svg>'
_ICONS = {
    "logo": '<svg viewBox="0 0 24 24" fill="none"><rect width="24" height="24" rx="6" fill="#18181B"/><path d="M7.5 6.5h9a1 1 0 0 1 1 1v10l-5.5-3.2L6.5 17.5v-10a1 1 0 0 1 1-1Z" stroke="#FFFFFF" stroke-width="1.8" stroke-linejoin="round"/></svg>',
    **{k: _W % v for k, v in {
        "merge": '<path d="M12 3 3 7.5 12 12l9-4.5L12 3Z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/>',
        "globe": '<circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8"/><path d="M12 3a13.5 13.5 0 0 1 0 18 13.5 13.5 0 0 1 0-18Z"/>',
        "archive": '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/>',
        "radar": '<path d="M12 2a10 10 0 1 0 10 10"/><path d="M12 6a6 6 0 1 0 6 6"/><circle cx="12" cy="12" r="2"/><path d="m13.4 10.6 6.2-6.2"/>',
        "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>',
        "plus": '<path d="M12 5v14M5 12h14"/>', "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
        "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3"/>',
        "refresh": '<path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/>', "play": '<polygon points="6 4 20 12 6 20 6 4" fill="{c}"/>',
        "download": '<path d="M12 3v12m0 0-4-4m4 4 4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
        "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
        "tree": '<path d="M6 3v12a3 3 0 0 0 3 3h9"/><path d="M6 9h12"/><circle cx="18" cy="9" r="2"/><circle cx="18" cy="18" r="2"/>',
        "link": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
        "sparkles": '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3L12 3Z"/><path d="M5 3v4M3 5h4M19 17v4M17 19h4"/>',
        "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z"/><path d="M17 21v-8H7v8M7 3v5h8"/>',
        "sliders": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4"/>',
        "chevron-right": '<path d="m9 6 6 6-6 6"/>', "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    }.items()},
}

@lru_cache(maxsize=128)
def svg_pixmap(name: str, size: int = 16, color: str = "#52525B") -> QPixmap:
    pm = QPixmap(size * 2, size * 2); pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm); QSvgRenderer(QByteArray(_ICONS[name].replace("{c}", color).encode("utf-8"))).render(p); p.end()
    pm.setDevicePixelRatio(2.0); return pm

@lru_cache(maxsize=128)
def svg_icon(name: str, size: int = 16, color: str = "#52525B") -> QIcon: return QIcon(svg_pixmap(name, size, color))

@lru_cache(maxsize=1)
def _qss_assets() -> tuple[str, str]:
    d = Path(tempfile.gettempdir()) / "bookmarkclearup_ui_assets"; d.mkdir(exist_ok=True)
    pairs = (
        (d / "chevron.svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none"><path d="m4.5 6.5 3.5 3.5 3.5-3.5" stroke="#71717A" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'),
        (d / "check.svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none"><path d="m3.5 8.2 3 3 6-6.2" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'),
    )
    for path, content in pairs:
        if not path.exists(): path.write_text(content, encoding="utf-8")
    return pairs[0][0].as_posix(), pairs[1][0].as_posix()

@lru_cache(maxsize=1)
def build_stylesheet() -> str:
    chev, chk = _qss_assets()
    return f"""
* {{ outline: none; }}
QMainWindow, QWidget#root {{ background: #FFFFFF; color: #18181B; }}
QWidget {{ font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif; font-size: 13px; color: #18181B; }}

/* Sidebar */
QFrame#sidebar {{ background: #F7F7F9; border-right: 1px solid #ECECF0; }}
QFrame#sidebarCard {{ background: #FFFFFF; border: 1px solid #ECECF0; border-radius: 12px; }}

/* Cards & Dividers */
QFrame#groupBox {{ background: #FAFAFC; border: 1px solid #EFEFF4; border-radius: 14px; }}
QFrame#surfacePanel {{ background: #FFFFFF; border: 1px solid #ECECF0; border-radius: 14px; }}
QFrame#metricBar {{ background: #FAFAFC; border: 1px solid #EFEFF4; border-radius: 12px; }}
QFrame#segmented {{ background: #F2F2F5; border-radius: 10px; padding: 3px; }}
QFrame#hairline {{ background: #F0F0F4; max-height: 1px; min-height: 1px; border: 0; }}
QFrame#vdivider {{ background: #ECECF0; max-width: 1px; min-width: 1px; border: 0; }}
QFrame#emptyBox {{ background: #FAFAFC; border: 1px dashed #E2E2E8; border-radius: 12px; }}

/* Typography */
QLabel#brandTitle {{ font-size: 14px; font-weight: 700; color: #09090B; }}
QLabel#brandTagline {{ font-size: 11px; color: #71717A; }}
QLabel#brandVersion {{ font-size: 10px; font-weight: 600; color: #71717A; background: #EAEAEF; border-radius: 4px; padding: 1px 6px; }}
QLabel#navSection {{ font-size: 11px; font-weight: 600; color: #A1A1AA; padding: 10px 10px 4px 10px; }}
QLabel#pageTitle {{ font-size: 22px; font-weight: 700; color: #09090B; }}
QLabel#pageSub {{ font-size: 13px; color: #71717A; }}
QLabel#muted {{ font-size: 12px; color: #71717A; }}
QLabel#kicker {{ font-size: 12px; font-weight: 700; color: #3F3F46; }}
QLabel#stepBadge {{ background: #18181B; color: #FFFFFF; border-radius: 9px; font-size: 11px; font-weight: 700; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }}
QLabel#field {{ font-size: 12px; font-weight: 600; color: #52525B; }}
QLabel#statName {{ font-size: 11px; font-weight: 500; color: #71717A; }}
QLabel#statValue, QLabel#statValueAccent {{ font-family: "Cascadia Mono", "Consolas", monospace; font-size: 18px; font-weight: 700; color: #09090B; }}
QLabel#statValueAccent {{ color: #2563EB; }}
QLabel#emptyTitle {{ font-size: 15px; font-weight: 600; color: #27272A; }}
QLabel#emptyDesc {{ font-size: 12px; color: #71717A; }}
QLabel#safePill {{ background: #EFEFF3; color: #52525B; border: 0; border-radius: 8px; padding: 6px 10px; font-size: 11px; font-weight: 600; }}
QLabel#warning {{ background: #FFFBEB; color: #92400E; border: 1px solid #FDE68A; border-radius: 10px; padding: 10px 12px; font-size: 12px; }}

/* Navigation */
QPushButton#navItem {{ text-align: left; padding: 10px 14px; border-radius: 10px; border: 1px solid transparent; background: transparent; color: #52525B; font-weight: 500; font-size: 13px; min-height: 22px; }}
QPushButton#navItem:hover {{ background: #ECECF1; color: #09090B; }}
QPushButton#navItem[active="true"] {{ background: #FFFFFF; border: 1px solid #E6E6EC; color: #09090B; font-weight: 600; }}

/* Segmented & Sub-tabs */
QRadioButton#segBtn, QPushButton#subTab {{ background: transparent; color: #71717A; border: 0; border-radius: 7px; padding: 6px 14px; font-weight: 500; font-size: 12px; min-height: 20px; }}
QRadioButton#segBtn::indicator {{ width: 0; height: 0; }}
QRadioButton#segBtn:hover, QPushButton#subTab:hover {{ color: #18181B; }}
QRadioButton#segBtn:checked, QPushButton#subTab[active="true"] {{ background: #FFFFFF; color: #09090B; font-weight: 600; }}
QPushButton#ghostTab {{ background: transparent; color: #71717A; border: 0; border-bottom: 2px solid transparent; border-radius: 0; padding: 6px 4px; font-size: 13px; font-weight: 500; min-height: 24px; }}
QPushButton#ghostTab:hover {{ color: #18181B; }}
QPushButton#ghostTab[active="true"] {{ color: #09090B; font-weight: 600; border-bottom: 2px solid #18181B; }}

/* Collapsible Toggle */
QPushButton#collapseBtn {{ text-align: left; background: transparent; border: 0; padding: 4px 2px; min-height: 26px; color: #3F3F46; font-weight: 600; font-size: 12px; }}
QPushButton#collapseBtn:hover {{ color: #09090B; background: transparent; }}

/* Inputs */
QLineEdit, QComboBox, QDateTimeEdit, QSpinBox {{ background: #FFFFFF; border: 1px solid #E4E4E9; border-radius: 9px; padding: 7px 11px; min-height: 20px; color: #09090B; }}
QLineEdit:hover, QComboBox:hover, QDateTimeEdit:hover, QSpinBox:hover {{ border-color: #D4D4DC; }}
QLineEdit:focus, QComboBox:focus, QDateTimeEdit:focus, QSpinBox:focus {{ border: 1.5px solid #2563EB; }}
QComboBox::drop-down, QDateTimeEdit::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: 0; background: transparent; }}
QComboBox::down-arrow, QDateTimeEdit::down-arrow {{ image: url({chev}); width: 14px; height: 14px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: 0; width: 16px; background: transparent; }}
QComboBox QAbstractItemView {{ background: #FFFFFF; border: 1px solid #E4E4E9; border-radius: 9px; padding: 4px; selection-background-color: #F4F4F6; selection-color: #09090B; }}
QPlainTextEdit {{ font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 12px; background: #FFFFFF; border: 1px solid #E4E4E9; border-radius: 10px; padding: 10px 12px; color: #27272A; }}
QPlainTextEdit#logView {{ font-family: "Cascadia Mono", "Consolas", monospace; background: #FAFAFC; border: 1px solid #EFEFF4; color: #3F3F46; }}

/* Lists & Trees */
QListWidget, QTreeWidget {{ background: #FFFFFF; border: 1px solid #EFEFF4; border-radius: 10px; padding: 4px; alternate-background-color: #FAFAFC; }}
QListWidget::item, QTreeWidget::item {{ padding: 8px 10px; border-radius: 6px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: #F4F4F7; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: #EFF6FF; color: #1D4ED8; }}
QHeaderView::section {{ background: #FAFAFC; color: #71717A; font-size: 11px; font-weight: 600; padding: 9px 10px; border: 0; border-bottom: 1px solid #EFEFF4; }}

/* Buttons */
QPushButton, QToolButton {{ border: 1px solid #E4E4E9; border-radius: 9px; background: #FFFFFF; color: #27272A; font-weight: 500; font-size: 12px; }}
QPushButton {{ min-height: 34px; padding: 4px 14px; }}
QToolButton {{ min-width: 32px; min-height: 32px; padding: 0 9px; color: #52525B; }}
QPushButton:hover, QToolButton:hover {{ background: #F4F4F6; border-color: #D4D4DC; color: #09090B; }}
QPushButton:disabled, QPushButton#danger:disabled {{ background: #FAFAFA; color: #A1A1AA; border-color: #EFEFF4; }}
QPushButton#primary {{ min-height: 42px; padding: 4px 18px; background: #18181B; color: #FFFFFF; border: 0; border-radius: 10px; font-weight: 600; font-size: 13px; }}
QPushButton#primary:hover {{ background: #27272A; }}
QPushButton#primary:pressed {{ background: #09090B; }}
QPushButton#primary:disabled {{ background: #A1A1AA; color: #F4F4F5; }}
QPushButton#danger {{ min-height: 36px; background: #FFF1F2; color: #E11D48; border: 1px solid #FECDD3; border-radius: 9px; font-weight: 600; }}
QPushButton#danger:hover {{ background: #E11D48; color: #FFFFFF; border-color: #E11D48; }}

/* Checkboxes & Scrollbars */
QCheckBox {{ spacing: 8px; color: #3F3F46; font-size: 12px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1.5px solid #D4D4DC; border-radius: 5px; background: #FFFFFF; }}
QCheckBox::indicator:hover {{ border-color: #2563EB; }}
QCheckBox::indicator:checked {{ border-color: #18181B; background: #18181B; image: url({chk}); }}
QScrollArea#cleanScroll, QWidget#cleanScrollContent {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 6px; margin: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: #D4D4DC; border-radius: 3px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: #A1A1AA; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
"""
