"""The hand of "Do it" for what only the picture shows, in Brepper's own
process: the planner finds where to click on the picture
(doer.Planner.locate); this module looks at the window and moves the real
mouse and keyboard, with the same operations as dexter_bridge.py
(call(op, **args) -> dict). What differs per system is a desk:
win_hand.Win32 (GDI, SendInput) or x11_hand.X11 (XTest, xdotool). JPEGs and
the red ring are drawn with Qt.

One mouse, one keyboard: a task acts only while it holds the hand (a lock in
this process), and only while still() says that it goes on, which is asked
right before every press: the person's own mouse or key ends it there, also
in the middle of a drag. own() is around everything it moves or presses, so
the the watch that looks for the person does not take it for theirs. free(x, y)
is asked before a press (free(x, y, x2, y2) before a drag): "" or why it would
hit another window."""
from __future__ import annotations

import base64
import contextlib
import math
import sys
import threading
import time

import numpy as np
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen

TAKEOVER_PX = 40       # the pointer this far from where a task left it: the user moved it
USER_REST_S = 2.0
HOLD_WAIT_S = 20.0     # at most this long for the hand at a time
PAUSE_MOST_S = 60.0    # a pause file older than this is left over
CHANGED_PX = 20        # this many points of the grey half-size copy different: changed
CALM_S = 0.3           # unchanged this long after a step: calm
JPEG_QUALITY = 80


def evened(start, end, kind) -> tuple:
    """The end of a stroke so that a circle is one: the planner gives shares
    of the picture, and a share of its width is not one of its height.
    "square": both sides as long as the shorter one; "line": quite level or
    quite upright, when it nearly is."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    if kind == "square":
        side = min(abs(dx), abs(dy))
        return (start[0] + (side if dx >= 0 else -side), start[1] + (side if dy >= 0 else -side)) if side else end
    if abs(dy) <= abs(dx) * 0.2:
        return end[0], start[1]
    return (start[0], end[1]) if abs(dx) <= abs(dy) * 0.2 else end


class HandBusy(Exception):
    """The hand could not be had: the user at the mouse, or other tasks."""


# -- pictures with Qt ---------------------------------------------------------

def jpeg_of(image: QImage, max_w: int = 0) -> str:
    if max_w and image.width() > max_w:
        image = image.scaledToWidth(max_w, Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "JPEG", JPEG_QUALITY)
    buf.close()
    return base64.b64encode(bytes(data)).decode()


def grey(image: QImage) -> np.ndarray:
    """A grey copy at half size, to tell whether the screen changed."""
    small = image.scaled(max(1, image.width() // 2), max(1, image.height() // 2),
                         Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    small = small.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h, stride = small.width(), small.height(), small.bytesPerLine()
    ptr = small.constBits()
    ptr.setsize(stride * h)
    return np.frombuffer(bytes(ptr), dtype=np.uint8).reshape(h, stride)[:, :w].astype(np.int16)


def differs(a, b) -> int:
    if a is None or b is None or a.shape != b.shape:
        return 1 << 30
    return int((np.abs(a - b) > 24).sum())


def ring(jpeg_b64: str, fx: float, fy: float) -> str:
    """jpeg with a red ring at a share (fx, fy) of it: where a click would go."""
    image = QImage.fromData(base64.b64decode(jpeg_b64), "JPEG").convertToFormat(QImage.Format.Format_RGB32)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    centre = QPointF(fx * image.width(), fy * image.height())
    r = max(16, image.width() // 80)              # wide enough to read a sign inside it ("x" on a calculator)
    for k, colour in ((r + 2, QColor(255, 255, 255)), (r, QColor(230, 0, 0)), (r - 2, QColor(230, 0, 0))):
        p.setPen(QPen(colour, 2))
        p.drawEllipse(centre, k, k)
    p.end()
    return jpeg_of(image)


# -- the hand -----------------------------------------------------------------

_HAND = threading.Lock()          # one mouse for all tasks
_LEFT_AT: list = [None]           # where a task last left the pointer


def paused() -> bool:
    """Brepper: a new task is being said (doer.hand_pause)."""
    try:
        import doer
        return time.time() - doer.PAUSE_FILE.stat().st_mtime < PAUSE_MOST_S
    except (OSError, ImportError):
        return False


class ScreenHand:
    """doer's hand on a desk (win_hand.Win32, x11_hand.X11). pointer_model
    False: there is no Dexter to aim; doer finds every place itself."""
    pointer_model = False

    def __init__(self, desk, still=None, own=None, free=None):
        self.desk = desk
        self.still = still or (lambda: True)
        self.own = own or contextlib.nullcontext
        self.free = free or (lambda *at: "")
        self.shows = lambda: True     # may its window come to the front only to be looked at? (pc_place.Turns)
        self.area = None              # (x, y, w, h) on the screen: the window, else the monitor
        self.hwnd = 0
        self.seen = None              # grey copy of the last frame the planner saw
        self.waited = 0.0
        self._held = None
        self.opened: dict = {}        # what open found (the trace keeps it)

    def call(self, op: str, wait: float = 0, **args) -> dict:
        import doer
        fn = getattr(self, "op_" + op, None)
        if fn is None:
            return {"how": f"{op} is not done by this hand"}
        try:
            return fn(**args)
        except (OSError, ValueError, TypeError) as e:     # as the bridge says it: the step failed, the task goes on
            raise doer.BridgeError(f"{op}: {e}") from e

    def close(self):
        self.op_let_go()

    # the shared hand
    @contextlib.contextmanager
    def _hand(self, wait_s: float = HOLD_WAIT_S):
        begun = time.monotonic()
        end = begun + wait_s
        self._go_on()
        if not _HAND.acquire(timeout=wait_s):
            raise HandBusy("the other tasks kept the mouse")
        try:
            while paused():
                self._go_on()
                if time.monotonic() > end:
                    raise HandBusy("a new task is being said")
                time.sleep(0.1)
            rest = self.desk.cursor()
            left = _LEFT_AT[0]
            if left is not None and math.dist(rest, left) > TAKEOVER_PX:
                still = time.monotonic()            # the user moved it: wait until it rests
                while time.monotonic() - still < USER_REST_S:
                    self._go_on()
                    if time.monotonic() > end:
                        raise HandBusy("the user is at the mouse")
                    time.sleep(0.1)
                    now = self.desk.cursor()
                    if math.dist(now, rest) > 3:
                        rest, still = now, time.monotonic()
            _LEFT_AT[0] = rest
            self.waited = time.monotonic() - begun
            yield
        finally:
            _HAND.release()

    def _go_on(self):
        """HandBusy once the task is over or the person has taken over."""
        if not self.still():
            raise HandBusy("stopped")

    def _there(self, x: int, y: int, slack: int = 6):
        """The pointer is still where it was put, else the person has it. Tells
        also while own() is around our own moves, when the watch looks away."""
        at = self.desk.cursor()
        if math.dist(at, (x, y)) > slack:
            _LEFT_AT[0] = (int(x), int(y))
            raise HandBusy("the user is at the mouse")
        self._go_on()

    def _aim(self, x: int, y: int, *to):
        """The pointer to x, y, where nothing but the task's window may lie
        (nor at to, where a drag ends)."""
        why = self.free(x, y, *to)
        if why:
            raise HandBusy(why)
        self._go_on()
        self.desk.move(x, y)

    def _use(self):
        """The hand for one request: already held (grab), or taken now."""
        return contextlib.nullcontext() if self._held is not None else self._hand()

    def _front(self):
        """The task's window in front, else HandBusy: keys would go to another program."""
        if not self.desk.activate(self.hwnd):
            raise HandBusy("its window could not be brought to the front")

    def _show(self):
        """The task's window in front before the hand looks or clicks: a
        window over it (the user's, another task's) would be seen and
        clicked instead. Best effort: where the desktop refuses, as it shows."""
        try:
            self.desk.activate(self.hwnd)
        except OSError:
            pass

    def _leave(self, x: int, y: int):
        _LEFT_AT[0] = (int(x), int(y))

    def _at_share(self, fx: float, fy: float) -> tuple[int, int]:
        x, y, w, h = self.area
        return (round(x + min(max(float(fx), 0.0), 1.0) * (w - 1)),
                round(y + min(max(float(fy), 0.0), 1.0) * (h - 1)))

    # looking
    def op_open(self, url: str = "", window=None, tree_cdp=None) -> dict:
        self.hwnd = int(window or 0) or self.desk.foreground()
        with _HAND:
            _LEFT_AT[0] = None        # where an earlier task left the pointer says nothing any more
        self.area = self.desk.window_rect(self.hwnd)
        from_window = self.area is not None
        if not from_window:
            self.area = self.desk.monitor_at(*self.desk.cursor())
        x, y, w, h = self.area
        self.opened = {"ok": True, "area": [x, y, w, h], "window": from_window, "w": w, "h": h, "scale": 1.0,
                       "dip": self.desk.scale(self.hwnd) if from_window else 1.0}
        try:
            self.opened.update(self.desk.describe(self.hwnd if from_window else 0))
        except (OSError, AttributeError, ValueError):
            pass
        return self.opened

    def _shot(self) -> QImage:
        if self.hwnd and self.desk.window_rect(self.hwnd):
            self.area = self.desk.window_rect(self.hwnd)       # the window may have been moved
            own = getattr(self.desk, "grab_window", None)      # without what lies over it (Brepper's answer window)
            if own is not None:
                return own(self.hwnd, self.area)
        return self.desk.grab(*self.area)

    def op_frame(self, max_w: int = 0) -> dict:
        try:
            with self._use():
                if self.shows():
                    self._show()
                image = self._shot()
        except HandBusy:                        # the others or the user kept the mouse: as it shows
            image = self._shot()
        self.seen = grey(image)
        return {"jpeg": jpeg_of(image, max_w)}

    def op_settle(self, least_s: float = 0.0, most_s: float = 3.0) -> dict:
        started = time.monotonic()
        last, calm_since = grey(self._shot()), time.monotonic()
        while time.monotonic() - started < most_s and self.still():
            time.sleep(0.1)
            current = grey(self._shot())
            if differs(current, last) > CHANGED_PX:
                calm_since = time.monotonic()
            last = current
            if time.monotonic() - started >= least_s and time.monotonic() - calm_since >= CALM_S:
                break
        change = differs(last, self.seen)
        return {"changed": change > CHANGED_PX, "points": min(change, 10 ** 7),
                "waited": round(time.monotonic() - started, 2)}

    def op_same(self, at=None) -> dict:
        """Does the window still show what the planner saw last? at: around
        that place only (a clock or a film elsewhere is of no matter)."""
        now, seen = grey(self._shot()), self.seen
        if seen is None or now.shape != seen.shape:
            return {"same": False}
        most = 0.02 * now.size
        if at is not None:
            h, w = now.shape
            x, y = int(at[0] * w), int(at[1] * h)
            box = slice(max(0, y - 40), y + 40), slice(max(0, x - 60), x + 60)
            now, seen = now[box], seen[box]
            most = 0.1 * now.size
        return {"same": differs(now, seen) <= most}

    def op_controls(self) -> dict:
        return {}                                 # the page's controls come from the browser extension (TreeHand)

    def op_ring(self, jpeg: str, fx: float, fy: float) -> dict:
        return {"jpeg": ring(jpeg, fx, fy)}

    def op_pointer(self) -> dict:
        x, y = self.desk.cursor()
        return {"x": x, "y": y, "commanded": None if _LEFT_AT[0] is None else list(_LEFT_AT[0])}

    def op_point(self, **args) -> dict:
        return {"how": "not done: no pointer model on Windows"}

    # the mouse
    def op_click_at(self, x: int, y: int, button: int = 1, double: bool = False) -> dict:
        at = (int(x), int(y))
        try:
            with self._hand(), self.own():
                self._show()
                self._aim(*at)
                time.sleep(0.12)
                self._there(*at)
                for _ in range(2 if double else 1):
                    self.desk.button(int(button), True)
                    self.desk.button(int(button), False)
                    time.sleep(0.06)
                self._leave(*at)
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "clicked", "at": list(at), "waited": round(self.waited, 2)}

    def op_click_share(self, fx: float, fy: float, button: int = 1, double: bool = False) -> dict:
        return self.op_click_at(*self._at_share(fx, fy), button, double)

    def op_hover_at(self, x: int, y: int) -> dict:
        try:
            with self._hand(), self.own():
                self._show()
                self._aim(int(x), int(y))
                time.sleep(0.06)
                self.desk.move(int(x) + 1, int(y))          # a second small move: the page gets a mousemove for sure
                self.desk.move(int(x), int(y))
                self._leave(int(x), int(y))
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "moved"}

    def op_hover_share(self, fx: float, fy: float) -> dict:
        return self.op_hover_at(*self._at_share(fx, fy))

    def op_wheel(self, fx: float, fy: float, ticks: int) -> dict:
        at = self._at_share(fx, fy)
        try:
            with self._hand(), self.own():
                self._show()
                self._aim(*at)
                time.sleep(0.08)
                for _ in range(abs(int(ticks))):
                    self._there(*at)
                    self.desk.wheel(1 if ticks > 0 else -1)
                    time.sleep(0.03)
                self._leave(*at)
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "scrolled", "at": list(at)}

    def op_drag(self, points, number=None, box=None, absolute=False, drop=False, even="") -> dict:
        if absolute:
            path = [(int(x), int(y)) for x, y in points]
        else:
            left, top, width, height = box or self.area
            path = [(round(left + min(max(float(x), 0.0), 1.0) * (width - 1)),
                     round(top + min(max(float(y), 0.0), 1.0) * (height - 1))) for x, y in points]
        if len(path) < 2:
            return {"how": "needs two points or more"}
        if even and len(path) == 2:
            path = [path[0], evened(*path, even)]
        try:
            with self._hand(), self.own():
                self._show()
                self._aim(*path[0], *path[-1])
                time.sleep(0.08)
                self._there(*path[0])
                self.desk.button(1, True)
                try:
                    for (x0, y0), (x1, y1) in zip(path, path[1:]):
                        steps = max(2, int(math.dist((x0, y0), (x1, y1)) // 12))
                        for i in range(1, steps + 1):
                            x, y = round(x0 + (x1 - x0) * i / steps), round(y0 + (y1 - y0) * i / steps)
                            self.desk.move(x, y)
                            time.sleep(0.008)
                            self._there(x, y)
                            if self._other_key():
                                raise HandBusy("the user pressed a key")
                    if absolute or drop:                   # a card dropped on a place: the page sees it over the place first
                        time.sleep(0.12)
                        self.desk.move(path[-1][0] + 1, path[-1][1] + 1)
                        time.sleep(0.12)
                        self._there(path[-1][0] + 1, path[-1][1] + 1)
                except HandBusy:
                    # Half way with something in the hand: Esc takes a drag back; let go alone would drop it here.
                    with contextlib.suppress(OSError, ValueError):
                        self.desk.press(["esc"], self.hwnd)
                    raise
                finally:
                    self.desk.button(1, False)
                self._leave(*path[-1])
        except HandBusy as busy:
            return {"how": "not done", "busy": str(busy)}
        return {"how": "dragged", "from": list(path[0]), "to": list(path[-1])}

    def _other_key(self) -> bool:
        """Is a key held down while the hand drags? It presses none then."""
        held = getattr(self.desk, "keys_held", None)
        return bool(held and held())

    # the keyboard
    def op_keys(self, keys) -> dict:
        try:
            with self._use(), self.own():
                self._front()
                self._go_on()
                self.desk.press(keys, self.hwnd)    # an unknown key: ValueError, a failed step (call)
        except HandBusy as busy:
            return {"busy": str(busy)}
        return {}

    def op_grab(self) -> dict:
        """The hand for what Brepper types itself, until let_go."""
        if self._held is None:
            held = self._hand()
            try:
                held.__enter__()
            except HandBusy as busy:
                return {"busy": str(busy)}
            self._held = held
            try:
                self._front()
            except HandBusy as busy:
                self.op_let_go()
                return {"busy": str(busy)}
            return {"waited": round(self.waited, 2)}
        return {}

    def op_let_go(self) -> dict:
        if self._held is not None:
            held, self._held = self._held, None
            held.__exit__(None, None, None)
        return {}

    def op_page_text(self) -> dict:
        """All the text of the page in the window: select all, copy, read the
        clipboard; what it held before goes back."""
        try:
            with self._use(), self.own(), self.desk.clipboard_lock():
                self._front()
                before = self.desk.clipboard_snapshot()
                old = self.desk.clipboard_text()
                self.desk.press(["ctrl", "a"], self.hwnd)
                self.desk.press(["ctrl", "c"], self.hwnd)
                time.sleep(0.3)
                text = self.desk.clipboard_text() or ""
                self.desk.clipboard_restore(before)
        except HandBusy as busy:
            return {"text": "", "busy": str(busy)}
        except OSError as e:
            return {"text": "", "how": f"not done: {e}"}
        return {"text": text if text != old else ""}


def for_this_desktop(**asks) -> ScreenHand:
    """The hand for the system Brepper runs on: Windows, else X11. asks:
    still, own and free of ScreenHand."""
    if sys.platform == "win32":
        import win_hand
        return ScreenHand(win_hand.Win32(), **asks)
    import x11_hand
    return ScreenHand(x11_hand.X11(), **asks)
