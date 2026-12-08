"""BookmarkClearup CLI entry point."""
import argparse, logging, sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from src.bookmark_io import clean_backups, list_backups, load_chromium_file, merge_documents, output_documents, write_bookmark_file
from src.chromium import SUPPORTED_BROWSERS, discover_browser_sources, discover_profiles, profile_bookmarks_path
from src.domain_ops import find_same_domain_groups, format_domain_report
from src.entity import BookmarkFolder
from src.functional import dump_json_folder, visit
from src.html_io import parse_html, write_html_file
from src.safari_io import build_safari_plist, load_safari_file, write_safari_file

logger = logging.getLogger(__name__)


@dataclass
class InputDocument:
    path: Path
    format: str
    shell: dict | None
    roots: dict[str, BookmarkFolder]


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Merge Chromium bookmark JSON files safely.")
    browsers = list(SUPPORTED_BROWSERS)
    for f, kw in (
        ("--base", {}), ("--source", {"nargs": "+"}), ("--base-browser", {"choices": browsers}),
        ("--base-profile", {}), ("--source-browser", {"choices": browsers}), ("--source-profile", {"nargs": "+"}),
        ("--list-profiles", {"choices": browsers}), ("--detect-browsers", {"action": "store_true"}),
        ("--strategy", {"choices": ["exact-url", "normalized-url"], "default": "exact-url"}),
        ("--cross-folder", {"action": "store_true"}), ("--group-by-domain", {"type": int, "nargs": "?", "const": 2, "default": 0, "metavar": "N"}),
        ("--inspect-domains", {"action": "store_true"}),
        ("--output", {}), ("--output-dir", {}), ("--output-format", {"choices": ["json", "html", "plist"]}),
        ("--in-place", {"action": "store_true"}), ("--yes", {"action": "store_true"}),
        ("--clean-backups", {"metavar": "DIRECTORY"}), ("--start", {}), ("--end", {}),
        ("--log-level", {"choices": ["DEBUG", "INFO", "WARNING", "ERROR"], "default": "WARNING"}),
    ):
        p.add_argument(f, **kw)
    return p


def _path_format(p: Path) -> str | None:
    s = p.suffix.lower()
    return "json" if s == ".json" else "html" if s in (".html", ".htm") else "plist" if s == ".plist" else None


def _load_input(path: str | Path) -> InputDocument:
    t = Path(path)
    fmt = _path_format(t)
    if fmt == "html":
        return InputDocument(t, "html", None, {"bookmark_bar": parse_html(t)})
    if fmt == "plist":
        doc, roots = load_safari_file(t)
        return InputDocument(t, "plist", doc, roots)
    doc, roots = load_chromium_file(t)
    return InputDocument(t, "json", doc, roots)


def _write_one(target: Path, fmt: str, item: InputDocument, merged: dict[str, BookmarkFolder], *, output: bool, in_place: bool = False, confirm: bool = False):
    if fmt == "html":
        if (root := merged.get("bookmark_bar")) is None:
            raise ValueError("HTML output requires bookmark_bar root")
        return write_html_file(target, root, output=output, in_place=in_place, confirm=confirm)
    if fmt == "plist":
        return write_safari_file(target, build_safari_plist(item.shell if item.format == "plist" else None, merged), output=output, in_place=in_place, confirm=confirm)
    doc = {"version": "1", "roots": {"bookmark_bar": dump_json_folder(merged["bookmark_bar"])}} if (item.shell is None or item.format != "json") else output_documents([(item.shell, item.roots)], merged)[0]
    return write_bookmark_file(target, doc, output=output, in_place=in_place, confirm=confirm)


def _write_independent_outputs(plans: list[tuple[Path, str, InputDocument]], merged: dict[str, BookmarkFolder]) -> None:
    created: dict[Path, tuple[int, int, int, int]] = {}
    try:
        for target, fmt, item in plans:
            _write_one(target, fmt, item, merged, output=True)
            st = target.stat()
            created[target] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    except Exception as original:
        for target, ident in created.items():
            try:
                st = target.stat()
                if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) == ident:
                    target.unlink()
            except OSError as exc:
                logger.warning("cannot roll back independent output %s: %s", target, exc)
        raise original


def preview_merged_roots(argv: list[str]) -> dict[str, BookmarkFolder] | None:
    """Compute merged bookmark roots for preview without writing any files."""
    parser = _parser()
    a = parser.parse_args(argv)
    if a.clean_backups or a.list_profiles or a.detect_browsers:
        return None
    prof_m = bool(a.base_browser or a.base_profile or a.source_browser or a.source_profile)
    if prof_m:
        if not (a.base_browser and a.base_profile and ((a.source_browser and a.source_profile) or a.inspect_domains)):
            return None
        base_path = str(profile_bookmarks_path(a.base_browser, a.base_profile))
        source_paths = [str(profile_bookmarks_path(a.source_browser, p)) for p in (a.source_profile or [])] if a.source_browser else []
    elif a.base and (a.source or a.inspect_domains):
        base_path, source_paths = a.base, (a.source or [])
    else:
        return None
    inputs = [_load_input(p) for p in [base_path, *source_paths]]
    return merge_documents(*(it.roots for it in inputs), strategy=a.strategy, cross_folder=a.cross_folder, group_domain_min=a.group_by_domain)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    a = parser.parse_args(argv)
    m_opts = (a.base, a.source, a.base_browser, a.base_profile, a.source_browser, a.source_profile, a.output, a.output_dir, a.in_place, a.output_format, a.cross_folder, a.group_by_domain, a.inspect_domains)
    if a.yes and not a.in_place and not a.clean_backups:
        parser.error("--yes requires --in-place or --clean-backups")
    if (a.start or a.end) and not a.clean_backups:
        parser.error("--start/--end require --clean-backups")
    if a.clean_backups or a.list_profiles or a.detect_browsers:
        if any(m_opts) or sum(bool(x) for x in (a.clean_backups, a.list_profiles, a.detect_browsers)) > 1:
            parser.error("cleanup/profile/detect options cannot be combined with other options")
        try:
            if a.detect_browsers:
                for src in discover_browser_sources():
                    print(f"{src.browser}\t{src.profile}\t{src.path}")
            elif a.list_profiles:
                print("\n".join(discover_profiles(a.list_profiles)))
            else:
                s = datetime.strptime(a.start, "%Y%m%d_%H%M%S") if a.start else None
                e = datetime.strptime(a.end, "%Y%m%d_%H%M%S") if a.end else None
                for p in list_backups(a.clean_backups, s, e):
                    print(p)
                if a.yes:
                    clean_backups(a.clean_backups, start=s, end=e, dry_run=False, confirm=True)
            return 0
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    if sum(bool(v) for v in (a.output, a.output_dir, a.in_place)) > 1:
        parser.error("--output, --output-dir and --in-place are mutually exclusive")
    Path("logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=getattr(logging, a.log_level), filename=Path("logs/bookmarkclearup.log"))
    try:
        path_m, prof_m = bool(a.base or a.source), bool(a.base_browser or a.base_profile or a.source_browser or a.source_profile)
        if path_m and prof_m:
            parser.error("explicit paths and browser/profile options are mutually exclusive")
        if prof_m:
            if not (a.base_browser and a.base_profile and ((a.source_browser and a.source_profile) or a.inspect_domains)):
                parser.error("browser mode requires base/source browser and profile")
            base_path = str(profile_bookmarks_path(a.base_browser, a.base_profile))
            source_paths = [str(profile_bookmarks_path(a.source_browser, p)) for p in (a.source_profile or [])] if a.source_browser else []
        elif a.base and (a.source or a.inspect_domains):
            base_path, source_paths = a.base, (a.source or [])
        else:
            parser.error("--base and --source are required for merge")
        inputs = [_load_input(p) for p in [base_path, *source_paths]]
        base_fmt = inputs[0].format
        if a.in_place and a.output_format and a.output_format != base_fmt:
            parser.error("--in-place output format must match the base input")
        merged = merge_documents(*(it.roots for it in inputs), strategy=a.strategy, cross_folder=a.cross_folder, group_domain_min=a.group_by_domain)
        cnt = lambda rs: sum(sum(1 for _ in visit(r)) for r in rs.values())
        counts, m_cnt = [cnt(it.roots) for it in inputs], cnt(merged)
        print(f"base={counts[0]} sources={sum(counts[1:])} new={m_cnt - counts[0]} result={m_cnt}")
        if a.inspect_domains:
            for rname, root in merged.items():
                groups = find_same_domain_groups(root)
                if len(merged) > 1:
                    print(f"=== {rname} ===")
                print(format_domain_report(groups))
        if a.output:
            t = Path(a.output)
            _write_one(t, a.output_format or _path_format(t) or base_fmt, inputs[0], merged, output=True)
        elif a.output_dir:
            od = Path(a.output_dir)
            ext = lambda f: ".html" if f == "html" else ".plist" if f == "plist" else ".json"
            plans = [(od / f"{it.path.stem if i == 0 else f'source_{i}'}_merged{ext(a.output_format or it.format)}", a.output_format or it.format, it) for i, it in enumerate(inputs)]
            if any(t.exists() for t, _, _ in plans):
                raise FileExistsError("one or more independent output files already exist")
            _write_independent_outputs(plans, merged)
        elif a.in_place:
            if not a.yes and input(f"Replace {base_path}? Type 'yes' to continue: ").strip().lower() != "yes":
                print("cancelled: explicit confirmation required", file=sys.stderr)
                return 2
            print(f"backup={_write_one(Path(base_path), base_fmt, inputs[0], merged, output=False, in_place=True, confirm=True)[1]}")
        return 0
    except (OSError, ValueError, TypeError, FileExistsError, PermissionError) as exc:
        logger.error("bookmark merge failed: %s", exc)
        print(f"error: {exc}", file=sys.stderr)
        return 1
