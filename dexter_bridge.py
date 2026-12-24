"""The hand for "Do it" (doer.py): Dexter-1 moves the mouse on this X11 screen.

Runs in Dexter's own Python, not in Brepper's: the one of a Dexter install
(github.com/Steelman-Labs/dexter, Apache 2.0) with its client library
(vla_client) plus mss and python-xlib. Brepper starts it per task (setting
do_dexter_python) and talks to it in JSON lines on stdin and stdout:

  {"op": "open", "url": "ws://127.0.0.1:8765/ws"}   -> {"ok": true, "w": 1920, "h": 1080}
  {"op": "frame"}                                    -> {"ok": true, "jpeg": "<base64>"}
  {"op": "point", "instruction": "...", "timeout": 6, "until": "release"|"status"}
                                                     -> {"ok": true, "how": "released", "seconds": 0.4}
      with "aim": true it only shows where it would press: nothing is pressed
      or scrolled                                    -> {"aimed": [x, y, button] (shares of the area) or null}
  {"op": "keys", "keys": ["ctrl", "l"]}              -> {"ok": true}
  {"op": "pointer"}                                  -> {"ok": true, "x": 10, "y": 20, "commanded": [10, 20] | null}
  {"op": "close"}                                    -> {"ok": true}

Anything else on stdout would break that, so logging goes to stderr.
"""
import base64
import contextlib
import fcntl
import io
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import threading
import time

import mss
import numpy as np
from PIL import Image
from Xlib import X
from Xlib import display as xdisplay
from Xlib.ext import xtest

from vla_client.screen import FrameSlot, MouseCommand, PixelFrameSource, ScreenPoint, ScreenStream, StreamFrame
from vla_client.session import EndRule, FixedEndpoint, ThinSession
from vla_protocol import Platform, Rect

FPS = 30.0
READY_S = 60.0
TAKEOVER_PX = 40       # the pointer this far from where Dexter put it: the user took the mouse
# One mouse, one keyboard, any number of tasks (a bridge each, one per
# window): a task acts only while it holds the hand (a lock all bridges
# share), and never while the user is at the mouse. The hand's file keeps
# where the pointer was left; away from there, the user moved it: every task
# waits until it has rested USER_REST_S.
HAND_DIR = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/brepper-{os.getuid()}"
USER_REST_S = 2.0
PAUSE_FILE = os.path.join(HAND_DIR, "brepper-do-pause")    # Brepper: a new task is being said (doer.hand_pause)
PAUSE_MOST_S = 60.0
HOLD_WAIT_S = 20.0     # at most this long for the hand at a time; the task looks again then
# The screen sizes Dexter is served at (dexter_server.config.CAPTURE_SIZES).
# It sees one frame pixel per screen point, as on a laptop: what it works in
# (the window the task was said in, else the monitor) is shown to it at one
# of these sizes, scaled down evenly as little as can be (never up), the rest
# black; where it points is scaled back.
SIZES = ((1366, 768), (1280, 800), (1512, 982), (1024, 768))
# Whether a step changed the screen, and when it is calm again (a page
# loaded): from a grey copy of the area at half its size, where a typed
# word still shows (some hundred points) and a blinking caret hardly (ten).
CHANGED_PX = 20        # this many points of the copy different: changed (one typed digit: ~28)
CALM_S = 0.3           # unchanged this long after a step: calm


def look(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L").reduce(2), dtype=np.int16)


def differs(a: np.ndarray | None, b: np.ndarray | None) -> int:
    """How many points of the two grey copies differ."""
    if a is None or b is None or a.shape != b.shape:
        return 1 << 30
    return int((np.abs(a - b) > 24).sum())


def fit(area: Rect) -> tuple[Rect, float, int, int]:
    """Dexter's view of area: (the view at 0,0, screen pixels per view pixel,
    width and height of the picture in it)."""
    def scale(size):
        return max(1.0, area.w / size[0], area.h / size[1])
    w, h = min(SIZES, key=lambda size: (scale(size), size[0] * size[1]))
    k = scale((w, h))
    return Rect(0, 0, w, h), k, min(w, round(area.w / k)), min(h, round(area.h / k))


# The key names of the Dexter protocol (pynput's) -> xdotool keysyms
KEYSYMS = {
    "enter": "Return", "return": "Return", "tab": "Tab", "esc": "Escape", "escape": "Escape", "backspace": "BackSpace",
    "delete": "Delete", "space": "space", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "page_up": "Prior", "page_down": "Next", "home": "Home", "end": "End",
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "cmd": "super", "super": "super",
}


def keysym(name: str) -> str:
    low = name.strip().lower()
    if low in KEYSYMS:
        return KEYSYMS[low]
    if len(low) == 1:
        return low
    if low.startswith("f") and low[1:].isdigit():
        return low.upper()
    raise ValueError(f"unknown key {name!r}")


def clipboard(display: str, text: str | None = None) -> str | None:
    """The clipboard's text (None: none, or no tool), or with text: set it."""
    env = dict(os.environ, DISPLAY=display)
    for tool in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard"]):
        if not shutil.which(tool[0]):
            continue
        try:
            if text is None:
                out = subprocess.run(tool + (["-o"] if tool[0] == "xclip" else ["--output"]), env=env,
                                     capture_output=True, timeout=5)
                return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else None
            subprocess.run(tool + (["-i"] if tool[0] == "xclip" else ["--input"]), env=env, input=text.encode(),
                           timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return text
        except (OSError, subprocess.SubprocessError):
            continue
    return None


class HandBusy(Exception):
    """The hand did not come within HOLD_WAIT_S (the user at the mouse, or the
    other tasks): the step was not done."""


def paused() -> bool:
    try:
        return time.time() - os.stat(PAUSE_FILE).st_mtime < PAUSE_MOST_S
    except OSError:
        return False


class PageTree:
    """The page's controls (page_tree.js) from a browser: for now over the
    DevTools protocol of a browser started with --remote-debugging-port (the
    test suite); a browser extension can give the same."""
    SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser-extension", "page_tree.js")

    def __init__(self, cdp_port: int):
        self.port = cdp_port
        self.points: dict = {}           # control number -> (x, y) on the screen
        self.boxes: dict = {}            # control number -> (left, top, width, height) on the screen

    def _evaluate(self, expression: str):
        import urllib.request
        from websockets.sync.client import connect
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=3) as r:
            pages = [t for t in json.load(r) if t.get("type") == "page"]
        if not pages:
            return None
        with connect(pages[0]["webSocketDebuggerUrl"], max_size=20_000_000, open_timeout=3) as ws:
            ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                "params": {"expression": expression, "returnByValue": True}}))
            while True:
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("id") == 1:
                    return msg.get("result", {}).get("result", {}).get("value")

    FIND = """((want) => {
      want = want.toLowerCase().replace(/\\s+/g, " ").trim();
      let best = null;
      for (const el of document.querySelectorAll("body *")) {
        if (el.children.length > 3) continue;
        const t = (el.innerText || el.value || el.getAttribute("aria-label") || "").toLowerCase().replace(/\\s+/g, " ").trim();
        if (!t || !t.includes(want)) continue;
        const score = (t === want ? 0 : 1000) + t.length;
        if (!best || score < best[0]) best = [score, el];
      }
      if (!best) return "";
      best[1].scrollIntoView({block: "center", inline: "nearest"});
      return (best[1].innerText || best[1].value || "").trim().slice(0, 80);
    })(%s)"""

    CHOOSE = """((n, want) => {
      const el = document.querySelector(`[data-brepper-id="${n}"]`);
      if (!el || el.tagName !== "SELECT") return "not a dropdown";
      want = want.toLowerCase().trim();
      const opts = [...el.options];
      const o = opts.find(o => o.text.toLowerCase().trim() === want) || opts.find(o => o.text.toLowerCase().includes(want));
      if (!o) return "no such option; there are: " + opts.map(o => o.text.trim()).join(" | ").slice(0, 300);
      el.focus(); el.value = o.value;
      el.dispatchEvent(new Event("input", {bubbles: true})); el.dispatchEvent(new Event("change", {bubbles: true}));
      return "chose " + o.text.trim();
    })(%s, %s)"""

    def choose(self, number: int, option: str) -> str:
        return self._evaluate(self.CHOOSE % (int(number), json.dumps(option))) or ""

    def find(self, text: str) -> str:
        """Scrolls the page, or the list it is in, to text; "" when not there."""
        return self._evaluate(self.FIND % json.dumps(text)) or ""

    def read(self) -> dict:
        with open(self.SCRIPT, encoding="utf-8") as f:
            script = f.read()
        tree = json.loads(self._evaluate(script) or "null") or {}
        where = self._evaluate("JSON.stringify([screenX, screenY, outerWidth, outerHeight, innerWidth, innerHeight])")
        sx, sy, ow, oh, iw, ih = json.loads(where)
        side = max(0, (ow - iw) // 2)
        left, top = sx + side, sy + (oh - ih) - side            # the page's top left on the screen
        dpr = tree.get("dpr") or 1
        self.points = {c["id"]: (round(left + c["x"] * dpr), round(top + c["y"] * dpr))
                       for c in tree.get("controls", [])}
        self.boxes = {c["id"]: (round(left + (c["x"] - c["w"] / 2) * dpr), round(top + (c["y"] - c["h"] / 2) * dpr),
                                round(c["w"] * dpr), round(c["h"] * dpr)) for c in tree.get("controls", [])}
        return tree


class SharedHand:
    """The lock all bridges share, and where the pointer was left (file)."""

    def __init__(self, display: str):
        os.makedirs(HAND_DIR, exist_ok=True)
        tag = display.replace(":", "_")
        self.lock_path = os.path.join(HAND_DIR, f"brepper-do-hand{tag}.lock")
        self.state_path = os.path.join(HAND_DIR, f"brepper-do-hand{tag}.json")
        self.waited = 0.0          # the last held(): how long it waited for the hand

    def _left_at(self):
        try:
            with open(self.state_path) as f:
                d = json.load(f)
            return d["x"], d["y"]
        except (OSError, ValueError, KeyError):
            return None

    def leave(self, x: int, y: int):
        tmp = self.state_path + f".{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump({"x": x, "y": y}, f)
        os.replace(tmp, self.state_path)

    @contextlib.contextmanager
    def held(self, pointer, wait_s: float = HOLD_WAIT_S):
        """The hand, once the user has not touched the mouse for
        USER_REST_S; pointer() -> (x, y). Raises HandBusy after wait_s."""
        begun = time.monotonic()
        end = begun + wait_s
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > end:
                        raise HandBusy("the other tasks kept the mouse") from None
                    time.sleep(0.05)
            try:
                while paused():
                    if time.monotonic() > end:
                        raise HandBusy("a new task is being said")
                    time.sleep(0.1)
                rest = pointer()
                left = self._left_at()
                if left is not None and math.dist(rest, left) > TAKEOVER_PX:
                    still = time.monotonic()           # the user moved it: wait until it rests
                    while time.monotonic() - still < USER_REST_S:
                        if time.monotonic() > end:
                            raise HandBusy("the user is at the mouse")
                        time.sleep(0.1)
                        now = pointer()
                        if math.dist(now, rest) > 3:
                            rest, still = now, time.monotonic()
                self.leave(*rest)
                self.waited = time.monotonic() - begun
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class X11Desktop:
    """The mouse through XTest, keys through xdotool, on DISPLAY; Dexter
    works in one area of the screen (area): the window, else the monitor."""

    def __init__(self, name: str, window: int | None = None) -> None:
        self.name = name
        self.d = xdisplay.Display(name)
        self.root = self.d.screen().root
        self.lock = threading.Lock()
        self.left_down = self.right_down = False
        self.commanded: ScreenPoint | None = None      # where Dexter put the pointer, on the real screen
        self.taken = threading.Event()                 # the user took the mouse during this action: it stops
        self.taken_at: list | None = None              # [pointer x, y, where Dexter had put it x, y]
        self.clicks: list = []                         # [x, y, button] of each press since the step began
        self.aiming = False                            # Dexter only shows the place: no button, no wheel (Hand.point)
        self.ticks = 0                                 # scroll ticks since the step began, + up
        area = self._window_area(window) if window else None
        self.from_window = area is not None
        self.area = area or self._monitor_at(*self._pointer())
        self.view, self.scale, self.pic_w, self.pic_h = fit(self.area)

    def _pointer(self) -> tuple[int, int]:
        p = self.root.query_pointer()
        return p.root_x, p.root_y

    def _monitor_at(self, x: int, y: int) -> Rect:
        """The monitor that holds x, y (the first one when none does)."""
        with mss.MSS(display=self.name) as grab:
            monitors = grab.monitors[1:] or grab.monitors
        for m in monitors:
            if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
                return Rect(m["left"], m["top"], m["width"], m["height"])
        m = monitors[0]
        return Rect(m["left"], m["top"], m["width"], m["height"])

    def _window_area(self, wid: int) -> Rect | None:
        """Where the window shows on its monitor, without the invisible
        shadow a window drawing its own frame has (_GTK_FRAME_EXTENTS); None
        when there is no such window, or too little of it shows."""
        try:
            win = self.d.create_resource_object("window", int(wid))
            g = win.get_geometry()
            origin = self.root.translate_coords(win, 0, 0)
            left = right = top = bottom = 0
            extents = win.get_full_property(self.d.intern_atom("_GTK_FRAME_EXTENTS"), X.AnyPropertyType)
            if extents is not None and len(extents.value) == 4:
                left, right, top, bottom = (int(v) for v in extents.value)
        except Exception:  # noqa: BLE001 - a window gone or never there: the monitor then
            return None
        x, y = origin.x + left, origin.y + top
        w, h = g.width - left - right, g.height - top - bottom
        m = self._monitor_at(x + w // 2, y + h // 2)
        x0, y0 = max(x, m.x), max(y, m.y)
        x1, y1 = min(x + w, m.x + m.w), min(y + h, m.y + m.h)
        if x1 - x0 < 200 or y1 - y0 < 150:
            return None
        return Rect(x0, y0, x1 - x0, y1 - y0)

    def display_rects(self):
        return (self.view,)

    def to_screen(self, p: ScreenPoint) -> ScreenPoint:
        a = self.area
        return ScreenPoint(a.x + min(a.w - 1, max(0, round(p.x * self.scale))),
                           a.y + min(a.h - 1, max(0, round(p.y * self.scale))))

    def list_windows(self):
        return ()

    def screen_position(self) -> ScreenPoint:
        with self.lock:
            p = self.root.query_pointer()
        return ScreenPoint(p.root_x, p.root_y)

    def position(self) -> ScreenPoint:
        """The pointer as Dexter sees it, in its view."""
        with self.lock:
            p = self.root.query_pointer()
        a, v = self.area, self.view
        return ScreenPoint(min(v.w - 1, max(0, round((p.root_x - a.x) / self.scale))),
                           min(v.h - 1, max(0, round((p.root_y - a.y) / self.scale))))

    def apply(self, command: MouseCommand) -> None:
        """Dexter's next move, unless the user took the mouse since its last
        one: then it lets go at once (taken), and moves nothing more."""
        p = self.to_screen(command.position)
        with self.lock:
            if self.taken.is_set():
                return
            if self.commanded is not None:
                now = self.root.query_pointer()
                if math.dist((now.root_x, now.root_y), (self.commanded.x, self.commanded.y)) > TAKEOVER_PX:
                    self.taken_at = [now.root_x, now.root_y, self.commanded.x, self.commanded.y]
                    self.taken.set()
                    self._release()
                    return
            self.commanded = p
            xtest.fake_input(self.d, X.MotionNotify, x=p.x, y=p.y)
            if command.left_down and not self.left_down:
                self.clicks.append([p.x, p.y, 1])
            if command.right_down and not self.right_down:
                self.clicks.append([p.x, p.y, 3])
            self.ticks += command.scroll_ticks or 0
            if self.aiming:                            # known, not pressed: Brepper looks at the place first
                self.left_down, self.right_down = command.left_down, command.right_down
                self.d.sync()
                return
            if command.left_down != self.left_down:
                xtest.fake_input(self.d, X.ButtonPress if command.left_down else X.ButtonRelease, 1)
                self.left_down = command.left_down
            if command.right_down != self.right_down:
                xtest.fake_input(self.d, X.ButtonPress if command.right_down else X.ButtonRelease, 3)
                self.right_down = command.right_down
            if command.scroll_ticks:
                button = 4 if command.scroll_ticks > 0 else 5        # positive: up
                for _ in range(abs(command.scroll_ticks)):
                    xtest.fake_input(self.d, X.ButtonPress, button)
                    xtest.fake_input(self.d, X.ButtonRelease, button)
            self.d.sync()

    def release_all(self) -> None:
        with self.lock:
            self._release()

    def _release(self) -> None:
        for down, button in ((self.left_down, 1), (self.right_down, 3)):
            if down and not self.aiming:
                xtest.fake_input(self.d, X.ButtonRelease, button)
        self.left_down = self.right_down = False
        self.d.sync()

    def type_text(self, text: str) -> None:
        subprocess.run(["xdotool", "type", "--delay", "8", "--", text], check=True, timeout=60,
                       env=dict(os.environ, DISPLAY=self.name))

    def press_keys(self, keys) -> None:
        subprocess.run(["xdotool", "key", "--clearmodifiers", "+".join(keysym(k) for k in keys)], check=True,
                       timeout=10, env=dict(os.environ, DISPLAY=self.name))


class X11Stream(ScreenStream):
    """The desktop's area at up to FPS, as BGRA pixels in the size of its
    view (the picture top left, the rest black), from its own thread."""

    def __init__(self, name: str, desktop: X11Desktop) -> None:
        self.name = name
        self.desktop = desktop
        self.slot: FrameSlot | None = None
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self, display: Rect) -> None:
        self.stopped.clear()
        self.slot = FrameSlot(display)
        self.thread = threading.Thread(target=self._run, args=(display,), daemon=True)
        self.thread.start()
        self.slot.wait_for_first(5.0)

    def _run(self, display: Rect) -> None:
        try:
            with mss.MSS(display=self.name) as grab:
                a, d = self.desktop.area, self.desktop
                area = {"left": a.x, "top": a.y, "width": a.w, "height": a.h}
                while not self.stopped.is_set():
                    started = time.monotonic()
                    pixels = np.array(grab.grab(area), dtype=np.uint8)
                    # X11 leaves the fourth byte at 0 on most screens: as alpha,
                    # scaling would multiply every colour by it, a black picture.
                    pixels[:, :, 3] = 255
                    if (a.w, a.h) != (d.pic_w, d.pic_h):
                        image = Image.fromarray(pixels)       # read as RGBA, BGRA really: scaling keeps the order
                        pixels = np.asarray(image.resize((d.pic_w, d.pic_h), Image.BILINEAR, reducing_gap=2.0))
                    if (d.pic_w, d.pic_h) != (display.w, display.h):
                        canvas = np.zeros((display.h, display.w, 4), dtype=np.uint8)
                        canvas[: d.pic_h, : d.pic_w] = pixels
                        pixels = canvas
                    self.slot.put(pixels, started)
                    self.stopped.wait(max(0.0, 1.0 / FPS - (time.monotonic() - started)))
        except BaseException as error:  # noqa: BLE001 - handed to the reader of the slot
            if self.slot is not None:
                self.slot.fail(error)

    def latest(self) -> StreamFrame:
        if self.slot is None:
            raise RuntimeError("the screen stream is not started")
        return self.slot.get()

    def stop(self) -> None:
        self.stopped.set()
        if self.thread is not None:
            self.thread.join(2.0)


class Hand:
    def __init__(self, display_name: str) -> None:
        self.name = display_name
        self.desktop: X11Desktop | None = None
        self.frames: PixelFrameSource | None = None
        self.session: ThinSession | None = None
        self.seen: np.ndarray | None = None        # the area as the planner last saw it, small and grey
        self.hand = SharedHand(display_name)
        self.window: int | None = None
        self._held = None                         # grab: the hand held across requests
        self.tree: PageTree | None = None

    def controls(self) -> dict:
        """The page's controls as lines for the planner ({} without a tree)."""
        if self.tree is None:
            return {}
        try:
            tree = self.tree.read()
        except Exception as e:  # noqa: BLE001 - no tree this time: the planner goes by the picture
            return {"error": str(e)[:200]}
        lines = []
        for c in tree.get("controls", []):
            state = f" ({', '.join(c['state'])})" if c.get("state") else ""
            lines.append(f"[{c['id']}] {c['kind']} \"{c['name']}\"{state}")
        return {"lines": lines, "below": tree.get("below", 0)}

    def click_control(self, number: int) -> dict:
        """A click right on control number (from the last controls())."""
        at = self.tree.points.get(int(number)) if self.tree else None
        if at is None:
            return {"how": "no such control"}
        return self.click_at(*at)

    def hover_at(self, x: int, y: int) -> dict:
        """The pointer onto x, y without a click (the page then says where it sees it)."""
        d = self.desktop
        try:
            with self.hand.held(self._pointer):
                with d.lock:
                    xtest.fake_input(d.d, X.MotionNotify, x=int(x), y=int(y))
                    d.d.sync()
                time.sleep(0.06)
                with d.lock:                       # a second small move: the page gets a mousemove for sure
                    xtest.fake_input(d.d, X.MotionNotify, x=int(x) + 1, y=int(y))
                    xtest.fake_input(d.d, X.MotionNotify, x=int(x), y=int(y))
                    d.d.sync()
                self.hand.leave(int(x), int(y))
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "moved"}

    def click_share(self, fx: float, fy: float, button: int = 1, double: bool = False) -> dict:
        """A click at a share (0..1) of the area: a place the planner found
        on the picture of it."""
        a = self.desktop.area
        fx, fy = min(max(float(fx), 0.0), 1.0), min(max(float(fy), 0.0), 1.0)
        return self.click_at(round(a.x + fx * (a.w - 1)), round(a.y + fy * (a.h - 1)), button, double)

    def wheel(self, fx: float, fy: float, ticks: int) -> dict:
        """The mouse wheel over a share (0..1) of the area: ticks > 0 up,
        < 0 down."""
        a, d = self.desktop.area, self.desktop
        at = (round(a.x + min(max(float(fx), 0.0), 1.0) * (a.w - 1)), round(a.y + min(max(float(fy), 0.0), 1.0) * (a.h - 1)))
        try:
            with self.hand.held(self._pointer):
                with d.lock:
                    xtest.fake_input(d.d, X.MotionNotify, x=at[0], y=at[1])
                    d.d.sync()
                time.sleep(0.08)
                for _ in range(abs(int(ticks))):
                    with d.lock:
                        button = 4 if ticks > 0 else 5
                        xtest.fake_input(d.d, X.ButtonPress, button)
                        xtest.fake_input(d.d, X.ButtonRelease, button)
                        d.d.sync()
                    time.sleep(0.03)
                self.hand.leave(*at)
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "scrolled", "at": list(at)}

    def click_at(self, x: int, y: int, button: int = 1, double: bool = False) -> dict:
        """A left click right at x, y on the screen (a control the browser
        said is there), with the shared hand."""
        at = (int(x), int(y))
        d = self.desktop
        try:
            with self.hand.held(self._pointer):
                with d.lock:
                    xtest.fake_input(d.d, X.MotionNotify, x=at[0], y=at[1])
                    d.d.sync()
                time.sleep(0.12)
                for _ in range(2 if double else 1):
                    with d.lock:
                        xtest.fake_input(d.d, X.ButtonPress, int(button))
                        xtest.fake_input(d.d, X.ButtonRelease, int(button))
                        d.d.sync()
                    time.sleep(0.06)
                self.hand.leave(*at)
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "clicked", "at": list(at)}

    def choose(self, number: int, option: str) -> dict:
        if self.tree is None:
            return {"how": "no page tree here"}
        try:
            return {"how": self.tree.choose(number, option)}
        except Exception as e:  # noqa: BLE001
            return {"how": f"failed ({str(e)[:100]})"}

    def find(self, text: str) -> dict:
        if self.tree is None:
            return {"how": "no page tree here"}
        try:
            found = self.tree.find(text)
        except Exception as e:  # noqa: BLE001
            return {"how": f"failed ({str(e)[:100]})"}
        return {"how": f"scrolled to \"{found}\"" if found else "not on the page"}

    def drag(self, points, number=None, box=None, absolute=False, drop=False, even="") -> dict:
        """The left button held along points (each [x, y] from 0 to 1) in
        control number's box, else in the window: to draw, or drag what has
        no name to point at."""
        d = self.desktop
        if box is None and self.tree and number is not None:
            box = self.tree.boxes.get(int(number))
        left, top, width, height = box or (d.area.x, d.area.y, d.area.w, d.area.h)
        if absolute:                       # points on the screen (from the page's tree), not shares of a box
            path = [(int(x), int(y)) for x, y in points]
        else:
            path = [(round(left + min(max(float(x), 0.0), 1.0) * (width - 1)),
                     round(top + min(max(float(y), 0.0), 1.0) * (height - 1))) for x, y in points]
        if len(path) < 2:
            return {"how": "needs two points or more"}
        if even and len(path) == 2:                # a circle is one: equal sides (screen_hand.evened, which cannot be imported here)
            (x0, y0), (x1, y1) = path
            side = min(abs(x1 - x0), abs(y1 - y0))
            if even == "square" and side:
                path[1] = x0 + (side if x1 >= x0 else -side), y0 + (side if y1 >= y0 else -side)
            elif even == "line" and side <= 0.2 * max(abs(x1 - x0), abs(y1 - y0)):
                path[1] = (x1, y0) if abs(y1 - y0) == side else (x0, y1)
        try:
            with self.hand.held(self._pointer):
                def move(x, y):
                    with d.lock:
                        xtest.fake_input(d.d, X.MotionNotify, x=x, y=y)
                        d.d.sync()
                move(*path[0])
                time.sleep(0.08)
                with d.lock:
                    xtest.fake_input(d.d, X.ButtonPress, 1)
                    d.d.sync()
                for (x0, y0), (x1, y1) in zip(path, path[1:]):
                    steps = max(2, int(math.dist((x0, y0), (x1, y1)) // 12))
                    for i in range(1, steps + 1):
                        move(round(x0 + (x1 - x0) * i / steps), round(y0 + (y1 - y0) * i / steps))
                        time.sleep(0.008)
                if absolute or drop:               # a card dropped on a place: the page sees it over the place first
                    time.sleep(0.12)
                    move(path[-1][0] + 1, path[-1][1] + 1)
                    time.sleep(0.12)
                with d.lock:
                    xtest.fake_input(d.d, X.ButtonRelease, 1)
                    d.d.sync()
                self.hand.leave(*path[-1])
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "dragged", "from": list(path[0]), "to": list(path[-1])}

    def open(self, url: str, window: int | None = None, tree_cdp: int | None = None) -> dict:
        """window: the X window the task was said in; Dexter and the
        planner see only it (else the monitor the pointer is on)."""
        self.desktop = X11Desktop(self.name, window)
        self.window = int(window) if window else None
        self.tree = PageTree(int(tree_cdp)) if tree_cdp else None
        self.frames = PixelFrameSource(X11Stream(self.name, self.desktop), quality=70)
        self.session = ThinSession(FixedEndpoint(url, None), self.desktop, self.frames, Platform.LINUX, "brepper")
        self.session.open()
        end = time.monotonic() + READY_S
        while time.monotonic() < end:
            phase = self.session.state().phase.value
            if phase == "ready":
                d = self.desktop
                return {"w": d.view.w, "h": d.view.h, "area": [d.area.x, d.area.y, d.area.w, d.area.h],
                        "window": d.from_window,
                        "scale": round(d.scale, 2)}
            if phase in ("failed", "closed"):
                raise RuntimeError(self.session.state().shown())
            time.sleep(0.1)
        raise RuntimeError(f"Dexter at {url} was not ready within {READY_S:.0f} s")

    def frame(self, max_w: int = 0) -> dict:
        """The area as JPEG for the planner: from the screen itself, not
        Dexter's smaller view, so its text stays readable; at most max_w
        wide (fewer tokens)."""
        a = self.desktop.area
        with mss.MSS(display=self.desktop.name) as grab:
            shot = grab.grab({"left": a.x, "top": a.y, "width": a.w, "height": a.h})
        image = Image.frombytes("RGB", shot.size, shot.rgb)
        self.seen = look(image)
        if max_w and image.width > max_w:
            image = image.resize((max_w, round(image.height * max_w / image.width)), Image.LANCZOS)
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=80)
        return {"jpeg": base64.b64encode(out.getvalue()).decode()}

    def settle(self, least_s: float, most_s: float) -> dict:
        """After a step: waits least_s, then until the area is calm (CALM_S
        unchanged, most_s in all); changed: it differs from the frame the
        planner saw last."""
        a = self.desktop.area
        box = {"left": a.x, "top": a.y, "width": a.w, "height": a.h}
        started = time.monotonic()
        with mss.MSS(display=self.desktop.name) as grab:
            def now():
                shot = grab.grab(box)
                return look(Image.frombytes("RGB", shot.size, shot.rgb))
            last, calm_since = now(), time.monotonic()
            while time.monotonic() - started < most_s:
                time.sleep(0.1)
                current = now()
                if differs(current, last) > CHANGED_PX:
                    calm_since = time.monotonic()
                last = current
                if time.monotonic() - started >= least_s and time.monotonic() - calm_since >= CALM_S:
                    break
        change = differs(last, self.seen)
        return {"changed": change > CHANGED_PX, "points": min(change, 10 ** 7),
                "waited": round(time.monotonic() - started, 2)}

    def _activate(self):
        """The task's window gets the keyboard, if another task clicked
        elsewhere since; already there, nothing is touched (focus taken and
        given back would lose the field's cursor for a moment)."""
        if not (self.window and self.desktop.from_window):
            return
        env = dict(os.environ, DISPLAY=self.name)

        def xdotool(*args):
            return subprocess.run(["xdotool", *args], timeout=2, env=env, capture_output=True, text=True)
        try:
            if str(self.window) in (xdotool("getactivewindow").stdout.strip(), xdotool("getwindowfocus").stdout.strip()):
                return
        except (OSError, subprocess.SubprocessError):
            pass
        for how in (["windowactivate", "--sync"], ["windowfocus", "--sync"]):    # without a window manager: focus
            try:
                if xdotool(*how, str(self.window)).returncode == 0:
                    time.sleep(0.2)               # the page puts the cursor back into its field
                    return
            except (OSError, subprocess.SubprocessError):
                continue

    def _pointer(self):
        p = self.desktop.screen_position()
        return p.x, p.y

    def _hand(self):
        """The hand for one request: already held (grab), or taken now."""
        return contextlib.nullcontext() if self._held is not None else self.hand.held(self._pointer)

    def ring(self, jpeg: str, fx: float, fy: float) -> dict:
        """jpeg with a red ring at a share (fx, fy) of it: where a click would
        go, for the planner to check."""
        from PIL import ImageDraw
        image = Image.open(io.BytesIO(base64.b64decode(jpeg))).convert("RGB")
        draw = ImageDraw.Draw(image)
        cx, cy = fx * image.width, fy * image.height
        r = max(10, image.width // 120)
        for k, colour in ((r + 2, (255, 255, 255)), (r, (230, 0, 0)), (r - 2, (230, 0, 0))):
            draw.ellipse([cx - k, cy - k, cx + k, cy + k], outline=colour, width=2)
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=85)
        return {"jpeg": base64.b64encode(out.getvalue()).decode()}

    def point(self, instruction: str, timeout: float, until: str, aim: bool = False) -> dict:
        """One pointer action, once this task has the hand and the user is
        not at the mouse (busy: not done). The user moving the mouse during
        it ends it at once (taken); the task goes on after. aim: Dexter
        presses nothing, the answer says where it would have (aimed)."""
        rule = EndRule.STATUS if until == "status" else EndRule.RELEASE
        d = self.desktop
        try:
            with self.hand.held(self._pointer):
                d.taken.clear()
                d.taken_at, d.commanded, d.clicks, d.ticks = None, None, [], 0
                d.aiming = bool(aim)
                try:
                    end = self.session.play_pointer(instruction, None, float(timeout), d.taken, rule)
                finally:
                    if d.aiming:
                        d.release_all()                # forgets what it thinks it holds down
                    d.aiming = False
                taken = d.taken.is_set()
                if not taken:
                    self.hand.leave(*self._pointer())
        except HandBusy as busy:
            return {"how": "not done", "seconds": 0.0, "busy": str(busy)}
        x, y, button = d.clicks[0] if d.clicks else (0, 0, 0)
        a = d.area
        inside = button and a.x <= x < a.x + a.w and a.y <= y < a.y + a.h
        return {"aimed": [(x - a.x) / max(1, a.w - 1), (y - a.y) / max(1, a.h - 1), button] if aim and inside else None,
                "how": end.how.value, "seconds": end.seconds, "taken": taken, "taken_at": d.taken_at,
                "clicks": d.clicks[:20], "ticks": d.ticks, "waited": round(self.hand.waited, 2)}

    def keys(self, keys) -> dict:
        try:
            with self._hand():
                self._activate()
                self.desktop.press_keys(keys)
        except HandBusy as busy:
            return {"busy": str(busy)}
        return {}

    def grab(self) -> dict:
        """The hand for what Brepper types itself, until let_go."""
        if self._held is None:
            held = self.hand.held(self._pointer)
            try:
                held.__enter__()
            except HandBusy as busy:
                return {"busy": str(busy)}
            self._held = held
            self._activate()
            return {"waited": round(self.hand.waited, 2)}
        return {}

    def let_go(self) -> dict:
        if self._held is not None:
            held, self._held = self._held, None
            held.__exit__(None, None, None)
        return {}

    def page_text(self) -> dict:
        """All the text of the page in the window: select all, copy, read
        the clipboard (xclip or xsel); what it held before goes back."""
        try:
            with self._hand():
                self._activate()
                before = clipboard(self.name)
                self.desktop.press_keys(["ctrl", "a"])
                self.desktop.press_keys(["ctrl", "c"])
                time.sleep(0.3)
                text = clipboard(self.name) or ""
                if before is not None and before != text:
                    clipboard(self.name, before)
        except HandBusy as busy:
            return {"text": "", "busy": str(busy)}
        return {"text": text if text != before else ""}

    def pointer(self) -> dict:
        """Where the pointer is and where Dexter last put it, both on the real
        screen: apart, the user took the mouse."""
        if self.desktop is None:
            return {"x": 0, "y": 0, "commanded": None}
        p = self.desktop.screen_position()
        c = self.desktop.commanded
        return {"x": p.x, "y": p.y, "commanded": None if c is None else [c.x, c.y]}

    def close(self) -> dict:
        self.let_go()
        if self.desktop is not None:
            self.desktop.release_all()
        if self.session is not None:
            self.session.close()
            self.session = None
        return {}


def main() -> int:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    name = os.environ.get("DISPLAY") or ":0"
    hand = Hand(name)
    for line in sys.stdin:
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "open":
                out = hand.open(req["url"], req.get("window"), req.get("tree_cdp"))
            elif op == "controls":
                out = hand.controls()
            elif op == "click_control":
                out = hand.click_control(req["number"])
            elif op == "choose":
                out = hand.choose(req["number"], req["option"])
            elif op == "find":
                out = hand.find(req["text"])
            elif op == "drag":
                out = hand.drag(req["points"], req.get("number"), req.get("box"), bool(req.get("absolute")),
                                bool(req.get("drop")))
            elif op == "hover_at":
                out = hand.hover_at(req["x"], req["y"])
            elif op == "click_at":
                out = hand.click_at(req["x"], req["y"])
            elif op == "frame":
                out = hand.frame(int(req.get("max_w") or 0))
            elif op == "point":
                out = hand.point(req["instruction"], req.get("timeout", 6), req.get("until", "release"), bool(req.get("aim")))
            elif op == "wheel":
                out = hand.wheel(req["fx"], req["fy"], req["ticks"])
            elif op == "click_share":
                out = hand.click_share(req["fx"], req["fy"], req.get("button", 1), bool(req.get("double")))
            elif op == "ring":
                out = hand.ring(req["jpeg"], req["fx"], req["fy"])
            elif op == "settle":
                out = hand.settle(float(req.get("least_s", 0.5)), float(req.get("most_s", 2.5)))
            elif op == "page_text":
                out = hand.page_text()
            elif op == "grab":
                out = hand.grab()
            elif op == "let_go":
                out = hand.let_go()
            elif op == "keys":
                out = hand.keys(req["keys"])
            elif op == "pointer":
                out = hand.pointer()
            elif op == "close":
                hand.close()
                print(json.dumps({"ok": True}), flush=True)
                return 0
            else:
                raise ValueError(f"unknown op {op!r}")
            print(json.dumps(dict(out, ok=True)), flush=True)
        except Exception as error:  # noqa: BLE001 - each request says what went wrong
            print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}), flush=True)
    hand.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
