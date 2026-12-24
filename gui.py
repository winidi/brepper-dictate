#!/usr/bin/env python3
"""Dictate GUI — PyQt6 tray app for voice dictation (Linux, Windows, macOS)."""
import contextlib
import html
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import replace
from datetime import datetime

# pythonw.exe, which the Windows Start Menu shortcut uses, starts without a
# console: sys.stdout and sys.stderr are None, and anything that prints fails.
# The model downloads did ("'NoneType' object has no attribute 'write'" from
# a download's progress bar, issue #20). Send such output nowhere instead.
for _stream in ("stdout", "stderr"):
    if getattr(sys, _stream) is None:
        setattr(sys, _stream, open(os.devnull, "w", encoding="utf-8"))

import numpy as np
from PyQt6 import sip
from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QPoint, QRect, QRectF, Qt, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QAction, QColor, QCursor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
                         QImage, QPainter, QPen, QPixmap)
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QSystemTrayIcon, QTableWidget,
    QTableWidgetItem, QTabWidget, QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)
from pynput import keyboard, mouse

import address_copy
import answer
import assist_ui
import bot
import device_link
import capslock
import cloud_ui
import conversations
import core
import face
import fetch
import history
import i18n
import lesson
import live_ui
import loads
import local_model
import misheard
import pc_place
import phone_link
import pie
import polish
import star_ask
import store_consent
import theme
import tidy
import updater
import wm
from i18n import tr

# Arrow keys choose a pie-menu mode while the hotkey is held.
ARROW_KEYS = {keyboard.Key.up: "up", keyboard.Key.down: "down",
              keyboard.Key.left: "left", keyboard.Key.right: "right"}

# Esc while a recording runs throws the recording away. On Windows the Esc
# then stops at Dictate's keyboard hook, so the program being dictated into
# does not also act on it (close a dialog, discard a draft). evdev and the
# X11/macOS pynput backends only listen: there the program gets it as well.
ESC = keyboard.Key.esc

# Keys that make no sense for "paste last" / "copy last" on their own:
# modifiers are half of every shortcut.
MODIFIER_KEYS = ("ctrl", "ctrl_l", "ctrl_r", "alt", "alt_l", "alt_r", "shift", "super", "caps_lock")

# Presses that never cancel a recording: Super and Shift. HP's Copilot key is
# a firmware macro that presses both before the key itself, and neither is a
# deliberate "other key" on its own. A letter, Ctrl+C or a mouse click still
# cancels as before. (Checked after the hotkey itself, so Shift and Super
# keep working as hotkeys.)
TOLERATED_KEYS = frozenset(core.KEY_MAP["super"]) | frozenset(core.KEY_MAP["shift"])

SILENT_PEAK = 300    # out of 32768; below this a recording is silence, speech is in the thousands
TOO_SHORT_S = 0.5    # a recording shorter than this cannot hold a word
TAP_S = 0.3          # the hotkey pressed this briefly, with no other key or click, is a tap
DOUBLE_TAP_S = 0.4   # a second tap this soon after the first: Brepper pauses, or goes on
TYPES_S = 1.5        # so long after a key the person counts as typing: Shift may be for the next capital letter
DO_KEY_WAIT_MS = 250 # the key of "Do it" held alone this long before it records: Shift for a capital letter is not a task
GOES_ON_S = 150                            # seconds after an answer in which words for "Do it" may belong to it (_goes_on_in)
PAUSE_SIGN_MS = 1500 # how long the sign of a pause stays beside the pointer

PROGRESS_STEPS = 1000   # progress bar resolution (0.1 %)

# Programs whose marked text is always written text the user can change: a
# place's result goes over it where the desktop cannot tell (X11; Windows when
# a program does not say). Lower case, without ".exe".
WRITING_PROGRAMS = frozenset((
    "soffice", "soffice.bin", "libreoffice", "winword", "wordpad", "notepad", "notepad++", "onenote",
    "gedit", "gnome-text-editor", "kate", "kwrite", "mousepad", "xed", "pluma", "featherpad", "leafpad",
    "l3afpad", "geany", "code", "code-oss", "codium", "vscodium", "cursor", "sublime_text", "zed", "zeditor",
    "emacs", "gvim", "abiword", "focuswriter", "ghostwriter", "apostrophe", "marktext", "typora",
    "obsidian", "notepadqq", "texstudio", "lyx"))


def said_nothing(audio) -> bool:
    """No word can be in this recording: none, too short, or silent."""
    return (audio is None or len(audio) < TOO_SHORT_S * core.SAMPLE_RATE
            or int(np.abs(audio).max()) < SILENT_PEAK)


def can_write_over(info) -> bool:
    """Can a place's result go over the text marked in this window (#25)?
    Where the desktop tells (Windows: the marking is read-only on a web page
    or a PDF, not in a field or Word), that; else only in a program that is
    known for written text. Never in a terminal: what goes in there goes to
    its command line. Where it cannot, the result shows in a window instead."""
    app = (getattr(info, "app_name", "") or "").lower().removesuffix(".exe")
    if core.is_terminal(app):
        return False
    editable = getattr(info, "editable", None)
    if editable is not None:
        return editable
    return app in WRITING_PROGRAMS

PHONE_START_TRIES = 10  # automatic start of phone access: tries ...
PHONE_RETRY_S = 20      # ... this far apart, while Tailscale comes up after login


def _show_fraction(bar, fraction):
    """fraction 0..1 fills the bar; None makes it a busy indicator."""
    if fraction is None:
        bar.setRange(0, 0)
    else:
        bar.setRange(0, PROGRESS_STEPS)
        bar.setValue(int(fraction * PROGRESS_STEPS))


BTN_LEFT = 272     # evdev's code of the left mouse button
BTN_MIDDLE = 274   # evdev's code of the middle mouse button
MAX_SOURCES = 5    # windows one question can carry: the ones double-clicked while asking
STRIP_MARGIN = 40  # px around the strip of windows where the circle stays open
AREA_SETTLE_MS = 80  # Brepper's own windows are off the screen this long before an area is photographed
DOUBLE_CLICK_SLACK = 10  # px the second press of a double click may land beside the first (Qt allows 5)
ANSWER_WATCH_MS = 400  # how often an answer window looks after the window it was asked in
ANSWER_BACK_LOOKS = 2  # an answer comes back once its page is in front this many looks running: none flashes up in passing


def _page_tag(page) -> str:
    """A page in the log: six letters of its checksum, never its title."""
    import hashlib
    return hashlib.sha1(page.encode("utf-8")).hexdigest()[:6] if page else "-"


def page_of(title) -> str:
    """A window's title as the page it shows: a count of news in front
    ("(3) Inbox") comes and goes on the same page, so it does not count."""
    t = re.sub(r"^\(\d+\+?\)\s*", "", (title or "").strip())
    return " ".join(t.split())


def source_heading(source):
    """(program, title) under a source's tile: an area says it is one."""
    app, title = answer.window_heading(source.get("info"))
    if source.get("area"):
        title = tr("Area") + (" · " + title if title else "")
    return app, title


def source_picture(source, cfg, picture=True):
    """The picture a source sends to the bot, or None: with pictures on and
    the place chosen with the picture; an area marked always, it is nothing
    but its picture."""
    image = source.get("image")
    return image if cfg.get("bot_send_screenshot") and (picture or source.get("area")) else None


def is_left_click(k) -> bool:
    """The left mouse button, from pynput or from evdev."""
    return k == ("mouse", "left") or getattr(k, "code", None) == BTN_LEFT


def is_mouse(k) -> bool:
    """A mouse button, from pynput or from evdev (BTN_LEFT and the seven after it)."""
    return isinstance(k, tuple) and k[:1] == ("mouse",) or BTN_LEFT <= (getattr(k, "code", None) or 0) < BTN_LEFT + 8


def is_middle_click(k) -> bool:
    """The middle mouse button, from pynput or from evdev."""
    return k == ("mouse", "middle") or getattr(k, "code", None) == BTN_MIDDLE


def route_key(k, target_keys, recording, pie_active=False, paste_keys=(), copy_keys=()):
    """What a key press means to Dictate: "hotkey", "cancel" (Esc during a
    recording), "tolerated", "arrow" (pie-menu choice), "click" (the left
    button while the circle is open: another window, nothing cancelled),
    "add_window" (the middle button while the circle is open: one more
    window for the question), "paste_last",
    "copy_last" (only while nothing is recorded) or "other"."""
    if k in target_keys:
        return "hotkey"
    if k == ESC and recording:
        return "cancel"
    if k in TOLERATED_KEYS:
        return "tolerated"
    if pie_active and k in ARROW_KEYS:
        return "arrow"
    if pie_active and recording and is_left_click(k):
        return "click"
    if pie_active and recording and is_middle_click(k):
        return "add_window"
    if not recording and k in paste_keys:
        return "paste_last"
    if not recording and k in copy_keys:
        return "copy_last"
    return "other"


# Windows low-level keyboard hook values (KBDLLHOOKSTRUCT, window messages).
VK_ESCAPE = 0x1B
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
LLKHF_INJECTED = 0x10


class PynputListener:
    """Global hotkey listener on pynput: a keyboard hook plus a mouse hook, so
    the thumb buttons work as hotkeys and any click while the hotkey is held
    cancels the recording, the same as with evdev. Windows uses low-level
    hooks here, macOS the event tap, X11 XRecord.

    swallow_esc() -> bool says whether an Esc belongs to Dictate right now
    (a recording runs). On Windows such an Esc is handed to on_press and
    kept from every other program; elsewhere it passes through as usual."""

    _BUTTONS = {
        getattr(mouse.Button, name): sentinel
        for name, sentinel in (
            ("x1", ("mouse", "x1")),
            ("x2", ("mouse", "x2")),
            ("button8", ("mouse", "x1")),   # X11 names for the same buttons
            ("button9", ("mouse", "x2")),
            ("left", ("mouse", "left")),
            ("right", ("mouse", "right")),
            ("middle", ("mouse", "middle")),
        )
        if getattr(mouse.Button, name, None) is not None
    }

    def __init__(self, on_press, on_release, on_move=None, swallow_esc=None):
        core.pin_mac_keyboard_layout()   # macOS: before pynput's thread asks for it (core.py)
        self.track_motion = False        # set while the hotkey is held
        self._on_press, self._on_release = on_press, on_release
        self._swallow_esc = swallow_esc
        self._esc_swallowed = False
        kw = {}
        # Only the real Windows backend knows the filter (the dummy one of
        # the tests refuses platform options).
        if swallow_esc is not None and keyboard.Listener.__module__.endswith("_win32"):
            kw["win32_event_filter"] = self._win32_filter
        self._kb = keyboard.Listener(on_press=on_press, on_release=on_release, **kw)
        self._kb.daemon = True
        self._suppress = getattr(self._kb, "suppress_event", None)

        def on_click(x, y, button, pressed):
            key = self._BUTTONS.get(button)
            if key is None:
                return
            cb = on_press if pressed else on_release
            cb(key)

        def on_mouse_move(x, y):
            if self.track_motion and on_move:
                on_move("abs", x, y)

        self._mouse = mouse.Listener(on_click=on_click, on_move=on_mouse_move)
        self._mouse.daemon = True

    def _win32_filter(self, msg, data):
        """Runs in the hook for every key. An Esc that cancels a recording
        (with its auto-repeats and its release) goes to our callbacks only;
        self._suppress raises, which makes the hook drop the event."""
        if data.vkCode != VK_ESCAPE or data.flags & LLKHF_INJECTED:
            return True
        if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
            if not self._esc_swallowed:
                if not self._swallow_esc():
                    return True
                self._esc_swallowed = True
                self._on_press(ESC)
        elif self._esc_swallowed:
            self._esc_swallowed = False
            self._on_release(ESC)
        else:
            return True
        self._suppress()
        return False

    def start(self):
        self._kb.start()
        self._mouse.start()

    def stop(self):
        for l in (self._kb, self._mouse):
            try:
                l.stop()
            except Exception:
                pass


def _make_listener(on_press, on_release, on_move=None, swallow_esc=None):
    """Linux: prefer evdev (works on Wayland+Xorg), fall back to pynput.
    Windows/macOS: pynput straight away, there is no /dev/input."""
    if core.IS_LINUX:
        try:
            import evdev_listener
            l = evdev_listener.Listener(on_press=on_press, on_release=on_release, on_move=on_move)
            l.start()
            core.log.info("keyboard listener: evdev")
            return l
        except Exception as e:
            core.log.warning("evdev unavailable (%s); falling back to pynput", e)
    l = PynputListener(on_press, on_release, on_move, swallow_esc)
    l.start()
    core.log.info("keyboard listener: pynput")
    return l


def grab_hwnd(hwnd):
    """Windows: a picture of a window as it is drawn, browsers included.
    Qt's grabWindow copies the window's device context, which is black for
    windows drawn by the graphics card (Chrome, Edge, Brave, Electron);
    PrintWindow with PW_RENDERFULLCONTENT asks the window to render itself.
    Returns a QImage, or None."""
    import ctypes
    from ctypes import wintypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    H = ctypes.c_void_p
    user32.GetDC.restype = H
    user32.GetDC.argtypes = [H]
    user32.ReleaseDC.argtypes = [H, H]
    user32.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
    user32.PrintWindow.argtypes = [H, H, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype = H
    gdi32.CreateCompatibleDC.argtypes = [H]
    gdi32.CreateCompatibleBitmap.restype = H
    gdi32.CreateCompatibleBitmap.argtypes = [H, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = H
    gdi32.SelectObject.argtypes = [H, H]
    gdi32.DeleteObject.argtypes = [H]
    gdi32.DeleteDC.argtypes = [H]
    gdi32.GetDIBits.argtypes = [H, H, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    def failed(step):
        core.log.debug("window picture: %s failed (error %d)", step, ctypes.GetLastError())
        return None

    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return failed("GetWindowRect")
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0 or w * h > 8000 * 8000:
        return failed(f"size {w}x{h}")
    screen_dc = user32.GetDC(None)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bmp = gdi32.CreateCompatibleBitmap(screen_dc, w, h)
    old = gdi32.SelectObject(mem_dc, bmp)
    try:
        if not user32.PrintWindow(hwnd, mem_dc, 2):        # PW_RENDERFULLCONTENT
            return failed("PrintWindow")
        info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1,
                                biBitCount=32, biCompression=0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(info), 0):
            return failed("GetDIBits")
        return QImage(buf.raw, w, h, w * 4, QImage.Format.Format_RGB32).copy()
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)


def task_question(task: str, words: str) -> str:
    """What an agent gets for a mode of the user's own: its instructions,
    then the words as spoken. Without instructions, just the words."""
    task = (task or "").strip()
    return f"{task}\n\n{words}" if task else words


def jpeg_of(image, max_side=1600, quality=80) -> bytes:
    """A window picture for the bot: at most max_side pixels on the long
    side (enough to read text, small enough to send fast), as JPEG.
    QImage work, so safe off the GUI thread."""
    if image is None or image.isNull():
        return b""
    if max(image.width(), image.height()) > max_side:
        image = image.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.convertToFormat(QImage.Format.Format_RGB888).save(buf, "JPEG", quality)
    return bytes(buf.data())


class Bridge(QObject):
    hotkey_press = pyqtSignal()
    hotkey_release = pyqtSignal()
    answers_watched = pyqtSignal(object)    # {"active": window id, "states": {window id: wm window_state}}
    other_press = pyqtSignal()
    click = pyqtSignal()                     # the left button while the circle is open
    click_release = pyqtSignal()             # ... and let go again: an area marked, if it moved
    add_window = pyqtSignal()                # the middle button while the circle is open
    transcribed = pyqtSignal(str, str, str)   # final text, raw transcript, mode name
    polishing = pyqtSignal()
    marked_result = pyqtSignal(str, str, object)   # #25: the result, the place, the window (wm.WMInfo) it cannot go into
    to_clipboard = pyqtSignal(str)            # text that stays on the clipboard (set in the GUI thread)
    quiet_started = pyqtSignal()              # an entry without an answer went to its agent: ready again
    mode_changed = pyqtSignal(object)         # pie segment index or None
    live_text = pyqtSignal(str)               # all heard so far in the running take (core.start_live_take)
    spot_words = pyqtSignal(str, float, str, str, str, str)   # Spot: words, seconds, page address, window title, Brepper Online draft id and text
    edit_take = pyqtSignal(str, object)       # the text card was clicked: the words to edit, how they go on (_on_edit_take)
    error = pyqtSignal(str)
    notify = pyqtSignal(str, str, int)   # msg, urgency, timeout_ms
    capslock_done = pyqtSignal(bool, str)   # managed flag, message: result of the worker thread
    cancel = pyqtSignal()                   # Esc during a recording
    paste_last = pyqtSignal()
    copy_last = pyqtSignal()
    history_changed = pyqtSignal()
    phone_done = pyqtSignal(object)         # phone_link.Result of the automatic start
    link_done = pyqtSignal(object)          # the workstation link at start: base address or an Exception
    ask_bot = pyqtSignal(str, str, bool, str, str, str, bool)   # question, thinking level ("" = setting), picture, "bot" / "claude" / "pi", Claude's model ("" = setting), the entry's instructions ("" when none), an agent's skill (Claude with the user's own setup)
    ask_webhook = pyqtSignal(str, object)     # the words, the entry (pie.mode_entry) whose webhook answers into a window
    new_webhook = pyqtSignal(str, object)     # the words, the empty place let go on that offered the clipboard's webhook
    update_checked = pyqtSignal(object, str, bool)   # updater.Update or None, error, asked by the user
    update_done = pyqtSignal(object, str)   # restart command (list) or None, error
    store_request = pyqtSignal(str, object, object)   # store_consent.ASKED / STOPPED, cfg, /api/privacy
    do_key_press = pyqtSignal()               # the key of "Do it" (do_key) went down
    stop_task = pyqtSignal()                  # Esc, or "stop" said to "Do it": the task at work ends
    do_key_release = pyqtSignal()             # ... and up
    live_key = pyqtSignal()                   # the key of the live session (live_key) went down
    did = pyqtSignal(bool, str)               # "Do it" carried out a short command, or could not: for the set-up


class ForeignFocus:
    """Windows: remembers the last foreground window of another program (not
    Dictate, not the taskbar), so "paste last" from the tray menu or the
    history window can give it the focus back before pasting. Elsewhere it
    does nothing: hiding Dictate's window hands the focus back by itself."""

    SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                     "TopLevelWindowForOverflowXamlIsland"}

    def __init__(self, parent):
        self.hwnd = None
        if core.IS_WINDOWS:
            self._timer = QTimer(parent)
            self._timer.setInterval(400)
            self._timer.timeout.connect(self._poll)
            self._timer.start()

    def _poll(self):
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        if not h or h == self.hwnd:
            return
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == os.getpid():
            return
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(h, cls, 64)
        if cls.value not in self.SHELL_CLASSES:
            self.hwnd = h

    def restore(self):
        if core.IS_WINDOWS and self.hwnd:
            import ctypes
            u = ctypes.windll.user32
            if u.IsWindow(self.hwnd):
                u.SetForegroundWindow(self.hwnd)


def spot_offer_due(cfg, placed) -> bool:
    """Does "Put Spot on the circle" open by itself? Signed in to Trail, never
    asked before, and Spot on no place yet (placed: on the circle or in a
    tile, as whoever asks has the circle)."""
    return bool(cfg.get("trail_token")) and not cfg.get("trail_spot_offered") and not placed


class SpotPlaceDialog(QDialog):
    """Which place of the circle Spot (or another entry, name) gets: the places as they are (an
    empty one first, chosen already), one picked. Nothing changes here;
    whoever opens it puts Spot on .place() when it is accepted. signed_in:
    opened right after signing in to Trail, and says so. Gone once closed,
    and closed when its parent hides: nobody would find it again."""

    def __init__(self, places, signed_in=False, parent=None, name="Spot"):
        """places: what sits on each place of the circle (pie.circle_places)."""
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("Put {name} on the circle", name=name))
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 14)
        if signed_in:
            v.addWidget(QLabel(tr("You are signed in to Trail.")))
        # The menu path in one piece: it does not wrap at its ">".
        question = QLabel(tr("Which place should {name} get? What is there now stays available under "
                             "Settings\u00a0>\u00a0Circle.", name=name))
        question.setWordWrap(True)
        v.addWidget(question)
        names = pie.PLACE_NAMES[len(places)]
        v.addSpacing(theme.SPACE["xs"])
        self.group = QButtonGroup(self)          # the button's id is its place on the circle
        # The empty places first: Spot there takes nothing away.
        for i in sorted(range(len(places)), key=lambda i: places[i] is not None):
            what = places[i]["name"].replace("&", "&&") if places[i] else tr("empty")    # "&" is no shortcut here
            choice = QRadioButton(f"{tr(names[i])}: {what}")
            self.group.addButton(choice, i)
            v.addWidget(choice)
        v.addSpacing(theme.SPACE["s"])
        buttons = QDialogButtonBox()
        self.put_btn = buttons.addButton(tr("Put {name} here", name=name), QDialogButtonBox.ButtonRole.AcceptRole)
        later = buttons.addButton(tr("Later"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        # Enter on a place puts Spot there. Set once the button is in the
        # dialog: before, Qt has no dialog to tell and forgets it.
        self.put_btn.setDefault(True)
        if None in places:
            self.group.buttons()[0].setChecked(True)
            self.group.buttons()[0].setFocus()
        else:
            # Nothing chosen yet: a focus ring on the first place would look chosen.
            later.setFocus()
        self.put_btn.setEnabled(self.place() is not None)
        self.group.idToggled.connect(lambda *_: self.put_btn.setEnabled(self.place() is not None))
        if parent is not None:
            parent.installEventFilter(self)

    def eventFilter(self, obj, event):
        # The parent hidden by the app (the Spot window gone, the settings
        # closed), not minimised: the question goes with it, as "Later".
        if (obj is self.parent() and event.type() == QEvent.Type.Hide and not event.spontaneous()
                and self.isVisible()):
            self.reject()
        return False

    def place(self):
        """The place picked (its number on the circle), or None."""
        return self.group.checkedId() if self.group.checkedButton() else None


class SettingsDialog(QDialog):
    # Bridge signals for the background download threads.
    _dl_status = pyqtSignal(str)
    _dl_fraction = pyqtSignal(object)   # 0..1, or None while the total is unknown
    _dl_done = pyqtSignal(bool, str)
    _pl_status = pyqtSignal(str)
    _pl_fraction = pyqtSignal(object)
    _pl_done = pyqtSignal(bool, str)
    # A model source works (test passed, download finished): its settings and
    # the written-text switch, saved at once without waiting for Save.
    polish_source_ready = pyqtSignal(dict)
    bot_ready = pyqtSignal(dict)        # bot settings that passed the connection test
    # Signed in to Trail or out: {"trail_token", "trail_handle"}, and
    # "trail_spot_offered" once the question where Spot goes came. Saved at
    # once, so Cancel does not take them back.
    trail_ready = pyqtSignal(dict)
    assist_switched = pyqtSignal(dict)  # Recall or "Do it" switched on or off, or paused: counts at once

    POLISH_SOURCE_KEYS = ("polish_enabled", "polish_backend", "polish_external_url",
                          "polish_external_model", "polish_external_key",
                          "polish_model", "polish_device")

    TAB_GENERAL, TAB_CIRCLE, TAB_POLISH, TAB_BOT, TAB_ASSIST, TAB_ADVANCED = range(6)
    # One size for every page (wider than the main window, with room at
    # the sides); a long page scrolls inside it.
    SIZE = (1000, 900)
    PAD_SIDE, PAD_TOP = 48, 14
    LABEL_W = 180                   # the label column, the same on every page

    def _airy(self):
        """The settings' own look: bigger type, wide margins, labels without
        colons in one column. Set on the dialog, so the main window keeps its
        size."""
        ty, sp = theme.TYPE, theme.SPACE
        family = theme.heading_family()
        heading = f"font-family: '{family}';" if family else ""
        self.setStyleSheet(f"""
QWidget {{ font-size: {ty['body'] + 1}px; }}
QLabel#section {{ {heading} font-size: {ty['lead'] + 2}px; font-weight: 700; color: {theme.TEXT};
                 border-top: 1px solid {theme.LINE}; padding-top: {sp['xl']}px; margin-top: {sp['l'] + 2}px; }}
QLabel#section[first="true"] {{ border-top: 0; padding-top: 0; margin-top: 0; }}
QTabWidget::tab-bar {{ left: {self.PAD_SIDE - 2}px; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {theme.LINE}; padding-top: 0; }}
QTabBar::tab {{ {heading} font-size: {ty['lead']}px; padding: {sp['s'] + 2}px 2px {sp['m']}px 2px; margin-right: 30px; }}
QFrame#settingsFoot {{ border-top: 1px solid {theme.LINE}; }}
QWidget#entryCard {{ background: {theme.SURFACE}; border-radius: {theme.RADIUS['panel']}px; }}
QFrame#agentCard {{ background: {theme.SURFACE}; border-radius: 14px; }}
QFrame#agentCard QLineEdit, QFrame#agentCard QPlainTextEdit, QFrame#agentCard QComboBox {{ background: {theme.INK}; }}
QWidget#sectionRow {{ border-top: 1px solid {theme.LINE}; }}
QWidget#entryCard QLineEdit, QWidget#entryCard QPlainTextEdit, QWidget#entryCard QComboBox {{ background: {theme.INK}; }}
QPushButton#addEntry {{ border-radius: {theme.RADIUS['field']}px; background: {theme.SURFACE_HIGH}; border: 1px solid {theme.LINE_STRONG};
                       padding: 5px 12px 5px 9px; font-size: {ty['body']}px; }}
QPushButton#addEntry:hover {{ border-color: {theme.TEXT_MUTED}; }}
QPushButton#addEntry:focus {{ border: 2px solid {theme.TEXT}; padding: 4px 11px 4px 8px; }}
""")
        for i in range(self.tabs.count()):
            page = self.tabs.widget(i).widget()
            page.layout().setContentsMargins(self.PAD_SIDE, 30, self.PAD_SIDE, 36)
            page.layout().setSpacing(sp['m'])
        for f in self.findChildren(QFormLayout):
            self._airy_form(f)

    @classmethod
    def _airy_form(cls, f):
        f.setHorizontalSpacing(theme.SPACE["xl"])
        f.setVerticalSpacing(14)
        for row in range(f.rowCount()):
            item = f.itemAt(row, QFormLayout.ItemRole.LabelRole)
            label = item.widget() if item else None
            if isinstance(label, QLabel):
                label.setMinimumWidth(cls.LABEL_W)
                label.setText(label.text().rstrip().rstrip(":"))

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Brepper Dictate — Settings"))
        self.setMinimumWidth(640)
        self.cfg = dict(cfg)
        self._pl_user_toggled = False   # the user clicked the written-text switch in this dialog
        self.link_code = ""             # a workstation code pasted into a field of this dialog

        # Six pages: what everybody sets once (General), the circle, written
        # text, the bot, the optional Recall and "Do it" (assist_ui.py), and
        # the knobs only some people need (Advanced).
        self.form = QFormLayout()        # General
        self.adv_form = QFormLayout()    # Advanced
        for f in (self.form, self.adv_form):
            f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._build_general_rows()
        self._build_advanced_rows()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr("Save"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.buttons = buttons

        self.tabs = QTabWidget()
        self.tabs.addTab(self._scroll(self._build_general_page()), tr("General"))
        self.tabs.addTab(self._scroll(self._build_circle_page()), tr("Circle"))
        self.tabs.addTab(self._scroll(self._build_polish_page()), tr("Written text"))
        self.tabs.addTab(self._scroll(self._build_bot_page()), tr("Bot"))
        self.tabs.addTab(self._scroll(self._build_assist_page()), tr("Recall & Do it").replace("&", "&&"))
        self.tabs.addTab(self._scroll(self._build_advanced_page()), tr("Advanced"))

        self.tabs.currentChanged.connect(self._on_tab)
        self._refresh_ask_wait()
        self._refresh_spot_offer()
        # A button on a page is as wide as its words, not as the page (theme: pills).
        for b in self.tabs.findChildren(QPushButton):
            b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, self.PAD_TOP, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tabs)
        # Save and Cancel below a hairline, always in the same place: the
        # window keeps one size on every page, a long page scrolls.
        foot = QFrame()
        foot.setObjectName("settingsFoot")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(self.PAD_SIDE, 18, self.PAD_SIDE, 20)
        self.setup_btn = QPushButton(tr("Setup…"))
        self.setup_btn.setAutoDefault(False)
        self.setup_btn.clicked.connect(self._want_setup)
        self.want_setup = False
        fl.addWidget(self.setup_btn)
        fl.addWidget(buttons, 1)
        layout.addWidget(foot)
        self._layout = layout
        self.guided_steps = []
        self.want_link = False
        self._airy()
        screen = self.screen().availableGeometry() if self.screen() else None
        self.resize(self.SIZE[0], min(self.SIZE[1], screen.height() - 60) if screen else self.SIZE[1])

        # Wire the download-worker bridges, then sync UI to current provider.
        self._dl_status.connect(self.local_status_label.setText)
        self._dl_fraction.connect(lambda f: _show_fraction(self.local_progress, f))
        self._dl_done.connect(self._on_download_done)
        self._pl_status.connect(self.pl_status_label.setText)
        self._pl_fraction.connect(lambda f: _show_fraction(self.pl_progress, f))
        self._pl_done.connect(self._on_polish_download_done)
        self.refresh_model_box(self.cfg.get("model", core.DEFAULT_MODEL))
        self.on_provider_changed()
        self._update_capslock_row()
        self._refresh_polish_status()

    # ------------------------------------------------------------------ guided set-up
    STEP_TEXTS = {
        TAB_GENERAL: ("Your key and speech recognition",
                      "Pick the key you hold while you speak. \"Local\" understands German offline on this "
                      "computer: download the model once (about 640 MB) and nothing leaves the machine."),
        TAB_POLISH: ("Written text (optional)",
                     "A language model turns the dictation into tidy text or an email. If one already runs "
                     "here (Ollama, LM Studio, llama-server …), choose \"A server that is already running\", "
                     "enter its address and test it. Otherwise just go on with Next; you can add it later."),
        TAB_BOT: ("Your bot (optional)",
                  "If you run your own assistant (Hermes, Open WebUI, Ollama …), enter its address and "
                  "test it: \"Ask your bot\" then appears in the circle. Otherwise just go on with Next."),
        TAB_CIRCLE: ("All set",
                     "Hold the hotkey and speak; let go and the text appears where the cursor is. Move the "
                     "mouse while holding to pick a place of the circle. Everything here can be changed "
                     "later under Settings."),
    }

    # After the first dictation worked: the agent, written text, the circle.
    EXTRA_STEP_TEXTS = {
        TAB_BOT: ("Talk to your agent (optional)",
                  "\"Ask your bot\" in the circle sends what you say, with the windows you double-click, to "
                  "your own agent. Brepper has looked for agents on this computer: pick one with \"Use it\", "
                  "or install Claude Code. Several at once is fine: the circle then lets you pick. "
                  "Nothing to use? Just go on with Next."),
        TAB_POLISH: ("Written text (optional)",
                     "Email, English, short message and your own modes need a small language model. "
                     "Brepper can download one (Gemma 4) or use the Ollama or LM Studio you already run. "
                     "Without one, the text stays as spoken: just go on with Next."),
        TAB_CIRCLE: ("Your circle",
                     "Pick how many places the circle has (4, 6 or 8) and drag entries onto them. "
                     "\"Ask your bot\" goes on the left by itself once an agent is set up. "
                     "Everything here can be changed later under Settings > Circle."),
    }

    def start_guided(self, extras=False):
        """First start: the pages one after the other, with Back and Next,
        instead of tabs. Tests and downloads save as they do in Settings;
        Finish saves the rest. extras: only the agent, written text and the
        circle, for after the first dictation worked."""
        self._step_texts = self.EXTRA_STEP_TEXTS if extras else self.STEP_TEXTS
        self.guided_steps = ([self.TAB_BOT, self.TAB_POLISH, self.TAB_CIRCLE] if extras else
                             [self.TAB_GENERAL, self.TAB_POLISH, self.TAB_BOT, self.TAB_CIRCLE])
        self.setWindowTitle(tr("Brepper Dictate — Set up"))
        self.tabs.tabBar().hide()
        self.circle_intro.hide()        # the step says it already
        if extras:
            self.bot_intro.hide()
        self.step_title = QLabel()
        self.step_title.setStyleSheet(theme.heading_css(theme.TYPE["title"]))
        self.step_intro = self._note("", muted=False)
        for lbl, top in ((self.step_title, 10), (self.step_intro, 6)):
            lbl.setContentsMargins(self.PAD_SIDE, top, self.PAD_SIDE, 6)
        self._layout.insertWidget(0, self.step_title)
        self._layout.insertWidget(1, self.step_intro)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).hide()
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Set up later"))
        self.back_btn = self.buttons.addButton(tr("Back"), QDialogButtonBox.ButtonRole.ActionRole)
        self.next_btn = self.buttons.addButton(tr("Next"), QDialogButtonBox.ButtonRole.ActionRole)
        self.next_btn.setDefault(True)
        self.back_btn.clicked.connect(lambda: self._go(self._step - 1))
        self.next_btn.clicked.connect(self._next)
        self._go(0)

    def _go(self, step):
        self._step = max(0, min(step, len(self.guided_steps) - 1))
        tab = self.guided_steps[self._step]
        self.tabs.setCurrentIndex(tab)
        title, intro = getattr(self, "_step_texts", self.STEP_TEXTS)[tab]
        self.step_title.setText(tr("Step {n} of {total} · {title}", n=self._step + 1,
                                   total=len(self.guided_steps), title=tr(title)))
        self.step_intro.setText(tr(intro))
        self.back_btn.setEnabled(self._step > 0)
        last = self._step == len(self.guided_steps) - 1
        # Always "Next": optional steps say in their text that Next is fine
        # with nothing entered ("Skip" next to "Set up later" was confusing).
        self.next_btn.setText(tr("Finish") if last else tr("Next"))

    def _next(self):
        if self._step == len(self.guided_steps) - 1:
            self.accept()
        else:
            if self.guided_steps[self._step + 1] == self.TAB_CIRCLE:
                # The circle as it will be, with the bot entered one step before.
                self.pl_ring.cfg = {**self.pl_ring.cfg, **self._bot_cfg()}
                self.pl_ring.set_modes(list(self._modes))
            self._go(self._step + 1)

    # ------------------------------------------------------------------ layout helpers
    @staticmethod
    def _scroll(page):
        """Every page scrolls on its own, so the dialog fits small screens."""
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(page)
        return area

    @staticmethod
    def _section_label(text):
        lbl = QLabel(text)
        lbl.setObjectName("section")
        lbl.setIndent(0)            # a label with a line (frame) is indented otherwise, off the page's edge
        return lbl

    @classmethod
    def _label_with_note(cls, text, note):
        """A form label with a small line under it that says how to fill the field."""
        lbl = QLabel(f"{html.escape(text)}<br><span style=\"color: {theme.TEXT_FAINT}; font-size: "
                     f"{theme.TYPE['caption']}px;\">{html.escape(note)}</span>")
        lbl.setWordWrap(True)
        lbl.setFixedWidth(cls.LABEL_W)
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        return lbl

    @classmethod
    def _section(cls, form, text):
        lbl = cls._section_label(text)
        form.addRow(lbl)
        return lbl

    @staticmethod
    def _note(text, muted=True):
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        if muted:
            lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        return lbl

    def _show(self, widget, on):
        """Show or hide a form row (field and label), whichever page it is on."""
        for f in (self.form, self.adv_form, getattr(self, "pl_form", None), getattr(self, "entry_form", None),
                  getattr(self, "trail_form", None)):
            if f is not None and f.getWidgetPosition(widget)[0] >= 0:
                f.setRowVisible(widget, on)
                return

    # ------------------------------------------------------------------ General
    def _build_general_rows(self):
        cfg = self.cfg
        self.lang_box = QComboBox()
        for code, label in i18n.LANGUAGES:
            self.lang_box.addItem(label, code)
        i = self.lang_box.findData(cfg.get("ui_language", "auto"))
        self.lang_box.setCurrentIndex(max(i, 0))

        self._section(self.form, tr("Dictation")).setProperty("first", True)
        self.key_box = QComboBox()
        for k in core.KEY_MAP:
            if not core.IS_LINUX and k in core.EVDEV_ONLY_KEYS:
                continue
            self.key_box.addItem(k.upper().replace("_", " "), k)
        i = self.key_box.findData(cfg.get("key", core.DEFAULT_CONFIG["key"]))
        self.key_box.setCurrentIndex(max(i, 0))
        self.form.addRow(tr("Hotkey:"), self.key_box)

        # Only offered with Caps Lock as hotkey: otherwise every press would
        # also toggle Caps Lock and the typed text would come out in capitals.
        self.capslock_box = QCheckBox(tr("Disable the Caps Lock function (use the key only for dictation)"))
        self.capslock_box.setChecked(bool(cfg.get("disable_capslock", True)))
        if capslock.is_available():
            self.capslock_box.setToolTip(tr(
                "While Dictate runs, the Caps Lock function is switched off in the desktop\n"
                "(GNOME keyboard option caps:none), after turning Caps Lock itself off so it\n"
                "cannot stay on. Only with direct access to the input devices (group 'input');\n"
                "until then Caps Lock keeps working. Closing Dictate gives the function back."
            ))
        else:
            self.capslock_box.setEnabled(False)
            self.capslock_box.setToolTip(tr("Needs GNOME (the gsettings tool) to change the desktop setting."))
        self.form.addRow("", self.capslock_box)
        self.key_box.currentIndexChanged.connect(self._update_capslock_row)

        self.mode_box = QComboBox()
        self.mode_box.addItem(tr("Push-to-talk (hold key)"), "ptt")
        self.mode_box.addItem(tr("Toggle (tap to start, tap to stop)"), "toggle")
        i = self.mode_box.findData(cfg.get("mode", "ptt"))
        self.mode_box.setCurrentIndex(max(i, 0))
        self.form.addRow(tr("Mode:"), self.mode_box)

        self.stt_section = self._section(self.form, tr("Speech recognition"))
        self.provider_box = QComboBox()
        # The offline model first, the cloud and server providers follow as "Optional".
        for pid, pdef in sorted(core.PROVIDERS.items(), key=lambda kv: not kv[1].get("is_local")):
            if pdef.get("trail") and not core.ONLINE_FOR_ALL and pid != cfg.get("provider"):
                continue    # for Spots only for now; still listed where chosen, so Save does not switch it
            label = tr(pdef["label"]) if pdef.get("is_local") else tr("Optional: {label}", label=tr(pdef["label"]))
            self.provider_box.addItem(label, pid)
        i = self.provider_box.findData(cfg.get("provider", core.FRESH_PROVIDER))
        self.provider_box.setCurrentIndex(max(i, 0))
        self.provider_box.currentIndexChanged.connect(self.on_provider_changed)
        self.form.addRow(tr("Provider:"), self.provider_box)

        # --- API key row (hidden when a local provider is selected) ---
        self.api_key_edit = QLineEdit()
        # A code from the workstation's "Connect devices" pasted here (or into
        # the server address) means "use that workstation": take it there.
        self.api_key_edit.textChanged.connect(self._maybe_link_code)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        show_btn = QPushButton(tr("show"))
        show_btn.setCheckable(True)
        show_btn.toggled.connect(
            lambda on: self.api_key_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.api_key_edit)
        row.addWidget(show_btn)
        self.api_key_wrap = QWidget()
        self.api_key_wrap.setLayout(row)
        self.api_key_label = QLabel()
        self.form.addRow(self.api_key_label, self.api_key_wrap)

        # --- Server URL row (shown only for the Dictate server provider) ---
        self.server_url_edit = QLineEdit(cfg.get("server_url", core.DEFAULT_CONFIG["server_url"]))
        self.server_url_edit.textChanged.connect(self._maybe_link_code)
        self.server_url_edit.setPlaceholderText("http://dictate-server:8000")
        self.server_url_edit.setToolTip(tr(
            "Base URL of a Dictate server (server/ in the repository) on your own PC\n"
            "or VPS, usually reached over Tailscale/Headscale: http://<name or IP>:8000.\n"
            "The token comes from `dictate-server add <name>` on that machine."
        ))
        self.form.addRow(tr("Server URL:"), self.server_url_edit)

        # Per-provider key cache — only providers that actually take a key.
        self._keys = {
            pid: cfg.get(pdef["key_field"], "")
            for pid, pdef in core.PROVIDERS.items()
            if pdef.get("key_field") and not pdef.get("trail")     # Brepper Online: the Trail sign-in, not a key
        }

        self.model_box = QComboBox()
        self.form.addRow(tr("Model:"), self.model_box)
        # A local model of its own: whether it is there, and its download button.
        self.model_box.currentIndexChanged.connect(
            lambda _: self._refresh_local_status() if core.PROVIDERS[self.provider_box.currentData()].get("is_local")
            else None)

        # --- Local-STT panel (shown only when a local provider is selected) ---
        self.local_status_label = QLabel()
        self.local_status_label.setWordWrap(True)
        self.form.addRow(tr("Local model:"), self.local_status_label)
        self.local_download_btn = QPushButton()
        self.local_download_btn.clicked.connect(self.on_download_model)
        self.form.addRow("", self.local_download_btn)
        self.local_progress = QProgressBar()
        self.local_progress.setRange(0, PROGRESS_STEPS)
        self.form.addRow("", self.local_progress)
        self._downloading_local = False

        self.test_btn = QPushButton(tr("Test API key"))
        self.test_btn.clicked.connect(self.on_test)
        self.form.addRow("", self.test_btn)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setOpenExternalLinks(True)
        self.hint.setStyleSheet(f"color: {theme.TEXT_MUTED}; padding: 2px 0 6px 0;")
        self.hint.setIndent(0)

        self.vocab_edit = QPlainTextEdit(cfg.get("vocabulary", "") or "")
        self.vocab_edit.setPlaceholderText(tr("Jane Doe\nParakeet\nPost Gres -> PostgreSQL"))
        self.vocab_edit.setToolTip(tr(
            "A term is sent to Groq and OpenAI as the Whisper prompt (the local model\n"
            "has none) and given to the written-text model as its word list.\n"
            "\"Wrong -> Right\" is replaced in every transcript, whole words, any case,\n"
            "also offline. \"#\" starts a comment."
        ))
        self.vocab_edit.setFixedHeight(96)

        self.history_box = QComboBox()
        for d in history.RETENTION_CHOICES:
            label = (tr("Off — store nothing (deletes the history)") if d == 0
                     else tr("Keep everything") if d < 0 else tr("{n} days", n=d))
            self.history_box.addItem(label, d)
        i = self.history_box.findData(history.days(cfg))
        self.history_box.setCurrentIndex(i if i >= 0 else self.history_box.findData(history.DEFAULT_DAYS))
        self.history_box.setToolTip(tr(
            "Every dictation is kept on this computer: time, program, the text as spoken\n"
            "and as written, for search, copying and statistics. Nothing leaves the machine."
        ))

    def _build_general_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        # Before the speech recognition, so the set-up on first start shows it without scrolling.
        row = self.form.getWidgetPosition(self.stt_section)[0]
        self.form.insertRow(row, self._section_label(tr("Workstation")))
        link = self.cfg.get("link") or {}
        if link:
            used = [name for key, name in (("stt", tr("speech recognition")), ("polish", tr("written text")),
                                           ("bot", tr("bot"))) if link.get(key)]
            status = tr("This computer uses {name}: {parts}.", name=link.get("name") or tr("a workstation"),
                        parts=", ".join(used) or tr("nothing"))
        else:
            status = tr("Another PC with Dictate that is always on can do the work for this one: speech "
                        "recognition, written text and the bot.")
        self.form.insertRow(row + 1, self._note(status))
        self.link_btn = QPushButton(tr("Use a workstation…"))
        self.link_btn.clicked.connect(self._want_link)
        self.form.insertRow(row + 2, "", self.link_btn)
        v.addLayout(self.form)
        v.addWidget(self.hint)
        f2 = QFormLayout()
        f2.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._build_trail_rows(f2)
        self._section(f2, tr("Names and terms"))
        f2.addRow(self._note(tr("One per line (optional). Fixes words the recognizer spells by sound. "
                                "\"Wrong -> Right\" replaces a word in every transcript.")))
        f2.addRow(self.vocab_edit)
        self._section(f2, tr("Language and history"))
        f2.addRow(tr("Language:"), self.lang_box)
        f2.addRow(tr("Keep history:"), self.history_box)
        v.addLayout(f2)
        v.addStretch()
        return page

    # ------------------------------------------------------------------ Advanced
    def _build_advanced_rows(self):
        import os as _os
        cfg = self.cfg
        cpu_max = max(1, _os.cpu_count() or 1)
        f = self.adv_form

        self._section(f, tr("Dictation"))
        self.threshold_box = QDoubleSpinBox()
        self.threshold_box.setRange(0.0, 5.0)
        self.threshold_box.setSingleStep(0.1)
        self.threshold_box.setDecimals(1)
        self.threshold_box.setSuffix(" s")
        self.threshold_box.setValue(float(cfg.get("threshold", 0.0)))
        self.threshold_box.setToolTip(tr(
            "Recording starts immediately on press; release sends for transcription.\n"
            "If you release before this duration, the recording is discarded. 0 =\n"
            "always send. Recommended ~2.0s when bound to Ctrl/Alt/Shift so brief\n"
            "taps and shortcuts don't transcribe."
        ))
        f.addRow(tr("Min hold to send:"), self.threshold_box)

        # Single keys for the last dictation; the hotkey system knows no combos.
        self.paste_key_box = self._key_choice(cfg.get("paste_last_key", ""))
        self.paste_key_box.setToolTip(tr("Inserts the last dictation again where the cursor is.\n"
                                         "The program you type into receives this key as well."))
        f.addRow(tr("Paste last dictation:"), self.paste_key_box)
        self.copy_key_box = self._key_choice(cfg.get("copy_last_key", ""))
        self.copy_key_box.setToolTip(tr("Copies the last dictation to the clipboard.\n"
                                        "The program you type into receives this key as well."))
        f.addRow(tr("Copy last dictation:"), self.copy_key_box)

        self.adv_stt_section = self._section(f, tr("Speech recognition"))
        self.local_threads_box = QSpinBox()
        self.local_threads_box.setRange(1, cpu_max)
        self.local_threads_box.setValue(int(cfg.get("local_stt_num_threads", min(4, cpu_max))))
        self.local_threads_box.setToolTip(tr(
            "sherpa-onnx CPU thread count. 4 = best latency/resource balance on\n"
            "this system; more brings little. Changing this rebuilds the recognizer."
        ))
        f.addRow(tr("CPU threads:"), self.local_threads_box)

        self._section(f, tr("Written text"))
        self.pl_timeout_box = QDoubleSpinBox()
        self.pl_timeout_box.setRange(1.0, 60.0)
        self.pl_timeout_box.setSingleStep(1.0)
        self.pl_timeout_box.setDecimals(0)
        self.pl_timeout_box.setSuffix(" s")
        self.pl_timeout_box.setValue(float(cfg.get("polish_timeout", polish.DEFAULT_TIMEOUT)))
        self.pl_timeout_box.setToolTip(tr("If the model takes longer than this, the raw transcript is typed."))
        f.addRow(tr("Give up after:"), self.pl_timeout_box)

        self.pl_threads_box = QSpinBox()
        self.pl_threads_box.setRange(1, cpu_max)
        self.pl_threads_box.setValue(int(cfg.get("polish_threads", polish.DEFAULT_THREADS)))
        self.pl_threads_box.setToolTip(tr("CPU threads for llama-server. Only matters when running on the CPU."))
        f.addRow(tr("CPU threads:"), self.pl_threads_box)

        self.pl_profiles_edit = QPlainTextEdit(self._profiles_to_text(cfg))
        self.pl_profiles_edit.setFixedHeight(110)
        self.pl_profiles_edit.setToolTip(tr(
            "The word on the left is looked for in the title and program name of the\n"
            "window that will receive the text (case does not matter). The first\n"
            "match wins. On GNOME Wayland the window title is not available, so\n"
            "the default line is used there."
        ))
        f.addRow(self._label_with_note(tr("Per window"), tr("one line each, \"word in window title = "
                                                             "instructions\"; \"* = ...\" is the default")),
                 self.pl_profiles_edit)

    def _build_advanced_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(self._note(tr("Settings most people never need to change.")))
        v.addLayout(self.adv_form)
        v.addStretch()
        v.addWidget(self._about_label())
        return page

    @staticmethod
    def _about_label():
        """Who made it and under which license: the AGPL's Appropriate Legal
        Notices. A version changed by someone else says "Based on Brepper by
        Dirk Winiecki" here instead (LICENSE, additional terms)."""
        repo = "https://github.com/winidi/brepper-dictate"

        def link(url, text):
            return f'<a href="{url}" style="color: {theme.SIGNAL}; text-decoration: none;">{text}</a>'
        label = QLabel(
            f"Brepper {updater.current_version()} · " + tr("by Dirk Winiecki") + " · "
            + link("https://brepper.com", "brepper.com") + "<br>"
            + tr("Free software under the GNU AGPL 3.0, without any warranty.") + " "
            + link(repo, tr("Source code")) + " · " + link(f"{repo}/blob/main/LICENSE", tr("License")) + " · "
            + link(f"{repo}/blob/main/LICENSE-ADDITIONAL-TERMS", tr("Additional terms")) + " · "
            + link(f"{repo}/blob/main/THIRD_PARTY_LICENSES.md", tr("Third-party licenses")))
        label.setObjectName("aboutLabel")
        label.setWordWrap(True)
        label.setOpenExternalLinks(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setStyleSheet(theme.caption_css())
        return label

    # ------------------------------------------------------------------ Trail
    def _build_trail_rows(self, f):
        """Signing this computer in to Brepper Trail: a page opens in the
        browser where the sign-in is confirmed; the token is kept at once."""
        self._section(f, tr("Trail"))
        f.addRow(self._note(tr("Post web pages with what you say about them into Trails on brepper.com: put "
                               "\"Spot\" on the circle.")))
        self.trail_status = QLabel()
        self.trail_status.setWordWrap(True)
        self.trail_btn = QPushButton()
        self.trail_btn.clicked.connect(self._trail_toggle)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.trail_status, 1)
        row.addWidget(self.trail_btn)
        wrap = QWidget()
        wrap.setLayout(row)
        f.addRow(tr("Account:"), wrap)
        # Signed in, but Spot nowhere on the circle: one click to give it a
        # place. An offer, not a warning.
        self.trail_form = f
        self.spot_offer_row = QWidget()
        offer = QHBoxLayout(self.spot_offer_row)
        offer.setContentsMargins(0, 0, 0, 0)
        self.spot_offer_note = self._note("")
        offer.addWidget(self.spot_offer_note, 1)
        self.spot_offer_btn = QPushButton(tr("Put on the circle …"))
        self.spot_offer_btn.clicked.connect(lambda: self._choose_spot_place())
        offer.addWidget(self.spot_offer_btn)
        f.addRow("", self.spot_offer_row)
        self._spot_put = False          # a place chosen for Spot in this dialog, written by Save
        self.trail_page_spots = QCheckBox(tr("Show when the page in the browser has Spots"))
        self.trail_page_spots.setChecked(bool(self.cfg.get("trail_page_spots", True)))
        self.trail_page_open = QCheckBox(tr("Open them right away"))
        self.trail_page_open.setChecked(bool(self.cfg.get("trail_page_open", False)))
        self.trail_page_spots.toggled.connect(self.trail_page_open.setEnabled)
        self.trail_page_open.setEnabled(self.trail_page_spots.isChecked())
        f.addRow(tr("Spots on pages:"), self.trail_page_spots)
        f.addRow("", self.trail_page_open)
        f.addRow(self._note(tr("Brepper reads the address of the tab in front from the browser's own session file "
                               "and compares it here, on this computer. Only when the page is in one of your Trails "
                               "does it ask Trail for its Spots.")))
        self.trail_own_models = QCheckBox(tr("Only my own models"))
        self.trail_own_models.setChecked(bool(self.cfg.get("trail_own_models", False)))
        f.addRow(tr("Models:"), self.trail_own_models)
        f.addRow(self._note(tr("Brepper then sends neither recordings nor text to the server's models: Schrifttext "
                               "is written only by your own model, and no topic is suggested. The finished Spot "
                               "still goes to Brepper Trail when you post it.")))
        self._trail_pairing = None
        self._trail_error = ""
        self.finished.connect(lambda _r: self._trail_pairing is not None and self._trail_pairing.stop())
        self._refresh_trail()

    def _refresh_trail(self):
        waiting = self._trail_pairing is not None and self._trail_pairing.running
        handle = self.cfg.get("trail_handle") or ""
        if waiting:
            text, button = tr("Confirm in the browser that this computer may post. Waiting …"), tr("Cancel")
        elif self.cfg.get("trail_token"):
            text = tr("Signed in as @{handle}", handle=handle) if handle else tr("Signed in.")
            button = tr("Sign out")
        else:
            text, button = self._trail_error or tr("Not signed in."), tr("Sign in")
        self.trail_status.setText(text)
        self.trail_status.setStyleSheet(f"color: {theme.ERROR};" if self._trail_error and not waiting else "")
        self.trail_btn.setText(button)
        if getattr(self, "_shown_provider", None) and core.PROVIDERS[self._shown_provider].get("trail"):
            self.on_provider_changed()
        self._refresh_spot_offer()

    def _refresh_spot_offer(self):
        """The line that offers Spot a place: signed in, and Spot on no place
        of the circle as the editor has it now (a tile counts). Once a place
        is chosen here it says that Save gives it."""
        if not hasattr(self, "pl_ring"):        # the circle page is built after this one
            return
        placed = self.pl_ring.placed(pie.SPOT_ID)
        pending = self._spot_put and placed
        self.spot_offer_note.setText(tr("Spot gets its place when you save.") if pending
                                     else tr("Spot is not on your circle yet."))
        self.spot_offer_btn.setVisible(not pending)
        self._show(self.spot_offer_row, pending or (bool(self.cfg.get("trail_token")) and not placed))

    def _choose_spot_place(self, signed_in=False):
        dlg = SpotPlaceDialog(self.pl_ring.circle_places(), signed_in, self)
        dlg.accepted.connect(lambda: self.put_spot(dlg.place()))
        dlg.open()

    def put_spot(self, place):
        """Spot onto a place of the circle in the editor, as a drag puts it
        there: the editor's slots hold edits whose other half (the entries,
        the centre) only Save writes, so Save writes this too and Cancel
        drops it with them."""
        self._spot_put = True
        self.pl_ring.put(pie.SPOT_ID, place)

    def _trail_toggle(self):
        import spot_window
        import trail_client
        self._trail_error = ""
        if self._trail_pairing is not None and self._trail_pairing.running:
            self._trail_pairing.stop()
            self._trail_pairing.running = False
        elif self.cfg.get("trail_token"):
            # Signed out: the token is forgotten here, and revoked on the server where that works.
            client = trail_client.TrailClient.from_config(self.cfg)

            def revoke():
                try:
                    client.sign_out()
                except Exception as e:       # noqa: BLE001 — the token is forgotten here either way
                    core.log.info("trail sign-out on the server: %s", getattr(e, "code", "") or type(e).__name__)
            threading.Thread(target=revoke, daemon=True).start()
            self._trail_set({"trail_token": "", "trail_handle": ""})
        else:
            if self._trail_pairing is None:
                self._trail_pairing = spot_window.Pairing(self)
                self._trail_pairing.done.connect(self.trail_paired)
                self._trail_pairing.failed.connect(self._trail_failed)
            self._trail_pairing.start(trail_client.base_url(self.cfg))
        self._refresh_trail()

    def trail_paired(self, got):
        """Signed in, here or from the Spot window while this dialog is open:
        kept at once, and the question where Spot goes when it is due, with
        the circle as edited here."""
        values = {"trail_token": got.get("device_token") or "",
                  "trail_handle": (got.get("me") or {}).get("handle") or ""}
        due = spot_offer_due(dict(self.cfg, **values), self.pl_ring.placed(pie.SPOT_ID))
        if due:
            values["trail_spot_offered"] = True
        self._trail_set(values)
        if due:
            self._choose_spot_place(signed_in=True)

    def _trail_failed(self, message):
        self._trail_error = message
        self._refresh_trail()

    def _trail_set(self, values):
        self.cfg.update(values)
        self.trail_ready.emit(dict(values))
        self._refresh_trail()

    def _want_setup(self):
        """Saves what is in the dialog and opens the set-up next."""
        self.want_setup = True
        self.accept()

    def _want_link(self):
        """Saves what is in the dialog and opens "Use a workstation" next."""
        self.want_link = True
        self.accept()

    def _maybe_link_code(self, text):
        text = (text or "").strip()
        if not text.lower().startswith("dictate://") or self.link_code:
            return
        self.link_code = text
        for edit in (self.api_key_edit, self.server_url_edit):      # not saved as a key or address
            if edit.text().strip() == text:
                edit.blockSignals(True)
                edit.setText(self.cfg.get("server_url", "") if edit is self.server_url_edit else "")
                edit.blockSignals(False)
        QTimer.singleShot(0, self._want_link)

    def _update_capslock_row(self):
        self._show(self.capslock_box, self.key_box.currentData() == "caps_lock")

    @staticmethod
    def _key_choice(current):
        box = QComboBox()
        box.addItem(tr("None"), "")
        for k in core.KEY_MAP:
            if k in MODIFIER_KEYS or (not core.IS_LINUX and k in core.EVDEV_ONLY_KEYS):
                continue
            box.addItem(k.upper().replace("_", " "), k)
        box.setCurrentIndex(max(box.findData(current or ""), 0))
        return box

    # ------------------------------------------------------------------ Bot
    def _build_bot_page(self):
        """The agents "Ask your bot" can reach, one card each (your bot, that
        is Hermes or another server; Claude Code; Pi) with what it is now,
        and below them what the bot gets with a question."""
        page = QWidget()
        v = QVBoxLayout(page)
        self.bot_intro = intro = self._note(tr(
            "Optional: \"Ask your bot\" in the circle sends a spoken question to your own assistant, together "
            "with the program and window title you were in and any marked text, and shows the answer at the "
            "pointer."))
        v.addWidget(intro)
        # "Your agents", with Look again once for all of them.
        head = QWidget()
        head.setObjectName("sectionRow")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, theme.SPACE["xl"], 0, 0)
        title = self._section_label(tr("Your agents"))
        title.setProperty("first", True)
        hl.addWidget(title)
        hl.addStretch()
        self.look_again_btn = QPushButton(tr("Look again"))
        self.look_again_btn.clicked.connect(self._find_agents)
        hl.addWidget(self.look_again_btn)
        v.addSpacing(theme.SPACE["l"])
        v.addWidget(head)
        v.addSpacing(theme.SPACE["s"])

        card, bf, self.bot_pill = self._agent_card(tr("Your bot"))
        bf.addRow(self._note(tr("Hermes or another service with an OpenAI-compatible chat API: Open WebUI, LiteLLM, "
                                "LM Studio, Ollama, n8n. Without a URL there is no bot and nothing is sent.")))
        self._build_hermes_part(bf)
        self._build_found_servers(bf)
        self.bot_url = QLineEdit(self.cfg.get("bot_url") or "")
        self.bot_url.setPlaceholderText("http://127.0.0.1:8642/v1")
        self.bot_url.setToolTip(tr(
            "Base URL of the chat API, usually ending in /v1.\n"
            "Hermes: http://127.0.0.1:8642/v1   Ollama: http://127.0.0.1:11434/v1\n"
            "Your question and the window context go to this address."))
        bf.addRow(tr("Bot URL:"), self.bot_url)
        self.bot_model = QLineEdit(self.cfg.get("bot_model") or "")
        self.bot_model.setPlaceholderText(tr("leave empty if the service has only one"))
        bf.addRow(tr("Model name:"), self.bot_model)
        self.bot_key = QLineEdit(self.cfg.get("bot_key") or "")
        self.bot_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.bot_key.setPlaceholderText(tr("optional"))
        bf.addRow(tr("API key:"), self.bot_key)
        self.bot_reasoning = QComboBox()
        for level, label in (("", tr("as the service is set up")), ("none", tr("off — fastest")),
                             ("low", tr("short")), ("medium", tr("normal")), ("high", tr("thorough"))):
            self.bot_reasoning.addItem(label, level)
        self.bot_reasoning.setCurrentIndex(max(self.bot_reasoning.findData(self.cfg.get("bot_reasoning", "none")), 0))
        self.bot_reasoning.setToolTip(tr(
            "How long the bot thinks before it answers, unless you pick it in the circle:\n"
            "move past \"Ask your bot\" into the outer arc. Off answers fastest."))
        bf.addRow(tr("Thinking:"), self.bot_reasoning)
        self.bot_test_btn = QPushButton(tr("Test connection"))
        self.bot_test_btn.clicked.connect(self.on_test_bot)
        bf.addRow("", self.bot_test_btn)
        # The same model can write the text of the circle's modes too.
        self.bot_for_polish = QCheckBox(tr("Also use this model for written text (Email, English, Verbatim …)"))
        self.bot_for_polish.setToolTip(tr(
            "The modes of the circle then go to the same server as \"Ask your bot\";\n"
            "nothing has to be downloaded. Off: only \"Ask your bot\" uses it.\n"
            "Hermes is an agent: written text through it is slower than through a plain model server."))
        self._bot_polish_touched = False
        self._bot_polish_linked = False
        self._polish_before_bot = None    # written text's own source while it is linked to the bot
        self.bot_for_polish.clicked.connect(self._bot_polish_clicked)
        bf.addRow(self.bot_for_polish)
        # Written text's source as saved: where it stays when the bot becomes Hermes.
        self._polish_saved = (self.pl_backend_box.currentData(), self.pl_ext_url.text(), self.pl_ext_model.text(),
                              self.pl_ext_key.text())
        self._sync_bot_polish()                  # as saved: shown, ticked only if it already is so
        self.bot_url.textChanged.connect(lambda _=None: self._fill_hermes_key())
        for w in (self.bot_url, self.bot_model, self.bot_key):
            w.textChanged.connect(lambda _=None: self._sync_bot_polish(default=True))
        # Written text set up on its own page: the box steps aside.
        self.pl_enabled.toggled.connect(self._polish_switched)
        self.pl_backend_box.currentIndexChanged.connect(lambda _=0: self._unlink_bot_polish())
        self.pl_ext_url.textEdited.connect(lambda _="": self._unlink_bot_polish())
        v.addWidget(card)

        import claude_code
        card, cf, self.claude_pill = self._agent_card("Claude Code")
        cf.addRow(self._note(tr("Your own Claude Code, with your Claude login.")))
        self._build_claude_install(cf)
        self.claude_enabled = QCheckBox(tr("In \"Ask your bot\""))
        self.claude_enabled.setChecked(bool(self.cfg.get("claude_code_enabled")))
        self.claude_enabled.setEnabled(bool(claude_code.program()) or self.claude_enabled.isChecked())
        self.claude_enabled.setToolTip(tr(
            "A second bot next to the one above, for when you want it: Brepper starts the program\n"
            "claude on this computer for each question, with your own login (Pro, Max). It gets\n"
            "the same window context, web search, and the tools in {file}.\n"
            "It shows in \"Ask your bot\" in the circle.", file=str(claude_code.MCP_FILE)))
        cf.addRow(self.claude_enabled)
        self.claude_own = QCheckBox(tr("Use my own Claude setup (connectors, skills, settings)"))
        self.claude_own.setChecked(claude_code.own_setup(self.cfg))
        self.claude_own.setToolTip(tr(
            "Claude then brings what you set up for it: the connectors you added at claude.ai\n"
            "(Gmail, Calendar, Drive …), your own MCP servers and skills. So \"answer this email\"\n"
            "can draft the answer. It answers a little slower, as it has more to read.\n"
            "Each tool asks once in the answer window (Allow once / Always allow). It still\n"
            "cannot change files or run programs on this computer."))
        cf.addRow(self.claude_own)
        self.claude_effort = self._thinking_box(
            (("", tr("as set up in Claude Code")), ("low", tr("short")), ("medium", tr("normal")),
             ("high", tr("thorough")), ("max", tr("maximum"))),
            self.cfg.get("claude_code_effort", ""),
            tr("How long Claude thinks before it answers, unless you pick it in the circle."))
        cf.addRow(tr("Thinking:"), self.claude_effort)
        self._claude_forget = False
        allowed = claude_code.allowed_always(self.cfg)
        if allowed:
            self.claude_forget_btn = QPushButton(tr("Forget the tools allowed for good ({n})", n=len(allowed)))
            self.claude_forget_btn.setToolTip("\n".join(claude_code.tool_label(n) for n in allowed))
            self.claude_forget_btn.clicked.connect(self._forget_claude_tools)
            cf.addRow(self.claude_forget_btn)
        v.addWidget(card)

        import pi_agent
        card, pf, self.pi_pill = self._agent_card("Pi")
        pf.addRow(self._note(tr("Your own Pi (pi.dev), with the model you set up for it.")))
        self.pi_enabled = QCheckBox(tr("In \"Ask your bot\""))
        self.pi_enabled.setChecked(bool(self.cfg.get("pi_enabled")))
        self.pi_enabled.setEnabled(bool(pi_agent.program()) or self.pi_enabled.isChecked())
        self.pi_enabled.setToolTip(tr(
            "Brepper starts the program pi on this computer for each question, with the model\n"
            "you set up in Pi (a subscription, an API key or a model on this computer). It gets\n"
            "the same window context. It shows in \"Ask your bot\" in the circle."))
        pf.addRow(self.pi_enabled)
        self.pi_own = QCheckBox(tr("Use my own Pi setup: my extensions, skills and MCP servers"))
        self.pi_own.setChecked(pi_agent.own_setup(self.cfg))
        self.pi_own.setToolTip(tr(
            "Pi then brings what you set up for it, so it can reach your mail or calendar.\n"
            "Pi does not ask before it uses a tool. It still cannot change files or run\n"
            "programs on this computer."))
        pf.addRow(self.pi_own)
        self.pi_model = QLineEdit(self.cfg.get("pi_model") or "")
        self.pi_model.setPlaceholderText(tr("empty = Pi's default model"))
        self.pi_model.setToolTip(tr("A model as Pi names it, e.g. anthropic/claude-sonnet-5-5 or local/qwen3.8-27b "
                                    "(pi --list-models)."))
        pf.addRow(tr("Pi model:"), self.pi_model)
        self.pi_thinking = self._thinking_box(
            (("", tr("as set up in Pi")), ("none", tr("off — fastest")), ("low", tr("short")),
             ("medium", tr("normal")), ("high", tr("thorough"))),
            self.cfg.get("pi_thinking", ""),
            tr("How long Pi thinks before it answers, unless you pick it in the circle."))
        pf.addRow(tr("Thinking:"), self.pi_thinking)
        self.pi_install_note = self._note(tr("Not found on this computer. Install it from pi.dev, set up a model "
                                             "once by typing pi in a terminal, then click Look again."))
        pf.addRow(self.pi_install_note)
        self._claude_form, self._pi_form = cf, pf
        v.addWidget(card)

        gf = QFormLayout()
        gf.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._section(gf, tr("What the bot gets"))
        self.bot_context = QCheckBox(tr("Send the window with it (program, title, address, marked text)"))
        self.bot_context.setChecked(bool(self.cfg.get("bot_send_context", True)))
        gf.addRow(self.bot_context)
        self.bot_screenshot = QCheckBox(tr("Also send a picture of the window (the bot needs a model that reads images)"))
        self.bot_screenshot.setToolTip(tr(
            "Taken when the hotkey goes down, sent only with \"Ask your bot\".\n"
            "Whatever the window shows goes to the bot address above.\n"
            "Hermes: set model.supports_vision: true, otherwise every picture is\n"
            "first described in text, which takes many seconds (see README)."))
        self.bot_screenshot.setChecked(bool(self.cfg.get("bot_send_screenshot", False)))
        gf.addRow(self.bot_screenshot)
        v.addLayout(gf)
        for w in (self.bot_context, self.bot_screenshot, self.claude_enabled, self.claude_own, self.pi_enabled,
                  self.pi_own):
            w.setMinimumWidth(0)
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bot_url.textChanged.connect(lambda _=None: self._refresh_bot_pill())
        self._refresh_bot_pill()
        self._agent_here("claude", bool(claude_code.program()))
        self._agent_here("pi", bool(pi_agent.program()))
        v.addStretch()
        return page

    def _agent_card(self, title):
        """A card for one agent: its name, a pill that says what it is now, and a form."""
        card = QFrame()
        card.setObjectName("agentCard")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(26, 20, 26, 22)
        cv.setSpacing(theme.SPACE["s"])
        head = QHBoxLayout()
        head.setSpacing(theme.SPACE["m"])
        name = QLabel(title)
        name.setStyleSheet(theme.heading_css(theme.TYPE["lead"] + 1, 700))
        head.addWidget(name)
        pill = QLabel()
        head.addWidget(pill)
        head.addStretch()
        cv.addLayout(head)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        cv.addLayout(form)
        return card, form, pill

    @staticmethod
    def _set_pill(pill, on, text=None):
        """Green with a dot: there and usable; grey: not (yet)."""
        text = text or (tr("on this computer") if on else tr("not installed"))
        fg, bg = (theme.SIGNAL, theme.SIGNAL_SOFT) if on else (theme.TEXT_FAINT, theme.SURFACE_HIGH)
        pill.setText(f"● {text}")
        pill.setStyleSheet(f"color: {fg}; background: {bg}; border-radius: 9px; padding: 2px 10px 2px 8px; "
                           f"font-size: {theme.TYPE['caption']}px;")

    def _agent_here(self, which, there):
        """Claude Code's or Pi's card for whether it is on this computer: its
        pill, and its switches only when it is (or still switched on, so it
        can be switched off); otherwise how to get it."""
        if which == "claude":
            pill, form, rows, missing = (self.claude_pill, self._claude_form,
                                         (self.claude_enabled, self.claude_own, self.claude_effort),
                                         self.claude_install_row)
        else:
            pill, form, rows, missing = (self.pi_pill, self._pi_form,
                                         (self.pi_enabled, self.pi_own, self.pi_model, self.pi_thinking),
                                         self.pi_install_note)
        self._set_pill(pill, there)
        show = there or rows[0].isChecked()
        if there:
            rows[0].setEnabled(True)
        for w in rows:
            if form.getWidgetPosition(w)[0] >= 0:
                form.setRowVisible(w, show)
        form.setRowVisible(missing, not there)

    def _refresh_bot_pill(self):
        if hasattr(self, "bot_pill"):
            on = bool(self.bot_url.text().strip())
            self._set_pill(self.bot_pill, on, tr("set up") if on else tr("not set up"))

    # ------------------------------------------------------------------ agents found here
    def _build_found_servers(self, f):
        """In the bot's card: other servers that run on this computer (Ollama,
        LM Studio …), one click to use one. The look starts with the page."""
        self.finder_status = self._note(tr("Looking for agents on this computer…"))
        f.addRow(self.finder_status)
        self.finder_box = QVBoxLayout()
        self.finder_box.setContentsMargins(0, 0, 0, 0)
        holder = QWidget()
        holder.setLayout(self.finder_box)
        f.addRow(holder)
        # The look runs in a thread; the dialog picks its result up itself, so
        # a thread that ends after the dialog closed touches nothing.
        self._found = None
        self._found_timer = QTimer(self)
        self._found_timer.setInterval(100)
        self._found_timer.timeout.connect(self._poll_agents)
        QTimer.singleShot(0, self._find_agents)

    def _build_claude_install(self, f):
        """In Claude Code's card: its install command, while it is missing."""
        import agent_finder
        self.claude_install_row = QWidget()
        inst = QVBoxLayout(self.claude_install_row)
        inst.setContentsMargins(0, 0, 0, 0)
        inst.addWidget(self._note(tr(
            "Claude Code is not installed yet. To use it, paste this into {shell}, then type claude there "
            "once to sign in with your Claude account:", shell=agent_finder.claude_install_shell()), muted=False))
        line = QHBoxLayout()
        self.claude_install_cmd = QLineEdit(agent_finder.claude_install_command())
        self.claude_install_cmd.setReadOnly(True)
        line.addWidget(self.claude_install_cmd, 1)
        copy = QPushButton(tr("Copy"))
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(self.claude_install_cmd.text()),
                                      copy.setText(tr("Copied"))))
        line.addWidget(copy)
        inst.addLayout(line)
        self.claude_install_row.hide()
        f.addRow(self.claude_install_row)

    def _find_agents(self):
        import agent_finder
        self.finder_status.setText(tr("Looking for agents on this computer…"))

        box = {}
        self._found = box

        def work():
            try:
                box["found"] = agent_finder.scan()
            except Exception:  # noqa: BLE001 — a failed look finds nothing
                core.log.exception("looking for agents failed")
                box["found"] = {"claude": "", "pi": "", "servers": []}
        threading.Thread(target=work, name="find-agents", daemon=True).start()
        self._found_timer.start()

    def _poll_agents(self):
        if self._found is not None and "found" in self._found:
            self._found_timer.stop()
            self._on_agents_found(self._found.pop("found"))

    def _on_agents_found(self, found):
        while self.finder_box.count():
            item = self.finder_box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        rows = 0
        # Claude Code and Pi say on their own cards whether they are here.
        self._agent_here("claude", bool(found.get("claude")))
        self._agent_here("pi", bool(found.get("pi")))
        hermes = None
        for srv in found.get("servers") or []:
            if srv.get("name") == "Hermes":
                hermes = srv
                rows += 1
                continue
            rows += 1
            if not srv.get("ok"):
                text = tr("{name} runs at {url}, but wants a key: enter it below.", name=srv["name"], url=srv["url"])
            else:
                text = tr("{name} runs at {url}.", name=srv["name"], url=srv["url"])
            in_use = self.bot_url.text().strip().rstrip("/") == srv["url"]
            self.finder_box.addWidget(self._found_row(
                text, "" if in_use else tr("Use it"), lambda s=srv: self._use_server(s)))
        self._show_hermes(found.get("hermes") or "", hermes)
        if found.get("hermes") and not hermes:
            rows += 1
        # Only the other servers are listed here; nothing else found, nothing to say.
        self.finder_status.setText(tr("Also running on this computer:"))
        self.finder_status.setVisible(self.finder_box.count() > 0)

    # ------------------------------------------------------------------ Hermes here
    def _build_hermes_part(self, f):
        """Hermes, like Claude Code and Pi: "Use it" when its API answers, one
        click to switch the API on when only Hermes is there (with the same
        steps by hand next to it), or how to install Hermes."""
        import agent_finder
        self._hermes_server = None
        self._hermes_job = None
        self.hermes_status = self._note(tr("Looking for Hermes…"), muted=False)
        f.addRow(self.hermes_status)
        buttons = QWidget()
        bh = QHBoxLayout(buttons)
        bh.setContentsMargins(0, 0, 0, 0)
        self.hermes_use_btn = QPushButton(tr("Use it"))
        self.hermes_use_btn.clicked.connect(self._use_hermes)
        bh.addWidget(self.hermes_use_btn)
        self.hermes_enable_btn = QPushButton(tr("Switch on for Brepper"))
        self.hermes_enable_btn.setToolTip(tr(
            "Runs Hermes' own commands: keeps its API key or makes one, sets API_SERVER_ENABLED,\n"
            "installs its gateway to start at login and restarts it. Brepper then enters the\n"
            "address and the key below."))
        self.hermes_enable_btn.clicked.connect(self._enable_hermes)
        bh.addWidget(self.hermes_enable_btn)
        bh.addStretch()
        f.addRow(buttons)
        # The same steps by hand.
        self.hermes_manual = QWidget()
        mv = QVBoxLayout(self.hermes_manual)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.addWidget(self._note(tr(
            "Or by hand ({shell}), with a key of your own of 16 characters or more. Then click "
            "Look again: Brepper enters the address {url} and the key by itself.",
            shell=agent_finder.claude_install_shell(), url=agent_finder.HERMES_URL_DEFAULT)))
        line = QHBoxLayout()
        self.hermes_manual_cmds = QPlainTextEdit(
            "hermes config set API_SERVER_ENABLED true\n"
            "hermes config set API_SERVER_KEY " + tr("<your-key>") + "\n"
            "hermes gateway install\n"
            "hermes gateway restart")
        self.hermes_manual_cmds.setReadOnly(True)
        self.hermes_manual_cmds.setFixedHeight(112)
        self.hermes_manual_cmds.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        line.addWidget(self.hermes_manual_cmds, 1)
        copy = QPushButton(tr("Copy"))
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(self.hermes_manual_cmds.toPlainText()),
                                      copy.setText(tr("Copied"))))
        line.addWidget(copy, 0, Qt.AlignmentFlag.AlignTop)
        mv.addLayout(line)
        f.addRow(self.hermes_manual)
        # Hermes missing: how to get it.
        self.hermes_install_row = QWidget()
        iv = QVBoxLayout(self.hermes_install_row)
        iv.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        self.hermes_install_cmd = QLineEdit(agent_finder.hermes_install_command())
        self.hermes_install_cmd.setReadOnly(True)
        line.addWidget(self.hermes_install_cmd, 1)
        copy2 = QPushButton(tr("Copy"))
        copy2.clicked.connect(lambda: (QApplication.clipboard().setText(self.hermes_install_cmd.text()),
                                       copy2.setText(tr("Copied"))))
        line.addWidget(copy2)
        iv.addLayout(line)
        f.addRow(self.hermes_install_row)
        for w in (self.hermes_use_btn, self.hermes_enable_btn, self.hermes_manual, self.hermes_install_row):
            w.hide()
        self._hermes_timer = QTimer(self)
        self._hermes_timer.setInterval(200)
        self._hermes_timer.timeout.connect(self._poll_hermes)

    def _show_hermes(self, program, server):
        """The Hermes part for what the look found: its API answering
        (server), only the program, or nothing."""
        import agent_finder
        if self._hermes_job is not None:        # switching on: its own texts until done
            return
        self._hermes_server = server
        self.hermes_use_btn.hide()
        self.hermes_enable_btn.hide()
        self.hermes_manual.hide()
        self.hermes_install_row.hide()
        if server:
            in_use = self.bot_url.text().strip().rstrip("/") == server["url"]
            if server.get("ok"):
                text = tr("Hermes runs at {url}.", url=server["url"])
            else:
                text = tr("Hermes runs at {url}, but wants a key Brepper cannot read here: enter its "
                          "API_SERVER_KEY below.", url=server["url"])
            if in_use:
                text += " " + tr("\"Ask your bot\" uses it.")
            self.hermes_status.setText(text)
            self.hermes_use_btn.setText(tr("In use") if in_use else tr("Use it"))
            self.hermes_use_btn.setEnabled(not in_use)
            self.hermes_use_btn.show()
        elif program:
            self.hermes_status.setText(tr(
                "Hermes is installed, but its API for other programs is off. Brepper can switch it on: "
                "it sets a key, turns the API on and has Hermes' gateway start at login. A gateway that "
                "already runs (for example for Telegram) restarts once, for a few seconds."))
            self.hermes_enable_btn.setEnabled(True)
            self.hermes_enable_btn.show()
            self.hermes_manual.show()
        else:
            self.hermes_status.setText(tr(
                "Hermes is not installed. To use it, paste this into {shell}, then type hermes setup "
                "there once and click Look again:", shell=agent_finder.claude_install_shell()))
            self.hermes_install_row.show()

    def _use_hermes(self):
        if self._hermes_server:
            self._use_server(self._hermes_server)
            self.hermes_use_btn.setText(tr("In use"))
            self.hermes_use_btn.setEnabled(False)

    HERMES_STEPS = {"key": "Setting the key …", "api": "Switching the API on …",
                    "gateway": "Starting Hermes' gateway …", "wait": "Waiting for Hermes to answer …"}

    def _enable_hermes(self):
        import agent_finder
        job = {"step": "key"}
        self._hermes_job = job
        self.hermes_enable_btn.setEnabled(False)
        self.hermes_status.setText(tr(self.HERMES_STEPS["key"]))

        def work():
            try:
                job["result"] = agent_finder.enable_hermes(progress=lambda step: job.__setitem__("step", step))
            except Exception as e:  # noqa: BLE001 — shown in the dialog
                core.log.warning("switching Hermes' API on failed: %s", e)
                job["error"] = str(e)
        threading.Thread(target=work, name="hermes-api", daemon=True).start()
        self._hermes_timer.start()

    def _poll_hermes(self):
        job = self._hermes_job
        if job is None:
            self._hermes_timer.stop()
            return
        if "result" not in job and "error" not in job:
            self.hermes_status.setText(tr(self.HERMES_STEPS.get(job.get("step"), "Setting the key …")))
            return
        self._hermes_timer.stop()
        self._hermes_job = None
        if "result" in job:
            srv = job["result"]
            self._use_server(srv)
            self._show_hermes("hermes", srv)
            self.hermes_status.setText(tr("Hermes' API is on at {url}, and \"Ask your bot\" uses it.",
                                          url=srv["url"]))
        else:
            self._show_hermes("hermes", None)
            self.hermes_status.setText(tr("That did not work: {why}. You can do the same by hand:",
                                          why=job["error"]))

    def _found_row(self, text, button, action):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self._note(text, muted=False), 1)
        if button:
            b = QPushButton(button)
            b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False: action())        # clicked passes "checked": not for action
            b.clicked.connect(lambda _=False: (b.setText(tr("In use")), b.setEnabled(False)))
            h.addWidget(b)
        return row

    def _use_server(self, srv):
        """A server found here becomes the bot: address, its key (Hermes'
        own), its model when it has just one."""
        self.bot_url.setText(srv["url"])
        if srv.get("key"):
            self.bot_key.setText(srv["key"])
        if srv.get("model") and not self.bot_model.text().strip():
            self.bot_model.setText(srv["model"])

    def _polish_is_bot(self) -> bool:
        """Written text goes to the bot's server (or was linked to it here)."""
        return self._bot_polish_linked or (
            self.pl_enabled.isChecked() and self.pl_backend_box.currentData() == "external"
            and self.pl_ext_url.text().strip().rstrip("/") == self.bot_url.text().strip().rstrip("/"))

    def _sync_bot_polish(self, default=False):
        """Offer the bot's model for written text while there is a bot and
        written text has no model of its own. default (a new bot address
        was entered): tick it, except for Hermes (an agent, slow for this),
        until the user clicked the box."""
        url = self.bot_url.text().strip()
        own = self.pl_enabled.isChecked() and not self._polish_is_bot()
        self.bot_for_polish.setVisible(bool(url) and not own)
        if not url and self._bot_polish_linked:
            self._apply_bot_polish(False)         # the bot is gone, and its written text with it
        if not url or own:
            self._bot_polish_linked = False
            self.bot_for_polish.setChecked(False)
            return
        if self._polish_is_bot():
            if (default and self._is_hermes_url(url) and not self._bot_polish_touched
                    and self._polish_saved[0] == "external" and not self._is_hermes_url(self._polish_saved[1])):
                self._keep_polish_where_it_was()  # Hermes is an agent: written text stays on its model
                return
            self._apply_bot_polish(True)          # model and key in step with the bot
        elif default and not self._bot_polish_touched:
            self._apply_bot_polish(not self._is_hermes_url(url))
        else:
            self.bot_for_polish.setChecked(False)

    def _keep_polish_where_it_was(self):
        """The bot became Hermes while written text followed it: written text
        goes back to the source it was saved with, and no longer follows."""
        backend, url, model, key = self._polish_saved
        self._bot_polish_linked = False
        self._polish_before_bot = None
        self.pl_backend_box.blockSignals(True)
        self.pl_backend_box.setCurrentIndex(max(self.pl_backend_box.findData(backend), 0))
        self.pl_backend_box.blockSignals(False)
        for field, value in ((self.pl_ext_url, url), (self.pl_ext_model, model), (self.pl_ext_key, key)):
            field.blockSignals(True)
            field.setText(value)
            field.blockSignals(False)
        self.bot_for_polish.setChecked(False)
        self._refresh_polish_status()

    def _fill_hermes_key(self):
        """Hermes on this computer entered by hand: its key, from its own .env."""
        import agent_finder
        url = self.bot_url.text().strip().rstrip("/")
        if url and not self.bot_key.text().strip() and url == agent_finder.hermes_url().rstrip("/"):
            key = agent_finder.hermes_key()
            if key:
                self.bot_key.setText(key)

    @staticmethod
    def _is_hermes_url(url) -> bool:
        """Hermes, by its usual port, its name, or the port its own .env sets."""
        import agent_finder
        url = url.strip().rstrip("/")
        return (":8642" in url or "hermes" in url.lower()
                or url == agent_finder.hermes_url().rstrip("/"))

    def _polish_switched(self, on):
        if not on and self._bot_polish_linked:     # switched off on its own page: not back on
            self._bot_polish_linked = False
            self._bot_polish_touched = True
        self._sync_bot_polish()

    def _unlink_bot_polish(self):
        """The user changed written text's model on its own page."""
        if self._bot_polish_linked:
            self._bot_polish_linked = False
            self._bot_polish_touched = True
        self._sync_bot_polish()

    def _bot_polish_clicked(self, on):
        self._bot_polish_touched = True
        self._apply_bot_polish(on)

    def _apply_bot_polish(self, on):
        """Written text through the bot's server (on), or no longer (off)."""
        was = self._polish_is_bot()
        if on and not was:
            # Its own source, back when the box is unticked again: otherwise
            # Save sees a "new" source (the bot's) and switches it on again.
            self._polish_before_bot = (self.pl_backend_box.currentData(), self.pl_ext_url.text(),
                                       self.pl_ext_model.text(), self.pl_ext_key.text())
        elif not on and was and self._polish_before_bot is not None:
            backend, url, model, key = self._polish_before_bot
            self._polish_before_bot = None
            self.pl_backend_box.blockSignals(True)
            self.pl_backend_box.setCurrentIndex(max(self.pl_backend_box.findData(backend), 0))
            self.pl_backend_box.blockSignals(False)
            for field, value in ((self.pl_ext_url, url), (self.pl_ext_model, model), (self.pl_ext_key, key)):
                field.blockSignals(True)
                field.setText(value)
                field.blockSignals(False)
        self._bot_polish_linked = on
        self.bot_for_polish.setChecked(on)
        if on:
            self.pl_backend_box.blockSignals(True)
            self.pl_backend_box.setCurrentIndex(self.pl_backend_box.findData("external"))
            self.pl_backend_box.blockSignals(False)
            for field, value in ((self.pl_ext_url, self.bot_url.text().strip()),
                                 (self.pl_ext_model, self.bot_model.text().strip()),
                                 (self.pl_ext_key, self.bot_key.text().strip())):
                if field.text() != value:
                    field.blockSignals(True)
                    field.setText(value)
                    field.blockSignals(False)
        if on or was:
            self.pl_enabled.blockSignals(True)     # no "download a model?" question: the source is known
            self.pl_enabled.setChecked(on)
            self.pl_enabled.blockSignals(False)
        self._refresh_polish_status()

    @staticmethod
    def _thinking_box(choices, current, tip):
        box = QComboBox()
        for level, label in choices:
            box.addItem(label, level)
        box.setCurrentIndex(max(box.findData(current), 0))
        box.setToolTip(tip)
        return box

    # ------------------------------------------------------------------ one entry of the circle
    _BUILTIN_INFO = {
        pie.CLEAN_ID: "Tidies what you said into written text (punctuation, no filler words), with the "
                      "written-text model.",
        pie.ASK_ID: "Asks your agent: what you say, with the windows you double-click. The answer shows in a "
                    "window at the pointer. Set up agents on the Bot page.",
        pie.ASK_NOPIC_ID: "Asks your agent without a picture of the window: for \"put this on my list\" and "
                          "the like.",
        pie.SPOT_ID: "Brepper Trail: the page in front and what you say about it open in the Spot window, "
                     "ready to post into a Trail. Click it while speaking and the window shows your words at "
                     "once. Sign in under General > Trail.",
        pie.VERBATIM_ID: "Types what you said as spoken, on one line, without a model. For when the centre "
                         "gives written text (Centre, above).",
        pie.RECALL_ID: "Finds again what you read on the web: ask \"Where did I read that about …?\" and the page "
                       "opens at the passage. Switch it on under Recall & Do it.",
        pie.PC_ID: "Does what you say on this computer: \"Open the calculator\", \"louder\", \"search YouTube for "
                   "…\". It asks before it sends or deletes. Press Esc, and it stops. Switch it "
                   "on under Recall & Do it.",
    }

    _OWN_PLACEHOLDER = ("What should happen to your words? E.g. \"Rewrite this as a formal letter.\" or "
                        "\"Put this on my to-do list.\"")
    _WEBHOOK_PLACEHOLDER = "Optional: goes to the webhook as \"instructions\", for a flow that reads it."
    _BUILTIN_PLACEHOLDER = {
        pie.CLEAN_ID: "Nothing extra: punctuation, no filler words, in your style. Add your own, e.g. \"Always "
                      "use the informal du.\" or \"No dashes.\"",
        "ask": "Goes to your agent before what you say, e.g. \"Answer in two sentences.\"",
    }

    def _show_entry(self, entry_id):
        """The entry clicked on the circle editor: what it does; for a mode
        its name, instructions, where its words go and what comes back."""
        self._entry = entry_id
        self.entry_box.show()
        self._refresh_place_note()
        mode = self._mode_of(entry_id)
        widgets = (self.entry_name, self.entry_instr, self.entry_target, self.entry_output, self.entry_delete,
                   self.entry_url_row, self.entry_url_note, self.entry_style, self.entry_signature)
        self.entry_delete.setText(tr("Remove this tile") if pie.is_tile(entry_id) else tr("Remove this entry"))
        if pie.is_tile(entry_id):
            name = entry_id[len(pie.TILE_PREFIX):]
            self.entry_title.setText(name)
            self.entry_info.setText(tr(
                "A tile: a circle of its own with up to eight entries. While dictating, rest on it or click it "
                "and its circle opens around the pointer; out of that circle, the circle comes back. Drag entries "
                "onto its places above."))
            self.entry_info.show()
            for w in widgets:
                self._show(w, w in (self.entry_name, self.entry_delete))
            self.entry_name.blockSignals(True)
            self.entry_name.setText(name)
            self.entry_name.blockSignals(False)
            return
        if mode is None:
            # A built-in entry: what it does, and its instructions, which are
            # the user's to change like those of an own entry.
            name = next((e["name"] for e in pie.catalog({**self.pl_ring.cfg}, self._modes) if e["id"] == entry_id), "")
            self.entry_title.setText(name)
            if entry_id.startswith("builtin:lang:"):
                info = tr("Translates what you said into {language}, with the written-text model.", language=name)
            else:
                info = tr(self._BUILTIN_INFO.get(entry_id, "")) if self._BUILTIN_INFO.get(entry_id) else ""
            self.entry_info.setText(info)
            self.entry_info.show()
            for w in widgets:
                self._show(w, False)
            if entry_id in (pie.SPOT_ID, pie.VERBATIM_ID, *pie.ASSIST_IDS):
                return                           # nothing to instruct
            self.entry_instr.blockSignals(True)
            self.entry_instr.setPlainText(self._builtin_instr.get(entry_id) or self._builtin_shown(entry_id))
            self.entry_instr.setPlaceholderText(tr(self._BUILTIN_PLACEHOLDER.get(
                "ask" if entry_id in pie.ASK_IDS else entry_id, self._OWN_PLACEHOLDER)))
            self.entry_instr.blockSignals(False)
            self._show(self.entry_instr, True)
            if entry_id == pie.CLEAN_ID:
                self.entry_style.blockSignals(True)
                self.entry_style.setPlainText(self._builtin_styles.get(entry_id, ""))
                self.entry_style.blockSignals(False)
                self._show(self.entry_style, True)
            return
        self.entry_instr.setPlaceholderText(tr(self._OWN_PLACEHOLDER))
        self.entry_info.hide()
        for w in widgets:
            self._show(w, True)
        self.entry_title.setText(mode["name"])
        defaults = {m["instructions"] for m in pie.DEFAULT_MODES}
        fields = (self.entry_name, self.entry_instr, self.entry_target, self.entry_output, self.entry_url,
                  self.entry_style, self.entry_signature)
        for w in fields:
            w.blockSignals(True)
        self.entry_name.setText(mode["name"])
        self.entry_style.setPlainText(mode.get("style") or "")
        self.entry_signature.setPlainText(mode.get("signature") or "")
        instr = mode.get("instructions", "")
        self.entry_instr.setPlainText(tr(instr) if instr in defaults else instr)
        self._fill_targets(mode.get("target") or "")
        self.entry_output.setCurrentIndex(max(self.entry_output.findData(mode.get("output") or pie.OUT_WINDOW), 0))
        self.entry_url.setText(mode.get("webhook") or "")
        for w in fields:
            w.blockSignals(False)
        self._show_target_rows(mode)

    def _show_target_rows(self, mode):
        """What comes back, for a mode sent anywhere; the address, for a webhook."""
        hook = mode.get("target") == "webhook"
        self.entry_instr.setPlaceholderText(tr(self._WEBHOOK_PLACEHOLDER if hook else self._OWN_PLACEHOLDER))
        self._show(self.entry_output, bool(mode.get("target")))
        self._show(self.entry_style, not mode.get("target"))         # only the written-text model reads them
        self._show(self.entry_signature, not mode.get("target"))
        self._show(self.entry_url_row, hook)
        self._show(self.entry_url_note, hook)
        if hook and not self._webhook_timer.isActive():
            self._webhook_status(mode)

    def _refresh_place_note(self):
        if hasattr(self, "entry_place_note"):
            self._show(self.entry_place_note, bool(self._entry) and not self.pl_ring.placed(self._entry))

    def _fill_targets(self, current):
        """Where a mode's words can go: the written-text model, each agent,
        or picked on the circle. An agent not set up yet says so."""
        names = {b.split(":", 1)[1] for b, _, _ in pie.agents({**self.pl_ring.cfg, **self._bot_cfg()})}
        self.entry_target.clear()
        self.entry_target.addItem(tr("Written-text model"), "")
        for key, label in (("bot", tr("Your bot (Hermes, Ollama …)")), ("claude", "Claude Code"), ("pi", "Pi")):
            self.entry_target.addItem(label if key in names else tr("{agent} (not set up)", agent=label), key)
        self.entry_target.addItem(tr("Choose on the circle, like \"Ask your bot\""), "choose")
        self.entry_target.addItem(tr("Webhook (Home Assistant, n8n, Node-RED …)"), "webhook")
        self.entry_target.setCurrentIndex(max(self.entry_target.findData(current), 0))

    def _mode_of(self, entry_id):
        if not entry_id.startswith("mode:"):
            return None
        return next((m for m in self._modes if pie.mode_id(m["name"]) == entry_id), None)

    def _builtin_shown(self, entry_id) -> str:
        """A built-in entry's default instructions as the editor shows them:
        a translation's in the interface language."""
        default = pie.builtin_default(entry_id)
        if entry_id.startswith("builtin:lang:"):
            english = dict(pie.LANGUAGES).get(entry_id.rsplit(":", 1)[1], "")
            return tr("Translate the text into natural {language}.", language=tr(english))
        return default

    def _entry_edited(self):
        mode = self._mode_of(self._entry)
        if mode is None:
            if self._entry and not self._entry.startswith("mode:"):
                # A built-in entry: its default (as shown or as sent) is no instruction of the user's.
                text = self.entry_instr.toPlainText().strip()
                if text in ("", self._builtin_shown(self._entry), pie.builtin_default(self._entry)):
                    self._builtin_instr.pop(self._entry, None)
                else:
                    self._builtin_instr[self._entry] = text
                if self._entry == pie.CLEAN_ID:
                    style = self.entry_style.toPlainText().strip()
                    if style:
                        self._builtin_styles[self._entry] = style
                    else:
                        self._builtin_styles.pop(self._entry, None)
            return
        back = {tr(m["instructions"]): m["instructions"] for m in pie.DEFAULT_MODES}
        text = self.entry_instr.toPlainText().strip()
        mode["instructions"] = back.get(text, text)
        was = mode.get("target") or ""
        mode["target"] = self.entry_target.currentData() or ""
        if mode["target"] == "webhook" and was != "webhook" and self.entry_output.currentData() == pie.OUT_WINDOW:
            # Most webhooks do something and send nothing back (Home Assistant never does).
            self.entry_output.blockSignals(True)
            self.entry_output.setCurrentIndex(max(self.entry_output.findData(pie.OUT_QUIET), 0))
            self.entry_output.blockSignals(False)
        mode["output"] = self.entry_output.currentData() or pie.OUT_WINDOW
        for key, field in (("style", self.entry_style), ("signature", self.entry_signature)):
            text = field.toPlainText().strip()
            if text:
                mode[key] = text
            else:
                mode.pop(key, None)
        if mode["target"] == "webhook":
            mode["webhook"] = self.entry_url.text().strip()
        else:
            mode.pop("webhook", None)
        if not mode["target"]:
            mode.pop("target", None)
            mode.pop("output", None)
        self._show_target_rows(mode)
        self.pl_ring.set_modes(list(self._modes))

    def _webhook_status(self, mode, text=None):
        """The line under the address: what to do, or what the test brought."""
        import webhook
        url = (mode.get("webhook") or "").strip()
        if text is None:
            text = (tr("Paste the webhook's address. Until it has one, the entry stays off the circle.") if not url
                    else tr("The address must start with http:// or https://.") if not webhook.valid_url(url)
                    else tr("Your words go there as JSON, with the window you said them in: text, entry, "
                            "instructions, app, title, url, selection, session_id. Home Assistant sends nothing "
                            "back: choose \"No answer\". The full guide has examples for Home Assistant and n8n."))
        self.entry_url_note.setText(text)
        self.entry_try_btn.setEnabled(webhook.valid_url(url) and not self._webhook_timer.isActive())

    def _try_webhook(self):
        """"Try it": a test to the address, in a thread; the answer under it."""
        import webhook
        mode = self._mode_of(self._entry)
        url = self.entry_url.text().strip()
        if mode is None or not webhook.valid_url(url):
            return
        box = {"entry": self._entry}
        self._webhook_try = box
        body = webhook.payload(tr("Test from Brepper"), mode["name"], mode.get("instructions", ""), None,
                               conversations.new_id())

        def work():
            try:
                box["reply"] = webhook.send(url, body, timeout=(5, 20))
            except Exception as e:  # noqa: BLE001 — the sentence is shown, nothing else happens
                box["error"] = str(e)
        threading.Thread(target=work, name="webhook-try", daemon=True).start()
        self._webhook_timer.start()
        self.entry_try_btn.setEnabled(False)
        self.entry_url_note.setText(tr("Sending …"))

    def _poll_webhook_try(self):
        box = self._webhook_try
        if box is None or not ("reply" in box or "error" in box):
            return
        self._webhook_timer.stop()
        self._webhook_try = None
        mode = self._mode_of(self._entry)
        if mode is None or box["entry"] != self._entry:
            return                                # another entry is shown by now
        if "error" in box:
            text = tr("Did not arrive: {err}", err=box["error"])
        elif box["reply"]:
            text = tr("Arrived. It sent back: {reply}", reply=box["reply"][:300])
        else:
            text = tr("Arrived. It sent no text back (Home Assistant never does: look at the automation's trace "
                      "there).")
        self._webhook_status(mode, text)

    def _unique_name(self, name, mode=None):
        taken = {m["name"] for m in self._modes if m is not mode}
        base, n = name, 2
        while name in taken:
            name, n = f"{base} {n}", n + 1
        return name

    def _entry_renamed(self):
        if pie.is_tile(self._entry):
            self._tile_renamed()
            return
        mode = self._mode_of(self._entry)
        name = self.entry_name.text().strip()
        if mode is None or not name or name == mode["name"]:
            if mode is not None:
                self.entry_name.setText(mode["name"])
            return
        old_id, name = self._entry, self._unique_name(name, mode)
        mode["name"] = name
        self.entry_name.setText(name)
        self._entry = pie.mode_id(name)
        self.pl_ring.rename(old_id, self._entry)
        self.pl_ring.set_modes(list(self._modes))
        self.entry_title.setText(name)

    def _new_mode(self):
        name = self._unique_name(tr("My entry"))
        self._modes.append({"name": name, "instructions": ""})
        self.pl_ring.set_modes(list(self._modes))
        self.pl_ring.place(pie.mode_id(name))
        self._show_entry(pie.mode_id(name))
        self.pl_ring.selected = self._entry
        self.pl_ring.update()
        self.entry_name.setFocus()
        self.entry_name.selectAll()

    def _delete_mode(self):
        if pie.is_tile(self._entry):
            self.pl_ring.remove_tile(self._entry[len(pie.TILE_PREFIX):])
            self._entry = ""
            self.entry_box.hide()
            return
        mode = self._mode_of(self._entry)
        if mode is None:
            return
        self._modes.remove(mode)
        self.pl_ring.rename(self._entry, "")
        self.pl_ring.set_modes(list(self._modes))
        self._entry = ""
        self.entry_box.hide()

    def _unique_tile_name(self, name, old=None):
        taken = {t["name"] for t in self.pl_ring.tiles if t["name"] != old}
        base, n = name, 2
        while name in taken:
            name, n = f"{base} {n}", n + 1
        return name

    def _new_tile(self):
        """A new tile on the first empty place; its circle shows, ready to be filled."""
        name = self._unique_tile_name(tr("Tile"))
        entry_id = self.pl_ring.add_tile(name)
        self.pl_ring.selected = entry_id
        self.pl_ring.show_tile(name)
        self._show_entry(entry_id)
        self.entry_name.setFocus()
        self.entry_name.selectAll()

    def _add_skills(self):
        """Skills of an agent as entries: onto the empty places of the tile
        shown, or into a new tile named after the agent."""
        import skills
        import skills_dialog
        tile = self.pl_ring.open_tile
        free = self.pl_ring.slots.count("") if tile else 8
        dlg = skills_dialog.SkillsDialog(self.cfg, free, tile or "", self)
        dlg.start(dict(self.cfg, **self.values()))
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            return
        target, label, chosen, output = dlg.chosen
        tile = self._place_new([skills.entry_for(target, s, s["name"], output) for s in chosen], label)
        core.log.info("%d skills of %s added to tile %s", len(chosen), label, tile)

    def _add_webhooks(self):
        """Webhooks pasted or dropped in as entries: onto the empty places of
        the tile shown, or into a new tile named after their server."""
        import webhook_dialog
        import webhook_import
        tile = self.pl_ring.open_tile
        free = self.pl_ring.slots.count("") if tile else 8
        existing = {m["webhook"]: m.get("name", "") for m in self._modes if m.get("webhook")}
        dlg = webhook_dialog.WebhooksDialog(dict(self.cfg, **self.values()), existing, free, tile or "", self)
        dlg.start()
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            return
        kinds = {w["kind"] for w in dlg.chosen}
        label = webhook_import.LABELS.get(next(iter(kinds)), "") if len(kinds) == 1 else ""
        tile = self._place_new([{"name": w["name"], "instructions": "", "target": "webhook", "output": w["output"],
                                 "webhook": w["url"]} for w in dlg.chosen], label or tr("Webhooks"))
        core.log.info("%d webhooks added to tile %s", len(dlg.chosen), tile)

    def _place_new(self, entries, label) -> str:
        """New own entries onto the empty places of the tile shown, or into a
        new tile named label (up to eight; the rest wait below the circle).
        Each gets a name no other entry has. The tile's name comes back."""
        tile = self.pl_ring.open_tile
        if not tile:
            tile = self._unique_tile_name(label)
            self.pl_ring.add_tile(tile)
            self.pl_ring.show_tile(tile)
            if len(entries) > 6:
                self.pl_ring.set_count(8)
        for e in entries:
            e["name"] = self._unique_name(e["name"])
            self._modes.append(e)
            self.pl_ring.set_modes(list(self._modes))
            self.pl_ring.place(pie.mode_id(e["name"]))
        self._on_ring_view()
        self._show_entry(pie.tile_id(tile))
        self.pl_ring.selected = pie.tile_id(tile)
        self.pl_ring.update()
        return tile

    def _tile_renamed(self):
        old = self._entry[len(pie.TILE_PREFIX):]
        name = self.entry_name.text().strip()
        if not name or name == old:
            self.entry_name.setText(old)
            return
        name = self._unique_tile_name(name, old)
        self.pl_ring.rename_tile(old, name)
        self._entry = pie.tile_id(name)
        self.entry_name.setText(name)
        self.entry_title.setText(name)

    def _on_ring_view(self):
        """The editor shows a tile's circle or the circle: the way back, and its number of places."""
        name = self.pl_ring.open_tile
        self.tile_bar.setVisible(bool(name))
        self.tile_crumb.setText(f"{tr('Circle')} › {name}" if name else "")
        self.pie_count_box.blockSignals(True)
        self.pie_count_box.setCurrentIndex(max(self.pie_count_box.findData(self.pl_ring.shown_count()), 0))
        self.pie_count_box.blockSignals(False)

    def _refresh_ask_wait(self):
        if hasattr(self, "ask_wait_row"):
            self.ask_wait_row.setVisible(self.pl_ring.waiting_ask())

    # ------------------------------------------------------------------ Recall and "Do it"
    def _build_assist_page(self):
        page = assist_ui.AssistPage(self.cfg, getattr(self.parent(), "assist", None), None, self._note, self._section)
        page.placed = self.pl_ring.placed
        page.switched.connect(self._on_assist_switched)
        page.wants_place.connect(self._choose_assist_place)
        page.live = live_ui.LiveSettings(page.form, self.cfg, self._note, self._section, getattr(self.parent(), "live", None), page,
                                         before=page.extension_title)
        page.live.switched.connect(self._on_assist_switched)
        self.pl_ring.changed.connect(page.refresh)
        self.assist_page = page
        return page

    def _on_assist_switched(self, values):
        """One of the two switched on or off, or paused: at once, also in the
        circle's editor, where its entry stops waiting."""
        self.pl_ring.cfg = {**self.pl_ring.cfg, **values}
        self.pl_ring.set_modes(list(self._modes))
        self.assist_switched.emit(dict(values))

    def _choose_assist_place(self, entry_id):
        dlg = SpotPlaceDialog(self.pl_ring.circle_places(), False, self,
                              name=pie.assist_entry(self.cfg, entry_id)["name"])
        dlg.accepted.connect(lambda: self.pl_ring.put(entry_id, dlg.place()))
        dlg.open()

    def _on_tab(self, index):
        """Back on the circle: it shows the agents as the Bot page has them now."""
        if index == self.TAB_CIRCLE and hasattr(self, "bot_url"):
            self.pl_ring.cfg = {**self.pl_ring.cfg, **self._bot_cfg()}
            self.pl_ring.set_modes(list(self._modes))

    def _bot_cfg(self):
        return {"bot_url": self.bot_url.text().strip(), "bot_key": self.bot_key.text().strip(),
                "bot_model": self.bot_model.text().strip(), "bot_send_context": self.bot_context.isChecked(),
                "bot_send_screenshot": self.bot_screenshot.isChecked(),
                "bot_reasoning": self.bot_reasoning.currentData(),
                "claude_code_enabled": self.claude_enabled.isChecked(),
                "claude_code_own_setup": self.claude_own.isChecked(),
                "pi_enabled": self.pi_enabled.isChecked(), "pi_own_setup": self.pi_own.isChecked(),
                "pi_model": self.pi_model.text().strip(),
                "claude_code_effort": self.claude_effort.currentData(),
                "pi_thinking": self.pi_thinking.currentData(),
                **({"claude_code_allowed_tools": []} if self._claude_forget else {})}

    def _forget_claude_tools(self):
        self._claude_forget = True
        self.claude_forget_btn.setEnabled(False)
        self.claude_forget_btn.setText(tr("Forgotten when you save"))

    def on_test_bot(self):
        self.bot_test_btn.setEnabled(False)
        self.bot_test_btn.setText(tr("Testing..."))
        QApplication.processEvents()
        self._fill_hermes_key()
        c = self._bot_cfg()
        ok, msg = bot.test_connection(c["bot_url"], c["bot_key"], c["bot_model"])
        if not ok and c["bot_model"]:
            # A model name from another server: one this server offers only one model, it is that one.
            import agent_finder
            status, models = agent_finder.probe(c["bot_url"], c["bot_key"], timeout=3.0)
            if status == "ok" and len(models) == 1 and c["bot_model"] not in models:
                self.bot_model.setText(models[0])
                c = self._bot_cfg()
                ok, msg = bot.test_connection(c["bot_url"], c["bot_key"], c["bot_model"])
        self.bot_test_btn.setEnabled(True)
        self.bot_test_btn.setText(tr("Test connection"))
        if ok:
            # Like the written-text source: a working bot is saved at once.
            self.bot_ready.emit(c)
            self._set_pill(self.bot_pill, True, tr("connected"))
            msg += "\n\n" + tr("Saved.")
        (theme.inform if ok else theme.warn)(self, core.APP_NAME, msg)

    # ------------------------------------------------------------------ Circle
    def _build_circle_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        self.circle_intro = self._note(tr(
            "Hold the hotkey and move the mouse towards a place of the circle (or tap an arrow key); "
            "let go to write there. Without a move the dictation goes to the centre."))
        v.addWidget(self.circle_intro)
        self.circle_off_note = self._note(tr(
            "The modes need a language model: set one up under \"Written text\". Until then "
            "the circle shows only \"Ask your bot\", if a bot is set up."), muted=False)
        self.circle_off_note.setStyleSheet(f"color: {theme.WARN};")
        v.addWidget(self.circle_off_note)
        count_row = QHBoxLayout()
        count_row.addWidget(QLabel(tr("Places:").rstrip(":")))
        self.pie_count_box = QComboBox()
        for n in pie.COUNTS:
            self.pie_count_box.addItem(tr("{n} places", n=n), n)
        self.pie_count_box.setCurrentIndex(max(self.pie_count_box.findData(pie.place_count(self.cfg)), 0))
        count_row.addWidget(self.pie_count_box)
        count_row.addSpacing(24)
        # The centre: as spoken, or written text for those who want that most
        # of the time (then "Verbatim" is an entry to put on a place).
        count_row.addWidget(QLabel(tr("Centre:").rstrip(":")))
        self.pie_centre_box = QComboBox()
        self.pie_centre_box.addItem(tr("Verbatim"), pie.CENTRE_VERBATIM)
        self.pie_centre_box.addItem(tr("Written text"), pie.CENTRE_CLEAN)
        self.pie_centre_box.setCurrentIndex(max(self.pie_centre_box.findData(self.cfg.get("pie_centre")), 0))
        self.pie_centre_box.setToolTip(tr(
            "What letting go without a move gives. With written text there, put \"Verbatim\" "
            "on a place of the circle to keep it one move away."))
        count_row.addWidget(self.pie_centre_box)
        count_row.addStretch(1)
        v.addLayout(count_row)
        # Against a slip at the last moment: a place passed over when letting go does not count.
        self.pie_confirm_box = QCheckBox(tr("A place counts only after a short rest on it (it fills, a quarter second)"))
        self.pie_confirm_box.setChecked(bool(self.cfg.get("pie_confirm")))
        v.addWidget(self.pie_confirm_box)
        # The text heard so far, in place of the circle while the mouse rests (pie.LiveCard).
        self.live_card_box = QCheckBox(tr("While you speak: when the mouse rests, the text so far in place of the circle"))
        self.live_card_box.setToolTip(tr("With speech recognition on this computer. "
                                         "Leave the box with the mouse and the circle is back."))
        self.live_card_box.setChecked(bool(self.cfg.get("live_card", True)))
        v.addWidget(self.live_card_box)
        # A tile's circle shown in the editor: the way back to the circle.
        self.tile_bar = QWidget()
        tile_row = QHBoxLayout(self.tile_bar)
        tile_row.setContentsMargins(0, 0, 0, 0)
        self.tile_crumb = QLabel()
        tile_row.addWidget(self.tile_crumb, 1)
        self.tile_back = QPushButton(tr("Back to the circle"))
        tile_row.addWidget(self.tile_back)
        self.tile_bar.hide()
        v.addWidget(self.tile_bar)
        self.pl_ring = pie.RingEditor(self.cfg)
        self.tile_back.clicked.connect(lambda: self.pl_ring.show_tile(None))
        self.pl_ring.view_changed.connect(self._on_ring_view)
        self.pie_count_box.currentIndexChanged.connect(
            lambda _: self.pl_ring.set_count(self.pie_count_box.currentData()))
        self.pie_centre_box.currentIndexChanged.connect(self._on_centre_changed)
        self.pie_centre_box.currentIndexChanged.connect(
            lambda _: self.pl_ring.swap_centre(self.pie_centre_box.currentData() == pie.CENTRE_CLEAN))
        v.addWidget(self.pl_ring)
        # "Ask your bot" placed, but no agent yet: say so, one click to the Bot page.
        self.ask_wait_row = QWidget()
        wait = QHBoxLayout(self.ask_wait_row)
        wait.setContentsMargins(0, 0, 0, 0)
        self.ask_wait_note = self._note(tr("\"Ask your bot\" shows in the circle once an agent is set up: "
                                           "Hermes, Claude Code, Pi or any OpenAI-compatible server."), muted=False)
        self.ask_wait_note.setStyleSheet(f"color: {theme.WARN};")
        wait.addWidget(self.ask_wait_note, 1)
        ask_setup = QPushButton(tr("Set up an agent"))
        ask_setup.clicked.connect(lambda: self.tabs.setCurrentIndex(self.TAB_BOT))
        wait.addWidget(ask_setup, 0, Qt.AlignmentFlag.AlignTop)
        v.addWidget(self.ask_wait_row)
        self.pl_ring.changed.connect(self._refresh_ask_wait)
        # Under the circle: how it works, and Reset.
        under = QWidget()
        ul = QVBoxLayout(under)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(theme.SPACE["s"])
        for text in (tr("Drag an entry onto a place of the circle. Drag it off the circle to empty the place."),
                     tr("Click an entry to see what it does.")):
            note = self._note(text)
            note.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: {theme.TYPE['body']}px;")
            ul.addWidget(note)
        ring_reset = QPushButton(tr("Reset the circle"))
        ring_reset.clicked.connect(self.pl_ring.reset)
        ul.addSpacing(theme.SPACE["xs"])
        ul.addWidget(ring_reset, 0, Qt.AlignmentFlag.AlignLeft)
        self.pl_ring.set_under_ring(under)

        # The entry clicked: what it does, and for a mode its name, its
        # instructions, where its words go and what comes back.
        self._modes = [dict(m) for m in pie.modes_for(self.cfg)]
        # The user's own instructions for the built-in entries, by id.
        self._builtin_instr = {k: v for k, v in (self.cfg.get("pie_instructions") or {}).items()
                               if isinstance(k, str) and isinstance(v, str)}
        # "Written text"'s style sample (the modes keep theirs in the mode).
        self._builtin_styles = {k: v for k, v in (self.cfg.get("pie_styles") or {}).items()
                                if isinstance(k, str) and isinstance(v, str)}
        self._entry = ""                        # id of the entry shown
        # The buttons that add entries head their groups next to the circle:
        # square, so they do not look like the entries (round).
        self.add_own_btn = QPushButton(tr("+ Own entry"))
        self.add_own_btn.setToolTip(tr("Click an entry to see what it does. Your own entries can go "
                                       "to the written-text model, to one of your agents or to a webhook."))
        self.add_own_btn.clicked.connect(self._new_mode)
        self.add_tile_btn = QPushButton(tr("+ Tile"))
        self.add_tile_btn.setToolTip(tr("A place that opens a circle of its own, with up to eight entries."))
        self.add_tile_btn.clicked.connect(self._new_tile)
        self.add_skills_btn = QPushButton(tr("+ Skills …"))
        self.add_skills_btn.setToolTip(tr("Entries from the skills of your agents (Claude Code, Hermes, Pi)."))
        self.add_skills_btn.clicked.connect(self._add_skills)
        self.add_webhooks_btn = QPushButton(tr("+ Webhooks …"))
        self.add_webhooks_btn.setToolTip(tr("Entries from your webhooks: paste their addresses or drop a workflow "
                                            "(Home Assistant, n8n, Node-RED …)."))
        self.add_webhooks_btn.clicked.connect(self._add_webhooks)
        plus = _plus_icon()
        for b in (self.add_own_btn, self.add_tile_btn, self.add_skills_btn, self.add_webhooks_btn):
            b.setObjectName("addEntry")
            b.setText(b.text().removeprefix("+").strip())
            b.setIcon(plus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pl_ring.set_group_heads(
            {"own": self.add_own_btn, "tile": self.add_tile_btn, "skill": self.add_skills_btn,
             "webhook": self.add_webhooks_btn},
            {"tile": tr("a place that opens a circle of its own"), "skill": tr("from Claude Code, Hermes, Pi"),
             "webhook": tr("Home Assistant, n8n, Node-RED")})
        # The entry clicked, on a card of its own below the circle.
        self.entry_box = QWidget()
        self.entry_box.setObjectName("entryCard")
        self.entry_box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.entry_form = ef = QFormLayout(self.entry_box)
        ef.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        ef.setContentsMargins(28, 24, 28, 24)
        self.entry_title = self._section(ef, "")
        self.entry_title.setProperty("first", True)
        self.entry_place_note = self._note(tr("Not on the circle yet: drag it onto a place above, or choose "
                                              "more places."), muted=False)
        self.entry_place_note.setStyleSheet(f"color: {theme.WARN};")
        ef.addRow(self.entry_place_note)
        self.entry_info = self._note("", muted=False)
        ef.addRow(self.entry_info)
        self.entry_name = QLineEdit()
        self.entry_name.editingFinished.connect(self._entry_renamed)
        ef.addRow(tr("Name:"), self.entry_name)
        self.entry_instr = QPlainTextEdit()
        self.entry_instr.setFixedHeight(110)
        self.entry_instr.setPlaceholderText(tr(self._OWN_PLACEHOLDER))
        self.entry_instr.textChanged.connect(self._entry_edited)
        ef.addRow(tr("Instructions:"), self.entry_instr)
        self.entry_target = QComboBox()
        self.entry_target.currentIndexChanged.connect(lambda _: self._entry_edited())
        ef.addRow(tr("Goes to:"), self.entry_target)
        # For the written-text model: a sample of how you write, and what ends the text word for word.
        self.entry_style = QPlainTextEdit()
        self.entry_style.setFixedHeight(84)
        self.entry_style.setPlaceholderText(tr("Your own messages, posts or mails. The model matches this voice."))
        self.entry_style.textChanged.connect(self._entry_edited)
        ef.addRow(self._label_with_note(tr("Your style"), tr("optional: one or two texts of your own")),
                  self.entry_style)
        self.entry_signature = QPlainTextEdit()
        self.entry_signature.setFixedHeight(64)
        self.entry_signature.setPlaceholderText(tr("Best regards\nYour name"))
        self.entry_signature.textChanged.connect(self._entry_edited)
        ef.addRow(self._label_with_note(tr("Signature"), tr("added word for word at the end")),
                  self.entry_signature)
        self.entry_url_row = QWidget()
        url_line = QHBoxLayout(self.entry_url_row)
        url_line.setContentsMargins(0, 0, 0, 0)
        self.entry_url = QLineEdit()
        self.entry_url.setPlaceholderText("http://homeassistant.local:8123/api/webhook/brepper-…")
        self.entry_url.textChanged.connect(lambda _: self._entry_edited())
        url_line.addWidget(self.entry_url, 1)
        self.entry_try_btn = QPushButton(tr("Try it"))
        self.entry_try_btn.setToolTip(tr("Sends \"{words}\" to this address and shows what came back.",
                                         words=tr("Test from Brepper")))
        self.entry_try_btn.clicked.connect(self._try_webhook)
        url_line.addWidget(self.entry_try_btn)
        ef.addRow(tr("Address:"), self.entry_url_row)
        self.entry_url_note = self._note("")         # _webhook_status
        ef.addRow(self.entry_url_note)
        self._webhook_try = None
        self._webhook_timer = QTimer(self)
        self._webhook_timer.setInterval(100)
        self._webhook_timer.timeout.connect(self._poll_webhook_try)
        self.entry_output = QComboBox()
        self.entry_output.addItem(tr("Answer window (Insert, follow-ups)"), pie.OUT_WINDOW)
        self.entry_output.addItem(tr("Typed straight in where the cursor is"), pie.OUT_TYPE)
        self.entry_output.addItem(tr("No answer: done in the background, a short message"), pie.OUT_QUIET)
        self.entry_output.currentIndexChanged.connect(lambda _: self._entry_edited())
        ef.addRow(tr("Answer:"), self.entry_output)
        self.entry_delete = QPushButton(tr("Remove this entry"))
        self.entry_delete.clicked.connect(self._delete_mode)
        ef.addRow("", self.entry_delete)
        self.entry_box.hide()
        v.addSpacing(theme.SPACE["l"])
        v.addWidget(self.entry_box)
        self.pl_ring.picked.connect(self._show_entry)
        self.pl_ring.changed.connect(self._refresh_place_note)
        self.pl_ring.changed.connect(self._refresh_spot_offer)
        v.addStretch()
        return page

    # ------------------------------------------------------------------ Written text
    def _on_centre_changed(self, *_):
        """The circle editor's centre says what the centre will do, as set
        here (written text only with written text on)."""
        on = self.pl_enabled.isChecked() if hasattr(self, "pl_enabled") else self.cfg.get("polish_enabled")
        self.pl_ring.centre_name = pie.centre_label({"pie_centre": self.pie_centre_box.currentData(),
                                                     "polish_enabled": on})
        self.pl_ring.update()

    def _build_polish_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        f = QFormLayout()
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        cfg = self.cfg

        self.pl_enabled = QCheckBox(tr("Written text through the modes of the circle"))
        self.pl_enabled.setChecked(bool(cfg.get("polish_enabled", False)))
        self.pl_enabled.toggled.connect(self.on_polish_toggled)
        self.pl_enabled.toggled.connect(lambda on: self.circle_off_note.setVisible(not on))
        self.pl_enabled.toggled.connect(self._on_centre_changed)
        self.pl_enabled.setToolTip(tr(
            "Optional. A local Gemma 4 model (llama.cpp) removes filler words and\n"
            "false starts, fixes punctuation and spelling, and keeps your wording.\n"
            "If the model is slow or missing, the raw transcript is typed instead."
        ))
        f.addRow(self.pl_enabled)
        f.addRow(self._note(tr("A language model turns the dictation into tidy text, an email or a short "
                               "message, depending on where you move in the circle. Without a mode the "
                               "dictation is typed as spoken.")))
        self.pl_form = f

        self._section(f, tr("Language model"))
        self.pl_backend_box = QComboBox()
        self.pl_backend_box.addItem(tr("Built-in — Dictate downloads llama.cpp and a Gemma 4 model"), "builtin")
        self.pl_backend_box.addItem(tr("A server that is already running (Ollama, LM Studio, llama-server, vLLM …)"), "external")
        i = self.pl_backend_box.findData(cfg.get("polish_backend", "builtin"))
        self.pl_backend_box.setCurrentIndex(max(i, 0))
        self.pl_backend_box.currentIndexChanged.connect(self._refresh_polish_status)
        self.pl_backend_box.setMinimumContentsLength(20)
        self.pl_backend_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        f.addRow(tr("Model source:"), self.pl_backend_box)

        self.pl_ext_url = QLineEdit(cfg.get("polish_external_url") or core.DEFAULT_CONFIG["polish_external_url"])
        self.pl_ext_url.setPlaceholderText("http://127.0.0.1:11434/v1")
        self.pl_ext_url.setToolTip(tr(
            "Base URL of an OpenAI-compatible server, usually ending in /v1.\n"
            "Ollama: http://127.0.0.1:11434/v1   LM Studio: http://127.0.0.1:1234/v1\n"
            "llama-server: http://127.0.0.1:8080/v1   vLLM: http://host:8000/v1\n"
            "Text leaves this machine only if the URL points to another one."
        ))
        f.addRow(tr("Server URL:"), self.pl_ext_url)
        self.pl_ext_model = QLineEdit(cfg.get("polish_external_model") or "")
        self.pl_ext_model.setPlaceholderText(tr("e.g. gemma4:e2b — leave empty if the server serves one model"))
        f.addRow(tr("Model name:"), self.pl_ext_model)
        self.pl_ext_key = QLineEdit(cfg.get("polish_external_key") or "")
        self.pl_ext_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.pl_ext_key.setPlaceholderText(tr("optional"))
        f.addRow(tr("API key:"), self.pl_ext_key)
        self.pl_ext_test_btn = QPushButton(tr("Test connection"))
        self.pl_ext_test_btn.clicked.connect(self.on_test_external)
        f.addRow("", self.pl_ext_test_btn)

        self.pl_model_box = QComboBox()
        for mid, m in polish.MODELS.items():
            self.pl_model_box.addItem(tr(m["label"]), mid)
        i = self.pl_model_box.findData(cfg.get("polish_model", polish.DEFAULT_MODEL))
        self.pl_model_box.setCurrentIndex(max(i, 0))
        self.pl_model_box.currentIndexChanged.connect(self._refresh_polish_status)
        f.addRow(tr("Model:"), self.pl_model_box)

        self.pl_device_box = QComboBox()
        for did, label in polish.devices():
            self.pl_device_box.addItem(tr(label), did)
        i = self.pl_device_box.findData(cfg.get("polish_device", "auto"))
        self.pl_device_box.setCurrentIndex(max(i, 0))
        self.pl_device_box.currentIndexChanged.connect(self._refresh_polish_status)
        self.pl_device_box.setToolTip(tr(
            "Where llama.cpp runs the model.\n"
            "GPU: much faster, usually well under a second per dictation; the model\n"
            "    stays in VRAM (about 2.5 GB for E2B) while Dictate runs.\n"
            "CPU: works on any machine, but slower — expect a second or more per\n"
            "    dictation and several seconds for a long one, depending on the CPU.\n"
            "    Raise \"Give up after\" accordingly.\n"
            "Auto picks the NVIDIA build when an NVIDIA driver is present, else CPU.\n"
            "Changing this downloads the matching llama.cpp build (CUDA ~1.3 GB,\n"
            "Vulkan ~150 MB, CPU ~30 MB) and restarts the model."
        ))
        f.addRow(tr("Run on:"), self.pl_device_box)

        self.pl_status_label = QLabel()
        self.pl_status_label.setWordWrap(True)
        f.addRow(tr("Runtime + model:"), self.pl_status_label)
        self.pl_download_btn = QPushButton(tr("Download"))
        self.pl_download_btn.clicked.connect(self.on_download_polish)
        f.addRow("", self.pl_download_btn)
        self.pl_progress = QProgressBar()
        self.pl_progress.setRange(0, PROGRESS_STEPS)
        f.addRow("", self.pl_progress)
        self._downloading_polish = False
        # How you write and the signature are set per entry now (Circle, the entry clicked).
        v.addLayout(f)
        v.addStretch()
        return page

    @staticmethod
    def _modes_from_text(text):
        """Modes as typed. The examples are shown in the interface language
        but kept in the wording the model was tested with."""
        back = {tr(m["instructions"]): m["instructions"] for m in pie.DEFAULT_MODES}
        modes = []
        for line in text.splitlines():
            if "=" in line:
                name, instr = line.split("=", 1)
                if name.strip():
                    instr = instr.strip()
                    modes.append({"name": name.strip(), "instructions": back.get(instr, instr)})
        return modes

    @staticmethod
    def _modes_to_text(cfg):
        defaults = {m["instructions"] for m in pie.DEFAULT_MODES}
        return "\n".join(f"{m.get('name', '')} = "
                         f"{tr(m['instructions']) if m.get('instructions') in defaults else m.get('instructions', '')}"
                         for m in pie.modes_for(cfg))

    @staticmethod
    def _profiles_to_text(cfg):
        profiles = cfg.get("polish_profiles")
        if profiles is None:
            profiles = polish.DEFAULT_PROFILES
        lines = [f"{p.get('match', '')} = {p.get('instructions', '')}" for p in profiles]
        lines.append("* = " + (cfg.get("polish_default_instructions") or polish.DEFAULT_INSTRUCTIONS))
        return "\n".join(lines)

    def _polish_cfg(self):
        """The polishing part of the config as currently shown in the dialog."""
        profiles, default = [], ""
        for line in self.pl_profiles_edit.toPlainText().splitlines():
            if "=" not in line:
                continue
            m, instr = line.split("=", 1)
            m, instr = m.strip(), instr.strip()
            if m == "*":
                default = instr
            elif m:
                profiles.append({"match": m, "instructions": instr})
        modes = list(self._modes)
        if self.cfg.get("polish_modes") is None and modes == pie.modes_for({}):
            modes = None        # still the examples: keep following them
        # Still the built-in instructions: saved as "the defaults" (None, ""),
        # so a later Brepper with better ones reaches this person too.
        if profiles == [{"match": p.get("match", ""), "instructions": p.get("instructions", "")}
                        for p in polish.DEFAULT_PROFILES]:
            profiles = None
        if default == polish.DEFAULT_INSTRUCTIONS:
            default = ""
        return {
            "ui_language":     self.lang_box.currentData(),
            "polish_modes":    modes,
            "pie_slots":       self.pl_ring.slot_ids(),
            "pie_count":       self.pl_ring.count(),
            "pie_tiles":       self.pl_ring.tiles_out(),
            "pie_confirm":     self.pie_confirm_box.isChecked(),
            "pie_centre":      self.pie_centre_box.currentData(),
            "live_card":       self.live_card_box.isChecked(),
            "polish_enabled":  self.pl_enabled.isChecked(),
            "polish_backend":  self.pl_backend_box.currentData(),
            "polish_external_url":   self.pl_ext_url.text().strip(),
            "polish_external_model": self.pl_ext_model.text().strip(),
            "polish_external_key":   self.pl_ext_key.text().strip(),
            "polish_model":    self.pl_model_box.currentData(),
            "polish_device":   self.pl_device_box.currentData(),
            "polish_threads":  int(self.pl_threads_box.value()),
            "polish_timeout":  float(self.pl_timeout_box.value()),
            "pie_styles":      {k: v for k, v in self._builtin_styles.items() if v.strip()},
            "polish_default_instructions": default,
            "polish_profiles": profiles,
            "pie_instructions": {k: v for k, v in self._builtin_instr.items() if v.strip()},
        }

    def on_test_external(self):
        self.pl_ext_test_btn.setEnabled(False)
        self.pl_ext_test_btn.setText(tr("Testing..."))
        QApplication.processEvents()
        ok, msg = polish.test_external(self.pl_ext_url.text(), self.pl_ext_key.text(), self.pl_ext_model.text())
        self.pl_ext_test_btn.setEnabled(True)
        self.pl_ext_test_btn.setText(tr("Test connection"))
        if ok:
            if self._switch_polish_on():
                msg += "\n\n" + tr("Written text is now switched on and saved. Hold the hotkey to see the circle.")
            self._save_polish_source()
        (theme.inform if ok else theme.warn)(self, core.APP_NAME, msg)

    def _save_polish_source(self):
        pc = self._polish_cfg()
        self.polish_source_ready.emit({k: pc[k] for k in self.POLISH_SOURCE_KEYS})

    def _switch_polish_on(self):
        """A model source was just set up (server answered, download finished):
        switch written text on, unless the user turned it off in this dialog.
        Returns True when it changed the switch."""
        if self.pl_enabled.isChecked() or self._pl_user_toggled:
            return False
        self.pl_enabled.blockSignals(True)
        self.pl_enabled.setChecked(True)
        self.pl_enabled.blockSignals(False)
        self.circle_off_note.setVisible(False)
        return True

    def _refresh_polish_status(self):
        ext = self.pl_backend_box.currentData() == "external"
        self.circle_off_note.setVisible(not self.pl_enabled.isChecked())
        for w in (self.pl_ext_url, self.pl_ext_model, self.pl_ext_key, self.pl_ext_test_btn):
            self._show(w, ext)
        for w in (self.pl_model_box, self.pl_device_box, self.pl_threads_box,
                  self.pl_status_label, self.pl_download_btn):
            self._show(w, not ext)
        self._show(self.pl_progress, not ext and self._downloading_polish)
        if ext:
            return
        if not polish.supported():
            self.pl_status_label.setText(tr("Not available on this platform."))
            self.pl_download_btn.setEnabled(False)
            return
        pc = self._polish_cfg()
        if polish.installed(pc):
            self.pl_status_label.setText(tr("Installed and ready (llama.cpp {build}, {device}).",
                                            build=polish.LLAMA_BUILD, device=polish.resolve_device(pc["polish_device"])))
            self.pl_download_btn.setText(tr("Re-download"))
        else:
            need = polish.download_size_mb(pc)
            free = polish.free_space_mb()
            self.pl_status_label.setText(tr("Not installed. Download is about {need} GB; {free} GB free on disk.",
                                            need=f"{need / 1000:.1f}", free=f"{free / 1000:.1f}"))
            self.pl_download_btn.setText(tr("Download (~{need} GB)", need=f"{need / 1000:.1f}"))
        self.pl_download_btn.setEnabled(True)

    def _ask_model_source(self):
        """Nothing is installed and the user just switched polishing on. Most
        people already run a model somewhere; ask before fetching gigabytes.
        Returns 'external', 'download' or 'cancel'."""
        pc = self._polish_cfg()
        need = polish.download_size_mb(pc) / 1000
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Brepper Dictate — written text"))
        box.setText(tr("Written text needs a language model."))
        box.setInformativeText(tr(
            "Do you already run one (Ollama, LM Studio, llama-server, vLLM …)? Then Dictate "
            "only sends requests to it and downloads nothing.\n\n"
            "Otherwise Dictate can download llama.cpp and Gemma 4 (about {need} GB) into "
            "{dir}. Nothing is downloaded until you confirm.",
            need=f"{need:.1f}", dir=polish.RUNTIME_DIR.parent))
        b_ext = box.addButton(tr("Use my running server"), QMessageBox.ButtonRole.AcceptRole)
        b_dl = box.addButton(tr("Download Gemma 4 ({need} GB)", need=f"{need:.1f}"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        theme.run_modal(box)
        if box.clickedButton() is b_ext:
            return "external"
        if box.clickedButton() is b_dl:
            return "download"
        return "cancel"

    def on_polish_toggled(self, on):
        self._pl_user_toggled = True
        if not on or polish.installed(self._polish_cfg()):
            return
        choice = self._ask_model_source()
        if choice == "external":
            self.pl_backend_box.setCurrentIndex(self.pl_backend_box.findData("external"))
            self.pl_ext_url.setFocus()
        elif choice == "download":
            self.pl_backend_box.setCurrentIndex(self.pl_backend_box.findData("builtin"))
            self._start_polish_download()
        else:
            self.pl_enabled.blockSignals(True)
            self.pl_enabled.setChecked(False)
            self.pl_enabled.blockSignals(False)

    def on_download_polish(self):
        pc = self._polish_cfg()
        need = polish.download_size_mb(pc)
        free = polish.free_space_mb()
        if need:
            ok = theme.ask(
                self, tr("Brepper Dictate — download"),
                tr("Download about {need} GB (llama.cpp {build} for {device} and {model}) into\n"
                   "{dir}?\n\n{free} GB free on that disk.",
                   need=f"{need / 1000:.1f}", build=polish.LLAMA_BUILD,
                   device=polish.resolve_device(pc["polish_device"]),
                   model=polish.MODELS[pc["polish_model"]]["label"].split(" (")[0],
                   dir=polish.RUNTIME_DIR.parent, free=f"{free / 1000:.1f}"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ok != QMessageBox.StandardButton.Yes:
                return
        self._start_polish_download()

    def _start_polish_download(self):
        self.pl_download_btn.setEnabled(False)
        self.pl_download_btn.setText(tr("Downloading..."))
        self.pl_status_label.setText(tr("Starting download..."))
        self._downloading_polish = True
        _show_fraction(self.pl_progress, None)   # busy until the first byte count arrives
        self._show(self.pl_progress, True)
        pc = self._polish_cfg()
        threading.Thread(target=self._polish_download_worker, args=(pc,), daemon=True).start()

    def _polish_download_worker(self, pc):
        try:
            polish.download_all(pc, progress_cb=lambda m: self._pl_status.emit(m),
                                fraction_cb=lambda f: self._pl_fraction.emit(f))
            self._pl_done.emit(True, tr("Installed."))
        except Exception as e:
            self._pl_done.emit(False, tr("Download failed: {err}", err=e))

    def _on_polish_download_done(self, ok, msg):
        self._downloading_polish = False
        self._show(self.pl_progress, False)
        self.pl_status_label.setText(msg)
        self.pl_download_btn.setEnabled(True)
        self.pl_download_btn.setText(tr("Re-download") if ok else tr("Retry download"))
        if ok:
            self._switch_polish_on()
            self._save_polish_source()

    def on_provider_changed(self):
        # Persist edits to the previously-shown provider's key (if any) before
        # swapping the display to the newly selected provider.
        prev = getattr(self, "_shown_provider", None)
        if prev is not None and prev in self._keys:
            self._keys[prev] = self.api_key_edit.text().strip()

        pid = self.provider_box.currentData()
        pdef = core.PROVIDERS[pid]
        self._shown_provider = pid
        is_local = pdef.get("is_local", False)
        trail = bool(pdef.get("trail"))         # Brepper Online: signed in under Trail, no key

        # HTTP-provider widgets
        if not is_local and not trail:
            self.api_key_label.setText(tr("{label} API key:", label=tr(pdef["label"])).rstrip(":"))
            self.api_key_edit.setText(self._keys.get(pid, ""))
            self.api_key_edit.setPlaceholderText(f"{pdef['key_prefix']}...")

        # Toggle row visibility. QFormLayout.setRowVisible(widget, bool) hides
        # both the field and its label.
        self._show(self.api_key_wrap, not is_local and not trail)
        self._show(self.server_url_edit, pid == "dictate_server")
        self._show(self.model_box, (len(pdef["models"]) > 1 or not is_local) and not trail)
        self._show(self.test_btn, not is_local and not trail)
        self._show(self.local_status_label, is_local)
        self._show(self.local_download_btn, is_local)
        self._show(self.local_progress, is_local and self._downloading_local)
        self._show(self.local_threads_box, is_local)
        self._show(self.adv_stt_section, is_local)    # nothing to set there for the other providers

        # Hint text at the bottom of the dialog.
        if is_local:
            self.hint.setText(tr(
                "Runs entirely offline on your CPU. Models: parakeet-primeline (German), NVIDIA "
                "Parakeet TDT 0.6B v3 (25 languages, it finds the language itself), and for English "
                "alone Parakeet TDT 0.6B v2 (fewer mistakes) or Parakeet TDT 110M (about three times as "
                "fast), 480 to 670 MB, CC-BY-4.0. Attribution: primeline · NVIDIA · "
                "<a href='https://github.com/k2-fsa/sherpa-onnx'>k2-fsa/sherpa-onnx</a>."
            ))
        elif pid == "openai":
            self.hint.setText(tr(
                "OpenAI key: <a href='https://platform.openai.com/api-keys'>platform.openai.com/api-keys</a>."
            ))
        elif trail:
            what = (tr("Brepper's own speech recognition on brepper.com, for a computer without a local model. "
                       "It uses your Trail account.") if core.ONLINE_FOR_ALL else
                    tr("Brepper's own speech recognition on brepper.com, for now only for Spots: for everything "
                       "else choose another one here. It uses your Trail account."))
            self.hint.setText(what + " " + (
                tr("Signed in as @{handle}.", handle=self.cfg.get("trail_handle") or "?")
                if self.cfg.get("trail_token") else tr("Not signed in yet: sign in under Trail below first.")))
        else:
            self.hint.setText(tr(
                "Get a free Groq API key at <a href='https://console.groq.com'>console.groq.com</a>."
            ))

        # The saved model while the saved provider is shown; another provider starts on its default.
        self.refresh_model_box(self.cfg.get("model") if pid == self.cfg.get("provider") else pdef["default_model"])
        if is_local:
            self._refresh_local_status()

    def _refresh_local_status(self):
        try:
            import local_stt
            installed = local_stt.model_installed(self.model_box.currentData() or "")
        except ImportError:
            self.local_status_label.setText(tr(
                "sherpa-onnx not installed — run: pip install sherpa-onnx"
            ))
            self.local_download_btn.setEnabled(False)
            self.local_download_btn.setText(tr("Download model (~{mb} MB)", mb=640))
            return
        if installed:
            self.local_status_label.setText(tr("Installed and ready."))
            self.local_download_btn.setEnabled(True)
            self.local_download_btn.setText(tr("Re-download model"))
        else:
            self.local_status_label.setText(tr("Not installed."))
            self.local_download_btn.setEnabled(True)
            self.local_download_btn.setText(tr("Download model (~{mb} MB)",
                                               mb=local_stt.download_mb(self.model_box.currentData() or "")))

    def on_download_model(self):
        self._dl_model = self.model_box.currentData() or ""
        self.local_download_btn.setEnabled(False)
        self.local_download_btn.setText(tr("Downloading..."))
        self.local_status_label.setText(tr("Starting download..."))
        self._downloading_local = True
        _show_fraction(self.local_progress, None)   # busy until the first byte count arrives
        self._show(self.local_progress, True)
        threading.Thread(target=self._download_worker, daemon=True).start()

    def _download_worker(self):
        try:
            import local_stt
            local_stt.download_model(progress_cb=lambda m: self._dl_status.emit(m),
                                     fraction_cb=lambda f: self._dl_fraction.emit(f), model=self._dl_model)
            self._dl_done.emit(True, tr("Installed."))
        except Exception as e:
            self._dl_done.emit(False, tr("Download failed: {err}", err=e))

    def _on_download_done(self, ok, msg):
        self._downloading_local = False
        self._show(self.local_progress, False)
        self.local_status_label.setText(msg)
        self.local_download_btn.setEnabled(True)
        self.local_download_btn.setText(tr("Re-download model") if ok else tr("Retry download"))

    def refresh_model_box(self, preferred_model):
        pid = self.provider_box.currentData()
        pdef = core.PROVIDERS[pid]
        self.model_box.blockSignals(True)
        self.model_box.clear()
        for label, mid in pdef["models"]:
            self.model_box.addItem(tr(label), mid)
        i = self.model_box.findData(preferred_model)
        if i < 0:
            i = self.model_box.findData(pdef["default_model"])
        self.model_box.setCurrentIndex(max(i, 0))
        self.model_box.blockSignals(False)

    def on_test(self):
        key = self.api_key_edit.text().strip()
        if not key:
            theme.warn(self, core.APP_NAME, tr("Enter an API key first."))
            return
        self.test_btn.setEnabled(False)
        self.test_btn.setText(tr("Testing..."))
        QApplication.processEvents()
        ok = core.test_api_key(key, self.provider_box.currentData(),
                               cfg={"server_url": self.server_url_edit.text().strip()})
        self.test_btn.setEnabled(True)
        self.test_btn.setText(tr("Test API key"))
        if ok:
            theme.inform(self, core.APP_NAME, tr("API key works."))
        else:
            theme.warn(self, core.APP_NAME, tr("API key rejected."))

    def values(self):
        # Sync current field back into the per-provider cache first, but only
        # if the shown provider actually has a key_field (local providers don't).
        pid = self.provider_box.currentData()
        if pid in self._keys:
            self._keys[pid] = self.api_key_edit.text().strip()
        hotkey = self.key_box.currentData()
        # The dictation hotkey wins; the same key cannot do two things.
        paste_key = self.paste_key_box.currentData()
        copy_key = self.copy_key_box.currentData()
        # A model source set up in this dialog (new backend or new server URL)
        # switches written text on, as a successful test or download does.
        pc = self._polish_cfg()
        old_source = (self.cfg.get("polish_backend", "builtin"), (self.cfg.get("polish_external_url") or "").strip())
        new_source = (pc["polish_backend"], pc["polish_external_url"])
        if new_source != old_source and polish.installed(pc):
            self._switch_polish_on()
            pc["polish_enabled"] = self.pl_enabled.isChecked()
        return {
            "paste_last_key":        "" if paste_key == hotkey else paste_key,
            "copy_last_key":         "" if copy_key in (hotkey, paste_key) else copy_key,
            "history_days":          int(self.history_box.currentData()),
            # No field for it any more: test builds from a folder are set in config.json by hand.
            "update_feed":           (self.cfg.get("update_feed") or "").strip(),
            "provider":              pid,
            "api_key":               self._keys.get("groq", ""),
            "openai_api_key":        self._keys.get("openai", ""),
            "mode":                  self.mode_box.currentData(),
            "key":                   self.key_box.currentData(),
            "disable_capslock":      self.capslock_box.isChecked(),
            "model":                 self.model_box.currentData(),
            "threshold":             float(self.threshold_box.value()),
            "vocabulary":            self.vocab_edit.toPlainText().strip(),
            "local_stt_num_threads": int(self.local_threads_box.value()),
            "server_url":            self.server_url_edit.text().strip() or core.DEFAULT_CONFIG["server_url"],
            "server_token":          self._keys.get("dictate_server", ""),
            "trail_page_spots":      self.trail_page_spots.isChecked(),
            "trail_page_open":       self.trail_page_open.isChecked(),
            "trail_own_models":      self.trail_own_models.isChecked(),
            **self.assist_page.values(),
            **self.assist_page.live.values(),
            **pc,
            **self._bot_cfg(),
        }


def make_tray_icon():
    """The same mark as on the desktop and in the start menu, so Brepper is
    found at once among the tray icons. macOS keeps the plain microphone:
    its menu bar draws every icon in one colour."""
    if sys.platform == "darwin":
        return make_mic_icon()
    return make_app_icon()


def make_paused_icon():
    """The tray icon while Brepper pauses: its mark with a red disc and two
    bars in the corner, so a pause left on is seen."""
    icon = QIcon()
    base = make_tray_icon()
    for size in APP_ICON_SIZES:
        pix = base.pixmap(size, size)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = size * 0.56
        x = y = size - r
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ERROR))
        p.drawEllipse(QRectF(x, y, r, r))
        p.setBrush(QColor("#ffffff"))
        w, h = r * 0.16, r * 0.46
        p.drawRect(QRectF(x + r / 2 - w * 1.5, y + (r - h) / 2, w, h))
        p.drawRect(QRectF(x + r / 2 + w * 0.5, y + (r - h) / 2, w, h))
        p.end()
        icon.addPixmap(pix)
    return icon


def make_mic_icon(color="#2b2b2b", size=64):
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    _paint_mic(p, color)
    p.end()
    return QIcon(pix)


def _paint_mic(p, color):
    """The microphone on a 64 x 64 grid."""
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(22, 8, 20, 32, 10, 10)
    p.setPen(QColor(color))
    p.setBrush(Qt.GlobalColor.transparent)
    pen = p.pen()
    pen.setWidth(4)
    p.setPen(pen)
    p.drawArc(16, 28, 32, 24, 0, -180 * 16)
    p.drawLine(32, 50, 32, 58)
    p.drawLine(22, 58, 42, 58)


APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _app_icon_pixmap(size):
    """The application icon: the Brepper Dictate mark, a signal-green disc with
    four voice bars on an ink rounded square (the same mark as the phone app)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.INK))
    p.drawRoundedRect(0, 0, 64, 64, 14, 14)
    p.setBrush(QColor(theme.SIGNAL))
    p.drawEllipse(9, 9, 46, 46)
    p.setBrush(QColor(theme.INK))
    for x, top, height in ((19, 27, 10), (26, 20, 24), (33, 24, 16), (40, 28, 8)):
        p.drawRoundedRect(x, top, 5, height, 2.5, 2.5)
    p.end()
    return pix


def make_app_icon():
    icon = QIcon()
    for size in APP_ICON_SIZES:
        icon.addPixmap(_app_icon_pixmap(size))
    return icon


def write_app_icon(path):
    """Write the application icon as a Windows .ico holding every size, so
    small places get a sharp picture instead of a scaled-down 256 px one."""
    images = []
    for size in APP_ICON_SIZES:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not _app_icon_pixmap(size).save(buf, "PNG"):
            raise RuntimeError(f"could not draw the {size} px icon")
        images.append((size, bytes(buf.data())))
    offset = 6 + 16 * len(images)
    header = struct.pack("<HHH", 0, 1, len(images))
    for size, png in images:
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    with open(path, "wb") as f:
        f.write(header + b"".join(png for _, png in images))


INFO_SEPARATOR = "   ·   "
STATUS_STYLES = {
    "ready":        (theme.SURFACE, theme.TEXT),
    "recording":    (theme.SIGNAL, theme.INK),
    "transcribing": (theme.WARN_SOFT, theme.WARN),
    "error":        (theme.ERROR_SOFT, theme.ERROR),
    "paused":       (theme.SURFACE_HIGH, theme.TEXT_MUTED),      # asleep, not broken
}


FACES = {"recording": "listening", "transcribing": "thinking", "error": "sorry", "paused": "asleep"}      # face.py, beside the name

HISTORY_ROWS_MAX = 1000    # newest matches shown; the search reaches the rest


def _number(n):
    """12345 -> "12,345" (English) or "12.345" (German)."""
    s = f"{n:,}"
    return s.replace(",", ".") if i18n.language() == "de" else s


def _plus_icon():
    """A small plus in the accent colour, for the square buttons that add entries."""
    pm = QPixmap(14, 14)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(theme.SIGNAL), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(7, 2, 7, 12)
    p.drawLine(2, 7, 12, 7)
    p.end()
    return QIcon(pm)


class WrapLabel(QLabel):
    """Wraps instead of widening its window, and is as tall as its lines
    at the width it gets. A main window does not ask a label how tall it
    must be for a width, so a wrapped label kept the height of one line
    or two and cut the rest off."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)

    def _fit(self):
        h = self.heightForWidth(max(self.width(), 1))
        if h > 0 and h != self.minimumHeight():
            self.setMinimumHeight(h)

    def setText(self, text):
        super().setText(text)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fit()


class StatusLabel(QLabel):
    """The big status of the main window, on one line: a long text (a mode
    with its pieces, an error) gets a smaller font, down to the lead size,
    then ends in "…", the whole of it in the tooltip. It never widens the
    window, which grew to fit such a text and stayed that wide."""

    def __init__(self, text=""):
        super().__init__()
        self._full, self._frame = "", ""
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.set_status(text, "")

    def text(self):
        return self._full

    def set_status(self, text, frame_css):
        """text, and the style besides the font (padding, colours, border)."""
        self._full, self._frame = text, frame_css
        self.setToolTip("")
        self._fit()

    def _pad(self):
        m = re.search(r"padding:\s*(\d+)px", self._frame)
        return (int(m.group(1)) if m else 0) + 1          # and the border

    def _font(self, size):
        font = QFont(self.font())
        family = theme.heading_family()
        if family:
            font.setFamily(family)
        font.setPixelSize(size)
        font.setWeight(QFont.Weight.Bold)
        return font

    def _fit(self):
        room = self.width() - 2 * self._pad()
        size, text = theme.TYPE["display"], self._full
        if room > 0:
            while size > theme.TYPE["lead"] and QFontMetrics(self._font(size)).horizontalAdvance(text) > room:
                size -= 1
            metrics = QFontMetrics(self._font(size))
            if metrics.horizontalAdvance(text) > room:
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room)
                self.setToolTip(self._full)
        css = f"{theme.heading_css(size, 700)} {self._frame}"
        if css != self.styleSheet():         # a new style sheet lays the label out anew
            self.setStyleSheet(css)
        # As high as with the big font, so the window below does not jump.
        self.setFixedHeight(QFontMetrics(self._font(theme.TYPE["display"])).height() + 2 * self._pad())
        super().setText(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class HistoryWindow(QWidget):
    """The dictation history with search, and the statistics drawn from it."""

    def __init__(self, main):
        super().__init__(None, Qt.WindowType.Window)
        self.main = main
        self.entries = []
        self.shown = []
        self.here = history.computer_name()
        self.setWindowTitle(tr("Brepper Dictate — History"))
        self.setWindowIcon(make_app_icon())
        self.resize(780, 560)

        page = QWidget()
        v = QVBoxLayout(page)
        self.off_note = QLabel(tr("The history is switched off in Settings; nothing is stored."))
        self.off_note.setStyleSheet(f"color: {theme.ERROR};")
        v.addWidget(self.off_note)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search in text, as spoken, program ..."))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill)
        self.origin = QComboBox()
        for label, which in ((tr("All"), history.FILTER_ALL), (tr("This PC"), history.FILTER_HERE),
                             (tr("Phones"), history.FILTER_PHONES),
                             (tr("Other computers"), history.FILTER_COMPUTERS)):
            self.origin.addItem(label, which)
        self.origin.setToolTip(tr("Dictations of phones and other computers are kept here only when you "
                                  "asked for it in \"Connect devices\" and the person agreed on their device."))
        self.origin.currentIndexChanged.connect(self._fill)
        row = QHBoxLayout()
        row.addWidget(self.search, 1)
        row.addWidget(self.origin)
        v.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr("Time"), tr("From"), tr("Program"), tr("Words"), tr("Text")])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        head = self.table.horizontalHeader()
        for col in range(4):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_selected)
        v.addWidget(self.table, 3)
        self.meta = QLabel()
        self.meta.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        v.addWidget(self.meta)
        texts = QHBoxLayout()
        self.written = QPlainTextEdit()
        self.spoken = QPlainTextEdit()
        for label, box in ((tr("Written text"), self.written), (tr("As spoken"), self.spoken)):
            col = QVBoxLayout()
            col.addWidget(QLabel(label))
            box.setReadOnly(True)
            col.addWidget(box)
            texts.addLayout(col)
        v.addLayout(texts, 2)
        buttons = QHBoxLayout()
        self.copy_btn = QPushButton(tr("Copy written text"))
        self.copy_btn.clicked.connect(lambda: self._selected_do(lambda e: self.main.copy_last(e["text"])))
        self.copy_raw_btn = QPushButton(tr("Copy as spoken"))
        self.copy_raw_btn.setToolTip(tr("The transcript before the written-text model changed it."))
        self.copy_raw_btn.clicked.connect(lambda: self._selected_do(lambda e: self.main.copy_last(e["raw"])))
        self.insert_btn = QPushButton(tr("Insert again"))
        self.insert_btn.setToolTip(tr("Hides this window and inserts the written text where the cursor was."))
        self.insert_btn.clicked.connect(self._insert_again)
        self.clear_btn = QPushButton(tr("Delete history"))
        self.clear_btn.clicked.connect(self._clear)
        for b in (self.copy_btn, self.copy_raw_btn, self.insert_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        buttons.addWidget(self.clear_btn)
        v.addLayout(buttons)

        self.tabs = QTabWidget()
        self.tabs.addTab(page, tr("History"))
        self.tabs.addTab(self._build_talks_page(), tr("Conversations"))
        self.tabs.addTab(self._build_stats_page(), tr("Statistics"))
        self.recall_page = assist_ui.RecallPage(getattr(main, "assist", None))
        self.tabs.addTab(self.recall_page, "Recall")
        self.tabs.currentChanged.connect(
            lambda i: self.recall_page.load() if self.tabs.widget(i) is self.recall_page else None)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)

    # --- the conversations with a bot (conversations.py) ----------------------------

    def _build_talks_page(self):
        self.talks, self.talks_shown = [], []
        page = QWidget()
        v = QVBoxLayout(page)
        self.talk_search = QLineEdit()
        self.talk_search.setPlaceholderText(tr("Search in questions and answers ..."))
        self.talk_search.setClearButtonEnabled(True)
        self.talk_search.textChanged.connect(self._fill_talks)
        v.addWidget(self.talk_search)
        self.talk_table = QTableWidget(0, 4)
        self.talk_table.setHorizontalHeaderLabels([tr("Time"), tr("Bot"), tr("Program"), tr("Question")])
        self.talk_table.verticalHeader().setVisible(False)
        self.talk_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.talk_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.talk_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        head = self.talk_table.horizontalHeader()
        for col in range(3):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.talk_table.itemSelectionChanged.connect(self._show_talk)
        self.talk_table.doubleClicked.connect(lambda _: self._open_talk())
        v.addWidget(self.talk_table, 2)
        self.talk_meta = QLabel()
        self.talk_meta.setTextFormat(Qt.TextFormat.PlainText)
        self.talk_meta.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        self.talk_meta.setWordWrap(True)
        v.addWidget(self.talk_meta)
        self.talk_view = answer.QuietBrowser()
        self.talk_view.setOpenLinks(False)
        self.talk_view.anchorClicked.connect(self.talk_view.open_link)
        v.addWidget(self.talk_view, 3)
        buttons = QHBoxLayout()
        self.talk_open_btn = QPushButton(tr("Open in Brepper"))
        self.talk_open_btn.setDefault(True)
        self.talk_open_btn.setToolTip(tr("Opens the conversation in an answer window; a follow-up carries it on."))
        self.talk_open_btn.clicked.connect(self._open_talk)
        self.talk_term_btn = QPushButton(tr("Continue in terminal"))
        self.talk_term_btn.setToolTip(tr("Opens this conversation in a terminal, with everything said so far."))
        self.talk_term_btn.clicked.connect(self._talk_in_terminal)
        self.talk_del_btn = QPushButton(tr("Delete"))
        self.talk_del_btn.clicked.connect(self._delete_talk)
        self.talk_clear_btn = QPushButton(tr("Delete all conversations"))
        self.talk_clear_btn.clicked.connect(self._clear_talks)
        for b in (self.talk_open_btn, self.talk_term_btn, self.talk_del_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        buttons.addWidget(self.talk_clear_btn)
        v.addLayout(buttons)
        return page

    @staticmethod
    def _bot_label(e) -> str:
        kind = (e.get("resume") or {}).get("kind", "")
        if e.get("backend") == "webhook":
            return e.get("model") or "Webhook"      # a webhook conversation keeps its entry's name there
        return {"claude": "Claude", "pi": "Pi", "recall": "Recall", "pc": tr("Do it")}.get(
            e.get("backend"), "Hermes" if kind == "hermes" else tr("Bot"))

    def _refresh_talks(self):
        try:
            self.talks = conversations.load(self.main.cfg)
        except Exception as e:
            core.log.exception("could not read the conversations")
            self.talks = []
            self.talk_meta.setText(tr("Could not read the conversations: {err}", err=e))
        self._fill_talks()

    def _fill_talks(self):
        self.talks_shown = conversations.search(self.talks, self.talk_search.text())[:HISTORY_ROWS_MAX]
        self.talk_table.setRowCount(len(self.talks_shown))
        for row, e in enumerate(self.talks_shown):
            app, _ = answer.window_heading(wm.WMInfo(app_name=e.get("app") or "", window_title=e.get("title") or ""))
            cells = ((e.get("updated") or "")[:16].replace("T", " "), self._bot_label(e), app,
                     " ".join((e.get("question") or "").split())[:200])
            for col, value in enumerate(cells):
                self.talk_table.setItem(row, col, QTableWidgetItem(value))
        if self.talks_shown:
            self.talk_table.selectRow(0)
        self._show_talk()

    def _talk(self):
        rows = self.talk_table.selectionModel().selectedRows() if self.talk_table.selectionModel() else []
        return self.talks_shown[rows[0].row()] if rows and rows[0].row() < len(self.talks_shown) else None

    def _show_talk(self):
        e = self._talk()
        self.talk_open_btn.setEnabled(e is not None)
        self.talk_del_btn.setEnabled(e is not None)
        self.talk_term_btn.setEnabled(bool(e and e.get("resume")))
        self.talk_clear_btn.setEnabled(bool(self.talks))
        if e is None:
            self.talk_view.clear()
            self.talk_meta.setText(
                tr("The history is switched off in Settings; conversations are not kept either.")
                if not history.enabled(self.main.cfg) else
                tr("No conversations yet. Each one with \"Ask a bot\" is kept here.") if not self.talks else "")
            return
        app, title = answer.window_heading(wm.WMInfo(app_name=e.get("app") or "", window_title=e.get("title") or "",
                                                     url=e.get("url") or ""))
        parts = [(e.get("started") or "")[:16].replace("T", " "), self._bot_label(e)]
        if e.get("model"):
            parts.append(e["model"])
        if app or title:
            parts.append(" — ".join(x for x in (app, title) if x))
        turns = int(e.get("turns") or 1)
        parts.append(tr("1 question") if turns == 1 else tr("{n} questions", n=turns))
        self.talk_meta.setText(" · ".join(parts))
        question = "**" + answer._md_escape(e.get("question") or "") + "**\n\n"
        self.talk_view.setMarkdown(question + (e.get("prefix") or "") + (e.get("text") or ""))
        answer.style_links(self.talk_view.document())

    def _open_talk(self):
        e = self._talk()
        if e is not None:
            self.main.open_conversation(e)

    def _talk_in_terminal(self):
        e = self._talk()
        if e is not None and e.get("resume"):
            note = self.main.open_in_terminal(e["resume"])
            if note:
                self.talk_meta.setText(note)

    def _delete_talk(self):
        e = self._talk()
        if e is not None:
            conversations.delete(e.get("id"))
            self._refresh_talks()

    def _clear_talks(self):
        ok = theme.ask(self, tr("Brepper Dictate — History"),
                       tr("Delete all conversations with the bot on this computer?"),
                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                       QMessageBox.StandardButton.No)
        if ok == QMessageBox.StandardButton.Yes:
            conversations.clear()
            self._refresh_talks()

    def _build_stats_page(self):
        page = QWidget()
        f = QFormLayout(page)
        self.stat_labels = {}
        for key, label in (("words", tr("Words in total:")), ("words_today", tr("Words today:")),
                           ("words_week", tr("Words this week:")), ("wpm", tr("Words per minute:")),
                           ("streak", tr("Days in a row:")), ("longest_streak", tr("Longest run of days:")),
                           ("dictations", tr("Dictations:")), ("seconds", tr("Minutes spoken:")),
                           ("active_days", tr("Active days:")), ("saved_seconds", tr("Time saved:")),
                           ("top_apps", tr("Top programs:")), ("by_source", tr("Computers and phones:")),
                           ("by_device", tr("By device:"))):
            lbl = QLabel()
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.stat_labels[key] = lbl
            f.addRow(label, lbl)
        self.stats_note = QLabel()
        self.stats_note.setWordWrap(True)
        self.stats_note.setStyleSheet(f"color: {theme.TEXT_MUTED}; padding-top: 12px;")
        f.addRow(self.stats_note)
        return page

    def refresh(self):
        try:
            self.entries = history.load(self.main.cfg)
        except Exception as e:
            core.log.exception("could not read the history")
            self.entries = []
            self.meta.setText(tr("Could not read the history: {err}", err=e))
        self.off_note.setVisible(not history.enabled(self.main.cfg))
        self._fill()
        self._fill_stats()
        self._refresh_talks()

    def _origin_label(self, e) -> str:
        """The device a line came from; this PC under its own word."""
        device = history.device_of(e, self.here)
        if history.source_of(e) == history.SOURCE_PC and device == self.here:
            return tr("This PC")
        return device or (tr("Phone") if history.source_of(e) == history.SOURCE_PHONE else tr("Computer"))

    def _fill(self):
        which = self.origin.currentData() or history.FILTER_ALL
        mine = history.from_where(self.entries, which, self.here)
        self.shown = history.search(mine, self.search.text())[:HISTORY_ROWS_MAX]
        self.table.setRowCount(len(self.shown))
        for row, e in enumerate(self.shown):
            when = e["time"][:16].replace("T", " ")
            cells = (when, self._origin_label(e), e.get("app") or "", _number(int(e.get("words") or 0)),
                     " ".join((e.get("text") or "").split())[:200])
            for col, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if col == 1:
                    phone = history.source_of(e) == history.SOURCE_PHONE
                    item.setIcon(theme.icon("phone" if phone else "pc"))
                    item.setToolTip(tr("Dictated on a phone") if phone else tr("Dictated on a computer"))
                if col == 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, col, item)
        if self.shown:
            self.table.selectRow(0)
        self._show_selected()

    def _selected(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self.shown[rows[0].row()] if rows and rows[0].row() < len(self.shown) else None

    def _show_selected(self):
        e = self._selected()
        for b in (self.copy_btn, self.copy_raw_btn, self.insert_btn):
            b.setEnabled(e is not None)
        if e is None:
            self.written.clear()
            self.spoken.clear()
            self.meta.setText(tr("No dictations yet.") if not self.entries else "")
            return
        self.written.setPlainText(e.get("text") or "")
        self.spoken.setPlainText(e.get("raw") or "")
        parts = [e["time"][:19].replace("T", " "), self._origin_label(e)]
        if e.get("app") or e.get("title"):
            parts.append(" — ".join(x for x in (e.get("app"), e.get("title")) if x))
        parts.append(tr("{secs} s audio", secs=f"{float(e.get('seconds') or 0):.1f}"))
        parts.append(tr("{n} words", n=_number(int(e.get("words") or 0))))
        if e.get("provider"):
            parts.append(e["provider"])
        if e.get("mode"):
            parts.append(tr("mode {name}", name=e["mode"]))
        self.meta.setText(" · ".join(parts))

    def _selected_do(self, fn):
        e = self._selected()
        if e is not None:
            fn(e)

    def _insert_again(self):
        e = self._selected()
        if e is None:
            return
        self.hide()
        self.main.paste_last(refocus=True, text=e.get("text") or "")

    def _clear(self):
        ok = theme.ask(self, tr("Brepper Dictate — History"), tr("Delete the whole history on this computer?"),
                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                       QMessageBox.StandardButton.No)
        if ok == QMessageBox.StandardButton.Yes:
            history.clear()
            self.refresh()

    def _fill_stats(self):
        s = history.stats(self.entries, here=self.here)
        lab = self.stat_labels
        for key in ("words", "words_today", "words_week", "wpm", "dictations"):
            lab[key].setText(_number(s[key]))
        lab["streak"].setText(tr("1 day") if s["streak"] == 1 else tr("{n} days", n=s["streak"]))
        lab["longest_streak"].setText(tr("1 day") if s["longest_streak"] == 1 else tr("{n} days", n=s["longest_streak"]))
        lab["top_apps"].setText("\n".join(f"{app or tr('(unknown)')}: {_number(n)}" for app, n in s["top_apps"])
                                or "—")
        lab["seconds"].setText(_number(round(s["seconds"] / 60)))
        lab["active_days"].setText(_number(s["active_days"]))
        lab["saved_seconds"].setText(tr("about {n} min (typing at {wpm} words a minute)",
                                        n=_number(s["saved_seconds"] // 60), wpm=history.TYPING_WPM))
        src = s["by_source"]
        lab["by_source"].setText("\n".join(
            tr("{device}: {words} words, {minutes} min", device=label, words=_number(src[key]["words"]),
               minutes=_number(round(src[key]["seconds"] / 60)))
            for key, label in ((history.SOURCE_PC, tr("Computers")), (history.SOURCE_PHONE, tr("Phones")))))
        lab["by_device"].setText("\n".join(
            tr("{device}: {words} words, {minutes} min", device=self._origin_label(d),
               words=_number(d["words"]), minutes=_number(round(d["seconds"] / 60)))
            for d in s["by_device"]) or "—")
        keep = history.days(self.main.cfg)
        self.stats_note.setText(
            tr("Counted from the history on this computer, so from the last {n} days.", n=keep) if keep > 0
            else tr("Counted from the history on this computer.") if keep < 0
            else tr("The history is switched off, so there is nothing to count."))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(core.APP_NAME)
        self.resize(500, 380)
        self.setWindowIcon(make_app_icon())

        self.cfg = core.load_config()
        try:
            if pie.move_style_into_entries(self.cfg):
                core.save_config(self.cfg)
                core.log.info("moved the style sample and signature into the entries")
        except Exception:
            core.log.exception("could not move the style sample and signature into the entries")
        self._select_local_model()
        self.recorder = core.Recorder()
        self.bridge = Bridge()
        self.assist = assist_ui.Assist(self.cfg, self)     # Recall and "Do it"; nothing runs while both are off
        # The set-up (welcome.py) and its two downloads, which go on without its window (loads.py).
        self._setup_dlg, self._plain, self._brain_values = None, "", {}
        self.speech_load = loads.Load(self._fetch_speech, self)
        self.brain_load = loads.Load(self._fetch_brain, self)
        self.speech_load.finished.connect(self._on_speech_loaded)
        self.brain_load.finished.connect(self._on_brain_loaded)
        self.bridge.did.connect(self._on_did)
        self.bridge.hotkey_press.connect(self.on_press)
        self.bridge.ask_bot.connect(self.on_ask_bot)
        self.bridge.ask_webhook.connect(self.on_ask_webhook)
        self.bridge.new_webhook.connect(self.on_new_webhook)
        self.bridge.hotkey_release.connect(self.on_release)
        self.bridge.other_press.connect(self.on_other_press)
        self.bridge.click.connect(self.on_click)
        self.bridge.answers_watched.connect(self._answers_watched)
        self.bridge.click_release.connect(self.on_click_release)
        self.bridge.add_window.connect(self.on_add_window)
        self.bridge.transcribed.connect(self.on_transcribed)
        self.bridge.marked_result.connect(self.on_marked_result)
        self.bridge.to_clipboard.connect(lambda t: QApplication.clipboard().setText(t))
        self.bridge.polishing.connect(lambda: self.set_status("transcribing", tr("Polishing...")))
        self.bridge.quiet_started.connect(lambda: self.set_status("ready", tr("Ready")))
        self.bridge.do_key_press.connect(self.on_do_key_press)
        self.bridge.stop_task.connect(lambda: self._stop_work(self._at_work(asking=True)))
        self.bridge.do_key_release.connect(self.on_do_key_release)
        self.bridge.live_key.connect(lambda: self.live.key())
        self.bridge.mode_changed.connect(self.on_mode_changed)
        self.bridge.error.connect(self.on_error)
        self.bridge.live_text.connect(self._on_live_text)
        self.bridge.edit_take.connect(self._on_edit_take)
        self.bridge.notify.connect(self.on_notify)
        self.bridge.capslock_done.connect(self._on_capslock_done)
        self.bridge.cancel.connect(self.cancel_recording)
        self.bridge.paste_last.connect(lambda: self.paste_last())
        self.bridge.copy_last.connect(lambda: self.copy_last())
        self.bridge.history_changed.connect(self._on_history_changed)
        self.bridge.phone_done.connect(self._on_phone_autostart)
        self.bridge.store_request.connect(self._on_store_request)
        # The workstation asks to keep this PC's dictations (store_consent.py).
        store_consent.listener = lambda kind, cfg, privacy: self.bridge.store_request.emit(kind, cfg, privacy)
        self._store_box = None
        self._capslock_lock = threading.Lock()   # one desktop change at a time
        self.focus = ForeignFocus(self)
        self._history_win = None
        # Phone access (phone_link.py): the server runs in this process and
        # outlives the "Connect phone" window.
        self.phone = phone_link.PhoneAccess(self.cfg)
        self._phone_dlg = None
        self._settings_dlg = None      # the settings while they are open (open_settings)
        self._link_dlg = None          # "Use a workstation" while it is open (open_link)
        self._spot_chooser = None      # "Put Spot on the circle" while it waits (_on_trail_paired)
        # Using a workstation (device_link.py): its network client lives as long as Dictate.
        self.link = device_link.Link(self.cfg)
        self.bridge.link_done.connect(self._on_link_started)
        QApplication.instance().aboutToQuit.connect(self.link.stop)
        QApplication.instance().aboutToQuit.connect(self._keep_spot)
        self.bridge.spot_words.connect(self._on_spot_words)
        self.last_text = ""
        self.last_raw = ""             # the last dictation as spoken: the circle of the last dictation uses it
        self._redo_text = None         # let go in that circle: the words that go again
        self._redo_since = 0.0         # since when the pointer rests on its corner
        self._redo_keep = None         # meanwhile: the place chosen before (segment, path, half)
        self._shown = None             # the place the circle showed at its last look (_pie_tick)
        self._confirmed = None         # pie_confirm: the place that counts (segment, path, half)
        self._pending = None           # meanwhile the place the pointer is on, and since when (segment, t)
        try:
            self.last_text = (history.last(self.cfg) or {}).get("text", "")
            self.last_raw = (history.last(self.cfg) or {}).get("raw", "") or self.last_text
        except Exception:
            core.log.exception("could not read the history")
        # Pie menu: the tracker runs on listener threads, the overlay on this one.
        self.tracker = pie.GestureTracker(lambda seg: self.bridge.mode_changed.emit(seg))
        self._pie = None
        self._pie_modes = []
        # Clicking while the circle is open folds it into a pill (pie.PillOverlay);
        # a click on a place of the circle picks that mode for the release.
        self._pill = None
        self._pie_open = False         # the circle is shown (or, without an overlay, the gesture runs)
        self._pie_reopened = False     # opened again from the pill: leaving it folds it back
        self._pie_lock = None          # (segment, path, half) picked by a click on the circle
        self._pill_hover_since = 0.0
        # A tile's circle (pie.TILE_*): open while the user picks in it, kept
        # while folded so the pill opens it again.
        self._tile = None              # {"name", "places", "main": the circle's places, "centre": its centre}
        self._tile_seg = None          # the tile the pointer rests on, and since when
        self._tile_since = 0.0
        # Decoding while the hotkey is held (core.start_live_take): the text
        # so far shows in a card in place of the circle while the pointer
        # rests (pie.LiveCard, _live_card_step).
        self._live_take = None
        self._live_text = ""
        self._live_card = None
        self._live_anchor = None       # where the pointer rests, and since when
        self._live_still_since = 0.0
        self._live_left_at = None      # the pointer went out of the card, when
        self._card_pick = None         # the place the release takes while the card shows
        # Spot (Brepper Trail, spot_window.py): the window, made at the first Spot.
        self._spot = None
        self._spot_take = False        # this take's words go to the Spot window (Spot picked by a click)
        self._spot_shown = ""          # the Trail of Spot's arc that window shows while the hotkey is held
        self._spot_target = None       # the Spot window had the keyboard at the press: words at its cursor
        self._trail_pairing = None     # spot_window.Pairing while signing in from the Spot window
        self._trail_list = None        # spot_window.TrailList: the Trails for Spot's arc, fetched anew
        # Spots on the page in front (page_watch.py): the watch, the sign at the browser, the window.
        self._page_watch = None
        self._page_sign = None
        self._page_win = None
        self._page_data = {}
        self._page_auto = False        # the window opened by itself, so it goes and comes with its page
        self._page_closed = set()      # pages whose window was closed by hand: their sign instead, until a restart
        self._edit_take = False        # the card was clicked: the words open in pie.EditCard at the release
        self._edit_card = None
        self._editing = None           # what the edited words need to go on (_on_edit_take)
        # The window context read when the hotkey went down (wm.WMInfo), before
        # the circle or anything else can move the focus. Filled by a thread.
        self.context = wm.WMInfo()
        self._context_thread = None
        self._marked_out = None        # the text typed over a marking (#25): no trailing space after it
        self.context_image = None    # QImage of the focused window at the hotkey press (bot_send_screenshot)
        # Windows clicked while the circle is open, each {"wid", "info", "image", "thread"}:
        # one question can carry several (on_click).
        self.sources = []
        self._press_wid = None
        self._press_title = ""
        self._shots = {}             # text -> paths of window pictures typed after it (terminal)
        self._clicks = 0
        self._last_click = 0.0           # when the last left click came (double click)
        self._last_click_at = QPoint()   # ... and where
        # When each press happened, from the listener's thread, and where the
        # pointer was on the last ticks: a busy moment of the GUI thread must
        # not turn a double click into two single ones.
        self._press_times = deque(maxlen=8)
        self._trail = deque(maxlen=40)    # (time, QPoint) of the circle's ticks
        # An area of the screen marked while the hotkey is held: a double click
        # whose second press stays down and drags (on_click, on_click_release).
        # A single press drags in the window as ever: it marks text there.
        self._press_serial = 0       # counts the left presses; a press that marks an area adds no window
        self._area_from = None       # (point, sources before, press) while the button is down
        self._area_band = None       # sources.AreaOverlay, the frame while dragging
        self._area_pending = None    # (area, press, frozen screen) until it is photographed (_take_area)
        self._area_shot = None       # the screen at the second press of a double click (_freeze_screen)
        self._area_press = -1        # the press that marked the last area
        self._strip = None           # sources.SourceStrip: the windows gathered, above the circle
        self._strip_key = None
        self._answers = []           # open answer.AnswerWindow, one per question
        self._results = []           # open windows with a result for text marked where it cannot go (#25)
        self._answer_target = None   # the answer window that had the focus when the hotkey went down
        self._ask_thread = None
        self._pie_timer = QTimer(self)
        self._pie_timer.setInterval(16)
        self._pie_timer.timeout.connect(self._pie_tick)
        # An answer window goes and comes with the window it was asked in
        # (_tie_answer): minimized with it, back when it is in front again.
        self._answer_watch = QTimer(self)
        self._answer_watch.setInterval(ANSWER_WATCH_MS)
        self._answer_watch.timeout.connect(self._watch_answers)
        self._watching_answers = False   # a lookup is on its way (in a thread: it calls other programs)
        self.key_held = False
        self.combo = False
        self.recording_active = False
        self.paused = False            # two taps on the hotkey: it does nothing until two more
        self._tap_end = 0.0            # when the last tap on the hotkey ended (0: none to pair with)
        self._double_held = False      # the hotkey is down as the second of two taps
        self._woken = False            # "Do it" was told to get ready in this recording
        self._do_key_down = False      # the key of "Do it" is down for a task (not to stop one)
        self._do_key_waits = False     # ... and nothing is recorded yet
        self._stopped_it = False       # the hotkey's press stopped a task: a tap then is no first of two
        self._tap_stops = False        # a task was at work when the key went down: a tap alone stops it, a shortcut or a dictation does not
        self._status, self._typers, self._commanding = ("ready", 0.0), [], False       # (_dictating)
        pc_place.speaking = self._dictating
        self._pause_sign = None        # pie.PillOverlay: the short sign of a pause beside the pointer
        self._pause_serial = 0
        self.listener = None
        self._target_keys = set()
        self._last_other = None
        self._typed_at = 0.0           # when a key of the keyboard last went down that is none of ours

        self.press_time = 0.0

        central = QWidget()
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        sp = theme.SPACE
        v.setContentsMargins(sp["xl"], sp["l"] + 2, sp["xl"], sp["xl"])
        v.setSpacing(sp["m"])

        header = QHBoxLayout()
        header.setSpacing(sp["s"])
        self.face = face.Face(38)                 # listens, thinks and speaks along (set_status)
        header.addWidget(self.face)
        header.addSpacing(2)
        title = QLabel("Brepper Dictate")
        title.setStyleSheet(theme.heading_css(theme.TYPE["title"], 700))
        header.addWidget(title)
        header.addStretch()
        self.phone_btn = QPushButton(tr("Connect devices"))
        self.phone_btn.clicked.connect(lambda: self.open_phone())
        header.addWidget(self.phone_btn)
        self.history_btn = QPushButton(tr("History"))
        self.history_btn.clicked.connect(lambda: self.open_history())
        header.addWidget(self.history_btn)
        self.settings_btn = QPushButton(tr("Settings"))
        self.settings_btn.clicked.connect(lambda: self.open_settings())
        header.addWidget(self.settings_btn)
        self.update_btn = QPushButton()
        self.update_btn.setDefault(True)          # the green button of the look "Tinte"
        self.update_btn.setVisible(False)
        self.update_btn.clicked.connect(lambda: self.install_update())
        v.addLayout(header)
        # The update gets a line of its own, so the header keeps its width.
        # Hidden, it takes no room (no empty row, no gap).
        v.addWidget(self.update_btn, 0, Qt.AlignmentFlag.AlignRight)
        self._build_star_box(v)
        self._build_setup_box(v)

        # A long info line wraps instead of widening the window (StatusLabel
        # for the status above it).
        self.status_label = StatusLabel(tr("Ready"))
        v.addWidget(self.status_label)

        self.info_label = QLabel()
        self.info_label.setStyleSheet(theme.caption_css())
        self.info_label.setWordWrap(True)
        self.info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        v.addWidget(self.info_label)
        v.addSpacing(sp["xs"])

        self.last_label = QLabel(tr("Last transcription:"))
        self.last_label.setStyleSheet(theme.caption_css(theme.TEXT_MUTED))
        v.addWidget(self.last_label)
        # The last dictation can be changed here and copied with the button
        # below it, at the end of the row of how text is inserted.
        self.last = QTextEdit()
        self.last.setAcceptRichText(False)
        self.last.setMaximumHeight(110)
        # The space around the text inside the field, not as padding, so
        # the scroll bar runs along the field's edge instead of in the text.
        self.last.setStyleSheet(f"QTextEdit {{ font-size: {theme.TYPE['lead']}px; padding: 0; }}"
                                f" QScrollBar:vertical {{ margin: {sp['s']}px 3px {sp['s']}px 0; }}")
        self.last.document().setDocumentMargin(sp["s"] + 2)
        v.addWidget(self.last)
        self.copy_last_btn = QPushButton(tr("Copy"))
        self.copy_last_btn.setIcon(theme.icon("copy"))
        self.copy_last_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_last_btn.clicked.connect(self._copy_last_field)

        # How the text reaches the focused window; applies to the next dictation.
        output_row = QHBoxLayout()
        self.output_label = QLabel(tr("Insert text by:"))
        output_row.addWidget(self.output_label)
        self.paste_radio = QRadioButton(tr("Paste"))
        self.type_radio = QRadioButton(tr("Type keys"))
        self.output_group = QButtonGroup(self)
        self.output_group.addButton(self.paste_radio)
        self.output_group.addButton(self.type_radio)
        (self.type_radio if self.cfg.get("output_method") == "type" else self.paste_radio).setChecked(True)
        self.paste_radio.toggled.connect(self.on_output_method_changed)
        output_row.addWidget(self.paste_radio)
        output_row.addWidget(self.type_radio)
        self.space_box = QCheckBox(tr("Space after"))
        self.space_box.setToolTip(tr("A space after each dictation, so the next one does not stick to its full stop."))
        self.space_box.setChecked(bool(self.cfg.get("trailing_space", True)))
        self.space_box.toggled.connect(self.on_trailing_space_changed)
        output_row.addWidget(self.space_box)
        output_row.addStretch()
        output_row.addWidget(self.copy_last_btn)
        v.addLayout(output_row)
        self._set_output_tooltips()

        v.addStretch()

        # Updates: in the tray menu and, for desktops without a tray, as a
        # button in this window; both only while an update is there.
        self.a_update = QAction("", self)
        self.a_update.setVisible(False)
        self.a_update.triggered.connect(self.install_update)
        self.a_check_update = QAction(tr("Check for updates"), self)
        self.a_check_update.triggered.connect(lambda: self.check_for_update(by_user=True))

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(make_tray_icon(), self)
            self.tray.setToolTip(core.APP_NAME)
            menu = QMenu()
            self.a_show = a_show = QAction(tr("Show window"), self)
            a_show.triggered.connect(self.show_window)
            self.a_polish = QAction(tr("Written text (polish)"), self)
            self.a_polish.setCheckable(True)
            self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
            self.a_polish.toggled.connect(self.on_toggle_polish)
            self.a_pause = QAction(tr("Pause (tap the hotkey twice)"), self)
            self.a_pause.setCheckable(True)
            self.a_pause.toggled.connect(self.set_paused)
            self.a_recall = QAction(tr("Recall reads along"), self)
            self.a_recall.setCheckable(True)
            self.a_recall.toggled.connect(lambda on: self._on_assist_switched({"recall_paused": not on}))
            self._refresh_recall_pause()
            self.a_live = QAction(tr("Live session"), self)
            self.a_live.setCheckable(True)
            self.a_live.triggered.connect(lambda _on: self.live.toggle())
            self.a_quit = a_quit = QAction(tr("Quit"), self)
            a_quit.triggered.connect(QApplication.quit)
            self.a_paste_last = QAction(tr("Paste last dictation"), self)
            self.a_paste_last.triggered.connect(lambda: self.paste_last(refocus=True))
            self.a_copy_last = QAction(tr("Copy last dictation"), self)
            self.a_copy_last.triggered.connect(lambda: self.copy_last())
            self.a_history = QAction(tr("History and statistics"), self)
            self.a_history.triggered.connect(lambda: self.open_history())
            self.a_talks = QAction(tr("Conversations with the bot"), self)
            self.a_talks.triggered.connect(lambda: self.open_history("conversations"))
            self.a_phone = QAction(tr("Connect devices"), self)
            self.a_phone.triggered.connect(lambda: self.open_phone())
            self.a_welcome = QAction(tr("Setup…"), self)
            self.a_welcome.triggered.connect(lambda: self.open_setup())
            self.a_setup = QAction(tr("Set up agent and circle…"), self)
            self.a_setup.triggered.connect(lambda: self.open_settings(guided=True, extras=True))
            menu.addAction(a_show)
            menu.addAction(self.a_polish)
            menu.addAction(self.a_pause)
            menu.addAction(self.a_recall)
            menu.addAction(self.a_live)
            menu.addSeparator()
            menu.addAction(self.a_paste_last)
            menu.addAction(self.a_copy_last)
            menu.addAction(self.a_history)
            menu.addAction(self.a_talks)
            menu.addAction(self.a_phone)
            menu.addAction(self.a_welcome)
            menu.addAction(self.a_setup)
            menu.addSeparator()
            menu.addAction(self.a_update)
            menu.addAction(self.a_check_update)
            menu.addAction(a_quit)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self.on_tray)
            self.tray.show()
            if not core.IS_LINUX:
                # No notify-send here: desktop notifications come from the
                # tray icon. Worker threads call core.notify, the signal
                # hops onto the GUI thread.
                core.set_notifier(lambda m, u, t: self.bridge.notify.emit(m, u, t))

        self.set_status("ready", tr("Ready"))
        self.update_info()
        self.start_listener()
        # Caps Lock gets its function back when Dictate closes (a killed
        # process skips this; the next start repairs it).
        QApplication.instance().aboutToQuit.connect(self._release_capslock)
        QApplication.instance().aboutToQuit.connect(self.phone.stop)
        QApplication.instance().aboutToQuit.connect(self.assist.stop)
        QApplication.instance().aboutToQuit.connect(self.speech_load.stop)
        QApplication.instance().aboutToQuit.connect(self.brain_load.stop)
        self.assist.apply()                 # Recall and "Do it", when switched on
        self.live = live_ui.Live(self)      # the live session; the microphone stays closed until it is started
        self.live.changed.connect(self._refresh_live)
        QApplication.instance().aboutToQuit.connect(self.live.quit)
        self.live.apply()
        self._refresh_live()
        self._preload_local_if_needed()
        self._start_polish_if_needed()

        # Updates: a look into the feed a minute after the start, then hourly
        # whether a day has passed since the last one.
        self._update = None
        self._updating = False
        self.bridge.update_checked.connect(self._on_update_checked)
        self.bridge.update_done.connect(self._on_update_done)
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(3600 * 1000)
        self._update_timer.timeout.connect(self._maybe_check_for_update)
        self._update_timer.start()
        QTimer.singleShot(60 * 1000, self._maybe_check_for_update)
        QTimer.singleShot(3000, self._start_page_watch)
        if self.cfg.get("trail_token"):
            self._trails().refresh()

        if self.cfg.get("phone_access"):
            self._start_phone_access()
        if (self.cfg.get("link") or {}).get("kind") == device_link.KIND_NET:
            threading.Thread(target=self._link_worker, name="link-start", daemon=True).start()

        self.speech_load.changed.connect(self._refresh_setup)
        self._refresh_setup()
        if not core.provider_key(self.cfg):
            QTimer.singleShot(250, self.first_run)

    # ------------------------------------------------------------------ output method
    def _set_output_tooltips(self):
        self.paste_radio.setToolTip(tr(
            "Puts the text on the clipboard, presses the paste shortcut of the focused\n"
            "window (Ctrl+Shift+V in terminals) and restores your clipboard afterwards.\n"
            "One key press for the whole text, so long dictations arrive at once.\n"
            "Works on Windows and X11; on Wayland the text is typed instead."
        ))
        self.type_radio.setToolTip(tr(
            "Sends the text as key presses, one per character. Leaves the clipboard\n"
            "alone, but long text can take seconds to arrive in some terminals."
        ))

    def on_output_method_changed(self):
        method = "type" if self.type_radio.isChecked() else "paste"
        if method != self.cfg.get("output_method"):
            self.cfg["output_method"] = method
            core.save_config(self.cfg)

    def on_trailing_space_changed(self, on):
        if bool(on) != bool(self.cfg.get("trailing_space", True)):
            self.cfg["trailing_space"] = bool(on)
            core.save_config(self.cfg)

    # ------------------------------------------------------------------ caps lock
    def _listener_is_evdev(self):
        try:
            import evdev_listener
        except Exception:
            return False
        return isinstance(self.listener, evdev_listener.Listener)

    def _apply_capslock_setting(self):
        """Caps Lock as hotkey with "disable" ticked: switch its function off in
        the desktop, but only while the evdev listener reads the raw key.
        Under the pynput fallback the hotkey would stop working altogether, so
        Caps Lock is left alone and the user told to log out and in.

        gsettings, xset and xdotool can hang, so the work runs on a worker
        thread; the result comes back through a signal."""
        wanted = self.cfg.get("key") == "caps_lock" and bool(self.cfg.get("disable_capslock", True))
        if not wanted and not self.cfg.get("capslock_managed"):
            return
        evdev_active = self._listener_is_evdev()
        notice = ""
        if wanted and not evdev_active:
            core.log.info("caps lock function kept: the listener has no direct access to the input devices")
            notice = tr("Caps Lock keeps its function until Dictate can read the input devices (log out and in again)")
        threading.Thread(target=self._capslock_worker, args=(wanted and evdev_active, notice),
                         daemon=True).start()

    def _capslock_worker(self, wanted, notice):
        with self._capslock_lock:
            try:
                managed, message = capslock.apply(wanted, bool(self.cfg.get("capslock_managed")))
            except Exception as e:
                core.log.exception("caps lock handling failed")
                managed, message = bool(self.cfg.get("capslock_managed")), f"Caps Lock: {e}"
        self.bridge.capslock_done.emit(managed, message or notice)

    def _on_capslock_done(self, managed, message):
        if message:
            core.log.warning(message)
            threading.Thread(target=core.notify, args=(message, "normal", 6000), daemon=True).start()
        if managed != bool(self.cfg.get("capslock_managed")):
            self.cfg["capslock_managed"] = managed
            core.save_config(self.cfg)

    def _release_capslock(self):
        """Give the Caps Lock function back if this app switched it off. Runs
        while the app closes, so it stays synchronous, with short timeouts."""
        if not self.cfg.get("capslock_managed"):
            return
        got_lock = self._capslock_lock.acquire(timeout=capslock.QUIT_TIMEOUT_S)
        try:
            managed, message = capslock.apply(False, True,
                                              backend=capslock.Gsettings(timeout=capslock.QUIT_TIMEOUT_S))
        finally:
            if got_lock:
                self._capslock_lock.release()
        if message:
            core.log.warning(message)
        if not managed:
            self.cfg["capslock_managed"] = False
            core.save_config(self.cfg)

    def _start_polish_if_needed(self):
        """Bring llama-server up in the background so the first polish does
        not wait for the model load. No-op when the feature is off."""
        if not self.cfg.get("polish_enabled"):
            polish.stop_server()
            return
        try:
            if polish.get_server(self.cfg) is None:
                self.set_status("error", tr("Polishing is on but not installed — open Settings"))
        except Exception as e:
            core.log.exception("could not start llama-server")
            self.on_error(tr("Polishing: {err}", err=e))

    def on_toggle_polish(self, on):
        if on and not polish.installed(self.cfg):
            # No model yet: let Settings ask whether to use a running server or
            # download one. The tray switch follows whatever gets saved there.
            self.a_polish.blockSignals(True)
            self.a_polish.setChecked(False)
            self.a_polish.blockSignals(False)
            self.show_window()
            self.open_settings(tab=SettingsDialog.TAB_POLISH)
            return
        self.cfg["polish_enabled"] = bool(on)
        core.save_config(self.cfg)
        self.update_info()
        self._start_polish_if_needed()

    def _preload_local_if_needed(self):
        """Kick off the parakeet recognizer load in the background so the first
        real dictation isn't slowed by the ~0.8s model load + warmup."""
        provider = self.cfg.get("provider")
        pdef = core.PROVIDERS.get(provider, {})
        if not pdef.get("is_local"):
            return
        try:
            import local_stt
        except ImportError:
            return
        if not local_stt.model_installed():
            return
        local_stt.preload(int(self.cfg.get("local_stt_num_threads", local_stt.DEFAULT_THREADS)))

    def first_run(self):
        """Nothing can recognise speech yet: the set-up from its beginning.
        Where the download had begun, that was agreed to: it goes on."""
        begun = False
        with contextlib.suppress(ImportError):
            import local_stt
            begun = core.PROVIDERS.get(self.cfg.get("provider"), {}).get("is_local") and local_stt.begun(self.cfg.get("model") or "")
        if begun:
            self.speech_load.start()
        self.open_setup("try" if begun else "hello")

    def open_setup(self, page="all"):
        """The set-up (welcome.py) at one of its pages; the settings where the person wants those instead."""
        import welcome
        if self._setup_dlg is not None:
            self._setup_dlg.go(page)
        if self._front_dialog():
            return
        if page == "all" and not core.provider_key(self.cfg) and not self.speech_load.busy():
            page = "hello"
        dlg = self._setup_dlg = welcome.WelcomeDialog(
            self.cfg, self._welcome_link, self._welcome_save, self, self.speech_load, self.brain_load,
            lambda: bool(self.assist.status().get("connected")), page)
        try:
            theme.run_modal(dlg)
        finally:
            self._setup_dlg = None
            self._refresh_setup()
        if dlg.choice == welcome.USE_ADVANCED:
            self.open_settings(guided=True)
        elif dlg.choice == welcome.USE_MODEL_SETTINGS:
            self.open_settings(tab=SettingsDialog.TAB_ASSIST)

    def _trying(self):
        """The set-up, while it wants to hear what is said (it is in front, on a page to try something), or None."""
        dlg = self._setup_dlg
        return dlg if dlg is not None and dlg.takes_words() else None

    def _build_setup_box(self, v):
        """A line below the header while Brepper cannot listen yet: why, and the way on."""
        self.setup_box = QFrame()
        self.setup_box.setObjectName("setupBox")
        self.setup_box.setStyleSheet(theme.card_css("QFrame#setupBox", theme.WARN_SOFT))
        row = QHBoxLayout(self.setup_box)
        row.setContentsMargins(theme.SPACE["l"], theme.SPACE["m"], theme.SPACE["l"], theme.SPACE["m"])
        self.setup_label = WrapLabel()
        self.setup_btn = QPushButton(tr("Setup…"))
        self.setup_btn.clicked.connect(lambda: self.open_setup("try" if self.speech_load.busy() else "all"))
        row.addWidget(self.setup_label, 1)
        row.addWidget(self.setup_btn)
        self.setup_box.setVisible(False)
        v.addWidget(self.setup_box)

    def _loading_text(self) -> str:
        load = self.speech_load
        return load.text if load.state in (loads.WAITING, loads.FAILED) else \
            tr("Brepper is still loading its speech recognition: {percent} %.", percent=int((load.share or 0) * 100)) if load.busy() else \
            tr("Brepper cannot listen yet: the speech recognition is missing.")

    def _refresh_setup(self):
        """GUI thread. Nothing is seen of this once speech can be recognised."""
        local = core.PROVIDERS.get(self.cfg.get("provider"), {}).get("is_local")
        missing = bool(local and not core.provider_key(self.cfg))
        self.setup_box.setVisible(missing)
        self.info_label.setVisible(not missing)
        if missing:
            self.setup_btn.setText(tr("Show") if self.speech_load.busy() else tr("Setup…"))
            self.setup_label.setText(self._loading_text())
            if self._status[0] == "ready":
                self.set_status("ready", tr("Still loading: {percent} %", percent=int((self.speech_load.share or 0) * 100))
                                if self.speech_load.busy() else tr("Not set up yet"))

    def _fetch_speech(self, say, share, stop):
        """Worker thread (loads.py)."""
        import local_stt
        local_stt.download_model(say, share, self.cfg.get("model") or "", stop)

    def _on_speech_loaded(self, ok):
        self._refresh_setup()
        if not ok:
            return
        self._select_local_model()
        self.update_info()
        self._preload_local_if_needed()
        self.set_status("ready", tr("Ready"))
        if self._setup_dlg is None:
            import welcome
            key = welcome.talk_key(self.cfg)
            core.notify(tr("Brepper is ready. Tap {key} and speak.", key=key) if self.cfg.get("mode") == "toggle" else
                        tr("Brepper is ready. Hold {key} and speak.", key=key), timeout_ms=8000)

    def _fetch_brain(self, say, share, stop):
        """The language model this computer can run itself, fetched and tried once: first on the card's own way, then on the
        general one. Worker thread (loads.py)."""
        import this_pc
        import welcome
        model, device = this_pc.text_model()
        for where in dict.fromkeys((device, "vulkan") if model else ()):
            values = welcome.brain_values(model, where)
            cfg = {**self.cfg, **values}
            polish.download_all(cfg, say, share, stop)
            say(tr("Trying it out …"))
            m = local_model._own_polish(cfg)
            try:
                if m is not None and m.chat([{"role": "user", "content": "Answer with the word: ready"}], max_tokens=8, timeout=(5, 60)).strip():
                    self._brain_values = values
                    return
            except Exception as e:  # noqa: BLE001 — then the other way
                core.log.warning("set-up: the language model does not answer (%s): %s", where, e)
        polish.stop_server()
        raise fetch.Trouble("broken", tr("The language model does not start on this computer. A service on the internet can do it instead."))

    def _on_brain_loaded(self, ok):
        if not ok:
            return
        if self._settings_dlg is not None:          # its Save would write the old choice over the new one
            QTimer.singleShot(2000, lambda: self._on_brain_loaded(True))
            return
        values = dict(self._brain_values)
        if self.cfg.get("assist_where") == "cloud":
            values.pop("assist_where", None)        # chosen meanwhile: it stays
        self._welcome_save(values)
        core.notify(tr("The language model is there. “Do it” now understands what you say in your own words."), timeout_ms=8000)

    def _on_did(self, ok, text):
        dlg = self._setup_dlg
        if dlg is not None and dlg.page() == "do":  # (the program it opened is in front now)
            text = " ".join(text.split())
            dlg.did(ok, text if len(text) <= 120 else "")

    def _hint(self, kind) -> bool:
        """May a newcomer be told this once more? Counts it."""
        left = self.cfg.get("first_days")
        if not isinstance(left, dict) or not left.get(kind):
            return False
        self.cfg["first_days"] = {**left, kind: left[kind] - 1}
        core.save_config(self.cfg)
        return True

    def _too_short(self):
        """The key was let go before a word fits: the set-up says so, and in the first days a sign at the pointer."""
        dlg = self._trying()
        if dlg is not None:
            dlg.trouble(tr("That was too short. Hold the key as long as you speak."))
        elif self._hint("hold"):
            self.assist.say(tr("Hold it a little longer"), False)

    def _nothing_heard(self, secs, peak) -> str:
        """Why no word came, for a person; worker thread."""
        import this_pc
        if secs < TOO_SHORT_S:
            return tr("That was too short. Hold the key as long as you speak.")
        if peak < SILENT_PEAK:
            return this_pc.microphone_trouble(this_pc.microphone()) or tr("I heard nothing. Speak a little louder, or closer to the microphone.")
        return tr("I heard you, but understood no words. Say it once more.")

    def _welcome_link(self, code: str) -> bool:
        """The set-up with a code: "Use a workstation" connects it, in front of the set-up."""
        dlg, self._setup_dlg = self._setup_dlg, None
        try:
            self.open_link(code)
        finally:
            self._setup_dlg = dlg
        return bool(self.cfg.get("link"))

    def _welcome_save(self, values: dict):
        """A step of the set-up is done: keep its settings and use them now."""
        self.cfg.update(values)
        core.save_config(self.cfg)
        self._select_local_model()
        self.restart_listener()
        self.update_info()
        self._preload_local_if_needed()
        if any(k.startswith(("pc_", "polish_", "assist_", "cloud_")) for k in values):
            if hasattr(self, "a_polish"):
                self.a_polish.blockSignals(True)
                self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
                self.a_polish.blockSignals(False)
            if "polish_enabled" in values:
                self._start_polish_if_needed()
            self.assist.apply()
            self.live.apply()
            self._refresh_live()
        self._refresh_setup()

    def update_info(self):
        if self.cfg.get("first_days") and not self.cfg.get("link"):     # set up as a newcomer: what to do, not what is set
            import welcome
            self.info_label.setText(" ".join([welcome.how_to_dictate(self.cfg), *([welcome.how_to_do(self.cfg)] if self.cfg.get("pc_enabled") else [])]))
            return
        mode_name = tr("Push-to-talk") if self.cfg["mode"] == "ptt" else tr("Toggle")
        thr = float(self.cfg.get("threshold", 0.0))
        thr_str = tr("     Min hold: {thr}s", thr=f"{thr:.1f}") if thr > 0 else ""
        pol = tr("     Written text: on") if self.cfg.get("polish_enabled") else ""
        # The parts of the line, set apart by dots instead of runs of spaces.
        self.info_label.setText(re.sub(r"\s{3,}", INFO_SEPARATOR, tr(
            "Mode: {mode}     Hotkey: {key}     Model: {model}{thr}{pol}",
            mode=mode_name, key=self.cfg["key"].upper(), model=self.cfg["model"], thr=thr_str, pol=pol,
        )).strip(" ·"))

    def retranslate(self):
        """The UI language changed in Settings: redo the main window's texts.
        Dialogs are built fresh each time, so they pick the language up."""
        self.setWindowTitle(core.APP_NAME)
        self.settings_btn.setText(tr("Settings"))
        self.a_check_update.setText(tr("Check for updates"))
        if self._update is not None:
            self.a_update.setText(tr("Install update to {version}", version=self._update.version))
            self.update_btn.setText(tr("Update {version}", version=self._update.version))
            self.update_btn.setToolTip(self.a_update.text())
        self.history_btn.setText(tr("History"))
        self.phone_btn.setText(tr("Connect devices"))
        if self._history_win is not None:
            self._history_win.close()
            self._history_win = None      # built again, in the new language, when next opened
        self.last_label.setText(tr("Last transcription:"))
        self._refresh_setup()
        self.output_label.setText(tr("Insert text by:"))
        self.paste_radio.setText(tr("Paste"))
        self.type_radio.setText(tr("Type keys"))
        self.copy_last_btn.setText(tr("Copy"))
        self._set_output_tooltips()
        if self.tray:
            self.a_show.setText(tr("Show window"))
            self.a_polish.setText(tr("Written text (polish)"))
            self.a_pause.setText(tr("Pause (tap the hotkey twice)"))
            self.a_paste_last.setText(tr("Paste last dictation"))
            self.a_copy_last.setText(tr("Copy last dictation"))
            self.a_history.setText(tr("History and statistics"))
            self.a_talks.setText(tr("Conversations with the bot"))
            self.a_phone.setText(tr("Connect devices"))
            self.a_setup.setText(tr("Set up agent and circle…"))
            self.a_welcome.setText(tr("Setup…"))
            self.a_quit.setText(tr("Quit"))
        if self.paused:
            self.set_status("paused", tr("Paused. Tap the hotkey twice to go on."))
        else:
            self.set_status("ready", tr("Ready"))
        self.update_info()

    # ------------------------------------------------------------------ phone
    def open_phone(self):
        """The "Connect phone" assistant; one window at a time."""
        if self._phone_dlg is not None and self._phone_dlg.isVisible():
            self._phone_dlg.raise_()
            self._phone_dlg.activateWindow()
            return
        import phone_dialog
        self._phone_dlg = phone_dialog.PhoneDialog(self.phone, on_access=self._on_phone_access, parent=self)
        self._phone_dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._phone_dlg.destroyed.connect(lambda *_: setattr(self, "_phone_dlg", None))
        self._phone_dlg.show()

    def _on_phone_access(self, port):
        """Remember whether phone access is on, and on which port, for the next start."""
        on = port is not None
        if bool(self.cfg.get("phone_access")) == on and (not on or self.cfg.get("phone_port") == port):
            return
        self.cfg["phone_access"] = on
        if on:
            self.cfg["phone_port"] = port
        core.save_config(self.cfg)

    # ------------------------------------------------------------------ workstation link
    def _link_worker(self):
        code = device_link.saved_code(self.cfg)
        try:
            base = self.link.start(code, int((self.cfg.get("link") or {}).get("local_port") or 0))
        except Exception as e:
            base = e
        self.bridge.link_done.emit(base)

    def _on_link_started(self, base):
        link = self.cfg.get("link") or {}
        if isinstance(base, Exception):
            core.log.warning("workstation link did not start: %s", base)
            self.on_notify(tr("The workstation cannot be reached right now. Open Settings → Use a "
                              "workstation to see why."), "normal", 6000)
            return
        if base.rstrip("/") != link.get("base"):
            # Another local port than last time: the settings follow it.
            port = int(base.rsplit(":", 1)[1])
            code = device_link.saved_code(self.cfg)
            switches = {k: link.get(k) for k in device_link.SWITCHES}
            self.cfg.update(device_link.presets(base, code.token, cfg=self.cfg, **switches))
            self.cfg["link"] = device_link.remember(code, base, port, switches)
            core.save_config(self.cfg)
        core.log.info("workstation link on: %s", base)

    def _front_dialog(self) -> bool:
        """The settings and "Use a workstation" block only the main window
        (theme.run_modal), so the tray menu or the circle could open one while
        the other is open, and its Save would undo the other's changes. One at
        a time: the open one comes to the front instead (True). So does "Put
        Spot on the circle" while it waits: the settings' Save would drop the
        place chosen there."""
        for dlg in (self._settings_dlg, self._link_dlg, self._spot_chooser, self._setup_dlg):
            if dlg is not None:
                dlg.showNormal()
                dlg.raise_()
                dlg.activateWindow()
                return True
        return False

    def open_link(self, code=""):
        """The "Use a workstation" window; applies what it returns. code: one
        pasted elsewhere (Settings), connected at once."""
        import link_dialog
        if self._front_dialog():
            return
        dlg = link_dialog.LinkDialog(self.cfg, self.link, self, code=code)
        self._link_dlg = dlg
        try:
            accepted = theme.run_modal(dlg) == QDialog.DialogCode.Accepted
        finally:
            self._link_dlg = None
        if not accepted or not dlg.updates:
            return
        updates = dict(dlg.updates)
        forget = updates.pop("_forget", False)
        self.cfg.update(updates)
        if self.cfg.get("link") is None:
            self.cfg.pop("link", None)
        core.save_config(self.cfg)
        if forget:
            threading.Thread(target=self.link.forget, name="link-forget", daemon=True).start()
        self.update_info()
        self.restart_listener()
        if hasattr(self, "a_polish"):
            self.a_polish.blockSignals(True)
            self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
            self.a_polish.blockSignals(False)
        self._start_polish_if_needed()

    def _start_phone_access(self):
        threading.Thread(target=self._phone_autostart_worker, daemon=True).start()

    def _phone_autostart_worker(self):
        """At login Tailscale may still be coming up: try for a few minutes
        before telling anyone."""
        r = None
        for attempt in range(PHONE_START_TRIES):
            r = self.phone.ensure()
            if r.ok or r.code not in ("tailscale", "stopped", "selfcheck", "serve", "net"):
                break
            time.sleep(PHONE_RETRY_S)
        self.bridge.phone_done.emit(r)

    def _on_phone_autostart(self, r):
        if r is None:
            return
        if r.ok:
            self._on_phone_access(r.port)
            return
        core.log.warning("phone access did not start: %s %s", r.code, r.detail)
        if self._phone_dlg is None:
            self.on_notify(tr("Phone access is not working right now. Open \"Connect devices\" to see why."),
                           "normal", 6000)

    def open_settings(self, tab=0, guided=False, extras=False):
        if self._front_dialog():
            return
        dlg = SettingsDialog(self.cfg, self)
        if guided:
            dlg.start_guided(extras=extras)
        else:
            dlg.tabs.setCurrentIndex(tab)
        dlg.polish_source_ready.connect(self._on_polish_source_ready)
        dlg.bot_ready.connect(self._on_bot_ready)
        dlg.trail_ready.connect(self._on_trail_ready)
        dlg.assist_switched.connect(self._on_assist_switched)
        self._settings_dlg = dlg
        try:
            accepted = theme.run_modal(dlg) == QDialog.DialogCode.Accepted
        finally:
            self._settings_dlg = None
        if accepted:
            old_lang = i18n.language()
            new = dlg.values()
            self.cfg.update(new)
            core.save_config(self.cfg)
            self._select_local_model()
            if not history.enabled(self.cfg):
                history.clear()
                self._on_history_changed()
            i18n.set_language(self.cfg.get("ui_language", "auto"))
            if i18n.language() != old_lang:
                install_qt_translation()
                self.retranslate()
            self.restart_listener()
            self.update_info()
            self._preload_local_if_needed()
            if hasattr(self, "a_polish"):
                self.a_polish.blockSignals(True)
                self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
                self.a_polish.blockSignals(False)
            self._start_polish_if_needed()
            self._start_page_watch()
            self.assist.apply()
            self.live.apply()
            self._refresh_live()
            self._refresh_recall_pause()
            self._refresh_setup()
            if dlg.want_link:
                QTimer.singleShot(0, lambda: self.open_link(dlg.link_code))
            elif dlg.want_setup:
                QTimer.singleShot(0, self.open_setup)

    def _on_assist_switched(self, values):
        """Recall or "Do it" switched, or Recall paused (settings,
        tray): kept and done at once."""
        self.cfg.update(values)
        core.save_config(self.cfg)
        core.log.info("recall/pc: %s", ", ".join(f"{k} {v}" for k, v in values.items()))
        self.assist.apply()
        self.live.apply()
        self._refresh_live()
        self._refresh_recall_pause()

    def _refresh_live(self):
        """The tray's "Live session": there while it is switched on in the settings, ticked while it runs."""
        a = getattr(self, "a_live", None)
        if a is not None:
            a.setVisible(bool(self.cfg.get("live_enabled")))
            a.setChecked(self.live.on and not self.live.session.always)

    def _refresh_recall_pause(self):
        """The tray's "Recall reads along": there while Recall is on."""
        a = getattr(self, "a_recall", None)
        if a is None:
            return
        a.setVisible(bool(self.cfg.get("recall_enabled")))
        a.blockSignals(True)
        a.setChecked(not self.cfg.get("recall_paused"))
        a.blockSignals(False)

    def _on_bot_ready(self, values):
        """A bot passed the connection test in the settings: keep it now."""
        self.cfg.update(values)
        core.save_config(self.cfg)

    def _on_polish_source_ready(self, values):
        """The settings dialog found a working model source: save it and the
        written-text switch now, so the circle works without pressing Save."""
        self.cfg.update(values)
        core.save_config(self.cfg)
        if hasattr(self, "a_polish"):
            self.a_polish.blockSignals(True)
            self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
            self.a_polish.blockSignals(False)
        self.update_info()
        self._start_polish_if_needed()

    def start_listener(self):
        keys = core.KEY_MAP.get(self.cfg["key"])
        if not keys:
            return
        self._target_keys = set(keys)
        paste_keys = core.KEY_MAP.get(self.cfg.get("paste_last_key") or "", set())
        copy_keys = core.KEY_MAP.get(self.cfg.get("copy_last_key") or "", set())
        # The key of "Do it" (do_key): what is said with it held goes there.
        # Asked at each press whether it is on: the settings switch it at once.
        do_keys = set(core.KEY_MAP.get(self.cfg.get("do_key") or "", set()))
        if not do_keys < self._target_keys:         # one Ctrl key of the two is "Do it" while that is on, the other one dictates
            do_keys -= self._target_keys

        live_keys = set(core.KEY_MAP.get(self.cfg.get("live_key") or "", set())) - self._target_keys - do_keys

        # injected: a key sent by a program, above all our own Ctrl+V when pasting.
        def on_press(k, injected=False):
            if injected:
                return
            pc_place.touched(k, k in do_keys or k in self._target_keys)      # the person, not a program: "Do it" waits for their pauses
            if k == ESC and self.cfg.get("pc_enabled") and not self.recorder.recording and pc_place.esc_alone():
                self.bridge.stop_task.emit()
            if k in live_keys and self.cfg.get("live_enabled"):
                self.bridge.live_key.emit()
                return
            if k in do_keys and self.cfg.get("pc_enabled"):
                self.bridge.do_key_press.emit()
                return
            try:
                what = route_key(k, self._target_keys, self.recorder.recording, self.tracker.active,
                                 paste_keys, copy_keys)
                if what == "hotkey":
                    self.bridge.hotkey_press.emit()
                elif what == "cancel":
                    self.bridge.cancel.emit()
                elif what == "tolerated":
                    return   # Super / Shift alone, e.g. from the Copilot macro: not a cancel
                elif what == "arrow":
                    # Picks a pie-menu mode instead of cancelling the recording.
                    self.tracker.set_segment(pie.segment_for_arrow(ARROW_KEYS[k], self.tracker.n))
                elif what == "click":
                    self._press_times.append(time.monotonic())
                    self.bridge.click.emit()
                elif what == "add_window":
                    self.bridge.add_window.emit()
                elif what == "paste_last":
                    self.bridge.paste_last.emit()
                elif what == "copy_last":
                    self.bridge.copy_last.emit()
                else:
                    self._last_other = k
                    if not is_mouse(k):
                        self._typed_at = time.monotonic()
                    self.bridge.other_press.emit()
            except Exception:
                pass

        def on_release(k, injected=False):
            if injected:
                return
            if k in do_keys and (self.cfg.get("pc_enabled") or self._do_key_down):
                self.bridge.do_key_release.emit()
                return
            try:
                if k in self._target_keys:
                    self.bridge.hotkey_release.emit()
                elif self.recorder.recording and is_left_click(k):
                    self.bridge.click_release.emit()
            except Exception:
                pass

        def on_move(kind, a, b):
            if kind == "abs":
                self.tracker.abs_move(a, b)
            else:
                self.tracker.rel_move(a, b)

        self.listener = _make_listener(on_press, on_release, on_move,
                                       swallow_esc=lambda: self.recorder.recording)
        self._apply_capslock_setting()

    def restart_listener(self):
        if self.listener:
            self.listener.stop()
            self.listener = None
        self.key_held = False
        self.combo = False
        self.recording_active = False
        self.start_listener()

    def on_press(self):
        if self.key_held:
            return
        at_work = self._at_work()
        if at_work and self._own_key(at_work):
            return                   # one of the keys "Do it" presses
        self._tap_stops = bool(at_work) and self._goes_on() and self.cfg["mode"] == "ptt"
        if at_work and self._goes_on():      # (a lesson waits for them, and for what they say to it)
            at_work = []             # it goes on behind a Ctrl+C or a dictation into another window; a tap alone stops it (on_release)
        self._stop_work(at_work)     # a tap only stops it; held on, what is said comes next
        at_work = at_work or self.assist.quiet()     # so it is with what is being read aloud
        if at_work and self.cfg["mode"] != "ptt":
            return                   # there a press alone would begin a recording
        now = time.monotonic()
        second_tap = bool(self._tap_end) and now - self._tap_end <= DOUBLE_TAP_S
        self._tap_end = 0.0
        self._stopped_it = bool(at_work)
        self.key_held = True
        self.combo = False
        self.press_time = now
        self._double_held = second_tap
        if second_tap:
            # Two taps on the hotkey: Brepper pauses, or goes on. What the
            # first tap started (toggle: a recording) goes.
            if self.recording_active or self.recorder.recording:
                self._pie_stop()
                self._discard_take()
                self.recording_active = False
            self.set_paused(not self.paused)
            return
        if self.paused:
            self._clicks = 0
            return       # the key counts only toward the two taps that end the pause
        if self.cfg["mode"] == "ptt" or not self.recording_active:
            self._open_ear()
            self.sources, self._clicks = [], 0
            self._last_click = 0.0
            self._press_wid = self._active_wid()
            self._press_title = self._active_title()
            if self._pie is not None:
                self._pie.badge = 0
            # Pressed in an answer window: a follow-up there, and Brepper's own
            # window is no picture worth sending along.
            self._answer_target = self._focused_answer()
            # Pressed in the Spot window: the words go in at its cursor.
            self._spot_take = False
            self._spot_target = next((w for w in (self._spot, self._page_win)
                                      if w is not None and w.wants_dictation()), None)
            self._grab_window()
            self._capture_context()
        if self.cfg["mode"] == "ptt":
            if self.start_recording():
                self.recording_active = True
                self._take_start()
        else:
            # Toggle: the circle shows from the first press until the second,
            # which takes the place the pointer moved to.
            if self.recording_active:
                self.stop_and_transcribe(self._pie_stop())
                self.recording_active = False
            elif self.start_recording():
                self.recording_active = True
                self._take_start()

    def _take_start(self):
        """The take began: the circle around the pointer. With the Spot
        window in front the words go in at its cursor; no circle then."""
        if self._spot_target is not None:
            self._spot_target.dictation_start()
            return
        self._pie_start()

    # ------------------------------------------------------------------ Spot (Brepper Trail)
    def _spot_window(self):
        if self._spot is None:
            import spot_window
            self._spot = spot_window.SpotWindow(self.cfg, save_cfg=lambda: core.save_config(self.cfg))
            self._spot.sign_in_requested.connect(self._spot_sign_in)
            self._spot.posted.connect(self._on_spot_posted)
        return self._spot

    def _spot_page(self):
        """The address and title of the window the hotkey was pressed in
        (read at the press, wm.py; its lookup may still run for a moment)."""
        t = self._context_thread
        if t is not None and t.is_alive():
            t.join(0.3)
        info = self.context or wm.WMInfo()
        return info.url, info.window_title

    def _open_spot_live(self):
        """Spot picked while the hotkey is held: its window now, without the
        keyboard (the browser keeps it, so its address can still be read),
        the words as they are heard."""
        self._spot_take = True
        self._spot_shown = ""
        url, title = self._spot_page()
        spot = self._spot_window()
        spot.begin(url, title, at=QCursor.pos(), live=True)
        spot.started = self.press_time
        if self._live_text:
            spot.set_live(self._live_text)
        core.log.info("Spot window opened during the take (%s)", "address known" if url else "no address yet")

    def _spot_follow_lock(self):
        """A place picked by a click (or an arrow key) while folded: Spot
        opens its window at once, on the Trail of the piece clicked; another
        place closes the one this take opened."""
        mode = self._chosen(*(self._pie_lock or (None, [], None)))
        if pie.is_spot(mode):
            if not self._spot_take:
                self._open_spot_live()
            self._spot_aim(mode, picked=True)
        elif self._spot_take:
            self._spot_take = False
            if self._spot is not None:
                self._spot.cancel_take()

    def _spot_follow(self):
        """The Spot window open for this take shows the Trail a release now
        would post into: the piece of Spot's arc the pointer is on (in the
        circle opened again from the pill), or the one clicked before."""
        if self._spot_take and self._spot is not None:
            mode = self._chosen(*self._release_place(QCursor.pos()))
            if pie.is_spot(mode):
                self._spot_aim(mode)

    def _spot_aim(self, mode, picked=False):
        """The Spot window on the Trail of the piece of Spot's arc in mode:
        picked (a click, an arrow key, the release) it is the one used last
        from now on, else only shown. No piece, or "More …": once another
        was shown, the window's own Trail (the one used last) is back."""
        slug = pie.trail_of(mode)
        if slug and slug != pie.MORE_TRAILS:
            (self._spot.choose_trail if picked else self._spot.show_trail)(slug)
            self._spot_shown = slug
        elif self._spot_shown:
            self._spot.show_trail(self._spot.usual_trail())
            self._spot_shown = ""

    def _spot_words(self, raw, secs, ctx):
        """Let go on Spot: the page's address (copied from the address bar
        while the browser is still in front, as for an agent), and the words
        to the Spot window, with the draft Brepper Online kept of this take
        (none for the last dictation again). Worker thread: the take's own."""
        self._copy_address(force=True)
        self._spot_address()
        info = self.context or wm.WMInfo()
        draft = core.trail_draft()
        self.bridge.spot_words.emit(raw, float(secs), info.url, info.window_title, draft.get("id") or "",
                                    draft.get("text") or "")
        self._remember(raw, raw, secs, ctx, "Spot")

    def _spot_address(self):
        """Windows, signed out of Trail: the page's address was not read at
        the press (_capture_context). Read it now that Spot is picked, while
        the window the hotkey was pressed in is still in front; the Spot
        window takes it with the words (SpotWindow.finish). Worker thread."""
        import trail_client
        t = self._context_thread
        if t is not None and t.is_alive():
            t.join(1.0)
        info = self.context
        if not core.IS_WINDOWS or info is None or info.url or trail_client.signed_in(self.cfg):
            return
        try:
            now = wm.get_backend().get_info(deep=True)
        except Exception:
            core.log.exception("reading the page's address for Spot")
            return
        # Another window in front by now (the pointer went on through other windows): not that page.
        if now.url and now.window_title == info.window_title and self.context is info:
            self.context = replace(info, url=now.url, url_source=now.url_source)

    def _on_spot_words(self, raw, secs, url, title, draft_id, draft_text):
        self._spot_take = False
        spot = self._spot_window()
        if not spot.live and not spot.isVisible():
            spot.begin(url, title, at=QCursor.pos(), live=True)
        spot.finish(raw, secs, url, title, draft_id, draft_text)
        self.last_text = raw
        self.set_status("ready", tr("Ready"))

    def _keep_spot(self):
        """Quitting: a Spot not posted yet is kept for the next one."""
        if self._spot is not None:
            self._spot.save_draft()

    def _spot_sign_in(self):
        """ "Sign in" in the Spot window: pairing in the browser; its text stays."""
        import spot_window
        import trail_client
        if self._trail_pairing is None:
            self._trail_pairing = spot_window.Pairing(self)
            self._trail_pairing.done.connect(self._on_trail_paired)
            self._trail_pairing.failed.connect(lambda msg: self._spot is not None and self._spot.sign_in_failed(msg))
        self._trail_pairing.start(trail_client.base_url(self.cfg))

    def _on_trail_paired(self, got):
        """Signed in from the Spot window: kept at once, and where Spot goes on
        the circle asked when that is due (Settings > Trail offers it again).
        With the settings open they take it: they show the sign-in, and their
        Save would undo a circle changed behind them."""
        if self._settings_dlg is not None:
            self._settings_dlg.trail_paired(got)
            return
        values = {"trail_token": got.get("device_token") or "",
                  "trail_handle": (got.get("me") or {}).get("handle") or ""}
        due = spot_offer_due(dict(self.cfg, **values), pie.has_spot(self.cfg))
        if due:
            values["trail_spot_offered"] = True
        self._on_trail_ready(values)
        if not due:
            return
        parent = self._spot if self._spot is not None and self._spot.isVisible() else self
        dlg = SpotPlaceDialog(pie.circle_places(self.cfg, pie.slot_ids(self.cfg)), True, parent)
        dlg.accepted.connect(lambda: self._put_spot(dlg.place()))
        dlg.finished.connect(self._spot_chooser_gone)
        self._spot_chooser = dlg
        dlg.open()

    def _spot_chooser_gone(self, _result):
        self._spot_chooser = None

    def _put_spot(self, place):
        """Spot onto a place of the circle, saved as the circle editor saves a
        drop there: every place written out, the one place changed. With the
        settings open, into their editor instead: their Save writes the circle."""
        if self._settings_dlg is not None:
            self._settings_dlg.put_spot(place)
            return
        self.cfg["pie_slots"] = pie.drop(pie.slot_ids(self.cfg), pie.SPOT_ID, place)
        core.save_config(self.cfg)

    def _on_trail_ready(self, values):
        """Signed in to Trail, or out (Settings > Trail, the Spot window): kept at once."""
        self.cfg.update(values)
        core.save_config(self.cfg)
        core.log.info("trail: %s", "signed in" if values.get("trail_token") else "signed out")
        if values.get("trail_token"):
            self._trails().refresh()
        else:
            import trail_client
            trail_client.forget_trails()        # Spot's arc offers no Trails signed out
        if self._spot is not None:
            self._spot.account_changed()
        self._start_page_watch()

    def _trails(self):
        """The Trails for Spot's arc, fetched in the background (spot_window.TrailList)."""
        if self._trail_list is None:
            import spot_window
            self._trail_list = spot_window.TrailList(self.cfg, parent=self)
        return self._trail_list

    # ------------------------------------------------------------------ Spots on the page in front
    def _start_page_watch(self):
        """On or off as signed in and set (Settings > Trail); see page_watch.py."""
        if self._page_watch is None:
            if not (wm.get_backend().can_watch and self.cfg.get("trail_token")):
                return
            import page_watch
            self._page_watch = page_watch.PageWatch(self.cfg, parent=self)
            self._page_watch.found.connect(self._on_page_spots)
            self._page_watch.moved.connect(self._on_page_moved)
            self._page_watch.gone.connect(self._on_page_gone)
        self._page_watch.update()

    def _on_page_spots(self, data):
        self._page_data = data
        win = self._page_win
        # A reply begun on another page is not thrown away for this one: its sign instead.
        replying_elsewhere = (win is not None and win.isVisible() and win.replying()
                              and win.data.get("key") != data.get("key"))
        if self.cfg.get("trail_page_open") and data.get("key") not in self._page_closed and not replying_elsewhere:
            self._open_page_spots(focus=False)
            return
        self._page_left()
        self._show_page_sign(data)

    def _show_page_sign(self, data):
        import page_watch
        if self._page_sign is None:
            self._page_sign = page_watch.PageSign()
            self._page_sign.opened.connect(self._open_page_spots)
            self._page_sign.closed.connect(lambda: self._page_watch is not None and self._page_watch.dismiss())
        self._page_sign.show_for(data)

    def _on_page_moved(self, front):
        if self._page_sign is not None and self._page_sign.isVisible():
            self._page_sign.place(front)

    def _on_page_gone(self):
        if self._page_sign is not None:
            self._page_sign.hide()
        self._page_left()

    def _page_left(self):
        """The window that opened by itself goes with its page, and comes back with it
        (_on_page_spots); one opened from the sign stays, and so does a reply under way."""
        win = self._page_win
        if win is not None and self._page_auto and win.isVisible() and not win.replying():
            win.hide()

    def _open_page_spots(self, focus=True):
        """focus: False when it opens by itself (Settings > Trail > Open them right away)."""
        import page_watch
        if self._page_sign is not None:
            self._page_sign.hide()
        if not self._page_data:
            return
        if self._page_win is None:
            self._page_win = page_watch.PageSpotsWindow(self.cfg)
            self._page_win.new_spot.connect(self._page_new_spot)
            self._page_win.replied.connect(lambda key: self._page_watch is not None and self._page_watch.forget(key))
            self._page_win.closed.connect(self._on_page_spots_closed)
        self._page_auto = not focus
        self._page_win.show_page(self._page_data, near=self._page_data.get("front"), focus=focus)

    def _on_page_spots_closed(self, key):
        """Closed by hand: not by itself again for this page until Brepper restarts. While the
        page is in front, its sign keeps the Spots one click away."""
        self._page_closed.add(key)
        if self._page_watch is not None and self._page_watch.shown_key == key == self._page_data.get("key"):
            self._show_page_sign(self._page_data)

    def _on_spot_posted(self, _url):
        """A Spot or a reply went out: the list of pages, and the Spots window when it is open."""
        if self._page_watch is not None:
            self._page_watch.refresh_index()
        if self._page_win is not None and self._page_win.isVisible():
            self._page_win.refresh()

    def _page_new_spot(self, url, title):
        """"New Spot on this page" in the Spots window: the Spot window, ready to type or speak."""
        spot = self._spot_window()
        spot.begin(url, title, at=QCursor.pos(), live=False)
        spot.activateWindow()
        spot.text.setFocus()

    def _make_client(self, backend, reasoning, model="", allow_once=(), own=False):
        """The client that streams one turn from an agent: the bot service,
        Claude Code or Pi. Claude without internet is refused at once. own:
        Claude Code with the user's own setup (their skills), whatever the
        setting, for an entry made from one of its skills."""
        if backend == "claude":
            import claude_code
            if not claude_code.reachable():
                raise RuntimeError(tr("No internet connection. Claude Code needs one; ask again once "
                                      "you are online, or ask your local bot."))
            cfg = dict(self.cfg, claude_code_own_setup=True) if own else self.cfg
            return claude_code.ClaudeCodeClient(cfg, reasoning, model, allow_once)
        if backend == "pi":
            import pi_agent
            return pi_agent.PiClient(self.cfg, reasoning, model)
        return bot.BotClient(self.cfg.get("bot_url") or "", self.cfg.get("bot_key") or "",
                             self.cfg.get("bot_model") or "", reasoning)

    def _agent_text(self, backend, reasoning, model, task, raw, own=False, pictures=None) -> str:
        """A mode typed straight in: the agent's whole answer to the mode's
        instructions and the words, as text (its steps and cards are not typed).
        pictures: (picture of the window at the press, windows gathered by
        double click) from _agent_pictures; they go along as in the answer
        window. Worker thread."""
        send_context = self.cfg.get("bot_send_context", True)
        info = self.context if send_context else None
        image, more = pictures or (None, [])
        if info is not None and info.selection.strip():
            image = None        # text marked: that is what it is about, not the whole window
        extra = []
        for s in more:
            if s.get("thread") is not None:
                s["thread"].join(2)
            extra.append((s["info"] if send_context else wm.WMInfo(),
                          jpeg_of(s["image"]) if s.get("image") is not None else b""))
        if image is not None or extra:
            core.log.info("entry for %s: picture of the window %s, %d gathered", backend,
                          "yes" if image is not None else "no", len(extra))
        client = self._make_client(backend, reasoning, model, own=own)
        messages = bot.build_messages(task_question(task, raw), info,
                                      jpeg_of(image) if image is not None else b"", more=extra)
        pieces = []
        for p in client.stream(messages):
            if isinstance(p, str):
                pieces.append(p)
            elif isinstance(p, bot.Approval):
                # Typed straight in, there is no window to ask in: no at once, instead
                # of the typing waiting until Hermes gives up on its question.
                client.answer_approval(p.fields(), "deny")
                core.notify(tr("Hermes wanted to run something and was told no: typed entries cannot ask. "
                               "Ask in the answer window to allow it."), urgency="normal", timeout_ms=6000)
        text = "".join(pieces).strip()
        if not text:
            raise RuntimeError(tr("empty answer"))
        return text

    def _copy_address(self, force=False):
        """A browser on X11 whose address the accessibility layer did not give:
        copied out of its address bar for the agent (address_copy.py), while the
        window the hotkey was pressed in is still in front. force: for a Spot,
        whose page is its address, whatever the bot may see. Worker thread."""
        info = self.context
        if info is None or not (force or self.cfg.get("bot_send_context", True)) or not address_copy.possible(info):
            return
        url = address_copy.copy_url(self._press_wid)
        if url and self.context is info:           # not pressed again meanwhile
            self.context = replace(info, url=url, url_source="copied")

    def _run_quietly(self, backend, reasoning, model, task, raw, own, mode_name, secs, ctx, pictures=None):
        """An entry whose answer is not wanted (a note, a switch at home): the
        agent does it in the background, a short message says it is done.
        The words go into the history either way, so a failed one is not lost.
        Worker thread."""
        self.bridge.quiet_started.emit()
        name = mode_name or tr("Entry")
        t1 = time.monotonic()
        try:
            answer_text = self._agent_text(backend, reasoning, model, task, raw, own, pictures)
        except Exception as e:
            core.log.warning("quiet entry for %s failed after %.1fs: %s", backend, time.monotonic() - t1, e)
            kept = tr(" Your words are in the history.") if history.enabled(self.cfg) else ""
            core.notify(tr("{entry}: {agent} did not do it ({err}).", entry=name, agent=backend, err=str(e)[:120]) + kept,
                        urgency="normal", timeout_ms=8000)
            self._remember(raw, raw, secs, ctx, mode_name)
            return
        core.log.info("%s did a quiet entry in %.1fs: %d -> %d chars (%s)", backend, time.monotonic() - t1,
                      len(raw), len(answer_text), mode_name)
        first = next((line.strip() for line in answer_text.splitlines() if line.strip()), "")
        if len(first) > 140:
            first = first[:139].rstrip() + "…"
        core.notify(tr("{entry}: done.", entry=name) + (" " + first if first else ""), urgency="low", timeout_ms=4000)
        self._remember(raw, raw, secs, ctx, mode_name)

    def _send_webhook(self, mode, raw, secs, ctx):
        """An entry for a webhook (webhook.py): the words and the window they
        were said in go to its address. Its reply comes back as the entry
        says: in the answer window, typed in, or as a short message. Worker
        thread."""
        import webhook
        output = mode.get("output") or pie.OUT_WINDOW
        if output == pie.OUT_WINDOW:
            self.bridge.ask_webhook.emit(raw, dict(mode))
            return
        name = mode.get("name") or tr("Entry")
        url = mode.get("webhook") or ""
        host = webhook.host_of(url)
        (self.bridge.quiet_started if output == pie.OUT_QUIET else self.bridge.polishing).emit()
        info = self.context if self.cfg.get("bot_send_context", True) else None
        t1 = time.monotonic()
        try:
            text = webhook.send(url, webhook.payload(raw, name, mode.get("instructions", ""), info,
                                                     conversations.new_id()))
        except Exception as e:
            core.log.warning("webhook entry %s (%s) failed after %.1fs: %s", name, host, time.monotonic() - t1, e)
            if output == pie.OUT_TYPE:
                core.notify(tr("Typed as spoken: {agent} did not answer ({err})", agent=name, err=str(e)[:120]),
                            urgency="normal", timeout_ms=5000)
                self.bridge.transcribed.emit(raw, raw, name)
            else:
                kept = tr(" Your words are in the history.") if history.enabled(self.cfg) else ""
                core.notify(tr("{entry}: {agent} did not do it ({err}).", entry=name, agent=host, err=str(e)[:120])
                            + kept, urgency="normal", timeout_ms=8000)
            self._remember(raw, raw, secs, ctx, name)
            return
        core.log.info("webhook entry %s (%s) answered in %.1fs: %d -> %d chars", name, host,
                      time.monotonic() - t1, len(raw), len(text))
        if output == pie.OUT_TYPE and text:
            self.bridge.transcribed.emit(text, raw, name)
            self._remember(text, raw, secs, ctx, name)
            return
        if output == pie.OUT_TYPE:
            self.bridge.quiet_started.emit()      # nothing to type: ready again
            core.notify(tr("{entry}: sent. No text came back to type.", entry=name), urgency="low", timeout_ms=4000)
        else:
            first = next((line.strip() for line in text.splitlines() if line.strip()), "")
            if len(first) > 140:
                first = first[:139].rstrip() + "…"
            words = raw.strip() if len(raw.strip()) <= 140 else raw.strip()[:139].rstrip() + "…"
            if first:
                note = tr("{entry}: done.", entry=name) + " " + first
            elif words:
                # Nothing came back (Home Assistant never answers): what was
                # heard shows, so a word heard wrong is seen at once.
                note = tr("{entry}: sent \"{words}\".", entry=name, words=words)
            else:
                note = tr("{entry}: sent.", entry=name)
            core.notify(note, urgency="low", timeout_ms=4000)
        if raw:
            self._remember(raw, raw, secs, ctx, name)

    def on_ask_webhook(self, words, mode):
        """An entry for a webhook whose reply comes into the answer window:
        a window of its own, its follow-ups go to the same webhook with the
        same session_id. GUI thread."""
        self.set_status("ready", tr("Ready"))
        self._answer_target = None
        win = self._new_answer_window("webhook", "", mode.get("name") or "")
        self._tie_answer(win, self._press_wid, self._press_title, getattr(self.context, "app_name", ""))
        info = self.context
        win.conversation = self._new_conversation(win, words, info)
        win.webhook_info = info if self.cfg.get("bot_send_context", True) else None
        win.webhook_task = mode.get("instructions", "")
        win.show_at(self._free_answer_spot(QCursor.pos(), win), words, info)
        core.log.info("webhook entry %s: answer window", mode.get("name"))
        self._ask(win, words, "", task=win.webhook_task)

    def _new_conversation(self, win, question, info) -> dict:
        """What is kept of a new conversation (conversations.py)."""
        return {"id": conversations.new_id(), "started": datetime.now().isoformat(timespec="seconds"),
                "backend": win.backend, "model": win.model, "reasoning": win.reasoning,
                "question": question, "app": getattr(info, "app_name", "") or "",
                "title": getattr(info, "window_title", "") or "", "url": getattr(info, "url", "") or ""}

    def _webhook_client(self, win):
        """The client for a turn of a webhook conversation: the entry it was
        started with (its name is the conversation's model), as it is set now."""
        import webhook
        name = getattr(win, "model", "")
        mode = next((m for m in pie.modes_for(self.cfg) if m.get("name") == name and m.get("target") == "webhook"),
                    None)
        if mode is None or not webhook.valid_url(mode.get("webhook")):
            raise RuntimeError(tr("The entry \"{entry}\" no longer sends to a webhook.", entry=name))
        conv = getattr(win, "conversation", None) or {}
        info = getattr(win, "webhook_info", None)
        if info is None and self.cfg.get("bot_send_context", True):
            info = wm.WMInfo(app_name=conv.get("app", ""), window_title=conv.get("title", ""), url=conv.get("url", ""))
        return webhook.WebhookClient(mode["webhook"], name, getattr(win, "webhook_task", mode.get("instructions", "")),
                                     info, conv.get("id", ""))

    def on_ask_bot(self, question, reasoning="", picture=True, backend="bot", model="", task="", own=False):
        """Show the answer window at the pointer and stream the bot's answer
        into it. The context is the window read when the hotkey went down.
        Asked while an answer window had the focus, it is a follow-up there.
        backend: "bot" (the bot service set up in Settings), "claude" (the
        user's own Claude Code, claude_code.py) or "pi" (their own Pi,
        pi_agent.py); a conversation stays with
        the one it started with, and Claude with the model chosen on the
        circle (model; "" for the setting's)."""
        self.set_status("ready", tr("Ready"))
        target, self._answer_target = self._answer_target, None
        assist = backend in assist_ui.BACKENDS
        if backend == "pc" and any(w.said(question) for w in reversed(self._answers) if not w.gone):
            return                                # "Yes" or "no" to what "Do it" asked before a step
        if target is None and backend == "pc":
            target = self._goes_on_in(question)
            if target is not None and target.backend == "recall":
                backend = "recall"
            elif target is not None:
                target.front = self._press_wid        # they may be in another window by now
        if (target is not None and not target.gone
                and (backend == target.backend if assist or target.backend in assist_ui.BACKENDS else True)):
            self._keep_sources_for(target, picture)
            if target.busy():
                target.queue(question)            # its answer is still coming: the question goes right after
            else:
                self._ask(target, question, reasoning or target.reasoning, follow_up=True)
            return
        if assist:                                 # spoken one after the other: answered ones would pile up
            for w in [w for w in self._answers if w.backend in assist_ui.BACKENDS and not w.gone and not getattr(w, "parked", "") and w.over()]:
                w.close()
        # Every question its own window; the earlier ones stay and keep streaming.
        win = self._new_answer_window(backend, reasoning, model)
        win.own_setup = own                        # follow-ups too: the same setup, the same skill
        if assist:
            # It opens other pages and programs: the window stays, whatever is in front.
            win.front = self._press_wid
            win.quiet = win.can_stop = backend == "pc"
            self.sources = []
            info = self.context
            win.conversation = self._new_conversation(win, question, info)
            win.show_at(self._free_answer_spot(QCursor.pos(), win), question, info if backend == "pc" else None)
            core.log.info("asks %s", backend)
            self._ask(win, question, "", context=info if backend == "pc" else None)
            return
        self._tie_answer(win, self._press_wid, self._press_title, getattr(self.context, "app_name", ""))
        info = self.context
        win.conversation = self._new_conversation(win, question, info)
        win.show_at(self._free_answer_spot(QCursor.pos(), win), question, self.context)
        context = self.context if self.cfg.get("bot_send_context", True) else None
        # Text marked in the window: the question is about that text, and the
        # picture of the whole window would only draw the answer away from it.
        marked = len(context.selection.strip()) if context is not None else 0
        image = self.context_image if self.cfg.get("bot_send_screenshot") and picture and not marked else None
        more = [dict(s, image=source_picture(s, self.cfg, picture)) for s in self.sources]
        if more:
            # Windows double-clicked: the question is about them; the one at
            # the press goes only when it was double-clicked as well.
            context, image, marked = None, None, 0
            for s in more:                 # their titles, for the row of windows in the answer
                if s.get("thread") is not None:
                    s["thread"].join(0.3)
            # The row shows the pictures that went to the bot, and only those.
            win._set_sources([(s.get("image"), *source_heading(s)) for s in more])
            win._refit_later()
        elif image is not None:
            # The picture of the window asked in goes along: shown at once, so
            # the user sees it was taken.
            win._set_sources([(image, *answer.window_heading(self.context))])
            win._refit_later()
        self.sources = []
        core.log.info("asks %s: marked text %d chars, picture %s, %d more windows", win.backend, marked,
                      "yes" if image is not None else "no", len(more))
        self._ask(win, question, win.reasoning, context=context, image=image, more=more, task=task)

    def _goes_on_in(self, words):
        """The answer window that words for "Do it" belong to though another window had the focus (they look at the page,
        not at the answer): the last one, when it just asked something, or when they pick one of what Recall just showed
        there ("öffne die zweite") or go on with the last task ("und jetzt mal drei"). None: a task of its own."""
        import mail_draft
        if mail_draft.about_the_open_one(words):        # "schick sie ab", "kürzer": the window where that email stands
            draft = mail_draft.lately(words)
            win = next((w for w in reversed(self._answers) if draft is not None and not w.gone and w.mail is not None and w.mail.draft is draft and not w.busy()), None)
            if win is not None:
                return win
        win = next((w for w in reversed(self._answers) if not w.gone and w.backend in assist_ui.BACKENDS), None)
        client = getattr(win, "client", None)
        if client is None or win.busy() or time.monotonic() - getattr(win, "answered_at", -1e9) > GOES_ON_S:
            return None
        if win.backend == "recall":
            import recall_agent
            state = recall_agent._known(getattr(win, "response_id", ""))
            return win if state is not None and recall_agent.command_of(words, len(state.shown)) else None
        if getattr(client, "outcome", "") == "asked":
            return win
        import pc_agent
        return win if pc_agent.goes_on(words) else None

    def _new_answer_window(self, backend="bot", reasoning="", model=""):
        win = answer.AnswerWindow()
        # Qt owns the window and deletes it in this thread once it is closed and
        # the worker let go of it: dropped by the worker's thread, Python would
        # destroy it there (access violation on Windows).
        sip.transferto(win, None)
        win.insert_requested.connect(lambda text: self.paste_last(refocus=True, text=text))
        win.closed.connect(lambda w=win: self._answer_done(w, closed=True))
        win.released.connect(lambda w=win: self._answer_done(w, streamed=True))
        win.released.connect(lambda w=win: self._keep_conversation(w))
        win.pending_dropped.connect(lambda w=win: self._drop_pending(w))
        # A question sent while the answer was coming goes once it is in
        # (after the conversation was kept with that answer).
        win.released.connect(lambda w=win: w.send_queued() if not w.gone else None)
        win.follow_up_requested.connect(lambda q, w=win: self._ask(w, q, w.reasoning, follow_up=True))
        win.tools_allowed.connect(lambda names, always, w=win: self._allow_claude_tools(w, names, always))
        win.approval_answered.connect(lambda asked, choice, w=win: self._answer_bot(w, asked, choice))
        win.terminal_requested.connect(lambda w=win: self._continue_in_terminal(w))
        win.minimize_requested.connect(lambda w=win: self._park(w, "manual"))
        win.place_requested.connect(lambda hit, w=win: self.assist.show_place(w, hit))
        win.read_requested.connect(self.assist.read_here)
        win.stop_requested.connect(lambda w=win: self._stop_turn(w))
        win.setup_requested.connect(self.open_setup)
        win.said_out.connect(lambda error, w=win: self.assist.speak(w, getattr(w, "client", None), getattr(w, "asked", ""), error))
        win.said_out.connect(lambda error, w=win: self._on_did(not error, error or w.text()) if w.backend == "pc" else None)
        win.closed.connect(lambda w=win: self.assist.quiet(w))
        win.sound_requested.connect(lambda what, w=win: self.assist.sound(w, what))
        win.face.level = self.assist.loudness
        win.origin, win.parked, win.front = None, "", None
        win.streaming = False
        # The arc of the circle wins over the setting, for the whole conversation.
        win.backend = backend if backend in ("bot", "claude", "pi", "webhook", *assist_ui.BACKENDS) else "bot"
        win.can_stop = win.backend == "pc"
        # Claude or Pi without a level chosen: the setting, "" for what the program itself is set to.
        win.reasoning = reasoning or {"claude": self.cfg.get("claude_code_effort", ""),
                                      "pi": self.cfg.get("pi_thinking", "")}.get(
            win.backend, self.cfg.get("bot_reasoning", "none"))
        win.model = model
        win.messages = []
        self._answers.append(win)
        return win

    def _keep_conversation(self, win):
        """After each answer: the conversation is kept (conversations.py),
        to be opened again from the history. GUI thread, once the answer's
        last piece is in the window."""
        conv = getattr(win, "conversation", None)
        if not conv or not getattr(win, "answered", False):
            return
        win.answered = False
        try:
            entry = conversations.make(conv, win._prefix, win._display()[len(win._prefix):] + win.mail_text() + win.done_steps(), win.messages,
                                       getattr(win, "response_id", ""), getattr(win, "resume", None),
                                       files=list(getattr(win, "_files", [])), hits=list(getattr(win, "_hits", [])))
            conversations.save(self.cfg, entry)
        except Exception:
            core.log.exception("could not keep the conversation")

    def open_conversation(self, entry):
        """A kept conversation in an answer window again, as it was left:
        a follow-up carries it on with the same bot."""
        win = self._new_answer_window(entry.get("backend") or "bot", entry.get("reasoning") or "",
                                      entry.get("model") or "")
        win.conversation = {k: entry.get(k, "") for k in ("id", "started", "backend", "model", "reasoning",
                                                           "question", "app", "title", "url")}
        messages = list(entry.get("messages") or [])
        if messages and messages[-1].get("role") == "assistant":
            messages = messages[:-1]          # the last answer goes along with the next follow-up
        win.messages = messages
        win.response_id = entry.get("response_id") or ""
        win.resume = entry.get("resume") or None
        info = wm.WMInfo(app_name=entry.get("app") or "", window_title=entry.get("title") or "",
                         url=entry.get("url") or "")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        spot = self._free_answer_spot(screen.center() - QPoint(answer.WIDTH // 2, answer.MAX_HEIGHT // 2), win)
        win.show_saved(spot, entry.get("question") or "", entry.get("prefix") or "", entry.get("text") or "", info)
        core.log.info("conversation opened again (%d turns)", int(entry.get("turns") or 1))
        return win

    def _keep_sources_for(self, win, picture=True):
        """The windows clicked while dictating into an answer window wait
        there for its next question, pictures too, however that question is
        sent (Ask a bot on the circle, or Enter in its field)."""
        if not self.sources:
            return
        win.pending_sources = getattr(win, "pending_sources", []) + [
            dict(s, image=source_picture(s, self.cfg, picture)) for s in self.sources]
        self.sources = []
        win.set_pending(self._pending_tiles(win))

    @staticmethod
    def _pending_tiles(win):
        return [(s.get("image"), *source_heading(s)) for s in getattr(win, "pending_sources", [])]

    def _drop_pending(self, win):
        """"Remove" above the answer window's field: those windows stay home."""
        core.log.info("windows for the next question removed (%d)", len(getattr(win, "pending_sources", [])))
        win.pending_sources = []
        win.set_pending([])

    def _ask(self, win, question, reasoning, follow_up=False, context=None, image=None, more=(), task=""):
        """Stream one turn into win. A follow-up sends the conversation so
        far (the window's context and picture stay in its first message),
        and the windows clicked for it (_keep_sources_for)."""
        url, key, model = (self.cfg.get("bot_url") or ""), self.cfg.get("bot_key") or "", self.cfg.get("bot_model") or ""
        if follow_up:
            more = list(more) + getattr(win, "pending_sources", [])
            win.pending_sources = []
            core.log.info("asks %s again: %d more windows, %d pictures", getattr(win, "backend", "bot"),
                          len(more), sum(s.get("image") is not None for s in more))
            last = win.text().strip()
            win.messages = (win.messages + ([{"role": "assistant", "content": last}] if last else [])
                            + [{"role": "user", "content": question}])
            win.set_pending([])
            win.start_follow_up(question, [(s.get("image"), *source_heading(s)) for s in more])
        win.set_sign(*cloud_ui.sign_for(self.cfg, getattr(win, "backend", "bot")))
        win.streaming = True
        win.asked = question
        win.quiet_key = assist_ui.key_label(self.cfg.get("do_key") or self.cfg.get("hotkey"))
        win.can_read = getattr(win, "backend", "bot") in assist_ui.BACKENDS and self.assist.can_read()
        self.assist.quiet()                      # the answer before is over with the next question

        def work():
            aloud = ""
            try:
                extra = []
                for s in more:           # the windows clicked while the circle was open
                    if s.get("thread") is not None:
                        s["thread"].join(2)
                    info = s["info"] if self.cfg.get("bot_send_context", True) else wm.WMInfo()
                    extra.append((info, jpeg_of(s["image"]) if s.get("image") is not None else b""))
                webhook_turn = getattr(win, "backend", "bot") == "webhook"
                if not follow_up and webhook_turn:
                    win.messages = [{"role": "user", "content": question}]   # the window goes as fields of its own
                elif not follow_up:
                    win.messages = bot.build_messages(task_question(task, question), context,
                                                      jpeg_of(image) if image is not None else b"", more=extra)
                elif extra:
                    win.messages[-1] = bot.follow_up_message(question, extra)
                client = (self._webhook_client(win) if webhook_turn else
                          self.assist.client(win.backend, getattr(win, "front", None), win)
                          if getattr(win, "backend", "bot") in assist_ui.BACKENDS else
                          self._make_client(getattr(win, "backend", "bot"), reasoning, getattr(win, "model", ""),
                                            getattr(win, "allow_once", ()), getattr(win, "own_setup", False)))
                win.client = client      # closing the window ends the turn (_answer_done)
                if win.gone:
                    raise RuntimeError("closed")
                previous = getattr(win, "response_id", "") if follow_up else ""
                for piece in client.stream(list(win.messages), previous=previous):
                    if win.gone:
                        break           # closed: stop reading, the connection goes with the stream
                    if isinstance(piece, bot.Notice):
                        win.show_notice(piece.text)
                    elif isinstance(piece, bot.Progress):
                        win.show_progress(piece.text)
                    elif isinstance(piece, bot.Cards):
                        win.add_cards(piece)
                        self.assist.speak_card(win, piece)
                    elif isinstance(piece, bot.Approval):
                        win.add_cards([bot.approval_card(piece)])
                        if getattr(win, "backend", "bot") in assist_ui.BACKENDS:
                            self.assist.speak_question(win, getattr(piece, "title", "") or "")
                        else:
                            self.assist.speak_question(win, f"{tr('Hermes would like to run this')}. {piece.reason or ''}")
                    else:
                        win.append_text(piece)
                else:
                    win.response_id = client.response_id
                    win.resume = self._resume_of(win, client, url) or getattr(win, "resume", None)
                    win.answered = True          # kept on "released", after the last piece is shown
                    win.finish()
                win.response_id = client.response_id     # the next follow-up carries on from it
                win.answered_at = time.monotonic()
                if getattr(client, "without_extension", False) and not win.gone and self._hint("browser"):
                    win.offer(tr("On web pages this goes much better with the browser extension."), tr("Set it up now"), "browser")
                aloud = "" if win.gone or getattr(win, "backend", "bot") not in assist_ui.BACKENDS else "answer"
            except local_model.Stopped:
                if not win.gone:
                    win.append_text(("\n\n" if win.text().strip() else "") + tr("Stopped."))
                    win.finish()
            except Exception as e:
                if not win.gone:
                    if getattr(win, "backend", "bot") in assist_ui.BACKENDS:
                        core.log.warning("%s failed: %s at %s", win.backend, type(e).__name__, core.where(e))      # the text may quote the screen
                        aloud = assist_ui.error_text(e)
                        import welcome
                        if isinstance(e, local_model.NoModel) and not welcome.brain(self.cfg):
                            if self.cfg.get("first_days"):      # (for the others one found by itself may only be down)
                                aloud = tr("For that Brepper needs a language model, and there is none yet.")
                            win.offer("", tr("Set it up now"), "brain")
                        win.show_error(aloud)
                    else:
                        win.show_error(str(e) if getattr(win, "backend", "bot") in ("claude", "pi", "webhook")
                                       else bot.error_message(e, url))
            if getattr(win, "backend", "bot") == "pc":
                self.assist.keep_steps(getattr(win, "client", None), question)
            core.log.info("bot answered%s", " (window closed)" if win.gone else "")
            win.released.emit()
            if aloud:                            # after "released": the last pieces are on their way to the window
                win.said_out.emit("" if aloud == "answer" else aloud)

        self._ask_thread = threading.Thread(target=work, name="ask-bot", daemon=True)
        self._ask_thread.start()

    def _focused_answer(self):
        """The answer window that has the keyboard focus, if any."""
        return next((w for w in self._answers if not w.gone and w.isActiveWindow()), None)

    @staticmethod
    def _resume_of(win, client, bot_url) -> dict:
        """The conversation's session for "Continue in terminal", or None."""
        if getattr(win, "backend", "bot") in assist_ui.BACKENDS:
            return None
        if getattr(win, "backend", "bot") in ("claude", "pi"):
            return {"kind": win.backend, "session": client.response_id} if client.response_id else None
        session = getattr(client, "session_id", "")
        if not session:
            return None                       # a bot without sessions of its own
        import terminal
        return {"kind": "hermes", "session": session, "profile": getattr(client, "session_profile", ""),
                "here": terminal.is_here(bot_url)}

    def _continue_in_terminal(self, win):
        """Carry the conversation on in a terminal: open it here, or copy the
        command for the computer Hermes runs on."""
        note = self.open_in_terminal(getattr(win, "resume", None) or {})
        if note:
            win.show_note(note)

    def open_in_terminal(self, r) -> str:
        """Open the session r (_resume_of) in a terminal here, or copy the
        command for the computer Hermes runs on. What happened, in a
        sentence; "" when there is no session."""
        import shlex
        import terminal
        if r.get("kind") == "claude":
            import claude_code
            argv, cwd, here = terminal.claude_command(r["session"]), str(claude_code.WORK_DIR), True
        elif r.get("kind") == "pi":
            import pi_agent
            argv, cwd, here = terminal.pi_command(r["session"]), str(pi_agent.WORK_DIR), True
        elif r.get("kind") == "hermes":
            argv, cwd = terminal.hermes_command(r["session"], r.get("profile", "")), os.path.expanduser("~")
            here = bool(r.get("here") and terminal.hermes_program())
            if here and argv:
                argv[0] = terminal.hermes_program()
        else:
            return ""
        if not argv:
            return ""
        if here and terminal.open_terminal(argv, cwd):
            return tr("The conversation goes on in the terminal.")
        QApplication.clipboard().setText(shlex.join(argv))
        return (tr("Copied: {command}. Paste it into a terminal on the computer Hermes runs on.",
                   command=shlex.join(argv)) if not here else
                tr("No terminal found. Copied: {command}", command=shlex.join(argv)))

    def _allow_claude_tools(self, win, names, always):
        """A card's "Allow once" (this conversation) or "Always allow"
        (kept in the settings): Claude Code may use these connector tools."""
        names = [n for n in names if isinstance(n, str) and n.startswith("mcp__")]
        win.allow_once = list(dict.fromkeys(list(getattr(win, "allow_once", ())) + names))
        if always:
            import claude_code
            self.cfg["claude_code_allowed_tools"] = list(dict.fromkeys(claude_code.allowed_always(self.cfg) + names))
            core.save_config(self.cfg)

    def _answer_bot(self, win, asked, choice):
        """A card's "Allow once" / "Deny" on what Hermes asked: the answer
        goes to Hermes from a thread of its own, the turn goes on."""
        client = getattr(win, "client", None)
        if client is None or not hasattr(client, "answer_approval"):
            return

        def send():
            if not client.answer_approval(asked, choice) and not win.gone:
                win.show_notice(tr("Brepper no longer waited for this answer.")
                                if getattr(win, "backend", "") in assist_ui.BACKENDS
                                else tr("Hermes no longer waited for this answer."))
        threading.Thread(target=send, name="bot-approval", daemon=True).start()

    def _stop_turn(self, win):
        """"Stop" in the answer window: the running turn ends, the window stays."""
        client = getattr(win, "client", None)
        if win.streaming and client is not None and hasattr(client, "cancel"):
            core.log.info("%s: stopped by the user", win.backend)
            threading.Thread(target=client.cancel, name="ask-cancel", daemon=True).start()

    def _answer_done(self, win, closed=False, streamed=False):
        if closed and win in self._answers:
            self._answers.remove(win)
        if closed and win.streaming:
            # Closed while the answer was still coming (or never came, as
            # without network): the turn ends now, in the background, so
            # the window is gone at once and nothing waits for the timeout.
            client = getattr(win, "client", None)
            if client is not None and hasattr(client, "cancel"):
                core.log.info("answer window closed while asking: the turn is stopped")
                threading.Thread(target=client.cancel, name="ask-cancel", daemon=True).start()
        if streamed:
            win.streaming = False
        if win.gone and not win.streaming:
            win.deleteLater()

    # ------------------------------------------------------------------ the answer window and its window
    def _tie_answer(self, win, origin, title="", app=""):
        """The answer window belongs to where it was asked: in a browser
        (app) to its tab, known by the window's title then; elsewhere to
        the window (origin, a window id). The pin decides the rest: off (a
        browser's default) it goes and comes with that page or window; on
        (elsewhere the default) it stays until closed or minimized.
        "Minimize" sends it away until its page or window is in front
        again. Only where windows have ids (Windows, X11)."""
        try:
            known = origin is not None and wm.get_backend().can_grab
        except Exception:  # noqa: BLE001
            known = False
        import a11y_url
        win.origin = origin if known else None
        win.parked = ""
        win.by_page = a11y_url.is_browser(app)    # a browser: its tab counts, not only its window
        win.origin_title = (title or "") if win.by_page else ""
        win.left_page = False                # it was asked on its page; only after leaving it may it come back
        win.page_looks = 0                   # looks running its page was in front
        self._answer_serial = getattr(self, "_answer_serial", 0) + 1
        win.serial = self._answer_serial     # for the log, which names no page
        win.parked_busy = False
        win.minimize_btn.setVisible(win.origin is not None)
        if win.origin is not None:
            win.set_pin(not win.by_page, "page" if win.by_page else "window")
            if not self._answer_watch.isActive():
                self._answer_watch.start()

    def _park(self, win, how, why=""):
        """Send the answer window away: "follow" (its window was minimized),
        "manual" (Minimize) or "page" (not pinned, and its page or window
        is no longer in front). It keeps streaming; _answers_watched brings
        it back."""
        if win.gone or getattr(win, "origin", None) is None or win.parked:
            return
        win.parked = how
        win.parked_busy = win.busy()
        if how in ("manual", "page"):
            # Sent away by hand, the focus may fall back on its page at once:
            # that is no coming back, only going there again later is.
            win.left_page = how == "page"
            win.page_looks = 0
        win.hide()
        core.log.info("answer window %s away until its page is back (%s%s)", getattr(win, "serial", "?"),
                      how, f", {why}" if why else "")

    def _unpark(self, win, why):
        win.parked = ""
        win.left_page = False
        if win.gone:
            return
        # Back without the focus: whoever types on in their window keeps typing there.
        win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        win.show()
        win.raise_()
        win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        core.log.info("answer window %s back: %s", getattr(win, "serial", "?"), why)

    def _watch_answers(self):
        """Every ANSWER_WATCH_MS while an answer window is tied to its window:
        which window is in front and what became of theirs, asked in a thread."""
        tied = [w for w in self._answers if not w.gone and getattr(w, "origin", None) is not None]
        if not tied:
            self._answer_watch.stop()
            return
        if self._watching_answers:
            return
        self._watching_answers = True
        origins = {w.origin for w in tied}
        # Only then does it matter which window and page are in front.
        away = any(w.parked or not w.pinned for w in tied)

        def work():
            result = {"states": {}}
            try:
                backend = wm.get_backend()
                if away:
                    result["active"] = backend.active_window_id()
                    result["title"] = backend.active_title()
                result["states"] = {o: backend.window_state(o) for o in origins}
            except Exception:  # noqa: BLE001
                core.log.exception("could not look after the answer windows' windows")
            self.bridge.answers_watched.emit(result)
        threading.Thread(target=work, name="answer-watch", daemon=True).start()

    def _answers_watched(self, result):
        """Not pinned: the answer window shows while its page (a browser's
        tab) or window is in front, and goes when it is not. Pinned: it
        stays. Minimized with "Minimize": back when its page or window is
        in front again, after it was away from it. Back only once its page
        is in front ANSWER_BACK_LOOKS looks running: passing over a tab
        brings nothing. Its window minimized: it goes too (not pinned) and
        comes back when that is restored. Closed: back, and free. An answer
        that never finds its page again is still under Conversations."""
        self._watching_answers = False
        known, active, states = "active" in result, result.get("active"), result.get("states") or {}
        page = page_of(result.get("title", ""))
        tied = [w for w in self._answers if not w.gone and getattr(w, "origin", None) is not None]
        if known and active in self._own_window_ids():
            # One of Brepper's own windows in front (an answer window being
            # clicked): no one left the page asked on.
            known = False
        if known and not page and any(w.origin_title for w in tied if w.origin == active):
            known = False                        # its title not read this time: which page is unknown
        for win in list(self._answers):
            origin = getattr(win, "origin", None)
            if win.gone or origin is None:
                continue
            state = states.get(origin, "")
            asked = page_of(win.origin_title)
            here = known and active is not None and active == origin and (not asked or asked == page)
            if known:
                win.page_looks = win.page_looks + 1 if here else 0
                win.left_page = win.left_page or not here
            came_back = here and win.left_page and win.page_looks >= ANSWER_BACK_LOOKS
            if state == "gone":
                win.origin = None
                win.minimize_btn.hide()
                win.pin_btn.hide()
                if win.parked:
                    self._unpark(win, "its window was closed")
                continue
            tag = f"page {_page_tag(asked)}, in front {_page_tag(page) if known else 'unknown'}"
            if not win.parked:
                if win.pinned:
                    continue                     # stays until closed or minimized
                if state == "minimized" and win.isVisible():
                    self._park(win, "follow")
                elif known and not here and win.isVisible():
                    self._park(win, "page", f"its page went: {tag}")
            elif win.parked == "follow":
                if state == "normal" or (not state and came_back):
                    self._unpark(win, "its window is back")
            elif came_back:
                self._unpark(win, f"its page is in front again: {tag}")
            elif here and win.parked_busy and not win.busy():
                self._unpark(win, f"the answer came while its page was in front: {tag}")

    @staticmethod
    def _own_window_ids():
        """The window ids of Brepper's own windows that have one."""
        ids = set()
        for w in QApplication.topLevelWidgets():
            if not w.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
                continue                         # never shown: no window, and winId() would make one
            try:
                wid = int(w.winId())
            except Exception:  # noqa: BLE001
                continue
            if wid:
                ids.add(wid)
        return ids

    def _free_answer_spot(self, pos, new):
        """Where a new answer window goes: at the pointer, or a step down and
        to the right while another open answer already sits there."""
        spot = QPoint(pos)
        for _ in range(12):
            if not any(w is not new and not w.gone and (w.anchor() - spot).manhattanLength() < 24
                       for w in self._answers + self._results):
                break
            spot += QPoint(28, 28)
        return spot

    # ------------------------------------------------------------------ updates
    def _tell(self, msg, urgency="normal", timeout_ms=5000):
        """A desktop notification that shows everywhere: notify-send on Linux
        (GNOME does not show the tray icon's own messages), the tray icon on
        Windows and macOS. In a thread, as notify-send is a program."""
        threading.Thread(target=core.notify, args=(msg, urgency, timeout_ms), daemon=True).start()

    def _maybe_check_for_update(self):
        if time.time() - float(self.cfg.get("update_last_check") or 0) >= updater.CHECK_EVERY:
            self.check_for_update()

    def check_for_update(self, by_user=False):
        """Look into the feed in a thread; the answer comes back as
        bridge.update_checked."""
        if updater.install_kind() in ("source", "unsupported"):
            if by_user:
                self._tell(tr("This copy of Dictate cannot update itself."), "normal", 4000)
            return

        def work():
            try:
                self.bridge.update_checked.emit(updater.check(self.cfg), "", by_user)
            except Exception as e:
                core.log.warning("update check failed: %s", e)
                self.bridge.update_checked.emit(None, str(e), by_user)

        threading.Thread(target=work, name="update-check", daemon=True).start()

    def _on_update_checked(self, update, error, by_user):
        if not error:
            self.cfg["update_last_check"] = time.time()
            core.save_config(self.cfg)
        self._update = update
        if update is not None:
            label = tr("Install update to {version}", version=update.version)
            self.a_update.setText(label)
            self.a_update.setVisible(True)
            self.update_btn.setText(tr("Update {version}", version=update.version))   # short: the header stays narrow
            self.update_btn.setToolTip(label)
            self.update_btn.setVisible(True)
            core.log.info("update available: %s", update.version)
            if by_user:
                # Asked for it: ask back right away instead of a notification.
                self.cfg["update_announced"] = update.version
                core.save_config(self.cfg)
                if self._ask_update(update):
                    self.install_update()
            elif self.cfg.get("update_announced") != update.version:
                self.cfg["update_announced"] = update.version
                core.save_config(self.cfg)
                self._tell(tr("Brepper Dictate {version} is ready. Tray menu → Install update.",
                              version=update.version), "normal", 8000)
        elif by_user:
            if error:
                theme.warn(self, tr("Brepper Dictate — update"), error)
            else:
                theme.inform(self, tr("Brepper Dictate — update"),
                             tr("Brepper Dictate is up to date ({version}).", version=updater.current_version()))

    def _ask_update(self, update) -> bool:
        """Install now? Installing restarts Dictate."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Brepper Dictate — update"))
        box.setText(tr("Brepper Dictate {version} is ready.", version=update.version))
        box.setInformativeText(tr("You have {current}. Install now? Dictate restarts afterwards.",
                                  current=updater.current_version())
                               + (f"\n\n{update.notes}" if update.notes else ""))
        b_install = box.addButton(tr("Install"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(b_install)
        theme.run_modal(box)
        return box.clickedButton() is b_install

    def install_update(self):
        update = self._update
        if update is None or self._updating:
            return
        self._updating = True
        self.a_update.setEnabled(False)
        self.update_btn.setEnabled(False)
        self.set_status("transcribing", tr("Downloading update {version}...", version=update.version))

        def work():
            try:
                # The feed may have moved on since it was checked (a newer
                # build replaced the announced one, whose file is then gone
                # from the signed list); install what it offers now.
                fresh = updater.check(self.cfg) or update
                folder = updater.download(fresh)
                self.bridge.update_done.emit(updater.install(folder, fresh), "")
            except Exception as e:
                core.log.warning("update failed: %s", e)
                self.bridge.update_done.emit(None, str(e) or e.__class__.__name__)

        threading.Thread(target=work, name="update-install", daemon=True).start()

    def _on_update_done(self, restart, error):
        self._updating = False
        self.a_update.setEnabled(True)
        self.update_btn.setEnabled(True)
        if error:
            self.set_status("error", tr("Update failed: {err}", err=error[:80]))
            self._tell(tr("Update failed: {err}", err=error), "critical", 8000)
            return
        core.log.info("update installed, restarting")
        if restart:
            # Start the new version once this one has let go of its lock.
            if core.IS_WINDOWS:
                subprocess.Popen(restart, creationflags=0x00000008, close_fds=True)
            else:
                subprocess.Popen(["sh", "-c", 'sleep 2; exec "$0"'] + restart, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        QApplication.quit()

    def _grab_window(self):
        """A picture of the focused window, taken on the hotkey press before
        the circle is drawn; only when the bot may get one. On the GUI thread
        (Qt grabs there), about 20 ms."""
        self.context_image = None if self._answer_target is not None else self._window_picture()

    def _wants_picture(self) -> bool:
        import claude_code
        import pi_agent
        return bool(self.cfg.get("bot_send_screenshot") and (bot.configured(self.cfg) or claude_code.enabled(self.cfg)
                                                              or pi_agent.enabled(self.cfg)))

    @staticmethod
    def _active_title():
        try:
            return wm.get_backend().active_title()
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _active_wid():
        try:
            return wm.get_backend().active_window_id()
        except Exception:  # noqa: BLE001
            return None

    def _window_picture(self, force=False):
        """A QImage of the focused window, or None (no picture wanted or
        possible). force: wanted anyway (a window gathered for a terminal)."""
        if not (force or self._wants_picture()):
            return None
        backend = wm.get_backend()
        if not backend.can_grab:
            return None
        wid = backend.active_window_id()
        if not wid:
            return None
        try:
            if core.IS_WINDOWS:
                image = grab_hwnd(wid)
                if image is not None and not image.isNull():
                    return image
            shot = QGuiApplication.primaryScreen().grabWindow(wid)
            if not shot.isNull():
                return shot.toImage()
        except Exception:
            core.log.exception("window picture failed")
        return None

    def on_click(self):
        """The left button while the hotkey is held: no cancel. On a place
        of the circle it picks that mode for the release and folds the
        circle into the pill. Anywhere else the click goes to that window,
        where the dictated text then lands; the circle folds into the pill
        beside it. A double click brings the window along, like the middle
        button. A double click whose second press is held and dragged marks
        an area of the screen instead (on_click_release)."""
        at = self._press_times.popleft() if self._press_times else None
        if not self.recording_active or not self.tracker.active:
            return
        p = self._pointer_at(at)
        if self._live_card is not None and self._live_card.holds(p):
            self._last_click = 0.0
            self._edit_take = True                     # at the release the words open to edit (pie.EditCard)
            self._live_card.set_content(edit=True)
            return            # on the text card: it took the click, no window below got it
        if self._strip is not None and self._strip.isVisible() and self._strip.geometry().contains(p):
            # On the strip of gathered windows: a click on a tile takes it out.
            index = self._strip.tile_at(p)
            if index is not None:
                self._remove_source(index)
            self._last_click = 0.0
            return
        if (self._pie_open and self._pie is not None and self._pie.isVisible()
                and self._pie.on_places(p, centre=self._pie_reopened)):
            # (With the text card up the circle is hidden: a click there picks
            # no place unseen, it goes to the window below like any other.)
            if getattr(self, "_pie_follows_pointer", False):
                self.tracker.abs_move(p.x(), p.y())       # the place under the click, not the last tick's
            self._last_click = 0.0
            if self._tile_at(self.tracker.segment) is not None:
                self._open_tile(self.tracker.segment, p)   # a tile: its circle, without waiting
                return
            self._pie_lock = (self.tracker.segment, list(self.tracker.path), self.tracker.half)
            if self._pie_lock[0] is None:
                self._pie_lock = None
            self._pie_fold(self._pill.anchor if self._pie_reopened and self._pill is not None else self._pie.centre)
            core.log.info("mode picked on the circle: %s", self._lock_label())
            self._spot_follow_lock()
            return
        now = at if at is not None else time.monotonic()
        hints = QApplication.styleHints()
        double = (now - self._last_click < hints.mouseDoubleClickInterval() / 1000
                  and (p - self._last_click_at).manhattanLength() <= max(hints.mouseDoubleClickDistance(),
                                                                         DOUBLE_CLICK_SLACK))
        self._last_click = 0.0 if double else now      # a third click starts anew
        self._last_click_at = p
        self._press_serial += 1
        # The second press of a double click, held and dragged, marks an area
        # (on_click_release); a single press drags in the window, as ever.
        can_area = self._can_mark_area()
        self._area_from = (p, len(self.sources), self._press_serial) if double and can_area else None
        # The screen as it is at this press: the drag that follows marks text
        # in the window below, and a picture taken after it came out blue.
        self._area_shot = self._freeze_screen(p) if self._area_from else None
        if double:
            core.log.info("double click while dictating%s", " (an area can be marked)" if self._area_from
                          else ": no area here (%s)" % self._why_no_area())
        # Where an area may follow, the pill waits out the double click, so
        # it is not on the screen at the second press.
        self._circle_to_click(add=double, pill_later=can_area)

    def _pointer_at(self, at):
        """Where the pointer was when a press happened (at: its time from the
        listener): the last tick before it when the GUI thread came to the
        press late, else where it is now."""
        now = time.monotonic()
        if at is None or now - at < 0.03 or not self._trail:
            return QCursor.pos()
        before = [pos for t, pos in self._trail if t <= at]
        return QPoint(before[-1]) if before else QCursor.pos()

    def _why_no_area(self) -> str:
        if not pie.use_overlay():
            return "no circle drawn"
        if len(self.sources) >= MAX_SOURCES:
            return "%d windows already" % len(self.sources)
        try:
            if not wm.get_backend().can_grab:
                return "this desktop gives no pictures"
        except Exception:  # noqa: BLE001
            return "no desktop backend"
        return "the picture would go nowhere: no bot that reads pictures, and not pressed in a terminal"

    def on_add_window(self):
        """The middle button (or a double click) while the hotkey is held:
        the clicked window comes along as one more source of the question
        (its title, marked text, picture)."""
        self._circle_to_click(add=True)

    def _circle_to_click(self, add: bool, pill_later: bool = False):
        if not self.recording_active or not self.tracker.active:
            return
        self._clicks += 1
        if self._pie is not None and pie.use_overlay():
            # the pill beside the click, the window free to see
            self._pie_fold(QCursor.pos(), pill_later=pill_later)
        else:
            self._pie_start()                    # no circle drawn: the gesture starts anew here
        if add:
            # The click has to reach the window and give it the focus first.
            QTimer.singleShot(250, lambda press=self._press_serial: self._add_clicked_source(press))

    def _add_clicked_source(self, press=None):
        if not self.recording_active:
            return
        if press is not None and (press == self._area_press or self._area_moving()):
            return          # the press marks an area: that comes along instead of the whole window
        # A window and its title: the tabs of a browser share one window, and
        # each tab is a source of its own.
        wid, title = self._active_wid(), self._active_title()
        # The window at the press comes along only when double-clicked too;
        # an answer window of Brepper's never: its conversation is there already.
        own = self._answer_target is not None and (wid, title) == (self._press_wid, self._press_title)
        if wid is None or own or any((s["wid"], s.get("title", "")) == (wid, title) for s in self.sources):
            core.log.info("clicked window not added: %s", "no window in front" if wid is None else
                          "it is the answer window" if own else "already added")
            return
        if len(self.sources) >= MAX_SOURCES:
            return
        source = {"wid": wid, "title": title, "info": wm.WMInfo(), "image": self._window_picture(force=self._press_in_terminal()),
                  "thread": None}
        deep = bot.configured(self.cfg) and self.cfg.get("bot_send_context", True)

        def work():
            source["info"] = wm.get_backend().get_info(deep=deep)
        source["thread"] = threading.Thread(target=work, name="context-click", daemon=True)
        source["thread"].start()
        self.sources.append(source)
        core.log.info("one more window for the question (%d)", len(self.sources))
        # No mode is picked for the user: Ask a bot on the circle sends them
        # to the bot, a dictation into a terminal types their picture files.
        self._sources_changed(flash=True)

    def _can_mark_area(self) -> bool:
        """Can a drag mark an area here: a screen Qt can photograph, and the
        picture goes somewhere (a bot that reads pictures, or a terminal)."""
        if not pie.use_overlay() or len(self.sources) >= MAX_SOURCES:
            return False
        try:
            if not wm.get_backend().can_grab:
                return False
        except Exception:  # noqa: BLE001
            return False
        return self._wants_picture() or self._press_in_terminal()

    def _area_moving(self) -> bool:
        """The left button is down and the pointer has moved far enough to mark an area."""
        if self._area_from is None:
            return False
        import sources
        return sources.area_rect(self._area_from[0], QCursor.pos()) is not None

    def _show_area(self, p):
        import sources
        area = sources.area_rect(self._area_from[0], p)
        if area is None:
            self._hide_area()
            return
        if self._area_band is None:
            self._area_band = sources.AreaOverlay()
        self._area_band.show_area(area)

    def _hide_area(self):
        if self._area_band is not None and self._area_band.isVisible():
            self._area_band.hide()

    def on_click_release(self):
        """The left button let go while the hotkey is held. The second press
        of a double click, moved since it went down, marked an area: Brepper's own windows leave the screen
        for a moment, then the area is photographed (_take_area)."""
        start, self._area_from = self._area_from, None
        if start is None or not self.recording_active:
            self._area_shot = None
            self._hide_area()
            return
        import sources
        area = sources.area_rect(start[0], QCursor.pos())
        self._hide_area()
        if area is None:
            self._area_shot = None
            core.log.info("double click held but not dragged: the window")
            return                              # a click: the window, as ever
        core.log.info("area marked: %dx%d px at %d,%d", area.width(), area.height(), area.x(), area.y())
        self._last_click = 0.0                  # no double click with the next press
        self._area_press = start[2]
        del self.sources[start[1]:]             # a window this press double-clicked: the area instead
        self._hide_strip()
        if self._pill is not None:
            self._pill.hide()
        shot, self._area_shot = self._area_shot, None
        self._area_pending = (area, start[2], shot)
        # From the screen at the second press, before the drag marked text; without that picture
        # from the screen now, once Brepper's own windows have left it.
        QTimer.singleShot(0 if shot is not None else AREA_SETTLE_MS, self._take_area)

    def _take_area(self):
        """Photograph the area marked and add it as one more source of the
        question, with the program, title and address of the window it lies in."""
        pending, self._area_pending = self._area_pending, None
        if pending is None:
            return
        if not self.recording_active:
            core.log.info("area dropped: the dictation had ended")
            return
        image = self._screen_area(pending[0], pending[2])
        if image is None:
            core.log.warning("area dropped: no picture of %s", pending[0])
            core.notify(tr("The area marked could not be photographed."), urgency="normal", timeout_ms=4000)
        if image is not None and len(self.sources) < MAX_SOURCES:
            source = {"wid": None, "title": "", "info": wm.WMInfo(area=True), "image": image, "thread": None,
                      "area": True}
            deep = bot.configured(self.cfg) and self.cfg.get("bot_send_context", True)

            def work():
                # The marking a drag leaves in the window is no text the user chose.
                source["info"] = replace(wm.get_backend().get_info(deep=deep), selection="", area=True)
            source["thread"] = threading.Thread(target=work, name="context-area", daemon=True)
            source["thread"].start()
            self.sources.append(source)
            core.log.info("an area of %dx%d px for the question (%d)", image.width(), image.height(),
                          len(self.sources))
        if self._pill is not None and not self._pie_open:
            self._pill.show_at(self._lock_label(), len(self.sources), self._pill.anchor)
        self._sources_changed(flash=image is not None)

    @staticmethod
    def _freeze_screen(p):
        """The screen p is on as it is now: (its picture, its geometry), or None."""
        try:
            screen = QGuiApplication.screenAt(p) or QGuiApplication.primaryScreen()
            shot = screen.grabWindow(0)
            return None if shot.isNull() else (shot, screen.geometry())
        except Exception:
            core.log.exception("screen picture failed")
            return None

    @staticmethod
    def _screen_area(area, frozen=None):
        """A QImage of area (global, logical px) as it is on the screen now,
        or as it was in frozen (_freeze_screen), or None. Only the screen the
        area's middle is on (frozen: the screen the press was on)."""
        import sources
        try:
            if frozen is not None:
                shot, geo = frozen
            else:
                screen = QGuiApplication.screenAt(area.center()) or QGuiApplication.primaryScreen()
                geo = screen.geometry()
            area = area.intersected(geo)
            if area.isEmpty():
                return None
            if frozen is None:
                shot = screen.grabWindow(0)
            if shot.isNull():
                return None
            px = sources.area_pixels(area, geo, shot.width(), shot.height())
            image = shot.copy(px).toImage()
            return None if image.isNull() else image
        except Exception:
            core.log.exception("area picture failed")
            return None

    def _sources_changed(self, flash=False):
        """The count on the pill and the circle, and the strip, anew."""
        if self._pill is not None and self._pill.isVisible():
            self._pill.set_text(self._lock_label(), len(self.sources))
            self._show_strip(flash=flash)
        if self._pie is not None:
            self._pie.badge = len(self.sources)
        if self._pie is not None and self._pie.isVisible():
            self._pie.update()
            self._show_strip()
        if not self.sources:
            self._hide_strip()

    def _remove_source(self, index):
        """A window taken out of the question again (its tile clicked)."""
        if 0 <= index < len(self.sources):
            self.sources.pop(index)
            core.log.info("window taken out of the question (%d left)", len(self.sources))
            self._strip_key = None
            self._sources_changed()

    def _capture_context(self):
        """Read program, window title, pointer and marked text now, in a
        thread: the lookup calls other programs and must not hold up the
        recording or the circle."""
        import trail_client
        self.context = wm.WMInfo()
        # Spot: the page's address (Windows: UI Automation, which wakes a
        # browser's accessibility). Only signed in to Trail: Spot sits on every
        # new circle, and whoever never posts one should not pay for it at
        # each press; signed out it is read once Spot is picked (_spot_address).
        deep = ((bot.configured(self.cfg) or pie.has_webhook(self.cfg)) and self.cfg.get("bot_send_context", True)
                or pie.has_spot(self.cfg) and trail_client.signed_in(self.cfg)
                # "Do it" works in that window: what is marked in it, its address.
                or bool(self.cfg.get("pc_enabled")) and (pie.has_entry(self.cfg, pie.PC_ID) or bool(self.cfg.get("do_key"))))

        def work():
            t = time.monotonic()
            info = wm.get_backend().get_info(deep=deep)
            self.context = info
            core.log.debug("context: app=%r title=%r pointer=%s,%s marked=%d chars url=%s (%.0f ms)",
                           info.app_name, info.window_title, info.pointer_x, info.pointer_y,
                           len(info.selection), info.url_source or "-", (time.monotonic() - t) * 1000)

        self._context_thread = threading.Thread(target=work, name="context", daemon=True)
        self._context_thread.start()

    def on_other_press(self):
        if not self.key_held:
            return
        self.combo = True
        self.recorder.forget()
        # Only abort if this hold started the recording (PTT). In toggle mode
        # a combo while pressing the hotkey shouldn't kill an ongoing session
        # that was started by a previous tap.
        if self.cfg["mode"] == "ptt" and self.recording_active:
            # Offload PipeWire close to keep the GUI thread responsive.
            self._pie_stop()
            self._discard_take()
            self.recording_active = False
            self.set_status("ready", tr("Cancelled (combo)"))
            held = time.monotonic() - self.press_time
            core.log.info("cancelled after %.1fs by %s", held, self._last_other)
            # A shortcut like Ctrl+C cancels within a moment and needs no
            # message; a long hold was a dictation that just got thrown away.
            min_hold = float(self.cfg.get("threshold", 0.0))
            if held >= max(min_hold, 1.0):
                core.notify(tr("Recording cancelled after {held}s — another key or mouse button was pressed", held=f"{held:.0f}"),
                            urgency="critical", timeout_ms=5000)

    def set_paused(self, on):
        """Pause (two taps on the hotkey, or the tray menu): the hotkey does
        nothing until two taps more; the tray icon stays red meanwhile, and a
        short sign beside the pointer says it."""
        self.paused = bool(on)
        core.log.info("paused" if self.paused else "pause over")
        if self.tray is not None:
            self.tray.setIcon(make_paused_icon() if self.paused else make_tray_icon())
        if hasattr(self, "a_pause"):
            self.a_pause.blockSignals(True)
            self.a_pause.setChecked(self.paused)
            self.a_pause.blockSignals(False)
        if self.paused:
            self.set_status("paused", tr("Paused. Tap the hotkey twice to go on."))
        else:
            self.set_status("ready", tr("Ready"))
        self._show_pause_sign(self.paused)

    def _show_pause_sign(self, paused):
        label = tr("Paused") if paused else tr("On again")
        if not pie.use_overlay():
            pie.gnome_osd(label, "media-playback-pause-symbolic" if paused else "media-playback-start-symbolic")
            return
        if self._pause_sign is None:
            self._pause_sign = pie.PillOverlay()
        self._pause_sign.show_sign(label, QCursor.pos(), "paused" if paused else "on")
        self._pause_serial += 1
        QTimer.singleShot(PAUSE_SIGN_MS, lambda n=self._pause_serial: self._hide_pause_sign(n))

    def _hide_pause_sign(self, n):
        if n == self._pause_serial and self._pause_sign is not None:
            self._pause_sign.hide()

    def cancel_recording(self):
        """Esc: drop the running recording, in either mode. Nothing is
        transcribed, typed or kept in the history. What is being read
        aloud ends too."""
        self.assist.quiet()
        if not self.recording_active and not self.recorder.recording:
            return
        self._pie_stop()
        self._discard_take()
        self.recording_active = False
        self.set_status("ready", tr("Cancelled (Esc)"))
        core.log.info("cancelled by Esc after %.1fs", time.monotonic() - self.press_time)

    def on_release(self):
        if self._do_key_down:
            return                   # pressed while the key of "Do it" was down: that key's release decides
        self.key_held = False
        now = time.monotonic()
        double, self._double_held = self._double_held, False
        tap = not double and now - self.press_time <= TAP_S and not self.combo and not self._clicks
        if tap and self._tap_stops:
            self._stop_work(self._at_work())
            self._stopped_it = True
        # It may be the first of two taps; the one that stopped "Do it" is not.
        self._tap_end = now if tap and not self._stopped_it else 0.0
        if double or self.paused:
            return
        if self.cfg["mode"] != "ptt":
            return                       # toggle: the circle stays until the second press
        mode = self._pie_stop()
        if not self.recording_active:
            return
        duration = now - self.press_time
        if tap:
            # A tap holds no word: no dictation, and no message about it.
            self._discard_take()
            self.recording_active = False
            self.set_status("ready", tr("Ready"))
            return
        if self._clicks and duration < 1.0:
            # A quick Ctrl+click is a shortcut in the program (a link in a new tab), not a dictation.
            self._discard_take()
            self.recording_active = False
            self.set_status("ready", tr("Ready"))
            return
        min_hold = float(self.cfg.get("threshold", 0.0))
        if min_hold > 0 and duration < min_hold and self._redo_text is None:
            # Discard branch also blocks on recorder.stop() → freeze. Offload.
            # (The last dictation again needs no words, so no hold either.)
            self._discard_take()
            self.recording_active = False
            self.set_status("ready", tr("Discarded (held {dur}s)", dur=f"{duration:.1f}"))
            self._too_short()
            return
        self.stop_and_transcribe(mode)
        self.recording_active = False

    # ------------------------------------------------------------------ pie menu
    def _pie_start(self, pos=None, reopen=False, alone=""):
        """Hotkey went down: start reading the pointer, show the circle
        (around pos, default the pointer). reopen: from the pill, keeping
        what was picked and gathered so far. alone: the circle as its centre
        alone, named so (the key of "Do it")."""
        if not reopen:
            self._woken = False
            self._pie_lock = None
            self._hide_pill()
            self._tile = None
            self._redo_text = None
        self._pie_reopened = reopen
        self._tile_seg = None
        if reopen and self._tile is not None:
            # Folded in a tile's circle: that circle opens again, and like the
            # circle opened from the pill it folds back when the pointer leaves,
            # keeping what was picked in it.
            self._tile["centre"] = QPoint(pos or QCursor.pos())
            self._tile["reopened"] = True
            self._pie_show(self._tile["places"], pos, title=self._tile["name"])
            return
        dlg = self._trying()
        if not alone and dlg is not None and (dlg.page() == "try" or self.cfg.get("do_key")):
            alone = pie.centre_label(self.cfg)      # the first sentence: nothing to pick, so nothing to pick by accident
        if alone:
            self._pie_show([], pos, centre=alone)
            return
        ring = self._offer_new_webhook([self._usable(m) for m in pie.ring(self.cfg)])
        if (not any(m for m in ring if not pie.is_spot(m)) and not self.cfg.get("polish_enabled")
                and not self.cfg.get("circle_hint_shown")):
            # A new install: the hotkey works, but nobody would learn of the
            # circle's places. Spot, on a new circle, works without them.
            self.cfg["circle_hint_shown"] = True
            core.save_config(self.cfg)
            core.notify(tr("The circle with Email and translations needs written text: switch it on in "
                           "Settings > Written text. Until then the text arrives as spoken."), timeout_ms=10000)
        if not any(ring):
            # Nothing to pick: the circle still shows, as its centre alone, so
            # the user sees that the key was taken and it is recording.
            ring = []
        self._pie_show(ring, pos)
        if self.cfg.get("trail_token") and pie.has_spot(self.cfg):
            self._trails().due()            # Spot's Trails, fetched anew now and then: shown at a later press

    def _offer_new_webhook(self, ring):
        """The quick way to a webhook entry: with a new webhook's address on
        the clipboard (copied in Home Assistant, n8n …), the empty places of
        the circle and its tiles offer it ("+ Webhook"). Let go on one, the
        name said, and it is an entry there (on_new_webhook). Not while the
        settings are open: saving them would drop it. GUI thread, at the press."""
        import webhook_import
        if self._settings_dlg is not None:
            return ring
        slots = pie.slot_ids(self.cfg)
        tiles = {pie.tile_id(t["name"]): t["slots"] for t in pie.tiles_for(self.cfg)}

        def empty(i, m):
            return m is None and i < len(slots) and not slots[i]

        def tile_empty(i, m):
            if not (m and m.get("places") and i < len(slots) and slots[i] in tiles):
                return []
            own = tiles[slots[i]]
            return [k for k, p in enumerate(m["places"]) if p is None and k < len(own) and not own[k]]
        if not any(empty(i, m) or tile_empty(i, m) for i, m in enumerate(ring)):
            return ring
        try:
            text = QApplication.clipboard().text() or ""
        except Exception:
            return ring
        known = [m.get("webhook") or "" for m in pie.modes_for(self.cfg)]
        item = webhook_import.from_clipboard(text, known)
        if item is None:
            return ring
        offer = {"id": pie.NEW_WEBHOOK_ID, "name": tr("+ Webhook"), "new_webhook": item}
        out = []
        for i, m in enumerate(ring):
            if empty(i, m):
                out.append(dict(offer, in_tile="", place=i))
            elif tile_empty(i, m):
                free = tile_empty(i, m)
                out.append(dict(m, places=[dict(offer, in_tile=m["name"], place=k) if k in free else p
                                           for k, p in enumerate(m["places"])]))
            else:
                out.append(m)
        return out

    def on_new_webhook(self, words, place):
        """Let go on an empty place that offered the clipboard's webhook: an
        entry for it there, named with the words said (without any, by its
        address). No answer comes from most (Home Assistant): it works
        quietly, with a short message. GUI thread."""
        self.set_status("ready", tr("Ready"))
        item = place["new_webhook"]
        name = re.sub(r"\s+", " ", words or "").strip().strip(".,;:!?…\"'„“”«»").strip()
        name = (name[:1].upper() + name[1:])[:32].rstrip() if name else ""
        name = pie.free_name(self.cfg, name or item.get("name") or tr("Webhook"))
        entry = {"name": name, "instructions": "", "target": "webhook", "output": item.get("output") or pie.OUT_QUIET,
                 "webhook": item["url"]}
        if not pie.put_entry(self.cfg, entry, place.get("in_tile", ""), place.get("place", -1)):
            core.notify(tr("That place is taken now. Nothing was added."), urgency="normal", timeout_ms=5000)
            return
        core.save_config(self.cfg)
        import webhook
        core.log.info("webhook entry %s (%s) added in the circle: %s, place %d", name,
                      webhook.host_of(item["url"]), place.get("in_tile") or "circle", place.get("place", -1))
        if place.get("in_tile"):
            note = tr("New entry \"{name}\" in {tile}. Let go on it and the webhook goes off.", name=name,
                      tile=place["in_tile"])
        else:
            note = tr("New entry \"{name}\" in the circle. Let go on it and the webhook goes off.", name=name)
        core.notify(note, urgency="low", timeout_ms=6000)

    def _usable(self, m):
        """A place as the circle offers it: without written text the modes
        cannot work, a bot or a mode for an agent still can; a tile keeps
        what of it works, and with nothing left it is an empty place."""
        if m is None:
            return None
        if m.get("places"):
            places = [self._usable(x) for x in m["places"]]
            return dict(m, places=places) if any(places) else None
        if (self.cfg.get("polish_enabled") or m["id"] in pie.ASK_IDS or m["id"] == pie.VERBATIM_ID
                or pie.is_agent_mode(m) or pie.is_webhook_mode(m) or pie.is_spot(m) or pie.is_assist(m)):
            return m
        return None

    def _pie_show(self, ring, pos=None, title="", centre=""):
        """Show these places as the circle around pos (default the pointer)
        and read the pointer against it. title: a tile's circle. centre:
        what the centre says, other than the setting's (no corner of the
        last dictation then)."""
        self._pie_modes = ring                      # None where a place is empty
        self._live_anchor = None                    # a circle just shown: the text card waits for a fresh rest
        modes = [m or {"name": ""} for m in ring]
        overlay = pie.use_overlay()
        follow = overlay and pie.follows_pointer()
        pos = (pos or QCursor.pos()) if overlay else None
        self._pie_open = True
        if overlay:
            if self._pie is None:
                self._pie = pie.PieOverlay()
            self._pie.centre_name = centre or pie.centre_label(self.cfg)
            # The corner of the last dictation: on the first circle only.
            redo = self._tile is None and not self._pie_reopened and bool(self.last_raw) and not centre
            centre = self._pie.show_at(modes, pos, title=title, redo=redo,
                                       again=bool((self._tile or {}).get("redo")))
            self._redo_since = 0.0
            self._redo_keep = self._shown = self._pending = None
            self._confirmed = (None, [], None)
            if follow and centre != pos:
                # Near the edge of the screen the circle moved in to fit:
                # the pointer goes to its centre, so the dot is the pointer.
                QCursor.setPos(centre)
                pos = centre
        subs = {i: m["children"] for i, m in enumerate(modes) if m.get("children")}
        halves = [i for i, m in enumerate(modes) if m.get("halves")]
        origin, scale = pie.pointer_origin(pos) if pos is not None else (None, 1.0)
        if sys.platform == "win32" and origin is not None:
            # The mouse counts start at the pointer: a circle that is not
            # around it (the circle again, after a tile's) needs them moved.
            cur = QCursor.pos()
            origin = (origin[0] + (pos.x() - cur.x()) * scale, origin[1] + (pos.y() - cur.y()) * scale)
        # Linux with the circle drawn: the pointer's real position, read on
        # each tick, not evdev's raw mouse counts, which know nothing of the
        # pointer's acceleration and so wandered off from it.
        self._pie_follows_pointer = follow and sys.platform != "win32"
        self.tracker.start(len(modes), origin=origin, subs=subs, halves=halves, scale=scale,
                           absolute=self._pie_follows_pointer)
        if self.listener is not None:
            self.listener.track_motion = True
        if overlay:
            self._pie_timer.start()
        else:
            pie.gnome_osd(centre or pie.centre_label(self.cfg))

    def _pie_stop(self):
        """Hotkey released or recording cancelled. Returns the chosen mode
        dict or None for the centre (as spoken)."""
        if self._area_pending is None and self._area_moving() and self.recording_active:
            # The hotkey let go while the button is still down: the area as it is now.
            import sources
            area = sources.area_rect(self._area_from[0], QCursor.pos())
            self._hide_area()
            if self._pill is not None:
                self._pill.hide()
            self._hide_strip()
            del self.sources[self._area_from[1]:]
            self._area_press = self._area_from[2]
            self._area_pending = (area, self._area_from[2], self._area_shot)
            core.log.info("hotkey let go while marking: the area as it is, %dx%d px", area.width(), area.height())
        if self._area_pending is not None:
            self._take_area()                    # let go right after marking: the area still comes along
        self._area_from = self._area_shot = None
        self._hide_area()
        if self.listener is not None:
            self.listener.track_motion = False
        on_places = self._pie is not None and self._pie.on_places(QCursor.pos(), centre=True)
        seg = self.tracker.stop() if self.tracker.active else None
        path = list(self.tracker.path)
        half = self.tracker.half
        # The first circle takes the direction the pointer moved, as ever.
        # Once folded (or opened again from the pill) the place clicked on
        # counts, unless the pointer is on another place right now.
        if not self._pie_open or (self._pie_reopened and not on_places):
            seg, path, half = self._pie_lock or (None, [], None)
        elif self._confirming() and self._confirmed is not None and self.tracker.keyed != (seg,):
            seg, path, half = self._confirmed     # a place only passed over when letting go does not count
        if self._pie is not None and self._pie_open and self._pie.on_redo(QCursor.pos()) and self._redo_keep:
            seg, path, half = self._redo_keep     # on the corner before its circle opened: the place chosen before
        self._redo_keep = None
        if self._card_pick is not None and self._live_card is not None and self._live_card.isVisible():
            seg, path, half = self._card_pick     # the text card up: moving over it chose nothing
        self._card_pick = None
        self._hide_live_card()
        # Let go in the circle of the last dictation: its words go again (stop_and_transcribe).
        self._redo_text = self.last_raw if (self._tile or {}).get("redo") and self._pie_open else None
        self._pie_open = self._pie_reopened = False
        self._pie_lock = None
        self._tile = None
        self._tile_seg = None
        self._pie_timer.stop()
        self._hide_strip()
        self._hide_pill()
        if self._pie is not None and self._pie.isVisible():
            self._pie.hide()
        return self._chosen(seg, path, half)

    def _chosen(self, seg, path, half):
        """The mode a place of the circle shown (with the pieces of its arcs
        and its half) stands for; None for the centre."""
        if seg is None or seg >= len(self._pie_modes):
            return None
        chosen = self._pie_modes[seg]
        if (chosen or {}).get("places"):
            return None                          # a tile never opened: as spoken
        # The pieces of the arcs ("Ask your bot": Local or Claude, the model,
        # how long to think; Spot: the Trail) ride along.
        picked = pie.chosen_pieces(chosen, path)
        if picked:
            chosen = dict(chosen, choices=[c.get("id", "") for c in picked], choice=picked[-1].get("id", ""),
                          choice_name=" · ".join(c.get("name", "") for c in picked))
        # A place in two halves: the upper one (or an arrow key) sends the picture.
        if (chosen or {}).get("halves"):
            chosen = dict(chosen, picture=half is None or half == pie.upper_half(seg, len(self._pie_modes)))
        # An empty place is the centre: as spoken, no model.
        return chosen

    def _source_tiles(self, pictures=True, more=None):
        """The windows of the question as tiles (sources.py): the ones
        double-clicked, in that order."""
        more = self.sources if more is None else more
        return [(s.get("image") if pictures else None, *source_heading(s)) for s in more]

    def _show_strip(self, flash=False):
        """The strip of gathered windows above the circle, from two windows
        on; drawn anew when one is added or its title arrives. Folded into
        the pill, a window just added flashes it beside the pill (flash):
        the user sees the window was taken."""
        if not self.sources:
            return
        flashing = self._strip is not None and self._strip.flashing
        if self._pie is not None and self._pie.isVisible():
            centre, radius = self._pie.geometry().center(), pie.RING
            top = self._pie_modes[0] if self._pie_modes else None
            below = bool(top and top.get("children"))
            if flashing:
                self._strip.stop_flash()
        elif self._pill is not None and self._pill.isVisible() and (flash or flashing):
            centre, radius, below = self._pill.geometry().center(), self._pill.height() // 2, False
        else:
            return
        tiles = self._source_tiles(pictures=bool(self.cfg.get("bot_send_screenshot")) or self._press_in_terminal())
        key = (centre.x(), centre.y(), tuple((t[1], t[2], t[0] is not None) for t in tiles))
        if self._strip is None:
            import sources
            self._strip = sources.SourceStrip()
        if flash:
            self._strip.flash()
        if key == self._strip_key and self._strip.isVisible():
            return
        self._strip_key = key
        self._strip.show_tiles(tiles, centre, radius, below=below)

    def _near_strip(self, p) -> bool:
        """The pointer is on the strip above the open circle, or in the band
        between the two, where it passes on its way to a tile."""
        strip = self._strip
        if strip is None or not strip.isVisible() or self._pie is None or not self._pie.isVisible():
            return False
        g = strip.geometry()
        c = self._pie.geometry().center()
        if math.hypot(p.x() - c.x(), p.y() - c.y()) <= pie.RING:
            return False                 # on the circle itself: its places count
        band = QRect(g.left(), min(g.top(), c.y()), g.width(), abs(c.y() - g.center().y()) + g.height() // 2)
        return g.adjusted(-STRIP_MARGIN, -STRIP_MARGIN, STRIP_MARGIN, STRIP_MARGIN).contains(p) or band.contains(p)

    def _hide_strip(self):
        self._strip_key = None
        if self._strip is not None:
            self._strip.stop_flash()
            if self._strip.isVisible():
                self._strip.hide()

    def _pie_tick(self):
        p = QCursor.pos()
        self._trail.append((time.monotonic(), QPoint(p)))
        if self._area_from is not None:
            self._show_area(p)
        if self._live_card_step(p):
            return                       # the card shows the text; the circle waits for the pointer to move
        if not self._pie_open:
            # Folded: resting the pointer on the pill opens the circle there again
            # (not while an area is being marked across it).
            if (self._pill is not None and self._pill.isVisible() and self._pill.geometry().contains(p)
                    and self._area_from is None):
                now = time.monotonic()
                if not self._pill_hover_since:
                    self._pill_hover_since = now
                elif now - self._pill_hover_since >= pie.PILL_DWELL:
                    self._pie_reopen(p)
            else:
                self._pill_hover_since = 0.0
            if self.sources and self._strip is not None and self._strip.flashing:
                self._show_strip()          # the title of the window just added arrives
            return
        # On the strip (or on the way to it) the pointer takes windows out:
        # the place picked so far stays, and the circle stays open.
        at_strip = self._near_strip(p)
        if getattr(self, "_pie_follows_pointer", False) and self.tracker.active:
            if self.listener is not None:
                self.listener.track_motion = not at_strip
            if not at_strip:
                self.tracker.abs_move(p.x(), p.y())
        if self.sources:
            self._show_strip()
        if self._pie is not None and self._pie.isVisible():
            if self._redo_step(p):
                return
            if self._tile_step(p, at_strip):
                return
            seg, path, half = self._confirm_step() if self._confirming() else (
                self.tracker.segment, list(self.tracker.path), self.tracker.half)
            self._pie.set_state(seg, self.tracker.vector(), path, half, self._tile_progress())
            self._shown = (seg, list(path), half)
            if not self._woken and seg is not None and seg < len(self._pie.modes) and (self._pie.modes[seg] or {}).get("id") == pie.PC_ID:
                self._woken = True               # the pointer rests on "Do it" and the person still speaks
                self.assist.get_ready(self._press_wid)
            self._spot_follow()
            # The centre lets clicks through on the first circle (a quick
            # Ctrl+click on a link); opened again from the pill it is
            # "Verbatim", a place like the others.
            self._pie.set_catching(self._pie.on_places(p, centre=self._pie_reopened))
            if self._pie_reopened:
                c = self._pie.centre
                far = pie.ring_outer(self._pie.modes, self.tracker.segment, self.tracker.path) + pie.DEAD_ZONE
                if math.hypot(p.x() - c.x(), p.y() - c.y()) > far and not at_strip:
                    self._pie_fold(self._pill.anchor if self._pill is not None else p)

    def _confirming(self) -> bool:
        """pie_confirm on and the circle open as at the press (not from the
        pill, where a click picks)."""
        return bool(self.cfg.get("pie_confirm")) and self._pie_open and not self._pie_reopened

    def _confirm_step(self):
        """pie_confirm: the place the pointer is on counts once it rested
        there pie.CONFIRM_S, filling meanwhile; until then the place before
        does. A place picked by an arrow key counts at once. Returns the
        place that counts (segment, path, half)."""
        live = (self.tracker.segment, list(self.tracker.path), self.tracker.half)
        before = self._confirmed or (None, [], None)
        if live[0] != before[0] and (self.tracker.keyed or (object(),))[0] != live[0]:
            now = time.monotonic()
            if self._pending is None or self._pending[0] != live[0]:
                self._pending = (live[0], now)
            progress = (now - self._pending[1]) / pie.CONFIRM_S
            if progress < 1.0:
                self._pie.set_pending("centre" if live[0] is None else live[0], progress)
                return before
        self._pending = None
        self._pie.set_pending(None)
        if live != before:
            self._confirmed = live
            name = self._mode_label(*live)
            self.set_status("recording", tr("Recording... ({name})", name=name) if live[0] is not None
                            else tr("Recording..."))
        return live

    def _tiles_open_here(self) -> bool:
        """Tiles open on the first circle and on the circle of the last
        dictation; a tile's own circle holds entries only."""
        return self._tile is None or bool(self._tile.get("redo") and "parent" not in self._tile)

    def _tile_at(self, seg):
        """The tile on place seg of the circle shown, or None."""
        m = self._pie_modes[seg] if seg is not None and seg < len(self._pie_modes) else None
        return m if self._tiles_open_here() and m and m.get("places") else None

    def _tile_step(self, p, at_strip) -> bool:
        """Resting on a tile (pie.TILE_DWELL) opens its circle around the
        pointer; out of a tile's circle (pie.TILE_LEAVE past its rim) the
        circle of before comes back. True when one of them happened."""
        if self._tile is not None:
            if self._tile.get("reopened"):
                return False                     # opened from the pill: leaving folds it (_pie_tick)
            c = self._pie.centre
            # Past the rim, or past the arcs the place chosen shows ("Ask
            # your bot"): out on its arcs the pointer is still in the circle.
            reach = pie.ring_outer(self._pie.modes, self.tracker.segment, self.tracker.path)
            if not at_strip and math.hypot(p.x() - c.x(), p.y() - c.y()) > reach + pie.TILE_LEAVE:
                self._close_tile()
                return True
            if not self._tiles_open_here():
                return False
        seg = self.tracker.segment
        if self._tile_at(seg) is None:
            self._tile_seg = None
            return False
        now = time.monotonic()
        if seg != self._tile_seg:
            self._tile_seg, self._tile_since = seg, now
        if now - self._tile_since >= pie.TILE_DWELL:
            self._open_tile(seg, p)
            return True
        return False

    def _redo_step(self, p) -> bool:
        """On the corner of the last dictation: it fills, and after
        pie.REDO_DWELL its circle opens. True while the pointer is on it:
        the place chosen before it got there stays chosen meanwhile (a move
        out past the rim that ends on the corner changes nothing), and no
        tile opens."""
        if self._tile is not None or not self._pie.on_redo(p):
            if self._redo_since:
                self._redo_since = 0.0
                self._redo_keep = None
                self._pie.set_redo(None)
            return False
        now = time.monotonic()
        if not self._redo_since:
            # What the last look before showed: the direction may have
            # changed on the way onto the corner already (on_mode_changed).
            self._redo_since = now
            self._redo_keep = self._shown or (None, [], None)
        progress = (now - self._redo_since) / pie.REDO_DWELL
        if progress >= 1.0:
            self._open_redo(p)
            return True
        self._tile_seg = None
        seg, path, half = self._redo_keep
        self._pie.set_state(seg, self.tracker.vector(), path, half)
        self._pie.set_redo(progress)
        return True

    def _open_redo(self, at):
        """The circle of the last dictation: the places of the circle, tiles
        too, and where the hotkey is let go, the last dictation goes again
        through that place (in a tile's circle opened from here too); in the
        centre as spoken."""
        places = [m if m and not m.get("new_webhook") else None for m in self._pie_modes]
        centre = QPoint(self._pie.centre)
        self._tile = {"name": tr("Last dictation"), "places": places, "main": list(self._pie_modes),
                      "centre": centre, "redo": True}
        self._pie_lock = None
        self._tile_seg = None
        self._redo_since = 0.0
        self._redo_keep = None
        self._pie_show(places, QPoint(at), title=tr("Last dictation"))
        core.log.info("circle of the last dictation opened")

    def _tile_progress(self) -> float:
        """How far the rest on the tile under the pointer has come (0..1)."""
        if not self._tiles_open_here() or self._tile_seg is None or self._tile_seg != self.tracker.segment:
            return 0.0
        return min(1.0, (time.monotonic() - self._tile_since) / pie.TILE_DWELL)

    def _open_tile(self, seg, at):
        """The tile's circle around the pointer, its entries on its places.
        What was picked on the circle before no longer counts."""
        tile = self._pie_modes[seg]
        centre = QPoint(self._pie.centre) if self._pie is not None else QPoint(at)
        parent = self._tile                      # the circle of the last dictation, or none
        self._tile = {"name": tile["name"], "places": list(tile["places"]), "main": list(self._pie_modes),
                      "centre": centre}
        if parent is not None:
            self._tile.update(redo=True, parent=parent)
        self._pie_lock = None
        self._tile_seg = None
        title = f"{parent['name']} › {tile['name']}" if parent is not None else tile["name"]
        self._pie_show(self._tile["places"], QPoint(at), title=title)
        core.log.info("tile opened: %s", tile["name"])

    def _close_tile(self):
        """Out of a tile's circle: the circle of before, where it was (the
        circle of the last dictation, for a tile opened from there)."""
        tile = self._tile
        self._tile = tile.get("parent")
        self._pie_lock = None
        self._tile_seg = None
        self._pie_show(tile["main"], tile["centre"], title=self._tile["name"] if self._tile else "")

    def _pie_fold(self, at, pill_later=False):
        """The circle folds into the pill beside at: the pointer is free to
        switch windows, the mode picked so far stays for the release.
        pill_later: the pill shows once the double click is over
        (_pill_after_click), so an area marked by it is photographed
        without the pill."""
        if self._pie is None:
            return
        self._pie.hide()
        self._hide_strip()
        self._pie_open = self._pie_reopened = False
        self._spot_follow()                # folded, the release takes the place clicked before
        if self.listener is not None:
            self.listener.track_motion = False
        if self._pill is None:
            self._pill = pie.PillOverlay()
        self._pill_hover_since = 0.0
        if pill_later:
            self._hide_pill()
            self._pill.anchor = QPoint(at)
            wait = QApplication.styleHints().mouseDoubleClickInterval() + 30
            QTimer.singleShot(wait, lambda press=self._press_serial, at=QPoint(at), had=len(self.sources):
                              self._pill_after_click(press, at, had))
            return
        self._pill.show_at(self._lock_label(), len(self.sources), at)

    def _pill_after_click(self, press, at, had):
        """The pill a click left for later (_pie_fold), now that no second
        press came, or the area it marked is taken. had: the sources then."""
        if (not self.recording_active or self._pie_open or self._pill is None or self._pill.isVisible()
                or press != self._press_serial or self._area_pending is not None):
            return                      # gone, the circle is back, or a later press or the area shows it
        if self._area_from is not None:  # the second press is still held: maybe an area being marked
            QTimer.singleShot(100, lambda: self._pill_after_click(press, at, had))
            return
        self._pill.show_at(self._lock_label(), len(self.sources), at)
        self._sources_changed(flash=len(self.sources) > had)

    def _pie_reopen(self, at):
        """The pointer rested on the pill: the circle opens around it again."""
        self._hide_pill()
        self._pie_start(pos=at, reopen=True)
        if self._pie is not None:
            self._pie.badge = len(self.sources)

    def _hide_pill(self):
        self._pill_hover_since = 0.0
        if self._pill is not None and self._pill.isVisible():
            self._pill.hide()

    def _lock_label(self):
        """What the pill says: the mode the release will take."""
        if self._pie_lock is None:
            return pie.centre_label(self.cfg)
        return self._mode_label(*self._pie_lock)

    def _mode_label(self, seg, path, half):
        """The name of a place with its half and the pieces of its arcs."""
        chosen = self._pie_modes[seg] if seg is not None and seg < len(self._pie_modes) else None
        if not chosen:
            return pie.centre_label(self.cfg)
        name = f"{chosen['name']} ›" if chosen.get("places") else chosen["name"]
        if self._tile is not None:
            name = f"{self._tile['name']} · {name}"
        halves = chosen.get("halves")
        if halves:
            up = half is None or half == pie.upper_half(seg, len(self._pie_modes))
            name = f"{name} · {halves['picture'] if up else halves['none']}"
        for piece in pie.chosen_pieces(chosen, path):
            name = f"{name} · {piece.get('name', '')}"
        return name

    def on_mode_changed(self, seg):
        path, half = list(self.tracker.path), self.tracker.half
        name = self._mode_label(seg, path, half)
        if not self._pie_open and self._pill is not None and self._pill.isVisible():
            # Folded, an arrow key picks the place straight away.
            self._pie_lock = (seg, path, half) if seg is not None else None
            self._pill.set_text(self._lock_label(), len(self.sources))
            name = self._lock_label()
            self._spot_follow_lock()
        elif self._pie is not None and self._pie.isVisible():
            if self._redo_keep is not None or self._confirming():
                return                   # the corner of the last dictation, or a place yet to count: _pie_tick
            self._pie.set_state(seg, self.tracker.vector(), path, half)
        elif not pie.use_overlay():
            pie.gnome_osd(name)
        self.set_status("recording", tr("Recording... ({name})", name=name) if seg is not None else tr("Recording..."))

    def _open_ear(self):
        """The microphone goes on with the key, before the windows are looked at. start_recording goes on with it, or it is
        thrown away unheard (Recorder.forget)."""
        if core.provider_key(self.cfg):
            try:
                self.recorder.prepare()
            except Exception as e:      # noqa: BLE001 — start_recording tries again and says what is wrong
                core.log.info("the microphone did not open at once: %s", type(e).__name__)

    def start_recording(self) -> bool:
        if not core.provider_key(self.cfg):
            self.recorder.forget()
            if core.PROVIDERS.get(self.cfg.get("provider"), {}).get("trail"):
                self.set_status("error", tr("Brepper Online: not signed in — open Settings > Trail"))
            elif core.PROVIDERS.get(self.cfg.get("provider"), {}).get("is_local"):
                self._refresh_setup()
                if self._trying() is None:          # (there it stands already, with a bar)
                    core.notify(self._loading_text(), timeout_ms=5000)
                    if not self.speech_load.busy() and self._setup_dlg is None:
                        QTimer.singleShot(0, self.open_setup)
            else:
                self.set_status("error", tr("No API key — open Settings"))
            return False
        try:
            self.recorder.start()
        except Exception as e:
            core.log.exception("could not open the microphone")
            import this_pc
            self.on_error(this_pc.microphone_trouble(this_pc.microphone()) or tr("Microphone: {err}", err=e))
            return False
        self._start_live_take()
        if self._trying() is not None:
            self._setup_dlg.listening(True)
        self.set_status("recording", tr("Recording..."))
        return True

    def _start_live_take(self):
        """Decode the take while it runs (local speech only): the text shows
        in the card, and at the release only the rest is left to decode."""
        self._end_live_take()
        self._live_text = ""
        self._live_anchor = None
        try:
            self._live_take = core.start_live_take(self.cfg, self.recorder.peek, self.bridge.live_text.emit)
        except Exception:      # noqa: BLE001 — the dictation itself goes on as ever
            core.log.exception("could not start decoding during the take")
            self._live_take = None

    def _end_live_take(self):
        """The take is thrown away: stop decoding it, and the card goes."""
        live, self._live_take = self._live_take, None
        if live is not None:
            live.cancel()
        self._edit_take = False
        if self._live_card is not None:
            self._live_card.set_content(edit=False)
        self._hide_live_card()

    def _on_live_text(self, text):
        """All heard so far (GUI thread): kept for the card, shown if it is up."""
        if not self.recording_active or self._live_take is None:
            return
        self._live_text = text
        if self._live_card is not None and self._live_card.isVisible():
            self._live_card.set_content(text=text)
        if self._spot_target is not None:
            self._spot_target.dictation_live(text)
        elif self._spot_take and self._spot is not None:
            self._spot.set_live(text)

    def _hide_live_card(self):
        if self._live_card is not None and self._live_card.isVisible():
            self._live_card.hide()

    def _live_card_step(self, p) -> bool:
        """While the hotkey is held and text has been heard: the pointer
        rests pie.CARD_STILL_S, and the circle gives way to the card with
        that text. Over the card the pointer moves freely (to read, or to
        uncover a word) and chooses nothing: the place it pointed at when
        the card came stays the one the release takes (_card_pick). Once
        it is pie.CARD_LEAVE_PX outside the card for pie.CARD_LEAVE_S, the
        circle is back, its centre where it was, and points again. In every
        circle: the first one, one opened again from the pill, a tile's; not
        while folded into the pill. True while the card shows (the circle is
        hidden then)."""
        card = self._live_card
        shown = card is not None and card.isVisible()
        allowed = bool(self._live_text and self.cfg.get("live_card", True) and self._pie is not None
                       and self._pie_open and self._area_from is None and pie.use_overlay())
        now = time.monotonic()
        if shown:
            # Out of the card (and off the spot it rested on, for a card that
            # came with the pointer outside it): the circle, after a moment.
            away = (not card.holds(p, pie.CARD_LEAVE_PX)
                    and (p - self._live_anchor).manhattanLength() > pie.CARD_MOVE_PX)
            if away and self._live_left_at is None:
                self._live_left_at = now
            elif not away:
                self._live_left_at = None
            if allowed and (self._live_left_at is None or now - self._live_left_at < pie.CARD_LEAVE_S):
                card.set_content(self._live_text, self._card_place(), self._take_clock())
                return True
            card.hide()
            self._card_pick = None
            self._live_anchor, self._live_still_since = QPoint(p), now
            if self._pie_open and self._pie is not None:
                self._pie.show()
                self._pie.raise_()
            return False
        if self._live_anchor is None or (p - self._live_anchor).manhattanLength() > pie.CARD_MOVE_PX:
            self._live_anchor, self._live_still_since = QPoint(p), now
        if not allowed or now - self._live_still_since < pie.CARD_STILL_S:
            return False
        if card is None:
            card = self._live_card = pie.LiveCard()
        card.centre_name = pie.centre_label(self.cfg)
        self._card_pick = self._release_place(p)
        self._live_left_at = None
        card.set_content(self._live_text, self._card_place(), self._take_clock())
        card.show_at(QPoint(self._pie.centre))
        self._pie.hide()
        return True

    def _release_place(self, p):
        """The place a release would take with the pointer at p, as _pie_stop
        reads it: the place pointed at; folded, or in a circle opened again
        from the pill off its places, the place clicked before (_pie_lock)."""
        if not self._pie_open or (self._pie_reopened and self._pie is not None
                                  and not self._pie.on_places(p, centre=True)):
            seg, path, half = self._pie_lock or (None, [], None)
            return seg, list(path), half
        return self.tracker.segment, list(self.tracker.path), self.tracker.half

    def _card_place(self):
        """The name of the place the dictation goes to; "" for the centre."""
        seg, path, half = self._card_pick or self._shown or (None, [], None)
        return self._mode_label(seg, path, half) if seg is not None else ""

    def _take_clock(self):
        secs = max(0, int(time.monotonic() - self.press_time))
        return f"{secs // 60}:{secs % 60:02d}"

    def stop_and_transcribe(self, mode=None):
        # recorder.stop() can block for hundreds of ms on PipeWire close,
        # which freezes the GUI ("main on_release doesn't return"). Move the
        # whole pipeline (stop + transcribe) onto a worker thread and update
        # status immediately from the main thread instead.
        self.set_status("transcribing", tr("Transcribing..."))
        if self._setup_dlg is not None:
            self._setup_dlg.listening(False)
        if pie.is_spot(mode):
            if not self._spot_take:
                self._open_spot_live()          # let go on Spot: its window at once, the words follow
            self._spot_aim(mode, picked=True)   # on the Trail of the piece let go on
            if pie.trail_of(mode) == pie.MORE_TRAILS:
                self._spot.offer_trails()
            self._spot_take = False             # the take is over; its words come with spot_words
            self._spot.stop_listening()
        elif self._spot_take:
            self._spot_take = False             # Spot was picked, then another place
            if self._spot is not None:
                self._spot.cancel_take()
        # Detach here, on the GUI thread: the take now belongs to the worker,
        # so pressing the hotkey again right away starts a fresh recording
        # instead of being swallowed by the worker's delayed stop.
        take = self.recorder.detach()
        # The window that has the focus now is the one that gets the text.
        wanted = self.cfg.get("polish_enabled") or history.enabled(self.cfg) or self.sources
        ctx = polish.active_window() if wanted else ("", "")
        shots, pictures = [], None
        if pie.is_webhook_mode(mode) or pie.is_assist(mode):
            self.sources = []                       # a webhook gets the words and the window, no pictures
        elif pie.is_agent_mode(mode) and mode.get("output") in (pie.OUT_TYPE, pie.OUT_QUIET):
            pictures = self._agent_pictures()       # no answer window takes them: they go with the words
        elif self.sources and not (mode and mode.get("id") in pie.ASK_IDS) and core.is_terminal(ctx[0]):
            shots = self._save_shots()
        redo, self._redo_text = self._redo_text, None     # let go in the circle of the last dictation
        live, self._live_take = self._live_take, None
        edit = None
        if self._edit_take and self._live_card is not None and redo is None:
            # The card was clicked: the words open there to edit, and go on
            # to the window in front now once they are sent.
            edit = {"spot": self._live_card.geometry().topLeft(), "wid": self._active_wid()}
        self._edit_take = False
        if self._live_card is not None:
            self._live_card.set_content(edit=False)
        self._hide_live_card()
        threading.Thread(target=self._stop_and_transcribe_worker, args=(take, ctx, mode, shots, pictures, redo, live,
                                                                         edit, self._spot_target is not None),
                         daemon=True).start()

    def _agent_pictures(self):
        """What an agent entry typed in or done quietly sends besides the
        words, as the answer window would: the windows and areas gathered by
        double click, else the picture of the window at the press (with
        pictures on in Settings). The gathered ones are used up. GUI thread."""
        more = [dict(s, image=source_picture(s, self.cfg)) for s in self.sources]
        self.sources = []
        image = self.context_image if self.cfg.get("bot_send_screenshot") and not more else None
        return image, more

    def _press_in_terminal(self) -> bool:
        """Was the hotkey pressed in a terminal? Windows gathered there go
        in as picture files (their paths typed after the text), not to the bot."""
        t = self._context_thread
        if t is not None and t.is_alive():
            t.join(0.3)
        return core.is_terminal(self.context.app_name)

    def _save_shots(self) -> list:
        """The pictures of the windows gathered, saved as PNG files; their
        paths, quoted where they hold a space. Pictures older than a day go."""
        folder = core.SHOTS_DIR
        try:
            folder.mkdir(parents=True, exist_ok=True)
            cutoff = time.time() - core.SHOTS_KEEP_S
            for old in folder.glob("*.png"):
                if old.stat().st_mtime < cutoff:
                    old.unlink(missing_ok=True)
        except OSError:
            core.log.exception("pictures folder")
            return []
        stamp = time.strftime("%Y%m%d-%H%M%S")
        paths = []
        for i, s in enumerate(self.sources, 1):
            image = s.get("image")
            if image is None or image.isNull():
                continue
            path = folder / f"{'area' if s.get('area') else 'window'}-{stamp}-{i}.png"
            if image.save(str(path), "PNG"):
                paths.append(f'"{path}"' if " " in str(path) else str(path))
        core.log.info("%d window pictures for the terminal", len(paths))
        return paths

    def _discard_take(self):
        self._redo_text = None          # nothing goes, the last dictation neither
        if self._setup_dlg is not None:
            self._setup_dlg.listening(False, dropped=True)
        if self._spot_take:
            self._spot_take = False
            if self._spot is not None:
                self._spot.cancel_take()
        target, self._spot_target = self._spot_target, None
        if target is not None:
            target.dictation_end("")
        self._end_live_take()
        take = self.recorder.detach()
        threading.Thread(target=core.Recorder.finish, args=(take,), daemon=True).start()

    def _stop_and_transcribe_worker(self, take, ctx=("", ""), mode=None, shots=(), pictures=None, redo=None,
                                    live=None, edit=None, into_trail=False):
        """into_trail: dictated into the Spot window or a reply under a Spot
        (_spot_target), a Spot's take as much as one let go on Spot."""
        if redo is not None:
            # The circle of the last dictation: its words again, through the
            # place let go on; what was said meanwhile does not count.
            if live is not None:
                live.cancel()
            core.Recorder.finish(take)
            core.log.info("the last dictation again: %s", (mode or {}).get("name") or "verbatim")
            self._use_words(redo, 0.0, ctx, mode, shots, pictures)
            return
        # Short trailing buffer: PipeWire has ~50-100ms input latency and
        # people typically finish the last syllable *after* they release the
        # hotkey. Without this the last word tends to get clipped.
        time.sleep(0.25)
        audio = core.Recorder.finish(take)
        if self._for_marked(mode) and said_nothing(audio):
            # Text marked, a place chosen, nothing said: the place works on
            # the marked text (translate it, tidy it) (#25).
            marked = self._marked_info()
            if marked:
                if live is not None:
                    live.cancel()
                self._use_marked(marked, ctx, mode)
                return
        if audio is None and live is not None:
            live.cancel()
        if audio is None:
            core.log.warning("no audio captured (mic delivered no frames)")
            self._plain = self._nothing_heard(TOO_SHORT_S, 0)
            self.bridge.error.emit(tr("No audio captured — check the microphone"))
            return
        secs = len(audio) / core.SAMPLE_RATE
        peak = int(np.abs(audio).max())
        t0 = time.monotonic()
        try:
            extra = {}
            if self.cfg.get("provider") == "dictate_server":
                # What a workstation that may keep the dictation notes with it;
                # a question for a bot is no dictation, it never keeps that.
                extra = dict(app=ctx[0], mode=(mode or {}).get("name", ""),
                             may_keep=not (mode and (mode.get("id") in pie.ASK_IDS or pie.is_assist(mode))))
            if live is not None:
                extra["live"] = live
            if pie.is_spot(mode) or into_trail:
                extra["spot"] = True        # Brepper Online takes a Spot's takes only, and keeps their words
            if pie.is_assist(mode):
                named = misheard.hints(self.cfg, self._press_wid, core.heard_elsewhere(self.cfg))
                if named:
                    extra["hints"] = named
            text = core.transcribe(audio, self.cfg, **extra)
        except core.Refused as e:
            # The speech recognition said no and why (a take not for a Spot,
            # Trail's limit for the day): a sentence to show, not a failure
            # to replay, so no recording is kept.
            core.log.info("take refused: %.1fs audio", secs)
            self.bridge.error.emit(str(e))
            return
        except Exception as e:
            # A network error, HTTP 5xx or a recognizer that failed to load:
            # the case where the audio matters most, so it is kept too (#12).
            core.log.exception("transcribe failed: %.1fs audio, peak %d", secs, peak)
            kept = ""
            if peak >= SILENT_PEAK:
                core.keep_failed_audio(audio)
                kept = tr(" — recording kept in {dir}", dir=core.FAILED_DIR)
            self.bridge.error.emit(f"{e}{kept}")
            return
        core.log.info("transcribed %.1fs audio, peak %d, %d chars in %.1fs, microphone there after %s ms",
                      secs, peak, len(text or ""), time.monotonic() - t0, self.recorder.opened_ms)
        if mode and mode.get("new_webhook"):
            self.bridge.new_webhook.emit(text or "", dict(mode))    # what was said names it
            return
        if not text and pie.is_webhook_mode(mode) and (mode.get("output") or pie.OUT_WINDOW) != pie.OUT_WINDOW:
            # A webhook entry is a button too: let go on it without a word and
            # it is sent all the same (a lamp that toggles needs no words).
            core.log.info("webhook entry %s sent without words", mode.get("name"))
            self._send_webhook(mode, "", secs, ctx)
            return
        if not text and self._for_marked(mode):
            marked = self._marked_info()
            if marked:
                self._use_marked(marked, ctx, mode)
                return
        if not text:
            # Peak is out of 32768; a live mic with speech is in the thousands.
            if secs < TOO_SHORT_S:
                why = tr("too short")
            elif peak < SILENT_PEAK:
                why = tr("microphone was silent")
            else:
                why = tr("no speech recognised")
                core.keep_failed_audio(audio)
            self._plain = self._nothing_heard(secs, peak)
            self.bridge.error.emit(tr("Nothing transcribed ({secs}s) — {why}", secs=f"{secs:.1f}", why=why))
            return
        self.last_raw = text
        if edit is not None:
            # The text card was clicked: first the words to edit (_on_edit_take).
            self.bridge.edit_take.emit(text, dict(edit, secs=secs, ctx=ctx, mode=mode, shots=shots, pictures=pictures))
            return
        self._use_words(text, secs, ctx, mode, shots, pictures)

    def _on_edit_take(self, text, job):
        """The words of a take whose card was clicked, in pie.EditCard where
        the card was: Enter sends them on as the take would have gone,
        Escape throws them away. GUI thread."""
        self.set_status("ready", tr("Ready"))
        card = self._edit_card
        if card is None:
            card = self._edit_card = pie.EditCard()
            card.sent.connect(self._edit_sent)
            card.discarded.connect(self._edit_discarded)
        self._editing = dict(job, heard=text)
        mode = job.get("mode")
        card.open(text, (mode or {}).get("name") or "", pie.centre_label(self.cfg), job["spot"])

    def _edit_discarded(self):
        if self._editing is not None:
            core.log.info("edited take discarded")
        self._editing = None

    def _edit_sent(self, edited):
        """The edited words go on to the window they were meant for, as the
        take would have gone; words swapped for ones that sound alike are
        learnt into Names and terms (corrections.py). GUI thread."""
        job, self._editing = self._editing, None
        edited = (edited or "").strip()
        if job is None or not edited:
            return
        import corrections
        pairs = corrections.learnable(job["heard"], edited)
        if pairs:
            self.cfg["vocabulary"] = corrections.add_to_vocabulary(self.cfg.get("vocabulary", ""), pairs)
            core.save_config(self.cfg)
            core.log.info("learnt from an edit: %d word(s) into Names and terms", len(pairs))
            core.notify(tr("Learnt for next time: {pairs}", pairs=", ".join(f"{w} → {r}" for w, r in pairs)),
                        urgency="low", timeout_ms=5000)
        core.log.info("edited take sent: %d chars (heard %d)", len(edited), len(job["heard"]))
        threading.Thread(target=self._edited_worker, args=(job, edited), daemon=True).start()

    def _edited_worker(self, job, edited):
        self._focus_back(job.get("wid"))
        self.last_raw = edited
        self._use_words(edited, job["secs"], job["ctx"], job["mode"], job["shots"], job["pictures"])

    def _focus_back(self, wid):
        """The window that was in front at the release gets the focus back
        from the edit card. Worker thread."""
        if core.IS_WINDOWS:
            self.focus.restore()
        elif wid and os.environ.get("XDG_SESSION_TYPE") != "wayland" and shutil.which("xdotool"):
            try:
                subprocess.run(["xdotool", "windowactivate", "--sync", str(wid)], capture_output=True, timeout=2)
            except (OSError, subprocess.SubprocessError):
                core.log.info("could not give the focus back to window %s", wid)
        time.sleep(0.3)        # the window manager hands the focus over

    def _for_marked(self, mode) -> bool:
        """Can this place work on marked text without words? One for the
        written-text model (written text, a translation, an own mode), with
        written text on; never the centre, so a tap of the hotkey changes
        nothing."""
        if not mode or not self.cfg.get("polish_enabled") or mode.get("new_webhook"):
            return False
        if mode.get("id") in pie.ASK_IDS or mode.get("id") == pie.VERBATIM_ID or pie.is_assist(mode):
            return False
        return not (pie.is_agent_mode(mode) or pie.is_webhook_mode(mode))

    def _marked_info(self):
        """The window at the press (wm.WMInfo) when text was marked in it,
        else None. Windows reads the marking at the press only for a bot or
        a webhook (UI Automation wakes a browser's accessibility): here it
        is read now. Worker thread."""
        t = self._context_thread
        if t is not None and t.is_alive():
            t.join(1.0)
        info = self.context
        if not (info.selection or "").strip() and core.IS_WINDOWS:
            try:
                info = wm.get_backend().get_info(deep=True)
            except Exception:
                core.log.exception("reading the marked text")
        return info if (info.selection or "").strip() else None

    def _use_marked(self, info, ctx, mode):
        """The marked text through the place chosen. Where it can be
        written over (can_write_over), the result is typed over it: the
        marking is still there, so the result replaces it. Elsewhere (a web
        page, a PDF, a terminal, or not known) it shows in a window at the
        pointer, to copy or insert. Not kept in the history: nothing was
        said. Worker thread."""
        marked = info.selection
        name = mode.get("name", "")
        instructions = mode.get("instructions", "")
        if mode.get("id") == pie.CLEAN_ID:
            instructions = f"{polish.MARKED_CLEAN} {instructions}".strip()
        self.bridge.polishing.emit()
        t1 = time.monotonic()
        # A long text takes the model longer than a dictation.
        timeout = max(float(self.cfg.get("polish_timeout", polish.DEFAULT_TIMEOUT)),
                      min(60.0, 8.0 + len(marked) / 100))
        try:
            text = polish.polish(self.cfg, "", *ctx, mode=instructions, selection=marked, timeout=timeout,
                                 style=mode.get("style"), signature=mode.get("signature"))
        except Exception as e:
            core.log.warning("marked text through %s failed after %.1fs: %s", name, time.monotonic() - t1, e)
            self.bridge.error.emit(tr("Marked text left as it was: {err}", err=str(e)[:120]))
            return
        over = can_write_over(info)
        core.log.info("marked text through %s: %d -> %d chars in %.1fs, %s (%s, editable %s)", name, len(marked),
                      len(text), time.monotonic() - t1, "typed over it" if over else "shown in a window",
                      info.app_name or "?", info.editable)
        if not over:
            self.bridge.marked_result.emit(text.strip(), name, info)
            return
        # The marking's own spaces and line breaks at its ends stay.
        text = marked[:len(marked) - len(marked.lstrip())] + text + marked[len(marked.rstrip()):]
        self._marked_out = text                # typed without the trailing space (on_transcribed)
        self.bridge.transcribed.emit(text, "", name)

    def on_marked_result(self, text, name, info):
        """#25 where the result cannot go over the marking: a window at the
        pointer, the marked text above, the result below, with Copy and
        Insert (Insert goes where the focus was, for a field after all).
        GUI thread."""
        self.set_status("ready", tr("Ready"))
        win = answer.AnswerWindow()
        sip.transferto(win, None)          # as an answer window: Qt deletes it, in this thread
        # Insert: where the text cursor was last. Where there was none (the
        # page itself), nothing arrives: the text then stays on the clipboard.
        win.insert_requested.connect(lambda t: self.paste_last(refocus=True, text=t, keep=True))
        win.closed.connect(lambda w=win: self._result_closed(w))
        self._results.append(win)
        win.show_result(self._free_answer_spot(QCursor.pos(), win), name, info.selection, text, info)

    def _result_closed(self, win):
        if win in self._results:
            self._results.remove(win)
        win.deleteLater()

    # ------------------------------------------------------------------ "Do it": its key, and stopping it
    def _at_work(self, asking=False) -> list:
        """The answer windows whose task works on the screen right now, not
        those that wait for an answer to a question; asking: those too (Esc
        ends every task there is, wherever it is pressed)."""
        return [w for w in self._answers if w.backend == "pc" and w.streaming and not w.gone
                and getattr(w, "client", None) is not None and (asking or w.open_question() is None)]

    @staticmethod
    def _own_key(wins) -> bool:
        """Is a key now one a task presses itself (AltGr for an @, Ctrl for
        Ctrl+L), or its echo? Windows says of each key whether a program
        sent it (start_listener); on Linux only this tells."""
        import pc_picture
        return any(pc_picture.pressing(w.client) for w in wins)

    def _stop_work(self, wins):
        for w in wins:
            self._stop_turn(w)

    def _goes_on(self) -> bool:
        """Does a task go on while the person works with the mouse and the keys (pc_on_touch)? A lesson does: it is them who click."""
        return pc_place.goes_on(self.cfg) or lesson.teaching()

    def _dictating(self) -> bool:
        """Is something said, or on its way into the window in front, just now? "Do it" does not take the front meanwhile
        (pc_place.speaking). Any thread."""
        state, since = self._status
        self._typers = [t for t in self._typers if t.is_alive()]
        return bool(self.key_held or self.recording_active or self.recorder.recording or self._typers or self._commanding
                    or state == "transcribing" and time.monotonic() - since < 60)

    def on_do_key_press(self):
        """The key of "Do it" (do_key, e.g. Shift) went down. A task at work
        stops. Held alone a moment (DO_KEY_WAIT_MS), it records as the hotkey
        does, the circle its centre alone: what is said goes to "Do it" at
        the release, nothing to pick. Not while the hotkey is down
        (Ctrl+Shift+T) or a recording runs."""
        at_work = self._at_work()
        if at_work and self._own_key(at_work):
            return                               # a capital letter it types
        self._tap_stops = bool(at_work) and self._goes_on()
        if not self._tap_stops:                  # (Shift for a capital letter somewhere else: only alone it means the task)
            self._stop_work(at_work)
        self.assist.quiet()
        if self.key_held or self.paused or self.recording_active:
            return
        self.key_held = self._do_key_down = self._do_key_waits = True
        self.combo = False
        self._clicks = 0
        self.press_time = pressed = time.monotonic()
        if pressed - self._typed_at > TYPES_S and not self.recorder.by_bluetooth():      # what is said in that moment already is not lost
            self._open_ear()
        QTimer.singleShot(DO_KEY_WAIT_MS, lambda: self._do_key_start(pressed))

    def _do_key_start(self, pressed):
        """The key of "Do it" still down, alone: the recording begins."""
        if not self._do_key_down or self.press_time != pressed or self.combo:
            if self.press_time == pressed or not self.key_held:
                self.recorder.forget()
            return       # let go, or a capital letter (Shift + a key), or a click
        self._do_key_waits = False
        self._stop_work(self._at_work() if self._tap_stops and not lesson.teaching() else [])
        self._tap_stops = False
        self.sources, self._last_click = [], 0.0
        self._press_wid = self._active_wid()
        self._press_title = self._active_title()
        self._answer_target = self._focused_answer()
        self._capture_context()
        if self.start_recording():
            self.recording_active = True
            self.assist.get_ready(self._press_wid)
            self._pie_start(alone=tr("Do it"))

    def on_do_key_release(self):
        if not self._do_key_down:
            return
        self._do_key_down = self.key_held = False
        self.recorder.forget()                   # (nothing there once the take began)
        if self._tap_stops and not self.combo and not self._clicks:
            self._stop_work(self._at_work())     # a tap
        if not self.recording_active:
            if self._do_key_waits and not self.combo and self._trying() is not None:
                self._too_short()
            return                               # let go before it recorded, or a shortcut cancelled it
        self._pie_stop()
        held = time.monotonic() - self.press_time
        if self.combo or self._clicks or held < max(float(self.cfg.get("threshold", 0.0)), TAP_S + DO_KEY_WAIT_MS / 1000):
            self._discard_take()                 # Shift+click, or too short to hold a word
            self.set_status("ready", tr("Ready"))
            if not self.combo and not self._clicks:
                self._too_short()
        else:
            self.stop_and_transcribe(pie.assist_entry(self.cfg, pie.PC_ID))
        self.recording_active = False

    def _use_words(self, text, secs, ctx, mode, shots=(), pictures=None):
        """The words of a dictation, or of the last one again, through the
        place chosen: as spoken, polished, to an agent or a webhook. Worker
        thread."""
        raw = text
        centre = not mode
        if mode and mode.get("id") == pie.VERBATIM_ID:
            mode = None                        # the place "Verbatim": as spoken, as the centre by default
        elif centre and pie.centre_writes(self.cfg):
            mode = pie.clean_entry(self.cfg)   # Settings > Circle > Centre: written text
        mode_name = (mode or {}).get("name", "")
        if pie.is_spot(mode):
            self._spot_words(raw, secs, ctx)
            return
        if pie.is_assist(mode):
            self._assist_words(mode, raw)
            return
        if mode and (mode.get("id") in pie.ASK_IDS or pie.is_agent_mode(mode) or pie.is_webhook_mode(mode)):
            self._copy_address()
        if pie.is_webhook_mode(mode):
            self._send_webhook(mode, raw, secs, ctx)
            return
        if mode and mode.get("id") in pie.ASK_IDS:
            # A question, not a dictation: nothing is typed, the answer window takes over.
            backend, reasoning, model = pie.backend_of(mode)
            self.bridge.ask_bot.emit(raw, reasoning, mode.get("picture", True), backend, model,
                                     mode.get("instructions", ""), False)
            return
        if pie.is_agent_mode(mode):
            # A mode of the user's own for an agent: its instructions go with the words.
            backend, reasoning, model = pie.backend_of(mode)
            task = mode.get("instructions", "")
            own = bool(mode.get("skill"))          # a skill of the agent's: its own setup, where the skill is
            if mode.get("output") == pie.OUT_QUIET:
                self._run_quietly(backend, reasoning, model, task, raw, own, mode_name, secs, ctx, pictures)
                return
            if mode.get("output") != pie.OUT_TYPE:
                self.bridge.ask_bot.emit(raw, reasoning, True, backend, model, task, own)
                return
            self.bridge.polishing.emit()
            t1 = time.monotonic()
            try:
                text = self._agent_text(backend, reasoning, model, task, raw, own, pictures)
                core.log.info("%s answered a mode in %.1fs: %d -> %d chars (%s)", backend, time.monotonic() - t1,
                              len(raw), len(text), mode_name)
            except Exception as e:
                core.log.warning("mode for %s failed after %.1fs: %s", backend, time.monotonic() - t1, e)
                core.notify(tr("Typed as spoken: {agent} did not answer ({err})", agent=backend,
                               err=str(e)[:120]), urgency="normal", timeout_ms=5000)
                text = raw
            self.bridge.transcribed.emit(text, raw, mode_name)
            self._remember(text, raw, secs, ctx, mode_name)
            return
        if not mode:
            # Centre (no mode chosen): exactly as spoken, on one line. A line
            # break would be an Enter in a console and send half a sentence.
            text = " ".join(raw.split())
        elif self.cfg.get("polish_enabled"):
            self.bridge.polishing.emit()
            t1 = time.monotonic()
            try:
                text = polish.polish(self.cfg, raw, *ctx, mode=(mode or {}).get("instructions", ""),
                                     style=(mode or {}).get("style"), signature=(mode or {}).get("signature"))
                core.log.info("polished %d -> %d chars in %.1fs (%s%s)", len(raw), len(text),
                              time.monotonic() - t1, ctx[0] or "no window",
                              f", mode {mode_name}" if mode_name else "")
            except Exception as e:
                # Never lose a dictation over the polish: type the raw text.
                core.log.warning("polish skipped after %.1fs: %s", time.monotonic() - t1, e)
                core.notify(tr("Typed as spoken — polishing skipped: {err}", err=str(e)[:120]), urgency="normal", timeout_ms=4000)
                text = raw
            if centre and (text is raw or core.is_terminal(ctx[0])):
                # The centre's text on one line, as when it is as spoken: in a
                # console a line break is an Enter.
                text = " ".join(text.split())
        if shots:
            self._shots[text] = shots          # typed after the text (on_transcribed)
        self.bridge.transcribed.emit(text, raw, mode_name)
        self._remember(text, raw, secs, ctx, mode_name)

    def _assist_words(self, mode, raw):
        """Said on "Recall" or "Do it": a command that needs no model is
        done at once, with a word at the pointer; the rest goes to the answer
        window. Worker thread."""
        backend = "recall" if mode.get("id") == pie.RECALL_ID else "pc"
        raw = misheard.put_right(self.cfg, raw, self._press_wid)
        if backend == "pc" and pc_place.says_end(raw) and self._at_work():
            self.bridge.quiet_started.emit()
            self.bridge.stop_task.emit()
            return
        if backend == "recall" and lesson.remark(raw):      # "I can't find it" is for the lesson, whatever key was held
            self.bridge.quiet_started.emit()
            pc_place.touched()
            return
        if backend == "pc" and not any(w.open_question() for w in list(self._answers) if not w.gone):
            # (A question that waits hears the words first: "no" is an answer, whatever else it could mean.)
            self.bridge.quiet_started.emit()
            t1 = time.monotonic()
            self._commanding = True              # the window it opens is theirs, not one of a task that runs behind
            try:
                done = self.assist.instant(raw, self._press_wid)
            except Exception as e:  # noqa: BLE001 — then the model may try
                core.log.exception("pc: instant command")
                done = None
                if not isinstance(e, (OSError, RuntimeError)):
                    self.assist.say(assist_ui.error_text(e), False)
                    return
            finally:
                pc_place.touched()
                self._commanding = False
            if done is not None:
                core.log.info("pc: instant command %s in %.2fs", "done" if done.ok else "failed", time.monotonic() - t1)
                self.assist.done(done)
                self.bridge.did.emit(bool(done.ok), done.text or "")
                return
        self.bridge.ask_bot.emit(raw, "", False, backend, "", "", False)

    # ------------------------------------------------------------------ a star on GitHub, asked once
    def _build_star_box(self, v):
        """One quiet line below the header, hidden until star_ask says so.
        It never takes the focus: the dictation may be on its way into
        another window."""
        self.star_box = QFrame()
        self.star_box.setObjectName("starBox")
        self.star_box.setStyleSheet(theme.card_css("QFrame#starBox", theme.SIGNAL_SOFT))
        self.star_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        box = QVBoxLayout(self.star_box)
        sp = theme.SPACE
        box.setContentsMargins(sp["l"], sp["m"], sp["l"], sp["m"])
        box.setSpacing(sp["s"])
        self.star_label = WrapLabel()
        box.addWidget(self.star_label)
        row = QHBoxLayout()
        row.setSpacing(sp["s"])
        row.addStretch()
        self.star_no_btn = QPushButton(tr("No thanks"))
        self.star_later_btn = QPushButton(tr("Later"))
        self.star_yes_btn = QPushButton(tr("Star on GitHub"))
        self.star_yes_btn.setDefault(True)          # the green button
        for b, choice in ((self.star_no_btn, "no"), (self.star_later_btn, "later"), (self.star_yes_btn, "star")):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, c=choice: self._star_answer(c))
            row.addWidget(b)
        box.addLayout(row)
        self.star_box.setVisible(False)
        v.addWidget(self.star_box)
        try:
            if star_ask.visible():
                self._show_star(notify=False)       # asked before the last quit, not answered yet
        except Exception:
            core.log.exception("star_ask")

    def _count_for_star(self, text):
        """After a dictation of this PC (GUI thread). Never in the way of
        the dictation: any failure is only logged."""
        try:
            if star_ask.count(history.word_count(text)):
                self._show_star(notify=True)
        except Exception:
            core.log.exception("star_ask")

    def _show_star(self, notify):
        again = star_ask.load()["state"] == star_ask.SHOWN_AGAIN
        self.star_label.setText(tr("You have dictated more than {words} words with Brepper. Brepper is free and "
                                   "open source; if you like it, a star on GitHub helps others find it.",
                                   words=f"{star_ask.WORDS:,}".replace(",", "." if i18n.language() == "de" else ",")))
        self.star_later_btn.setVisible(not again)   # the second time is the last
        self.star_box.setVisible(True)
        if notify:
            self.on_notify(tr("Enjoying Brepper? A star on GitHub helps others find it. See the main window."),
                           "normal", 8000)

    def _star_answer(self, choice):
        try:
            star_ask.answer(choice)
            if choice == "star":
                QDesktopServices.openUrl(QUrl(star_ask.URL))
        except Exception:
            core.log.exception("star_ask")
        self.star_box.setVisible(False)

    def _remember(self, text, raw, secs, ctx, mode_name):
        """Add the dictation to the history (worker thread; a full disk must
        not cost the dictation, which is already on its way)."""
        if not history.enabled(self.cfg):
            return
        try:
            history.add(self.cfg, history.make_entry(text, raw, secs, *ctx, provider=self.cfg.get("provider", ""),
                                                     mode=mode_name))
            self.bridge.history_changed.emit()
        except Exception:
            core.log.exception("could not write the history")

    # ------------------------------------------------------------------ the workstation keeps dictations?
    def _on_store_request(self, kind, cfg, privacy):
        """The workstation started or stopped asking to keep this PC's
        dictations (store_consent.py). Asks the person; no answer is no."""
        if cfg is not self.cfg and store_consent.server_key(cfg) != store_consent.server_key(self.cfg):
            store_consent.done(cfg)          # another workstation by now
            return
        name = store_consent.workstation_name(self.cfg)
        store = (privacy or {}).get("store_dictations")
        if store != store_consent.ASK:
            was_asking = store_consent.known(self.cfg).get("store") == store_consent.ASK
            store_consent.remember(self.cfg, store_consent.OFF)
            core.save_config(self.cfg)
            store_consent.done(self.cfg)
            if was_asking:
                self.on_notify(store_consent.stopped_note(name), "normal", 5000)
            return

        def answered(yes):
            self._store_box = None
            store_consent.remember(self.cfg, store_consent.ASK, yes)
            core.save_config(self.cfg)
            store_consent.done(self.cfg)
            snapshot = dict(self.cfg)
            threading.Thread(target=store_consent.report, args=(snapshot, yes), daemon=True).start()
        self._store_box = store_consent.ask(self, name, answered)

    def _on_history_changed(self):
        if self._history_win is not None and self._history_win.isVisible():
            self._history_win.refresh()

    # ------------------------------------------------------------------ last dictation, history
    def paste_last(self, refocus=False, text=None, keep=False):
        """Insert the last dictation (or text) again. From the hotkey the
        cursor is already in place; from the tray menu or the history window
        (refocus) the program that had the focus before gets it back first.
        keep: the text stays on the clipboard afterwards (pasting puts the
        previous clipboard back)."""
        text = self.last_text if text is None else text
        if not text:
            core.notify(tr("Nothing dictated yet"), timeout_ms=2500)
            return
        self._types(self._insert_worker, text, refocus, keep)

    def _types(self, fn, *args):
        """Puts words into the window in front, on a thread of its own; _dictating() knows of it."""
        t = threading.Thread(target=fn, args=args, daemon=True)
        t.start()
        self._typers = [*self._typers, t]

    def _insert_worker(self, text, refocus, keep=False):
        if refocus:
            self.focus.restore()
            time.sleep(0.35)     # the window manager hands the focus over
        else:
            time.sleep(0.15)     # the paste key itself is still on its way up
        app = polish.active_window()[0] if core.IS_WINDOWS else ""
        core.type_text(text, app, self.cfg.get("output_method", "paste"))
        if keep:
            self.bridge.to_clipboard.emit(text)

    def copy_last(self, text=None):
        text = self.last_text if text is None else text
        if not text:
            core.notify(tr("Nothing dictated yet"), timeout_ms=2500)
            return
        QApplication.clipboard().setText(text)
        core.notify(tr("Copied to the clipboard"), timeout_ms=1500)

    def open_history(self, tab=None):
        """The history window; tab: "conversations" or "recall" opens it on that tab."""
        if self._history_win is None:
            self._history_win = HistoryWindow(self)
        self._history_win.refresh()
        if tab == "conversations":
            self._history_win.tabs.setCurrentIndex(1)
        elif tab == "recall":
            self._history_win.tabs.setCurrentWidget(self._history_win.recall_page)
            self._history_win.recall_page.load()
        self._history_win.showNormal()
        self._history_win.raise_()
        self._history_win.activateWindow()

    def on_transcribed(self, text, raw="", mode_name=""):
        if text:
            QTimer.singleShot(0, lambda t=text: self._count_for_star(t))   # after the text is on its way
        dlg = self._trying()
        if dlg is not None and text:
            dlg.heard(text)                     # the first try: the words show there, whatever has the cursor
            self.last_text = text
            self.last.setPlainText(text)
            self.set_status("ready", tr("Ready"))
            return
        spot, self._spot_target = self._spot_target, None
        if spot is not None:
            # Dictated in the Spot window: the words go in at its cursor.
            spot.dictation_end(text)
            if text:
                self.last_text = text
            self._answer_target = None
            self.set_status("ready", tr("Ready"))
            return
        target, self._answer_target = self._answer_target, None
        if text and target is not None and not target.gone:
            # Dictated into an answer window: the words go into its follow-up field,
            # the windows clicked meanwhile wait there for that question.
            self._keep_sources_for(target)
            self.last_text = text
            self.last.setPlainText(text)
            target.add_to_input(text)
            self.set_status("ready", tr("Ready"))
            return
        if text:
            self.last_text = text
            # Only Windows chooses by program (paste or keystrokes).
            app = polish.active_window()[0] if core.IS_WINDOWS else ""
            method = self.cfg.get("output_method", "paste")
            shots = self._shots.pop(text, [])
            over_marked, self._marked_out = text == self._marked_out, None
            out = core.with_trailing_space(text) if self.cfg.get("trailing_space", True) and not over_marked else text
            self._types(self._type_out, out, app, method, shots)
            if raw and raw != text:
                tag = f" [{mode_name}]" if mode_name else ""
                self.last.setPlainText(text + "\n\n" + tr("— as spoken{tag}: {raw}", tag=tag, raw=raw))
            else:
                self.last.setPlainText(text)
        self.set_status("ready", tr("Ready"))

    @staticmethod
    def _type_out(text, app, method, shots=()):
        """The dictation, then the paths of the window pictures for a
        terminal, each pasted on its own after a space: pasted alone, a path
        is a dragged-in file, and Claude Code attaches the picture."""
        core.type_text(text, app, method)
        spaced = text.endswith(" ")          # the dictation's own trailing space
        for path in shots:
            if not spaced:
                core.type_text(" ", app, "type")
            spaced = False
            core.paste_alone(path, app)

    def on_notify(self, msg, urgency, timeout_ms):
        if not self.tray:
            return
        icon = (QSystemTrayIcon.MessageIcon.Critical if urgency == "critical"
                else QSystemTrayIcon.MessageIcon.Information)
        self.tray.showMessage(core.APP_NAME, msg, icon, timeout_ms)

    def on_error(self, msg):
        plain, self._plain = self._plain, ""
        dlg = self._trying()
        if dlg is not None:
            dlg.trouble(plain or msg[:300])
            self.set_status("ready", tr("Ready"))
            return
        if self.cfg.get("first_days"):
            msg = plain or msg                  # who has just begun gets the sentence, not the measurements
        self.set_status("error", tr("Error: {msg}", msg=msg[:80]))
        if self._spot is not None and self._spot.live and not self._spot_take:
            self._spot.finish(None)              # the words heard so far stay in the Spot window,
            self._spot.take_failed(msg)          # with why no more came, where it was spoken
        if self._spot_target is not None:
            target, self._spot_target = self._spot_target, None
            target.dictation_end("")
            target.take_failed(msg)
        # The window is usually hidden in the tray, so the status label alone
        # means the dictation fails without anyone noticing.
        threading.Thread(target=core.notify, args=(msg[:200], "critical", 5000), daemon=True).start()

    def _select_local_model(self):
        """The local model this PC dictates with also answers the phone and the
        other PCs (server/pool.py takes the one in use)."""
        if core.PROVIDERS.get(self.cfg.get("provider"), {}).get("is_local"):
            try:
                import local_stt
                local_stt.select(self.cfg.get("model", ""))
                local_stt.take_hints((self.cfg.get("pc_enabled") or self.cfg.get("recall_enabled")) and self.cfg.get("do_put_right", True))
            except ImportError:
                pass

    def _copy_last_field(self):
        """The button below the last dictation: copies what the field shows now."""
        QApplication.clipboard().setText(self.last.toPlainText())
        self.copy_last_btn.setIcon(theme.icon("done"))
        self.copy_last_btn.setText(tr("Copied"))
        QTimer.singleShot(1500, lambda: (self.copy_last_btn.setIcon(theme.icon("copy")),
                                         self.copy_last_btn.setText(tr("Copy"))))

    def set_status(self, state, msg):
        self._status = state, time.monotonic()
        bg, fg = STATUS_STYLES.get(state, STATUS_STYLES["ready"])
        sp = theme.SPACE
        self.face.show_state(FACES.get(state, "calm"))
        self.status_label.set_status(msg,
            f"padding: {sp['xl'] + 4}px;"
            f" border-radius: {theme.RADIUS['panel']}px; background: {bg}; color: {fg};"
            f" border: 1px solid {theme.LINE_STRONG if state == 'ready' else bg};"
        )
        if self.tray:
            self.tray.setToolTip(f"{core.APP_NAME} — {msg}")

    def on_tray(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_window()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        """Closing the window by hand (its X, Alt+F4) hides it into the tray:
        Brepper Dictate keeps listening for its key. The first time a notice
        says so. Quit in the tray menu, an update or the end of the session
        close it without being asked (not spontaneous) and quit for real, and
        so does closing without a tray icon, where nothing would bring the
        window back."""
        if event.spontaneous() and self.tray is not None and self.tray.isVisible():
            event.ignore()
            self.hide()
            if not self.cfg.get("tray_hint_shown"):
                self.cfg["tray_hint_shown"] = True
                core.save_config(self.cfg)
                core.notify(tr("Brepper Dictate keeps running in the background and still reacts to its key. "
                               "Its icon in the notification area brings the window back; Quit is in the "
                               "icon's menu."), timeout_ms=8000)
            return
        QApplication.quit()


SHOW_SERVER = "brepper-dictate-show"


def show_server_name():
    """One per user, so two people signed in on one PC each have their own."""
    import getpass
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    if core.HOME:                       # a second Brepper with a folder of its own (DICTATE_HOME)
        import zlib
        user += f"-{zlib.crc32(str(core.CONFIG_DIR).lower().encode()):08x}"
    return f"{SHOW_SERVER}-{user}"


def ask_running_to_show():
    """Started again while running (Start Menu, desktop icon): the running
    one shows its window. True when it got the message."""
    from PyQt6.QtNetwork import QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(show_server_name())
    if not sock.waitForConnected(500):
        return False
    sock.write(b"show")
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def listen_for_show(win):
    """The other half of ask_running_to_show. Returns the server (keep it)."""
    from PyQt6.QtNetwork import QLocalServer
    server = QLocalServer(win)
    name = show_server_name()
    QLocalServer.removeServer(name)        # a socket file left by a crash (Linux, macOS)
    if not server.listen(name):
        core.log.warning("no show server: %s", server.errorString())
        return server

    def on_connection():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.disconnected.connect(conn.deleteLater)
        win.show_window()

    server.newConnection.connect(on_connection)
    return server


_LOCK_FD = None


def acquire_single_instance_lock():
    """Hold an OS file lock for the lifetime of the process. The lock goes
    away with the process, so a crash never leaves a stale lock behind.
    Returns False if another Dictate holds it."""
    global _LOCK_FD
    core.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = core.CONFIG_DIR / "dictate.lock"
    fd = open(lock_path, "w")
    try:
        if core.IS_WINDOWS:
            import msvcrt
            msvcrt.locking(fd.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fd.close()
        return False
    _LOCK_FD = fd
    return True


_qt_translator = None


def install_qt_translation():
    """Qt's own words (Yes, No, Cancel, OK in message boxes) in the interface
    language, from the translations that ship with Qt."""
    global _qt_translator
    from PyQt6.QtCore import QLibraryInfo, QTranslator
    app = QApplication.instance()
    if app is None:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    if i18n.language() == "en":
        return
    t = QTranslator(app)
    if t.load(f"qtbase_{i18n.language()}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(t)
        _qt_translator = t
    else:
        core.log.debug("no Qt translation for %s", i18n.language())


_QT_SEEN: dict = {}


def _log_qt_message(kind, context, message):
    """Qt's warnings into dictate.log: the installed program has no console,
    so a window that stops drawing (Windows: "UpdateLayeredWindowIndirect
    failed") would leave no trace. Each message at most five times."""
    from PyQt6.QtCore import QtMsgType
    if kind == QtMsgType.QtDebugMsg or kind == QtMsgType.QtInfoMsg:
        return
    text = str(message)
    n = _QT_SEEN.get(text, 0) + 1
    _QT_SEEN[text] = n
    if n <= 5:
        core.log.warning("Qt: %s%s", text, " (and again from now on, not logged)" if n == 5 else "")


def log_problems():
    """Errors that would only reach a console go into dictate.log as well:
    Qt's warnings and exceptions in threads and in Qt's slots."""
    from PyQt6.QtCore import qInstallMessageHandler
    qInstallMessageHandler(_log_qt_message)
    before_thread = threading.excepthook

    def thread_error(args):
        core.log.error("error in thread %s", getattr(args.thread, "name", "?"),
                       exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        before_thread(args)
    threading.excepthook = thread_error
    before = sys.excepthook

    def error(kind, value, tb):
        core.log.error("unhandled error", exc_info=(kind, value, tb))
        before(kind, value, tb)
    sys.excepthook = error


def main():
    # Let Ctrl+C in the terminal actually kill us — Qt's C++ event loop
    # otherwise never yields to Python's SIGINT handler.
    import signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    # Threads that read a lot (the names of all programs and files, right after "Do it" is switched on) give the window its turn
    # at once: with Python's usual 5 ms it stood still for up to 2.5 s, and a key pressed then came too late.
    sys.setswitchinterval(0.0002)
    if core.IS_WINDOWS:
        # Without its own ID the taskbar files Dictate under pythonw.exe and
        # shows the Python icon.
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("winidi.Dictate")
    app = QApplication(sys.argv)
    tidy.Tidy(app)
    app.setApplicationName("Dictate")
    core.pin_mac_keyboard_layout()
    if not core.mac_may_send_keys():
        # macOS: the system's own request to allow typing (Accessibility);
        # without it no dictation could arrive anywhere.
        core.mac_may_send_keys(ask=True)
    theme.apply(app)
    app.setWindowIcon(make_app_icon())
    app.aboutToQuit.connect(polish.stop_server)
    i18n.set_language(core.load_config().get("ui_language", "auto"))
    install_qt_translation()
    if not acquire_single_instance_lock():
        if ask_running_to_show():
            sys.exit(0)
        if core.IS_LINUX:
            core.notify(tr("Brepper Dictate is already running"), urgency="low")
        else:
            QMessageBox.information(None, core.APP_NAME, tr("Brepper Dictate is already running."))
        sys.exit(0)
    core.setup_logging()
    log_problems()
    core.log.info("started")
    has_tray = QSystemTrayIcon.isSystemTrayAvailable()
    app.setQuitOnLastWindowClosed(not has_tray)
    win = MainWindow()
    win._show_server = listen_for_show(win)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
