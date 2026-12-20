"""webhook.py against a real HTTP server on this computer: what a flow
gets, how its reply becomes the answer, and what the user reads when the
address is wrong, down or says no."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import webhook
import wm


class Hook:
    """A webhook on 127.0.0.1: keeps what it got, answers as told."""

    def __init__(self):
        self.got = []
        self.status, self.kind, self.body = 200, "", b""
        hook = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                hook.got.append({"path": self.path, "headers": dict(self.headers),
                                 "json": json.loads(self.rfile.read(size) or b"null")})
                self.send_response(hook.status)
                if hook.kind:
                    self.send_header("Content-Type", hook.kind)
                self.send_header("Content-Length", str(len(hook.body)))
                self.end_headers()
                self.wfile.write(hook.body)

            def log_message(self, *a):
                pass
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/webhook/brepper-secret"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, body, kind="", status=200):
        self.body = body.encode() if isinstance(body, str) else body
        self.kind, self.status = kind, status


@pytest.fixture(scope="module")
def _server():
    h = Hook()
    yield h
    h.server.shutdown()
    h.server.server_close()


@pytest.fixture
def hook(_server):
    _server.got.clear()
    _server.answer("")
    return _server


def test_the_words_and_the_window_go_as_json(hook):
    info = wm.WMInfo(app_name="brave", window_title="Rezept - Brave", url="https://example.org/r", selection="Mehl")
    body = webhook.payload("Licht im Wohnzimmer an", "Haus", " Nur Licht. ", info, "abc123")
    assert webhook.send(hook.url, body) == ""          # Home Assistant: nothing comes back
    got = hook.got[0]
    assert got["path"] == "/api/webhook/brepper-secret"
    assert got["headers"]["Content-Type"] == "application/json"
    sent = got["json"]
    assert {k: sent[k] for k in ("text", "entry", "instructions", "app", "title", "url", "selection",
                                 "session_id", "follow_up", "source")} == {
        "text": "Licht im Wohnzimmer an", "entry": "Haus", "instructions": "Nur Licht.", "app": "brave",
        "title": "Rezept - Brave", "url": "https://example.org/r", "selection": "Mehl", "session_id": "abc123",
        "follow_up": False, "source": "brepper"}
    assert sent["time"][:2] == "20" and "T" in sent["time"]


def test_without_the_window_its_fields_are_there_and_empty():
    body = webhook.payload("hallo")
    assert body["app"] == body["title"] == body["url"] == body["selection"] == body["session_id"] == ""


@pytest.mark.parametrize("body, kind, want", [
    ("Licht ist an.", "text/plain", "Licht ist an."),
    ('{"output": "Erledigt, Termin steht."}', "application/json", "Erledigt, Termin steht."),
    ('{"message": "Workflow was started"}', "application/json", "Workflow was started"),
    ('[{"text": "eins"}, {"text": "zwei"}]', "application/json", "eins\nzwei"),
    ('{"data": {"answer": "tief drin"}}', "application/json", "tief drin"),
    ('{"temp": 21, "unit": "C"}', "application/json", '{\n  "temp": 21,\n  "unit": "C"\n}'),
    ('"nur ein String"', "application/json", "nur ein String"),
    ("<html><body>Login</body></html>", "text/html", ""),
    ("{}", "application/json", ""),
    ("", "", ""),
])
def test_the_reply_becomes_the_answer(hook, body, kind, want):
    hook.answer(body, kind)
    assert webhook.send(hook.url, webhook.payload("x")) == want


def test_a_no_from_the_webhook_says_what_it_said(hook):
    hook.answer('{"code": 404, "message": "The requested webhook \\"POST brepper\\" is not registered."}',
                "application/json", status=404)
    with pytest.raises(RuntimeError) as e:
        webhook.send(hook.url, webhook.payload("x"))
    host = f"127.0.0.1:{hook.server.server_port}"
    assert str(e.value).startswith(f"{host}: HTTP 404 (") and "not registered" in str(e.value)
    assert "brepper-secret" not in str(e.value)        # the address's secret part stays out of messages


def test_an_address_that_is_down_or_wrong_says_so():
    with pytest.raises(RuntimeError, match="127.0.0.1:9 cannot be reached"):
        webhook.send("http://127.0.0.1:9/hook", webhook.payload("x"), timeout=(1, 1))
    for wrong in ("", "homeassistant.local:8123/api/webhook/x", "ftp://host/x", "http://"):
        assert not webhook.valid_url(wrong)
        with pytest.raises(RuntimeError, match="http:// or https://"):
            webhook.send(wrong, webhook.payload("x"))
    assert webhook.valid_url(" https://n8n.example.org/webhook/abc ")


def test_no_connection_in_time_is_unreachable_and_a_slow_flow_did_not_answer():
    """A machine that is off takes no connection at all: that is "cannot be
    reached", not "did not answer in time", which is for a flow that took the
    words and is still at work when the time is up."""
    import requests

    class Failing:
        def __init__(self, error):
            self.error = error

        def post(self, *args, **kwargs):
            raise self.error

    for error, said in ((requests.ConnectTimeout(), "cannot be reached"),
                        (requests.ReadTimeout(), "did not answer in time")):
        with pytest.raises(RuntimeError, match=f"^n8n.example.org {said}$"):
            webhook.send("https://n8n.example.org/webhook/abc", webhook.payload("x"), http=Failing(error))


def test_the_answer_window_client_sends_the_newest_question_with_its_session(hook):
    hook.answer('{"output": "Antwort"}', "application/json")
    info = wm.WMInfo(app_name="brave", window_title="Seite")
    client = webhook.WebhookClient(hook.url, "Recherche", "Kurz.", info, "sess1")
    assert list(client.stream([{"role": "user", "content": "Was ist das?"}])) == ["Antwort"]
    hook.answer("")
    turns = [{"role": "user", "content": "Was ist das?"}, {"role": "assistant", "content": "Antwort"},
             {"role": "user", "content": [{"type": "text", "text": "Und das?"}, {"type": "image_url"}]}]
    assert list(client.stream(turns)) == [f"Sent to 127.0.0.1:{hook.server.server_port}. It sent no text back."]
    first, second = hook.got[0]["json"], hook.got[1]["json"]
    assert (first["text"], first["follow_up"], first["session_id"]) == ("Was ist das?", False, "sess1")
    assert (second["text"], second["follow_up"], second["session_id"]) == ("Und das?", True, "sess1")
    assert second["title"] == "Seite" and second["entry"] == "Recherche" and second["instructions"] == "Kurz."
    client.cancel()
