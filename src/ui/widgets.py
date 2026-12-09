"""Reusable layout builders and high-performance BookmarkPreviewWidget."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton,
    QScrollArea, QStackedWidget, QToolButton, QToolTip, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)
from src.entity import BookmarkFolder
from src.ui.theme import svg_icon


def pack(cls, items, parent=None, *, margins=None, spacing=None):
    lay = cls(parent) if parent is not None else cls()
    if margins is not None: lay.setContentsMargins(*margins)
    if spacing is not None: lay.setSpacing(spacing)
    for item in items:
        if item is None: lay.addStretch()
        elif isinstance(item, tuple): (lay.addLayout if isinstance(item[0], QLayout) else lay.addWidget)(*item)
        else: (lay.addLayout if isinstance(item, QLayout) else lay.addWidget)(item)
    return lay

def combo(items, idx: int = 0) -> QComboBox:
    c = QComboBox()
    for text, data in items: c.addItem(text, data)
    c.setCurrentIndex(idx); return c
def icon_btn(ico: str, text: str, tip: str, cb, *, primary: bool = False) -> QPushButton:
    b = QPushButton(text, objectName="primary" if primary else "", toolTip=tip); b.setIcon(svg_icon(ico, 15, "#FFFFFF" if primary else "#52525B")); b.setIconSize(QSize(15, 15)); b.clicked.connect(cb); return b
def tool_btn(ico: str, tip: str, cb, text: str = "") -> QToolButton:
    b = QToolButton(text=text, toolTip=tip); b.setIcon(svg_icon(ico, 14, "#52525B")); b.setIconSize(QSize(14, 14))
    if text: b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.clicked.connect(cb); return b
def field(text: str, widget: QWidget) -> QWidget:
    box = QWidget(); pack(QVBoxLayout, [QLabel(text, objectName="field"), widget], box, margins=(0, 0, 0, 0), spacing=4); return box
def row_widget(items, spacing: int = 6) -> QWidget:
    w = QWidget(); pack(QHBoxLayout, items, w, margins=(0, 0, 0, 0), spacing=spacing); return w
def card(items, *, margins=(14, 12, 14, 12), spacing: int = 8) -> QFrame:
    box = QFrame(objectName="groupBox"); pack(QVBoxLayout, items, box, margins=margins, spacing=spacing); return box
def seg_frame(items, *, margins=(2, 2, 2, 2), spacing: int = 2) -> QFrame:
    f = QFrame(objectName="segmented"); pack(QHBoxLayout, items, f, margins=margins, spacing=spacing); return f
def page_shell(title: str, subtitle: str, action: QWidget, body: list, spacing: int = 14) -> QWidget:
    page = QWidget(); hdr = pack(QHBoxLayout, [pack(QVBoxLayout, [QLabel(title, objectName="pageTitle"), QLabel(subtitle, objectName="pageSub")], spacing=2), None, action])
    pack(QVBoxLayout, [hdr, QFrame(objectName="hairline"), *body], page, margins=(32, 24, 32, 24), spacing=spacing); return page
def scroll_column(items, footer: QWidget, width: int = 410) -> QWidget:
    col, inner = QWidget(), QWidget(objectName="cleanScrollContent"); col.setFixedWidth(width)
    scroll = QScrollArea(objectName="cleanScroll", widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
    pack(QVBoxLayout, [*items, None], inner, margins=(0, 0, 4, 4), spacing=12); scroll.setWidget(inner)
    pack(QVBoxLayout, [(scroll, 1), footer], col, margins=(0, 0, 0, 0), spacing=10); return col
def set_active(btn: QPushButton, active: bool, ico: str | None = None, size: int = 13) -> None:
    btn.setProperty("active", "true" if active else "false")
    if ico: btn.setIcon(svg_icon(ico, size, "#09090B" if active else "#71717A"))
    btn.style().unpolish(btn); btn.style().polish(btn)


class _UrlTooltipTree(QTreeWidget):
    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and (it := self.itemAt(event.pos())) and (url := it.text(1)):
            QToolTip.showText(event.globalPos(), url, self); return True
        return super().viewportEvent(event)


class BookmarkPreviewWidget(QWidget):
    """Reusable tree/flat bookmark preview with live filtering and batch rendering."""

    def __init__(self, *, tree_headers: list[str], flat_headers: list[str], filter_placeholder: str, empty_text: str, col_widths: tuple[int, ...], show_origin: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._roots: dict[str, BookmarkFolder] | None = None; self._origin_map: dict[str, str] | None = None
        self._show_origin, self._total = show_origin, 0
        self.tree_btn, self.flat_btn = QPushButton("树形", objectName="subTab"), QPushButton("平铺", objectName="subTab")
        self.filter_edit = QLineEdit(placeholderText=filter_placeholder); self.filter_edit.textChanged.connect(self.render)
        self.count_label = QLabel(empty_text, objectName="muted")
        self.stack, self.tree, self.flat = QStackedWidget(), _UrlTooltipTree(alternatingRowColors=True), _UrlTooltipTree(rootIsDecorated=False, alternatingRowColors=True)
        for tw, headers in ((self.tree, tree_headers), (self.flat, flat_headers)):
            tw.setUniformRowHeights(True); tw.setHeaderLabels(headers)
            for col, w in enumerate(col_widths): tw.setColumnWidth(col, w)
            self.stack.addWidget(tw)
        self.flat.header().setSortIndicator(-1, Qt.SortOrder.AscendingOrder); self.flat.setSortingEnabled(True)
        self.tree_btn.clicked.connect(lambda: self.set_mode("tree")); self.flat_btn.clicked.connect(lambda: self.set_mode("flat"))
        self.set_mode("tree")
        pack(QVBoxLayout, [pack(QHBoxLayout, [seg_frame([self.tree_btn, self.flat_btn]), (self.filter_edit, 1), self.count_label], spacing=8), (self.stack, 1)], self, margins=(0, 0, 0, 0), spacing=8)

    def set_mode(self, mode: str) -> None:
        is_tree = mode == "tree"; self.stack.setCurrentIndex(0 if is_tree else 1)
        set_active(self.tree_btn, is_tree, "tree", 13); set_active(self.flat_btn, not is_tree, "list", 13)

    def set_data(self, roots: dict[str, BookmarkFolder], origin_map: dict[str, str] | None = None, total: int | None = None) -> None:
        self._roots, self._origin_map, self._total = roots, origin_map, (-1 if total is None else total); self.render()

    def render(self) -> None:
        if not self._roots: self.tree.clear(); self.flat.clear(); return
        kw, f_ico, l_ico = self.filter_edit.text().strip().lower(), svg_icon("folder", 13, "#71717A"), svg_icon("link", 13, "#2563EB")
        multi, origin_map, show_orig = len(self._roots) > 1, self._origin_map, self._show_origin
        tree_top: list[QTreeWidgetItem] = []; flat_items: list[QTreeWidgetItem] = []; shown = seen = 0

        def _loc(rn: str, parts: tuple[str, ...]) -> str:
            return (rn if multi else "/") if not parts else (f"{rn}/" if multi else "/") + "/".join(parts)

        def _walk(folder: BookmarkFolder, rn: str, parts: tuple[str, ...]) -> tuple[list[QTreeWidgetItem], int]:
            nonlocal shown, seen
            out: list[QTreeWidgetItem] = []; matched, loc = 0, _loc(rn, parts); loc_l = loc.lower() if kw else ""
            for c in folder.children:
                if isinstance(c, BookmarkFolder):
                    sub_p = parts + (c.name.strip(),); sub_ch, sub_n = _walk(c, rn, sub_p)
                    if not kw or sub_n or kw in c.name.lower():
                        cols = [f"{c.name} ({sub_n})", "", _loc(rn, sub_p), ""] if show_orig else [f"{c.name} ({sub_n})", "", _loc(rn, sub_p)]
                        it = QTreeWidgetItem(cols); it.setIcon(0, f_ico)
                        if sub_ch: it.addChildren(sub_ch)
                        out.append(it); matched += sub_n
                else:
                    seen += 1; orig = origin_map.get(str(c.id), "/") if (show_orig and origin_map) else ""
                    if kw and kw not in c.name.lower() and kw not in c.url.lower() and kw not in loc_l and (not show_orig or kw not in orig.lower()): continue
                    cols = [c.name, c.url, loc, orig] if show_orig else [c.name, c.url, loc]
                    p_it, f_it = QTreeWidgetItem(cols), QTreeWidgetItem(cols); p_it.setIcon(0, l_ico); f_it.setIcon(0, l_ico)
                    out.append(p_it); flat_items.append(f_it); matched += 1; shown += 1
            return out, matched

        for rn, root in self._roots.items():
            ch, cnt = _walk(root, rn, ())
            if multi:
                if not kw or cnt:
                    top = QTreeWidgetItem([f"{rn} ({cnt})", "", rn, ""] if show_orig else [f"{rn} ({cnt})", "", rn]); top.setIcon(0, f_ico)
                    if ch: top.addChildren(ch)
                    tree_top.append(top)
            else: tree_top.extend(ch)

        for tw in (self.tree, self.flat): tw.setUpdatesEnabled(False); tw.blockSignals(True)
        try:
            self.tree.clear(); self.tree.addTopLevelItems(tree_top); self.tree.expandAll()
            self.flat.setSortingEnabled(False); self.flat.clear(); self.flat.addTopLevelItems(flat_items)
            self.flat.header().setSortIndicator(-1, Qt.SortOrder.AscendingOrder); self.flat.setSortingEnabled(True)
        finally:
            for tw in (self.tree, self.flat): tw.blockSignals(False); tw.setUpdatesEnabled(True)
        total = self._total if self._total >= 0 else seen
        self.count_label.setText(f"显示 {shown} / {total} 条" if kw else f"共 {total} 条书签")
