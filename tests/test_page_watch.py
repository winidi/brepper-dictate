"""Spots on the page in front: the browser's session file, the page's
fingerprint (the same as the server's), the watch, the sign and the window
with the Spots. No network, no real browser: a fake window backend and a
fake Trail client stand in."""
import importlib.util
import struct
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

import browser_session  # noqa: E402
import page_watch  # noqa: E402
import spot_window  # noqa: E402
import trail_client  # noqa: E402
import wm  # noqa: E402
from test_gui import _Close, app, wait_for, window  # noqa: E402,F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent


# --- the session file ------------------------------------------------------------------------

def _string(s, wide=False):
    raw = s.encode("utf-16-le") if wide else s.encode()
    n = len(s) if wide else len(raw)
    return struct.pack("<i", n) + raw + b"\0" * ((-len(raw)) % 4)


def _nav(tab, index, url, title):
    payload = struct.pack("<ii", tab, index) + _string(url) + _string(title, wide=True) + b"\0" * 12
    body = bytes([browser_session.UPDATE_TAB_NAVIGATION]) + struct.pack("<I", len(payload)) + payload
    return struct.pack("<H", len(body)) + body


def _other(command_id, size=9):
    body = bytes([command_id]) + b"\x01" * (size - 1)
    return struct.pack("<H", len(body)) + body


def _session(tmp_path, commands, app_dir=".config/BraveSoftware/Brave-Browser", cut=0):
    d = tmp_path / "home" / app_dir / "Default" / "Sessions"
    d.mkdir(parents=True, exist_ok=True)
    data = b"SNSS" + struct.pack("<i", 3) + b"".join(commands)
    f = d / "Session_13441497845124024"
    f.write_bytes(data[:len(data) - cut] if cut else data)
    return tmp_path / "home"


def test_the_address_of_the_tab_in_front_comes_from_the_session_file(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    home = _session(tmp_path, [
        _other(0), _nav(1, 0, "https://example.com/old", "Kühe & Co"),
        _other(7), _nav(2, 0, "https://brepper.com/t/ki", "KI mit Jona · Brepper Trail"),
        _nav(1, 1, "https://example.com/neu", "Kühe & Co"),       # the newest with that title wins
        _nav(3, 0, "chrome://settings/", "Einstellungen"),
    ])
    url = browser_session.url_for_title
    assert url("brave", "Kühe & Co - Brave", home) == "https://example.com/neu"
    assert url("brave", "KI mit Jona · Brepper Trail - Brave", home) == "https://brepper.com/t/ki"
    assert url("brave", "Einstellungen - Brave", home) == ""                 # not a web page
    assert url("brave", "Nie gesehen - Brave", home) == ""
    assert url("firefox", "Kühe & Co — Mozilla Firefox", home) == ""        # not read here
    assert url("google-chrome", "Kühe & Co - Google Chrome", home) == ""    # another browser's folder


def test_the_snap_browser_and_a_file_cut_off_while_written(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    home = _session(tmp_path, [_nav(1, 0, "https://a.example/x", "A"), _nav(1, 1, "https://b.example/y", "B")],
                    app_dir="snap/brave/current/.config/BraveSoftware/Brave-Browser", cut=5)
    assert browser_session.url_for_title("brave", "A - Brave", home) == "https://a.example/x"
    assert browser_session.url_for_title("brave", "B - Brave", home) == ""     # its command is cut off


def test_a_broken_session_file_gives_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    home = _session(tmp_path, [])
    f = next(home.rglob("Session_*"))
    f.write_bytes(b"SNSS\x03\0\0\0" + b"\xff\xff" + b"\x06" * 40)
    assert browser_session.url_for_title("brave", "A - Brave", home) == ""
    f.write_bytes(b"not a session")
    assert browser_session.url_for_title("brave", "A - Brave", home) == ""


def test_page_title_drops_the_browsers_name():
    t = browser_session.page_title
    assert t("Ein Artikel - Brave") == "Ein Artikel"
    assert t("A - B - Google Chrome") == "A - B"
    assert t("Nur ein Titel") == "Nur ein Titel"


# --- the fingerprint ---------------------------------------------------------------------------

def _server_urls():
    path = ROOT / "trail" / "urls.py"
    if not path.exists():
        pytest.skip("the Trail server's code is not in this copy")
    spec = importlib.util.spec_from_file_location("trail_urls_for_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_fingerprint_is_the_servers():
    server = _server_urls()
    for url in ["https://github.com/x/y", "github.com/x/y", "https://www.github.com/x/y/?utm_source=a",
                "http://github.com/x/y#top", "https://GitHub.com/x/y/", "https://example.com:8443/a?b=2&a=1",
                "https://de.wikipedia.org/wiki/M%C3%BCller", "https://bücher.de/x", "https://example.com/?fbclid=1&q=k",
                "https://example.com", "http://example.com:80/", "https://[::1]:8080/x"]:
        assert trail_client.page_key(url) == server.normalize(url).key, url
    wiki = server.normalize("https://de.wikipedia.org/wiki/M%C3%BCller").key
    assert wiki in trail_client.page_keys("de.wikipedia.org/wiki/Müller")      # as the address bar shows it
    assert trail_client.page_key("chrome://settings") == "" and trail_client.page_keys("") == []


# --- the watch ------------------------------------------------------------------------------------

BRAVE = wm.FrontWindow(wid=7, pid=4242, app_name="brave", title="Ein Artikel - Brave", x=0, y=0, w=1600, h=1000)
PAGE_URL = "https://example.com/artikel"
KEY = trail_client.page_key(PAGE_URL)
SPOT = {"id": "01a2648b-bb95-7467-ba2d-1189328b2917", "text": "<b>Lesenswert</b>, finde ich.",
        "created_at": "2026-12-11T20:00:00Z", "trail": {"slug": "ki", "name": "KI mit Jona"},
        "author": {"display_name": "Jona", "handle": "jona"},
        "replies": [{"id": "r1", "text": "Stimmt.", "created_at": "2026-12-11T20:05:00Z",
                     "author": {"display_name": "Lena", "handle": "lena"}}]}


class FakeBackend:
    can_watch = True

    def __init__(self):
        self.front = BRAVE
        self.urls = {BRAVE.title: PAGE_URL}
        self.url_reads = 0

    def front_window(self):
        return self.front

    def front_url(self, front):
        self.url_reads += 1
        return self.urls.get(front.title, "")


class FakeClient:
    def __init__(self):
        self.keys = [KEY]
        self.etag = '"e1"'
        self.calls = []
        self.spots = [dict(SPOT)]

    def page_index(self, etag=""):
        self.calls.append(("index", etag))
        return (None, etag) if etag == self.etag else (list(self.keys), self.etag)

    def page_spots(self, key):
        self.calls.append(("spots", key))
        return {"page": {"title": "Ein Artikel", "host": "example.com"}, "spots": list(self.spots)} \
            if key == KEY else {"page": None, "spots": []}

    def reply(self, spot_id, text):
        self.calls.append(("reply", spot_id, text))
        self.spots[0] = dict(self.spots[0], replies=self.spots[0]["replies"] + [
            {"id": "r2", "text": text, "created_at": "2026-12-11T21:00:00Z",
             "author": {"display_name": "Jona", "handle": "jona"}}])
        return {"id": "r2"}

    def spot_url(self, spot):
        return "http://trail.test/s/" + spot["id"]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _watch(app, cfg=None, backend=None, client=None):
    cfg = cfg if cfg is not None else {"trail_url": "http://trail.test", "trail_token": "tok"}
    backend, client, clock = backend or FakeBackend(), client or FakeClient(), Clock()
    w = page_watch.PageWatch(cfg, backend=backend, client_factory=lambda: client, clock=clock)
    w.sync = True
    events = []
    w.found.connect(lambda d: events.append(("found", d)))
    w.moved.connect(lambda f: events.append(("moved", f)))
    w.gone.connect(lambda: events.append(("gone",)))
    return w, backend, client, clock, events


def test_a_page_with_spots_in_front_shows_them(app):
    w, backend, client, clock, events = _watch(app)
    w.update()
    w.tick()
    assert events and events[0][0] == "found"
    data = events[0][1]
    assert data["key"] == KEY and data["spots"][0]["text"] == SPOT["text"] and data["title"] == "Ein Artikel"
    assert ("spots", KEY) in client.calls
    # The same page stays in front: its address is read again only while it may still change.
    clock.t += page_watch.SETTLE_S + 1
    reads = backend.url_reads
    w.tick()
    w.tick()
    assert backend.url_reads == reads and events[-1][0] == "moved"
    assert sum(1 for c in client.calls if c[0] == "spots") == 1


def test_no_spots_no_sign_and_nothing_asked(app):
    backend = FakeBackend()
    backend.urls = {BRAVE.title: "https://example.com/anderes"}
    w, backend, client, clock, events = _watch(app, backend=backend)
    w.update()
    w.tick()
    assert events == [] and not any(c[0] == "spots" for c in client.calls)     # the server learns nothing


def test_another_program_in_front_hides_it_and_brepper_itself_does_not(app):
    import os
    w, backend, client, clock, events = _watch(app)
    w.update()
    w.tick()
    backend.front = wm.FrontWindow(wid=9, pid=os.getpid(), app_name="python3", title="Spots: Ein Artikel")
    w.tick()
    assert events[-1][0] == "found"                     # Brepper's own window: all stays
    backend.front = wm.FrontWindow(wid=8, pid=1, app_name="gnome-terminal-server", title="bash")
    w.tick()
    assert events[-1] == ("gone",)
    backend.front = BRAVE
    w.tick()
    assert events[-1][0] == "found"


def test_closing_the_sign_keeps_it_away_for_that_page(app):
    w, backend, client, clock, events = _watch(app)
    w.update()
    w.tick()
    w.dismiss()
    assert events[-1] == ("gone",)
    backend.front = wm.FrontWindow(wid=8, pid=1, app_name="gnome-terminal-server", title="bash")
    w.tick()
    backend.front = BRAVE
    w.tick()
    assert events[-1] == ("gone",)


def test_off_when_signed_out_or_switched_off(app):
    for cfg in ({"trail_url": "http://trail.test", "trail_token": ""},
                {"trail_url": "http://trail.test", "trail_token": "tok", "trail_page_spots": False}):
        w, backend, client, clock, events = _watch(app, cfg=cfg)
        w.update()
        w.tick()
        assert events == [] and client.calls == [] and backend.url_reads == 0


def test_the_list_is_fetched_again_later_and_an_unchanged_one_costs_nothing(app):
    w, backend, client, clock, events = _watch(app)
    w.update()
    assert client.calls == [("index", "")]
    clock.t += page_watch.INDEX_EVERY_S + 1
    w.tick()
    assert ("index", '"e1"') in client.calls and w.keys == {KEY}           # 304: the list stays
    w.refresh_index()                                                       # after posting a Spot
    assert client.calls.count(("index", '"e1"')) == 2


def test_the_client_asks_with_the_etag_and_takes_a_304():
    from test_trail import FakeResponse, FakeSession
    session = FakeSession({
        "GET /me/page-keys": FakeResponse(200, {"keys": [KEY, "nicht-hex"]}, headers={"ETag": '"e1"'})})
    client = trail_client.TrailClient("http://trail.test", token="tok", session=session)
    assert client.page_index() == ([KEY], '"e1"')
    session.routes["GET /me/page-keys"] = FakeResponse(304, None, headers={"ETag": '"e1"'})
    assert client.page_index('"e1"') == (None, '"e1"')
    assert session.calls[-1][4].get("If-None-Match") == '"e1"'
    assert client.page_spots("../../etwas") == {"page": None, "spots": []}  # never another path
    with pytest.raises(trail_client.TrailError):
        client.reply("../x", "Hallo")


# --- the sign and the window -------------------------------------------------------------------

def test_the_sign_names_the_spots_and_the_trail(app):
    data = {"front": BRAVE, "spots": [SPOT, dict(SPOT, trail={"name": "Meine Spots"})]}
    assert page_watch.sign_text(data) == "2 Spots · KI mit Jona und 1 weitere" or \
        page_watch.sign_text(data) == "2 Spots · KI mit Jona and 1 more"
    assert page_watch.sign_text({"spots": [SPOT]}).startswith("1 Spot · KI mit Jona")
    sign = page_watch.PageSign()
    sign.show_for(dict(data, spots=[SPOT]))
    assert sign.isVisible() and sign.x() > BRAVE.w // 2
    sign.hide()


def _labels(w):
    from PyQt6.QtWidgets import QLabel
    return [lb.text() for lb in w.findChildren(QLabel)]


def test_the_window_shows_spots_and_replies_as_plain_text_and_sends_a_reply(app, monkeypatch):
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    client = FakeClient()
    win = page_watch.PageSpotsWindow({"trail_url": "http://trail.test", "trail_token": "tok"},
                                     client_factory=lambda: client)
    data = {"key": KEY, "url": PAGE_URL, "title": "Ein Artikel", "front": BRAVE,
            "page": {"title": "Ein Artikel", "host": "example.com"}, "spots": list(client.spots)}
    win.show_page(data, near=BRAVE)
    texts = _labels(win)
    assert "<b>Lesenswert</b>, finde ich." in texts and "Stimmt." in texts     # shown as written, not as HTML
    from PyQt6.QtWidgets import QToolButton
    reply_btn = next(b for b in win.findChildren(QToolButton) if b.text() in ("Reply", "Antworten"))
    reply_btn.click()
    assert win.box is not None
    win.box.setPlainText("Sehe ich auch so.")
    win.send()
    assert ("reply", SPOT["id"], "Sehe ich auch so.") in client.calls
    assert "Sehe ich auch so." in _labels(win) and win.box is None              # shown, box closed
    win.close()


def test_the_hotkey_dictates_into_the_reply_box(app, monkeypatch):
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    client = FakeClient()
    win = page_watch.PageSpotsWindow({"trail_url": "http://trail.test", "trail_token": "tok"},
                                     client_factory=lambda: client)
    win.show_page({"key": KEY, "url": PAGE_URL, "title": "Ein Artikel", "front": BRAVE, "page": None,
                   "spots": list(client.spots)})
    from PyQt6.QtWidgets import QToolButton
    next(b for b in win.findChildren(QToolButton) if b.text() in ("Reply", "Antworten")).click()
    win.box.setPlainText("Ja.")
    win.box.moveCursor(win.box.textCursor().MoveOperation.End)
    win.dictation_start()
    win.dictation_live("und noch")
    win.dictation_end("und noch etwas dazu")
    assert win.box.toPlainText() == "Ja. Und noch etwas dazu" and not win.busy
    win.dictation_start()
    win.dictation_end("")                                   # thrown away: the text stays as it was
    assert win.box.toPlainText() == "Ja. Und noch etwas dazu"
    win.take_failed("Deine Sprechzeit ist aufgebraucht.")   # refused (gui.on_error): why, under the reply
    assert not win.box_note.isHidden() and win.box_note.text() == "Deine Sprechzeit ist aufgebraucht."
    win.close()


def test_the_main_window_sends_the_hotkeys_words_to_the_spots_window(window, app, monkeypatch):
    class Target:
        def __init__(self):
            self.got = []

        def wants_dictation(self):
            return True

        def dictation_start(self):
            self.got.append("start")

        def dictation_end(self, text):
            self.got.append(text)
    window._page_win = Target()
    window.on_press()
    assert window._spot_target is window._page_win
    window.on_transcribed("Hallo")
    assert window._page_win.got == ["start", "Hallo"]


# --- the window and its page, in the main window ------------------------------------------------

OTHER_URL = "https://example.com/zweiter"
OTHER_KEY = trail_client.page_key(OTHER_URL)
OTHER = wm.FrontWindow(wid=7, pid=4242, app_name="brave", title="Zweiter - Brave", x=0, y=0, w=1600, h=1000)
TERMINAL = wm.FrontWindow(wid=8, pid=1, app_name="gnome-terminal-server", title="bash")


class TwoPages(FakeClient):
    def __init__(self):
        super().__init__()
        self.keys = [KEY, OTHER_KEY]

    def page_spots(self, key):
        if key == OTHER_KEY:
            return {"page": {"title": "Zweiter", "host": "example.com"}, "spots": [dict(SPOT, id="s2")]}
        return super().page_spots(key)


def _wired(window, app, monkeypatch, open_right_away=True):
    """The main window with the watch wired as _start_page_watch does (the fixture leaves it off)."""
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    client = TwoPages()
    monkeypatch.setattr(trail_client.TrailClient, "from_config", classmethod(lambda cls, cfg: client))
    window.cfg.update(trail_url="http://trail.test", trail_token="tok", trail_page_open=open_right_away)
    backend = FakeBackend()
    backend.urls[OTHER.title] = OTHER_URL
    w, backend, client, clock, events = _watch(app, cfg=window.cfg, backend=backend, client=client)
    window._page_watch = w
    w.found.connect(window._on_page_spots)
    w.moved.connect(window._on_page_moved)
    w.gone.connect(window._on_page_gone)
    w.update()
    return w, backend


def _in_front(w, backend, front):
    backend.front = front
    w.tick()


def _reply_typed(win, text):
    from PyQt6.QtWidgets import QToolButton
    next(b for b in win.findChildren(QToolButton) if b.text() in ("Reply", "Antworten")).click()
    win.box.setPlainText(text)


def _done(window):
    for widget in (window._page_win, window._page_sign):
        if widget is not None:
            widget.hide()


def test_the_window_that_opened_by_itself_goes_and_comes_with_its_page(window, app, monkeypatch):
    import os
    w, backend = _wired(window, app, monkeypatch)
    w.tick()
    win = window._page_win
    assert win.isVisible() and win.testAttribute(page_watch.Qt.WidgetAttribute.WA_ShowWithoutActivating)
    _in_front(w, backend, TERMINAL)
    assert not win.isVisible()                          # its page is gone: so is the window
    _in_front(w, backend, BRAVE)
    assert win.isVisible() and win.data["key"] == KEY   # back with it, still without the keyboard
    _in_front(w, backend, wm.FrontWindow(wid=9, pid=os.getpid(), app_name="python3", title="Spots: Ein Artikel"))
    assert win.isVisible()                              # Brepper's own window in front: all stays
    _done(window)


def test_a_reply_under_way_keeps_the_window_and_its_words(window, app, monkeypatch):
    w, backend = _wired(window, app, monkeypatch)
    w.tick()
    win = window._page_win
    _reply_typed(win, "Sehe ich auch so.")
    _in_front(w, backend, TERMINAL)
    assert win.isVisible()                              # the page went, the reply stays
    _in_front(w, backend, BRAVE)
    assert win.isVisible() and win.box.toPlainText() == "Sehe ich auch so."
    _in_front(w, backend, OTHER)                        # another page with Spots: its sign, the words stay
    assert window._page_sign.isVisible() and win.data["key"] == KEY
    assert win.box.toPlainText() == "Sehe ich auch so."
    _done(window)


def test_closed_by_hand_its_page_gets_the_sign_until_a_restart(window, app, monkeypatch):
    w, backend = _wired(window, app, monkeypatch)
    w.tick()
    win = window._page_win
    win.closeEvent(_Close(spontaneous=False))           # Quit closes it unasked: nothing to remember
    assert window._page_sign is None and KEY not in window._page_closed
    win.closeEvent(_Close(spontaneous=True))            # its ×
    win.hide()
    assert window._page_sign.isVisible()                # the Spots stay one click away
    _in_front(w, backend, TERMINAL)
    _in_front(w, backend, BRAVE)
    assert window._page_sign.isVisible() and not win.isVisible()
    _in_front(w, backend, OTHER)                        # another page still opens by itself
    assert win.isVisible() and win.data["key"] == OTHER_KEY and not window._page_sign.isVisible()
    _in_front(w, backend, BRAVE)                        # back: that window goes with its page, the sign comes
    assert not win.isVisible() and window._page_sign.isVisible()
    window._page_sign.opened.emit()
    assert win.isVisible() and win.data["key"] == KEY
    _done(window)


def test_the_window_opened_from_the_sign_stays_when_the_page_goes(window, app, monkeypatch):
    w, backend = _wired(window, app, monkeypatch, open_right_away=False)
    w.tick()
    assert window._page_win is None and window._page_sign.isVisible()
    window._page_sign.opened.emit()
    win = window._page_win
    assert win.isVisible() and not window._page_sign.isVisible()
    _in_front(w, backend, TERMINAL)
    assert win.isVisible()                              # opened on purpose: closed on purpose
    _done(window)


# --- one thread per page and Trail -------------------------------------------------------------

def test_the_client_marks_a_spot_that_went_into_a_thread():
    from test_trail import FakeResponse, FakeSession
    root = {"id": SPOT["id"], "text": "Erster"}
    session = FakeSession({"POST /t/ki/spots": FakeResponse(200, {"spot": root, "reply": {"id": "r9"},
                                                                  "threaded": True})})
    client = trail_client.TrailClient("http://trail.test", token="tok", session=session)
    got = client.post_spot("ki", PAGE_URL, "Noch etwas")
    assert got["id"] == SPOT["id"] and got["threaded"] is True
    session.routes["POST /t/ki/spots"] = FakeResponse(200, {"spot": root})
    assert client.post_spot("ki", PAGE_URL, "Neu")["threaded"] is False


def test_the_spot_window_says_before_posting_that_the_words_join_the_thread(app, monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint
    from test_trail import FakeClient as SpotClient
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")

    class Client(SpotClient):
        threaded = True

        def page_spots(self, key):
            self.calls.append(("page_spots", key))
            return {"page": None, "spots": [dict(SPOT)] if key == KEY else []}

        def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False):
            self.calls.append(("spot", slug, url, text, draft_id, topic_id))
            return {"id": SPOT["id"], "threaded": self.threaded}
    client = Client()
    cfg = {"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "ki"}
    w = spot_window.SpotWindow(cfg, client_factory=lambda: client)
    w.begin(PAGE_URL, "Ein Artikel - Brave", at=QPoint(600, 400), live=False)
    assert w.thread is not None and w.thread_note.isVisibleTo(w) and "Jona" in w.thread_note.text()
    assert w.post_btn.text() in ("Reply", "Antworten") and not w.topic_btn.isVisibleTo(w)
    w.text.setPlainText("Noch ein Gedanke dazu.")
    w.post()
    assert client.calls[-1][0] == "spot"
    assert w.notice.label.text() in ("Added as a reply", "Als Antwort angehängt")
    w.notice.hide()
    # Another page: no thread, the usual Spot.
    client.threaded = False
    w.begin("https://example.com/anderes", "Anderes - Brave", at=QPoint(600, 400), live=False)
    assert w.thread is None and not w.thread_note.isVisibleTo(w) and w.post_btn.text() in ("Post", "Posten")
    w.text.setPlainText("Neu.")
    w.post()
    assert w.notice.label.text() in ("Posted", "Gepostet")
    w.notice.hide()
    w.close()


# --- private pages ----------------------------------------------------------------------------

def test_the_spot_window_warns_about_a_private_page_except_in_my_spots(app, monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint
    from test_trail import FakeClient as SpotClient
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")
    grok = "https://grok.com/c/00000000-0000-4000-8000-000000000001"

    class Client(SpotClient):
        def page_preview(self, url):
            page = super().page_preview(url)
            if "grok.com/c/" in url:
                page["private"] = {"kind": "app", "message": "Das ist ein privater Grok-Chat.",
                                   "hint": "In Grok auf Teilen tippen."}
            return page

        def page_spots(self, key):
            return {"page": None, "spots": []}

        def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False):
            self.calls.append(("spot", slug, url, text, confirm_private))
            return {"id": SPOT["id"]}
    client = Client()
    cfg = {"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "ki"}
    w = spot_window.SpotWindow(cfg, client_factory=lambda: client)
    w.begin(grok, "Grok - Brave", at=QPoint(600, 400), live=False)
    assert w.private_box.isVisibleTo(w) and "Grok-Chat" in w.private_text.text() and "Teilen" in w.private_text.text()
    assert w.post_btn.text() in ("Post anyway", "Trotzdem posten")
    w.text.setPlainText("Schaut mal.")
    w.post()
    assert client.calls[-1] == ("spot", "ki", grok, "Schaut mal.", True)              # posted anyway, on purpose
    w.notice.hide()
    w.begin(grok, "Grok - Brave", at=QPoint(600, 400), live=False)
    w.choose_trail("meine")                                                       # only for me: no warning
    assert not w.private_box.isVisibleTo(w) and w.post_btn.text() in ("Post", "Posten")
    w.text.setPlainText("Für mich.")
    w.post()
    assert client.calls[-1] == ("spot", "meine", grok, "Für mich.", False)
    w.notice.hide()
    w.close()


FEED = {"kind": "feed", "title": "Das ist ein Feed",
        "message": "Jeder sieht hier etwas anderes, und gleich steht hier etwas Neues. Später weiß niemand mehr, "
                   "welchen Beitrag du meinst.",
        "hint": "Öffne den Beitrag selbst und setz den Spot dort. Meist reicht ein Klick auf die Uhrzeit oder "
                "das Datum des Beitrags."}


def test_the_spot_window_warns_about_a_feed_also_in_my_spots(app, monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint
    from test_trail import FakeClient as SpotClient
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")

    class Client(SpotClient):
        def page_preview(self, url):
            return {**super().page_preview(url), "private": dict(FEED) if url == "https://x.com/home" else None}

        def page_spots(self, key):
            return {"page": None, "spots": []}

        def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False):
            self.calls.append(("spot", slug, text, confirm_private))
            return {"id": SPOT["id"]}
    client = Client()
    w = spot_window.SpotWindow({"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "meine"},
                               client_factory=lambda: client)
    w.begin("https://x.com/home", "Home / X - Brave", at=QPoint(600, 400), live=False)
    shown = w.private_text.text()
    assert w.private_box.isVisibleTo(w) and shown.startswith("Das ist ein Feed: Jeder sieht hier etwas anderes")
    assert "Uhrzeit" in shown and "privat" not in shown and "Link, den alle" not in shown
    assert w.post_btn.text() in ("Post anyway", "Trotzdem posten")
    w.text.setPlainText("Für später.")
    w.post()
    assert client.calls[-1] == ("spot", "meine", "Für später.", True)
    w.notice.hide()
    w.close()


def test_the_spot_window_asks_in_my_spots_when_the_server_names_a_feed(app, monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint
    from test_trail import FakeClient as SpotClient
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")

    class Client(SpotClient):
        def page_spots(self, key):
            return {"page": None, "spots": []}

        def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False):
            self.calls.append(("spot", confirm_private))
            if not confirm_private:      # posted before the preview came back
                raise trail_client.TrailError(FEED["message"] + " " + FEED["hint"], "private_page", 409)
            return {"id": SPOT["id"]}
    client = Client()
    w = spot_window.SpotWindow({"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "meine"},
                               client_factory=lambda: client)
    w.begin("https://www.youtube.com/", "YouTube - Brave", at=QPoint(600, 400), live=False)
    w.text.setPlainText("Merken.")
    w.post()
    assert client.calls[-1] == ("spot", False) and w.private_box.isVisibleTo(w) and w.isVisible()
    assert "Jeder sieht hier" in w.private_text.text() and w.text.toPlainText() == "Merken."
    w.post()
    assert client.calls[-1] == ("spot", True)
    w.notice.hide()
    w.close()


def test_the_spot_window_asks_when_the_server_finds_the_page_private(app, monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint
    from test_trail import FakeClient as SpotClient
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")

    class Client(SpotClient):
        def page_spots(self, key):
            return {"page": None, "spots": []}

        def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False):
            self.calls.append(("spot", confirm_private))
            if not confirm_private:
                raise trail_client.TrailError("Diese Seite ist hinter einer Anmeldung.", "private_page", 409)
            return {"id": SPOT["id"]}
    client = Client()
    w = spot_window.SpotWindow({"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "ki"},
                               client_factory=lambda: client)
    w.begin("https://app.example.net/projekt/42", "Projekt - Brave", at=QPoint(600, 400), live=False)
    w.text.setPlainText("Hier.")
    w.post()
    assert client.calls[-1] == ("spot", False) and w.private_box.isVisibleTo(w) and w.isVisible()
    assert "Anmeldung" in w.private_text.text() and w.text.toPlainText() == "Hier."      # nothing lost
    w.post()
    assert client.calls[-1] == ("spot", True)
    w.notice.hide()
    w.close()
