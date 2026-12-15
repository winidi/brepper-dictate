"""Keyboards plugged out and in while the listener runs: a device that goes
away is dropped at once (no spinning on its dead descriptor), keys still down
on it are let go, and a device plugged in later is read too."""
import errno
import os
import threading
import time
import types

import pytest

pytest.importorskip("grp", reason="the evdev listener is Linux only")

import evdev_listener  # noqa: E402
from evdev import ecodes  # noqa: E402

CTRL = evdev_listener._KEY_MAP[ecodes.KEY_LEFTCTRL]


class FakeDev:
    """A device backed by a pipe: write() makes it readable, unplug() makes
    its next read fail as a vanished evdev node does (ENODEV)."""

    def __init__(self, path, name="Fake Keyboard"):
        self.path, self.name = path, name
        self.fd, self._w = os.pipe()
        self.events, self.gone, self.reads, self.closed = [], False, 0, False

    def send(self, code, value):
        self.events.append(types.SimpleNamespace(type=ecodes.EV_KEY, code=code, value=value))
        os.write(self._w, b"x")

    def unplug(self):
        self.gone = True
        os.write(self._w, b"x")

    def hang_up(self):
        os.close(self._w)

    def read(self):
        self.reads += 1
        if self.gone:
            raise OSError(errno.ENODEV, "No such device")
        os.read(self.fd, 4096)
        out, self.events = self.events, []
        return out

    def close(self):
        if not self.closed:
            self.closed = True
            os.close(self.fd)


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def world(monkeypatch):
    nodes = {}

    monkeypatch.setattr(evdev_listener, "RESCAN_S", 0.05)
    monkeypatch.setattr(evdev_listener, "_device_paths", lambda: sorted(nodes))
    monkeypatch.setattr(evdev_listener, "_open_if_useful", lambda p: nodes.get(p))
    monkeypatch.setattr(evdev_listener, "_find_keyboards", lambda: [d for _, d in sorted(nodes.items())])
    pressed, released = [], []
    lst = evdev_listener.Listener(on_press=pressed.append, on_release=released.append)
    yield types.SimpleNamespace(nodes=nodes, lst=lst, pressed=pressed, released=released)
    lst.stop()


def test_an_unplugged_keyboard_lets_go_of_its_keys_and_is_dropped(world):
    kb = world.nodes["/dev/input/event3"] = FakeDev("/dev/input/event3")
    world.lst.start()
    kb.send(ecodes.KEY_LEFTCTRL, 1)
    assert wait_for(lambda: world.pressed == [CTRL])
    del world.nodes["/dev/input/event3"]
    kb.unplug()
    assert wait_for(lambda: world.released == [CTRL])     # the held hotkey does not stick
    assert wait_for(lambda: kb.closed)
    reads = kb.reads
    time.sleep(0.2)
    assert kb.reads == reads                               # no spinning on the dead node
    assert world.lst._thread.is_alive()


def test_a_hung_up_device_is_dropped_too(world):
    kb = world.nodes["/dev/input/event3"] = FakeDev("/dev/input/event3")
    world.lst.start()
    del world.nodes["/dev/input/event3"]
    kb.hang_up()
    assert wait_for(lambda: kb.closed)
    assert world.lst._thread.is_alive()


def test_a_keyboard_plugged_in_later_is_read(world):
    world.nodes["/dev/input/event3"] = FakeDev("/dev/input/event3")
    world.lst.start()
    later = world.nodes["/dev/input/event9"] = FakeDev("/dev/input/event9", "Replugged Keyboard")
    assert _polled(world.lst, later)
    later.send(ecodes.KEY_LEFTCTRL, 1)
    later.send(ecodes.KEY_LEFTCTRL, 0)
    assert wait_for(lambda: world.pressed == [CTRL] and world.released == [CTRL])


def test_replugged_as_the_same_node_after_all_were_gone(world):
    kb = world.nodes["/dev/input/event3"] = FakeDev("/dev/input/event3")
    world.lst.start()
    del world.nodes["/dev/input/event3"]
    kb.unplug()
    assert wait_for(lambda: kb.closed)
    back = world.nodes["/dev/input/event3"] = FakeDev("/dev/input/event3")
    assert wait_for(lambda: _polled(world.lst, back))
    back.send(ecodes.KEY_LEFTCTRL, 1)
    assert wait_for(lambda: world.pressed == [CTRL])


def test_stop_still_ends_the_reader_at_once(world):
    world.nodes["/dev/input/event3"] = FakeDev("/dev/input/event3")
    world.lst.start()
    t = time.monotonic()
    world.lst.stop()
    assert not world.lst._thread.is_alive() and time.monotonic() - t < 0.5


def _polled(lst, dev):
    """True once the listener reads dev: a byte written to it gets consumed."""
    os.write(dev._w, b"x")
    return wait_for(lambda: dev.reads > 0, 0.5)
