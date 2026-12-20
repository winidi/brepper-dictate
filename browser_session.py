"""The address of the tab in front of a Chromium browser (Chrome, Brave,
Edge, Chromium, Vivaldi, Opera), read from the browser's own session file.

Chromium keeps the open tabs in <profile>/Sessions/Session_<time> (the
"SNSS" format: it restores them after a crash) and appends each navigation
to it about 2.5 seconds after it happened: the tab, the address and the
page's title. The window title of the browser is that page title plus the
browser's name, so the address of the tab in front is the one of the latest
navigation with that title.

This needs no keyboard (address_copy.py takes Ctrl+L / Ctrl+C) and no
accessibility (a11y_url.py: on most Linux desktops Chromium builds no tree
for it, and on Windows asking switches it on for every tab). Only the file
is read, on this computer; nothing of it leaves it. page_watch.py turns
the address into a fingerprint and compares that locally.

Firefox keeps its session compressed (mozlz4): not read here.
Every failure gives "" and a debug line, never an exception.
"""
import os
import struct
import sys
import time
from pathlib import Path

import core

UPDATE_TAB_NAVIGATION = 6       # session_service_commands.cc: kCommandUpdateTabNavigation
FRESH_S = 7 * 24 * 3600         # a session file not written for a week belongs to no running browser
MAX_URL = 8000

# Program name (wm.FrontWindow.app_name, lowercased) -> the browser's user data folders.
_LINUX = {
    "brave": ["BraveSoftware/Brave-Browser"], "brave-browser": ["BraveSoftware/Brave-Browser"],
    "chrome": ["google-chrome"], "google-chrome": ["google-chrome"],
    "chromium": ["chromium"], "chromium-browser": ["chromium"],
    "msedge": ["microsoft-edge"], "microsoft-edge": ["microsoft-edge"],
    "vivaldi": ["vivaldi"], "vivaldi-bin": ["vivaldi"], "opera": ["opera"],
}
_SNAP = {"BraveSoftware/Brave-Browser": "brave", "chromium": "chromium"}
_FLATPAK = {"BraveSoftware/Brave-Browser": "com.brave.Browser", "google-chrome": "com.google.Chrome",
            "chromium": "org.chromium.Chromium", "microsoft-edge": "com.microsoft.Edge"}
_WINDOWS = {
    "brave": [r"BraveSoftware\Brave-Browser\User Data"], "chrome": [r"Google\Chrome\User Data"],
    "msedge": [r"Microsoft\Edge\User Data"], "vivaldi": [r"Vivaldi\User Data"],
    "chromium": [r"Chromium\User Data"],
}
_SUFFIXES = (" - Google Chrome", " - Chromium", " - Brave", " – Brave", " - Microsoft Edge",
             " - Microsoft​ Edge", " - Vivaldi", " - Opera")


def page_title(window_title: str) -> str:
    """The page's title: the window title without the browser's name
    (and without Brave's " – Privat" style profile suffixes after it)."""
    t = (window_title or "").strip()
    for suffix in _SUFFIXES:
        i = t.rfind(suffix)
        if i > 0:
            return t[:i].strip()
    return t


def user_data_dirs(app_name: str, home: Path | None = None, env=None) -> list:
    """Where that browser keeps its profiles on this computer (folders that exist)."""
    app = (app_name or "").lower()
    env = os.environ if env is None else env
    out = []
    if sys.platform == "win32":
        base = env.get("LOCALAPPDATA")
        for rel in _WINDOWS.get(app, []):
            if base:
                out.append(Path(base) / rel)
    else:
        home = home or Path.home()
        config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
        for rel in _LINUX.get(app, []):
            out.append(config / rel)
            if rel in _SNAP:
                out.append(home / "snap" / _SNAP[rel] / "current" / ".config" / rel)
            if rel in _FLATPAK:
                out.append(home / ".var" / "app" / _FLATPAK[rel] / "config" / rel)
    return [p for p in out if p.is_dir()]


def newest_session(app_name: str, home: Path | None = None, now=None) -> Path | None:
    """The session file written last by any profile of that browser."""
    now = time.time() if now is None else now
    best, best_t = None, 0.0
    for root in user_data_dirs(app_name, home):
        try:
            profiles = [p for p in root.iterdir() if p.is_dir()]
        except OSError:
            continue
        for prof in profiles:
            sessions = prof / "Sessions"
            if not sessions.is_dir():
                continue
            try:
                for f in sessions.iterdir():
                    if not f.name.startswith("Session_"):
                        continue
                    t = f.stat().st_mtime
                    if t > best_t and now - t < FRESH_S:
                        best, best_t = f, t
            except OSError:
                continue
    return best


def _string(buf, pos, wide=False):
    """A Pickle string at pos: int32 length, the bytes, padded to 4."""
    (n,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    size = n * 2 if wide else n
    if n < 0 or pos + size > len(buf):
        raise ValueError("bad string")
    raw = bytes(buf[pos:pos + size])
    pos += (size + 3) & ~3
    return (raw.decode("utf-16-le", errors="replace") if wide else raw.decode("utf-8", errors="replace")), pos


def navigations(data: bytes) -> list:
    """(tab_id, index, url, title) of every navigation in SNSS data, oldest
    first. A command cut off at the end (the browser is writing) ends it."""
    out = []
    pos = 8                     # after "SNSS" and the version
    n = len(data)
    while pos + 2 <= n:
        (size,) = struct.unpack_from("<H", data, pos)
        pos += 2
        if size == 0 or pos + size > n:
            break
        if data[pos] == UPDATE_TAB_NAVIGATION and size > 13:
            body = memoryview(data)[pos + 1:pos + size]
            try:
                # Pickle: uint32 payload size, int32 tab, int32 index, string url, string16 title.
                tab, index = struct.unpack_from("<ii", body, 4)
                url, p = _string(body, 12)
                title, _ = _string(body, p, wide=True)
                if url and len(url) <= MAX_URL:
                    out.append((tab, index, url, title))
            except (ValueError, struct.error):
                pass
        pos += size
    return out


MAX_FILE = 64 * 1024 * 1024


def read_navigations(path: Path) -> list:
    """The navigations of a session file (a few MB: read whole in about a millisecond)."""
    try:
        if path.stat().st_size > MAX_FILE:
            return []
        data = path.read_bytes()
    except OSError:
        core.log.debug("session file not readable", exc_info=True)
        return []
    return navigations(data) if data[:4] == b"SNSS" else []


def url_for_title(app_name: str, window_title: str, home: Path | None = None) -> str:
    """The address of the latest navigation whose title is that window's
    page title, or ""."""
    title = page_title(window_title)
    if not title:
        return ""
    path = newest_session(app_name, home)
    if path is None:
        return ""
    navs = read_navigations(path)
    found = ""
    for _tab, _index, url, nav_title in navs:
        if nav_title.strip() == title:
            found = url                      # later ones win: the newest navigation with that title
    if not found:
        # Untitled pages show their address as the title.
        bare = title.split("://", 1)[-1].rstrip("/")
        for _tab, _index, url, _t in navs:
            if url.split("://", 1)[-1].rstrip("/") == bare:
                found = url
    return found if found.startswith(("http://", "https://")) else ""
