"""X11: the desk of "Do it"'s hand (screen_hand.ScreenHand), without
Dexter: the picture from the screen itself (GetImage of the root window, so
a menu that opens over the window is in it), the mouse by XTest, keys and
window focus by xdotool, the clipboard by xclip or xsel. Each hand has its
own connection to the X server (tasks run in threads of their own)."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

import numpy as np
from PyQt6.QtGui import QImage
from Xlib import X, display
from Xlib.ext import xtest

# The key names of the planner (pynput's, as the bridge takes them) -> xdotool keysyms
KEYSYMS = {
    "enter": "Return", "return": "Return", "tab": "Tab", "esc": "Escape", "escape": "Escape",
    "backspace": "BackSpace", "delete": "Delete", "del": "Delete", "insert": "Insert", "space": "space",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right", "page_up": "Prior", "pageup": "Prior",
    "prior": "Prior", "page_down": "Next", "pagedown": "Next", "next": "Next", "home": "Home", "end": "End",
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "cmd": "super", "super": "super",
    "win": "super", "meta": "super",
}
# xdotool names a few characters by their keysym only
CHAR_KEYSYMS = {"+": "plus", "-": "minus", "@": "at", "/": "slash", ".": "period", ",": "comma", " ": "space",
                "#": "numbersign", "*": "asterisk", "=": "equal", "?": "question", "!": "exclam", ":": "colon",
                ";": "semicolon", "&": "ampersand", "%": "percent", "$": "dollar", "(": "parenleft",
                ")": "parenright", "[": "bracketleft", "]": "bracketright", "_": "underscore", "'": "apostrophe",
                '"': "quotedbl", "<": "less", ">": "greater", "|": "bar", "\\": "backslash", "~": "asciitilde"}
_CLIPBOARD = threading.Lock()      # one task at the clipboard at a time


def keysym(name: str) -> str:
    low = str(name).strip().lower()
    if low in KEYSYMS:
        return KEYSYMS[low]
    if len(low) == 1:
        return CHAR_KEYSYMS.get(low, low)
    if low.startswith("f") and low[1:].isdigit():
        return low.upper()
    raise ValueError(f"unknown key {name!r}")


class X11:
    """The calls the hand makes, on DISPLAY (or name)."""

    def __init__(self, name: str | None = None):
        self.name = name or os.environ.get("DISPLAY") or ":0"
        self.d = display.Display(self.name)
        self.root = self.d.screen().root
        self.lock = threading.Lock()                 # one connection: one request at a time
        self.env = dict(os.environ, DISPLAY=self.name)
        self._active = self.d.intern_atom("_NET_ACTIVE_WINDOW")
        self._extents = self.d.intern_atom("_GTK_FRAME_EXTENTS")

    def _xdotool(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run(["xdotool", *args], env=self.env, capture_output=True, text=True, timeout=5)

    # windows and screens
    def foreground(self) -> int:
        """The active window (_NET_ACTIVE_WINDOW), without a window manager
        the one with the keyboard focus."""
        with self.lock:
            prop = self.root.get_full_property(self._active, X.AnyPropertyType)
            if prop is not None and len(prop.value) and int(prop.value[0]):
                return int(prop.value[0])
            focus = self.d.get_input_focus().focus
            return int(focus.id) if hasattr(focus, "id") else 0

    def _top(self, wid: int) -> int:
        """wid, or the window under the root it lies in (focus may be on a child)."""
        try:
            with self.lock:
                w = self.d.create_resource_object("window", int(wid))
                while True:
                    tree = w.query_tree()
                    if tree.parent is None or tree.parent.id == self.root.id or tree.parent.id == 0:
                        return int(w.id)
                    w = tree.parent
        except Exception:  # noqa: BLE001 - gone
            return int(wid)

    def _in_front(self, wid: int) -> bool:
        """The window, or a dialog it opened (WM_TRANSIENT_FOR), has the keyboard."""
        front = self.foreground()
        if not front:
            return False
        if front == wid or self._top(front) == self._top(wid):
            return True
        try:
            with self.lock:
                owner = self.d.create_resource_object("window", front).get_wm_transient_for()
            return owner is not None and int(owner.id) == wid
        except Exception:  # noqa: BLE001
            return False

    def activate(self, wid: int) -> bool:
        if not wid:
            return True
        if self._in_front(wid):
            return True
        for how in (["windowactivate", "--sync"], ["windowfocus", "--sync"]):    # without a window manager: focus
            try:
                if self._xdotool(*how, str(wid)).returncode == 0 and self._in_front(wid):
                    time.sleep(0.2)                      # the page puts the cursor back into its field
                    return True
            except (OSError, subprocess.SubprocessError):
                continue
        return self._in_front(wid)

    def window_rect(self, wid: int):
        """Where the window shows, without the invisible shadow a window
        drawing its own frame has (_GTK_FRAME_EXTENTS); None when it is gone
        or too little of it shows."""
        if not wid:
            return None
        try:
            with self.lock:
                win = self.d.create_resource_object("window", int(wid))
                attrs = win.get_attributes()
                if attrs.map_state != X.IsViewable:
                    return None
                g = win.get_geometry()
                origin = self.root.translate_coords(win, 0, 0)
                left = right = top = bottom = 0
                extents = win.get_full_property(self._extents, X.AnyPropertyType)
                if extents is not None and len(extents.value) == 4:
                    left, right, top, bottom = (int(v) for v in extents.value)
        except Exception:  # noqa: BLE001 - a window gone or never there
            return None
        x, y = origin.x + left, origin.y + top
        w, h = g.width - left - right, g.height - top - bottom
        mx, my, mw, mh = self.monitor_at(x + w // 2, y + h // 2)
        x0, y0, x1, y1 = max(x, mx), max(y, my), min(x + w, mx + mw), min(y + h, my + mh)
        if x1 - x0 < 200 or y1 - y0 < 150:
            return None
        return (x0, y0, x1 - x0, y1 - y0)

    def _monitors(self) -> list:
        try:
            with self.lock:
                got = self.root.xrandr_get_monitors(is_active=True)
            return [(m.x, m.y, m.width_in_pixels, m.height_in_pixels) for m in got.monitors]
        except Exception:  # noqa: BLE001 - no RandR (Xvfb may lack it): the whole screen
            with self.lock:
                g = self.root.get_geometry()
            return [(0, 0, g.width, g.height)]

    def monitor_at(self, x: int, y: int):
        monitors = self._monitors() or [(0, 0, 1920, 1080)]
        for m in monitors:
            if m[0] <= x < m[0] + m[2] and m[1] <= y < m[1] + m[3]:
                return m
        return monitors[0]

    def grab(self, x: int, y: int, w: int, h: int) -> QImage:
        """The screen in x, y, w, h as it shows (other windows over it too)."""
        with self.lock:
            image = self.root.get_image(int(x), int(y), int(w), int(h), X.ZPixmap, 0xFFFFFFFF)
        data = image.data if isinstance(image.data, bytes) else bytes(image.data)
        if len(data) < w * h * 4:
            raise OSError(f"the screen came as {len(data)} bytes for {w}x{h}")
        pixels = np.frombuffer(data, dtype=np.uint8)[: w * h * 4].reshape(h, w, 4).copy()
        pixels[:, :, 3] = 255                       # BGRX in memory = Qt's RGB32, the X byte 255
        return QImage(pixels.tobytes(), w, h, w * 4, QImage.Format.Format_RGB32).copy()

    def scale(self, wid: int) -> float:
        return 1.0                                  # a browser on X11 tells its window's place in screen pixels

    def describe(self, wid: int) -> dict:
        cls = ""
        try:
            with self.lock:
                got = self.d.create_resource_object("window", int(wid)).get_wm_class() if wid else None
            cls = ".".join(got) if got else ""
        except Exception:  # noqa: BLE001
            pass
        with self.lock:
            g = self.root.get_geometry()
        return {"class": cls, "in_front": self._in_front(wid) if wid else None,
                "desktop": [0, 0, g.width, g.height], "monitors": self._monitors()}

    # mouse and keys
    def cursor(self) -> tuple[int, int]:
        with self.lock:
            p = self.root.query_pointer()
        return p.root_x, p.root_y

    def move(self, x: int, y: int):
        with self.lock:
            xtest.fake_input(self.d, X.MotionNotify, x=int(x), y=int(y))
            self.d.sync()

    def button(self, which: int, down: bool):
        with self.lock:
            xtest.fake_input(self.d, X.ButtonPress if down else X.ButtonRelease, int(which))
            self.d.sync()

    def wheel(self, notches: int):
        """notches > 0 up, < 0 down: X buttons 4 and 5."""
        button = 4 if notches > 0 else 5
        with self.lock:
            for _ in range(abs(int(notches))):
                xtest.fake_input(self.d, X.ButtonPress, button)
                xtest.fake_input(self.d, X.ButtonRelease, button)
            self.d.sync()

    def press(self, keys, wid: int = 0):
        """keys at once (["ctrl", "a"]); an unknown one: ValueError."""
        combo = "+".join(keysym(k) for k in keys)
        if not combo:
            raise ValueError("no keys")
        done = self._xdotool("key", "--clearmodifiers", combo)
        if done.returncode != 0:
            raise OSError(f"xdotool key {combo}: {done.stderr.strip()[:200]}")

    # the clipboard
    def _clip(self, text: str | None = None) -> str | None:
        for tool in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard"]):
            if not shutil.which(tool[0]):
                continue
            try:
                if text is None:
                    out = subprocess.run(tool + (["-o"] if tool[0] == "xclip" else ["--output"]), env=self.env,
                                         capture_output=True, timeout=5)
                    return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else None
                subprocess.run(tool + (["-i"] if tool[0] == "xclip" else ["--input"]), env=self.env,
                               input=text.encode(), timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return text
            except (OSError, subprocess.SubprocessError):
                continue
        raise OSError("no xclip or xsel to read the page with")

    def clipboard_text(self) -> str | None:
        return self._clip()

    def clipboard_snapshot(self):
        return self._clip()

    def clipboard_restore(self, before):
        if before is not None:
            self._clip(before)

    def clipboard_lock(self):
        return _CLIPBOARD
