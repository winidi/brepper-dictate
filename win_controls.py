"""Windows: the buttons, fields, menus and lists of a window, read and worked
through UI Automation, the interface every Windows program answers for screen
readers. The hands of pc_agent.py: it shows a model the controls as numbered
lines, and does what the model picked with the control itself rather than with
the mouse, so nothing depends on where things are or on guessing pixels.

    controls(hwnd)          the controls a person could use now: buttons, fields,
                            check boxes, menu items, tabs, list items, links,
                            combo boxes, sliders, tree items; numbered, with name,
                            role, state, the part of the window they sit in when
                            names repeat, and their rectangle. Menus and lists that
                            open in a window of their own belong to it.
    act(control, action, text)
                            click, set, append, focus, expand, collapse, scroll, …
                            Right before, the control is looked at again: another
                            name, role or element under that identity, and nothing
                            is done (Changed).
    text_of(hwnd)           the readable text of a window
    picture(hwnd)           the window as a JPEG

How it stays fast: one call fetches the whole tree with every property already
in it (a cache request, built on the program's side), then all of the reading
is local. Reading property by property would cross into the other program ten
times per control.

How it cannot hang: all of it runs on a worker thread of its own with a
deadline (_Worker). A program that does not answer holds that thread, not the
caller; the next question gets a new one.

What a password field holds is never read, only that it is one. Nothing read
here is ever logged. No comtypes, as in win_uia.py: the calls go through the
interfaces' tables. Other systems: available() is False, everything raises
ControlError.
"""
import collections
import contextlib
import ctypes
import os
import queue
import re
import sys
import threading
import time

import core
from i18n import tr

WINDOWS = sys.platform == "win32"

DEADLINE = 4.0             # seconds one question to a window may take
ACT_DEADLINE = 6.0
BUSY_AFTER = 1200          # ms a single call may wait inside UI Automation for the other program
WAKING = (0.05, 0.1, 0.15, 0.25, 0.4, 0.6)      # s between two looks at a Chromium window that has only just been asked
MAX_ELEMENTS = 6000        # of a window's tree looked at
MAX_CONTROLS = 400
MAX_VALUES = 60            # fields whose content is read
NAME_MAX, VALUE_MAX = 90, 60
PASSWORD_NAME = re.compile(r"\b(?:passwor[dt]|kennwort|passphrase|pin(?:[- ]?code)?|cvv2?|cvc2?)\b", re.I)


class ControlError(RuntimeError):
    """It could not be done; str() is a sentence for the person."""


class Changed(ControlError):
    """The control is no longer the one that was meant. Nothing was done."""


class Covered(ControlError):
    """Something else lies over the place a real click would go to."""


class NeedsMouse(ControlError):
    """Only the real mouse or the keyboard can do it, and act() was told to leave them alone."""


class NoAnswer(ControlError):
    """The program did not answer in time."""


def available() -> bool:
    return WINDOWS


# ---------------------------------------------------------------- what UI Automation calls things

ROLES = {
    50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "field", 50005: "link", 50007: "list item",
    50011: "menu item", 50013: "radio", 50015: "slider", 50016: "number field", 50019: "tab", 50024: "tree item",
    50029: "row", 50031: "button", 50035: "column header",
}
LIST, MENU, SCROLLBAR, TEXT, DOCUMENT, WINDOW, PANE, TITLEBAR = 50008, 50009, 50014, 50020, 50030, 50032, 50033, 50037
GROUP, IMAGE, CUSTOM, STATUSBAR, TOOLTIP = 50026, 50006, 50025, 50017, 50022
OTHERS = {GROUP, IMAGE, CUSTOM, PANE, TEXT, 50028, 50036, 50001}      # a control only when it can be pressed

P_RECT, P_PID, P_TYPE, P_NAME, P_FOCUS, P_FOCUSABLE, P_ENABLED = 30001, 30002, 30003, 30005, 30008, 30009, 30010
P_ID, P_CLASS, P_HELP, P_PASSWORD, P_HWND, P_OFFSCREEN, P_RUNTIME = 30011, 30012, 30013, 30019, 30020, 30022, 30000
P_HAS_EXPAND, P_HAS_INVOKE, P_HAS_RANGE, P_HAS_SELECT = 30028, 30031, 30033, 30036
P_HAS_TEXT, P_HAS_TOGGLE, P_HAS_VALUE, P_HAS_SCROLL = 30040, 30041, 30043, 30034
P_VALUE_READONLY, P_RANGE_VALUE, P_EXPANDED, P_SELECTED, P_TOGGLED = 30046, 30047, 30070, 30079, 30086
P_SCROLLS, P_SCROLL_PERCENT, P_FRAMEWORK = 30058, 30055, 30024
CACHED = (P_RECT, P_PID, P_TYPE, P_NAME, P_FOCUS, P_FOCUSABLE, P_ENABLED, P_ID, P_CLASS, P_HELP, P_PASSWORD, P_HWND,
          P_OFFSCREEN, P_RUNTIME, P_HAS_EXPAND, P_HAS_INVOKE, P_HAS_RANGE, P_HAS_SELECT, P_HAS_TEXT, P_HAS_TOGGLE,
          P_HAS_VALUE, P_HAS_SCROLL, P_VALUE_READONLY, P_RANGE_VALUE, P_EXPANDED, P_SELECTED, P_TOGGLED,
          P_SCROLLS, P_SCROLL_PERCENT)
CHECKED = (P_TYPE, P_NAME, P_ENABLED, P_RUNTIME, P_RECT, P_OFFSCREEN, P_PASSWORD, P_HAS_INVOKE, P_HAS_TOGGLE,
           P_HAS_SELECT, P_HAS_EXPAND, P_HAS_VALUE, P_HAS_RANGE, P_VALUE_READONLY, P_TOGGLED, P_SELECTED, P_EXPANDED,
           P_FOCUSABLE, P_HAS_TEXT, P_HWND, P_CLASS, P_FRAMEWORK)

# patterns: (id, IID)
INVOKE = (10000, "{FB377FBE-8EA6-46D5-9C73-6499642D3059}")
VALUE = (10002, "{A94CD8B1-0844-4CD6-9D2D-640537AB39E9}")
RANGE = (10003, "{59213F4F-7346-49E5-B120-80555987A148}")
SCROLL = (10004, "{88F4D42A-E881-459D-A77C-73BBBB7E02DC}")
EXPAND = (10005, "{619BE086-1F4E-4EE4-BAFA-210128738730}")
SELECT = (10010, "{A8EFA66A-0FDA-421A-9194-38021F3578EA}")
CHOSEN = (10001, "{5ED5202E-B2AC-47A6-B638-4B0BF140D78E}")
TEXTS = (10014, "{32EBA289-3583-42C9-9C59-3B6D9A1E9B6A}")
TOGGLE = (10015, "{94CF8058-9B8D-4AB9-8BFD-4CD0A33C8C70}")
SCROLL_ITEM = (10017, "{B488300F-D015-4F19-9C29-BB595E3645EF}")
LEGACY = (10018, "{828055AD-355B-4435-86D5-3B51C14A9B1B}")

CLSID_CUIAutomation8 = "{E22AD333-B25F-460C-83D0-0581107395C9}"
CLSID_CUIAutomation = "{FF48DBA4-60EF-4201-AA87-54103EEF594E}"
IID_IUIAutomation = "{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}"
IID_IUIAutomation2 = "{34723AFF-0C9D-49D0-9896-7AB52DF8CD8A}"

# places in the interfaces' method tables (UIAutomationClient.h; IUnknown takes 0-2)
AUTO_ElementFromHandleBuildCache, AUTO_CreateCacheRequest = 10, 20
AUTO2_PutAutoSetFocus, AUTO2_PutConnectionTimeout, AUTO2_PutTransactionTimeout = 59, 61, 63
REQ_AddProperty, REQ_PutTreeScope = 3, 7
EL_SetFocus, EL_BuildUpdatedCache, EL_PatternAs, EL_CachedValue, EL_CachedChildren = 3, 9, 14, 12, 19
ARRAY_Length, ARRAY_Get = 3, 4
SUBTREE = 7
E_NOTAVAILABLE, E_TIMEOUT = 0x80040201, 0x80131505
BM_CLICK = 0x00F5

VT_I4, VT_BSTR, VT_BOOL, VT_R8 = 3, 8, 11, 5
VT_ARRAY = 0x2000

_released = collections.deque()       # COM pointers nobody holds any more; the worker lets them go


class _Ref:
    """One COM pointer, let go on the worker thread when nobody holds it."""
    __slots__ = ("ptr",)

    def __init__(self, ptr):
        self.ptr = ptr

    def __del__(self):
        if self.ptr and _released is not None:              # (None while Python ends)
            _released.append(self.ptr)


class Control:
    """One control of a window, as it was when it was read."""
    __slots__ = ("number", "role", "name", "group", "rect", "hwnd", "enabled", "checked", "expanded", "selected",
                 "focused", "value", "password", "read_only", "can", "auto_id", "class_name", "runtime_id", "hint",
                 "scale", "told", "columns", "_ref", "_index")

    def __init__(self, **kw):
        self.number = 0
        self.role = self.name = self.group = self.value = self.hint = ""
        self.scale = None                 # (lowest, highest) of a slider
        self.columns = ()                 # what stands beside a file in a list: its type, its size, its date
        self.told = None                  # what the program calls it, where name is what a person reads there
        self.checked = self.expanded = None
        self.enabled, self.selected, self.focused, self.password, self.read_only = True, False, False, False, False
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def state(self) -> list:
        s = []
        if self.checked is not None:
            s.append("checked" if self.checked else "unchecked")
        if self.expanded is not None:
            s.append("open" if self.expanded else "closed")
        if self.selected:
            s.append("selected")
        if not self.enabled:
            s.append("disabled")
        if self.role in ("field", "number field", "slider", "dropdown"):
            if self.password:
                s.append("password")
            elif self.value:
                s.append(f'holds "{_short(self.value, VALUE_MAX)}"')
            elif self.role == "field":
                s.append("empty")
        if self.scale and self.role == "slider":
            s.append(f"{self.scale[0]:g} to {self.scale[1]:g}")
        if self.read_only and self.role == "field":
            s.append("read only")
        if self.focused:
            s.append("has the cursor")
        return s + list(self.columns)

    def line(self) -> str:
        out = f'[{self.number}] {self.role} "{self.name}"'
        if self.group:
            out += f" in \"{self.group}\""
        if self.state:
            out += " (" + ", ".join(self.state) + ")"
        return out

    @property
    def middle(self):
        x, y, w, h = self.rect
        return x + w // 2, y + h // 2

    def __repr__(self):
        return f"Control({self.number}, {self.role!r}, {self.name!r})"


class Controls(list):
    """What controls() returns: the list, and what else was seen on the way."""

    def __init__(self, items=(), hwnd=0, title="", texts=(), dialog=False, partial=False, ms=0, framework=""):
        super().__init__(items)
        self.hwnd, self.title, self.partial, self.ms = hwnd, title, partial, ms
        self.texts = list(texts)          # the visible words that are not controls, in reading order
        self.dialog = dialog              # a dialog box (owned by another window, or it says so)
        self.framework = framework
        self.document = ""                # what the main document of the window holds, shortened
        self.scrolls = None               # share scrolled of the main scrolling part, None: nothing to scroll
        self.places = []                  # (rect, what, words) of all that is named there, words beside the controls too

    def by_number(self, n):
        return next((c for c in self if c.number == n), None)

    def signature(self) -> int:
        """Two looks at a window with the same signature show the same."""
        return hash((self.hwnd, self.title, tuple((c.role, c.name, c.checked, c.expanded, c.selected, c.enabled,
                                                   c.value) for c in self), tuple(self.texts), self.document))


def _short(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


GLYPHS = re.compile("[\ue000-\uf8ff\ufffc]")
UNSEEN = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")       # also inside a word: "kau\u200bfen"


def clean(text) -> str:
    """A name without icon-font glyphs, direction marks and line breaks."""
    return " ".join(GLYPHS.sub(" ", UNSEEN.sub("", text or "")).split())


# ---------------------------------------------------------------- COM

if WINDOWS:
    from ctypes import wintypes

    from win_uia import GUID, VARIANT, _guid

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32")
    ole32, oleaut32 = ctypes.WinDLL("ole32"), ctypes.WinDLL("oleaut32")
    oleaut32.SysStringLen.restype = ctypes.c_uint
    oleaut32.SysStringLen.argtypes = [ctypes.c_void_p]
    oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
    oleaut32.SysAllocStringLen.restype = ctypes.c_void_p
    oleaut32.SysAllocStringLen.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    oleaut32.VariantClear.argtypes = [ctypes.c_void_p]
    oleaut32.SafeArrayAccessData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    oleaut32.SafeArrayUnaccessData.argtypes = [ctypes.c_void_p]
    oleaut32.SafeArrayGetUBound.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_long)]
    HWND = ctypes.c_void_p
    WINEVENTPROC = ctypes.WINFUNCTYPE(None, HWND, ctypes.c_uint, HWND, ctypes.c_long, ctypes.c_long, ctypes.c_uint, ctypes.c_uint)
    for _name, _res, _args in (
            ("GetForegroundWindow", HWND, []), ("GetWindow", HWND, [HWND, ctypes.c_uint]),
            ("GetAncestor", HWND, [HWND, ctypes.c_uint]), ("IsWindow", ctypes.c_bool, [HWND]),
            ("IsWindowVisible", ctypes.c_bool, [HWND]), ("IsWindowEnabled", ctypes.c_bool, [HWND]),
            ("IsIconic", ctypes.c_bool, [HWND]), ("IsHungAppWindow", ctypes.c_bool, [HWND]),
            ("GetWindowThreadProcessId", ctypes.c_uint, [HWND, ctypes.POINTER(ctypes.c_uint)]),
            ("GetClassNameW", ctypes.c_int, [HWND, ctypes.c_wchar_p, ctypes.c_int]),
            ("GetWindowTextW", ctypes.c_int, [HWND, ctypes.c_wchar_p, ctypes.c_int]),
            ("GetWindowRect", ctypes.c_bool, [HWND, ctypes.POINTER(wintypes.RECT)]),
            ("WindowFromPoint", HWND, [wintypes.POINT]), ("GetDC", HWND, [HWND]),
            ("ReleaseDC", ctypes.c_int, [HWND, HWND]), ("PrintWindow", ctypes.c_bool, [HWND, HWND, ctypes.c_uint]),
            ("SetThreadDpiAwarenessContext", ctypes.c_void_p, [ctypes.c_void_p]),
            ("GetWindowLongW", ctypes.c_long, [HWND, ctypes.c_int]),
            ("PostMessageW", ctypes.c_bool, [HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]),
            ("SendMessageTimeoutW", ctypes.c_ssize_t, [HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t, ctypes.c_uint,
                                                       ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t)]),
            ("keybd_event", None, [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_size_t]),
            ("PostThreadMessageW", ctypes.c_bool, [ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]),
            ("SetWinEventHook", HWND, [ctypes.c_uint, ctypes.c_uint, HWND, WINEVENTPROC, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]),
            ("UnhookWinEvent", ctypes.c_bool, [HWND]),
            ("GetMessageW", ctypes.c_int, [ctypes.POINTER(wintypes.MSG), HWND, ctypes.c_uint, ctypes.c_uint]),
            ("PeekMessageW", ctypes.c_bool, [ctypes.POINTER(wintypes.MSG), HWND, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]),
            ("DispatchMessageW", ctypes.c_ssize_t, [ctypes.POINTER(wintypes.MSG)])):
        _f = getattr(user32, _name)
        _f.restype, _f.argtypes = _res, _args
    for _name, _res, _args in (
            ("CreateCompatibleDC", HWND, [HWND]), ("SelectObject", HWND, [HWND, HWND]), ("DeleteDC", ctypes.c_bool, [HWND]),
            ("DeleteObject", ctypes.c_bool, [HWND]),
            ("BitBlt", ctypes.c_bool, [HWND] + [ctypes.c_int] * 4 + [HWND, ctypes.c_int, ctypes.c_int, ctypes.c_uint]),
            ("CreateDIBSection", HWND, [HWND, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), HWND,
                                        ctypes.c_uint])):
        _f = getattr(gdi32, _name)
        _f.restype, _f.argtypes = _res, _args
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, HWND, ctypes.c_void_p)
    user32.EnumWindows.argtypes = [WNDENUMPROC, ctypes.c_void_p]
    user32.EnumChildWindows.argtypes = [HWND, WNDENUMPROC, ctypes.c_void_p]

    PP = ctypes.POINTER(ctypes.c_void_p)
    P_HR = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
    P_INT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int)
    P_OUT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, PP)
    P_OUTINT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))
    P_OUTDOUBLE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_double))
    P_INTOUT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, PP)
    P_PTROUT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, PP)
    P_PTRPTROUT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, PP)
    P_PATTERN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(GUID), PP)
    P_PROP = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(VARIANT))
    P_PTR = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)
    P_DOUBLE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_double)
    P_2DOUBLE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_double, ctypes.c_double)
    P_2INT = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int)
    P_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    P_FIND = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, PP)
    P_ENDS = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int)
    P_MOVE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int))
    P_SAME = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))


class ComError(OSError):
    def __init__(self, hr, where=""):
        self.hr = hr & 0xFFFFFFFF
        super().__init__(f"UI Automation {where}: {self.hr:#x}")


def _method(ptr, index, proto):
    table = ctypes.cast(ptr, ctypes.POINTER(PP))[0]
    return proto(table[index])


def _call(ptr, index, proto, *args):
    hr = _method(ptr, index, proto)(ptr, *args)
    if hr < 0:
        raise ComError(hr, f"method {index}")
    return hr


def _obj(ptr, index, proto, *args):
    out = ctypes.c_void_p()
    _call(ptr, index, proto, *args, ctypes.byref(out))
    return _Ref(out.value) if out.value else None


def _bstr(ptr, index, proto, *args) -> str:
    out = ctypes.c_void_p()
    _call(ptr, index, proto, *args, ctypes.byref(out))
    if not out.value:
        return ""
    try:
        return ctypes.wstring_at(out.value, oleaut32.SysStringLen(out.value))
    finally:
        oleaut32.SysFreeString(out.value)


def _array(ptr, kind):
    """A one-dimensional SAFEARRAY of 32 bit integers or doubles as a tuple."""
    top = ctypes.c_long()
    if oleaut32.SafeArrayGetUBound(ptr, 1, ctypes.byref(top)) < 0 or top.value < 0:
        return ()
    data = ctypes.c_void_p()
    if oleaut32.SafeArrayAccessData(ptr, ctypes.byref(data)) < 0:
        return ()
    try:
        return tuple(ctypes.cast(data, ctypes.POINTER(kind))[0:top.value + 1])
    finally:
        oleaut32.SafeArrayUnaccessData(ptr)


def _variant_value(v):
    if v.vt == VT_BSTR:
        return ctypes.wstring_at(v.val, oleaut32.SysStringLen(v.val)) if v.val else ""
    if v.vt == VT_BOOL:
        return bool(v.val & 0xFFFF)
    if v.vt == VT_I4:
        return ctypes.c_int(v.val & 0xFFFFFFFF).value
    if v.vt == VT_R8:
        return ctypes.cast(ctypes.byref(ctypes.c_longlong(v.val)), ctypes.POINTER(ctypes.c_double))[0]
    if v.vt == VT_ARRAY | VT_I4:
        return _array(v.val, ctypes.c_long)
    if v.vt == VT_ARRAY | VT_R8:
        return _array(v.val, ctypes.c_double)
    return None


class _Worker:
    """One thread with its own UI Automation client; run() puts a job on it
    and waits at most until the deadline."""

    def __init__(self):
        self.jobs = queue.Queue()
        self.stuck = False
        self.auto = None
        self.thread = threading.Thread(target=self._loop, name="win-controls", daemon=True)
        self.thread.start()

    def _loop(self):
        ole32.CoInitializeEx(None, 0)                       # multithreaded: pointers work on every worker
        try:
            # physical pixels, like UI Automation's rectangles, whatever the process itself is
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:  # noqa: BLE001 — older Windows: the process decides
            pass
        while True:
            job = self.jobs.get()
            if job is None:
                return
            fn, box, done = job
            try:
                box["value"] = fn(self)
            except BaseException as e:  # noqa: BLE001 — handed to whoever waits
                box["error"] = e
            done.set()
            fn = box = done = job = None
            if self.stuck:
                return                                      # replaced while it was held up
            while _released:
                try:
                    p = _released.popleft()
                    _method(p, 2, P_RELEASE)(p)
                except Exception:  # noqa: BLE001 — its program may be gone
                    pass

    def client(self):
        """(the automation object, a cache request for whole trees, one for a single element)."""
        if self.auto is None:
            self.auto = self._create()
            self.tree_request = self._request(CACHED, SUBTREE)
            self.one_request = self._request(CHECKED, 1)
        return self.auto.ptr

    def _create(self):
        for clsid, iid in ((CLSID_CUIAutomation8, IID_IUIAutomation2), (CLSID_CUIAutomation, IID_IUIAutomation)):
            out = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(ctypes.byref(_guid(clsid)), None, 1, ctypes.byref(_guid(iid)), ctypes.byref(out))
            if hr == 0 and out.value:
                if iid == IID_IUIAutomation2:
                    # By itself it gives a control the focus before every action, and waits two seconds for
                    # that in a window behind others.
                    for at, ms in ((AUTO2_PutAutoSetFocus, 0), (AUTO2_PutConnectionTimeout, BUSY_AFTER),
                                   (AUTO2_PutTransactionTimeout, 2500)):
                        try:
                            _call(out.value, at, P_INT, ms)
                        except ComError:
                            pass
                return _Ref(out.value)
        raise ComError(hr, "client")

    def _request(self, props, scope):
        req = _obj(self.auto.ptr, AUTO_CreateCacheRequest, P_OUT)
        for p in props:
            _call(req.ptr, REQ_AddProperty, P_INT, p)
        _call(req.ptr, REQ_PutTreeScope, P_INT, scope)
        return req


_worker = None
_worker_lock = threading.Lock()


def _run(fn, deadline):
    """fn(worker) on the worker thread; its result, or NoAnswer after the deadline."""
    global _worker
    if not WINDOWS:
        raise ControlError(tr("Controlling programs works on Windows only for now."))
    with _worker_lock:
        if _worker is None or _worker.stuck or not _worker.thread.is_alive():
            _worker = _Worker()
        w = _worker
        box, done = {}, threading.Event()
        w.jobs.put((fn, box, done))
    if not done.wait(deadline):
        w.stuck = True
        core.log.info("windows controls: no answer within %.1f s", deadline)
        raise NoAnswer(tr("The program does not answer right now."))
    if "error" in box:
        e = box["error"]
        if isinstance(e, ComError):
            if e.hr == E_NOTAVAILABLE:
                raise Changed(tr("That control is no longer there.")) from None
            core.log.info("windows controls: %s", e)
            raise ControlError(tr("The program did not take that.")) from None
        raise e
    return box.get("value")


# ---------------------------------------------------------------- what stirs

class Stir:
    """Notes when something changes in a program's windows: Windows tells
    screen readers of it (WinEvents), and this listens on a thread of its own
    from follow() until stop(). Only the time is kept. Not every kind of
    program sends them (`heard` stays 0 then), so silence alone proves
    nothing: who asks looks at the window as well."""
    # menus, dialogs, a window in front: of every program. Within one: created … reordered (0x8000-4), selected,
    # state (8006-A), name, description, value (800C-E); not the focus and not what only moved.
    ALL = ((0x0003, 0x0007), (0x0010, 0x0011))
    ONE = ((0x8000, 0x8004), (0x8006, 0x800A), (0x800C, 0x800E))
    CARET, CURSOR = -8, -9

    def __init__(self):
        self.last = 0.0             # time.monotonic() of the last change
        self.heard = 0
        self._pid = 0
        self._thread_id = 0
        self._ready = threading.Event()
        self._thread = None

    def follow(self, hwnd):
        """From now on the program this window belongs to."""
        if not WINDOWS or not hwnd:
            return self
        pid, cls, _ = _window(hwnd)
        inner = _hosted(hwnd) if cls == FRAME else 0
        pid = _window(inner)[0] if inner else pid       # a Store app sits in a window of another program
        if pid == self._pid and self._thread is not None and self._thread.is_alive():
            return self
        self._pid = pid
        if self._thread is None or not self._thread.is_alive():
            self._ready.clear()
            self._thread = threading.Thread(target=self._loop, name="win-stir", daemon=True)
            self._thread.start()
            self._ready.wait(0.5)
        else:
            user32.PostThreadMessageW(self._thread_id, 0x8000, 0, 0)
        return self

    def stop(self):
        if self._thread is not None and self._thread_id:
            user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)       # WM_QUIT
        self._thread = None

    def quiet_for(self) -> float:
        return time.monotonic() - self.last

    def _loop(self):
        @WINEVENTPROC
        def told(_hook, event, _hwnd, thing, _child, _thread, _ms):
            if thing not in (self.CARET, self.CURSOR):
                self.last = time.monotonic()
                self.heard += 1

        def hook(ranges, pid):
            return [h for h in (user32.SetWinEventHook(a, b, None, told, pid, 0, 0x0002) for a, b in ranges) if h]     # not our own process
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        always, of_one = [], []
        msg = wintypes.MSG()
        try:
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)           # (now it has a queue to post to)
            always, of_one = hook(self.ALL, 0), hook(self.ONE, self._pid)
            self._ready.set()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x8000:
                    for h in of_one:
                        user32.UnhookWinEvent(h)
                    of_one = hook(self.ONE, self._pid)
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for h in always + of_one:
                user32.UnhookWinEvent(h)
            self._ready.set()


# ---------------------------------------------------------------- windows

def _window(hwnd):
    """(process, class, title) of a window."""
    pid = ctypes.c_uint()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    cls = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, cls, 128)
    title = ctypes.create_unicode_buffer(300)
    if not user32.IsHungAppWindow(hwnd):
        user32.GetWindowTextW(hwnd, title, 300)
    return pid.value, cls.value, title.value


POPUPS = ("#32768", "ComboLBox", "DropDown", "Xaml_WindowedPopupClass", "PopupHost", "MicrosoftWindowsTooltip")


FRAME = "ApplicationFrameWindow"


def _hosted(hwnd):
    """The window of the Store app inside its frame, 0 while there is none."""
    found = []

    @WNDENUMPROC
    def each(h, _):
        if _window(h)[1] == "Windows.UI.Core.CoreWindow":
            found.append(h)
        return not found
    user32.EnumChildWindows(hwnd, each, 0)
    return found[0] if found else 0


def _popups(hwnd):
    """Menus, drop-down lists and flyouts that belong to the window but are
    windows of their own, topmost first."""
    pid, _, _ = _window(hwnd)
    out = []

    @WNDENUMPROC
    def each(h, _):
        if h != hwnd and user32.IsWindowVisible(h):
            p, cls, _t = _window(h)
            if p == pid and cls != "tooltips_class32":
                owner = user32.GetWindow(h, 4)
                while owner and owner != hwnd:
                    owner = user32.GetWindow(owner, 4)
                popup = user32.GetWindowLongW(h, -16) & 0x80000000
                r = wintypes.RECT()
                user32.GetWindowRect(h, ctypes.byref(r))
                if r.right - r.left > 3 and r.bottom - r.top > 3 and (
                        cls.startswith(POPUPS) or (owner == hwnd and popup)):
                    out.append(h)
        return len(out) < 8
    user32.EnumWindows(each, 0)
    return out


def _child_at(hwnd, x, y, kind):
    """The window of that class inside hwnd at a point of the screen, or 0."""
    found = []

    @WNDENUMPROC
    def each(h, _):
        if user32.IsWindowVisible(h) and _window(h)[1] == kind:
            r = _rect(h)
            if r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]:
                found.append(h)
        return True
    user32.EnumChildWindows(hwnd, each, 0)
    return found[-1] if found else 0


def _rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


# ---------------------------------------------------------------- reading

class _Node:
    __slots__ = ("ref", "parent", "type", "name", "rect", "p", "children", "last")

    def __init__(self, ref, parent):
        self.ref, self.parent, self.children = ref, parent, []
        self.p = {}
        self.last = 0


def _prop(el, prop, v):
    """A property out of the cache; None when the program does not say."""
    v.vt = 0
    hr = _method(el, EL_CachedValue, P_PROP)(el, prop, ctypes.byref(v))
    if hr < 0 or v.vt in (0, 1):
        return None
    value = _variant_value(v)
    if v.vt not in (VT_I4, VT_BOOL, VT_R8):
        oleaut32.VariantClear(ctypes.byref(v))
    return value


def _tree(worker, hwnd, end, nodes, partial, root=None):
    """The window's tree with every property in it, in document order; root:
    an element read with all below it, in place of a window."""
    auto = worker.client()
    root = root or _obj(auto, AUTO_ElementFromHandleBuildCache, P_PTRPTROUT, ctypes.c_void_p(hwnd), worker.tree_request.ptr)
    if root is None:
        return
    v = VARIANT()
    stack = [(root, -1)]
    while stack:
        if len(nodes) >= MAX_ELEMENTS or time.monotonic() > end:
            partial.append(True)
            break
        ref, parent = stack.pop()
        node = _Node(ref, parent)
        el = ref.ptr
        node.type = _prop(el, P_TYPE, v) or 0
        at = len(nodes)
        nodes.append(node)
        if parent >= 0:
            nodes[parent].children.append(at)
        if node.type in (SCROLLBAR, TITLEBAR, TOOLTIP):
            node.name, node.rect = "", (0, 0, 0, 0)
            continue                                       # its arrows and thumbs are not for a model
        node.name = clean(_prop(el, P_NAME, v))
        r = _prop(el, P_RECT, v) or (0, 0, 0, 0)
        node.rect = tuple(int(x) if -1e6 < x < 1e6 else 0 for x in r)
        node.p[P_OFFSCREEN] = _prop(el, P_OFFSCREEN, v)
        kids = ctypes.c_void_p()
        if _method(el, EL_CachedChildren, P_OUT)(el, ctypes.byref(kids)) >= 0 and kids.value:
            kids = _Ref(kids.value)
            n = ctypes.c_int()
            _call(kids.ptr, ARRAY_Length, P_OUTINT, ctypes.byref(n))
            children = []
            for i in range(n.value):
                child = ctypes.c_void_p()
                _call(kids.ptr, ARRAY_Get, P_INTOUT, i, ctypes.byref(child))
                if child.value:
                    children.append((_Ref(child.value), at))
            stack.extend(reversed(children))


def _pressed_in(found):
    """LibreOffice says of "Bold" only through the older interface that it is
    on. (Not seen, the model took a heading that was bold for a plain one,
    pressed the button again, and it was plain.)"""
    for c in found:
        if c.role == "button" and c.checked is None and c.enabled:
            lp, state = _pattern(c._ref.ptr, LEGACY), ctypes.c_int()
            if lp and _method(lp.ptr, 11, P_OUTINT)(lp.ptr, ctypes.byref(state)) >= 0 and state.value & 8:       # CurrentState, STATE_SYSTEM_PRESSED
                c.checked = True


def _paragraphs(nodes, cls):
    """LibreOffice shows the paragraphs of a letter as parts without a name;
    their words are to be had from the older interface only. Afterwards they
    are texts as in any other window."""
    if not cls.startswith("SAL"):
        return
    on_paper = set()
    for i, n in enumerate(nodes):
        if n.type == DOCUMENT or n.parent in on_paper:
            on_paper.add(i)
            if n.type == CUSTOM and not n.name and not n.children:
                lp = _pattern(n.ref.ptr, LEGACY)
                words = clean(_bstr(lp.ptr, 8, P_OUT) or "") if lp else ""      # CurrentValue
                if words:
                    n.name, n.type = words, TEXT


def _overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    w = min(ax + aw, bx + bw) - max(ax, bx)
    h = min(ay + ah, by + bh) - max(ay, by)
    return max(0, w), max(0, h)


def above_type(i, nodes):
    return nodes[i].type if i >= 0 else 0


def _within(a, b):
    w, h = _overlap(a, b)
    return w * h >= 0.6 * a[2] * a[3]


def _inner_text(nodes, i, limit=80):
    """The words inside an element that has no name of its own."""
    out, stack, seen = [], list(reversed(nodes[i].children)), 0
    while stack and seen < 40 and sum(map(len, out)) < limit:
        j = stack.pop()
        seen += 1
        n = nodes[j]
        if n.name and n.name not in out:
            out.append(n.name)
        else:
            stack.extend(reversed(n.children))
    return _short(" ".join(out), limit)


def _read_controls(worker, hwnd, end, painted=True):
    began = time.monotonic()
    pid, cls, title = _window(hwnd)
    out = Controls(hwnd=hwnd, title=title)
    v = VARIANT()
    partial = []
    popups = _popups(hwnd)
    values = rows_read = 0
    known = []                                             # where the program names something (for win_ocr)
    hosted = cls == FRAME
    for h in popups + [hwnd]:
        nodes = []
        try:
            _tree(worker, h, end, nodes, partial)
            if h == hwnd and hosted and not any(_prop(n.ref.ptr, P_PID, v) != pid for n in nodes):
                inner = _hosted(hwnd)                      # the app itself is a window of another program
                if inner:
                    _tree(worker, inner, end, nodes, partial)
            if h == hwnd and cls.startswith("Chrome_WidgetWin") and not _page_there(nodes):
                # Chromium builds its tree only once somebody asks: ask again.
                for wait in WAKING:
                    if time.monotonic() + wait > end:
                        break
                    time.sleep(wait)
                    nodes = []
                    _tree(worker, h, end, nodes, partial)
                    if _page_there(nodes):
                        break
            _paragraphs(nodes, cls)
        except ComError:
            if h == hwnd:
                raise
            continue                                       # a menu that closed meanwhile
        if not nodes:
            continue
        area = _rect(h)
        if h == hwnd:
            out.framework = _prop(nodes[0].ref.ptr, P_CLASS, v) or cls
        found = []
        inside = {}                                        # node -> the control it is a part of
        texts = []
        for i, n in enumerate(nodes):
            parent = n.parent
            inside[i] = inside.get(parent, -1) if parent >= 0 else -1
            if inside[i] >= 0 and not _within(n.rect, nodes[inside[i]].rect):
                inside[i] = -1                             # a tab holds its whole page in some programs
            if n.type in (SCROLLBAR, TITLEBAR, TOOLTIP) or i == 0:
                continue
            w, ht = _overlap(n.rect, area)
            seen = w >= 3 and ht >= 3 and not n.p.get(P_OFFSCREEN)
            el = n.ref.ptr
            if n.type == TEXT and seen and n.name and inside[i] < 0:
                texts.append((n.rect[1], n.rect[0], n.name))
                known.append((n.rect, "text", n.name))
            role = ROLES.get(n.type)
            if role is None and n.type == DOCUMENT:
                if _prop(el, P_FOCUSABLE, v) and (_prop(el, P_VALUE_READONLY, v) is False if _prop(el, P_HAS_VALUE, v)
                                                  else _prop(el, P_HAS_TEXT, v) and _written_in(el)):
                    role = "field"
            if role is None and n.type in OTHERS and seen and (n.name or n.type != TEXT):
                press = _prop(el, P_HAS_INVOKE, v) or _prop(el, P_HAS_TOGGLE, v)
                if press and inside[i] < 0 and not (n.type in (GROUP, PANE) and len(n.children) > 6):
                    role = "button"
            if role == "field" and above_type(inside[i], nodes) == 50007:
                continue                                   # the columns of a file in a list
            if hosted and _prop(el, P_PID, v) == pid:
                continue                                   # the frame around a Store app: its title bar
            if role is None or not seen:
                if role in ("list item", "row", "tree item") and not seen:
                    inside[i] = i                          # its words are not on the screen either
                continue
            above = inside[i]
            if above >= 0 and role == "button" and (not n.name or ROLES.get(nodes[above].type) == "dropdown"):
                continue                                   # the arrow of a list item, a dropdown
            c = Control(role=role, name=_short(n.name, NAME_MAX), rect=n.rect, hwnd=h, _ref=n.ref, _index=i,
                        enabled=_prop(el, P_ENABLED, v) is not False, focused=bool(_prop(el, P_FOCUS, v)),
                        password=bool(_prop(el, P_PASSWORD, v)),
                        read_only=_prop(el, P_VALUE_READONLY, v) is True and bool(_prop(el, P_HAS_VALUE, v)),
                        auto_id=_prop(el, P_ID, v) or "", class_name=_prop(el, P_CLASS, v) or "",
                        runtime_id=_prop(el, P_RUNTIME, v) or (), selected=False, can=set())
            if n.type == 50007 and role == "list item" and rows_read < 80 and time.monotonic() < end - 0.5:
                cells = [k for k in n.children if nodes[k].type == 50004]
                rows_read += bool(cells)
                c.columns = tuple(x for k in cells[1:6] if (x := _cell(nodes[k].ref)))
            for what, has in (("invoke", P_HAS_INVOKE), ("toggle", P_HAS_TOGGLE), ("select", P_HAS_SELECT),
                              ("expand", P_HAS_EXPAND), ("value", P_HAS_VALUE), ("range", P_HAS_RANGE),
                              ("text", P_HAS_TEXT)):
                if _prop(el, has, v):
                    c.can.add(what)
            if "toggle" in c.can:
                t = _prop(el, P_TOGGLED, v)
                c.checked = None if t is None else t == 1
                if role == "button" and (n.type == 50000 or n.type in OTHERS):
                    c.role = "switch"
            if "select" in c.can:
                c.selected = bool(_prop(el, P_SELECTED, v))
                if role == "radio":
                    c.checked, c.selected = c.selected, False
            if "expand" in c.can:
                x = _prop(el, P_EXPANDED, v)
                c.expanded = None if x in (None, 3) else x in (1, 2)
            if role == "slider" or (role == "number field" and "range" in c.can):
                _read_slider(c, _prop(el, P_RANGE_VALUE, v))
            if not c.name:
                c.name = _inner_text(nodes, i)
            if not c.name:
                c.name = _short(clean(_prop(el, P_HELP, v)), NAME_MAX)
            if not c.name and c.auto_id and not c.auto_id.isdigit() and role not in ("list item", "row"):
                c.hint = _short(c.auto_id, 40)
            if role not in ("list item", "row", "tree item", "field", "dropdown") or above < 0:
                inside[i] = i
            elif above >= 0:
                inside[i] = above
            found.append(c)
            if len(out) + len(found) >= MAX_CONTROLS:
                partial.append(True)
                break
        found = _without_doubles(found, nodes)
        found = _rows(found, nodes, end)
        for c in found:
            if c.role == "field" and PASSWORD_NAME.search(f"{c.name} {c.hint}"):
                c.password = True                  # its program does not say so; what it holds is not read
            if c.role in ("field", "dropdown", "number field") and not c.password and not c.value and values < MAX_VALUES \
                    and time.monotonic() < end:
                values += 1
                c.value = _value_of(c, 400)
                # (a line to fill in, a file being renamed, is no document)
                if c.role == "field" and c.value and len(c.value) > len(out.document) and (c.rect[3] >= 60 or "\n" in c.value):
                    out.document = c.value[:400]
        _groups(found, nodes)
        out.extend(found)
        known += [(c.rect, c.role, c.name) for c in found]
        if cls.startswith("SAL"):
            _pressed_in(found)
        out.places = known + [(n.rect, KINDS[n.type], n.name) for n in nodes if n.type in KINDS and not n.p.get(P_OFFSCREEN)]
        texts.sort(key=lambda t: (t[0] // 8, t[1]))
        seen_words = {c.name for c in found}
        for _, _, t in texts:
            if t not in seen_words and len(out.texts) < 250:
                seen_words.add(t)
                out.texts.append(t)
        if h == hwnd:
            best = 0
            for n in nodes:
                if n.type in (SCROLLBAR, TITLEBAR, TOOLTIP):
                    continue
                size = n.rect[2] * n.rect[3]
                if size > best and _prop(n.ref.ptr, P_HAS_SCROLL, v) and _prop(n.ref.ptr, P_SCROLLS, v):
                    best = size
                    out.scrolls = max(0.0, min(100.0, _prop(n.ref.ptr, P_SCROLL_PERCENT, v) or 0.0)) / 100
    owner = user32.GetWindow(hwnd, 4)
    out.dialog = cls == "#32770" or bool(owner and user32.IsWindowVisible(owner) and not user32.IsWindowEnabled(owner))
    if painted and not (popups or partial):
        import win_ocr
        win_ocr.fill(out, hwnd, known, title)              # words that are only painted, where there is little else
    for n, c in enumerate(out, 1):
        c.number = n
    out.partial = bool(partial)
    out.ms = round((time.monotonic() - began) * 1000)
    return out


def _page_there(nodes):
    """Does a Chromium window's tree hold its page yet (a document with
    something in it)?"""
    return any(n.type == DOCUMENT and n.children for n in nodes)


def _without_doubles(found, nodes):
    """Without what a program reports twice: a control inside a control with
    the same words and nearly the same place (a list item and the button that
    fills it). The one that can be pressed stays."""
    by_index = {c._index: c for c in found}
    gone = set()
    for c in found:
        i = nodes[c._index].parent
        while i >= 0:
            p = by_index.get(i)
            if p is not None and p.name == c.name and p._index not in gone and c.role not in ("field", "dropdown"):
                keep_outer = bool(p.can & {"invoke", "toggle", "select"}) or not c.can & {"invoke", "toggle", "select"}
                gone.add(c._index if keep_outer else p._index)
                break
            i = nodes[i].parent
    return [c for c in found if c._index not in gone]


IN_ROWS = ("list item", "row", "tree item")
COUNTED = re.compile(r"(?:^|\s)(?:zeile|row|wiersz|ligne|fila|riga|rij)\s*-?\d+$", re.I)


def _rows(found, nodes, end):
    """Rows by what a person picks them by. Many programs give a row a name
    nobody sees (its class, "Row 3") or only that of its first column, and a
    mail is then opened by its subject while the sender stands beside it: a
    name nobody can read there gives way to the words of the cells, else these
    words come along as the group."""
    out, lines, asked = [], {}, 0
    for c in found:
        if c.role not in IN_ROWS:
            out.append(c)
            continue
        node = nodes[c._index]
        cells, stack, seen = [], list(reversed(node.children)), 0
        while stack and seen < 30 and len(cells) < 8:
            n = nodes[stack.pop()]
            seen += 1
            if n.type in (50004, 50007, 50024, 50029, SCROLLBAR) or n.p.get(P_OFFSCREEN):
                continue                                   # the columns of a file in a folder; what hangs below it in a tree
            words = n.name if n.type in (TEXT, 50005, CUSTOM, GROUP, PANE) else ""
            if words and not n.children and _within(n.rect, node.rect):
                if words not in cells:
                    cells.append(words)
            else:
                stack.extend(reversed(n.children))
        if COUNTED.search(c.name) and "value" in c.can and asked < 250 and time.monotonic() < end:
            asked += 1                                     # a cell of a grid called by its place: what it holds is what stands there
            held = _short(clean(_full_value(c._ref.ptr)), NAME_MAX)
            if held:
                c.told, c.name = c.told or c.name, held
        elif cells and c.name not in cells:
            has = set(re.findall(r"\w+", c.name.lower()))
            if not has & set(re.findall(r"\w+", " ".join(cells).lower())):
                c.told = c.name
                c.name = _short(" · ".join(cells), NAME_MAX)
                cells = []
        rest = [w for w in cells if w not in c.name]
        if rest:
            c.group = _short(" · ".join(rest), 50)
        # columns that are entries of their own beside each other: one line of the same list
        line = node.parent, c.rect[1] // 4, c.rect[3]
        first = lines.setdefault(line, [])
        if not cells and first and c.role == "tree item" and first[0].rect[0] < c.rect[0] and not c.told:
            first.append(c)                                # a tree has one entry a line: this is a further column of it
            continue
        first.append(c)
        out.append(c)
    for (above, _, _), line in lines.items():
        if not 2 <= len(line) <= 8 or not {above_type(above, nodes), above_type(nodes[above].parent, nodes)} & {50023, 50028, 50036}:
            continue                                       # (pictures of files lie side by side as well)
        line.sort(key=lambda c: c.rect[0])
        for c in line:
            beside = " · ".join(o.name for o in line if o is not c and o.name)
            if beside and not c.group:
                c.group = _short(beside, 50)
    return out


def _written_in(el) -> bool:
    """Can the text of a document be changed? Asked of the text itself, for
    one that has no value (the formatted text of many programs)."""
    tp = _pattern(el, TEXTS)
    try:
        r = _obj(tp.ptr, 7, P_OUT) if tp else None         # DocumentRange
        if r is None:
            return False
        v = VARIANT()
        _call(r.ptr, 9, P_PROP, 40015, ctypes.byref(v))    # GetAttributeValue(IsReadOnly)
        return v.vt == VT_BOOL and not _variant_value(v)
    except ComError:
        return False


def _read_slider(c, value):
    """Where a slider stands and from where to where it goes."""
    track = _trackbar(c)
    if track:
        at, low, high = _track(track)
        c.value, c.scale = f"{at:g}", (low, high)
        return
    c.value = "" if value is None or "range" not in c.can and "value" in c.can else f"{value:g}"
    if "range" in c.can and c.role == "slider":
        rp = _pattern(c._ref.ptr, RANGE)
        try:
            low, high = _double(rp, 7), _double(rp, 6)      # CurrentMinimum, CurrentMaximum
        except (ComError, AttributeError):
            return
        if -1e9 < low < high < 1e9:
            c.scale = low, high


def _double(pattern, at):
    x = ctypes.c_double()
    _call(pattern.ptr, at, P_OUTDOUBLE, ctypes.byref(x))
    return x.value


def _groups(found, nodes):
    """Where a control sits, when another one has the same role and name: the
    largest part of the window around it that holds none of its twins, by its
    name or else its words."""
    same = collections.defaultdict(list)
    for c in found:
        same[c.role, c.name, c.group].append(c)
    for twins in same.values():
        if len(twins) < 2 or len(twins) > 60:
            continue
        paths = []
        for c in twins:
            path, i = [], c._index
            while i >= 0:
                path.append(i)
                i = nodes[i].parent
            paths.append(path)
        count = collections.Counter(i for p in paths for i in p)
        for c, path in zip(twins, paths):
            own = [i for i in path[1:] if count[i] == 1]
            for i in reversed(own):
                where = nodes[i].name if nodes[i].name != c.name else ""
                where = where or _inner_text(nodes, i).replace(c.name, "", 1).strip()
                if where:
                    c.group = _short(where, 50)
                    break


def _cell(ref) -> str:
    """What stands in a column beside a file: "PDF-Dokument", "12 KB"."""
    try:
        vp = _pattern(ref.ptr, VALUE)
        return _short(clean(_bstr(vp.ptr, 4, P_OUT)), 40) if vp else ""
    except ComError:
        return ""


def _value_of(c, limit):
    """What a field holds now, shortened; "" when it does not say."""
    try:
        if "text" in c.can and "range" not in c.can:
            tp = _pattern(c._ref.ptr, TEXTS)
            if tp:
                r = _obj(tp.ptr, 7, P_OUT)                   # DocumentRange
                if r:
                    return _bstr(r.ptr, 12, P_INTOUT, limit).replace("\r", "\n").strip("\n")
        if "value" in c.can:
            vp = _pattern(c._ref.ptr, VALUE)
            if vp:
                return _bstr(vp.ptr, 4, P_OUT)[:limit]
        if c.role == "dropdown":                            # some name what is chosen in them only this way, older ones only to who asks their window
            return _chosen_in(c._ref.ptr)[:limit] or _said_by_window(_method_prop(c._ref.ptr, P_HWND) or 0, limit)
    except ComError:
        pass
    return ""


def _chosen_in(el) -> str:
    sp = _pattern(el, CHOSEN)
    several = _obj(sp.ptr, 3, P_OUT) if sp else None        # GetCurrentSelection
    if not several:
        return ""
    n = ctypes.c_int()
    _call(several.ptr, 3, P_OUTINT, ctypes.byref(n))
    one = _obj(several.ptr, 4, P_INTOUT, 0) if n.value == 1 else None
    return _bstr(one.ptr, 23, P_OUT) if one else ""         # its name, as it is now


def _said_by_window(h, limit) -> str:
    if not h or "combobox" not in _window(h)[1].lower():
        return ""
    text, out = ctypes.create_unicode_buffer(limit + 1), ctypes.c_size_t()
    ok = user32.SendMessageTimeoutW(ctypes.c_void_p(h), 0x000D, limit + 1, ctypes.cast(text, ctypes.c_void_p).value, 0x0002, 300, ctypes.byref(out))        # WM_GETTEXT
    return text.value if ok else ""


def controls(hwnd, deadline=DEADLINE, painted=True) -> Controls:
    """The controls of a window (see the module), numbered from 1. painted
    False: no picture is taken for the words a window only paints."""
    if not WINDOWS:
        raise ControlError(tr("Controlling programs works on Windows only for now."))
    if not hwnd or not user32.IsWindow(hwnd):
        raise Changed(tr("That window is no longer there."))
    if user32.IsHungAppWindow(hwnd):
        raise NoAnswer(tr("The program does not answer right now."))
    end = time.monotonic() + deadline
    return _run(lambda w: _read_controls(w, hwnd, end, painted), deadline + 1.5)


# ---------------------------------------------------------------- acting

ACTIONS = ("click", "double", "right", "set", "append", "focus", "expand", "collapse", "scroll", "check", "uncheck", "mark")


def _pattern(el, which):
    out = ctypes.c_void_p()
    hr = _method(el, EL_PatternAs, P_PATTERN)(el, which[0], ctypes.byref(_guid(which[1])), ctypes.byref(out))
    return _Ref(out.value) if hr >= 0 and out.value else None


def _look_again(worker, c):
    """The control right before acting: a fresh look at the same element. Its
    current state as {property: value}, or Changed."""
    worker.client()
    new = _obj(c._ref.ptr, EL_BuildUpdatedCache, P_PTROUT, worker.one_request.ptr)
    if new is None:
        raise Changed(tr("That control is no longer there."))
    v = VARIANT()
    now = {p: _prop(new.ptr, p, v) for p in CHECKED}
    if tuple(now[P_RUNTIME] or ()) != tuple(c.runtime_id or ()):
        raise Changed(tr("The window changed meanwhile."))
    named, known = clean(now[P_NAME]), c.name if c.told is None else c.told
    if named and known and _short(named, NAME_MAX) != known and c.role not in ("field", "dropdown", "number field"):
        # a list that scrolled gives its rows new contents under the old identity; a counter in a
        # name ("Inbox (3)") may move on, but not the number of an invoice or a price
        counter = r"\(\d+\)|\d+(?= (?:ungelesen|unread|neue?|new)\b)" if c.role in IN_ROWS or re.search("[€$£]|EUR", named + known) else r"\d+"
        if re.sub(counter, "#", _short(named, NAME_MAX)) != re.sub(counter, "#", known):
            raise Changed(tr("The window changed meanwhile."))
    if now[P_ENABLED] is False:
        raise ControlError(tr("“{name}” cannot be used right now.", name=c.name or c.role))
    if now[P_PASSWORD]:
        c.password = True
    r = now[P_RECT]
    if now[P_OFFSCREEN] and not (r and 0 < r[2] < 1e6) and not _pattern(new.ptr, SCROLL_ITEM):
        raise Changed(tr("That control is no longer there."))          # on a page of the window that is put away
    if r:
        c.rect = tuple(int(x) if -1e6 < x < 1e6 else 0 for x in r)
    return now


def _bstr_arg(text):
    return ctypes.c_void_p(oleaut32.SysAllocStringLen(text, len(text.encode("utf-16-le")) // 2))   # an emoji is two


def _set_value(el, text) -> bool:
    vp = _pattern(el, VALUE)
    if not vp:
        return False
    s = _bstr_arg(text)
    try:
        _call(vp.ptr, 3, P_PTR, s)
        return True
    except ComError:
        return False
    finally:
        oleaut32.SysFreeString(s)


def _in_time(worker, still):
    """Right before something is pressed: a program that slept may wake up
    long after everybody stopped waiting for it, or the person said stop."""
    if worker.stuck or still is not None and not still():
        raise ControlError(tr("Stopped."))


def wants_hands(hwnd) -> bool:
    """LibreOffice and its kin: words put into a field, an entry or a dot
    chosen the way screen readers do it are shown, but the program never
    hears of them. (Seen: both fields of "Find & Replace" were filled in, and
    "Replace All" replaced nothing.) These take the mouse and the keys."""
    return _window(hwnd)[1].startswith("SAL")


def finds_to_mark(w) -> bool:
    """A letter of LibreOffice: its window, none of its dialogs, no table."""
    import pc_sheet
    return _window(w.hwnd)[1] == "SALFRAME" and not pc_sheet.is_sheet(w)


ONE_LINE = 60               # pixels: a field that is higher holds a text, and that can be put there as one piece


def _do(worker, c, action, text, cover, mouse, still=None):
    now = _look_again(worker, c)
    _in_time(worker, still)
    el = c._ref.ptr
    if action in ("set", "append"):
        if c.password or now[P_PASSWORD]:
            raise ControlError(tr("A password field stays with you."))
        if c.role == "slider" or now[P_HAS_RANGE]:
            how = _slide(c, now, text or "", mouse, still)
            if how:
                return how
        if now[P_VALUE_READONLY] and now[P_HAS_VALUE] and c.role != "dropdown":
            raise ControlError(tr("“{name}” cannot be written to.", name=c.name or c.role))
        if c.rect[3] < ONE_LINE and wants_hands(c.hwnd):
            return "type"
        whole = text or ""
        if action == "append" and now[P_HAS_VALUE]:
            c.can.add("value")
            old = _full_value(el)
            if old is None:
                return "type"             # what is there cannot be read: setting it would replace it
            whole = old + ("" if not old or old.endswith(("\n", " ")) or whole[:1] in "\n ,.;:!?" else " ") + whole
        if now[P_HAS_VALUE] and _set_value(el, whole):
            return "value"
        return "type"                     # no way to set it: the caller focuses it and types
    if action == "mark":
        return _mark(c, text)
    if action == "focus" and c.rect[3] < ONE_LINE and wants_hands(c.hwnd):
        if not mouse:
            raise NeedsMouse(tr("“{name}” cannot be pressed without the mouse.", name=c.name or c.role))
        _mouse_click(c, "left", 1, cover)
        return "focus"
    if action == "focus":
        _call(el, EL_SetFocus, P_HR)
        return "focus"
    if action == "scroll":
        sp = _pattern(el, SCROLL_ITEM)
        if not sp:
            raise ControlError(tr("That cannot be scrolled to."))
        _call(sp.ptr, 3, P_HR)
        return "scroll"
    if action in ("expand", "collapse"):
        ep = _pattern(el, EXPAND) if now[P_HAS_EXPAND] else None
        if ep:
            _call(ep.ptr, 3 if action == "expand" else 4, P_HR)
            return action
        action = "click"
    if action in ("check", "uncheck"):
        want = action == "check"
        if now[P_HAS_TOGGLE]:
            if (now[P_TOGGLED] == 1) == want:
                return "already"
        elif now[P_HAS_SELECT] and bool(now[P_SELECTED]) == want:
            return "already"
        action = "click"
    if action == "click" and c.role in ("radio", "checkbox", "switch", "list item", "dropdown", "tab") and wants_hands(c.hwnd):
        if not mouse:
            raise NeedsMouse(tr("“{name}” cannot be pressed without the mouse.", name=c.name or c.role))
        _mouse_click(c, "left", 1, cover)
        return "mouse"
    if action == "click":
        if now[P_OFFSCREEN]:
            sp = _pattern(el, SCROLL_ITEM)
            if sp:
                try:
                    _call(sp.ptr, 3, P_HR)
                except ComError:
                    pass
        order = [("toggle", P_HAS_TOGGLE, TOGGLE), ("invoke", P_HAS_INVOKE, INVOKE), ("select", P_HAS_SELECT, SELECT),
                 ("expand", P_HAS_EXPAND, EXPAND)]
        if c.role in ("list item", "tab", "radio", "row", "tree item"):
            order = [order[2], order[1], order[0], order[3]]
        if c.role == "dropdown":
            order = [order[3], order[1]]
        # Invoke returns, in older programs, only when the button's work is done; a dialog it opens could not
        # even be read meanwhile. A button that is a window of its own takes the click as a message, the parts
        # of a Windows Forms menu or toolbar with the mouse.
        if c.role == "button" and now[P_HWND] and "button" in (now[P_CLASS] or "").lower():
            user32.PostMessageW(now[P_HWND], BM_CLICK, 0, 0)
            return "invoke"
        # The tabs of older dialog boxes: Select marks the tab but the dialog never hears of it and keeps its page.
        strip = _child_at(c.hwnd, *c.middle, "SysTabControl32") if c.role == "tab" else 0
        if strip:
            r = wintypes.RECT()
            user32.GetWindowRect(strip, ctypes.byref(r))
            at = (c.middle[0] - r.left) & 0xFFFF | ((c.middle[1] - r.top) & 0xFFFF) << 16
            user32.PostMessageW(strip, 0x0201, 1, at)      # WM_LBUTTONDOWN, WM_LBUTTONUP
            user32.PostMessageW(strip, 0x0202, 0, at)
            return "select"
        if now[P_FRAMEWORK] == "WinForm" and c.role in ("button", "menu item") and mouse and _can_click(c):
            _mouse_click(c, "left", 1, cover)
            return "mouse"
        if c.role in IN_ROWS:
            how = _take_row(worker, c, now, cover, mouse, still)
            if how:
                return how
        for name, has, which in order:
            if not now[has]:
                continue
            p = _pattern(el, which)
            if not p:
                continue
            try:
                if name == "expand":
                    _call(p.ptr, 4 if now[P_EXPANDED] in (1, 2) else 3, P_HR)
                else:
                    _call(p.ptr, 3, P_HR)
                return name
            except ComError as e:
                if e.hr == E_NOTAVAILABLE:
                    raise
                if e.hr == E_TIMEOUT:
                    return "waiting"                        # it took it; a second way would press it twice
                core.log.debug("windows controls: %s refused: %s", name, e)
        lp = _pattern(el, LEGACY)
        if lp:
            try:
                if _bstr(lp.ptr, 15, P_OUT):               # CurrentDefaultAction: it has one
                    _call(lp.ptr, 4, P_HR)
                    return "default"
            except ComError:
                pass
    if action == "double" and c.role in IN_ROWS and mouse and _can_click(c) and _window(user32.WindowFromPoint(wintypes.POINT(*c.middle)) or 0)[1] != "DirectUIHWND":
        at = _free_place(worker, c)                        # like a person would: many programs never hear of the ways below (not needed for folders)
        if at and not covered_by(_root(c.hwnd), *at):
            _mouse_click(c, "left", 2, cover, at)
            return "mouse"
    if action == "double" and c.role in ("list item", "row", "tree item"):
        # What a double click does to an entry (Explorer: open it) is what Invoke and the default action do.
        for has, which, method in ((P_HAS_INVOKE, INVOKE, 3), (None, LEGACY, 4)):
            p = _pattern(el, which) if has is None or now[has] else None
            try:
                if p and (has is not None or _bstr(p.ptr, 15, P_OUT)):
                    _call(p.ptr, method, P_HR)
                    return "invoke" if has is not None else "default"
            except ComError as e:
                if e.hr == E_TIMEOUT:
                    return "waiting"
    if not mouse:
        raise NeedsMouse(tr("“{name}” cannot be pressed without the mouse.", name=c.name or c.role))
    _mouse_click(c, "right" if action == "right" else "left", 2 if action == "double" else 1, cover)
    return "mouse"


KINDS = {LIST: "list", 50023: "tree", 50028: "table", 50036: "table"}
LIST_KINDS = tuple(KINDS)


def _take_row(worker, c, now, cover, mouse, still) -> str:
    """A click on an entry of a list. UI Automation can mark an entry, but
    many programs (chats, mail) open one only when it is clicked: the mark
    then stands on Petra while Jonas is still open, and the answer goes to
    Jonas. So it is clicked like a person would, at a place where no button
    of its own lies. Where no click gets through (something covers it, the
    window is not in front) it is marked, and only believed when something
    beside the list changes: "marked" says that nothing did. "": it can be
    neither clicked nor marked."""
    if now[P_OFFSCREEN]:
        now = _look_again(worker, c)                       # it was scrolled to just now
    el = c._ref.ptr
    if now[P_SELECTED] and _renames(c):                    # a second slow click would open its name for changing
        return "select"
    if mouse and _can_click(c):
        at = _free_place(worker, c)
        if at and not covered_by(_root(c.hwnd), *at):
            _mouse_click(c, "left", 1, cover, at)
            return "mouse"
    p = _pattern(el, SELECT) if now[P_HAS_SELECT] else None
    if not p:
        return ""
    before = _beside(worker, c)
    _in_time(worker, still)
    try:
        _call(p.ptr, 3, P_HR)
    except ComError as e:
        if e.hr == E_NOTAVAILABLE:
            raise
        return "waiting" if e.hr == E_TIMEOUT else ""
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        time.sleep(0.08)
        after = _beside(worker, c)
        if after != before:
            return "select"
    at = _free_place(worker, c) if mouse else None
    if at:
        with contextlib.suppress(Covered):                 # our own answer window moves aside
            _in_time(worker, still)
            _mouse_click(c, "left", 1, cover, at)
            return "mouse"
    return "marked"


def _renames(c) -> bool:
    """Does a click on this entry, marked already, open its name for
    changing? In folders, and in older lists that have been made so."""
    h = user32.WindowFromPoint(wintypes.POINT(*c.middle)) or 0
    kind, style = _window(h)[1], user32.GetWindowLongW(h, -16)
    return kind == "DirectUIHWND" or "SysListView32" in kind and bool(style & 0x200) or "SysTreeView32" in kind and bool(style & 0x8)


def _free_place(worker, c):
    """Where to click an entry: on its words, where no button, box to tick or
    link of its own lies. The middle of its place may be beside the words,
    where many trees hear nothing, or on an entry below it. None: nowhere."""
    x, y, w, h = c.rect
    parts, words, inner, v = [], [], set(), VARIANT()
    with contextlib.suppress(ComError):
        nodes = []
        _tree(worker, None, time.monotonic() + 0.3, nodes, [], _obj(c._ref.ptr, EL_BuildUpdatedCache, P_PTROUT, worker.tree_request.ptr))
        for i, n in enumerate(nodes[1:], 1):
            if n.parent in inner or n.type in (50007, 50024, 50029):
                inner.add(i)                               # an entry below this one, with all it holds
                continue
            if n.type in (50002, 50005, 50003, 50004) or _prop(n.ref.ptr, P_HAS_INVOKE, v) or _prop(n.ref.ptr, P_HAS_TOGGLE, v):
                if n.rect[2] * n.rect[3] < 0.6 * w * h:
                    parts.append(n.rect)
            elif n.type == TEXT and n.name and _within(n.rect, c.rect):
                words.append(n.rect)
    if inner and not words:
        return None
    places = [(a + min(b, 200) // 2, t + u // 2) for a, t, b, u in words[:3]]
    if not inner:
        places += [(round(x + w * fx), y + h // 2) for fx in (0.5, 0.35, 0.25, 0.65, 0.15, 0.8)]
    return next(((px, py) for px, py in places if not any(a - 3 <= px <= a + b + 3 and t - 3 <= py <= t + u + 3 for a, t, b, u in parts)), None)


def _beside(worker, c):
    """What the window shows beside the list this entry is in: a program that
    heard of a choice shows it there (the chat, the mail, a button that can
    be pressed now). Without numbers: a clock goes on by itself."""
    nodes, v = [], VARIANT()
    try:
        for h in _popups(c.hwnd) + [c.hwnd]:
            _tree(worker, h, time.monotonic() + 0.8, nodes, [])
    except ComError:
        pass
    at = next((i for i, n in enumerate(nodes) if tuple(_prop(n.ref.ptr, P_RUNTIME, v) or ()) == tuple(c.runtime_id or ())), None)
    while at is not None and at >= 0 and nodes[at].type not in LIST_KINDS:
        at = nodes[at].parent
    out, inside = [_window(c.hwnd)[2]], set()
    for i, n in enumerate(nodes):
        if at is not None and (i == at or n.parent in inside):
            inside.add(i)
            continue
        out.append((n.type, re.sub(r"\d+", "#", n.name), n.rect[2:], _prop(n.ref.ptr, P_ENABLED, v)))
    return out


# ---------------------------------------------------------------- sliders

TBM_GETPOS, TBM_GETRANGEMIN, TBM_GETRANGEMAX, TBM_SETPOS = 0x400, 0x401, 0x402, 0x405


def _trackbar(c) -> int:
    """The window of a slider of the older kind, or 0. What UI Automation says
    of these is a share in percent, and what it sets there nobody hears of."""
    if c.role != "slider":
        return 0
    with contextlib.suppress(ComError):
        h = _method_prop(c._ref.ptr, P_HWND) or 0
        return h if h and "msctls_trackbar32" in _window(h)[1].lower() else 0
    return 0


def _method_prop(el, prop):
    return _prop(el, prop, VARIANT())


def _ask_window(h, message, a=0, b=0):
    out = ctypes.c_size_t()
    ok = user32.SendMessageTimeoutW(ctypes.c_void_p(h), message, a, b, 0x0002, 800, ctypes.byref(out))      # not when it hangs
    if not ok:
        raise ControlError(tr("The program does not answer right now."))
    return ctypes.c_int(out.value & 0xFFFFFFFF).value


def _track(h):
    return tuple(_ask_window(h, m) for m in (TBM_GETPOS, TBM_GETRANGEMIN, TBM_GETRANGEMAX))


def _slide(c, now, text, mouse, still) -> str:
    """Gives a slider a value and looks whether it stands there then: set by
    the way the program offers, else with the arrow keys. "": it has no such
    value (a field with letters). Raises when it stands somewhere else."""
    said = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*(%|prozent|percent)?\s*", text, re.I)
    if not said:
        if c.role == "slider":
            raise ControlError(tr("“{name}” takes a number.", name=c.name or c.role))
        return ""
    x, el = float(said[1].replace(",", ".")), c._ref.ptr
    track = _trackbar(c)
    rp = None if track else _pattern(el, RANGE)
    if not track and not rp:
        return ""
    low, high = _track(track)[1:] if track else (_double(rp, 7), _double(rp, 6))
    if high > low:
        x = low + (high - low) * x / 100 if said[2] else x
        if not low <= x <= high:
            raise ControlError(tr("“{name}” goes from {low} to {high}.", name=c.name or c.role, low=f"{low:g}", high=f"{high:g}"))
    if track:                                              # told the way the mouse tells it, so that the program hears it
        x = round(x)
        upright = user32.GetWindowLongW(track, -16) & 0x2
        above = user32.GetAncestor(track, 1)
        _ask_window(track, TBM_SETPOS, 1, x)
        for what in (5, 4, 8):                             # moving, let go there, the end of it
            _ask_window(above, 0x0115 if upright else 0x0114, (x & 0xFFFF) << 16 | what if what != 8 else 8, track)

        def at():
            return _track(track)[0]
        step = 1
    else:
        def at():
            return _double(rp, 4)                          # CurrentValue
        step = max(_double(rp, 9), 0.0)                    # CurrentSmallChange
        with contextlib.suppress(ComError):
            _call(rp.ptr, 3, P_DOUBLE, x)
    near = max(step / 2, (high - low) / 200) if high > low else 1e-6

    def there(within=near):
        end = time.monotonic() + 0.4
        while abs(at() - x) > within + 1e-9 and time.monotonic() < end:
            time.sleep(0.04)
        return abs(at() - x) <= within + 1e-9
    if not there() and c.role == "slider" and not now[P_PASSWORD]:
        if not mouse:
            raise NeedsMouse(tr("“{name}” cannot be pressed without the mouse.", name=c.name or c.role))
        _keys_to(c, at, x, near, still)
    stands = at()
    c.value = f"{stands:g}"
    if abs(stands - x) > max(near, (high - low) * 0.06 if high > low else 0) + 1e-9:      # some only stop at every fifth
        raise ControlError(tr("“{name}” stands at {value} and does not go to {wanted}.", name=c.name or c.role, value=c.value, wanted=f"{x:g}"))
    return "value"


def _keys_to(c, at, x, near, still):
    """The arrow keys, one by one, as long as they bring it nearer and its window is the one in front."""
    here = lambda: _root(user32.GetForegroundWindow() or 0) == _root(c.hwnd)  # noqa: E731
    if not here():
        return
    try:
        _call(c._ref.ptr, EL_SetFocus, P_HR)
    except ComError:
        return
    time.sleep(0.05)
    keys, was = [0x27, 0x25, 0x26, 0x28], at()             # right, left, up, down
    end = time.monotonic() + 4
    while keys and time.monotonic() < end and abs(was - x) > near + 1e-9 and (still is None or still()) and here():
        user32.keybd_event(keys[0], 0, 1, 0)
        user32.keybd_event(keys[0], 0, 3, 0)
        time.sleep(0.03)
        for _ in range(4):
            now = at()
            if now != was:
                break
            time.sleep(0.03)
        if abs(now - x) >= abs(was - x):
            if now != was and abs(now - x) > abs(was - x):
                user32.keybd_event({0x27: 0x25, 0x25: 0x27, 0x26: 0x28, 0x28: 0x26}[keys[0]], 0, 1, 0)      # one back
                time.sleep(0.05)
                now = at()
            keys.pop(0)
        was = now


# ---------------------------------------------------------------- words in a text

def _mark(c, passage) -> str:
    """Marks a word or a passage of a text the way dragging over it would, so
    that the next step works on it (bold, copy, typing over it). Marked
    already: the next place with the same words. "marked", or "marked 2/3"."""
    passage = " ".join((passage or "").split())
    if not passage:
        raise ControlError(tr("The words to mark are missing."))
    if c.password:
        raise ControlError(tr("A password field stays with you."))
    tp = _pattern(c._ref.ptr, TEXTS)
    doc = _obj(tp.ptr, 7, P_OUT) if tp else None
    if doc is None:
        raise ControlError(tr("Nothing can be marked in “{name}”.", name=c.name or c.role))
    words = _bstr_arg(passage)
    places = []
    try:
        rest = _obj(doc.ptr, 3, P_OUT)                      # Clone
        while rest and len(places) < 50:
            hit = ctypes.c_void_p()
            if _method(rest.ptr, 8, P_FIND)(rest.ptr, words, 0, 1, ctypes.byref(hit)) < 0 or not hit.value:      # FindText, forward, any case
                break
            places.append(_Ref(hit.value))
            _call(rest.ptr, 15, P_ENDS, 0, places[-1].ptr, 1)      # from here on: its start to the end of the find
    finally:
        oleaut32.SysFreeString(words)
    whole = [r for r in places if _stands_alone(r)] if len(places) > 1 else []
    places = whole or places                                # "Rad" is not the start of "Radio", when it stands there itself
    if not places:                                          # over the end of a line: letter by letter
        whole = _bstr(doc.ptr, 12, P_INTOUT, 200000)
        hit = re.search(r"\s+".join(map(re.escape, passage.split())), whole, re.I)
        if not hit:
            raise ControlError(tr("“{words}” does not stand in “{name}”.", words=_short(passage, 60), name=c.name or c.role))
        r = _obj(doc.ptr, 3, P_OUT)
        moved = ctypes.c_int()
        _call(r.ptr, 15, P_ENDS, 1, doc.ptr, 0)             # its end to the start of the document
        _call(r.ptr, 14, P_MOVE, 1, 0, len(whole[:hit.end()].replace("\r\n", "\n")), ctypes.byref(moved))
        _call(r.ptr, 14, P_MOVE, 0, 0, len(whole[:hit.start()].replace("\r\n", "\n")), ctypes.byref(moved))
        if " ".join(_bstr(r.ptr, 12, P_INTOUT, 5000).split()).lower() != passage.lower():
            raise ControlError(tr("“{words}” could not be marked.", words=_short(passage, 60)))
        places = [r]
    with contextlib.suppress(ComError):
        _call(c._ref.ptr, EL_SetFocus, P_HR)
        time.sleep(0.05)
    _LAST_MARK[0] = tp
    had = _marked(tp)
    now = next((i for i, r in enumerate(places) if had is not None and _same_range(r, had)), -1)
    take = (now + 1) % len(places)
    with contextlib.suppress(ComError):
        _call(places[take].ptr, 19, P_INT, 1)               # ScrollIntoView
    _call(places[take].ptr, 16, P_HR)                       # Select
    for _ in range(8):
        got = _marked(tp)
        if got is not None and " ".join(_bstr(got.ptr, 12, P_INTOUT, 5000).split()).lower() == passage.lower():
            return "marked" if len(places) == 1 else f"marked {take + 1}/{len(places)}"
        time.sleep(0.04)
    raise ControlError(tr("“{words}” could not be marked.", words=_short(passage, 60)))


_LAST_MARK = [None]                                         # the text words were marked in last


def look_of_mark() -> str:
    """How the marked words look now ("bold, italic", "plain"), as far as the
    program tells; "" when it does not. Nothing else on a screen says so."""
    def work(w):
        r = _marked(_LAST_MARK[0]) if _LAST_MARK[0] else None
        if r is None:
            return ""
        out, known, v = [], set(), VARIANT()
        for attribute, name in ((40007, "bold"), (40014, "italic"), (40030, "underlined"), (40026, "crossed out")):
            v.vt = 0
            if _method(r.ptr, 9, P_PROP)(r.ptr, attribute, ctypes.byref(v)) < 0:
                continue
            value = _variant_value(v) if v.vt in (VT_I4, VT_BOOL) else None      # anything else: mixed, or not known
            oleaut32.VariantClear(ctypes.byref(v))
            if value is not None:
                known.add(name)
                out += [name] if (value >= 600 if attribute == 40007 else value) else []
        return ", ".join(out) or ("plain" if {"bold", "italic"} <= known else "")      # (some tell of crossed out words only)
    try:
        return _run(work, 2.0)
    except (ComError, ControlError, NoAnswer, AttributeError):
        return ""


def _stands_alone(r) -> bool:
    """Is the place in the text whole words, not a part of longer ones?"""
    with contextlib.suppress(ComError):
        wide, moved = _obj(r.ptr, 3, P_OUT), ctypes.c_int()
        _call(wide.ptr, 14, P_MOVE, 0, 0, -1, ctypes.byref(moved))
        before = moved.value
        _call(wide.ptr, 14, P_MOVE, 1, 0, 1, ctypes.byref(moved))
        words = _bstr(wide.ptr, 12, P_INTOUT, 5000)
        return bool(words) and not (before and words[0].isalnum()) and not (moved.value and words[-1].isalnum())
    return True


def _marked(tp):
    """The part of a text that is marked now, None for none."""
    with contextlib.suppress(ComError):
        found = _obj(tp.ptr, 5, P_OUT)                      # GetSelection
        n = ctypes.c_int()
        if found:
            _call(found.ptr, ARRAY_Length, P_OUTINT, ctypes.byref(n))
            if n.value:
                return _obj(found.ptr, ARRAY_Get, P_INTOUT, 0)
    return None


def _same_range(a, b) -> bool:
    same = ctypes.c_int()
    return _method(a.ptr, 4, P_SAME)(a.ptr, b.ptr, ctypes.byref(same)) >= 0 and bool(same.value)


def mark(hwnd, passage, deadline=DEADLINE, still=None) -> str:
    """Marks words in the text of a window, wherever they stand in it: where
    the cursor is, else in the largest text that has them."""
    def work(w):
        nodes, v = [], VARIANT()
        _tree(w, hwnd, time.monotonic() + deadline, nodes, [])
        texts = [n for n in nodes if n.type in (DOCUMENT, 50004, GROUP, CUSTOM, PANE, TEXT) and _prop(n.ref.ptr, P_HAS_TEXT, v)
                 and not _prop(n.ref.ptr, P_PASSWORD, v) and not n.p.get(P_OFFSCREEN)]
        texts.sort(key=lambda n: (not _prop(n.ref.ptr, P_FOCUS, v), -n.rect[2] * n.rect[3]))
        _in_time(w, still)
        why = ControlError(tr("Nothing can be marked here."))
        for n in texts[:6]:
            try:
                return _mark(Control(role="field", name=n.name, rect=n.rect, hwnd=hwnd, _ref=n.ref), passage)
            except (ControlError, ComError) as e:
                why = e if isinstance(e, ControlError) else why
        raise why
    return _run(work, deadline + 1.5)


def pick(entries, deadline=ACT_DEADLINE, still=None) -> int:
    """Marks several entries of a list together, as a person does with Ctrl
    and clicks. How many of them are marked then."""
    def work(w):
        _in_time(w, still)
        for n, c in enumerate(entries):
            _look_again(w, c)
            p = _pattern(c._ref.ptr, SELECT)
            if not p:
                raise ControlError(tr("Nothing can be marked here."))
            _call(p.ptr, 4 if n else 3, P_HR)              # the first one alone, the others added to it
        time.sleep(0.08)
        return sum(1 for c in entries if _look_again(w, c)[P_SELECTED])
    return _run(work, deadline)


def _full_value(el):
    """All a field holds; None when it does not say."""
    vp = _pattern(el, VALUE)
    try:
        return _bstr(vp.ptr, 4, P_OUT).replace("\r\n", "\n").replace("\r", "\n") if vp else None
    except ComError:
        return None


def value_of(control, deadline=DEADLINE):
    """All the text a field or document holds right now, None when it does not say."""
    def work(w):
        v = VARIANT()
        if control.password or _prop(control._ref.ptr, P_PASSWORD, v):
            return None
        value = _full_value(control._ref.ptr) if _prop(control._ref.ptr, P_HAS_VALUE, v) else None
        if value is None:
            tp = _pattern(control._ref.ptr, TEXTS)
            doc = _obj(tp.ptr, 7, P_OUT) if tp else None
            value = _bstr(doc.ptr, 12, P_INTOUT, -1) if doc else None
        return None if value is None else value.replace("\r\n", "\n").replace("\r", "\n")
    if control._ref is None:
        return None
    try:
        return _run(work, deadline)
    except (ComError, ControlError, NoAnswer):
        return None


def act(control, action="click", text="", cover=None, mouse=True, deadline=ACT_DEADLINE, still=None) -> str:
    """Does action with the control and says how: "invoke", "toggle",
    "select", "expand", "value", "focus", "scroll", "default", "mouse",
    "already" (it was that way), "type" (a field that takes no value: it has to
    be focused and typed into), "waiting" (the program took it and is busy
    with it: a dialog it opened, say).

    Raises Changed when the control is another one by now, Covered when only a
    real click would do and something lies over it, ControlError otherwise.
    cover(rect): called when a window of our own is in the way of a real
    click, to move it (the answer window). still(): asked right before
    acting; when it says no, nothing is done."""
    if action not in ACTIONS:
        raise ValueError(action)
    if control._ref is None:                               # words read off the picture (win_ocr.py)
        import win_ocr
        return win_ocr.act(control, action, cover, mouse, still)
    try:
        return _run(lambda w: _do(w, control, action, text, cover, mouse, still), deadline)
    except NoAnswer:
        if action in ("click", "check", "uncheck", "expand") and user32.IsWindow(control.hwnd):
            return "waiting"              # a button whose handler opens a dialog returns only when that closes
        raise


def choose(control, option, deadline=ACT_DEADLINE, check=None, still=None) -> str:
    """Picks an entry of a dropdown (or a list, a set of tabs) by its words;
    says which one it took. ControlError names the entries when none fits.
    check(entry): raises when the entry that fits is not to be taken."""
    want = clean(option).lower()
    if control._ref is not None and control.role == "dropdown" and wants_hands(control.hwnd):
        return _choose_by_hand(control, want, deadline, check, still)

    def pick(names):
        low = [n.lower() for n in names]
        for test in (lambda n: n == want, lambda n: n.startswith(want), lambda n: want in n, lambda n: n and n in want):
            hit = [i for i, n in enumerate(low) if test(n)]
            if hit:
                return hit[0]
        return None

    def items(w, end):
        """(name, element) of the list items a dropdown shows, inside it or in the list that opened for it."""
        out = []
        for h in _popups(control.hwnd) + [control.hwnd]:
            nodes = []
            try:
                _tree(w, h, end, nodes, [])
            except ComError:
                continue
            at = next((i for i, n in enumerate(nodes) if _prop(n.ref.ptr, P_RUNTIME, VARIANT()) == control.runtime_id), None)
            for i, n in enumerate(nodes):
                if n.type != 50007:
                    continue
                if h == control.hwnd and at is not None and not _is_below(nodes, i, at):
                    continue
                out.append((n.name or _inner_text(nodes, i), n.ref))
            if out:
                break
        return out

    def work(w):
        end = time.monotonic() + deadline
        now = _look_again(w, control)
        el = control._ref.ptr
        names = []
        ep = _pattern(el, EXPAND)
        found = items(w, end)
        opened = not found and ep is not None
        if opened:
            _call(ep.ptr, 3, P_HR)
            for _ in range(12):
                time.sleep(0.06)
                found = items(w, end)
                if found:
                    break
        names = [n for n, _ in found]
        i = pick(names)
        try:
            _in_time(w, still)
            if check is not None and i is not None:
                check(names[i])
        except Exception:
            if ep:                                 # the list that was opened goes away again
                with contextlib.suppress(ComError):
                    _call(ep.ptr, 4, P_HR)
            raise
        took = None
        for wait in (0.1, 0.2, 0.3, 0.4, None):    # the entries of a list that just opened are drawn anew once more
            if i is None:
                break
            for which in (SELECT, INVOKE, SCROLL_ITEM):
                p = _pattern(found[i][1].ptr, which)
                if p and which is not SCROLL_ITEM:
                    try:
                        _call(p.ptr, 3, P_HR)
                        took = names[i]
                        break
                    except ComError:
                        continue
            if took is not None or wait is None:
                break
            if ep and wait == 0.1:                 # some know their entries only once the list was open, and let them be taken only when it is closed again
                with contextlib.suppress(ComError):
                    _call(ep.ptr, 4 if opened else 3, P_HR)
            time.sleep(wait)
            _in_time(w, still)
            now_there = items(w, end)
            at = next((k for k, (n, _) in enumerate(now_there) if n == names[i]), None)
            if at is not None:
                found, names, i = now_there, [n for n, _ in now_there], at
        if took is None and now[P_HAS_VALUE] and (i is not None or not names):
            before = _value_of(control, 200)
            if _set_value(el, names[i] if i is not None else option):
                after = _value_of(control, 200)
                if pick([after]) is not None or after != before:
                    took = after
        if ep:
            try:
                _call(ep.ptr, 4, P_HR)
            except ComError:
                pass
        if took is None:
            if names:
                raise ControlError(tr("There is no “{option}” there. There are: {names}", option=option,
                                      names=_short(", ".join(dict.fromkeys(names)), 200)))
            raise ControlError(tr("“{name}” does not show its entries.", name=control.name or control.role))
        return took
    return _run(work, deadline + 1)


def _choose_by_hand(control, want, deadline, check, still) -> str:
    """The same with the mouse: opens the list and clicks the entry in it."""
    act(control, "click", deadline=deadline, still=still)
    x, y, w, h = control.rect
    entries = []
    for _ in range(12):
        time.sleep(0.06)
        entries = [c for c in controls(control.hwnd, painted=False) if c.role == "list item" and x - 8 <= c.middle[0] <= x + w + 8
                   and abs(c.middle[1] - y) > h / 2 and c.rect[2] <= w + 16]
        if entries:
            break
    hit = next((c for test in (lambda n: n == want, lambda n: n.startswith(want), lambda n: want in n, lambda n: n and n in want)
                for c in entries if test(clean(c.name).lower())), None)
    try:
        if hit is None:
            raise ControlError(tr("There is no “{option}” there. There are: {names}", option=want, names=_short(", ".join(dict.fromkeys(c.name for c in entries)), 200))
                               if entries else tr("“{name}” does not show its entries.", name=control.name or control.role))
        if check is not None:
            check(hit.name)
    except Exception:
        if entries:                             # the list that was opened goes away again
            act(control, "click", deadline=deadline, still=still)
        raise
    act(hit, "click", deadline=deadline, still=still)
    return hit.name


def _above(nodes, i):
    """The places of everything this one is a part of, from the inside out."""
    while (i := nodes[i].parent) >= 0:
        yield i


def _is_below(nodes, i, at):
    while i >= 0:
        if i == at:
            return True
        i = nodes[i].parent
    return False


def scroll(hwnd, to="down", pages=0.8, deadline=DEADLINE) -> bool:
    """Scrolls the largest scrolling part of the window (up, down, top,
    bottom). False: nothing there scrolls that way."""
    def work(w):
        nodes = []
        _tree(w, hwnd, time.monotonic() + deadline, nodes, [])
        v = VARIANT()
        best = None
        for n in nodes:
            if n.type in (SCROLLBAR, TITLEBAR, TOOLTIP):
                continue
            size = n.rect[2] * n.rect[3]
            if (best is None or size > best[0]) and size and _prop(n.ref.ptr, P_HAS_SCROLL, v) \
                    and _prop(n.ref.ptr, P_SCROLLS, v):
                best = (size, n)
        if best is None:
            return False
        sp = _pattern(best[1].ref.ptr, SCROLL)
        if not sp:
            return False
        pos = ctypes.c_double()
        _call(sp.ptr, 6, P_OUTDOUBLE, ctypes.byref(pos))      # CurrentVerticalScrollPercent
        if to in ("top", "bottom"):
            _call(sp.ptr, 4, P_2DOUBLE, -1.0, 0.0 if to == "top" else 100.0)
        else:
            for _ in range(max(1, round(pages))):
                _call(sp.ptr, 3, P_2INT, 2, 3 if to == "down" else 0)    # large steps (a page), across: none
        after = ctypes.c_double()
        for _ in range(4):
            time.sleep(0.06)
            _call(sp.ptr, 6, P_OUTDOUBLE, ctypes.byref(after))
            if abs(after.value - pos.value) > 0.01:
                return True
        return False
    return _run(work, deadline + 1)


# ---------------------------------------------------------------- the real mouse, as the last way

class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("data", ctypes.c_uint), ("flags", ctypes.c_uint),
                ("time", ctypes.c_uint), ("extra", ctypes.c_void_p)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint), ("mi", _MOUSEINPUT)]


own_input = []            # (from, to) in GetTickCount time: our own mouse, so nobody takes it for the person's


def _mouse_send(flags, x=0, y=0):
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    w, h = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    i = _INPUT(0, _MOUSEINPUT(int((x - left) * 65535 / max(1, w - 1)), int((y - top) * 65535 / max(1, h - 1)), 0,
                              flags | 0x8000 | 0x4000, 0, None))
    user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT))


def _root(hwnd):
    return user32.GetAncestor(hwnd, 2) or 0


def covered_by(hwnd, x, y):
    """The top window at a point when it is another one than hwnd (or a menu
    of it); 0 when the way is free."""
    top = _root(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))) or 0)
    if not top or top == _root(hwnd):
        return 0
    owner = user32.GetWindow(top, 4)
    while owner:
        if owner == _root(hwnd):
            return 0
        owner = user32.GetWindow(owner, 4)
    return top


def _is_in_front(hwnd) -> bool:
    """Does the window, or a dialog or menu of it, have the front?"""
    front, seen = user32.GetForegroundWindow() or 0, set()
    top = _root(hwnd)
    if front and _window(front)[0] == _window(top)[0]:
        return True
    while front and front not in seen:
        if front == top:
            return True
        seen.add(front)
        front = user32.GetWindow(front, 4) or 0
    return False


def _can_click(c) -> bool:
    return c.rect[2] > 1 and c.rect[3] > 1 and _is_in_front(c.hwnd) and not covered_by(_root(c.hwnd), *c.middle)


def _mouse_click(c, button, times, cover, at=None):
    x, y, w, h = c.rect
    if w < 2 or h < 2:
        raise ControlError(tr("“{name}” is not on the screen.", name=c.name or c.role))
    px, py = at or c.middle
    top = _root(c.hwnd)
    if not _is_in_front(c.hwnd):
        raise Covered(tr("The window is no longer in front."))
    over = covered_by(top, px, py)
    if over and _window(over)[0] == os.getpid() and cover is not None:
        try:
            cover((x, y, w, h))
        except Exception:  # noqa: BLE001 — then it stays covered, which is checked below
            core.log.debug("windows controls: on_cover failed", exc_info=True)
        end = time.monotonic() + 0.3
        while over and time.monotonic() < end:
            time.sleep(0.03)
            over = covered_by(top, px, py)
    if over:
        raise Covered(tr("Another window covers “{name}”.", name=c.name or c.role))
    begin = ctypes.windll.kernel32.GetTickCount()
    down, up = (0x0002, 0x0004) if button == "left" else (0x0008, 0x0010)
    _mouse_send(0x0001, px, py)
    time.sleep(0.03)
    for _ in range(times):
        _mouse_send(down, px, py)
        time.sleep(0.02)
        _mouse_send(up, px, py)
        time.sleep(0.04)
    own_input.append((begin, ctypes.windll.kernel32.GetTickCount()))
    del own_input[:-20]


# ---------------------------------------------------------------- the window's text and picture

def text_of(hwnd, max_chars=20000, deadline=DEADLINE) -> str:
    """The readable text of a window: of its largest document (a page, a
    letter, a terminal) when it has one, with everything outside the visible
    part, else the words of its controls and labels from top to bottom."""
    def work(w):
        end = time.monotonic() + deadline
        nodes = []
        cls = _window(hwnd)[1]
        for wait in (0, *WAKING):
            time.sleep(wait)
            nodes = []
            _tree(w, hwnd, end, nodes, [])
            if not cls.startswith("Chrome_WidgetWin") or _page_there(nodes):
                break
        _paragraphs(nodes, cls)
        letter = [n.name for i, n in enumerate(nodes) if n.type == TEXT and any(nodes[p].type == DOCUMENT for p in _above(nodes, i))] if cls.startswith("SAL") else []
        if letter:
            return "\n".join(letter)[:max_chars]
        v = VARIANT()
        docs = [n for n in nodes if n.type in (DOCUMENT, 50004) and n.rect[2] * n.rect[3] > 0
                and not n.p.get(P_OFFSCREEN) and _prop(n.ref.ptr, P_HAS_TEXT, v) and not _prop(n.ref.ptr, P_PASSWORD, v)]
        docs.sort(key=lambda n: -n.rect[2] * n.rect[3])
        area = _rect(hwnd)
        for n in docs[:3]:
            if n.rect[2] * n.rect[3] < 0.2 * area[2] * area[3]:
                break
            tp = _pattern(n.ref.ptr, TEXTS)
            r = _obj(tp.ptr, 7, P_OUT) if tp else None
            text = _bstr(r.ptr, 12, P_INTOUT, max_chars) if r else ""
            text = GLYPHS.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))
            if len(text.strip()) > 40 or n.type == 50004 or len(docs) == 1 and text.strip():
                return re.sub(r"\n\s*\n+", "\n\n", text).strip()[:max_chars]
        rows, last = [], None
        for n in nodes[1:]:
            if n.type in (SCROLLBAR, TITLEBAR, TOOLTIP) or n.p.get(P_OFFSCREEN) or not n.name or n.name == last:
                continue
            w_, h_ = _overlap(n.rect, area)
            if w_ < 3 or h_ < 3 or n.type in (WINDOW, PANE, GROUP) and n.children:
                continue
            if n.parent >= 0 and nodes[n.parent].name == n.name:
                continue
            last = n.name
            rows.append(n.name)
        return "\n".join(rows)[:max_chars]
    if not WINDOWS:
        raise ControlError(tr("Controlling programs works on Windows only for now."))
    if not hwnd or not user32.IsWindow(hwnd):
        raise Changed(tr("That window is no longer there."))
    return _run(work, deadline + 2)


def picture(hwnd, max_side=1280, max_bytes=400_000) -> bytes:
    """The window as a JPEG, drawn by itself (also behind others), at most
    max_side pixels long and max_bytes large; b"" when there is nothing."""
    if not WINDOWS or not hwnd or not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return b""
    try:
        return _run(lambda w: _picture(hwnd, max_side, max_bytes), DEADLINE)
    except ControlError:
        return b""


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("w", ctypes.c_long), ("h", ctypes.c_long), ("planes", ctypes.c_ushort),
                ("bits", ctypes.c_ushort), ("compression", ctypes.c_uint), ("image", ctypes.c_uint),
                ("xppm", ctypes.c_long), ("yppm", ctypes.c_long), ("used", ctypes.c_uint), ("important", ctypes.c_uint)]


def _picture(hwnd, max_side, max_bytes):
    from PyQt6.QtCore import QBuffer, QIODevice, Qt
    from PyQt6.QtGui import QImage             # only its JPEG encoder; no window, no event loop
    x, y, w, h = _rect(hwnd)
    if w < 4 or h < 4 or w > 20000 or h > 20000:
        return b""
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    head = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    bmp = gdi32.CreateDIBSection(dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(dc, bmp)
    try:
        data = b""
        if user32.PrintWindow(hwnd, dc, 2):                 # PW_RENDERFULLCONTENT: also what the GPU drew
            data = ctypes.string_at(bits, w * h * 4)
        if not data.strip(b"\x00\xff"):                     # nothing but black or white: from the screen instead
            gdi32.BitBlt(dc, 0, 0, w, h, screen, x, y, 0x00CC0020 | 0x40000000)
            data = ctypes.string_at(bits, w * h * 4)
        image = QImage(data, w, h, w * 4, QImage.Format.Format_RGB32)
        if max(w, h) > max_side:
            image = image.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        for quality in (80, 65, 45, 25):
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buf, "JPEG", quality)
            out = bytes(buf.data())
            if len(out) <= max_bytes:
                break
        return out
    finally:
        gdi32.SelectObject(dc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
