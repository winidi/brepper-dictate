"""Copying the browser's address out of its address bar (address_copy.py),
with the X11 tools replaced: what is pressed, what is put back."""
import types

import address_copy as ac


def info(app="brave", url=""):
    return types.SimpleNamespace(app_name=app, url=url)


def test_only_what_looks_like_an_address_counts():
    for good in ("https://example.org/a?b=1", "data:text/html,x", "github.com/winidi", "localhost.test:8080/x"):
        assert ac.looks_like_url(good), good
    for bad in ("", "Hallo Welt", "zwei\nZeilen", "brepper-address-copy hallo"):
        assert not ac.looks_like_url(bad), bad


def test_only_chromium_browsers_on_x11_without_an_address(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setattr(ac.shutil, "which", lambda name: "/usr/bin/" + name)
    assert ac.possible(info())
    assert not ac.possible(info(url="https://x.org"))
    assert not ac.possible(info(app="firefox"))          # Escape keeps the keyboard in its address bar
    assert not ac.possible(info(app="code"))
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert not ac.possible(info())


class FakeX:
    """The clipboard and primary selection, the window in front, the keys."""

    def __init__(self, front="42", wm_class=b'WM_CLASS(STRING) = "brave-browser", "Brave-browser"',
                 clip=b"mein Text", primary=b"markiert", address=b"https://example.org/seite", other=b"",
                 escapes=1):
        self.front, self.wm_class, self.address, self.other = front, wm_class, address, other
        self.sel = {"clipboard": clip, "primary": primary}
        self.keys = []
        self.escapes = escapes          # how many Escapes the address bar takes to let go (Brave 1, Chromium 2)
        self.in_bar = 0                 # Escapes still needed; 0: the page has the keyboard
        self.page_escapes = 0

    def install(self, monkeypatch):
        monkeypatch.setattr(ac, "_out", self.out)
        monkeypatch.setattr(ac, "_read", lambda s: self.sel[s])
        monkeypatch.setattr(ac, "_write", lambda s, data: self.sel.__setitem__(s, data))
        monkeypatch.setattr(ac, "_key", self.key)
        monkeypatch.setattr(ac.time, "sleep", lambda s: None)

    def out(self, args):
        if args[:2] == ["xdotool", "getactivewindow"]:
            return self.front.encode()
        if args[0] == "xprop":
            return self.wm_class
        if "TARGETS" in args:
            return self.other
        return b""

    def key(self, *keys):
        self.keys.append(keys)
        if keys == ("ctrl+l", "ctrl+c"):
            self.in_bar = self.escapes
            self.sel["clipboard"] = self.address
            self.sel["primary"] = self.address
        elif keys == ("Escape",):
            if self.in_bar:
                self.in_bar -= 1
            else:
                self.page_escapes += 1
        elif keys == ("ctrl+c",) and self.in_bar:
            self.sel["clipboard"] = self.address


def test_the_address_is_copied_and_both_selections_put_back(monkeypatch):
    x = FakeX()
    x.install(monkeypatch)
    assert ac.copy_url(42) == "https://example.org/seite"
    assert x.keys == [("ctrl+l", "ctrl+c"), ("Escape",), ("ctrl+c",)]
    assert x.sel == {"clipboard": b"mein Text", "primary": b"markiert"}
    assert x.in_bar == 0 and x.page_escapes == 0


def test_escape_until_the_address_bar_lets_go_and_not_once_more(monkeypatch):
    """Chromium takes two Escapes (suggestions, then the keyboard), Brave one:
    the page must get the keyboard back and never an Escape of its own."""
    for escapes in (1, 2, 3):
        x = FakeX(escapes=escapes)
        x.install(monkeypatch)
        assert ac.copy_url(42) == "https://example.org/seite"
        assert x.keys.count(("Escape",)) == escapes and x.in_bar == 0 and x.page_escapes == 0
    x = FakeX(escapes=5)
    x.install(monkeypatch)
    ac.copy_url(42)
    assert x.keys.count(("Escape",)) == ac.MAX_ESCAPES and x.page_escapes == 0


def test_no_keys_when_the_window_is_no_longer_in_front_or_a_web_app(monkeypatch):
    x = FakeX(front="7")
    x.install(monkeypatch)
    assert ac.copy_url(42) == "" and x.keys == []
    x = FakeX(wm_class=b'WM_CLASS(STRING) = "crx_abcdef", "Brave-browser"')
    x.install(monkeypatch)
    assert ac.copy_url(42) == "" and x.keys == []


def test_a_picture_on_the_clipboard_is_left_alone(monkeypatch):
    x = FakeX(clip=None, other=b"TARGETS\nimage/png\n")
    x.install(monkeypatch)
    assert ac.copy_url(42) == "" and x.keys == []


def test_something_else_than_an_address_is_not_used_and_escape_still_goes(monkeypatch):
    x = FakeX(address=b"was ich gerade tippe")
    x.install(monkeypatch)
    assert ac.copy_url(42) == ""
    assert ("Escape",) in x.keys and x.in_bar == 0 and x.sel["clipboard"] == b"mein Text"
