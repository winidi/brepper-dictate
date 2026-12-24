"""local_model.py against a small server that speaks the OpenAI format."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import local_model
from local_model import LocalModel, NoModel, Stopped

SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"], "additionalProperties": False}


class Server:
    """One OpenAI-compatible server; answer(body) -> (status, text or list of pieces)."""

    def __init__(self, answer, models=("qwen",), location=""):
        self.asked, outer = [], self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send(200, {"data": [{"id": m} for m in models]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.asked.append((body, dict(self.headers)))
                code, said = answer(body)
                if code != 200:
                    return self._send(code, {"error": {"message": said}})
                if not body.get("stream"):
                    return self._send(200, {"choices": [{"message": {"content": said}}]})
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()

                def chunk(data):
                    self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                    self.wfile.flush()
                try:
                    for piece in said:
                        if callable(piece):
                            piece()
                            continue
                        chunk(b"data: " + json.dumps({"choices": [{"delta": {"content": piece}}]}).encode() + b"\n\n")
                    chunk(b"data: [DONE]\n\n")
                    chunk(b"")
                except OSError:
                    pass
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def serve():
    made = []

    def make(*a, **kw):
        made.append(Server(*a, **kw))
        return made[-1]
    yield make
    for s in made:
        s.close()


@pytest.mark.parametrize("url, own", [
    ("http://127.0.0.1:8765/v1", True), ("http://localhost:11434/v1", True), ("http://[::1]:1234/v1", True),
    ("http://192.168.0.7:8080/v1", True), ("http://10.1.2.3/v1", True), ("http://172.20.0.4/v1", True),
    ("http://100.101.102.103:8446/v1", True), ("https://pc.example.ts.net:8446/v1", True),
    ("http://workstation:8080/v1", True), ("http://ki.local/v1", True), ("http://ki.home.arpa/v1", True),
    ("https://api.openai.com/v1", False), ("https://8.8.8.8/v1", False), ("http://100.128.0.1/v1", False),
    ("https://192.168.0.7.evil.example/v1", False), ("https://ts.net.evil.example/v1", False),
    ("https://user@evil.example/v1", False), ("http://localhost@evil.example/v1", False),
    ("http://localhost.evil.example/v1", False), ("", False), ("http://", False),
    # 8.8.8.8 as one number, inside IPv6, and the range that carries IPv4 addresses over the internet
    ("http://134744072/v1", False), ("http://0x08080808/v1", False), ("http://[::ffff:8.8.8.8]/v1", False),
    ("http://[2002:808:808::1]/v1", False), ("http://[::ffff:192.168.0.7]/v1", True), ("http://[fd7a:115c:a1e0::1]/v1", True),
    ("http://[fe80::1%25eth0]/v1", True), ("http://0.0.0.0:11434/v1", True)])
def test_only_the_persons_own_network_counts_as_own(url, own):
    assert local_model.is_own(url) is own


def test_the_model_set_for_it_is_the_only_one_tried():
    cfg = {"assist_url": "http://a/v1", "do_planner_url": "http://b/v1"}
    assert [c[1] for c in local_model.choices(cfg)] == ["http://a/v1"]


def test_without_one_what_is_set_up_already_in_order_but_no_agent():
    cfg = {"do_planner_url": "http://b/v1/", "polish_enabled": True, "polish_backend": "external",
           "polish_external_url": "http://c/v1", "bot_url": "http://127.0.0.1:8642/v1", "bot_model": "hermes-agent"}
    assert [(c[0], c[1]) for c in local_model.choices(cfg)] == [("do", "http://b/v1"), ("polish", "http://c/v1")]
    cfg.update(bot_url="http://d:11434/v1", bot_model="qwen3")
    assert [c[0] for c in local_model.choices(cfg)] == ["do", "polish", "bot"]


def test_a_server_that_is_not_running_is_passed_over(serve):
    s = serve(lambda b: (200, "ok"))
    m = local_model.for_config({"do_planner_url": "http://127.0.0.1:9/v1", "bot_url": s.url, "bot_model": "gone"})
    assert m.url == s.url and m.model == "qwen"      # the model set there no longer exists: the one it offers


def test_a_model_elsewhere_is_refused_unless_allowed(serve, monkeypatch):
    cfg = {"assist_url": "https://api.example.com/v1"}
    with pytest.raises(NoModel, match="api.example.com"):
        local_model.for_config(cfg)
    assert local_model.for_config(dict(cfg, assist_allow_remote=True), probe=False).url == "https://api.example.com/v1"


class Line:
    def __init__(self, there, here="192.168.0.2"):
        self.there, self.here = there, here

    def getpeername(self):
        return self.there, 443

    def getsockname(self):
        return self.here, 50000


@pytest.mark.parametrize("there, here, home", [
    ("127.0.0.1", "127.0.0.1", True), ("192.168.0.7", "192.168.0.2", True), ("100.101.102.103", "100.90.1.1", True),
    ("fe80::1%12", "fe80::2%12", True), ("fd7a:115c:a1e0::1", "fd7a:115c:a1e0::2", True),
    ("2003:de:1:2::7", "2003:de:1:2:abcd::9", True),        # both in one network at home, with public IPv6 addresses
    ("2003:de:1:3::7", "2003:de:1:2:abcd::9", False), ("8.8.8.8", "192.168.0.2", False), ("8.8.8.8", "8.8.8.8", True),
    ("::ffff:8.8.8.8", "::ffff:192.168.0.2", False)])
def test_where_a_connection_ends(there, here, home):
    assert local_model._at_home(Line(there, here)) is home


def test_a_name_that_leads_out_of_the_own_network_gets_nothing(serve, monkeypatch):
    """A provider that answers for every name, somebody else's .ts.net: the name looks like home, the address is not."""
    s = serve(lambda b: (200, "ok"))
    monkeypatch.setattr(local_model, "_at_home", lambda sock: False)
    with pytest.raises(NoModel, match="not in your own network"):
        LocalModel(s.url, "m").chat([{"role": "user", "content": "private"}])
    with pytest.raises(NoModel, match="not in your own network"):
        local_model.for_config({"assist_url": s.url})
    assert s.asked == []
    assert local_model.for_config({"assist_url": s.url, "assist_allow_remote": True}).chat([{"role": "user", "content": "x"}]) == "ok"


def test_a_server_cannot_send_the_question_on_to_somewhere_else(serve, monkeypatch):
    away = serve(lambda b: (200, "ok"))
    monkeypatch.setattr(local_model, "_at_home", lambda sock: sock.getpeername()[1] != away.http.server_port)
    home = serve(lambda b: (307, "over there"), location=away.url + "/chat/completions")
    with pytest.raises(NoModel):
        LocalModel(home.url, "m", "key").chat([{"role": "user", "content": "private"}])
    assert len(home.asked) == 1 and away.asked == []


def test_no_proxy_hears_it(serve, monkeypatch):
    s, proxy = serve(lambda b: (200, "home")), serve(lambda b: (200, "proxy"))
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, proxy.url.removesuffix("/v1"))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    assert LocalModel(s.url, "m", "key").chat([{"role": "user", "content": "private"}]) == "home" and proxy.asked == []


def test_an_answer_that_is_no_json_is_not_in_the_error(serve):
    s = serve(lambda b: (200, "the page says: secret"))
    with pytest.raises(ValueError) as e:
        LocalModel(s.url, "m").json([{"role": "user", "content": "x"}], SCHEMA)
    assert "secret" not in str(e.value)         # callers write it into the log


def test_without_any_model_a_sentence():
    with pytest.raises(NoModel, match="No local model"):
        local_model.for_config({})


def test_a_strict_answer_comes_back_as_a_dict(serve):
    s = serve(lambda b: (200, '{"n": 3}'))
    assert LocalModel(s.url, "qwen", "geheim").json([{"role": "user", "content": "?"}], SCHEMA) == {"n": 3}
    body, headers = s.asked[0]
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert headers["Authorization"] == "Bearer geheim"


def test_a_server_without_strict_answers_is_asked_in_words(serve):
    def answer(body):
        if "chat_template_kwargs" in body:
            return 400, "unknown field chat_template_kwargs"
        if "response_format" in body:
            return 400, "response_format is not supported"
        return 200, "<think>hm {\"n\": 1}</think>Gern:\n```json\n{\"n\": 7}\n```"
    s = serve(answer)
    m = LocalModel(s.url, "qwen")
    assert m.json([{"role": "user", "content": "?"}], SCHEMA) == {"n": 7}
    asked = len(s.asked)
    assert m.json([{"role": "user", "content": "?"}], SCHEMA) == {"n": 7}
    assert len(s.asked) == asked + 1                 # it remembers what the server refuses
    assert "JSON" in s.asked[-1][0]["messages"][-1]["content"]


def test_an_answer_without_the_keys_is_asked_again_then_an_error(serve):
    s = serve(lambda b: (200, '{"m": 1}'))
    with pytest.raises(ValueError):
        LocalModel(s.url, "qwen").json([{"role": "user", "content": "?"}], SCHEMA)
    assert len(s.asked) == 2


def test_a_stream_leaves_out_what_the_model_thinks(serve):
    s = serve(lambda b: (200, ["<thi", "nk>geheim</th", "ink>Hal", "lo Welt"]))
    assert "".join(LocalModel(s.url, "qwen").stream([{"role": "user", "content": "?"}])).strip() == "Hallo Welt"


def test_cancel_ends_a_running_stream_at_once(serve):
    go = threading.Event()
    s = serve(lambda b: (200, ["eins ", lambda: go.wait(10), "zwei"]))
    m = LocalModel(s.url, "qwen")
    got, ended = [], []

    def read():
        try:
            for piece in m.stream([{"role": "user", "content": "?"}]):
                got.append(piece)
        except Stopped:
            ended.append(time.monotonic())
    t = threading.Thread(target=read, daemon=True)
    t.start()
    for _ in range(100):
        if got:
            break
        time.sleep(0.02)
    t0 = time.monotonic()
    m.cancel()
    t.join(3)
    go.set()
    t.join(3)
    assert got == ["eins "] and ended and ended[0] - t0 < 1.0
    with pytest.raises(Stopped):
        m.chat([{"role": "user", "content": "?"}])


def test_cancel_ends_a_call_that_waits_for_its_whole_answer(serve):
    go = threading.Event()
    s = serve(lambda b: (go.wait(10), (200, "spät"))[1])
    m, ended = LocalModel(s.url, "qwen"), []

    def ask():
        try:
            m.chat([{"role": "user", "content": "?"}])
        except Stopped:
            ended.append(time.monotonic())
    t = threading.Thread(target=ask, daemon=True)
    t.start()
    for _ in range(100):
        if s.asked:
            break
        time.sleep(0.02)
    t0 = time.monotonic()
    m.cancel()
    t.join(3)
    go.set()
    assert ended and ended[0] - t0 < 1.0


def test_one_connection_serves_several_calls(serve):
    s = serve(lambda b: (200, "ja"))
    m = LocalModel(s.url, "qwen")
    m.chat([{"role": "user", "content": "1"}])
    first = m._socket
    m.chat([{"role": "user", "content": "2"}])
    assert m._socket is first


def test_an_error_of_the_server_is_a_sentence(serve):
    s = serve(lambda b: (401, "wrong key"))
    with pytest.raises(RuntimeError, match="401"):
        LocalModel(s.url, "qwen").chat([{"role": "user", "content": "?"}])


def test_an_error_that_quotes_the_question_is_not_passed_on(serve):
    said = "Kontostand von Erika Muster: 1.234 Euro, bitte vertraulich"
    s = serve(lambda b: (400, "invalid input: " + b["messages"][0]["content"]))
    with pytest.raises(RuntimeError, match="400") as e:
        LocalModel(s.url, "qwen").chat([{"role": "user", "content": said}])
    assert "Erika" not in str(e.value) and "Muster" not in str(e.value)


@pytest.mark.parametrize("answer", [[], {"choices": []}, {"choices": [{"message": None}]}, b"<html>hello</html>"])
def test_another_program_on_that_port_is_a_sentence(serve, monkeypatch, answer):
    s = serve(lambda b: (200, "x"))
    m = LocalModel(s.url, "qwen")

    class Odd:
        def json(self):
            return json.loads(answer) if isinstance(answer, bytes) else answer
    monkeypatch.setattr(m, "_post", lambda *a, **kw: Odd())
    with pytest.raises(RuntimeError, match="no usable answer"):
        m.chat([{"role": "user", "content": "?"}])


def test_hanging_up_ends_one_call_and_not_the_next(serve):
    s = serve(lambda b: (200, "Antwort"))
    m = LocalModel(s.url, "qwen")
    m.chat([{"role": "user", "content": "1"}])
    m.hang_up()
    assert m.chat([{"role": "user", "content": "2"}]) == "Antwort"


def test_an_answer_given_up_late_does_not_hang_up_on_another_question(serve, monkeypatch):
    """An answer nobody read to its end is closed when Python gets to it, and that may be after the next question:
    it has to end its own connection, not the one used last."""
    go_on, ended, shutdown = threading.Event(), [], socket.socket.shutdown
    s = serve(lambda b: (200, ["a", lambda: go_on.wait(5), "b"] if b.get("stream") else "Antwort"))
    port = s.http.server_port

    def told(sock, how):
        if sock.getpeername()[1] == port:               # (not the server's own end)
            ended.append(sock)
        return shutdown(sock, how)
    monkeypatch.setattr(socket.socket, "shutdown", told)
    m = LocalModel(s.url, "qwen")
    given_up = m.stream([{"role": "user", "content": "1"}])
    assert next(given_up) == "a"
    its_own = m._socket
    assert m.chat([{"role": "user", "content": "2"}]) == "Antwort"
    given_up.close()
    go_on.set()
    assert ended == [its_own]
    m.hang_up()                                         # nothing is running: no connection to end
    assert ended == [its_own] and m.chat([{"role": "user", "content": "3"}]) == "Antwort"


@pytest.mark.parametrize("text, value", [
    ('{"a": 1}', {"a": 1}), ('Hier: {"a": {"b": [1, 2]}} fertig', {"a": {"b": [1, 2]}}),
    ("kein JSON", None), ('{kaputt} {"a": 2}', {"a": 2}), ("</think>[1]", [1]), ("", None),
    ('{"a": "95 Ergebnisse für „Anhänger" in Münster", "b": [{"c": "x"}]}', {"a": '95 Ergebnisse für „Anhänger" in Münster', "b": [{"c": "x"}]})])
def test_json_is_found_between_words(text, value):
    assert local_model.json_in(text) == value


def test_the_form_in_words_and_its_check():
    form = {"type": "object", "properties": {"kind": {"type": "string", "enum": ["do", "look"]}, "n": {"type": ["integer", "null"]},
                                             "all": {"type": "array", "items": {"type": "string"}}},
            "required": ["kind", "n"], "additionalProperties": False}
    assert local_model.form_in_words(form) == '{"kind": "do" | "look", "n": integer | null, "all": [string, …]}'
    fits = local_model.fits
    assert fits({"kind": "do", "n": 3}, form) and fits({"kind": "do", "n": None, "all": ["a"]}, form)
    for wrong in ({"kind": "go", "n": 3}, {"kind": "do"}, {"kind": "do", "n": True}, {"kind": "do", "n": 1, "x": 2},
                  {"kind": "do", "n": 1, "all": [1]}, [], "do"):
        assert not fits(wrong, form)


def test_where_a_strict_answer_crawls_the_form_is_asked_for_in_words(monkeypatch):
    monkeypatch.setattr(local_model, "_slow_form", {})
    now, asked = [0.0], []
    monkeypatch.setattr(local_model.time, "monotonic", lambda: now[0])
    form = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"], "additionalProperties": False}
    free = ["1 2 3", '{"n": 7}', "seven", '{"n": 8}', "seven", "eight", '{"n": 9}']

    class Said:
        def __init__(self, text, tokens): self.text, self.tokens = text, tokens
        def json(self): return {"choices": [{"message": {"content": self.text}}], "usage": {"completion_tokens": self.tokens, "prompt_tokens": 400}}

    def post(self, body, timeout, stream):
        strict = "response_format" in body
        asked.append(strict)
        now[0] += 2.0 if strict else 0.1
        return Said('{"n": 5}' if strict else free.pop(0), 17)
    monkeypatch.setattr(local_model.LocalModel, "_post", post)
    m = local_model.LocalModel("http://127.0.0.1:9/v1", "m")
    question = [{"role": "user", "content": "How many?"}]
    assert m.json(question, form) == {"n": 5} and asked == [True, False]       # slow, and the pace without a form was taken
    assert m.json(question, form) == {"n": 7} and asked[2:] == [False]         # in words now
    assert m.json(question, form) == {"n": 8} and asked[3:] == [False, False]  # no form in it: once more in words
    assert m.json(question, form) == {"n": 5} and asked[5:] == [False, False, True]      # and strict after all
    assert question == [{"role": "user", "content": "How many?"}]
    assert local_model.LocalModel("http://127.0.0.1:9/v1", "m").json(question, form) == {"n": 9}      # known for the server
