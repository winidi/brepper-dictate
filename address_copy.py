"""The address of the browser tab in front, copied out of its address bar
(Linux X11, Chromium-based browsers): Ctrl+L, Ctrl+C, Escape.

The fallback for when the accessibility layer gives no address (a11y_url.py):
on most desktops Chromium builds no accessibility tree unless system
accessibility is on, and switching that on costs every tab CPU and memory.
Copying takes about 150 to 300 ms. Escape gives the keyboard back to the
page, to the same text field and caret, so typing an answer in afterwards
still lands where the person was (_give_back: how many Escapes differs).

Used only for a question or an entry that goes to an agent, never for plain
dictation, and only while the window the hotkey was pressed in is still in
front. Firefox is left out: Escape keeps the keyboard in its address bar.
Web apps in their own window (Chromium "crx_" windows) have no address bar,
so the keys would go to the app: left out too.

Both selections are put back afterwards (only text can be put back, as when
pasting). Every failure gives "" and a log line, never an exception.
"""
import os
import re
import shutil
import subprocess
import time

import core

CHROMIUM = {"brave", "brave-browser", "chrome", "google-chrome", "chromium", "chromium-browser",
            "msedge", "microsoft-edge", "vivaldi", "vivaldi-bin", "opera"}
WAIT_S = 0.4            # longest wait for the copied address
PROBE_S = 0.15          # after an Escape: how long a Ctrl+C may take to show the address again
MAX_ESCAPES = 3
_URL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:\S+|[\w-]+(?:\.[\w-]+)+(?::\d+)?(?:/\S*)?)$", re.IGNORECASE)
_MARK = b"brepper-address-copy"


def looks_like_url(text: str) -> bool:
    text = (text or "").strip()
    return bool(text) and "\n" not in text and len(text) < 8192 and bool(_URL.match(text))


def possible(info) -> bool:
    """Whether copying can be tried for this window: X11, the tools there, a
    Chromium-based browser, no address known yet."""
    if getattr(info, "url", "") or (getattr(info, "app_name", "") or "").lower() not in CHROMIUM:
        return False
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" or not os.environ.get("DISPLAY"):
        return False
    return bool(shutil.which("xdotool") and shutil.which("xclip") and shutil.which("xprop"))


def _out(args) -> bytes:
    """What a command prints, b"" when it fails."""
    r = subprocess.run(args, capture_output=True, timeout=2)
    return r.stdout if r.returncode == 0 else b""


def _read(selection):
    """The selection's text, or None (empty, or not text)."""
    r = subprocess.run(["xclip", "-o", "-selection", selection], capture_output=True, timeout=2)
    return r.stdout if r.returncode == 0 else None


def _holds_other(selection) -> bool:
    """Something that is not text is on it (a picture): it could not be put back."""
    return bool(_out(["xclip", "-o", "-selection", selection, "-t", "TARGETS"]).strip())


def _write(selection, data: bytes):
    # xclip forks to keep owning the selection: its output must not come back here.
    subprocess.run(["xclip", "-selection", selection, "-i"], input=data, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=5)


def _key(*keys):
    subprocess.run(["xdotool", "key", "--clearmodifiers", *keys], capture_output=True, timeout=2)


def _active() -> str:
    return _out(["xdotool", "getactivewindow"]).decode().strip()


def _web_app(wid) -> bool:
    return b"crx_" in _out(["xprop", "-id", str(wid), "WM_CLASS"])


def _copied(wait) -> str:
    """What Ctrl+C put on the clipboard within wait seconds, "" for nothing."""
    deadline = time.monotonic() + wait
    while True:
        got = _read("clipboard")
        if got and got != _MARK:
            return got.decode("utf-8", errors="replace").strip()
        if time.monotonic() >= deadline:
            return ""
        time.sleep(0.03)


def _give_back(url):
    """Escape until the address bar has let go of the keyboard. How many it
    takes differs: Chromium closes its suggestions with the first and gives
    the keyboard back with the second, Brave gives it back with the first,
    and one too many would reach the page. So after each Escape, Ctrl+C asks
    where the keyboard is: the address again means still in the address bar;
    nothing, or the page's own marked text, means back in the page."""
    for _ in range(MAX_ESCAPES):
        _key("Escape")
        if not url:
            return
        _write("clipboard", _MARK)
        _key("ctrl+c")
        if _copied(PROBE_S) != url:
            return
    core.log.info("the address bar may still have the keyboard")


def copy_url(wid) -> str:
    """The address of the tab in front of window wid, or "" (not in front
    any more, a web app window, nothing that looks like an address)."""
    if not wid:
        return ""
    t0 = time.monotonic()
    try:
        if _active() != str(wid):
            core.log.info("address not copied: the window is no longer in front")
            return ""
        if _web_app(wid):
            return ""
        clip, primary = _read("clipboard"), _read("primary")
        if clip is None and _holds_other("clipboard"):
            core.log.info("address not copied: a picture is on the clipboard")
            return ""
        _write("clipboard", _MARK)
        url = ""
        try:
            _key("ctrl+l", "ctrl+c")
            url = _copied(WAIT_S)
        finally:
            _give_back(url)
            _write("clipboard", clip if clip is not None else b"")
            if primary is not None:
                _write("primary", primary)
        if not looks_like_url(url):
            core.log.info("address not copied: the address bar gave %s", "nothing" if not url else "no address")
            return ""
        core.log.info("address copied from the address bar in %.0f ms", (time.monotonic() - t0) * 1000)
        return url
    except (OSError, subprocess.SubprocessError) as e:
        core.log.info("address not copied: %s", e)
        return ""
