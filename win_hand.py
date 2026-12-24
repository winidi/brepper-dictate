"""Windows: the desk of "Do it"'s hand (screen_hand.ScreenHand): the
picture from the screen itself (GDI BitBlt of the desktop), so a dropdown
or menu that opens over the window is in it; where another window lies over
it (Brepper's own answer window, mostly) the window is asked to draw itself
instead, with its menus on top. The mouse and keys by SendInput.
Coordinates are physical pixels: Qt makes Brepper per-monitor DPI aware, so
Win32 and the screen agree."""
from __future__ import annotations

import ctypes
import time

import numpy as np
from PyQt6.QtGui import QImage, QPainter

WHEEL_DELTA = 120
KEYS = {"enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
        "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "space": 0x20, "left": 0x25, "up": 0x26, "right": 0x27,
        "down": 0x28, "page_up": 0x21, "pageup": 0x21, "prior": 0x21, "page_down": 0x22, "pagedown": 0x22,
        "next": 0x22, "end": 0x23, "home": 0x24, "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10,
        "cmd": 0x5B, "super": 0x5B, "win": 0x5B, "meta": 0x5B, **{f"f{n}": 0x6F + n for n in range(1, 13)}}
EXTENDED = {0x2E, 0x2D, 0x25, 0x26, 0x27, 0x28, 0x21, 0x22, 0x23, 0x24, 0x5B}



# -- the Win32 calls ---------------------------------------------------------

class Win32:
    """The calls this module makes, in one place (tests put a fake here)."""

    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        try:
            self.dwmapi = ctypes.WinDLL("dwmapi")
        except OSError:
            self.dwmapi = None
        H = ctypes.c_void_p
        u, g = self.user32, self.gdi32
        u.GetForegroundWindow.restype = H
        u.SetForegroundWindow.argtypes = [H]
        u.IsWindow.argtypes = [H]
        u.IsIconic.argtypes = [H]
        u.GetWindowRect.argtypes = [H, ctypes.POINTER(w.RECT)]
        u.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
        u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        u.GetSystemMetrics.argtypes = [ctypes.c_int]
        u.MonitorFromPoint.argtypes = [w.POINT, w.DWORD]
        u.MonitorFromPoint.restype = H
        u.GetMonitorInfoW.argtypes = [H, ctypes.c_void_p]
        u.VkKeyScanExW.argtypes = [w.WCHAR, H]
        u.VkKeyScanExW.restype = ctypes.c_short
        u.GetKeyboardLayout.argtypes = [w.DWORD]
        u.GetKeyboardLayout.restype = H
        u.MapVirtualKeyExW.argtypes = [w.UINT, w.UINT, H]
        u.MapVirtualKeyExW.restype = w.UINT
        u.GetAncestor.argtypes = [H, w.UINT]
        u.GetAncestor.restype = H
        u.GetWindowThreadProcessId.argtypes = [H, ctypes.POINTER(w.DWORD)]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
        u.BringWindowToTop.argtypes = [H]
        u.GetClassNameW.argtypes = [H, w.LPWSTR, ctypes.c_int]
        try:
            u.GetDpiForWindow.argtypes = [H]
            u.GetDpiForWindow.restype = w.UINT
        except AttributeError:                        # before Windows 10 1607
            pass
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u.SendInput.argtypes = [w.UINT, ctypes.c_void_p, ctypes.c_int]
        u.SendInput.restype = w.UINT
        u.GetDC.argtypes = [H]
        u.GetDC.restype = H
        u.ReleaseDC.argtypes = [H, H]
        g.CreateCompatibleDC.argtypes = [H]
        g.CreateCompatibleDC.restype = H
        g.CreateCompatibleBitmap.argtypes = [H, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = H
        g.SelectObject.argtypes = [H, H]
        g.SelectObject.restype = H
        g.BitBlt.argtypes = [H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, ctypes.c_int,
                             ctypes.c_int, w.DWORD]
        g.GetDIBits.argtypes = [H, H, w.UINT, w.UINT, ctypes.c_void_p, ctypes.c_void_p, w.UINT]
        u.PrintWindow.argtypes = [H, H, w.UINT]
        u.GetWindow.argtypes = [H, w.UINT]
        u.GetWindow.restype = H
        u.IsWindowVisible.argtypes = [H]
        u.GetWindowLongW.argtypes = [H, ctypes.c_int]
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        g.DeleteObject.argtypes = [H]
        g.DeleteDC.argtypes = [H]
        if self.dwmapi is not None:
            self.dwmapi.DwmGetWindowAttribute.argtypes = [H, w.DWORD, ctypes.c_void_p, w.DWORD]

        ULONG_PTR = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                        ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                        ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", _U)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                        ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                        ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                        ("biClrImportant", w.DWORD)]

        self.INPUT, self.MONITORINFO, self.BITMAPINFOHEADER = INPUT, MONITORINFO, BITMAPINFOHEADER

    # windows and screens
    def foreground(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def _owner(self, hwnd: int) -> tuple[int, int]:
        """(thread, process) of a window."""
        pid = self.w.DWORD()
        thread = self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return thread, pid.value

    def _in_front(self, hwnd: int) -> bool:
        """The window, or a dialog it opened (owned by it), is in front. Not
        any window of its program: all of a browser's windows are one."""
        front = self.foreground()
        return bool(front) and (front == hwnd or int(self.user32.GetAncestor(front, 3) or 0) == hwnd)   # GA_ROOTOWNER

    def activate(self, hwnd: int) -> bool:
        """The task's window gets the keyboard; True when it, or a dialog it
        opened, is in front. A program in the background may not take the
        front itself (foreground lock): then with the input queue of the one
        in front attached for a moment."""
        if not hwnd:
            return True                               # no window of its own: the monitor, keys go where they go
        if not self.user32.IsWindow(hwnd):
            return False                              # closed meanwhile: the keys would go to whatever is in front now
        if self._in_front(hwnd):
            return True
        front = self.foreground()
        if not self.user32.SetForegroundWindow(hwnd) and front:
            here = self.kernel32.GetCurrentThreadId()
            there = self._owner(front)[0]
            if there and there != here and self.user32.AttachThreadInput(here, there, True):
                try:
                    self.user32.BringWindowToTop(hwnd)
                    self.user32.SetForegroundWindow(hwnd)
                finally:
                    self.user32.AttachThreadInput(here, there, False)
        time.sleep(0.15)                              # the page puts the cursor back into its field
        return self._in_front(hwnd)

    def window_rect(self, hwnd: int):
        """The window as it is seen (without the invisible resize border), or
        None: gone or minimised."""
        if not hwnd or not self.user32.IsWindow(hwnd) or self.user32.IsIconic(hwnd):
            return None
        r = self.w.RECT()
        if self.dwmapi is None or self.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            if not self.user32.GetWindowRect(hwnd, ctypes.byref(r)):
                return None
        w, h = r.right - r.left, r.bottom - r.top
        return (r.left, r.top, w, h) if w > 0 and h > 0 else None

    def scale(self, hwnd: int) -> float:
        """Screen pixels per DIP for the window (1.5 at 150 %); a browser
        tells its window's place in DIPs."""
        try:
            dpi = self.user32.GetDpiForWindow(hwnd) if hwnd else 0
        except AttributeError:
            dpi = 0
        return dpi / 96 if dpi else 1.0

    def describe(self, hwnd: int) -> dict:
        """For the trace: the window's class, whether it is in front, the
        whole desktop (all monitors)."""
        name = ctypes.create_unicode_buffer(128)
        if hwnd:
            self.user32.GetClassNameW(hwnd, name, 128)
        u = self.user32
        return {"class": name.value, "in_front": self._in_front(hwnd) if hwnd else None,
                "desktop": [u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78),
                            u.GetSystemMetrics(79)]}

    def monitor_at(self, x: int, y: int):
        info = self.MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        monitor = self.user32.MonitorFromPoint(self.w.POINT(int(x), int(y)), 2)     # nearest
        if not monitor or not self.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return (0, 0, self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1))
        r = info.rcMonitor
        return (r.left, r.top, r.right - r.left, r.bottom - r.top)

    def grab(self, x: int, y: int, w: int, h: int) -> QImage:
        """The screen in x, y, w, h as it shows (other windows over it too)."""
        def copy(dc, screen):
            if not self.gdi32.BitBlt(dc, 0, 0, w, h, screen, x, y, 0x00CC0020 | 0x40000000):     # SRCCOPY | CAPTUREBLT
                raise OSError(f"BitBlt failed ({ctypes.get_last_error()})")
        return self._draw(w, h, copy)

    def _draw(self, w: int, h: int, paint) -> QImage:
        """What paint(dc, screen) puts on a bitmap of w times h."""
        u, g = self.user32, self.gdi32
        screen = u.GetDC(None)
        dc = g.CreateCompatibleDC(screen)
        bitmap = g.CreateCompatibleBitmap(screen, w, h)
        old = g.SelectObject(dc, bitmap)
        try:
            paint(dc, screen)
            info = self.BITMAPINFOHEADER(biSize=ctypes.sizeof(self.BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                         biPlanes=1, biBitCount=32, biCompression=0)
            buf = ctypes.create_string_buffer(w * h * 4)
            if g.GetDIBits(dc, bitmap, 0, h, buf, ctypes.byref(info), 0) != h:
                raise OSError(f"GetDIBits failed ({ctypes.get_last_error()})")
        finally:
            g.SelectObject(dc, old)
            g.DeleteObject(bitmap)
            g.DeleteDC(dc)
            u.ReleaseDC(None, screen)
        pixels = np.frombuffer(buf.raw, dtype=np.uint8).reshape(h, w, 4).copy()
        pixels[:, :, 3] = 255                           # GDI leaves the fourth byte 0; Qt's RGB32 wants it 255
        data = pixels.tobytes()
        return QImage(data, w, h, w * 4, QImage.Format.Format_RGB32).copy()     # BGRX in memory = RGB32

    def _frame(self, hwnd: int):
        """left, top, width, height with the invisible border: what PrintWindow draws."""
        r = self.w.RECT()
        self.user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def over(self, hwnd: int, area) -> tuple[list, bool]:
        """The windows that lie over it: those that belong to it (menus,
        dialogs; topmost first), and whether there is a stranger among them."""
        u, own, strange = self.user32, [], False
        x, y, w, h = area
        above, seen = u.GetWindow(hwnd, 3), 0                      # GW_HWNDPREV: the next one up
        while above and seen < 500:
            seen += 1
            cloaked = self.w.DWORD()
            if u.IsWindowVisible(above) and not u.IsIconic(above) and not (self.dwmapi and self.dwmapi.DwmGetWindowAttribute(
                    above, 14, ctypes.byref(cloaked), 4) == 0 and cloaked.value):
                ax, ay, aw, ah = self._frame(above)
                if aw > 3 and ah > 3 and ax < x + w and ay < y + h and ax + aw > x and ay + ah > y:
                    if int(u.GetAncestor(above, 3) or 0) == hwnd or self._owner(above)[1] == self._owner(hwnd)[1] \
                            and u.GetWindowLongW(above, -16) & 0x80000000 and not u.GetWindowLongW(above, -16) & 0x00C00000:
                        own.insert(0, int(above))                  # a dialog of it, or a menu of its program (no title bar)
                    elif not u.GetWindowLongW(above, -20) & 0x20:  # WS_EX_TRANSPARENT: only drawn over, clicks go through
                        strange = True
            above = u.GetWindow(above, 3)
        return own, strange

    def grab_window(self, hwnd: int, area) -> QImage:
        """The window as it shows, without strangers over it: then it draws
        itself, and what belongs to it is laid on top."""
        own, strange = self.over(hwnd, area)
        if not strange:
            return self.grab(*area)
        x, y, w, h = area
        out = None
        for one in [hwnd] + own[::-1]:
            ax, ay, aw, ah = self._frame(one)
            if aw > 20000 or ah > 20000:
                continue
            image = self._draw(aw, ah, lambda dc, _screen, one=one: self.user32.PrintWindow(one, dc, 2))
            if out is None:
                if self._blank(image):                             # it does not draw itself: the screen, with what lies over it
                    return self.grab(*area)
                out = image.copy(x - ax, y - ay, w, h)
            elif not self._blank(image):
                p = QPainter(out)
                p.drawImage(ax - x, ay - y, image)
                p.end()
        return out if out is not None else self.grab(*area)

    @staticmethod
    def _blank(image: QImage) -> bool:
        """All of one black or white."""
        small = image.scaled(24, 24).convertToFormat(QImage.Format.Format_RGB32)
        first = small.pixel(12, 12) & 0xFFFFFF
        return first in (0, 0xFFFFFF) and all(small.pixel(i, j) & 0xFFFFFF == first for i in range(24) for j in range(24))

    def keys_held(self) -> bool:
        """Is a key of the keyboard down (not a mouse button)?"""
        return any(self.user32.GetAsyncKeyState(vk) & 0x8000 for vk in range(8, 255) if vk not in (0x0A, 0x0B, 0xE8, 0xFF))

    # mouse and keys
    def cursor(self) -> tuple[int, int]:
        p = self.w.POINT()
        self.user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def _send(self, *inputs):
        array = (self.INPUT * len(inputs))(*inputs)
        if self.user32.SendInput(len(inputs), array, ctypes.sizeof(self.INPUT)) != len(inputs):
            raise OSError(f"SendInput was blocked ({ctypes.get_last_error()})")

    def _mouse(self, flags: int, data: int = 0, dx: int = 0, dy: int = 0):
        i = self.INPUT(type=0)
        i.u.mi.dx, i.u.mi.dy, i.u.mi.mouseData, i.u.mi.dwFlags = dx, dy, data & 0xFFFFFFFF, flags
        return i

    def move(self, x: int, y: int):
        """The pointer to x, y as a real move (pages and drag and drop see it),
        then exactly there."""
        u = self.user32
        vx, vy, vw, vh = (u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78),
                          u.GetSystemMetrics(79))
        dx = round((int(x) - vx) * 65535 / max(vw - 1, 1))
        dy = round((int(y) - vy) * 65535 / max(vh - 1, 1))
        self._send(self._mouse(0x0001 | 0x8000 | 0x4000, dx=dx, dy=dy))      # MOVE | ABSOLUTE | VIRTUALDESK
        u.SetCursorPos(int(x), int(y))

    def button(self, which: int, down: bool):
        if self.user32.GetSystemMetrics(23):          # SM_SWAPBUTTON: left-handed, the buttons swapped
            which = {1: 3, 3: 1}.get(which, which)
        flags = {(1, True): 0x0002, (1, False): 0x0004, (3, True): 0x0008, (3, False): 0x0010}[(which, down)]
        self._send(self._mouse(flags))

    def wheel(self, notches: int):
        """notches > 0 up, < 0 down."""
        self._send(self._mouse(0x0800, data=int(notches) * WHEEL_DELTA))

    def layout(self, hwnd: int = 0):
        """The keyboard layout of the window hwnd (else this thread's)."""
        thread = self._owner(hwnd)[0] if hwnd and self.user32.IsWindow(hwnd) else 0
        return self.user32.GetKeyboardLayout(thread)

    def key(self, vk: int, down: bool, layout=None):
        i = self.INPUT(type=1)
        i.u.ki.wVk = vk
        i.u.ki.wScan = self.user32.MapVirtualKeyExW(vk, 0, layout) & 0xFFFF     # some programs read the scan code
        i.u.ki.dwFlags = (0 if down else 0x0002) | (0x0001 if vk in EXTENDED else 0)
        self._send(i)

    def vk_of(self, char: str, layout=None) -> tuple[int, set]:
        """The key of one character on a keyboard layout, and the modifiers
        it needs (shift, ctrl, alt). a-z and 0-9 are the same keys on every
        layout (Ctrl+A on a Russian keyboard too, Ctrl+1 on AZERTY)."""
        if char.isascii() and char.isalnum():
            return ord(char.upper()), set()
        scan = self.user32.VkKeyScanExW(char, layout)
        if scan == -1:
            raise ValueError(f"no key for {char!r}")
        mods = {m for bit, m in ((1, "shift"), (2, "ctrl"), (4, "alt")) if (scan >> 8) & bit}
        return scan & 0xFF, mods

    # the clipboard (winclip has it, with what it held put back)
    def clipboard_text(self) -> str | None:
        import winclip
        for fmt, data in winclip._snapshot():
            if fmt == 13:                                  # CF_UNICODETEXT
                return data.decode("utf-16-le", "replace").split("\x00", 1)[0]
        return None

    def clipboard_snapshot(self):
        import winclip
        return winclip._snapshot()

    def clipboard_restore(self, items):
        """What the clipboard held goes back, kept out of its history (Win+V)."""
        import winclip
        if items:
            no_history = winclip._user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
            winclip._replace(list(items) + [(no_history, b"\0\0\0\0")])

    def clipboard_lock(self):
        """One clipboard user at a time: a dictation pasted meanwhile waits."""
        import winclip
        return winclip._lock

    def press(self, keys, hwnd: int = 0):
        """keys at once (["ctrl", "a"]); an unknown one: ValueError."""
        layout = self.layout(hwnd)
        vks, extra = [], set()
        for name in keys:
            name = str(name).strip()
            vk = KEYS.get(name.lower())
            if vk is None and len(name) == 1:           # as on X11: ctrl+L is ctrl+l, not ctrl+shift+l
                vk, mods = self.vk_of(name.lower(), layout)
                extra |= mods
            if vk is None:
                raise ValueError(f"unknown key {name!r}")
            vks.append(vk)
        vks = [KEYS[m] for m in sorted(extra) if KEYS[m] not in vks] + vks
        pressed = []
        try:
            for vk in vks:
                self.key(vk, True, layout)
                pressed.append(vk)
        finally:
            for vk in reversed(pressed):
                self.key(vk, False, layout)
