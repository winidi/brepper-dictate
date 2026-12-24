"""Brepper Trail in the desktop app: the client (pairing, posting, errors),
"% gesprochen", the place Spot on the circle and the Spot window. No
network: a fake HTTP session stands in for the server, a fake client for
the window."""
import json

import threading

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QPoint  # noqa: E402

import core  # noqa: E402
import gui  # noqa: E402
import pie  # noqa: E402
import spot_window  # noqa: E402
import trail_client  # noqa: E402
from test_gui import _real_pointer, app, wait_for, window  # noqa: E402,F401  (fixtures)


# --- "% gesprochen" ------------------------------------------------------------------------

def test_spoken_share_follows_the_contract():
    share = trail_client.spoken_share
    assert share("Das ist ein Test", "Das ist ein Test") == 100
    assert share("das ist ein test", "Das ist ein kleiner Test.") == 80           # 4 of 5 words
    assert share("", "Getippt, nicht gesprochen") == 0
    assert share("etwas", "") == 0 and share("etwas", "  ,. ") == 0
    assert share("Rock'n'Roll ist e-mail", "rock'n'roll IST E-Mail") == 100           # [\w'-]+, lowercase
    assert share("eins zwei drei", "drei zwei eins") == 33                         # matching blocks, in order


def test_spoken_share_matches_the_server():
    server = pytest.importorskip("trail.spoken")
    pairs = [("Also ich finde die Seite gut weil sie kurz ist", "Ich finde die Seite gut, weil sie kurz ist."),
             ("äh ja das Modell läuft lokal", "Das Modell läuft lokal auf meinem Laptop."),
             ("one two three four", "four three two one"), ("", "x"), ("x", "")]
    for draft, final in pairs:
        assert trail_client.spoken_share(draft, final) == server.spoken_share(draft, final)


# --- the client, against a fake server ---------------------------------------------------------

class FakeResponse:
    def __init__(self, status, body=None, content=b"", headers=None):
        self.status_code = status
        self._body = body
        self.content = content
        self.headers = headers or {}
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


BROWSER_CODE = "c0de-from-the-browser_0123456789"


class FakeSession:
    """Answers like the Trail server; records every request."""

    def __init__(self, routes=None):
        self.calls = []
        self.routes = dict(routes or {})
        self.polls = 0

    def request(self, method, url, json=None, params=None, headers=None, timeout=None):
        assert timeout, "every call has a timeout"
        path = url.split("/api/trail", 1)[1]
        self.calls.append((method, path, json, params, dict(headers or {})))
        key = f"{method} {path}"
        if key in self.routes:
            got = self.routes[key]
            return got(json) if callable(got) else got
        if key == "POST /devices/pair":
            return FakeResponse(200, {"pair_id": "p1", "secret": "s3cret", "approve_url": "http://t/geraet/p1",
                                      "expires_at": "2026-12-11T10:30:00Z"})
        if key == "GET /devices/pair/p1":
            self.polls += 1
            if (params or {}).get("code") == BROWSER_CODE:
                return FakeResponse(200, {"status": "approved", "device_token": "dev-token-1",
                                          "me": {"handle": "lena"}})
            return FakeResponse(200, {"status": "pending" if self.polls < 3 else "approved"})
        if key == "POST /drafts":
            return FakeResponse(200, {"draft_id": "draft-1"})
        if key.startswith("POST /t/") and key.endswith("/spots"):
            return FakeResponse(200, {"spot": {"id": "01a2648b-bb95-7467-ba2d-1189328b2917", "text": json["text"]}})
        return FakeResponse(404, {"error": "not_found", "message": "Nicht gefunden."})

    def get(self, url, timeout=None):
        self.calls.append(("GET", url, None, None, {}))
        return FakeResponse(200, content=b"PNG")


def test_pairing_hands_out_the_token_only_with_the_browsers_code():
    session = FakeSession()
    client = trail_client.TrailClient("http://trail.test/", session=session)
    pair = client.pair_start("Brepper Dictate (box)", "linux", callback_port=43210)
    assert pair["approve_url"] == "http://t/geraet/p1"
    slept = []
    codes = iter([None, None, None, None, BROWSER_CODE])     # approved at the 3rd look, code at the 5th
    got = client.pair_wait(pair["pair_id"], pair["secret"], sleep=slept.append, interval=2.0,
                           code=lambda: next(codes))
    assert got == {"device_token": "dev-token-1", "me": {"handle": "lena"}}
    assert slept == [2.0] * 4                                        # every 2 s until the code is there
    first = session.calls[0]
    assert first[:2] == ("POST", "/devices/pair") and first[2] == {"device_name": "Brepper Dictate (box)",
                                                                     "platform": "linux", "callback_port": 43210}
    assert "Authorization" not in first[4]                              # pairing needs no account
    assert session.calls[1][3] == {"secret": "s3cret"}
    assert session.calls[-1][3] == {"secret": "s3cret", "code": BROWSER_CODE}


def test_pairing_without_the_code_never_gets_a_token():
    """Approved by someone, but the code went to another computer (a pairing
    link sent around): this app keeps waiting and gives up."""
    session = FakeSession()
    client = trail_client.TrailClient("http://trail.test", session=session)
    now = [0.0]

    def sleep(s):
        now[0] += s
    assert client.pair_wait("p1", "s3cret", sleep=sleep, clock=lambda: now[0]) is None


def _callback_get(port, path, host=None):
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}"})
    r = conn.getresponse()
    body = r.read().decode()
    conn.close()
    return r.status, body


def test_pair_callback_takes_only_its_own_pairing_once():
    cb = trail_client.PairCallback()
    try:
        path = f"/trail-paired?pair_id=p1&code={BROWSER_CODE}"
        assert _callback_get(cb.port, path)[0] == 400 and cb.code is None          # before pair_start answered
        cb.pair_id = "p1"
        assert _callback_get(cb.port, "/trail-paired?pair_id=p2&code=" + BROWSER_CODE)[0] == 400
        assert _callback_get(cb.port, "/trail-paired?pair_id=p1&code=short")[0] == 400
        assert _callback_get(cb.port, path, host="evil.example:80")[0] == 400       # DNS rebinding
        assert _callback_get(cb.port, "/other?pair_id=p1&code=" + BROWSER_CODE)[0] == 400
        assert cb.code is None and not cb.arrived.is_set()
        status, body = _callback_get(cb.port, path)
        assert status == 200 and "Brepper" in body and BROWSER_CODE not in body
        assert cb.code == BROWSER_CODE and cb.arrived.is_set()
        assert _callback_get(cb.port, f"/trail-paired?pair_id=p1&code=x{BROWSER_CODE}")[0] == 400
        assert cb.code == BROWSER_CODE                                              # the first one stays
    finally:
        cb.close()


def test_spot_link_only_for_a_real_spot_id():
    client = trail_client.TrailClient("https://brepper.com")
    good = "01a2648b-bb95-7467-ba2d-1189328b2917"
    assert client.spot_url({"id": good}) == f"https://brepper.com/s/{good}"
    assert client.spot_url({"id": '" onclick="x'}) == ""
    assert client.spot_url({}) == ""


def test_pairing_gives_up_after_ten_minutes_and_on_expiry():
    session = FakeSession({"GET /devices/pair/p1": FakeResponse(200, {"status": "pending"})})
    client = trail_client.TrailClient("http://trail.test", session=session)
    now = [0.0]

    def sleep(s):
        now[0] += s
    assert client.pair_wait("p1", "x", sleep=sleep, clock=lambda: now[0]) is None
    assert 295 <= len(session.calls) <= 301                             # 600 s at one look every 2 s
    session.routes["GET /devices/pair/p1"] = FakeResponse(200, {"status": "expired"})
    with pytest.raises(trail_client.TrailError) as e:
        client.pair_wait("p1", "x", sleep=sleep)
    assert e.value.code == "expired"


def test_posting_sends_the_draft_then_the_spot_with_the_device_token():
    session = FakeSession()
    client = trail_client.TrailClient("http://trail.test", "dev-token-1", session=session)
    draft = client.create_draft("also ich finde das gut", 4.04)
    spot = client.post_spot("ki", "https://example.org/a", "Ich finde das gut.", draft, "t1")
    assert spot["id"] == "01a2648b-bb95-7467-ba2d-1189328b2917" and client.spot_url(spot) == "http://trail.test/s/01a2648b-bb95-7467-ba2d-1189328b2917"
    (m1, p1, b1, _, h1), (m2, p2, b2, _, h2) = session.calls
    assert (m1, p1, b1) == ("POST", "/drafts", {"text": "also ich finde das gut", "source": "brepper", "seconds": 4.0})
    assert (m2, p2) == ("POST", "/t/ki/spots")
    assert b2 == {"url": "https://example.org/a", "text": "Ich finde das gut.", "draft_id": "draft-1", "topic_id": "t1"}
    assert h1["Authorization"] == h2["Authorization"] == "Bearer dev-token-1"
    assert "dev-token-1" not in repr(client)


def test_errors_say_what_happened_in_german(monkeypatch):
    import i18n
    import requests
    monkeypatch.setattr(i18n, "_lang", "de")
    session = FakeSession({"POST /polish": FakeResponse(503, {"error": "unavailable", "message": "LLM weg"}),
                           "GET /me": FakeResponse(401, {"error": "not_signed_in", "message": "x"}),
                           "POST /pages/preview": FakeResponse(422, {"error": "token_url", "message": "x"}),
                           "POST /t/ki/spots": FakeResponse(422, {"error": "invalid",
                                                                  "message": "Der Text ist zu lang."})})
    client = trail_client.TrailClient("http://trail.test", "tok", session=session)
    for call, code, words in ((lambda: client.polish("x"), "unavailable", "nicht erreichbar"),
                              (client.me, "not_signed_in", "angemeldet"),
                              (lambda: client.page_preview("https://x.test/?token=1"), "token_url", "Zugangsschlüssel"),
                              (lambda: client.post_spot("ki", "https://x.test", "t"), "invalid", "zu lang")):
        with pytest.raises(trail_client.TrailError) as e:
            call()
        assert e.value.code == code and words in str(e.value)

    def offline(*a, **kw):
        raise requests.ConnectionError("down")
    session.request = offline
    with pytest.raises(trail_client.TrailError) as e:
        client.usage()
    assert e.value.code == "network" and "Keine Verbindung" in str(e.value)
    with pytest.raises(trail_client.TrailError) as e:
        trail_client.TrailClient("http://trail.test", "", session=FakeSession()).me()
    assert e.value.status == 401                                        # no token: not even asked


def test_images_come_only_from_the_trail_server():
    session = FakeSession()
    client = trail_client.TrailClient("http://trail.test", "tok", session=session)
    assert client.media("/media/trail/a.jpg") == b"PNG"
    assert client.media("http://trail.test/media/trail/b.jpg") == b"PNG"
    assert client.media("https://tracker.example/pixel.gif") == b""     # never a third party
    assert [c[1] for c in session.calls] == ["http://trail.test/media/trail/a.jpg",
                                              "http://trail.test/media/trail/b.jpg"]


REAL_TRANSCRIBE = core.transcribe          # the window fixture puts a fake in its place


def _trail_server(monkeypatch, words="Hallo vom Server"):
    """Brepper Online as an older server answered: a draft id with every take.
    What the app sends is kept in the list returned."""
    sent = []

    class Answer:
        status_code = 200
        text = words
        headers = {"X-Trail-Draft": "draft-77"}

        def raise_for_status(self):
            pass

    def post(url, files=None, data=None, headers=None, timeout=None):
        sent.append({"url": url, "data": dict(data), "headers": headers})
        return Answer()
    monkeypatch.setattr(core.requests, "post", post)
    return sent


ONLINE = dict(core.DEFAULT_CONFIG, provider="brepper_online", trail_url="http://trail.test/", trail_token="tok",
              vocabulary="Mustermann\nKubernetes")


def test_brepper_online_sends_the_audio_to_trail_with_the_device_token(monkeypatch):
    import numpy as np
    sent = _trail_server(monkeypatch)
    assert core.provider_key(ONLINE) == "tok"
    assert core.transcribe(np.zeros(1600, dtype=np.int16), ONLINE, spot=True) == "Hallo vom Server"
    assert sent[-1]["url"] == "http://trail.test/api/trail/v1/audio/transcriptions"
    assert sent[-1]["headers"]["Authorization"] == "Bearer tok"
    with pytest.raises(RuntimeError, match="signed in"):
        core.transcribe(np.zeros(1600, dtype=np.int16), dict(ONLINE, trail_token=""), spot=True)   # says so
    assert core.PROVIDERS["groq"]["url"].startswith("https://api.groq.com")          # the others untouched


def test_brepper_online_refuses_a_take_not_for_a_spot_before_sending_it(monkeypatch):
    """For Spots only for now (core.ONLINE_FOR_ALL): any other take
    is refused here, with where to choose another speech recognition."""
    import numpy as np
    sent = _trail_server(monkeypatch)
    with pytest.raises(core.Refused) as refused:
        core.transcribe(np.zeros(1600, dtype=np.int16), ONLINE)
    assert str(refused.value) == ("Brepper Online is only for Spots for now. For everything else choose another "
                                  "speech recognition: Settings > General > Speech recognition.")
    assert sent == [] and core.trail_draft() == {}
    monkeypatch.setattr(core, "ONLINE_FOR_ALL", True)                    # opened again: it goes
    assert core.transcribe(np.zeros(1600, dtype=np.int16), ONLINE) == "Hallo vom Server"


def test_brepper_online_says_what_trail_says_when_it_refuses(monkeypatch):
    """Trail's limit per day (429) and its other answers with a sentence come
    as that sentence, not as an HTTP error with an address. Its no to the take
    (not for a Spot, the limit) is a refusal; anything else went wrong, and the
    recording is kept as for any failure."""
    import numpy as np
    limit = ("Deine Sprechzeit ist aufgebraucht (30 Minuten in 24 Stunden). Tippen geht weiter, sprechen kannst "
             "du wieder in etwa 4 Stunden.")
    for status, body, refusal in ((429, {"error": "speech_limit", "message": limit}, True),
                                  (403, {"error": "spots_only", "message": "Nur für Spots."}, True),
                                  (429, {"error": "rate_limited", "message": "Es läuft schon eine Erkennung."}, False),
                                  (422, {"error": "invalid", "message": "Die Aufnahme ist zu lang."}, False)):
        monkeypatch.setattr(core.requests, "post", lambda url, s=status, b=body, **kw: FakeResponse(s, b))
        with pytest.raises(RuntimeError) as said:
            core.transcribe(np.zeros(1600, dtype=np.int16), ONLINE, spot=True)
        assert str(said.value) == body["message"] and isinstance(said.value, core.Refused) is refusal


def test_a_spot_take_keeps_the_speech_recognition_it_has(monkeypatch):
    """Only Brepper Online sends a Spot's take to Trail: with any other
    provider it goes where every take goes, without a word to Trail."""
    import numpy as np
    sent = _trail_server(monkeypatch)
    core.transcribe(np.zeros(1600, dtype=np.int16), dict(ONLINE, provider="groq", api_key="gsk_x"), spot=True)
    assert sent[-1]["url"].startswith("https://api.groq.com") and "draft" not in sent[-1]["data"]


def test_brepper_online_keeps_the_words_only_of_a_take_for_a_spot(monkeypatch):
    """Opened to all dictation (core.ONLINE_FOR_ALL), an email or a message
    dictated with Brepper Online leaves no text on the server: only a take for
    a Spot asks for its draft. And a Spot gets only its own take's draft, never
    one of an earlier dictation."""
    import numpy as np
    monkeypatch.setattr(core, "ONLINE_FOR_ALL", True)
    sent = _trail_server(monkeypatch)
    audio = np.zeros(1600, dtype=np.int16)
    core.transcribe(audio, ONLINE, spot=True)
    assert sent[-1]["data"]["draft"] == "1"
    assert core.trail_draft() == {"id": "draft-77", "text": "Hallo vom Server"}
    core.transcribe(audio, ONLINE)                                       # an ordinary dictation after it
    assert "draft" not in sent[-1]["data"]
    assert core.trail_draft() == {}                                      # even where the server sent an id


def test_a_spot_draft_belongs_to_its_own_take_only(monkeypatch):
    """Each take is transcribed and handed to the Spot window on a thread of
    its own: the draft one take got is never seen by another, also while two
    run at once."""
    import numpy as np

    class Answer:
        status_code = 200

        def __init__(self, who):
            self.text = "Worte von " + who
            self.headers = {"X-Trail-Draft": "draft-" + who}

        def raise_for_status(self):
            pass
    monkeypatch.setattr(core.requests, "post", lambda url, **kw: Answer(threading.current_thread().name))
    audio = np.zeros(1600, dtype=np.int16)
    got = {}

    def run(name, *steps):
        t = threading.Thread(target=lambda: [step() for step in steps], name=name)
        t.start()
        return t
    first_done, read_done = threading.Event(), threading.Event()
    first = run("a", lambda: core.transcribe(audio, ONLINE, spot=True), first_done.set, lambda: read_done.wait(5),
                lambda: got.update(a=core.trail_draft()))
    assert first_done.wait(5)
    run("fresh", lambda: got.update(fresh=core.trail_draft())).join()   # a take that asked for nothing
    read_done.set()
    first.join()
    assert got == {"a": {"id": "draft-a", "text": "Worte von a"}, "fresh": {}}
    both = threading.Barrier(2, timeout=5)                               # two takes at once

    def take(name):
        core.transcribe(audio, ONLINE, spot=True)
        both.wait()                                                      # both transcribed before either reads
        got[name] = core.trail_draft()
    for t in [run(n, lambda n=n: take(n)) for n in ("b", "c")]:
        t.join()
    assert got["b"] == {"id": "draft-b", "text": "Worte von b"} and got["c"] == {"id": "draft-c", "text": "Worte von c"}


def test_brepper_online_is_not_sent_the_names_and_terms(monkeypatch):
    """It does nothing with them (the OpenAI and Groq models do: they still get them)."""
    import numpy as np
    sent = _trail_server(monkeypatch)
    core.transcribe(np.zeros(1600, dtype=np.int16), ONLINE, spot=True)
    assert "prompt" not in sent[-1]["data"]
    core.transcribe(np.zeros(1600, dtype=np.int16), dict(ONLINE, provider="groq", api_key="gsk_x"))
    assert sent[-1]["data"]["prompt"] == "Mustermann, Kubernetes"


# --- the Spot window -----------------------------------------------------------------------------

class FakeClient:
    """What the Spot window asks the server, answered at once."""

    def __init__(self, polish_error=None):
        self.calls = []
        self.polish_error = polish_error

    def me(self):
        self.calls.append(("me",))
        return {"me": {"handle": "lena"}, "trails": [
            {"slug": "meine", "name": "Meine Spots", "kind": "personal", "my_role": "owner", "topics": []},
            {"slug": "ki", "name": "KI und Alltag", "kind": "normal", "my_role": "member",
             "topics": [{"id": "t1", "name": "Werkzeuge", "position": 0},
                        {"id": "t2", "name": "Forschung", "position": 1}]},
            {"slug": "fremd", "name": "Nur lesen", "kind": "normal", "my_role": None, "topics": []}]}

    def page_preview(self, url):
        self.calls.append(("preview", url))
        return {"url": url, "host": "example.org", "title": "Der Artikel", "favicon": None, "image": None}

    def media(self, url):
        return b""

    def create_draft(self, text, seconds=None):
        self.calls.append(("draft", text))
        return "draft-1"

    def suggest_topic(self, slug, text, url="", title=""):
        self.calls.append(("suggest", slug))
        return "t2"

    def polish(self, text, language=""):
        self.calls.append(("polish", text))
        if self.polish_error:
            raise self.polish_error
        return "Geglättet: " + text

    def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False):
        self.calls.append(("spot", slug, url, text, draft_id, topic_id))
        return {"id": "01a2648b-bb95-7467-ba2d-1189328b2917"}

    def spot_url(self, spot):
        return "http://trail.test/s/" + spot["id"]


@pytest.fixture
def spot_env(app, monkeypatch, tmp_path):
    monkeypatch.setattr(spot_window.Runner, "sync", True)
    monkeypatch.setattr(spot_window, "DRAFT_PATH", tmp_path / "spot-draft.json")
    opened = []
    monkeypatch.setattr(spot_window, "open_url", opened.append)
    client = FakeClient()
    monkeypatch.setattr(trail_client.TrailClient, "from_config", classmethod(lambda cls, cfg: client))
    return {"client": client, "opened": opened, "draft": tmp_path / "spot-draft.json"}


def _spot(cfg=None, client=None):
    cfg = cfg if cfg is not None else {"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "ki"}
    saved = []
    w = spot_window.SpotWindow(cfg, save_cfg=lambda: saved.append(dict(cfg)),
                               client_factory=(lambda: client) if client else None)
    w.saved = saved
    return w


def test_the_window_shows_the_words_as_heard_then_posts_draft_and_spot(spot_env, app):
    client = spot_env["client"]
    w = _spot()
    w.begin("https://example.org/a", "Der Artikel - Google Chrome", at=QPoint(600, 400), live=True)
    assert w.isVisible() and w.live and w.text.isReadOnly() and w.rec_dot.isVisible()
    assert w.card.title.text() == "Der Artikel" and w.card.host.text() == "example.org"
    w.set_live("Das ist")
    w.set_live("Das ist spannend")
    assert w.text.toPlainText() == "Das ist spannend"
    assert not w.post_btn.isEnabled()                                   # not while speaking
    w.finish("Das ist spannend, wirklich.", 3.5)
    assert not w.live and not w.text.isReadOnly() and not w.rec_dot.isVisible()
    assert ("draft", "Das ist spannend, wirklich.") in client.calls     # the raw words, at the release
    assert w.slug == "ki" and w.topic_id == "t2"                        # the Trail used last; the topic suggested
    assert w.share.text() == "100 % spoken"
    w.text.setPlainText("Das ist spannend, wirklich. Und getippt dazu.")
    assert w.share.text() == "57 % spoken"                              # 4 of 7 words spoken
    w.choose_topic("t1")
    posted = []
    w.posted.connect(posted.append)
    w.post()
    assert client.calls[-1] == ("spot", "ki", "https://example.org/a", "Das ist spannend, wirklich. Und getippt dazu.",
                                "draft-1", "t1")
    assert posted == ["http://trail.test/s/01a2648b-bb95-7467-ba2d-1189328b2917"]
    assert w.notice.isVisible() and w.notice.url == "http://trail.test/s/01a2648b-bb95-7467-ba2d-1189328b2917"
    w.notice._open(w.notice.url)
    assert spot_env["opened"] == ["http://trail.test/s/01a2648b-bb95-7467-ba2d-1189328b2917"]
    assert w.saved and w.saved[-1]["trail_last"] == "ki"
    assert w.text.toPlainText() == "" and not spot_env["draft"].exists()


def test_the_trail_picker_offers_only_trails_to_post_in(spot_env, app):
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    names = [a.text() for a in w.trail_menu.actions()]
    assert names == ["My Spots", "KI und Alltag"]                       # not the read-only one
    w.choose_trail("meine")
    assert w.cfg["trail_last"] == "meine" and not w.topic_btn.isVisibleTo(w)   # no topics there


def test_signed_out_the_window_says_so_keeps_the_text_and_signs_in(spot_env, app):
    cfg = {"trail_url": "http://trail.test", "trail_token": ""}
    w = _spot(cfg)
    asked = []
    w.sign_in_requested.connect(lambda: asked.append(True))
    w.begin("", "Ein Fenster", live=True)
    w.finish("Meine Gedanken dazu.", 2.0)
    assert w.banner.isVisibleTo(w) and not w.post_btn.isEnabled()
    assert w.text.toPlainText() == "Meine Gedanken dazu."
    assert spot_env["client"].calls == []                               # nothing sent without an account
    w.sign_in_btn.click()
    assert asked == [True]
    cfg["trail_token"] = "tok"
    w.account_changed()
    assert not w.banner.isVisibleTo(w) and w.text.toPlainText() == "Meine Gedanken dazu."


def test_signed_out_the_banner_says_first_that_posting_needs_it(spot_env, app, monkeypatch):
    """ "Post" waits for the sign-in: the banner says why. It promises no Spots
    on every page: the page watch does not run everywhere (Wayland) and can
    be switched off."""
    import i18n
    w = _spot({"trail_url": "http://trail.test", "trail_token": ""})
    w.begin("https://example.org/a", "", live=False)
    w.finish("Meine Gedanken dazu.", 2.0)
    assert not w.post_btn.isEnabled()
    assert w.banner_text.text() == ("Sign in to post. You will find your Spots again and can share them. Free, "
                                    "no password; your text stays here.")
    w.sign_in_btn.click()
    w.sign_in_failed("")                                                # the sign-in given up: as before
    assert w.banner_text.text().startswith("Sign in to post.")
    monkeypatch.setattr(i18n, "_lang", "de")
    w = _spot({"trail_url": "http://trail.test", "trail_token": ""})
    assert w.banner_text.text() == ("Melde dich an, um zu posten. Deine Spots findest du dann wieder und kannst sie "
                                    "teilen. Kostenlos, kein Passwort; dein Text bleibt hier.")


def test_without_an_address_the_window_asks_for_one(spot_env, app):
    w = _spot()
    w.begin("", "Notizen – Mozilla Firefox", live=False)
    w.finish("Dazu fällt mir etwas ein.", 1.0)
    assert w.card.title.text() == "Notizen" and w.address.isVisibleTo(w) and w.address.text() == ""
    w.post()
    assert "address" in w.note.text() and not any(c[0] == "spot" for c in spot_env["client"].calls)
    w.address.setText("example.org/b")
    w._address_done()
    assert w.page["url"] == "https://example.org/b" and ("preview", "https://example.org/b") in spot_env["client"].calls
    w.post()
    assert spot_env["client"].calls[-1][:3] == ("spot", "ki", "https://example.org/b")


def test_esc_throws_away_and_asks_only_after_editing(spot_env, app, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QKeyEvent
    esc = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    w.finish("Erster Gedanke.", 1.0)
    asked = []
    monkeypatch.setattr(w, "confirm_discard", lambda: asked.append(True) or False)
    w.text.setPlainText("Erster Gedanke, geändert.")
    w.keyPressEvent(esc)
    assert asked == [True] and w.text.toPlainText() == "Erster Gedanke, geändert."     # "no": it stays
    monkeypatch.setattr(w, "confirm_discard", lambda: asked.append(True) or True)
    w.keyPressEvent(esc)
    assert w.text.toPlainText() == "" and not spot_env["draft"].exists()
    w.begin("https://example.org/a", "", live=False)
    w.finish("Nicht geändert.", 1.0)
    asked.clear()
    w.keyPressEvent(esc)
    assert asked == [] and w.text.toPlainText() == ""                    # unchanged: gone without a question


def test_a_closed_spot_is_kept_and_comes_back_at_the_next(spot_env, app):
    w = _spot()
    w.begin("https://example.org/a", "Der Artikel", live=False)
    w.finish("Ein halber Gedanke", 1.0)
    w.close()
    saved = json.loads(spot_env["draft"].read_text(encoding="utf-8"))
    assert saved["text"] == "Ein halber Gedanke" and saved["url"] == "https://example.org/a"
    w2 = _spot()                                                        # Brepper started anew
    w2.begin("", "", live=True)
    assert w2.text.toPlainText() == "Ein halber Gedanke" and w2.page["url"] == "https://example.org/a"
    w2.set_live("und der Rest.")
    w2.finish("und der Rest.", 1.0)
    assert w2.text.toPlainText() == "Ein halber Gedanke\n\nund der Rest."
    assert w2.raw == "Ein halber Gedanke und der Rest."
    assert w2.share.text() == "100 % spoken"


def test_quitting_keeps_the_spot(spot_env, app, window):
    window.cfg.update(trail_token="tok", trail_last="ki")
    spot = window._spot_window()
    spot.begin("https://example.org/a", "", live=False)
    spot.finish("Gesagt, nicht gepostet.", 1.0)
    window._keep_spot()
    assert json.loads(spot_env["draft"].read_text(encoding="utf-8"))["text"] == "Gesagt, nicht gepostet."
    spot.hide()


def test_schrifttext_replaces_the_text_and_a_second_click_brings_it_back(spot_env, app):
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    w.finish("äh also das ist gut", 1.0)
    w.polish()
    assert w.text.toPlainText() == "Geglättet: äh also das ist gut" and w.polish_btn.text() == "Text before"
    w.polish()
    assert w.text.toPlainText() == "äh also das ist gut" and w.polish_btn.text() == "Schrifttext"
    w.text.undo()
    assert w.text.toPlainText() == "Geglättet: äh also das ist gut"   # Ctrl+Z still knows both


def test_schrifttext_unavailable_says_so_and_keeps_the_text(spot_env, app):
    client = FakeClient(polish_error=trail_client.TrailError("weg", "unavailable", 503))
    w = _spot(client=client)
    w.begin("https://example.org/a", "", live=False)
    w.finish("Mein Text bleibt.", 1.0)
    w.polish()
    assert w.text.toPlainText() == "Mein Text bleibt."
    assert w.note.text() == "Schrifttext is not available right now." and w.note.property("error")


class FakeOwnModel:
    """The person's own written-text model (what polish.get_server gives), answered at once."""

    def __init__(self):
        self.ready = True
        self.fails = None             # an exception chat raises
        self.during = None            # called while it writes (the person goes on meanwhile)
        self.asked = []

    def wait_ready(self, timeout=None):
        return self.ready

    def error(self):
        return None

    def chat(self, messages, max_tokens, timeout):
        self.asked.append({"messages": messages, "timeout": timeout})
        if self.during:
            self.during()
        if self.fails:
            raise self.fails
        return "Eigen: " + messages[-1]["content"].rsplit("Dictation: ", 1)[-1]


@pytest.fixture
def own_model(monkeypatch):
    import polish
    model = FakeOwnModel()
    monkeypatch.setattr(polish, "get_server", lambda cfg: model if cfg.get("polish_enabled") else None)
    return model


def _own_cfg(**kw):
    return dict({"trail_url": "http://trail.test", "trail_token": "tok", "trail_last": "ki",
                 "polish_enabled": True}, **kw)


def test_schrifttext_uses_the_own_written_text_model_when_it_is_ready(spot_env, app, own_model):
    """As the circle's "Written text": its rules, the person's own instruction for it, no signature;
    Trail's model is not asked. "% gesprochen" compares the words as dictated with the text as it is."""
    import polish
    client = spot_env["client"]
    w = _spot(_own_cfg(pie_instructions={pie.CLEAN_ID: "Du-Form beibehalten."}, polish_signature="Gruß, Mira"))
    w.begin("https://example.org/a", "", live=False)
    w.finish("äh also das ist gut", 1.0)
    w.polish()
    assert w.text.toPlainText() == "Eigen: äh also das ist gut" and w.polish_btn.text() == "Text before"
    assert not any(c[0] == "polish" for c in client.calls) and w.note.text() == ""
    asked = own_model.asked[-1]
    assert asked["messages"][0]["content"].startswith(polish.SYSTEM_PROMPT)
    assert "Du-Form beibehalten." in asked["messages"][1]["content"]
    assert asked["timeout"] >= 8.0
    assert w.share.text() == f"{trail_client.spoken_share('äh also das ist gut', 'Eigen: äh also das ist gut')} % spoken"
    w.polish()
    assert w.text.toPlainText() == "äh also das ist gut" and w.polish_btn.text() == "Schrifttext"
    assert w.share.text() == "100 % spoken"
    w.text.undo()
    assert w.text.toPlainText() == "Eigen: äh also das ist gut"   # Ctrl+Z still knows both
    w.post()
    assert ("draft", "äh also das ist gut") in client.calls          # the server counts from the words as dictated
    assert client.calls[-1][3:5] == ("Eigen: äh also das ist gut", "draft-1")


def test_schrifttext_asks_trail_when_written_text_is_off_or_not_ready(spot_env, app, own_model, monkeypatch):
    import polish
    client = spot_env["client"]
    for cfg in (_own_cfg(polish_enabled=False), _own_cfg()):
        own_model.ready = cfg["polish_enabled"] is False          # off; then on but still loading
        w = _spot(cfg)
        w.begin("https://example.org/a", "", live=False)
        w.finish("äh also das ist gut", 1.0)
        w.polish()
        assert w.text.toPlainText() == "Geglättet: äh also das ist gut" and w.polish_btn.text() == "Text before"
        assert client.calls[-1] == ("polish", "äh also das ist gut")
        assert own_model.asked == []
    monkeypatch.setattr(polish, "get_server", lambda cfg: None)     # on, but nothing installed
    w = _spot(_own_cfg())
    w.begin("https://example.org/a", "", live=False)
    w.finish("Noch ein Text.", 1.0)
    w.polish()
    assert w.text.toPlainText() == "Geglättet: Noch ein Text." and client.calls[-1] == ("polish", "Noch ein Text.")


def test_schrifttext_falls_back_to_trail_when_the_own_model_fails(spot_env, app, own_model):
    import requests
    client = spot_env["client"]
    for failure in (requests.Timeout("too slow"), requests.ConnectionError("refused"), RuntimeError("cut off")):
        own_model.fails = failure
        w = _spot(_own_cfg())
        w.begin("https://example.org/a", "", live=False)
        w.finish("äh also das ist gut", 1.0)
        w.polish()
        assert own_model.asked and client.calls[-1] == ("polish", "äh also das ist gut")
        assert w.text.toPlainText() == "Geglättet: äh also das ist gut" and w.note.text() == ""
        own_model.asked.clear()


def test_schrifttext_says_it_is_not_available_only_when_both_fail(spot_env, app, own_model):
    import requests
    own_model.fails = requests.Timeout("too slow")
    client = FakeClient(polish_error=trail_client.TrailError("weg", "unavailable", 503))
    w = _spot(_own_cfg(), client=client)
    w.begin("https://example.org/a", "", live=False)
    w.finish("Mein Text bleibt.", 1.0)
    w.polish()
    assert own_model.asked and ("polish", "Mein Text bleibt.") in client.calls
    assert w.text.toPlainText() == "Mein Text bleibt." and w.polish_btn.text() == "Schrifttext"
    assert w.note.text() == "Schrifttext is not available right now." and w.note.property("error")
    assert w.polish_btn.isEnabled()


def test_a_late_schrifttext_answer_for_a_spot_before_is_dropped(spot_env, app, own_model):
    import requests
    w = _spot(_own_cfg())

    def next_spot():
        """While the model writes, the Spot is thrown away and a new one spoken."""
        own_model.during = None
        w.discard()
        w.begin("https://example.org/b", "", live=False)
        w.finish("Ein neuer Spot.", 1.0)
    w.begin("https://example.org/a", "", live=False)
    w.finish("äh also das ist gut", 1.0)
    own_model.during = next_spot
    w.polish()
    assert w.text.toPlainText() == "Ein neuer Spot." and w._before_polish is None
    assert w.polish_btn.text() == "Schrifttext" and w.polish_btn.isEnabled() and w.note.text() == ""
    # Both failing late: no note in the new Spot either.
    own_model.fails = requests.Timeout("too slow")
    spot_env["client"].polish_error = trail_client.TrailError("weg", "unavailable", 503)
    own_model.during = next_spot
    w.polish()
    assert w.text.toPlainText() == "Ein neuer Spot." and w.note.text() == ""
    assert w.polish_btn.text() == "Schrifttext" and w.polish_btn.isEnabled()


def test_schrifttext_with_the_own_model_does_not_block_the_window(spot_env, app, own_model, monkeypatch):
    monkeypatch.setattr(spot_window.Runner, "sync", False)
    hold = threading.Event()
    own_model.during = lambda: hold.wait(5)
    w = _spot(_own_cfg(), client=FakeClient())
    w.begin("https://example.org/a", "", live=False)
    w.finish("äh also das ist gut", 1.0)
    w.polish()
    assert w.polish_btn.text() == "Writing …" and not w.polish_btn.isEnabled()      # back at once, still writing
    hold.set()
    assert wait_for(lambda: w.text.toPlainText() == "Eigen: äh also das ist gut", app)
    assert w.polish_btn.text() == "Text before" and w.polish_btn.isEnabled()


def test_schrifttext_leaves_nothing_in_history_statistics_or_corrections(spot_env, app, own_model, window):
    """Smoothing a Spot is not a dictation, with the own model as with Trail's."""
    import history
    import star_ask

    def kept():
        return [p.read_text(encoding="utf-8") if p.exists() else None for p in (history.HISTORY_PATH, star_ask.PATH)]
    window.cfg.update(trail_token="tok", trail_last="ki", polish_enabled=True, vocabulary="Mira")
    spot = window._spot_window()
    spot.begin("https://example.org/a", "", live=False)
    spot.finish("äh also das ist gut", 1.0)
    before = (kept(), dict(window.cfg))
    spot.polish()                                                   # the own model
    assert spot.text.toPlainText() == "Eigen: äh also das ist gut"
    spot.polish()
    window.cfg["polish_enabled"] = False
    spot.polish()                                                   # Trail's
    assert spot.text.toPlainText() == "Geglättet: äh also das ist gut"
    assert (kept(), dict(window.cfg, polish_enabled=True)) == before
    spot.hide()


# --- "Only my own models" (trail_own_models) ---------------------------------------------------------

NOT_READY = ("Your written-text model is not ready right now, and you switched off the server's models "
             "(Settings > General > Trail).")
NEEDS_OWN = ("Schrifttext needs a model of your own (Settings > Written text): you switched off the server's models "
             "(Settings > General > Trail).")


def test_only_my_own_models_is_off_by_default_and_the_settings_keep_it(app):
    assert core.DEFAULT_CONFIG["trail_own_models"] is False
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG))
    assert not dlg.trail_own_models.isChecked() and dlg.values()["trail_own_models"] is False
    dlg.trail_own_models.setChecked(True)
    assert dlg.values()["trail_own_models"] is True
    dlg = gui.SettingsDialog(dict(core.DEFAULT_CONFIG, trail_own_models=True))
    assert dlg.trail_own_models.isChecked() and dlg.values()["trail_own_models"] is True


def test_with_only_my_own_models_schrifttext_never_asks_trail(spot_env, app, own_model):
    import requests
    client = spot_env["client"]
    w = _spot(_own_cfg(trail_own_models=True))
    w.begin("https://example.org/a", "", live=False)
    w.finish("äh also das ist gut", 1.0)
    w.polish()                                                      # ready: as without the setting
    assert w.text.toPlainText() == "Eigen: äh also das ist gut" and w.polish_btn.text() == "Text before"
    w.polish()
    for not_ready in ("loading", requests.Timeout("too slow"), RuntimeError("cut off")):
        own_model.ready, own_model.fails = not_ready != "loading", None if not_ready == "loading" else not_ready
        w.polish()
        assert w.text.toPlainText() == "äh also das ist gut" and w.note.text() == NOT_READY
        assert w.note.property("error") and w.polish_btn.text() == "Schrifttext" and w.polish_btn.isEnabled()
    assert not any(c[0] == "polish" for c in client.calls)


def test_with_only_my_own_models_and_no_written_text_the_click_says_what_it_needs(spot_env, app, own_model,
                                                                                    monkeypatch):
    import i18n
    client = spot_env["client"]
    w = _spot(_own_cfg(trail_own_models=True, polish_enabled=False))
    w.begin("https://example.org/a", "", live=False)
    w.finish("äh also das ist gut", 1.0)
    assert w.polish_btn.isEnabled()
    w.polish()
    assert w.note.text() == NEEDS_OWN and w.note.property("error") and w.note.isVisibleTo(w)
    assert w.text.toPlainText() == "äh also das ist gut" and w.polish_btn.text() == "Schrifttext"
    assert own_model.asked == [] and not any(c[0] == "polish" for c in client.calls)
    monkeypatch.setattr(i18n, "_lang", "de")
    w.polish()
    assert w.note.text() == ("Schrifttext braucht ein eigenes Modell (Einstellungen > Schrifttext): Die Modelle "
                             "des Servers hast du abgeschaltet (Einstellungen > Allgemein > Trail).")
    w.cfg["polish_enabled"] = True
    own_model.ready = False
    w.polish()
    assert w.note.text() == ("Dein Schrifttext-Modell ist gerade nicht bereit, und die Modelle des Servers hast du "
                             "abgeschaltet (Einstellungen > Allgemein > Trail).")


def test_with_only_my_own_models_no_topic_is_suggested_and_the_rest_goes_on(spot_env, app):
    """No suggestion is asked for, none is waited for: "No topic" until one is picked by hand. The draft,
    the page's preview and the post are no models: they go as before."""
    client = spot_env["client"]
    w = _spot(_own_cfg(trail_own_models=True))
    w.begin("https://example.org/a", "", live=False)
    w.finish("Das ist spannend.", 1.0)
    w.show_trail("meine")
    w.show_trail("ki")
    assert not any(c[0] == "suggest" for c in client.calls)
    assert w.topic_id is None and w.topic_btn.text() == "No topic  ▾" and w.topic_btn.isVisibleTo(w)
    assert ("draft", "Das ist spannend.") in client.calls and ("preview", "https://example.org/a") in client.calls
    w.post()
    assert client.calls[-1] == ("spot", "ki", "https://example.org/a", "Das ist spannend.", "draft-1", None)
    w.begin("https://example.org/b", "", live=False)
    w.finish("Noch einer.", 1.0)
    w.choose_topic("t1")                                            # by hand, as ever
    w.post()
    assert client.calls[-1][-1] == "t1" and not any(c[0] == "suggest" for c in client.calls)
    w.cfg["trail_own_models"] = False                               # off: suggested as before
    w.begin("https://example.org/c", "", live=False)
    w.finish("Und wieder.", 1.0)
    assert ("suggest", "ki") in client.calls and w.topic_id == "t2"


def test_with_only_my_own_models_brepper_online_refuses_every_take_before_sending(monkeypatch):
    import numpy as np
    sent = _trail_server(monkeypatch)
    for spot in (True, False):
        with pytest.raises(core.Refused) as refused:
            core.transcribe(np.zeros(1600, dtype=np.int16), dict(ONLINE, trail_own_models=True), spot=spot)
        assert str(refused.value) == ("Brepper Online is switched off by \"Only my own models\" (Settings > General "
                                      "> Trail). Choose another speech recognition: Settings > General > Speech "
                                      "recognition.")
    assert sent == [] and core.trail_draft() == {}
    assert core.transcribe(np.zeros(1600, dtype=np.int16), ONLINE, spot=True) == "Hallo vom Server"   # off: as before
    own = dict(ONLINE, provider="groq", api_key="gsk_x", trail_own_models=True)       # a speech recognition of one's own
    core.transcribe(np.zeros(1600, dtype=np.int16), own, spot=True)
    assert sent[-1]["url"].startswith("https://api.groq.com")


class ReplyTarget:
    """The page's Spots window with a reply box open (page_watch.PageSpotsWindow), as gui sees it."""

    def __init__(self):
        self.got, self.failed = [], []

    def wants_dictation(self):
        return True

    def dictation_start(self):
        self.got.append("start")

    def dictation_end(self, text):
        self.got.append(text)

    def take_failed(self, message):
        self.failed.append(message)


def test_with_only_my_own_models_a_spot_take_is_refused_where_it_was_spoken(spot_env, window, app, monkeypatch):
    """Dictated into the Spot window or into a reply under a Spot: the refusal shows there, as Trail's
    limit for the day does, without a recording kept; nothing goes to Trail."""
    sent = _trail_server(monkeypatch)
    monkeypatch.setattr(core, "transcribe", REAL_TRANSCRIBE)
    kept = []
    monkeypatch.setattr(core, "keep_failed_audio", kept.append)
    window.cfg.update(SPOT_CFG, provider="brepper_online", trail_url="http://trail.test", trail_own_models=True)
    refusal = ("Brepper Online is switched off by \"Only my own models\" (Settings > General > Trail). Choose another "
               "speech recognition: Settings > General > Speech recognition.")
    spot = window._spot_window()
    spot.begin("https://example.org/a", "", live=False)
    spot.finish("Anfang.", 1.0)
    monkeypatch.setattr(spot, "wants_dictation", lambda: True)
    window.on_press()
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: not spot.busy, app)
    assert spot.note.isVisibleTo(spot) and spot.note.text() == refusal and spot.text.toPlainText() == "Anfang."
    spot.hide()
    monkeypatch.setattr(spot, "wants_dictation", lambda: False)
    window._page_win = ReplyTarget()
    window.on_press()
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: window._page_win.failed, app)
    assert window._page_win.got == ["start", ""] and window._page_win.failed == [refusal]
    assert sent == [] and kept == []


def test_a_post_that_fails_keeps_everything(spot_env, app):
    client = FakeClient()

    def refuse(*a, **kw):
        raise trail_client.TrailError("Du darfst in diesen Trail nicht posten.", "forbidden", 403)
    client.post_spot = refuse
    w = _spot(client=client)
    w.begin("https://example.org/a", "", live=False)
    w.finish("Wichtig.", 1.0)
    w.post()
    assert w.isVisible() and w.text.toPlainText() == "Wichtig." and "nicht posten" in w.note.text()
    assert w.post_btn.isEnabled()


def test_dictating_into_the_window_goes_in_at_the_cursor(spot_env, app):
    from PyQt6.QtGui import QTextCursor
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    w.finish("Erster Satz. Dritter Satz.", 1.0)
    cur = w.text.textCursor()
    cur.setPosition(len("Erster Satz. "))
    cur.setPosition(len("Erster Satz. Dritter"), QTextCursor.MoveMode.KeepAnchor)   # "Dritter" marked
    w.text.setTextCursor(cur)
    w.dictation_start()
    assert w.busy and w.text.toPlainText() == "Erster Satz. Dritter Satz."   # nothing changes before words come
    w.dictation_live("zweiter")
    assert w.text.toPlainText() == "Erster Satz. Zweiter Satz."         # the words as heard, at the cursor
    w.dictation_end("zweiter und dritter")
    assert w.text.toPlainText() == "Erster Satz. Zweiter und dritter Satz." and not w.busy
    assert w.raw == "Erster Satz. Dritter Satz. zweiter und dritter"     # spoken too: in the new draft
    w.text.undo()
    assert w.text.toPlainText() == "Erster Satz. Dritter Satz."          # one Ctrl+Z: the dictation out, the marked words back


# --- Spot on the circle ---------------------------------------------------------------------------

SPOT_CFG = {"mode": "ptt", "polish_enabled": False, "pie_count": 4,
            "pie_slots": [pie.SPOT_ID, "", "", ""], "trail_token": "tok", "trail_last": "ki"}


def _fake_live(monkeypatch):
    """A take decoded while it runs (local speech): its text comes through window._on_live_text."""
    live = type("Live", (), {"pieces": 0, "cancel": lambda self: None, "finish": lambda self, a: None})()
    monkeypatch.setattr(core, "start_live_take", lambda cfg, read, on_text: live)
    monkeypatch.setattr(core, "transcribe", lambda audio, c, **kw: "Hallo Welt, das ist ein Test.")


def _spot_take(window, monkeypatch, info):
    class Backend:
        can_grab = False

        def get_info(self, deep=True):
            return info

        def active_window_id(self):
            return None
    monkeypatch.setattr(gui.wm, "get_backend", lambda: Backend())
    where = _real_pointer(monkeypatch, (500, 400))
    monkeypatch.setattr(window, "_active_wid", lambda: "w1")
    window.cfg.update(SPOT_CFG)
    return where


def test_spot_is_a_built_in_place_that_needs_no_model():
    entry = next(e for e in pie.catalog({}) if e["id"] == pie.SPOT_ID)
    assert entry["name"] == "Spot" and pie.catalog({"pie_tiles": [{"name": "T", "slots": []}]})[-1]["id"] == "tile:T"
    assert pie.SPOT_ID not in pie.default_slots({})                     # settings from before: where the user puts it
    assert pie.has_spot({"pie_slots": [pie.SPOT_ID, "", "", ""]})
    assert pie.has_spot({"pie_tiles": [{"name": "T", "count": 4, "slots": ["", pie.SPOT_ID]}],
                         "pie_slots": ["tile:T", "", "", ""]})
    assert not pie.has_spot({})


def test_letting_go_on_spot_opens_the_window_with_the_words(spot_env, window, app, monkeypatch):
    info = gui.wm.WMInfo(app_name="firefox", window_title="Ein Artikel — Mozilla Firefox",
                         url="https://example.org/artikel")
    where = _spot_take(window, monkeypatch, info)
    window.on_press()
    assert window._pie_modes[0]["id"] == pie.SPOT_ID                    # usable without written text
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)                             # onto Spot at 12 o'clock
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    spot = window._spot
    assert spot is not None and spot.isVisible()                          # at once, the words still coming
    assert wait_for(lambda: not spot.live, app)
    assert spot.text.toPlainText() == "Hallo Welt, das ist ein Test."
    assert spot.page["url"] == "https://example.org/artikel" and spot.card.title.text() == "Der Artikel"
    assert window.typed == []                                             # nothing typed anywhere
    assert ("draft", "Hallo Welt, das ist ein Test.") in spot_env["client"].calls
    spot.hide()


def test_with_brepper_online_a_spot_take_brings_its_own_draft(spot_env, window, app, monkeypatch):
    """Let go on Spot: that take asks for the server's draft, and the Spot
    window posts with it; nothing is sent to make another."""
    sent = _trail_server(monkeypatch, "Gesagt über die Seite")
    monkeypatch.setattr(core, "transcribe", REAL_TRANSCRIBE)
    info = gui.wm.WMInfo(app_name="firefox", window_title="Ein Artikel — Mozilla Firefox",
                         url="https://example.org/artikel")
    where = _spot_take(window, monkeypatch, info)
    window.cfg.update(provider="brepper_online", trail_url="http://trail.test")
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)                             # onto Spot at 12 o'clock
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    spot = window._spot
    assert wait_for(lambda: not spot.live, app)
    assert sent[-1]["data"]["draft"] == "1"
    assert spot.draft_id == "draft-77" and spot.raw == "Gesagt über die Seite"
    assert not [c for c in spot_env["client"].calls if c[0] == "draft"]
    spot.hide()


def test_a_spot_only_typed_has_no_draft(spot_env, app):
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    w.text.setPlainText("Nur getippt.")
    w.post()
    calls = spot_env["client"].calls
    assert not [c for c in calls if c[0] == "draft"] and calls[-1][0] == "spot" and calls[-1][4] is None


def test_a_click_on_spot_opens_the_window_at_once_with_the_live_words(spot_env, window, app, monkeypatch):
    info = gui.wm.WMInfo(app_name="brave", window_title="Seite - Brave")
    where = _spot_take(window, monkeypatch, info)
    _fake_live(monkeypatch)
    # X11 Chromium without an address from the accessibility layer: copied at the release.
    monkeypatch.setattr(gui.address_copy, "possible", lambda info: True)
    copied = []
    monkeypatch.setattr(gui.address_copy, "copy_url", lambda wid: copied.append(wid) or "https://example.org/kopiert")
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)
    window._pie_tick()
    window.on_click()
    spot = window._spot
    assert spot is not None and spot.isVisible() and spot.live and window._pill.isVisible()
    assert copied == []                                                   # not while the hotkey is held
    assert spot.card.title.text() == "Seite" and spot.page["url"] == ""
    window._on_live_text("Hallo")
    window._on_live_text("Hallo Welt")
    assert spot.text.toPlainText() == "Hallo Welt"
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: not spot.live, app)
    assert copied == ["w1"] and spot.page["url"] == "https://example.org/kopiert"
    assert spot.text.toPlainText() == "Hallo Welt, das ist ein Test."
    spot.hide()


def test_esc_during_a_spot_take_closes_the_window_it_opened(spot_env, window, app, monkeypatch):
    where = _spot_take(window, monkeypatch, gui.wm.WMInfo(app_name="brave", window_title="Seite"))
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)
    window._pie_tick()
    window.on_click()
    assert window._spot.isVisible()
    window.cancel_recording()
    assert not window._spot.isVisible() and not window._spot_take


def test_another_place_picked_after_spot_closes_its_window(spot_env, window, app, monkeypatch):
    where = _spot_take(window, monkeypatch, gui.wm.WMInfo(app_name="brave", window_title="Seite"))
    done = []
    monkeypatch.setattr(window, "_use_words", lambda *a, **kw: done.append(a[3]))
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)
    window._pie_tick()
    window.on_click()
    assert window._spot.live
    where["pos"] = window._pill.geometry().center()
    window._pie_tick()
    window._pill_hover_since -= 1
    window._pie_tick()
    r = QPoint(window._pie.centre)
    where["pos"] = r                                                      # Verbatim, in the circle opened again
    window._pie_tick()
    window.on_click()
    assert not window._spot.isVisible() and not window._spot_take
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: done, app) and done == [None]


def test_the_hotkey_in_the_spot_window_dictates_at_its_cursor_without_the_circle(spot_env, window, app, monkeypatch):
    window.cfg.update(SPOT_CFG)
    spot = window._spot_window()
    spot.begin("https://example.org/a", "", live=False)
    spot.finish("Anfang.", 1.0)
    monkeypatch.setattr(spot, "wants_dictation", lambda: True)
    _fake_live(monkeypatch)
    window.on_press()
    assert window._spot_target is spot and spot.busy
    assert not (window._pie is not None and window._pie.isVisible())      # no circle
    window._on_live_text("noch")
    assert spot.text.toPlainText() == "Anfang. Noch"
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: not spot.busy, app)
    assert spot.text.toPlainText() == "Anfang. Hallo Welt, das ist ein Test."
    assert window.typed == []
    spot.hide()


LIMIT = ("Deine Sprechzeit ist aufgebraucht (30 Minuten in 24 Stunden). Tippen geht weiter, sprechen kannst du "
         "wieder in etwa 4 Stunden.")


def _at_the_limit(audio, cfg, **kw):
    raise core.Refused(LIMIT)          # as transcribe() does at Trail's 429 speech_limit


def test_a_take_in_the_spot_window_is_a_spots_and_its_refusal_shows_there(spot_env, window, app, monkeypatch):
    """Dictated into the Spot window, the take is a Spot's (Brepper Online
    takes it); refused at Trail's limit for the day, the window says why."""
    window.cfg.update(SPOT_CFG)
    spot = window._spot_window()
    spot.begin("https://example.org/a", "", live=False)
    spot.finish("Anfang.", 1.0)
    monkeypatch.setattr(spot, "wants_dictation", lambda: True)
    asked = []
    monkeypatch.setattr(core, "transcribe", lambda audio, c, **kw: asked.append(kw.get("spot")) or "noch mehr")
    window.on_press()
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: not spot.busy, app)
    assert asked == [True] and spot.text.toPlainText() == "Anfang. Noch mehr"
    monkeypatch.setattr(core, "transcribe", _at_the_limit)
    window.on_press()
    window.press_time -= 2
    window.on_release()
    assert wait_for(lambda: not spot.busy, app)
    assert spot.note.isVisibleTo(spot) and spot.note.text() == LIMIT
    assert spot.text.toPlainText() == "Anfang. Noch mehr"                   # what was there stays
    spot.hide()


def test_a_spot_take_refused_at_the_limit_says_so_in_the_spot_window(spot_env, window, app, monkeypatch):
    """Its own sentence, without a recording kept as if the speech recognition had failed."""
    monkeypatch.setattr(core, "transcribe", _at_the_limit)
    kept = []
    monkeypatch.setattr(core, "keep_failed_audio", kept.append)
    where = _spot_take(window, monkeypatch, gui.wm.WMInfo(app_name="firefox", window_title="Ein Artikel",
                                                          url="https://example.org/artikel"))
    window.on_press()
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)                             # onto Spot at 12 o'clock
    window._pie_tick()
    window.press_time -= 2
    window.on_release()
    spot = window._spot
    assert wait_for(lambda: not spot.live, app)
    assert spot.isVisible() and spot.note.isVisibleTo(spot) and spot.note.text() == LIMIT and kept == []
    spot.hide()


def test_with_brepper_online_a_take_not_for_a_spot_says_where_to_choose_another(window, app, monkeypatch):
    """Refused before anything is sent: a clean message, no recording kept as
    if the speech recognition had failed, nothing typed."""
    from test_gui import FakeStream
    import numpy as np
    sent = _trail_server(monkeypatch)
    monkeypatch.setattr(core, "transcribe", REAL_TRANSCRIBE)
    kept = []
    monkeypatch.setattr(core, "keep_failed_audio", kept.append)
    window.cfg.update(provider="brepper_online", trail_url="http://trail.test", trail_token="tok")
    errors = []
    window.bridge.error.connect(errors.append)
    speech = (np.sin(np.linspace(0, 400 * np.pi, 16000)) * 8000).astype(np.int16).reshape(-1, 1)
    window._stop_and_transcribe_worker((FakeStream(), [speech]), ("notepad", "x"), None)
    assert errors == ["Brepper Online is only for Spots for now. For everything else choose another speech "
                      "recognition: Settings > General > Speech recognition."]
    assert sent == [] and kept == [] and window.typed == []


# --- signing in -----------------------------------------------------------------------------------

def test_pairing_opens_the_browser_and_hands_the_token_on(app, monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(trail_client.requests, "Session", lambda: session)
    opened = []

    def browser(url):       # the approve page, then the redirect back to this computer
        opened.append(url)
        port = session.calls[0][2]["callback_port"]
        threading.Thread(target=_callback_get, args=(port, f"/trail-paired?pair_id=p1&code={BROWSER_CODE}"),
                         daemon=True).start()
    monkeypatch.setattr(spot_window, "open_url", browser)
    pairing = spot_window.Pairing()
    got, failed = [], []
    pairing.done.connect(got.append)
    pairing.failed.connect(failed.append)
    pairing.start("http://trail.test", interval=0.05)
    assert wait_for(lambda: got or failed, app)
    assert opened == ["http://t/geraet/p1"] and failed == []
    assert got[0]["device_token"] == "dev-token-1" and got[0]["me"]["handle"] == "lena"
    assert not pairing.running


def test_settings_sign_in_and_out_of_trail(app, window, monkeypatch):
    saved = []
    monkeypatch.setattr(core, "save_config", lambda c: saved.append(dict(c)))

    class FakePairing(spot_window.Pairing):
        def start(self, url, **kw):
            self.running = True
            self.url = url
    monkeypatch.setattr(spot_window, "Pairing", FakePairing)
    dlg = gui.SettingsDialog(dict(window.cfg, provider="brepper_online"), window)     # chosen in development
    dlg.trail_ready.connect(window._on_trail_ready)
    assert dlg.trail_btn.text() == "Sign in" and dlg.trail_status.text() == "Not signed in."
    dlg.provider_box.setCurrentIndex(dlg.provider_box.findData("brepper_online"))
    assert not dlg.api_key_wrap.isVisibleTo(dlg) and "Not signed in yet" in dlg.hint.text()
    assert "only for Spots" in dlg.hint.text()
    dlg.trail_btn.click()
    assert dlg._trail_pairing.url == "https://brepper.com" and dlg.trail_btn.text() == "Cancel"
    dlg._trail_pairing.running = False
    dlg._trail_pairing.done.emit({"device_token": "dev-token-1", "me": {"handle": "lena"}})
    assert window.cfg["trail_token"] == "dev-token-1" and saved[-1]["trail_handle"] == "lena"
    assert dlg.trail_status.text() == "Signed in as @lena" and "@lena" in dlg.hint.text()
    values = dlg.values()
    assert values["provider"] == "brepper_online" and "trail_token" not in values
    monkeypatch.setattr(trail_client.TrailClient, "sign_out", lambda self: None)
    dlg.trail_btn.click()                                                 # sign out: forgotten at once
    assert window.cfg["trail_token"] == "" and saved[-1]["trail_token"] == ""
    assert dlg.trail_btn.text() == "Sign in"
    dlg.reject()


def test_settings_offer_brepper_online_to_nobody_new(app, window, monkeypatch):
    """For Spots only for now: not among the speech recognitions
    (the welcome's "Set it up myself" opens the same list), but still there
    where it is chosen (development settings), so Save does not switch it."""
    def offered(cfg):
        dlg = gui.SettingsDialog(cfg, window)
        ids = [dlg.provider_box.itemData(i) for i in range(dlg.provider_box.count())]
        dlg.reject()
        return ids
    assert "brepper_online" not in offered(window.cfg) and "groq" in offered(window.cfg)
    assert "brepper_online" in offered(dict(window.cfg, provider="brepper_online"))
    monkeypatch.setattr(core, "ONLINE_FOR_ALL", True)                    # open for all dictation
    assert "brepper_online" in offered(window.cfg)


def test_the_token_never_reaches_the_log(spot_env, app, caplog):
    import logging
    caplog.set_level(logging.DEBUG, logger="dictate")
    session = FakeSession({"GET /me": FakeResponse(401, {"error": "not_signed_in"})})
    client = trail_client.TrailClient("http://trail.test", "secret-device-token", session=session)
    with pytest.raises(trail_client.TrailError):
        client.me()
    w = _spot({"trail_url": "http://trail.test", "trail_token": "secret-device-token"})
    w.begin("https://example.org/a", "", live=False)
    w.finish("x", 1.0)
    assert "secret-device-token" not in caplog.text
    w.hide()


def test_a_ctrl_shortcut_in_the_window_leaves_the_marked_text_alone(spot_env, app):
    """The hotkey (Ctrl) pressed for Ctrl+C: the take is thrown away and the
    marked text is as it was; words heard and then thrown away give it back."""
    from PyQt6.QtGui import QTextCursor
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    w.finish("Eins zwei drei.", 1.0)
    cur = w.text.textCursor()
    cur.setPosition(5)
    cur.setPosition(9, QTextCursor.MoveMode.KeepAnchor)                   # "zwei"
    w.text.setTextCursor(cur)
    w.dictation_start()
    w.dictation_end("")
    assert w.text.toPlainText() == "Eins zwei drei." and w.text.textCursor().selectedText() == "zwei"
    w.dictation_start()
    w.dictation_live("vier")
    assert w.text.toPlainText() == "Eins vier drei."
    w.dictation_end("")
    assert w.text.toPlainText() == "Eins zwei drei." and w.raw == "Eins zwei drei."


def test_a_draft_from_brepper_online_is_posted_without_a_new_one(spot_env, app):
    client = spot_env["client"]
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    w.finish("Hallo vom Server.", 2.0, draft_id="srv-draft", draft_text="hallo vom server")
    assert w.draft_id == "srv-draft" and w.raw == "hallo vom server"
    w.post()
    assert not any(c[0] == "draft" for c in client.calls)
    assert client.calls[-1][4] == "srv-draft"


def test_the_runner_answers_on_the_gui_thread(app):
    import threading
    runner = spot_window.Runner()
    got = []
    runner.call(lambda: threading.current_thread().name, lambda r: got.append((r, threading.current_thread())))
    runner.call(lambda: 1 / 0, None, lambda e: got.append(("failed", str(e))))
    assert wait_for(lambda: len(got) == 2, app)
    ok = next(g for g in got if g[0] == "trail")
    assert ok[1] is threading.main_thread()                              # worked on a thread, answered here
    assert any(g[0] == "failed" and "division" in g[1] for g in got)
