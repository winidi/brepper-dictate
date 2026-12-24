"""The windows of this desktop, its keys, its volume: the hands of "PC".

    windows()                 what is open, from front to back
    front()                   the window the person means by "this window"
    activate(w)               brings it to the front, also from the background
    close(w), minimize(w), maximize(w), restore(w), snap(w, "left")
    press("ctrl+t")           one shortcut, or several with a space between
    type_text("Grüße")        letters, whatever the keyboard layout
    volume(+10), volume(30, absolute=True), volume("mute"), media("pause")
    idle_seconds()            how long nobody has touched mouse and keyboard

Windows: straight through ctypes, no pywin32, so nothing has to be added to a
frozen build. Only windows a person would count are listed: visible, not
cloaked (Windows keeps closed Store apps and other desktops' windows that
way), no tool windows. A Store app's window belongs to ApplicationFrameHost;
its application id tells the real program. Programs carry the name people use
("Rechner", "Google Chrome"): the Start menu's for Store apps, else the
description in the file.

Windows lets only the program in front hand the front to another. activate()
goes through the ways that work from the background, mildest first, and looks
whether the window really is in front: True means it is.

Closing is always asking (WM_CLOSE): a program with unsaved work can ask back.
Nothing here ends a process. Brepper's own windows (this process, and another
Brepper that runs) are never listed, and keys never go into them: they go to
the window behind.

Linux: wmctrl, xdotool, wpctl/pactl and playerctl where they are installed
(X11); macOS: osascript. What a desktop cannot do gives False or an empty
list, and why_not() a sentence for the person.

The way of the empty mouse input in activate() is from PowerToys FancyZones
(MIT), Copyright (c) Microsoft Corporation.
"""
import contextlib
import ctypes
import functools
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import core
from i18n import tr

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

CALL_TIMEOUT = 2.0          # seconds for a call to another program (Linux, macOS)
FRONT_WAIT = 0.6            # seconds a window gets to come to the front, per way tried
CLOSE_WAIT = 2.0            # seconds a window gets to close
KEY_GAP = 0.012             # seconds between two shortcuts
TYPE_GAP = 0.02             # seconds between two letters: Windows 11 Notepad garbles faster ones (4 of 4 right at 0.02, 0 of 4 at 0.005)
PASTE_FROM = 25             # letters from which a text is pasted: at once and never garbled; the clipboard is put back

# Our own programs by file name: the installed Brepper and the old name.
OWN_PROGRAMS = {"dictate", "brepper", "brepper dictate", "brepper-dictate"}

# One pair of hands: a command and the agent never press keys at the same time.
HANDS = threading.RLock()


@dataclass(frozen=True)
class Window:
    """One window. Two are equal when it is the same window; the rest is how
    it was when it was looked at. x, y, w, h in screen pixels."""
    hwnd: int
    pid: int = field(default=0, compare=False)
    program: str = field(default="", compare=False)    # "Rechner", "Google Chrome"
    exe: str = field(default="", compare=False)        # "chrome": the program's file, lower case, no ending
    title: str = field(default="", compare=False)
    x: int = field(default=0, compare=False)
    y: int = field(default=0, compare=False)
    w: int = field(default=0, compare=False)
    h: int = field(default=0, compare=False)
    minimized: bool = field(default=False, compare=False)
    maximized: bool = field(default=False, compare=False)
    path: str = field(default="", compare=False)       # the program's file
    app_id: str = field(default="", compare=False)     # the application id of a Store app
    kind: str = field(default="", compare=False)       # the window class
    own: bool = field(default=False, compare=False)    # Brepper's


def why_not(w=None) -> str:
    """Why windows and keys cannot be reached here and now, or ""; with w
    also why this one cannot."""
    if IS_WINDOWS:
        if locked():
            return tr("The computer is locked.")
        if w and out_of_reach(w):
            return tr("{name} runs with higher rights. Windows lets no other program operate it.", name=w.program)
        return ""
    if IS_MACOS:
        return ""
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return tr("On Wayland a program may not reach other windows; this needs an X11 session.")
    if not shutil.which("wmctrl") or not shutil.which("xdotool"):
        return tr("This needs the programs wmctrl and xdotool.")
    return ""


# ---------------------------------------------------------------------- keys
# Names people and models use, to the names used here.
KEY_WORDS = {
    "control": "ctrl", "ctl": "ctrl", "strg": "ctrl", "steuerung": "ctrl", "primary": "ctrl",
    "cmd": "win", "command": "win", "windows": "win", "super": "win", "meta": "win", "windowstaste": "win",
    "option": "alt", "umschalt": "shift", "umschalttaste": "shift", "hochstell": "shift", "großstell": "shift",
    "return": "enter", "eingabe": "enter", "eingabetaste": "enter",
    "escape": "esc", "entf": "delete", "entfernen": "delete", "del": "delete", "löschen": "delete",
    "rücktaste": "backspace", "löschtaste": "backspace", "back": "backspace",
    "leertaste": "space", "leer": "space", "spacebar": "space", "tabulator": "tab", "tabtaste": "tab",
    "pos1": "home", "ende": "end", "bildauf": "pageup", "bildab": "pagedown", "pgup": "pageup", "pgdn": "pagedown",
    "bild-auf": "pageup", "bild-ab": "pagedown", "einfg": "insert", "einfügen": "insert", "ins": "insert",
    "oben": "up", "unten": "down", "links": "left", "rechts": "right", "hoch": "up", "runter": "down",
    "pfeiloben": "up", "pfeilunten": "down", "pfeillinks": "left", "pfeilrechts": "right", "pfeilhoch": "up", "pfeilrunter": "down",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "uparrow": "up", "downarrow": "down", "leftarrow": "left", "rightarrow": "right",
    "druck": "printscreen", "drucktaste": "printscreen", "prtsc": "printscreen", "print": "printscreen",
    "feststell": "capslock", "feststelltaste": "capslock", "kontextmenü": "apps", "menü": "apps",
    "plus": "+", "minus": "-", "komma": ",", "punkt": ".",
}
MODIFIERS = ("ctrl", "shift", "alt", "win")

VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20,
      "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "printscreen": 0x2C, "capslock": 0x14, "apps": 0x5D,
      "pause": 0x13, "+": 0xBB, "-": 0xBD, ",": 0xBC, ".": 0xBE,
      "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF,
      "medianext": 0xB0, "mediaprevious": 0xB1, "mediastop": 0xB2, "mediaplay": 0xB3,
      **{f"f{i}": 0x6F + i for i in range(1, 25)},
      **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}
# Share their scan code with the number pad: without the extended flag, Num
# Lock turns shift+end into a digit.
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5D, 0xAD, 0xAE, 0xAF, 0xB0,
            0xB1, 0xB2, 0xB3}


def chord(keys: str) -> list:
    """"Strg+Umschalt+T" -> ["ctrl", "shift", "t"]: modifiers first, then one
    key; ValueError for anything that is not a shortcut."""
    text = (keys or "").strip().lower()
    if text == "+":
        return ["+"]
    if text.endswith("++"):                   # "ctrl++": the plus is the key
        text = text[:-1] + "plus"
    parts = [p.strip() for p in text.split("+")]
    names = []
    for part in parts:
        name = KEY_WORDS.get(part) or KEY_WORDS.get(part.replace(" ", "")) or part.replace(" ", "")
        if not name or (name not in VK and len(name) != 1):
            raise ValueError(keys)
        names.append(name)
    mods = [n for n in MODIFIERS if n in names]
    rest = [n for n in names if n not in MODIFIERS]
    if len(rest) > 1 or (not rest and mods != ["win"]) or len(mods) + len(rest) != len(names):
        raise ValueError(keys)
    return mods + rest


# ================================================================== Windows
if IS_WINDOWS:
    from ctypes import wintypes

    # Handles of our own: argument types set on ctypes.windll are shared by all modules.
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _version = ctypes.WinDLL("version", use_last_error=True)
    _ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    H, B, D, L = wintypes.HWND, wintypes.BOOL, wintypes.DWORD, ctypes.c_long
    PTR = ctypes.c_void_p
    ENUM_PROC = ctypes.WINFUNCTYPE(B, H, wintypes.LPARAM)

    class RECT(ctypes.Structure):
        _fields_ = [("left", L), ("top", L), ("right", L), ("bottom", L)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("size", D), ("monitor", RECT), ("work", RECT), ("flags", D)]

    class PLACEMENT(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT),
                    ("min", wintypes.POINT), ("max", wintypes.POINT), ("normal", RECT)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", D), ("time", D),
                    ("extra", ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", L), ("dy", L), ("data", D), ("flags", D), ("time", D), ("extra", ctypes.c_size_t)]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", D), ("u", _INPUT_UNION)]

    class LASTINPUT(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("time", D)]

    class POWER(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_ubyte), ("left", D), ("full", D)]

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

        @classmethod
        def of(cls, text):
            g = cls()
            if _ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g)):
                raise ValueError(text)
            return g

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", D)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                    ("val", ctypes.c_void_p), ("val2", ctypes.c_void_p)]

    def _proto(dll, name, result, *args):
        fn = getattr(dll, name)
        fn.restype, fn.argtypes = result, args

    for _name, _result, *_args in (
            ("EnumWindows", B, ENUM_PROC, wintypes.LPARAM), ("EnumChildWindows", B, H, ENUM_PROC, wintypes.LPARAM),
            ("GetForegroundWindow", H), ("SetForegroundWindow", B, H), ("BringWindowToTop", B, H),
            ("IsWindow", B, H), ("IsWindowVisible", B, H), ("IsIconic", B, H), ("IsZoomed", B, H),
            ("IsWindowEnabled", B, H), ("IsHungAppWindow", B, H), ("GetWindow", H, H, wintypes.UINT),
            ("GetAncestor", H, H, wintypes.UINT), ("GetLastActivePopup", H, H), ("GetWindowLongW", L, H, ctypes.c_int),
            ("GetWindowTextW", ctypes.c_int, H, wintypes.LPWSTR, ctypes.c_int),
            ("GetClassNameW", ctypes.c_int, H, wintypes.LPWSTR, ctypes.c_int),
            ("GetWindowThreadProcessId", D, H, ctypes.POINTER(D)), ("GetWindowRect", B, H, ctypes.POINTER(RECT)),
            ("ShowWindowAsync", B, H, ctypes.c_int), ("SwitchToThisWindow", None, H, B),
            ("PostMessageW", B, H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
            ("AttachThreadInput", B, D, D, B), ("SendInput", wintypes.UINT, wintypes.UINT, PTR, ctypes.c_int),
            ("GetAsyncKeyState", ctypes.c_short, ctypes.c_int), ("MapVirtualKeyW", wintypes.UINT, wintypes.UINT,
                                                                 wintypes.UINT),
            ("VkKeyScanExW", ctypes.c_short, ctypes.c_wchar, PTR), ("GetKeyboardLayout", PTR, D),
            ("GetLastInputInfo", B, PTR), ("SetWindowPos", B, H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, wintypes.UINT),
            ("GetWindowPlacement", B, H, ctypes.POINTER(PLACEMENT)),
            ("SetWindowPlacement", B, H, ctypes.POINTER(PLACEMENT)),
            ("MonitorFromWindow", PTR, H, D), ("GetMonitorInfoW", B, PTR, ctypes.POINTER(MONITORINFO)),
            ("EnumDisplayMonitors", B, PTR, PTR, PTR, wintypes.LPARAM), ("GetCursorPos", B, PTR),
            ("SetCursorPos", B, ctypes.c_int, ctypes.c_int), ("WindowFromPoint", H, wintypes.POINT),
            ("SendMessageTimeoutW", ctypes.c_ssize_t, H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
             wintypes.UINT, wintypes.UINT, PTR),
            ("LockWorkStation", B), ("OpenInputDesktop", PTR, D, B, D), ("CloseDesktop", B, PTR)):
        _proto(_user32, _name, _result, *_args)
    _proto(_kernel32, "OpenProcess", wintypes.HANDLE, D, B, D)
    _proto(_kernel32, "CloseHandle", B, wintypes.HANDLE)
    _proto(_kernel32, "QueryFullProcessImageNameW", B, wintypes.HANDLE, D, wintypes.LPWSTR, ctypes.POINTER(D))
    _proto(_kernel32, "GetApplicationUserModelId", L, wintypes.HANDLE, ctypes.POINTER(ctypes.c_uint32),
           wintypes.LPWSTR)
    _proto(_kernel32, "GetTickCount", D)
    _proto(_kernel32, "GetSystemPowerStatus", B, ctypes.POINTER(POWER))
    _proto(_dwmapi, "DwmGetWindowAttribute", L, H, D, PTR, D)
    _proto(_shell32, "SHGetPropertyStoreForWindow", L, H, PTR, PTR)
    _proto(_shell32, "SHCreateItemInKnownFolder", L, PTR, D, wintypes.LPCWSTR, PTR, PTR)
    _proto(_advapi32, "OpenProcessToken", B, wintypes.HANDLE, D, ctypes.POINTER(wintypes.HANDLE))
    _proto(_advapi32, "GetTokenInformation", B, wintypes.HANDLE, ctypes.c_int, PTR, D, ctypes.POINTER(D))
    _proto(_version, "GetFileVersionInfoSizeW", D, wintypes.LPCWSTR, PTR)
    _proto(_version, "GetFileVersionInfoW", B, wintypes.LPCWSTR, D, D, PTR)
    _proto(_version, "VerQueryValueW", B, PTR, wintypes.LPCWSTR, PTR, PTR)
    _proto(_ole32, "CoTaskMemFree", None, PTR)
    _proto(_ole32, "CoCreateInstance", L, PTR, PTR, D, PTR, PTR)
    _proto(_ole32, "PropVariantClear", L, PTR)

    GWL_STYLE, GWL_EXSTYLE = -16, -20
    WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x40000, 0x8000000, 0x8
    SW_NORMAL, SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 1, 3, 6, 9
    WM_CLOSE = 0x10
    # Parts of Windows itself: desktop, taskbar, Start, task view.
    SHELL_KINDS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                   "XamlExplorerHostIslandWindow", "ForegroundStaging", "MultitaskingViewFrame",
                   "TopLevelWindowForOverflowXamlIsland", "TaskListThumbnailWnd", "#32768"}
    FRAME = "ApplicationFrameWindow"
    APPS_FOLDER = "{1E87508D-89C2-42F0-8A7E-645A0F50CA58}"
    IID_SHELL_ITEM = "{43826D1E-E718-42EE-BC55-A1E261C37BFE}"
    IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
    PKEY_APP_ID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)


class Com:
    """COM objects called through their tables, on the calling thread
    (`with Com() as com:`); everything handed out is released at the end. As
    in win_uia.py, so no type library has to be generated in a frozen build."""

    def __enter__(self):
        self.held = []
        self.uninit = _ole32.CoInitializeEx(None, 0) in (0, 1)      # else: this thread has its own way already
        return self

    def __exit__(self, *exc):
        for ptr in reversed(self.held):
            try:
                self._method(ptr, 2, ctypes.c_ulong)(ptr)            # Release
            except Exception:  # noqa: BLE001
                pass
        self.held = []
        if self.uninit:
            _ole32.CoUninitialize()

    def keep(self, ptr):
        if ptr:
            self.held.append(ptr)
        return ptr

    @staticmethod
    def _method(ptr, index, result, *types):
        table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *types)(table[index])

    def call(self, ptr, index, *args):
        """Method index of the object; args are (ctype, value) pairs."""
        hr = self._method(ptr, index, ctypes.c_long, *(t for t, _ in args))(ptr, *(v for _, v in args))
        if hr < 0:
            raise OSError(f"method {index}: {hr & 0xFFFFFFFF:#x}")
        return hr

    def obj(self, ptr, index, *args):
        """A method whose last argument hands back an object."""
        out = ctypes.c_void_p()
        self.call(ptr, index, *args, (ctypes.c_void_p, ctypes.addressof(out)))
        return self.keep(out.value)

    def value(self, ptr, index, ctype, *args):
        """A method whose last argument hands back a number."""
        out = ctype()
        self.call(ptr, index, *args, (ctypes.c_void_p, ctypes.addressof(out)))
        return out.value

    def text(self, ptr, index, *args):
        """A method whose last argument hands back text to be freed (CoTaskMem)."""
        out = ctypes.c_void_p()
        self.call(ptr, index, *args, (ctypes.c_void_p, ctypes.addressof(out)))
        if not out.value:
            return ""
        try:
            return ctypes.wstring_at(out.value)
        finally:
            _ole32.CoTaskMemFree(out.value)

    def create(self, clsid, iid):
        out = ctypes.c_void_p()
        hr = _ole32.CoCreateInstance(ctypes.byref(GUID.of(clsid)), None, 23, ctypes.byref(GUID.of(iid)),
                                     ctypes.byref(out))
        if hr < 0 or not out.value:
            raise OSError(f"CoCreateInstance {clsid} {hr & 0xFFFFFFFF:#x}")
        return self.keep(out.value)

    def query(self, ptr, iid):
        return self.obj(ptr, 0, (ctypes.c_void_p, ctypes.addressof(self.guid(iid))))

    def guid(self, text):
        g = GUID.of(text)
        self.held_guids = getattr(self, "held_guids", []) + [g]      # alive as long as calls may read it
        return g

    def app_item(self, app_id):
        """The entry of the Start menu's app list with this application id."""
        out = ctypes.c_void_p()
        hr = _shell32.SHCreateItemInKnownFolder(ctypes.byref(GUID.of(APPS_FOLDER)), 0, app_id,
                                                ctypes.byref(GUID.of(IID_SHELL_ITEM)), ctypes.byref(out))
        return self.keep(out.value) if hr >= 0 and out.value else None

    def prop(self, store, fmtid, pid, index=5):
        """A text property of a property store (index 5: IPropertyStore::GetValue)."""
        key, var = PROPERTYKEY(GUID.of(fmtid), pid), PROPVARIANT()
        self.call(store, index, (ctypes.c_void_p, ctypes.addressof(key)), (ctypes.c_void_p, ctypes.addressof(var)))
        try:
            return ctypes.wstring_at(var.val) if var.vt == 31 and var.val else ""        # VT_LPWSTR
        finally:
            _ole32.PropVariantClear(ctypes.byref(var))


# --- names of programs --------------------------------------------------------
_names = {}                 # (path, app id) -> name people use


def _process(pid):
    """(file, application id) of a process, "" for what it does not tell."""
    handle = _kernel32.OpenProcess(0x1000, False, pid)               # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return "", ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), D(1024)
        path = buf.value if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
        ident, length = ctypes.create_unicode_buffer(512), ctypes.c_uint32(512)
        app_id = ident.value if _kernel32.GetApplicationUserModelId(handle, ctypes.byref(length), ident) == 0 else ""
        return path, app_id
    finally:
        _kernel32.CloseHandle(handle)


def file_description(path) -> str:
    """What a program file calls itself ("Google Chrome", "Windows-Explorer")."""
    try:
        size = _version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        if not _version.GetFileVersionInfoW(path, 0, size, data):
            return ""
        ptr, n = ctypes.c_void_p(), wintypes.UINT()
        if not _version.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(n)) \
                or n.value < 4:
            return ""
        lang, page = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort))[:2]
        for what in ("FileDescription", "ProductName"):
            if _version.VerQueryValueW(data, f"\\StringFileInfo\\{lang:04x}{page:04x}\\{what}", ctypes.byref(ptr),
                                       ctypes.byref(n)) and n.value and ptr.value:
                text = ctypes.wstring_at(ptr.value).strip()
                if text:
                    return text
    except Exception:  # noqa: BLE001
        core.log.debug("no description in the program file", exc_info=True)
    return ""


def app_name(app_id) -> str:
    """The Start menu's name of a Store app, "" when there is none."""
    try:
        with Com() as com:
            item = com.app_item(app_id)
            return com.text(item, 5, (ctypes.c_int, 0)) if item else ""     # GetDisplayName, SIGDN_NORMALDISPLAY
    except Exception:  # noqa: BLE001
        return ""


# The Start menu knows a classic program by its place: "{Program Files}\\obs-studio\\…\\obs64.exe".
_PLACES = (("SystemRoot", "SysWOW64", "{D65231B0-B2F1-4857-A4CE-A8E7C6EA7D27}"),
           ("SystemRoot", "System32", "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}"),
           ("SystemRoot", "", "{F38BF404-1D43-42F2-9305-67DE0B28FC23}"),
           ("ProgramFiles(x86)", "", "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}"),
           ("ProgramW6432", "", "{6D809377-6AF0-444B-8957-A3773F02200E}"))


def menu_id(path) -> str:
    """The id the Start menu gives to a classic program without one of its own."""
    for var, sub, guid in _PLACES:
        root = os.path.join(os.environ.get(var) or "?", sub).rstrip("\\") + "\\"
        if path.lower().startswith(root.lower()):
            return guid + "\\" + path[len(root):]
    return path


def _program(path, app_id):
    key = (path.lower(), app_id)
    if key not in _names:
        name = app_name(app_id or menu_id(path)) if app_id or path else ""
        if not name and path:
            name = file_description(path) or Path(path).stem
        if key[0].endswith("\\explorer.exe"):
            name = "Explorer"                      # Windows calls it "Windows-Explorer", nobody else does
        _names[key] = name
    return _names[key]


def _window_app_id(hwnd):
    """The application id a window itself carries (Store apps' frames, web apps)."""
    try:
        with Com() as com:
            out = ctypes.c_void_p()
            if _shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(GUID.of(IID_PROPERTY_STORE)),
                                                    ctypes.byref(out)) < 0 or not out.value:
                return ""
            return com.prop(com.keep(out.value), *PKEY_APP_ID)
    except Exception:  # noqa: BLE001
        return ""


def _text(fn, hwnd, size=512):
    buf = ctypes.create_unicode_buffer(size)
    fn(hwnd, buf, size)
    return buf.value


def _cloaked(hwnd):
    out = D()
    return _dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(out), 4) == 0 and out.value != 0


def _pid(hwnd):
    pid = D()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _hosted_pid(frame, app_id):
    """The process of the Store app inside a frame, 0 when it cannot be told.
    Minimized or behind the lock screen, the app's own window is not inside
    the frame but on its own, cloaked."""
    found, host = [], _pid(frame)

    def inside(child, _):
        if _pid(child) != host:
            found.append(_pid(child))
        return not found

    def beside(hwnd, _):
        if _text(_user32.GetClassNameW, hwnd) == "Windows.UI.Core.CoreWindow" and _process(_pid(hwnd))[1] == app_id:
            found.append(_pid(hwnd))
        return not found
    _user32.EnumChildWindows(frame, ENUM_PROC(inside), 0)
    if not found and app_id:
        _user32.EnumWindows(ENUM_PROC(beside), 0)
    return found[0] if found else 0


def is_own(pid, path="") -> bool:
    """Whether this process is Brepper: this one, or another one that runs."""
    if pid == os.getpid():
        return True
    return bool(path) and re.split(r"[\\/]", path)[-1].lower().removesuffix(".exe") in OWN_PROGRAMS


def _describe(hwnd) -> Window:
    kind = _text(_user32.GetClassNameW, hwnd)
    pid, app_id = _pid(hwnd), ""
    if kind == FRAME:
        app_id = _window_app_id(hwnd)
        pid = _hosted_pid(hwnd, app_id) or pid
    path, process_app = _process(pid)
    app_id = app_id or process_app
    rect = RECT()
    # Without the invisible border Windows 10 and 11 count to a window.
    if _dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return Window(int(hwnd), pid, _program(path, app_id), Path(path).stem.lower() if path else "",
                  _text(_user32.GetWindowTextW, hwnd), rect.left, rect.top, rect.right - rect.left,
                  rect.bottom - rect.top, bool(_user32.IsIconic(hwnd)), bool(_user32.IsZoomed(hwnd)), path, app_id,
                  kind, is_own(pid, path))


def _is_real(hwnd):
    """Whether a person would call this a window."""
    if not _user32.IsWindowVisible(hwnd):
        return False
    ex = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) and not ex & WS_EX_APPWINDOW:
        return False
    if _user32.GetWindow(hwnd, 4) and not ex & WS_EX_APPWINDOW:       # GW_OWNER: a dialog, belongs to its window
        return False
    if _cloaked(hwnd) or _text(_user32.GetClassNameW, hwnd) in SHELL_KINDS:
        return False
    if not _text(_user32.GetWindowTextW, hwnd).strip():
        return False
    rect = RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return bool(_user32.IsIconic(hwnd)) or (rect.right - rect.left > 1 and rect.bottom - rect.top > 1)


def _win_windows():
    handles = []

    def each(hwnd, _):
        handles.append(hwnd)
        return True
    _user32.EnumWindows(ENUM_PROC(each), 0)                           # from front to back
    return [_describe(h) for h in handles if _is_real(h)]


def windows(own=False) -> list:
    """The open windows, the one in front first, minimized ones last. own:
    also Brepper's."""
    try:
        if IS_WINDOWS:
            found = _win_windows()
        elif IS_LINUX:
            found = _x11_windows()
        else:
            found = _mac_windows()
    except Exception:  # noqa: BLE001
        core.log.exception("could not list the windows")
        return []
    return sorted((w for w in found if own or not w.own), key=lambda w: w.minimized)


def window(hwnd) -> Window | None:
    """The window with this handle as it is now, None when it is gone."""
    if IS_WINDOWS:
        return _describe(hwnd) if hwnd and _user32.IsWindow(hwnd) else None
    return next((w for w in windows(own=True) if w.hwnd == hwnd), None)


def front(own=False) -> Window | None:
    """The window in front: the one a person means by "this window". With
    Brepper's own window in front (the answer, the circle) it is the one
    behind; None when only the desktop is in front. A dialog in front is the
    dialog itself."""
    if not IS_WINDOWS:
        if IS_LINUX and not own:
            found = _x11_windows()
            wid = _x11_active()
            top = next((w for w in found if w.hwnd == wid), None)
            return top if top and not top.own else next((w for w in windows() if not w.minimized), None)
        return next(iter(windows(own)), None)
    try:
        hwnd = _user32.GetForegroundWindow()
        if hwnd and _text(_user32.GetClassNameW, hwnd) not in SHELL_KINDS:
            w = _describe(hwnd)
            if own or not w.own:
                return w
        elif hwnd and _text(_user32.GetClassNameW, hwnd) in ("Progman", "WorkerW") or locked():
            return None
        # Windows that always stay on top lie in front without being meant.
        behind = [w for w in windows() if not w.minimized]
        plain = [w for w in behind if not _user32.GetWindowLongW(w.hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST]
        return next(iter(plain or behind), None)
    except Exception:  # noqa: BLE001
        core.log.exception("could not tell the window in front")
        return None


def is_meant(w) -> bool:
    """Whether a person can mean this window: not the desktop or the taskbar
    (told to close, the desktop asks whether to shut the computer down), and
    none of Brepper's own."""
    return bool(w) and not w.own and not (IS_WINDOWS and w.kind in SHELL_KINDS)


def locked() -> bool:
    """Whether the lock screen is in front: then no window comes to the front,
    and no key may go out (it would land in the field for the PIN)."""
    if not IS_WINDOWS:
        return False
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        # Nothing in front, or the desktop for passwords, which we may not see.
        desk = _user32.OpenInputDesktop(0, False, 0x100)
        if not desk:
            return True
        _user32.CloseDesktop(desk)
        return False
    return _process(_pid(hwnd))[0].lower().endswith("\\lockapp.exe")


def is_open(w) -> bool:
    if IS_WINDOWS:
        return bool(_user32.IsWindow(w.hwnd) and _user32.IsWindowVisible(w.hwnd) and not _cloaked(w.hwnd))
    return window(w.hwnd) is not None


def is_front(w) -> bool:
    """Whether this window, or a dialog of it, has the keyboard."""
    if not IS_WINDOWS:
        f = front(own=True)
        return bool(f and f.hwnd == w.hwnd)
    hwnd = _user32.GetForegroundWindow()
    return bool(hwnd) and (hwnd == w.hwnd or _user32.GetAncestor(hwnd, 3) == w.hwnd)      # GA_ROOTOWNER


@functools.lru_cache(maxsize=1)
def decimal_sign() -> str:
    """The sign in the middle of 0,5 as this Windows writes it."""
    if not IS_WINDOWS:
        return "."
    sign = ctypes.create_unicode_buffer(8)
    return sign.value if ctypes.windll.kernel32.GetLocaleInfoEx(None, 0x0E, sign, 8) and sign.value in (",", ".") else "."


def _same_program(w) -> bool:
    """Whether the window, a dialog of it or another window of its program has the keyboard: ctrl+n opens one."""
    return is_front(w) or bool(w.pid) and _pid(_user32.GetForegroundWindow() or 0) == w.pid


def belongs(a, b) -> bool:
    """Whether window a is a dialog or another part of window b."""
    if not IS_WINDOWS or not a or not b:
        return False
    return a.hwnd != b.hwnd and _user32.GetAncestor(a.hwnd, 3) == b.hwnd        # GA_ROOTOWNER


def dialog_of(w) -> Window | None:
    """The dialog this window waits for, None when there is none."""
    if not IS_WINDOWS or not w or not _user32.IsWindow(w.hwnd):
        return None
    popup = _user32.GetLastActivePopup(w.hwnd)
    return window(popup) if popup and popup != w.hwnd and _user32.IsWindowVisible(popup) and not _user32.IsWindowEnabled(w.hwnd) else None


def menu_of(w) -> bool:
    """Whether a menu or a drop-down list of the window is open: it closes when another window comes to the front."""
    if not IS_WINDOWS or not w:
        return False
    import win_controls
    return any(_text(_user32.GetClassNameW, h).startswith(("#32768", "ComboLBox", "DropDown", "Xaml_WindowedPopupClass", "PopupHost")) for h in win_controls._popups(w.hwnd))


def uncovered(w) -> bool:
    """Whether anything of the window can be seen: a browser draws nothing while it is covered altogether."""
    if not IS_WINDOWS:
        return True
    x, y, wide, high = w.x, w.y, w.w, w.h
    points = [(x + wide * i // 8, y + high * j // 8) for i in range(1, 8) for j in range(1, 8)]
    return any(_user32.GetAncestor(_user32.WindowFromPoint(wintypes.POINT(px, py)) or 0, 2) == w.hwnd for px, py in points)


def under_pointer(w) -> bool:
    if not IS_WINDOWS:
        return False
    at = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(at))
    return _user32.GetAncestor(_user32.WindowFromPoint(at) or 0, 2) == w.hwnd


def pointer():
    """Where the mouse is, as what puts it back there."""
    if not IS_WINDOWS:
        return None
    at = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(at))
    return lambda: _user32.SetCursorPos(at.x, at.y)


def has_dialog(w) -> bool:
    """Whether the window waits for an answer to a dialog of its own ("Save
    changes?"). Dialogs drawn inside the window do not show here."""
    if not IS_WINDOWS or not _user32.IsWindow(w.hwnd):
        return False
    popup = _user32.GetLastActivePopup(w.hwnd)
    return bool(popup and popup != w.hwnd and _user32.IsWindowVisible(popup)) or not _user32.IsWindowEnabled(w.hwnd)


def password_field() -> bool:
    """Whether what is typed now would go into a password field (Windows; False where nobody can tell)."""
    if not IS_WINDOWS:
        return False
    import win_uia
    return win_uia.password_in_focus()


def clipboard_lines() -> int:
    """How many lines of text the clipboard holds; 0 without text or where nobody can tell. The text itself is not kept."""
    if not IS_WINDOWS:
        return 0
    kernel32 = ctypes.windll.kernel32
    get, lock, unlock = _user32.GetClipboardData, kernel32.GlobalLock, kernel32.GlobalUnlock
    get.restype = lock.restype = ctypes.c_void_p
    get.argtypes, lock.argtypes, unlock.argtypes = [ctypes.c_uint], [ctypes.c_void_p], [ctypes.c_void_p]
    for _ in range(5):
        if _user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return 0
    try:
        handle = get(13)                    # CF_UNICODETEXT
        at = lock(handle) if handle else None
        if not at:
            return 0
        try:
            return len(ctypes.wstring_at(at).splitlines())
        finally:
            unlock(handle)
    finally:
        _user32.CloseClipboard()


def clipboard_count() -> int:
    """Goes up with every change of the clipboard (its content is not read);
    0 where nobody counts."""
    return _user32.GetClipboardSequenceNumber() if IS_WINDOWS else 0


def out_of_reach(w) -> bool:
    """Whether the window belongs to a program with more rights than Brepper
    has: Windows then swallows keys, clicks and messages to it, without an
    error for keys. Mostly it runs as administrator; Quick Assist, the
    magnifier and the like get more rights without that."""
    return IS_WINDOWS and bool(w and w.pid) and _integrity(w.pid) > _integrity(os.getpid())


@functools.lru_cache(8)
def _token_calls():
    sid_part, count = _advapi32.GetSidSubAuthority, _advapi32.GetSidSubAuthorityCount
    sid_part.argtypes, sid_part.restype = [ctypes.c_void_p, D], ctypes.POINTER(D)
    count.argtypes, count.restype = [ctypes.c_void_p], ctypes.POINTER(ctypes.c_ubyte)
    return sid_part, count


def _integrity(pid) -> int:
    """The level Windows compares before one program may operate another:
    0x2000 for ordinary ones, 0x3000 as administrator; 0 when it does not say."""
    process = _kernel32.OpenProcess(0x1000, False, pid)                 # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return 0
    token, size = wintypes.HANDLE(), D()
    try:
        if not _advapi32.OpenProcessToken(process, 8, ctypes.byref(token)):             # TOKEN_QUERY
            return 0
        try:
            buf = ctypes.create_string_buffer(256)
            if not _advapi32.GetTokenInformation(token, 25, buf, 256, ctypes.byref(size)):       # TokenIntegrityLevel
                return 0
            sid = ctypes.c_void_p.from_buffer(buf).value
            part, count = _token_calls()
            return part(sid, count(sid)[0] - 1)[0]
        finally:
            _kernel32.CloseHandle(token)
    finally:
        _kernel32.CloseHandle(process)


def _until(test, seconds, step=0.015):
    end = time.monotonic() + seconds
    while True:
        if test():
            return True
        if time.monotonic() > end:
            return False
        time.sleep(step)


# --- bringing to the front ----------------------------------------------------
def _nudge():
    """An empty mouse input: nothing moves, but Windows now takes this process
    for the one the last input came from, and that one may set the front."""
    _user32.SendInput(1, ctypes.byref(INPUT(type=0)), ctypes.sizeof(INPUT))


def _answers(hwnd, wait=250):
    """Whether the program of this window still reads its messages (wait: milliseconds)."""
    return bool(_user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 2, wait, ctypes.byref(ctypes.c_size_t())))
    #                                                WM_NULL     SMTO_ABORTIFHUNG


def _attached(target, action):
    """action() while this thread shares its input with the one in front. Not
    with a program that hangs: this thread would hang with it, for good, and
    the hands with the thread."""
    if not all(_answers(h) for h in (_user32.GetForegroundWindow(), target) if h):
        return
    me = _kernel32.GetCurrentThreadId()
    there = {_user32.GetWindowThreadProcessId(h, None) for h in (_user32.GetForegroundWindow(), target) if h}
    joined = [t for t in there if t and t != me and _user32.AttachThreadInput(me, t, True)]
    try:
        action()
    finally:
        for t in joined:
            _user32.AttachThreadInput(me, t, False)


def activate(w) -> bool:
    """Brings the window to the front, out of the taskbar if need be. True
    when it is in front."""
    if not w:
        return False
    if IS_LINUX:
        return _run(["wmctrl", "-ia", hex(w.hwnd)]) is not None and _until(lambda: _x11_active() == w.hwnd, 1.0, 0.05)
    if IS_MACOS:
        return _osascript(f'tell application "System Events" to set frontmost of '
                          f'(first process whose unix id is {int(w.pid)}) to true') is not None
    hwnd = w.hwnd
    if not _user32.IsWindow(hwnd) or locked():
        return False
    with HANDS:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindowAsync(hwnd, SW_RESTORE)                  # maximized again if it was
            _until(lambda: not _user32.IsIconic(hwnd), 1.0)
        # A window that waits for its dialog takes no input itself.
        target = _user32.GetLastActivePopup(hwnd) or hwnd
        if not _user32.IsWindowVisible(target):
            target = hwnd

        def alt():
            _keys_out([(0x12, False), (0x12, True)])
            _user32.SetForegroundWindow(target)

        def to_top():
            _user32.BringWindowToTop(target)
            _user32.SetForegroundWindow(target)
        ways = (("plain", lambda: _user32.SetForegroundWindow(target)),
                ("nudge", lambda: (_nudge(), _user32.SetForegroundWindow(target))),
                ("attach", lambda: _attached(target, to_top)),
                ("alt", alt),
                ("switch", lambda: _user32.SwitchToThisWindow(target, True)))
        for name, way in ways:
            if is_front(w):
                break
            way()
            # The mild way either works at once or not at all.
            if _until(lambda: is_front(w), 0.1 if name == "plain" else FRONT_WAIT):
                core.log.debug("window to the front: %s", name)
                break
        return is_front(w)


# --- closing and moving ---------------------------------------------------------
def close(w, wait=CLOSE_WAIT) -> bool:
    """Asks the window to close, as its X does. True when it is gone; False
    when it is still there, mostly because it asks about unsaved work
    (has_dialog(w) tells where it is a dialog)."""
    if not w:
        return False
    if IS_LINUX:
        _run(["wmctrl", "-ic", hex(w.hwnd)])
    elif IS_MACOS:
        _osascript(f'tell application "System Events" to tell (first process whose unix id is {int(w.pid)}) '
                   f'to click (first button of window 1 whose subrole is "AXCloseButton")')
    else:
        if not _user32.IsWindow(w.hwnd):
            return True
        _user32.PostMessageW(w.hwnd, WM_CLOSE, 0, 0)
    return _until(lambda: not is_open(w) or (IS_WINDOWS and has_dialog(w)), wait, 0.03) and not is_open(w)


def _show(w, how, test):
    if not IS_WINDOWS or not w or not _user32.IsWindow(w.hwnd):
        return False
    _user32.ShowWindowAsync(w.hwnd, how)
    return _until(lambda: test(w.hwnd), 1.0)


def minimize(w) -> bool:
    if IS_LINUX and w:
        return _run(["xdotool", "windowminimize", str(w.hwnd)]) is not None
    if IS_MACOS and w:
        return _mac_window(w, 'set value of attribute "AXMinimized" of window 1 to true')
    return _show(w, SW_MINIMIZE, _user32.IsIconic if IS_WINDOWS else None)


def maximize(w) -> bool:
    if IS_LINUX and w:
        return _run(["wmctrl", "-ir", hex(w.hwnd), "-b", "add,maximized_vert,maximized_horz"]) is not None
    if IS_MACOS and w:
        return _mac_window(w, 'set value of attribute "AXFullScreen" of window 1 to true')
    return _show(w, SW_MAXIMIZE, _user32.IsZoomed if IS_WINDOWS else None)


def restore(w) -> bool:
    """Back to its normal size: neither minimized nor maximized."""
    if IS_LINUX and w:
        return _run(["wmctrl", "-ir", hex(w.hwnd), "-b", "remove,maximized_vert,maximized_horz"]) is not None
    if IS_MACOS and w:
        return _mac_window(w, 'set value of attribute "AXFullScreen" of window 1 to false')
    if IS_WINDOWS and w and _user32.IsIconic(w.hwnd):
        _show(w, SW_RESTORE, lambda h: not _user32.IsIconic(h))
    return _show(w, SW_NORMAL, lambda h: not _user32.IsIconic(h) and not _user32.IsZoomed(h))


def placement(w):
    """Where the window is and how it is shown, for place() to put it back."""
    if not IS_WINDOWS or not w:
        return None
    p = PLACEMENT(length=ctypes.sizeof(PLACEMENT))
    return p if _user32.GetWindowPlacement(w.hwnd, ctypes.byref(p)) else None


def place(w, where) -> bool:
    """Puts a window back to what placement() said."""
    if not IS_WINDOWS or not w or where is None or not _user32.IsWindow(w.hwnd):
        return False
    where.flags |= 4                        # WPF_ASYNCWINDOWPLACEMENT: never waits for a program that hangs
    return bool(_user32.SetWindowPlacement(w.hwnd, ctypes.byref(where)))


def _screens():
    """The working areas (without the taskbar) of all screens, left to right."""
    found = []
    proc = ctypes.WINFUNCTYPE(B, PTR, PTR, PTR, wintypes.LPARAM)

    def each(monitor, *_):
        info = MONITORINFO(size=ctypes.sizeof(MONITORINFO))
        if _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            found.append((monitor, info.work))
        return True
    keep = proc(each)
    _user32.EnumDisplayMonitors(None, None, keep, 0)
    return sorted(found, key=lambda m: (m[1].left, m[1].top))


# Parts of the screen as fractions: left, top, width, height.
SIDES = {"left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
         "top left": (0, 0, .5, .5), "top right": (.5, 0, .5, .5), "bottom left": (0, .5, .5, .5),
         "bottom right": (.5, .5, .5, .5), "center": (.15, .1, .7, .8)}


def screen_size(w) -> tuple:
    """Width and height to be used on the screen of the window, and how many pixels one point has there."""
    if not IS_WINDOWS:
        return (1920, 1080, 1.0)
    here = _user32.MonitorFromWindow(w.hwnd, 2)
    area = next((a for m, a in _screens() if m == here), None)
    return (area.right - area.left, area.bottom - area.top, (_user32.GetDpiForWindow(w.hwnd) or 96) / 96) if area else (1920, 1080, 1.0)


def snap(w, side, beside=None) -> bool:
    """Puts the window on a part of its screen (SIDES, or the four fractions
    themselves), or on the next screen ("next screen"). beside: on the screen
    this other window is on."""
    if side != "next screen" and side not in SIDES and not isinstance(side, tuple):
        raise ValueError(side)
    if IS_LINUX and w:
        return _x11_snap(w, side)
    if not IS_WINDOWS or not w or not _user32.IsWindow(w.hwnd):
        return False
    screens = _screens()
    here = _user32.MonitorFromWindow((beside or w).hwnd, 2)
    at = next((i for i, (m, _) in enumerate(screens) if m == here), 0)
    if side == "next screen":
        if len(screens) < 2:
            return False
        big = bool(_user32.IsZoomed(w.hwnd))
        old, new = screens[at][1], screens[(at + 1) % len(screens)][1]
        restore(w)
        now = window(w.hwnd)
        fw, fh = (new.right - new.left) / (old.right - old.left), (new.bottom - new.top) / (old.bottom - old.top)
        ok = _move(w.hwnd, new.left + int((now.x - old.left) * fw), new.top + int((now.y - old.top) * fh),
                   int(now.w * fw), int(now.h * fh))
        return maximize(w) if big else ok
    area = screens[at][1]
    left, top, width, height = side if isinstance(side, tuple) else SIDES[side]
    aw, ah = area.right - area.left, area.bottom - area.top
    restore(w)
    return _move(w.hwnd, area.left + int(aw * left), area.top + int(ah * top), int(aw * width), int(ah * height))


def _move(hwnd, x, y, w, h):
    """Moves the window so that what is seen of it fills the area: Windows
    counts an invisible border to it."""
    outer, seen = RECT(), RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(outer))
    if _dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(seen), ctypes.sizeof(seen)) != 0:
        seen = outer
    dl, dt, dr, db = (seen.left - outer.left, seen.top - outer.top, outer.right - seen.right,
                      outer.bottom - seen.bottom)
    ok = _user32.SetWindowPos(hwnd, None, x - dl, y - dt, w + dl + dr, h + dt + db, 0x4 | 0x10 | 0x4000)
    #                                                      NOZORDER, NOACTIVATE, ASYNCWINDOWPOS (never waits)
    time.sleep(0.05)
    return bool(ok)


# --- keys ------------------------------------------------------------------------
def _key(vk, up=False, scan=None, unicode=False):
    flags = (2 if up else 0) | (4 if unicode else 0) | (1 if vk in EXTENDED else 0)
    item = INPUT(type=1)
    item.ki = KEYBDINPUT(vk, _user32.MapVirtualKeyW(vk, 0) if scan is None else scan, flags, 0, 0)
    return item


def _send(items):
    if not items:
        return True
    return _user32.SendInput(len(items), (INPUT * len(items))(*items), ctypes.sizeof(INPUT)) == len(items)


def _keys_out(events):
    return _send([_key(vk, up) for vk, up in events])


def _let_go():
    """The person may still hold the keys of their hotkey: with Ctrl down,
    win+d would be ctrl+win+d (a new desktop). Waits a moment, then lets go
    of them for the programs."""
    held = lambda: [vk for vk in (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)
                    if _user32.GetAsyncKeyState(vk) & 0x8000]
    if _until(lambda: not held(), 0.4):
        return
    down = held()
    if down:
        # A lone Alt or Win opens a menu when let go; an unused key in between prevents it.
        _keys_out([(0xE8, False), (0xE8, True)] + [(vk, True) for vk in down])


def _vks(names):
    """The key codes of a chord in the layout of the window in front."""
    out = []
    for name in names:
        if name in VK:
            out.append(VK[name])
            continue
        layout = _user32.GetKeyboardLayout(_user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), None))
        code = _user32.VkKeyScanExW(name, layout)
        if code == -1:
            raise ValueError(name)
        out = [vk for bit, vk in ((1, 0x10), (2, 0x11), (4, 0x12)) if code >> 8 & bit and vk not in out] + out
        out.append(code & 0xFF)
    return out


def _aim(w):
    """Whether the keys go where they should: into w, or, without one, into
    any window but Brepper's. Never into the lock screen."""
    if locked():
        return False
    if w:
        return not out_of_reach(w) and (is_front(w) or activate(w))
    # Between two windows none is in front for a moment; keys sent then go nowhere.
    if not _until(_user32.GetForegroundWindow, 0.3):
        return False
    top = _user32.GetForegroundWindow()
    if top and is_own(_pid(top), _process(_pid(top))[0]):
        behind = front()
        return bool(behind) and not out_of_reach(behind) and activate(behind)
    return not out_of_reach(window(top) or _describe(top))


def _aim_free(w):
    """_aim() with the keys of the hotkey let go. That takes up to 0.4 s, in
    which another window may have come to the front: then w once more, and
    nothing at all where no window was named."""
    if not _aim(w):
        return False
    top = _user32.GetForegroundWindow()
    _let_go()
    return _user32.GetForegroundWindow() == top or bool(w) and _aim(w)


def press(keys, w=None, sure=None) -> bool:
    """Presses a shortcut ("ctrl+t", "alt+left", "win+d"), or several with a
    space between ("ctrl+k ctrl+s"), into window w or the one in front.
    ValueError for what is not a shortcut. sure(): asked right before each
    one; when it says no, or when another program came to the front between
    two, the rest is not pressed (False)."""
    chords = [chord(k) for k in (keys if isinstance(keys, (list, tuple)) else re.split(r"(?<!\+)\s+(?!\+)",
        keys.strip()))]
    if IS_LINUX:
        names = ["+".join(_X_KEYS.get(n, n) for n in c) for c in chords]
        return (not w or activate(w)) and _run(["xdotool", "key", "--clearmodifiers", *names]) is not None
    if IS_MACOS:
        return (not w or activate(w)) and all(_mac_press(c) for c in chords)
    with HANDS:
        # Shortcuts of Windows itself do not care about the window.
        system = all(c[0] == "win" or c[-1].startswith(("media", "volume")) or c[-1] == "printscreen" for c in chords)
        if locked() or out_of_reach(front(own=True)):
            return False
        if system and not w:
            _let_go()
        elif not _aim_free(w):
            return False
        ok = True
        for i, names in enumerate(chords):
            vks = _vks(names)
            if sure is not None and not sure() or w and i and not system and not _same_program(w):
                core.log.info("keys stopped: they would have gone to another window")
                return False
            ok = _keys_out([(vk, False) for vk in vks] + [(vk, True) for vk in reversed(vks)]) and ok
            time.sleep(KEY_GAP)
        return ok


def type_text(text, w=None, sure=None) -> bool:
    """Puts text into window w or the one in front, letters as they are on
    any layout: longer ones through the clipboard, as dictations are, short
    ones and those for a terminal key by key. A typed line break is
    shift+enter: Enter alone sends the message in most chats. sure(): asked
    before each letter; when it says no, the rest is not typed (False)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return True
    if not IS_WINDOWS:
        if w and not activate(w):
            return False
        lines = text.split("\n")
        return all((not i or press("shift+enter")) and core.type_text(line, method="type")
                   for i, line in enumerate(lines))
    with HANDS:
        if not _aim_free(w):
            return False
        target = _user32.GetForegroundWindow()
        exe = getattr(w or window(target), "exe", "")
        there = lambda: _user32.GetForegroundWindow() == target and (sure is None or sure())  # noqa: E731
        if len(text) >= PASTE_FROM and not core.is_terminal(exe):
            try:
                import winclip
                with core._output_lock:
                    pasted = winclip.paste(text, there)
                return pasted and _user32.GetForegroundWindow() == target
            except Exception as e:  # noqa: BLE001 — the clipboard is held by another program: key by key then
                core.log.info("pc: no paste (%s), typing", type(e).__name__)
        units = []
        for ch in text:
            if ch == "\n":
                units.append([_key(0x10), _key(0x0D), _key(0x0D, True), _key(0x10, True)])
                continue
            data = ch.encode("utf-16-le")
            codes = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
            units.append([_key(0, up, code, True) for up in (False, True) for code in codes])
        for unit in units:
            if not there():
                core.log.info("typing stopped: another window came to the front, or the person took the keys")
                return False
            if not _send(unit):
                return False
            time.sleep(TYPE_GAP)
        return True


def scroll(steps, w=None) -> bool:
    """Turns the wheel by steps notches (down is positive) over window w or
    the one in front, wherever the keyboard is; the pointer comes back."""
    if IS_LINUX:
        return _run(["xdotool", "click", "--repeat", str(abs(int(steps))), "5" if steps > 0 else "4"]) is not None
    if IS_MACOS:
        return press("pagedown" if steps > 0 else "pageup", w)
    w = window(w.hwnd) if w else front()
    if not w or locked() or out_of_reach(w):
        return False
    with HANDS:
        at = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(at))
        over = _user32.GetAncestor(_user32.WindowFromPoint(at), 2)     # GA_ROOT
        away = over != w.hwnd
        if away:
            if not is_front(w):
                activate(w)
            _user32.SetCursorPos(w.x + w.w // 2, w.y + w.h // 2)
            time.sleep(0.03)
        left = int(round(steps * 120))
        while left:
            part = max(-360, min(360, left))
            item = INPUT(type=0)
            item.mi = MOUSEINPUT(0, 0, ctypes.c_uint32(-part).value, 0x0800, 0, 0)
            _send([item])
            left -= part
            time.sleep(0.008)
        if away:
            time.sleep(0.05)
            _user32.SetCursorPos(at.x, at.y)
        return True


def idle_seconds() -> float:
    """Seconds since the last input; 0 where the desktop does not tell."""
    if IS_WINDOWS:
        info = LASTINPUT(size=ctypes.sizeof(LASTINPUT))
        _user32.GetLastInputInfo(ctypes.byref(info))
        return ((_kernel32.GetTickCount() - info.time) & 0xFFFFFFFF) / 1000
    if IS_LINUX and shutil.which("xprintidle"):
        out = _run(["xprintidle"])
        return int(out) / 1000 if out and out.strip().isdigit() else 0.0
    return 0.0


def battery():
    """(percent, whether it is plugged in), or None without a battery."""
    if IS_WINDOWS:
        p = POWER()
        if not _kernel32.GetSystemPowerStatus(ctypes.byref(p)) or p.flag & 128 or p.percent > 100:
            return None
        return p.percent, p.ac == 1
    if IS_LINUX:
        for bat in Path("/sys/class/power_supply").glob("BAT*"):
            try:
                return int((bat / "capacity").read_text()), (bat / "status").read_text().strip() != "Discharging"
            except (OSError, ValueError):
                continue
    if IS_MACOS:
        m = re.search(r"(\d+)%;\s*(\w+)", _run(["pmset", "-g", "batt"]) or "")
        return (int(m.group(1)), m.group(2) != "discharging") if m else None
    return None


def lock_screen() -> bool:
    if IS_WINDOWS:
        return bool(_user32.LockWorkStation())
    if IS_LINUX:
        return _run(["loginctl", "lock-session"]) is not None
    return _run(["pmset", "displaysleepnow"]) is not None


def show_desktop() -> bool:
    """All windows out of the way; a second time brings them back."""
    if IS_LINUX:
        out = _run(["wmctrl", "-m"]) or ""
        return _run(["wmctrl", "-k", "off" if re.search(r"mode: ON", out) else "on"]) is not None
    if IS_MACOS:
        return press("f11")
    return press("win+d")


# --- volume -------------------------------------------------------------------------
@contextlib.contextmanager
def _speaker():
    """The volume of the speakers in use (IAudioEndpointVolume)."""
    with Com() as com:
        devices = com.create("{BCDE0395-E52F-467C-8E3D-C4579291692E}", "{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        device = com.obj(devices, 4, (ctypes.c_int, 0), (ctypes.c_int, 1))        # GetDefaultAudioEndpoint
        iid = com.guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        yield com, com.obj(device, 3, (ctypes.c_void_p, ctypes.addressof(iid)), (D, 23), (ctypes.c_void_p, None))


def volume(step=0, absolute=False) -> int | None:
    """Changes the volume by step (in percent points), sets it to step with
    absolute, or "mute" / "unmute". Returns the volume now, 0 to 100, -1 when
    muted, None when it cannot be told. volume() only reads it."""
    try:
        if IS_LINUX:
            return _linux_volume(step, absolute)
        if IS_MACOS:
            return _mac_volume(step, absolute)
        with _speaker() as (com, speaker):
            muted = bool(com.value(speaker, 15, ctypes.c_int))
            now = round(com.value(speaker, 9, ctypes.c_float) * 100)
            if step in ("mute", "unmute"):
                com.call(speaker, 14, (ctypes.c_int, int(step == "mute")), (ctypes.c_void_p, None))
                return -1 if step == "mute" else now
            if not step and not absolute:
                return -1 if muted else now
            now = max(0, min(100, int(step) if absolute else now + int(step)))
            com.call(speaker, 7, (ctypes.c_float, now / 100), (ctypes.c_void_p, None))
            if muted and (absolute or step > 0):          # "louder" while it is mute: heard again
                com.call(speaker, 14, (ctypes.c_int, 0), (ctypes.c_void_p, None))
            return now
    except Exception as e:  # noqa: BLE001
        core.log.info("volume: %s", e)
        return None


# --- what is playing --------------------------------------------------------------------
_PLAYING, _PAUSED = 4, 5


def _media_sessions(then, wait=1.5):
    """then(com, sessions) on a thread of its own, with the programs that play
    something as Windows' own media keys see them (System Media Transport
    Controls); sessions: [(object, app id, status, is it the current one)]."""
    result = {}

    def work():
        with Com() as com:
            combase = ctypes.WinDLL("combase")
            name = "Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager"
            hstring, factory = ctypes.c_void_p(), ctypes.c_void_p()
            combase.WindowsCreateString(ctypes.c_wchar_p(name), len(name), ctypes.byref(hstring))
            iid = com.guid("{2050C4EE-11A0-57DE-AED7-C97C70338245}")
            hr = combase.RoGetActivationFactory(hstring, ctypes.byref(iid), ctypes.byref(factory))
            combase.WindowsDeleteString(hstring)
            if hr < 0 or not factory.value:
                raise OSError(f"media sessions {hr & 0xFFFFFFFF:#x}")
            manager = _finished(com, com.obj(com.keep(factory.value), 6), wait, ctypes.c_void_p)
            com.keep(manager)
            current = com.obj(manager, 6)
            now_id = _hstring(com, current, 6) if current else ""
            listed = com.obj(manager, 7)
            sessions = []
            for i in range(com.value(listed, 7, ctypes.c_uint32)):
                s = com.obj(listed, 6, (ctypes.c_uint32, i))
                app = _hstring(com, s, 6)
                sessions.append((s, app, com.value(com.obj(s, 9), 7, ctypes.c_int), app == now_id))
            result["value"] = then(com, sessions)

    def guarded():
        try:
            work()
        except Exception as e:  # noqa: BLE001
            result["error"] = e
    t = threading.Thread(target=guarded, name="media", daemon=True)
    t.start()
    t.join(wait + 1)
    if "value" not in result:
        raise OSError(str(result.get("error") or "media sessions: too late"))
    return result["value"]


def _hstring(com, ptr, index):
    out = ctypes.c_void_p()
    com.call(ptr, index, (ctypes.c_void_p, ctypes.addressof(out)))
    combase = ctypes.WinDLL("combase")
    combase.WindowsGetStringRawBuffer.restype = ctypes.c_wchar_p
    text = combase.WindowsGetStringRawBuffer(out, None) or ""
    combase.WindowsDeleteString(out)
    return text


def _finished(com, operation, wait, ctype):
    """The result of an IAsyncOperation, waited for."""
    info = com.query(operation, "{00000036-0000-0000-C000-000000000046}")
    if not _until(lambda: com.value(info, 7, ctypes.c_int) != 0, wait):
        raise TimeoutError("media sessions")
    if com.value(info, 7, ctypes.c_int) != 1:
        raise OSError("media sessions: refused")
    return com.value(operation, 8, ctype)


def playing() -> bool | None:
    """Whether something plays right now; None where it cannot be told."""
    if not IS_WINDOWS:
        out = _run(["playerctl", "status"]) if IS_LINUX else None
        return None if out is None else out.strip() == "Playing"
    try:
        return _media_sessions(lambda com, ss: any(status == _PLAYING for _, _, status, _ in ss))
    except Exception as e:  # noqa: BLE001
        core.log.info("media: %s", e)
        return None


def media(key) -> bool:
    """"play", "pause", "toggle", "next", "previous", "stop" for the program
    that plays (or played last). "pause" never starts anything, "play" never
    stops anything. False when there is nothing to do it to."""
    if key not in ("play", "pause", "toggle", "next", "previous", "stop"):
        raise ValueError(key)
    if IS_LINUX:
        return _run(["playerctl", "play-pause" if key == "toggle" else key]) is not None
    if IS_MACOS:
        verb = {"toggle": "playpause", "next": "next track", "previous": "previous track"}.get(key, key)
        return any(_osascript(f'if application "{app}" is running then tell application "{app}" to {verb}') is not None
                   for app in ("Spotify", "Music"))

    def act(com, sessions):
        # The current one first; for "pause" those that really play.
        order = sorted(sessions, key=lambda s: (s[2] != _PLAYING, not s[3]))
        if key == "pause":
            order = [s for s in order if s[2] == _PLAYING]
        elif key == "play":
            if order and order[0][2] == _PLAYING:
                return True
            order.sort(key=lambda s: not s[3])
        done = False
        method = {"play": 10, "pause": 11, "stop": 12, "next": 16, "previous": 17, "toggle": 24}[key]
        for s, app, _status, _current in order:
            try:
                done = bool(_finished(com, com.obj(s, method), 1.0, ctypes.c_ubyte)) or done
            except OSError:
                continue
            if done and key != "pause":
                break
        return done
    try:
        return _media_sessions(act)
    except Exception as e:  # noqa: BLE001 — older Windows: the media keys, which cannot tell play from pause
        core.log.info("media: %s", e)
        name = {"next": "medianext", "previous": "mediaprevious", "stop": "mediastop"}.get(key, "mediaplay")
        return press(name)


# ================================================================ Linux, macOS
_X_KEYS = {"enter": "Return", "esc": "Escape", "backspace": "BackSpace", "delete": "Delete", "insert": "Insert",
           "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next", "up": "Up", "down": "Down",
           "left": "Left", "right": "Right", "tab": "Tab", "win": "super", "printscreen": "Print", "apps": "Menu",
           "capslock": "Caps_Lock", "+": "plus", "-": "minus", ",": "comma", ".": "period",
           "volumemute": "XF86AudioMute", "volumeup": "XF86AudioRaiseVolume", "volumedown": "XF86AudioLowerVolume",
           "medianext": "XF86AudioNext", "mediaprevious": "XF86AudioPrev", "mediaplay": "XF86AudioPlay",
           "mediastop": "XF86AudioStop", **{f"f{i}": f"F{i}" for i in range(1, 25)}}


def _run(cmd, timeout=CALL_TIMEOUT):
    """The output of a program, None when it is missing, fails or hangs."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _x11_active():
    out = (_run(["xdotool", "getactivewindow"]) or "").strip()
    return int(out) if out.isdigit() else 0


def parse_wmctrl(out: str, active=0) -> list:
    """`wmctrl -lpGx`: id, desktop, pid, x, y, w, h, class, host, title; the
    window in front first."""
    found = []
    for line in out.splitlines():
        parts = line.split(None, 9)
        if len(parts) < 9 or parts[1] == "-1":            # -1: panels and the desktop
            continue
        try:
            wid, pid, x, y, w, h = (int(parts[0], 16), *(int(p) for p in parts[2:7]))
        except ValueError:
            continue
        cls = parts[7].split(".")[-1]
        import wm
        exe = wm.program_name(pid).lower() if pid else cls.lower()
        found.append(Window(wid, pid, cls, exe, parts[9] if len(parts) > 9 else "", x, y, w, h, kind=parts[7],
                            own=is_own(pid, exe)))
    return sorted(found, key=lambda win: win.hwnd != active)


def _x11_windows():
    return parse_wmctrl(_run(["wmctrl", "-lpGx"]) or "", _x11_active())


def _x11_snap(w, side):
    out = _run(["xdotool", "getdisplaygeometry"])
    if not out or side not in SIDES and not isinstance(side, tuple):
        return False
    sw, sh = (int(v) for v in out.split()[:2])
    left, top, width, height = side if isinstance(side, tuple) else SIDES[side]
    restore(w)
    return _run(["wmctrl", "-ir", hex(w.hwnd), "-e",
                 f"0,{int(sw * left)},{int(sh * top)},{int(sw * width)},{int(sh * height)}"]) is not None


def _linux_volume(step, absolute):
    def now():
        out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if out is not None:
            m = re.search(r"([\d.]+)", out)
            return None if not m else -1 if "MUTED" in out else round(float(m.group(1)) * 100)
        m = re.search(r"(\d+)%", _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"]) or "")
        if not m:
            return None
        return -1 if "yes" in (_run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"]) or "") else int(m.group(1))
    if step in ("mute", "unmute"):
        flag = str(int(step == "mute"))
        if _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", flag]) is None:
            _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", flag])
    elif step or absolute:
        # Read first: the volume is never pushed over 100 %.
        level = max(0, min(100, int(step) if absolute else max(0, now() or 0) + int(step)))
        if _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level}%"]) is None:
            _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"])
    return now()


def _osascript(script):
    return _run(["osascript", "-e", script], timeout=4)


def _mac_volume(step, absolute):
    if step in ("mute", "unmute"):
        _osascript(f"set volume output muted {'true' if step == 'mute' else 'false'}")
    elif step or absolute:
        now = int((_osascript("output volume of (get volume settings)") or "0").strip() or 0)
        _osascript(f"set volume output volume {max(0, min(100, int(step) if absolute else now + int(step)))}")
    out = (_osascript("output volume of (get volume settings) & output muted of (get volume settings)") or "").strip()
    m = re.match(r"(\d+), (\w+)", out)
    return None if not m else -1 if m.group(2) == "true" else int(m.group(1))


def _mac_window(w, action):
    return _osascript(f'tell application "System Events" to tell (first process whose unix id is {int(w.pid)}) '
                      f'to {action}') is not None


def _mac_windows():
    """One entry per program with a window, the one in front first."""
    out = _osascript('tell application "System Events"\nset t to ""\nrepeat with p in (processes whose visible is '
                     'true)\n'
                     'set n to ""\ntry\nset n to name of window 1 of p\nend try\n'
                     'set t to t & (frontmost of p) & tab & (unix id of p) & tab & (name of p) & tab & n & linefeed\n'
                     'end repeat\nreturn t\nend tell') or ""
    found = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[1].isdigit():
            pid = int(parts[1])
            title = parts[3] if len(parts) > 3 else ""
            found.append((parts[0] != "true", Window(pid, pid, parts[2], parts[2].lower(), title,
                                                     own=is_own(pid, parts[2]))))
    return [w for _, w in sorted(found, key=lambda f: f[0])]


_MAC_CODES = {"enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "delete": 117, "home": 115, "end": 119,
              "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
              **dict(zip((f"f{i}" for i in range(1, 13)), (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111)))}


def _mac_press(names):
    # Shortcuts are written the Windows way; a Mac has them on Command.
    mods = [{"ctrl": "command", "win": "command", "alt": "option", "shift": "shift"}[n] for n in names[:-1]]
    key = names[-1]
    using = f" using {{{', '.join(m + ' down' for m in dict.fromkeys(mods))}}}" if mods else ""
    if key in _MAC_CODES:
        return _osascript(f'tell application "System Events" to key code {_MAC_CODES[key]}{using}') is not None
    letter = key.replace("\\", "\\\\").replace('"', '\\"')
    return _osascript(f'tell application "System Events" to keystroke "{letter}"{using}') is not None
