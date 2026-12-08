"""Core composite bookmark entities."""
from __future__ import annotations

import time, uuid
from pathlib import Path
from typing import Sequence

_ROOT_PATH = Path("/")


class BookmarkBase:
    __slots__ = ("id", "date_added", "date_last_used", "_guid", "name", "source", "type", "parent", "_path")
    count_n = 1

    def __init__(self, *, date_added: str | None = None, date_last_used: str | None = None, guid: str | None = None, id: int | str | None = None, name: str = "Unknown", source: str = "unknown source", type: str = "folder", parent: BookmarkBase | None = None, path: Path | None = None):
        if id is not None:
            self.id = id
            if isinstance(id, int) and id >= BookmarkBase.count_n:
                BookmarkBase.count_n = id + 1
        else:
            self.id = BookmarkBase.count_n
            BookmarkBase.count_n += 1
        now = str(int(time.time())) if (date_added is None or date_last_used is None) else ""
        self.date_added, self.date_last_used = (now if date_added is None else date_added), (now if date_last_used is None else date_last_used)
        self._guid, self.name, self.source, self.type, self.parent, self._path = guid, name, source, type, parent, path

    @property
    def guid(self) -> str:
        if self._guid is None:
            self._guid = str(uuid.uuid4())
        return self._guid

    @guid.setter
    def guid(self, value: str) -> None:
        self._guid = value

    @property
    def path(self) -> Path:
        if self._path is not None:
            return self._path
        return _ROOT_PATH if self.parent is None else self.parent.path / self.name.strip()

    @path.setter
    def path(self, value: Path | None) -> None:
        self._path = value

    def __hash__(self):
        return hash(self.path)


class BookmarkPage(BookmarkBase):
    __slots__ = ("url", "meta_info", "visit_count", "show_icon")

    def __init__(self, *, url: str, meta_info: dict | None = None, visit_count: int = 0, show_icon: bool = False, **kw):
        super().__init__(**kw)
        self.url, self.visit_count, self.show_icon = url, visit_count, show_icon
        self.meta_info = {"power_bookmark_meta": ""} if meta_info is None else meta_info

    def __hash__(self):
        return hash(self.url)

    def __eq__(self, page: object):
        return self.url == page.url if isinstance(page, BookmarkPage) else NotImplemented

    def __str__(self):
        return f"[{self.name}]({self.url})<{self.path}>"

    __repr__ = __str__


class BookmarkFolder(BookmarkBase):
    __slots__ = ("children", "date_modified")

    def __init__(self, *, children: Sequence[BookmarkBase] | None = None, date_modified: str | None = None, **kw):
        super().__init__(**kw)
        self.children = [] if children is None else list(children)
        self.date_modified = str(int(time.time())) if date_modified is None else date_modified

    def __len__(self):
        return len(self.children)

    def __str__(self):
        return f"{self.name}:[{len(self.children)} items]"

    __repr__ = __str__
    get_iterator = get_yield = lambda self: iter(tuple(self.children))
    append = lambda self, base: self.children.append(base)
    remove = lambda self, base: self.children.remove(base)
    insert = lambda self, bmp: __import__("src.functional", fromlist=["insert"]).insert(self, bmp)
    merge = lambda self, bm2: __import__("src.functional", fromlist=["merge"]).merge(self, bm2)
    dump_html = lambda self, save_name: __import__("src.html_io", fromlist=["dump_html"]).dump_html(self, save_name)
    dumps_json = lambda self: __import__("src.functional", fromlist=["dump_json_folder"]).dump_json_folder(self)
    parse_html = staticmethod(lambda bm_filename: __import__("src.html_io", fromlist=["parse_html"]).parse_html(bm_filename))
