"""polish.ExternalServer against a stand-in that, like vLLM or NInfer,
refuses a request without a model name."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import polish


class Strict(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"data": [{"id": "qwen3.8-27b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Strict.seen.append(body.get("model"))
        if not body.get("model"):
            self._send(400, {"error": {"message": "missing required field: model"}})
            return
        self._send(200, {"choices": [{"message": {"content": "Sauber."}}]})


@pytest.fixture
def strict():
    Strict.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Strict)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_without_a_model_name_the_servers_own_model_is_used(strict):
    s = polish.ExternalServer(strict, "", "")
    assert s.chat([{"role": "user", "content": "x"}], 10, 5) == "Sauber."
    assert s.chat([{"role": "user", "content": "y"}], 10, 5) == "Sauber."
    assert Strict.seen == ["qwen3.8-27b", "qwen3.8-27b"]          # asked once, then remembered
    assert polish.ExternalServer(strict, "other", "").chat([{"role": "user", "content": "z"}], 10, 5) == "Sauber."
    assert Strict.seen[-1] == "other"                              # a configured name wins


def test_the_connection_test_sends_a_real_request(strict, monkeypatch):
    ok, msg = polish.test_external(strict)
    assert ok and Strict.seen == ["qwen3.8-27b"]
    # A server whose listing works but whose answers fail is reported.
    monkeypatch.setattr(polish.ExternalServer, "_model", lambda self, timeout: "")
    ok, msg = polish.test_external(strict)
    assert not ok and "missing required field: model" in msg


def test_a_mac_gets_the_llama_cpp_build_for_its_graphics_chip(monkeypatch):
    import polish
    monkeypatch.setattr(polish.sys, "platform", "darwin")
    monkeypatch.setattr(polish.core, "IS_WINDOWS", False)
    monkeypatch.setattr(polish.core, "IS_LINUX", False)
    assert polish.supported()
    assert polish.resolve_device("auto") == "metal" and polish.resolve_device("cpu") == "cpu"
    assert [d for d, _ in polish.devices()] == ["auto", "cpu"]
    assert polish._ASSETS[("darwin", "metal")][0].startswith(f"llama-{polish.LLAMA_BUILD}-bin-macos-")
    assert polish.server_command(polish.Path("s"), polish.Path("m"), 1, "auto", 4)[polish.server_command(
        polish.Path("s"), polish.Path("m"), 1, "auto", 4).index("-ngl") + 1] == "all"


class Thinker(BaseHTTPRequestHandler):
    """Like a model on OpenRouter that must think first (GLM-5.3-Flash):
    thinking takes 400 tokens, so with less nothing but thoughts comes back.
    small_context: like vLLM with a short context, a budget past 2048 is refused."""
    seen = []
    small_context = False

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"data": [{"id": "z-ai/glm-5.3-flash"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        budget = body.get("max_tokens")
        Thinker.seen.append(budget)
        if Thinker.small_context and budget > 2048:
            self._send(400, {"error": {"message": f"max_tokens {budget} is too large: the context length is 4096"}})
            return
        if budget < 400:
            self._send(200, {"choices": [{"finish_reason": "length",
                                          "message": {"content": None, "reasoning": "Let me think…"}}]})
            return
        self._send(200, {"choices": [{"finish_reason": "stop",
                                      "message": {"content": "Sauberer Satz.", "reasoning": "Let me think…"}}]})


@pytest.fixture
def thinker():
    Thinker.seen, Thinker.small_context = [], False
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Thinker)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_a_model_that_must_think_first_gets_room_for_it(thinker):
    s = polish.ExternalServer(thinker, "", "")
    assert s.chat([{"role": "user", "content": "x"}], 228, 5) == "Sauberer Satz."
    assert Thinker.seen == [polish.EXTERNAL_MIN_TOKENS]


def test_a_server_with_a_small_context_gets_the_tight_budget_after_all(thinker):
    Thinker.small_context = True
    s = polish.ExternalServer(thinker, "", "")
    assert s.chat([{"role": "user", "content": "x"}], 500, 5) == "Sauberer Satz."
    assert Thinker.seen == [polish.EXTERNAL_MIN_TOKENS, 500]


def test_only_thoughts_and_no_text_is_said_plainly():
    data = {"choices": [{"finish_reason": "length", "message": {"content": None, "reasoning": "hmm"}}]}
    with pytest.raises(RuntimeError, match="only thought"):
        polish.answer_text(data)
    data = {"choices": [{"finish_reason": "length", "message": {"content": "<think>still at it"}}]}
    with pytest.raises(RuntimeError, match="only thought"):
        polish.answer_text(data)


def test_an_answer_cut_off_is_not_typed():
    data = {"choices": [{"finish_reason": "length", "message": {"content": "Der Anfang des"}}]}
    with pytest.raises(RuntimeError, match="cut off"):
        polish.answer_text(data)
    done = {"choices": [{"finish_reason": "stop", "message": {"content": "<think>x</think>Fertig."}}]}
    assert polish.answer_text(done) == "<think>x</think>Fertig."
    assert polish._clean(polish.answer_text(done)) == "Fertig."


def test_the_built_in_model_has_room_for_a_page_when_recall_or_the_pc_control_is_on(monkeypatch):
    made = []

    class Fake:
        def __init__(self, model_id, device, threads, parallel=0, ctx_size=0):
            self.model_id, self.device, self.threads, self.parallel, self.ctx_size = model_id, device, threads, parallel, ctx_size
            made.append(ctx_size)
        start = stop = lambda self: None
        alive = lambda self: True
    monkeypatch.setattr(polish, "Server", Fake)
    monkeypatch.setattr(polish, "installed", lambda cfg: True)
    monkeypatch.setattr(polish, "_server", None)
    cfg = {"polish_enabled": True}
    for more in ({}, {}, {"pc_enabled": True}, {"recall_enabled": True}, {}):
        polish.get_server({**cfg, **more})
    assert made == [4096, 16384, 4096]
    cmd = polish.server_command(polish.Path("s"), polish.Path("m"), 1, "cpu", 4, ctx_size=16384)
    assert cmd[cmd.index("-c") + 1] == "16384"
