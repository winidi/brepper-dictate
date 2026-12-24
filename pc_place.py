"""Where a task of "Do it" is at work while the person goes on with something else.

Place stands between the task (pc_agent.PcClient) and the windows of this computer (pc_agent.Desk) for as long as the
task runs. It keeps the task's own window and, in the browser, its own tab: what is read, clicked and typed is meant for
them, whatever the person has in front by now. A window that came up after a step of ours, with no click and no key of
the person since, is the task's; one that came after a click or a key of theirs is theirs.

Most steps need neither the mouse nor the front: the extension works in a tab nobody sees, and UI Automation presses the
controls of a window that lies behind. What needs the real mouse, the real keyboard or the window in front takes a turn:
it waits until the person has paused, brings the task's window to the front, looks whether it is the one in front, does
the step and gives the person their window back.

Nothing the person does with the mouse or the keys ends the task, only Esc, the key of "Do it" and the stop button. What
they type into the task's own window makes it wait and look again.

"stop" in the setting pc_on_touch does without all that: there a touch of the mouse ends the task (pc_agent.Watch)."""
from __future__ import annotations

import contextlib
import dataclasses
import re
import sys
import threading
import time

import core
from i18n import tr

WINDOWS = sys.platform == "win32"

IDLE_S = 1.0            # so long the person has not touched anything before the mouse or the keys are taken
ELSEWHERE_S = 2.0       # ... when they are at work in another window or tab
SAY_AFTER_S = 20.0      # after that long without a pause it is said that the task waits for one
DRAWN_S = 0.25          # so long a page takes to be drawn once it is seen again
TRIES = 3               # so often the window is brought to the front for one step
WRITING_S = 10.0        # who wrote in the window in front so lately is at work there: what the task opens does not take it from them
SETTLES_S = 0.4         # a program that was started takes the front by itself, most of them at once ...
GUARD_S = 6.0           # ... and some a while later
WEB = ("site", "web", "search")
BY_HAND = ("focus", "mark", "right")        # what win_controls does only in the window in front

ESC, CLICKS = 0x1B, {0x01, 0x02, 0x04, 0x05, 0x06}
ALT, WIN, CTRL, ALT_GR = {0x12, 0xA4, 0xA5}, {0x5B, 0x5C}, {0x11, 0xA2, 0xA3}, 0xA5
# Shift, Ctrl, Alt, Windows, the locks, the picture of the screen, the keys for sound and for the browser, F1 to F24
SILENT = {0x10, 0x14, 0x2C, 0x5D, 0x90, 0x91, 0xA0, 0xA1} | ALT | WIN | CTRL | set(range(0xA6, 0xB8)) | set(range(0x70, 0x88))
JUST_NOW_S = 3.0        # a window that goes away so soon after a step of ours: the step may have closed it
CTRL_WRITES = {0x08, 0x0D, 0x2E, 0x56, 0x58, 0x59, 0x5A}        # with Ctrl: Backspace, Enter, Delete, V, X, Y, Z

_touched = [0.0]
_wrote = [0.0]          # when they last wrote a letter since they spoke, wherever it went
speaking = None         # set by the interface: is something being dictated, or typed out for the person, just now?


def goes_on(cfg) -> bool:
    """The setting pc_on_touch: does a task go on while the person works with the mouse and the keys? On Windows only: it takes
    the window in front, the pointer and the keys to know whose turn it is."""
    return WINDOWS and cfg.get("pc_on_touch", "go_on") != "stop"


def touched(key=None, speaks=False):
    """The person clicked or pressed a key: told by the hooks of the interface (gui.py), which know our own input from
    theirs. The task's watch looks away while it presses something itself, and sees nothing of what was before the task.
    speaks: it is the key they speak with. What they wrote before that they are through with."""
    _touched[0] = time.monotonic()
    if speaks:
        _wrote[0] = 0.0
    elif writes(key):
        _wrote[0] = _touched[0]


def writes(key) -> bool:
    """Is this key of the hooks (pynput) a letter, a blank, Enter or Backspace? With Ctrl a letter comes as a control sign."""
    char = getattr(key, "char", None)
    return bool(char and char.isprintable()) or getattr(key, "name", "") in ("space", "enter", "backspace")


def busy_speaking() -> bool:
    """While the person speaks, and until the words stand where they belong, no turn begins: they would land in the task's
    window. What comes to the front meanwhile is theirs."""
    return bool(speaking is not None and speaking())


def types(keys) -> bool:
    """Do these keys write or change something in the window they go to? To switch windows or tabs (Alt+Tab, Ctrl+Tab),
    to copy, or to make it louder does not."""
    plain = set(keys) - SILENT - CLICKS - {ESC}
    if not plain or WIN & set(keys) or ALT & set(keys) and not (ALT_GR in keys and CTRL & set(keys)):       # (AltGr is Ctrl+Alt: an @)
        return False
    return bool(plain & CTRL_WRITES) if CTRL & set(keys) and ALT_GR not in keys else True


def esc_alone() -> bool:
    """Is Esc, which just went down, pressed without Ctrl, Alt or the Windows key?"""
    if sys.platform != "win32":
        return True
    import ctypes
    return not any(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x11, 0x12, 0x5B, 0x5C))


STOP_WORDS = re.compile(r"\W*(?:(?:ok|okay|hey|nein|no|bitte|please|jetzt|sofort|brepper)\W+)*(?:stopp?|stoppe?n?|halt(?: an| es an| das an)?|anhalten|aufhören|hör(?:e)?(?: \w+){0,2} auf|"
                        r"brich(?: \w+){0,2} ab|abbrechen|abbruch|cancel|abort|lass (?:es|das)(?: sein| bleiben)?|genug|(?:stop|cancel|abort) (?:it|that|this|the task|working|doing that))"
                        r"(?:\W+(?:bitte|please|jetzt|sofort|now|mal|damit))*\W*", re.I)


def says_end(words) -> bool:
    """"Stopp", "hör bitte auf", "cancel that", and nothing else: the task at work ends."""
    return STOP_WORDS.fullmatch(words or "") is not None


def says_stop(keys) -> bool:
    """Esc alone. With Ctrl, Alt or Windows it is a shortcut (the Start menu, the task manager)."""
    return ESC in keys and not set(keys) & (ALT | WIN | CTRL)


# ---------------------------------------------------------------- "in the background"

_WORDS = r"(?:(?:ganz|einfach|nur|bitte|mal)\s+)*im hintergrund|(?:just\s+|please\s+)*in the background"
_BEHIND = re.compile(rf"[\s,;]*\b(?:{_WORDS})\b(?=\W|$)(\s*[,:])?", re.I)
# Said of the work and not of a picture ("the person in the background"), a colour or the programs that run there
_WORK = re.compile(r"^\W*(?:(?:kannst|könntest|würdest) du\s+|(?:can|could|would) you\s+|(?:bitte|mal|dann|jetzt|please|now|then|hey|und|and)\s+)*(?:mir\s+|me\s+)?"
                   rf"(?:(?:{_WORDS})\b|öffne|öffnest|mach\w*\b(?=.*\bauf\b|\s+(?:mir\s+)?(?:das|es|dies\w*|mal|bitte|im)\b)|geh\w*|ruf\w*|such\w*|google|googel|find\w*|schau\w*|sieh|guck\w*|lad\w*|"
                   r"schreib\w*|antwort\w*|füll\w*|trag\w*|prüf\w*|vergleich\w*|lies|les\w*|bestell\w*|buch\w*|leg\w*|start\w*|spiel\w*|schick\w*|klick\w*|erledig\w*|"
                   r"open|go|search|look|google|find|check|load|write|answer|reply|fill|enter|compare|read|order|book|put|start|play|send|click|do)\b", re.I)
_PICTURE = re.compile(r"\b(?:mit|with|von|of|farbe?|colou?r|bild|picture|foto|photo|person|läuft|laufen|running|runs?)\b[^,.;:]{0,40}$", re.I)


def behind(said) -> tuple:
    """(the words without "in the background", whether that was said of the work)."""
    m = _BEHIND.search(said or "")
    if m is None or not _WORK.search(said) or _PICTURE.search(said[:m.start()]):
        return said, False
    rest = f"{said[:m.start()]}{m[1] or ''} {said[m.end():]}".strip(" ,;:")       # (the comma stays: "open X in the background, then …" are two steps)
    rest = re.sub(r"\s+([,.!?])", r"\1", " ".join(rest.split()))
    return (rest[:1].upper() + rest[1:], True) if re.search(r"\w{2}", rest) else (said, False)


class Quiet:
    """The line to the browser for a command that is done at once: pages open beside the one in front."""
    stays_behind = True

    def __init__(self, bridge):
        self._bridge = bridge

    def __getattr__(self, name):
        return getattr(self._bridge, name)

    def call(self, op, timeout=10, **args):
        return self._bridge.call(op, timeout=timeout, **args, **({"behind": "tab"} if op == "open" else {}))


# ---------------------------------------------------------------- the tab

class Line:
    """The line to the browser as the task has it: what it asks about a page is about the tab the task holds (`hold` of
    the extension). With an extension from before that is the page in front, as ever."""
    PAGE = frozenset("tree text pdf click type choose scroll rest find where mark marked change holds whom drop back forward reload pointer pointer_reset".split())
    STEPS = frozenset("click type choose change back forward reload open activate".split())
    MOVES = ("open", "activate")

    def __init__(self, raw, place):
        self.raw, self.place = raw, place
        self.key, self.old = "", False
        self.at = {}                    # what the extension said of the tab last: tab, title, url, active, front
        self._lock = threading.RLock()

    def __getattr__(self, name):
        return getattr(self.raw, name)

    @property
    def stays_behind(self) -> bool:
        """For pc_open.launch: the browser's window stays where it is."""
        return bool(self.key) and bool(self.place.comes())

    def call(self, op, timeout=10, **args):
        if op in self.STEPS:
            self.place.begins()
        if op in self.PAGE or op in self.MOVES:
            self.take()
            if self.key:
                args["hold"] = self.key
                if op in self.MOVES:
                    args["behind"] = self.place.comes()
                elif self.place.behind and op in self.STEPS:
                    args["behind"] = "tab"
        try:
            answer = self.raw.call(op, timeout=timeout, **args)
        except Exception as e:
            if op in self.PAGE and self.key:
                self._gone(e)
            raise
        if op == "tabs" and self.key and self.at:           # "the page in front" is the task's own for who asks here
            for t in answer.get("tabs") or []:
                t["active"] = t.get("tab") == self.at.get("tab")
        elif self.key and isinstance(answer, dict):
            if isinstance(answer.get("place"), dict):
                self.at = answer["place"]
            if op in self.MOVES:
                self.at = {**{k: answer.get(k) for k in ("tab", "title", "url")}, "active": not args["behind"]}
                self.place.in_the_browser()
        return answer

    def take(self):
        """Holds the tab the task is about: the one in front when it was said, else none until it opens one."""
        with self._lock:
            if self.key or self.old or not self.raw.connected():
                return
            home = self.place.where()
            here = home is not None and self.place.desk.page_ready(home)
            tab = self.place.tab_then(home) if here else None
            r = self._ask({"tab": tab} if tab else {} if here else {"none": True})
            if r is None and tab and not self.old:
                r = self._ask({})
            if r is not None and here and r.get("active") and not self._shows(r, home):         # a private window, or one of another profile
                self.let_go()
                self._ask({"none": True})

    def _ask(self, args):
        try:
            r = self.raw.call("hold", timeout=4, **args)
        except Exception as e:  # noqa: BLE001 — an extension from before, or no page there
            self.old = "unknown request" in (getattr(e, "said", "") or str(e))
            core.log.info("pc: the tab is not held: %s", getattr(e, "said", "") or type(e).__name__)
            return None
        key = r.get("hold") if isinstance(r, dict) else None
        if not isinstance(key, str) or not key:
            self.old = True
            return None
        self.key, self.at = key, r if r.get("tab") else {}
        return r

    def _shows(self, r, home) -> bool:
        """Does this window show the held tab? The title of a page that is just loading comes late."""
        for late in (0, 0.05, 0.1, 0.25):
            time.sleep(late)
            if self.place.desk.same_page(str(r.get("title") or ""), self.place.desk.window(home.hwnd) or home):
                return True
            r = self.look() or r
        return False

    def look(self) -> dict:
        """Where the held tab is now; {} when there is none."""
        if not self.key or not self.at:
            return {}
        try:
            r = self.raw.call("held", timeout=3, hold=self.key)
        except Exception as e:  # noqa: BLE001 — closed, or the browser went away
            self._gone(e)
            return {}
        self.at = r if isinstance(r, dict) and r.get("tab") else self.at
        return self.at

    def seen(self) -> bool:
        """Is the held tab the one its window shows? Without a held tab: what is in front is the page."""
        if not self.key or not self.at:
            return True
        return self.look().get("active") is True

    def _gone(self, e):
        """The held tab is closed: by a step of ours (Ctrl+W, a page that closes itself), then the task goes on with what is
        there now; else by the person, and the task has lost its page."""
        if re.search(r"^That tab is closed|tab of this task", getattr(e, "said", "") or str(e)):
            if self.place.just_stepped():
                self.key, self.at = "", {}
            else:
                self.place.lost = "closed"

    def let_go(self):
        key, self.key, self.at = self.key, "", {}
        if key:
            with contextlib.suppress(Exception):            # it ends by itself after a while
                self.raw.call("let_go", timeout=2, hold=key)


# ---------------------------------------------------------------- the window

@dataclasses.dataclass
class Back:
    """What is given back after a turn: the window the person was in, the tab they had, where the pointer was."""
    window: object = None
    tab: object = None
    pointer: object = None


class Place:
    """The desk of a task (see above). What is not told here is as on the desk itself."""

    def __init__(self, desk, client, behind=False):
        self.desk, self.client, self.behind = desk, client, behind
        self.home, self._before = None, []      # the task's window, and the ones it was in before
        self.theirs, self.elsewhere = None, False       # the person's, while that is another one
        self.stepped = None                     # when our last step began
        self.lost = ""                          # "closed": the task has no page or window any more
        self.word = ""                          # what the progress line is to say while a turn waits
        self._begun, self._lock = False, threading.RLock()
        self._turns, self._back, self._owed = 0, None, None
        self._waited, self._since = 0.0, 0.0
        self._guard = None                      # while what we started may still take the front (_kept)
        self.raw = desk.bridge
        self.line = Line(desk.bridge, self) if desk.bridge is not None else None
        if self.line is not None:
            desk.bridge = self.line
        self.watch.tells = self.noted

    def __getattr__(self, name):
        return getattr(self.desk, name)

    def settle_in(self):
        """Right when the task was said: its window, and in the browser its tab. A moment later they may be in another one."""
        try:
            home = self.where()
            if self.line is not None and home is not None and self.desk.page_ready(home):
                self.line.take()
        except Exception as e:  # noqa: BLE001 — then it is found out with the first look
            core.log.info("pc: no place yet: %s", type(e).__name__)
        return self

    on_cover = property(lambda self: self.desk.on_cover, lambda self, v: setattr(self.desk, "on_cover", v))
    still = property(lambda self: self.desk.still, lambda self, v: setattr(self.desk, "still", v))

    @property
    def waited(self) -> float:
        """So many seconds were spent waiting for the person: no step takes too long by them."""
        return self._waited + (time.monotonic() - self._since if self._since else 0.0)

    def close(self):
        """The task is over."""
        owed, self._owed = self._owed, None
        try:
            if owed is not None and not self.watch.acted_since(self.stepped or 0):
                self._give(owed)
        finally:                                # (_guard goes on by itself: a program may take the front when the task is over)
            self.watch.tells = None
            if self.line is not None:
                self.desk.bridge = self.raw
                self.line.let_go()

    # -- whose window is it
    def _ours(self, w) -> bool:
        return self.home is not None and w is not None and (w.hwnd == self.home.hwnd or self.desk.belongs(w, self.home))

    def _by_us(self) -> bool:
        """Did what is in front now come from our last step? Not when the person clicked or pressed a key since."""
        if self.stepped is None or busy_speaking():
            return False
        self.watch.catch_up()
        return not self.watch.acted_since(self.stepped)

    def just_stepped(self) -> bool:
        return self.stepped is not None and time.monotonic() - self.stepped < JUST_NOW_S

    def _move(self, w):
        """The task goes on in this window."""
        if self.home is not None and self.home.hwnd != w.hwnd:
            self._before = [h for h in self._before if h != self.home.hwnd][-6:] + [self.home.hwnd]
        self.home = w

    def _still_open(self):
        """The task's window as it is now, or the dialog it waits for behind the others; the one it was in before when it
        closed; None: none of them is left."""
        w = self.desk.window(self.home.hwnd) if self.home is not None else None
        while w is None and self._before and self.elsewhere:
            w = self.desk.window(self._before.pop())
        return (self.desk.dialog_of(w) or w) if w is not None and self.elsewhere else w

    def _notice(self):
        """Looks which window is in front, and whose it is."""
        with self._lock:
            raw = self.desk.front()
            if self._turns:
                return raw
            if not self._begun:                         # the window they spoke in, wherever they went meanwhile
                self._begun = True
                w = self.desk.window(self.client.front) if self.client.front else None
                self.home = w if w is not None and not getattr(w, "own", False) else raw
                self._they_are(raw)
                return raw
            had, self.home = self.home, self._still_open() or self.home
            gone = had is not None and self.desk.window(self.home.hwnd) is None
            if raw is not None and self.home is not None and self._ours(raw):
                self.home, self.theirs, self.elsewhere = raw, None, False
            elif raw is None:
                self.theirs, self.elsewhere = None, self.home is not None and not gone
                self.home = None if gone else self.home
            elif self.home is None and not self.elsewhere or gone and not self.elsewhere and self._by_us():
                self._move(raw)
            elif gone or self.home is None:
                if gone and not self.just_stepped():    # they closed it
                    self.lost = "closed"
                self.home, self.theirs, self.elsewhere = None, raw, True
            elif self.theirs is not None and raw.hwnd == self.theirs.hwnd:
                self.theirs = raw
            elif self._by_us() and (not self.elsewhere or raw.pid and raw.pid == self.home.pid):
                back, was = self.theirs, self.elsewhere
                self._move(raw)
                if was and back is not None:            # a window of the task came up over theirs
                    self.desk.activate(back)
                self.elsewhere = was and back is not None
            else:
                self.theirs, self.elsewhere = raw, True
            return raw

    def _they_are(self, raw):
        self.elsewhere = self.home is not None and (raw is None or not self._ours(raw))
        self.theirs = raw if self.elsewhere else None

    def where(self):
        """The task's window, None when it has none."""
        self._notice()
        return self.home

    def away(self) -> bool:
        """Is the person in another window or another tab than the task?"""
        self._notice()
        return self.elsewhere or not self._shown()

    def _shown(self) -> bool:
        """Does the task's window show its page? A program always does."""
        return self.line is None or self.home is None or not self.desk.is_browser(self.home) or self.line.seen()

    def comes(self):
        """How a page or window the task opens comes: False in front, "window" behind the person's, "tab" beside the page
        in front as well. Who writes in the window they spoke in keeps it: the next letter would go into the new one."""
        if self.behind:
            return "tab"
        if self.away():
            return "window"
        return False if not self._writing() else "tab" if self.home is not None and self.desk.is_browser(self.home) else "window"

    def _writing(self) -> bool:
        """Did the person write in the window of the task a moment ago, themselves, or just before it began?"""
        last = max(self.watch.typed, _wrote[0])
        return last > 0 and time.monotonic() - last < WRITING_S

    def begins(self):
        """A step of ours begins: what comes to the front from now on is the task's, unless the person does something."""
        if self._turns:
            return                                  # one of several in a turn
        now = time.monotonic()
        self._notice()
        if self.lost:
            raise RuntimeError("the window of the task was closed")
        self.stepped = now

    def in_the_browser(self):
        """The task opened a page or went to a tab: its window is the browser's now."""
        with self._lock:
            title = str(self.line.at.get("title") or "")
            mine = lambda w: self.desk.page_ready(w) and (not self.line.at.get("active") or self.desk.same_page(title, w))  # noqa: E731
            if self.home is None or not mine(self.home):
                w = next((w for w in self.desk.windows() if mine(w)), None) or self.home or next((w for w in self.desk.windows() if self.desk.page_ready(w)), None)
                if w is not None:
                    self._move(w)
                    self._they_are(self.desk.front())

    def tab_then(self, home):
        """The tab that was in front when the key went down (pc_agent.warm), when that was in this window."""
        import pc_agent
        hwnd, tab, at = pc_agent._ready.pop("tab", None) or (0, None, 0.0)
        return tab if hwnd == home.hwnd == self.client.front and time.monotonic() - at < pc_agent.READY_S else None

    def noted(self, keys) -> str:
        """What these keys and buttons of the person mean for the task. "typed": they write in the task's own window, so it
        waits and looks again. "stop": they are at work in a browser whose extension cannot hold the task's tab: they may be
        on their way to another one, and the next step would go there. "": nothing. Asks nobody but Windows, for it is
        called by the watch."""
        home = self.home
        if home is None or self._turns and self._back is not None or not self.desk.in_front(home):
            return ""
        if self.line is not None and self.line.old and self.desk.is_browser(home):
            return "stop" if set(keys) - SILENT - CLICKS or CLICKS & set(keys) and self.desk.under_pointer(home) else ""
        shown = self.line is None or not self.line.key or not self.line.at or self.line.at.get("active")
        return "typed" if shown and types(keys) else ""

    def until_pause(self):
        """Waits until the person has not touched anything for a moment."""
        self._since = time.monotonic()
        try:
            self._pause()
        finally:
            self._waited, self._since, self.word = self.waited, 0.0, ""

    # -- what the task sees
    def front(self):
        """The window the task is in, called as its page is when the browser shows another one just now."""
        if self._owed is not None and not self._turns and not self.desk.menu_of(self.home):
            owed, self._owed = self._owed, None
            if not self.watch.acted_since(self.stepped or 0):
                self._give(owed)
        self._notice()
        return self._called(self.home)

    def window(self, hwnd):
        w = self.desk.window(hwnd)
        return self._called(w) if w is not None and self.home is not None and w.hwnd == self.home.hwnd else w

    def _called(self, w):
        if w is None or self.line is None or not self.line.key or not self.desk.is_browser(w) or self.line.seen():
            return w
        return dataclasses.replace(w, title=f'{self.line.at.get("title") or self.line.at.get("url") or ""} - {w.program}')

    def same_page(self, title, w) -> bool:
        if self.line is not None and self.line.key and self.line.at and not self.line.at.get("active"):
            return True                             # the title of the window is another tab's
        return self.desk.same_page(title, w)

    def _in_view(self, w):
        """Raises where the window shows the person's tab instead of the task's: what is read or pressed in there by the
        window's own controls would be theirs."""
        if self.home is not None and w is not None and w.hwnd == self.home.hwnd and not self._shown():
            raise RuntimeError(tr("Its tab is not the one in front."))

    def controls(self, w):
        self._in_view(w)
        return self.desk.controls(w)

    def text_of(self, w):
        self._in_view(w)
        return self.desk.text_of(w)

    def _to_be_seen(self, w) -> bool:
        """Can a picture be taken of this window as it is? Not while it shows another tab, nor when it is minimised; and a
        browser that is covered altogether draws nothing new."""
        if self._turns or self.home is None or w is None or w.hwnd != self.home.hwnd or not self.away():
            return True
        now = self.desk.window(w.hwnd)
        return now is not None and not now.minimized and self._shown() and (not self.desk.is_browser(now) or self.desk.uncovered(now))

    def picture(self, w):
        return self.desk.picture(w) if self._to_be_seen(w) else b""         # nothing is brought to the front only to be looked at in passing

    def seen(self, w) -> bytes:
        with self.in_sight(w):
            return self.desk.picture(w)

    @contextlib.contextmanager
    def in_sight(self, w):
        """While this lasts the window shows the task's page: for one who has to take a picture of it."""
        if self._to_be_seen(w):
            yield
            return
        with self.turn():
            time.sleep(DRAWN_S)
            yield

    # -- a turn at the mouse and the keys
    @contextlib.contextmanager
    def turn(self):
        """The task's window is in front while this lasts, and the person is not at the mouse or the keys when it begins.
        One within another is the same turn."""
        if self._turns:
            self._go_on()
            self._turns += 1
            try:
                yield
            finally:
                self._turns -= 1
            return
        self._back = self._forward()
        self._turns = 1
        try:
            yield
        finally:
            self._turns = 0
            back, self._back = self._back, None
            self._over(back)

    def _go_on(self):
        """Within a turn: raises when the person went somewhere else or took the keys meanwhile. What is typed now would
        be typed into their window."""
        if not self._undisturbed() or not self._in_place():
            raise RuntimeError(tr("You did something else meanwhile, so this step was broken off."))

    def _undisturbed(self) -> bool:
        """Has the person left the keys alone since this turn began? Asked between any two letters we type, too."""
        return not (self.watch.acted_since(self.stepped) if self._back is not None else self.watch.typed >= self.stepped)

    def _in_place(self) -> bool:
        """Do the keys go into the task's window, and does it show the task's page?"""
        return self.home is not None and self.desk.in_front(self.home) and self._shown()

    def _forward(self):
        """Waits for a pause of the person and brings the task's window and tab to the front. What to give back; None
        when they were in front already."""
        owed, self._owed, self._guard = self._owed, None, None
        if owed is not None and not self.watch.acted_since(self.stepped) and self._in_place():
            return owed                             # a menu of ours is open: this step goes on in it
        self._since = time.monotonic()
        try:
            for _ in range(TRIES):
                self._pause()
                now = time.monotonic()
                self._notice()
                home = self.home
                if home is None:
                    raise RuntimeError(tr("That window is no longer there."))
                shown, back = self._shown(), None
                if self.elsewhere or not shown:
                    back = Back(self.theirs, pointer=self.desk.pointer())
                came = self.desk.in_front(home) or self.desk.activate(home)
                if came and not shown:
                    back.tab = self.raw.call("activate", timeout=6, hold=self.line.key, behind=False).get("was")
                    now_front = self.desk.front()       # the browser has several windows: the one with this tab
                    if now_front is not None and now_front.hwnd != home.hwnd and self.desk.page_ready(now_front):
                        self._move(now_front)
                self.watch.catch_up()
                if self.watch.acted_since(now):     # they began again just then
                    self._leave(back)
                    continue
                if self._in_place():
                    self.stepped = time.monotonic()
                    return back
                self._give(back)
            raise RuntimeError(tr("“{title}” does not come to the front.", title=(self.home.title if self.home else "")[:60]))
        finally:
            self._waited, self._since, self.word = self.waited, 0.0, ""

    def _pause(self):
        """Until the person has not touched the mouse or the keys for a moment."""
        while busy_speaking() or self.watch.idle() < (ELSEWHERE_S if self.away() else IDLE_S):
            self.client._check()
            if not self.client._still():
                raise RuntimeError(tr("Stopped."))
            if time.monotonic() - self._since > SAY_AFTER_S:
                self.word = tr("Waits until you pause for a moment")
            time.sleep(0.05)

    def _over(self, back):
        """A turn ends."""
        if back is None:
            self._notice()
            return
        self.watch.catch_up()
        if self.watch.acted_since(self.stepped):    # they are where they want to be
            self._leave(back)
            return
        now = self.desk.front()
        if now is not None and not self._ours(now) and (back.window is None or now.hwnd != back.window.hwnd):
            self._move(now)                         # what the step brought up is the task's
        if self.desk.menu_of(self.home):            # it would close with the window behind: the next step is in it
            self._owed = back
            return
        self._give(back)

    def _leave(self, back):
        """The person did something during the turn. When they went to another window themselves, only their tab comes back.
        When the task's window is still in front they were at work in their own, which had been taken from under their hands:
        that one comes back at once. The mouse stays where they move it."""
        now = self.desk.front()
        if back is not None and (now is None or self._ours(now)):
            back.pointer = None
            self._give(back)
            return
        if back is not None and back.tab is not None:
            self._tab_back(back)
        self._they_are(now)

    def _tab_back(self, back):
        try:
            self.raw.call("activate", timeout=6, tab=back.tab, quiet=True)
        except Exception as e:  # noqa: BLE001 — they closed it
            core.log.info("pc: the tab of the person did not come back: %s", type(e).__name__)

    def _give(self, back):
        """The person's window, tab and pointer are again as they were."""
        if back is None:
            return
        if back.tab is not None:
            self._tab_back(back)
        if back.window is not None and not self.desk.activate(back.window):
            core.log.info("pc: the window of the person did not come back to the front")
        if back.pointer is not None:
            back.pointer()
        self._they_are(self.desk.front())

    # -- doing something
    def _own_window(self, w):
        """What is meant for the window the task saw last must not go into the next one."""
        if w is not None and self.home is not None and w.hwnd != self.home.hwnd and not self.desk.belongs(self.home, w) and not self.desk.belongs(w, self.home):
            raise RuntimeError(tr("The window changed meanwhile."))

    def _at_hand(self) -> bool:
        """The window is in front and nobody touches anything: then it goes as it always went."""
        return bool(self._turns) or self.watch.idle() >= IDLE_S and not busy_speaking() and not self.away()

    def act(self, ref, action, text=""):
        import win_controls
        self.begins()
        if not self._at_hand() and action not in BY_HAND:
            try:
                how = self.desk.act(ref, action, text, mouse=False)
                if how != "marked":                 # (a list that did not hear of it: a click opens the entry)
                    return how
            except win_controls.NeedsMouse:
                pass
        with self.turn():
            return self.desk.act(ref, action, text)

    def choose(self, ref, option, check=None):
        self.begins()
        import win_controls
        with self.turn() if getattr(ref, "hwnd", 0) and win_controls.wants_hands(ref.hwnd) else contextlib.nullcontext():
            return self.desk.choose(ref, option, check)

    def pick(self, refs):
        self.begins()
        return self.desk.pick(refs)

    def mark(self, ref, words, w):
        with self.turn():
            self._own_window(w)
            return self.desk.mark(ref, words, w)

    def press(self, keys, w=None):
        with self.turn():
            self._own_window(w)
            return self._by_keys(self.desk.press, keys, w or self.home)

    def type_text(self, text, w=None):
        with self.turn():
            self._own_window(w)
            return self._by_keys(self.desk.type_text, text, w or self.home)

    def _by_keys(self, do, what, w):
        self.desk.sure = self._undisturbed
        try:
            return do(what, w)
        finally:
            self.desk.sure = None

    def scroll(self, w, to):
        if not self._at_hand() and self.desk.scroll(w, to, mouse=False):
            return True
        with self.turn():
            return self.desk.scroll(w, to)

    def activate(self, w) -> bool:
        """The task goes on in this window; it only comes to the front when the person is with the task."""
        if w is None:
            return False
        if self.comes():
            if not self._ours(w):
                self._move(w)
                self._they_are(self.desk.front())
                self._new_page()
            return True
        self.begins()
        if not self.desk.activate(w):
            return False
        if not self._ours(w):
            self._move(w)
            self._new_page()
        return True

    def _new_page(self):
        """Another window of the browser: the tab it shows is the task's then."""
        if self.line is not None and self.line.key and self.desk.page_ready(self.home) and not (self.line.seen() and self.desk.same_page(str(self.line.at.get("title") or ""), self.home)):
            self.line.let_go()

    def launch(self, target):
        self.begins()
        how = self.comes()
        starts = bool(how) and self._starts(target)
        if starts:                              # it takes the front for a moment, whatever we say: not in the middle of a word
            self.until_pause()
            self.stepped = time.monotonic()
        back = (self.theirs or self.desk.front()) if how else None
        opened = self.desk.launch(target, **({"front": False} if how else {}))
        w = getattr(opened, "window", None)
        if how:
            with self._lock:
                front = self.desk.front()
                if w is not None:
                    self._move(w)
                self._they_are(front)
                if back is not None and front is not None and front.hwnd != back.hwnd:
                    self._give(Back(back))
            if starts and back is not None and w is not None and w.hwnd != back.hwnd:
                self._kept(w, back)
        elif w is not None:
            self._move(w)
        return opened

    def _starts(self, target) -> bool:
        """Does opening this start a program? A window that is open already stays where it is, and the extension opens its
        pages without a word to the windows."""
        if getattr(target, "window", None) is not None and not getattr(target, "new", False):
            return False
        return not (getattr(target, "kind", "") in WEB and self.raw is not None and self.raw.connected())

    def _kept(self, w, back):
        """Programs come to the front by themselves, some of them seconds after their window is there. Until they have
        settled the person gets theirs back each time, unless they went to the new one themselves."""
        since, token, first = self.stepped, object(), threading.Event()
        self._guard = token

        def watch():
            end = time.monotonic() + GUARD_S
            while self._guard is token and time.monotonic() < end and self.watch.went < since:
                with self._lock:
                    front = self.desk.front() if self._guard is token and not self._turns else None
                    if front is not None and front.hwnd != back.hwnd and (front.hwnd == w.hwnd or front.pid and front.pid == w.pid or self.desk.belongs(front, w)):
                        self._give(Back(back))
                        first.set()
                time.sleep(0.02)
        threading.Thread(target=watch, name="pc-place-guard", daemon=True).start()
        first.wait(SETTLES_S)


class Turns:
    """The hand (screen_hand.py) of a task that has a place: what moves the mouse or presses keys takes a turn, a picture is
    taken of the window as it lies there."""
    ACTS = {"click_at", "click_share", "hover_at", "hover_share", "wheel", "drag", "keys", "page_text", "point"}
    LOOKS = {"frame", "settle", "same"}

    def __init__(self, hand, place, window):
        self.hand, self.place, self.window = hand, place, window
        self._grabbed = None
        if hasattr(hand, "shows"):
            hand.shows = lambda: not place.away()       # (else its window would come to the front for every look at it)

    def __getattr__(self, name):
        return getattr(self.hand, name)

    def call(self, op, *wait, **args):
        if op == "grab" and self._grabbed is None:
            turn = self.place.turn()
            try:
                turn.__enter__()
            except RuntimeError as e:
                return {"busy": str(e)}
            self._grabbed = turn
        try:
            if op in self.ACTS:
                try:
                    with self.place.turn():
                        self._rested()
                        return self.hand.call(op, *wait, **args)
                except RuntimeError as e:
                    if type(e).__name__ == "BridgeError":
                        raise
                    return {"how": "not done", "busy": str(e)}
            if op in self.LOOKS:
                with self.place.in_sight(self.window):
                    return self.hand.call(op, *wait, **args)
            return self.hand.call(op, *wait, **args)
        finally:
            if op == "let_go":
                self._release()

    @staticmethod
    def _rested():
        """The pointer was put back to where the person had it: that is no sign of them taking the mouse."""
        import screen_hand
        screen_hand._LEFT_AT[0] = None

    def _release(self):
        turn, self._grabbed = self._grabbed, None
        if turn is not None:
            turn.__exit__(None, None, None)

    def close(self):
        try:
            self.hand.close()
        finally:
            self._release()
