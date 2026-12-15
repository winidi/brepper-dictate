"""Evdev-based global keyboard listener.

pynput's X11 backend goes blind on Wayland (Mutter doesn't forward global
key events to XWayland's XRecord). Reading /dev/input/event* directly via
evdev works on both Wayland and Xorg regardless of window focus, so we
prefer it over pynput's Listener whenever the input group grants access.

The Microsoft Copilot key arrives in one of two ways and both are reported
to the callback as the single core.COPILOT_KEY sentinel:
  - as KEY_ASSISTANT (0x247) on standards-compliant keyboards (kernel >= 6.6);
  - as the firmware macro Super+Shift+F23 on HP laptops (verified on a ZBook
    Ultra G1a), which have no KEY_ASSISTANT at all. F23 lives on no physical
    key of a normal keyboard, so F23 while Super and Shift are down is the
    Copilot key. The Super and Shift events themselves pass through as usual;
    the GUI does not let them cancel a recording.

Requires:
  - python3-evdev
  - membership in group `input` (sudo usermod -a -G input $USER; re-login)
"""
import errno
import glob
import grp
import logging
import os
import pwd
import select
import sys
import threading
import time
import types

import evdev
from evdev import ecodes
from pynput import keyboard

from core import COPILOT_KEY

KEY_ASSISTANT = 0x247   # spelled out: python3-evdev may predate the symbol
KEY_F23 = getattr(ecodes, "KEY_F23", 0xC1)
_HP_COPILOT_MODS = {ecodes.KEY_LEFTMETA, ecodes.KEY_LEFTSHIFT}

_KEY_MAP = {
    ecodes.KEY_LEFTCTRL:   keyboard.Key.ctrl_l,
    ecodes.KEY_RIGHTCTRL:  keyboard.Key.ctrl_r,
    ecodes.KEY_LEFTALT:    keyboard.Key.alt_l,
    ecodes.KEY_RIGHTALT:   keyboard.Key.alt_r,
    ecodes.KEY_LEFTSHIFT:  keyboard.Key.shift_l,
    ecodes.KEY_RIGHTSHIFT: keyboard.Key.shift_r,
    ecodes.KEY_LEFTMETA:   keyboard.Key.cmd_l,
    ecodes.KEY_RIGHTMETA:  keyboard.Key.cmd_r,
    ecodes.KEY_CAPSLOCK:   keyboard.Key.caps_lock,
    ecodes.KEY_PAUSE:      keyboard.Key.pause,
    ecodes.KEY_SCROLLLOCK: keyboard.Key.scroll_lock,
    ecodes.KEY_INSERT:     keyboard.Key.insert,
    ecodes.KEY_HOME:       keyboard.Key.home,
    ecodes.KEY_END:        keyboard.Key.end,
    ecodes.KEY_PAGEUP:     keyboard.Key.page_up,
    ecodes.KEY_PAGEDOWN:   keyboard.Key.page_down,
    # Esc cancels a running recording (gui.py); evdev only reads, so the
    # focused program gets the Esc as well.
    getattr(ecodes, "KEY_ESC", 1): keyboard.Key.esc,
    # Arrow keys pick a pie-menu mode while the hotkey is held (gui.py).
    ecodes.KEY_UP:         keyboard.Key.up,
    ecodes.KEY_DOWN:       keyboard.Key.down,
    ecodes.KEY_LEFT:       keyboard.Key.left,
    ecodes.KEY_RIGHT:      keyboard.Key.right,
}
for _i in range(1, 13):
    _KEY_MAP[getattr(ecodes, f"KEY_F{_i}")] = getattr(keyboard.Key, f"f{_i}")
_KEY_MAP[KEY_ASSISTANT] = COPILOT_KEY

# Mouse-side buttons (thumb rocker + gesture button on Logitech MX etc).
# Exposed as ("mouse", name) tuples so they slot into core.KEY_MAP as sentinels
# without needing a pynput.Key equivalent.
_KEY_MAP[ecodes.BTN_SIDE]    = ("mouse", "side")
_KEY_MAP[ecodes.BTN_EXTRA]   = ("mouse", "extra")
_KEY_MAP[ecodes.BTN_FORWARD] = ("mouse", "forward")
_KEY_MAP[ecodes.BTN_BACK]    = ("mouse", "back")
_KEY_MAP[ecodes.BTN_TASK]    = ("mouse", "task")


class _OtherKey:
    __slots__ = ("code",)
    def __init__(self, code): self.code = code
    def __hash__(self):       return hash(("_OtherKey", self.code))
    def __eq__(self, other):  return isinstance(other, _OtherKey) and other.code == self.code
    def __repr__(self):       return f"<OtherKey {self.code}>"


def _find_keyboards():
    """Return open evdev devices for anything that emits keys or mouse-side buttons.

    Includes real keyboards AND mice, so mouse-side buttons can be used as
    hotkeys. Left/right/middle mouse aren't in _KEY_MAP, so normal clicks
    still pass through to the OS untouched — evdev is passive-read only.
    """
    return [d for d in (_open_if_useful(p) for p in _device_paths()) if d is not None]


def _device_paths():
    return sorted(glob.glob("/dev/input/event*"))


def _node_id(path):
    """What tells one device node file from the next one udev makes at the
    same path; None when it cannot be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_ctime_ns)


_SIDE_BUTTONS = {ecodes.BTN_SIDE, ecodes.BTN_EXTRA, ecodes.BTN_FORWARD, ecodes.BTN_BACK,
                 ecodes.BTN_TASK, KEY_ASSISTANT}   # the last: a device that only carries the Copilot key


def _open_if_useful(path):
    """The device at path, opened, if it is one to read (see _find_keyboards); else None."""
    try:
        d = evdev.InputDevice(path)
    except (PermissionError, OSError):
        return None
    try:
        # Skip only the transient virtual keyboards of ydotool and dotool
        # (Brepper types through them) to avoid a typing feedback loop. "dotool"
        # matches both names. Do NOT skip other uinput devices — Solaar's
        # "solaar-keyboard" is a virtual re-emitter for Logitech hardware
        # and is often the ONLY device that delivers modifier release
        # events on this setup.
        name = (d.name or "").lower()
        if "dotool" not in name:
            all_caps = d.capabilities()
            caps = set(all_caps.get(ecodes.EV_KEY, []))
            is_keyboard = ecodes.KEY_A in caps and ecodes.KEY_Z in caps and ecodes.KEY_LEFTCTRL in caps
            is_useful_mouse = bool(caps & _SIDE_BUTTONS)
            # Any relative pointer (a mouse, not a touchpad) is read as well: its
            # motion drives the pie menu while the hotkey is held. Motion events
            # are only forwarded while track_motion is set, so the cost is a
            # dict lookup per event the rest of the time.
            is_pointer = ecodes.REL_X in set(all_caps.get(ecodes.EV_REL, []))
            if is_keyboard or is_useful_mouse or is_pointer:
                return d
    except Exception:       # noqa: BLE001 — a device that fails on asking is not read
        pass
    try:
        d.close()
    except Exception:       # noqa: BLE001
        pass
    return None


def no_access_reason():
    """Why no input device could be read: the cause first, the remedy second.

    A group change reaches only sessions started afterwards, so being in
    group `input` in the group database is not the same as this session
    having it."""
    generic = "no readable keyboard devices in /dev/input"
    try:
        group = grp.getgrnam("input")
        user = pwd.getpwuid(os.getuid())
    except KeyError:
        return generic
    if group.gr_gid in os.getgroups():
        return generic
    if user.pw_name in group.gr_mem or user.pw_gid == group.gr_gid:
        return (f"{user.pw_name} is in group `input`, but this login session started before "
                "that, so /dev/input cannot be read yet. Log out and log in again (or reboot)")
    return (f"{user.pw_name} is not in group `input`, which is needed to read /dev/input. "
            f"Run: sudo usermod -a -G input {user.pw_name}, then log out and log in again")


def translate(ev, held):
    """The key a pressed or released EV_KEY event stands for, or None when the
    event is to be dropped. `held` is the set of codes currently down; it is
    updated here and exists to recognise HP's Copilot macro (Super+Shift+F23)."""
    if ev.value == 1:
        held.add(ev.code)
    else:
        held.discard(ev.code)
    if ev.code == KEY_F23:
        if ev.value == 1:
            # The press counts only as the Copilot key; a bare F23 does not exist
            # on a normal keyboard and must never be mistaken for the hotkey.
            return COPILOT_KEY if _HP_COPILOT_MODS <= held else None
        # HP does not promise that F23 comes up before Super/Shift, so the
        # release is always the Copilot release.
        return COPILOT_KEY
    return _KEY_MAP.get(ev.code) or _OtherKey(ev.code)


# How often /dev/input is looked at for devices plugged in meanwhile (a
# keyboard replugged, a dock, a receiver after suspend). A device that goes
# away is dropped at once, from its own hang-up.
RESCAN_S = 2.0
_POLL_MASK = select.POLLIN | select.POLLERR | select.POLLHUP
log = logging.getLogger("dictate")


class Listener:
    """Drop-in replacement for pynput.keyboard.Listener."""

    def __init__(self, on_press=None, on_release=None, on_move=None):
        self._on_press = on_press
        self._on_release = on_release
        self._on_move = on_move          # on_move("rel", dx, dy) from mouse motion
        self.track_motion = False        # gui.py sets this while the hotkey is held
        self._devices = []
        self._thread = None
        self._stop_r = None
        self._stop_w = None
        self._skipped = {}            # device node -> its identity, looked at and found of no use
        self.daemon = True

    def start(self):
        self._devices = _find_keyboards()
        opened = {getattr(d, "path", None) for d in self._devices}
        self._skipped = {p: _node_id(p) for p in _device_paths() if p not in opened}
        if not self._devices:
            raise RuntimeError(no_access_reason())
        self._stop_r, self._stop_w = os.pipe()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        # stop() clears self._stop_r before it signals, so keep our own copy.
        stop_r = self._stop_r
        devices = {d.fd: d for d in self._devices}     # fd -> open device
        down = {fd: set() for fd in devices}           # fd -> key codes down on that device
        held = set()   # codes currently down, across all keyboards (for the Copilot macro)
        poller = select.poll()
        poller.register(stop_r, select.POLLIN)
        for fd in devices:
            poller.register(fd, _POLL_MASK)
        next_scan = time.monotonic() + RESCAN_S

        def drop(fd, why):
            """A device that is gone (unplugged, or a dock or receiver that
            went away): stop reading it, and let go of every key still down
            on it, so no hotkey stays held."""
            d = devices.pop(fd, None)
            try:
                poller.unregister(fd)
            except Exception:       # noqa: BLE001
                pass
            for code in sorted(down.pop(fd, ())):
                self._emit(types.SimpleNamespace(type=ecodes.EV_KEY, code=code, value=0), held)
            if d is not None:
                log.info("input device gone: %s (%s)", d.name, why)
                try:
                    d.close()
                except Exception:   # noqa: BLE001
                    pass

        def scan():
            """Open what was plugged in since the last look."""
            known = {getattr(d, "path", None) for d in devices.values()}
            for path in _device_paths():
                if path in known:
                    continue
                ident = _node_id(path)
                if ident is not None and self._skipped.get(path) == ident:
                    continue
                d = _open_if_useful(path)
                if d is None:
                    self._skipped[path] = ident
                    continue
                devices[d.fd] = d
                down[d.fd] = set()
                poller.register(d.fd, _POLL_MASK)
                log.info("input device added: %s", d.name)
            # A node number freed by an unplug comes back as another device,
            # with a node file of its own (_node_id): that one is looked at anew.
            here = set(_device_paths())
            self._skipped = {p: i for p, i in self._skipped.items() if p in here}

        try:
            while True:
                wait = max(0.0, next_scan - time.monotonic())
                try:
                    events = poller.poll(int(wait * 1000))
                except InterruptedError:
                    continue
                for fd, flags in events:
                    if fd == stop_r:
                        return
                    if fd not in devices:
                        continue
                    if flags & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                        drop(fd, "hung up")
                        continue
                    try:
                        for ev in devices[fd].read():
                            if ev.type == ecodes.EV_KEY and ev.value in (0, 1):
                                (down[fd].add if ev.value == 1 else down[fd].discard)(ev.code)
                            self._handle(ev, held)
                    except BlockingIOError:
                        pass
                    except OSError as e:
                        if e.errno in (errno.ENODEV, errno.EBADF, errno.EIO):
                            drop(fd, os.strerror(e.errno))
                if time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + RESCAN_S
                    try:
                        scan()
                    except Exception:   # noqa: BLE001 — a failing scan must not end the listener
                        log.exception("looking for new input devices failed")
        finally:
            for d in devices.values():
                try:
                    d.close()
                except Exception:
                    pass

    def _handle(self, ev, held):
        if ev.type == ecodes.EV_REL:
            if self.track_motion and self._on_move and ev.code in (ecodes.REL_X, ecodes.REL_Y):
                try:
                    if ev.code == ecodes.REL_X:
                        self._on_move("rel", ev.value, 0)
                    else:
                        self._on_move("rel", 0, ev.value)
                except Exception as e:
                    print(f"evdev move callback error: {e}", file=sys.stderr)
            return
        if ev.type != ecodes.EV_KEY or ev.value == 2:
            return   # auto-repeat; pynput hides this too
        self._emit(ev, held)

    def _emit(self, ev, held):
        key = translate(ev, held)
        if key is None:
            return
        cb = self._on_press if ev.value == 1 else self._on_release
        if cb:
            try:
                cb(key)
            except Exception as e:
                print(f"evdev callback error: {e}", file=sys.stderr)

    def stop(self):
        stop_r, stop_w = self._stop_r, self._stop_w
        if stop_w is None:
            return
        self._stop_r = None
        self._stop_w = None
        try:
            os.write(stop_w, b"x")
        except Exception:
            pass
        # Join BEFORE closing fds so select() can't race a closed descriptor.
        if self._thread:
            self._thread.join(timeout=2)
        for fd in (stop_r, stop_w):
            try:
                os.close(fd)
            except Exception:
                pass

    def join(self):
        if self._thread:
            self._thread.join()
