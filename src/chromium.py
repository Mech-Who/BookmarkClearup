"""Browser bookmark paths and automatic discovery for Chrome, Edge, and Safari."""
from __future__ import annotations
import os, sys
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_BROWSERS = ("chrome", "edge", "safari")
_DISPLAY = {"chrome": "Chrome", "edge": "Edge", "safari": "Safari"}
_ROOTS = {"win": {"chrome": Path("Google/Chrome/User Data"), "edge": Path("Microsoft/Edge/User Data")}, "darwin": {"chrome": Path("Library/Application Support/Google/Chrome"), "edge": Path("Library/Application Support/Microsoft Edge")}, "linux": {"chrome": Path("google-chrome"), "edge": Path("microsoft-edge")}}

@dataclass(frozen=True)
class BookmarkSource:
    browser: str; profile: str; path: Path; format: str
    @property
    def label(self) -> str: return f"{_DISPLAY.get(self.browser, self.browser)} · {self.profile}"

def _platform_key(platform: str | None) -> str:
    plat = platform or sys.platform
    if plat.startswith("win"): return "win"
    if plat == "darwin": return "darwin"
    if plat.startswith("linux"): return "linux"
    raise ValueError(f"unsupported platform: {plat}")
def browser_user_data_dir(browser: str, *, platform: str | None = None, environ: dict | None = None, home: Path | str | None = None) -> Path:
    if (browser := browser.lower()) not in SUPPORTED_BROWSERS: raise ValueError(f"unsupported Chromium browser: {browser}")
    key, env = _platform_key(platform), (os.environ if environ is None else environ)
    home_p = Path(home) if home is not None else Path(env.get("HOME", Path.home()))
    if browser == "safari":
        if key == "darwin": return home_p / "Library/Safari"
        if key == "win":
            if not (appdata := env.get("APPDATA") or env.get("LOCALAPPDATA")): raise EnvironmentError("APPDATA is required to locate Safari bookmarks")
            return Path(appdata) / "Apple Computer/Safari"
        raise FileNotFoundError("Safari is not available on Linux")
    if key == "win":
        if not (local := env.get("LOCALAPPDATA")): raise EnvironmentError("LOCALAPPDATA is required to locate Chromium profiles")
        return Path(local) / _ROOTS[key][browser]
    return (home_p if key == "darwin" else Path(env.get("XDG_CONFIG_HOME", home_p / ".config"))) / _ROOTS[key][browser]
def discover_profiles(browser: str, **env_kw) -> list[str]:
    browser = browser.lower(); root = browser_user_data_dir(browser, **env_kw)
    if browser == "safari":
        if not (root / "Bookmarks.plist").is_file(): raise FileNotFoundError(f"Safari Bookmarks.plist does not exist: {root / 'Bookmarks.plist'}")
        return ["Default"]
    if not root.is_dir(): raise FileNotFoundError(f"Chromium User Data directory does not exist: {root}")
    return sorted(p.name for p in root.iterdir() if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile ") or (p / "Preferences").exists()))
def profile_bookmarks_path(browser: str, profile: str, **env_kw) -> Path:
    browser = browser.lower()
    if not profile or profile in (".", "..") or "/" in profile or "\\" in profile or Path(profile).name != profile: raise ValueError(f"invalid Chromium profile name: {profile}")
    root = browser_user_data_dir(browser, **env_kw)
    if browser == "safari" and profile != "Default": raise ValueError(f"invalid Safari profile name: {profile}")
    path = root / "Bookmarks.plist" if browser == "safari" else root / profile / "Bookmarks"
    if not path.is_file(): raise FileNotFoundError(f"{'Safari Bookmarks.plist' if browser == 'safari' else 'Chromium profile Bookmarks'} does not exist: {path}")
    return path

def discover_browser_sources(**env_kw) -> list[BookmarkSource]:
    sources: list[BookmarkSource] = []
    for browser in SUPPORTED_BROWSERS:
        try: profiles = discover_profiles(browser, **env_kw)
        except (OSError, ValueError): continue
        for profile in profiles:
            try: sources.append(BookmarkSource(browser, profile, profile_bookmarks_path(browser, profile, **env_kw), "plist" if browser == "safari" else "json"))
            except (OSError, ValueError): continue
    return sources
