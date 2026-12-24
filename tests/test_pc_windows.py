"""pc_windows.py without touching the desktop: names of keys, which windows
count, and that nothing is sent where it must not go."""
import os
import sys
import types

import pytest

import pc_windows as pw


@pytest.mark.parametrize("keys,names", [
    ("ctrl+c", ["ctrl", "c"]), ("Strg+Umschalt+T", ["ctrl", "shift", "t"]), ("shift+ctrl+t", ["ctrl", "shift", "t"]),
    ("ALT + F4", ["alt", "f4"]), ("enter", ["enter"]), ("Eingabetaste", ["enter"]), ("ctrl++", ["ctrl", "+"]),
    ("ctrl+-", ["ctrl", "-"]), ("win", ["win"]), ("Windows+E", ["win", "e"]), ("Bild ab", ["pagedown"]),
    ("Entf", ["delete"]),
    ("F5", ["f5"]), ("ctrl+0", ["ctrl", "0"])])
def test_chords(keys, names):
    assert pw.chord(keys) == names


@pytest.mark.parametrize("keys", ["", "ctrl", "ctrl+shift", "a+b", "hallo", "ctrl+hallo", "ctrl+c+v", None])
def test_no_chords(keys):
    with pytest.raises(ValueError):
        pw.chord(keys)


def win(hwnd=1, **more):
    return pw.Window(hwnd, 1, more.pop("program", "X"), "x", more.pop("title", "X"), 0, 0, 10, 10, **more)


def test_windows_are_the_same_by_handle():
    assert win(1, title="A") == win(1, title="B") and win(1) != win(2)


def test_wmctrl_lines(monkeypatch):
    out = ("0x03a00003  0 0    10   20   800  600  org.gnome.Nautilus.Org.gnome.Nautilus  host Persönlicher Ordner\n"
           "0x04c00007  0 0    0    0    1920 1080 Navigator.firefox  host Seite - mit - Strichen\n"
           "0x01000001 -1 0    0    0    1920 30   panel.Panel  host Leiste\nkaputt\n")
    found = pw.parse_wmctrl(out, active=0x04c00007)
    assert [w.title for w in found] == ["Seite - mit - Strichen", "Persönlicher Ordner"] and found[0].w == 1920


@pytest.mark.parametrize("theirs,ours,beyond", [
    (0x3000, 0x2000, True), (0x2000, 0x2000, False), (0x1000, 0x2000, False), (0x3000, 0x3000, False),
    (0, 0x2000, False)])
def test_a_program_with_more_rights_is_out_of_reach(monkeypatch, theirs, ours, beyond):
    monkeypatch.setattr(pw, "IS_WINDOWS", True)
    monkeypatch.setattr(pw, "_integrity", lambda pid: ours if pid == os.getpid() else theirs)
    assert pw.out_of_reach(win(1)) is beyond


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_our_own_level_is_known():
    assert pw._integrity(os.getpid()) >= 0x1000 and pw._integrity(0) == 0


def test_own_windows_are_known():
    assert pw.is_own(os.getpid(), "")
    assert not pw.is_own(4, "C:\\Windows\\explorer.exe")


def test_idle_is_a_number():
    assert pw.idle_seconds() >= 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestWindows:
    @pytest.fixture(autouse=True)
    def sent(self, monkeypatch):
        """Whatever a test does, no key and no click leaves it."""
        sent = []
        monkeypatch.setattr(pw, "_send", lambda items: sent.extend(items) or len(items))
        monkeypatch.setattr(pw, "_nudge", lambda: None)
        return sent

    def test_list(self):
        assert all(w.hwnd and w.title and not w.own for w in pw.windows())

    def test_nothing_happens_to_a_window_that_is_gone(self, sent):
        gone = win(0x7FFFFFF1)
        assert not pw.is_open(gone) and not pw.is_front(gone) and not pw.activate(gone)
        assert not pw.press("ctrl+c", gone) and not pw.type_text("x", gone) and not pw.scroll(1, gone)
        assert not pw.minimize(gone) and not pw.snap(gone, "left") and pw.window(gone.hwnd) is None
        assert not sent

    def test_nothing_goes_to_the_lock_screen(self, sent, monkeypatch):
        monkeypatch.setattr(pw, "locked", lambda: True)
        assert not pw.press("enter") and not pw.press("win+d") and not pw.type_text("x") and not pw.scroll(3) and not pw.activate(win())
        assert not sent and pw.why_not()

    def test_nothing_goes_to_our_own_window(self, sent, monkeypatch):
        monkeypatch.setattr(pw, "locked", lambda: False)
        monkeypatch.setattr(pw, "is_own", lambda pid, path="": True)
        monkeypatch.setattr(pw, "front", lambda own=False: None)
        assert not pw.press("enter") and not pw.type_text("x")
        assert not sent

    def test_nothing_goes_to_a_window_that_came_up_while_the_hotkey_was_let_go(self, sent, monkeypatch):
        """Letting go takes up to 0.4 s: long enough for a message to come to the front."""
        front = [1]

        class User32:
            def GetForegroundWindow(self):
                return front[0]
        for name, value in (("_user32", User32()), ("locked", lambda: False), ("out_of_reach", lambda w: False),
                            ("front", lambda own=False: None), ("is_front", lambda w: front[0] == w.hwnd),
                            ("activate", lambda w: False), ("_let_go", lambda: front.__setitem__(0, 2)),
                            ("_key", lambda *a, **k: a), ("_vks", lambda names: [1])):
            monkeypatch.setattr(pw, name, value)
        assert not pw.type_text("secret", win(1)) and not sent
        front[0] = 1
        assert not pw.press("enter", win(1)) and not sent

    def test_a_program_that_hangs_holds_nobody_up(self, monkeypatch):
        done, flags = [], []

        class User32:
            GetForegroundWindow = staticmethod(lambda: 5)
            SendMessageTimeoutW = staticmethod(lambda *a: 0)            # no answer
            GetWindowThreadProcessId = staticmethod(lambda h, _: 7)
            AttachThreadInput = staticmethod(lambda *a: True)
            IsWindow = staticmethod(lambda h: True)
            SetWindowPlacement = staticmethod(lambda h, p: flags.append(p._obj.flags) or 1)
        monkeypatch.setattr(pw, "_user32", User32())
        pw._attached(6, lambda: done.append(1))
        assert not done
        assert pw.place(win(), pw.PLACEMENT()) and flags[0] & 4             # WPF_ASYNCWINDOWPLACEMENT


def test_a_line_break_never_sends_elsewhere_either(monkeypatch):
    """Linux: Enter would send the first line of a message."""
    did = []
    monkeypatch.setattr(pw, "IS_WINDOWS", False)
    monkeypatch.setattr(pw, "IS_LINUX", True)
    monkeypatch.setattr(pw, "IS_MACOS", False)
    monkeypatch.setattr(pw, "_run", lambda cmd, timeout=2: did.append(cmd[-1]) or "")
    monkeypatch.setattr(pw.core, "type_text", lambda text, app="", method="paste": did.append(text) or True)
    assert pw.type_text("eins\nzwei") and did == ["eins", "shift+Return", "zwei"]


def test_the_desktop_and_our_own_windows_are_not_meant():
    assert pw.is_meant(win()) and not pw.is_meant(win(own=True)) and not pw.is_meant(None)
    assert not pw.IS_WINDOWS or not pw.is_meant(win(kind="Progman"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own way")
def test_longer_text_is_pasted_and_short_or_for_a_terminal_typed(monkeypatch):
    import winclip
    pasted, keys = [], []
    monkeypatch.setattr(pw, "_aim_free", lambda w: True)
    monkeypatch.setattr(pw, "_user32", types.SimpleNamespace(GetForegroundWindow=lambda: 7))
    monkeypatch.setattr(pw, "_send", lambda unit: keys.append(unit) or True)
    monkeypatch.setattr(pw, "TYPE_GAP", 0)
    monkeypatch.setattr(winclip, "paste", lambda text, sure: sure() and (pasted.append(text) or True))
    long = "Ich komme heute etwas später, bis gleich."
    note, term = types.SimpleNamespace(exe="notepad"), types.SimpleNamespace(exe="windowsterminal")
    assert pw.type_text(long, note) and pasted == [long] and not keys
    assert pw.type_text("12*13=", note) and len(keys) == 6 and pasted == [long]
    assert pw.type_text(long, term) and len(keys) == 6 + len(long) and pasted == [long]

    def held(text, sure):
        raise OSError("clipboard is held by another program")
    monkeypatch.setattr(winclip, "paste", held)
    keys.clear()
    assert pw.type_text(long, note) and len(keys) == len(long)


def test_nothing_is_typed_pasted_or_pressed_into_a_window_that_came_to_the_front_meanwhile(monkeypatch):
    """The one in front is asked for right before every letter, every shortcut and the paste, and the task whether the
    person took the keys (sure)."""
    import winclip
    out, front = [], {"now": 7}
    monkeypatch.setattr(pw, "_aim_free", lambda w: True)
    monkeypatch.setattr(pw, "locked", lambda: False)
    monkeypatch.setattr(pw, "out_of_reach", lambda w: False)
    monkeypatch.setattr(pw, "front", lambda own=False: None)
    monkeypatch.setattr(pw, "_vks", lambda names: list(names))
    monkeypatch.setattr(pw, "_pid", lambda hwnd: {7: 70, 8: 80, 9: 70}[hwnd])
    monkeypatch.setattr(pw, "_user32", types.SimpleNamespace(GetForegroundWindow=lambda: front["now"], GetAncestor=lambda h, how: h))
    monkeypatch.setattr(pw, "TYPE_GAP", 0)
    monkeypatch.setattr(pw, "KEY_GAP", 0)
    note = types.SimpleNamespace(hwnd=7, pid=70, exe="notepad")

    def send(what):
        out.append(what)
        front["now"] = front.get("next", 7)             # another window comes up right after it
        return True
    monkeypatch.setattr(pw, "_send", send)
    monkeypatch.setattr(pw, "_keys_out", send)
    front["next"] = 8
    assert pw.type_text("12*13=", note) is False and len(out) == 1
    out.clear()
    front["now"] = 7
    assert pw.press("ctrl+k ctrl+s", note) is False and len(out) == 1
    out.clear()
    front.update(now=7, next=9)                         # a new window of the same program: ctrl+n, then the next one
    assert pw.press("ctrl+n ctrl+v", note) is True and len(out) == 2
    out.clear()
    front.update(now=7, next=7)
    assert pw.press("ctrl+a", note, lambda: False) is False and pw.type_text("abc", note, lambda: False) is False and out == []

    def paste(text, sure):                              # the clipboard takes its time, and the person goes elsewhere
        front["now"] = 8
        return sure()
    monkeypatch.setattr(winclip, "paste", paste)
    assert pw.type_text("Ich komme heute etwas später, bis gleich.", note) is False and out == []
