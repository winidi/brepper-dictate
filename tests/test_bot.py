"""bot.py against a small local stand-in for an OpenAI-compatible service."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

import bot
import wm


class FakeBot(BaseHTTPRequestHandler):
    mode = "stream"          # stream | json | reject | strict (400 on unknown fields)
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/responses"):
            if FakeBot.mode not in ("responses", "forgetful", "spoilt", "retrying"):
                self.send_response(404)            # most bots have no Responses API
                self.end_headers()
                return
            FakeBot.seen.append((self.path, self.headers.get("Authorization"), body))
            if FakeBot.mode == "forgetful" and body.get("previous_response_id"):
                self.send_response(404)            # that answer is not kept (any more)
                self.end_headers()
                return
            if FakeBot.mode == "spoilt" and body.get("previous_response_id"):
                # Hermes cannot replay a picture its tools took in the kept conversation.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                failed = {"type": "response.failed", "response": {"error": {"message": "malformed base64 media data"}}}
                self.wfile.write(f"event: response.failed\ndata: {json.dumps(failed)}\n\n".encode())
                return
            self._responses()
            return
        FakeBot.seen.append((self.path, self.headers.get("Authorization"), body))
        if FakeBot.mode == "named":
            data = json.dumps({"error": {"message": "model is required"}}).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if FakeBot.mode == "reject" or (FakeBot.mode == "strict" and "model_options" in body):
            self.send_response(401 if FakeBot.mode == "reject" else 400)
            self.end_headers()
            return
        if FakeBot.mode == "json":
            data = json.dumps({"choices": [{"message": {"content": "Der Kunde wollte 1.200 € zahlen."}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")   # no charset, on purpose
        self.end_headers()
        if FakeBot.mode == "tools":
            # Hermes: its tool calls as named events between the answer's chunks.
            for status, label in (("running", 'web_search: "Fish Audio"'), ("completed", ""),
                                  ("running", "web_extract: https://fish.audio")):
                frame = {"tool": "web_search", "emoji": "🔍", "label": label, "toolCallId": "c1", "status": status}
                self.wfile.write(f"event: hermes.tool.progress\ndata: {json.dumps(frame, ensure_ascii=False)}\n\n".encode())
            self.wfile.write(b'event: hermes.other\ndata: {"choices": [{"delta": {"content": "nope"}}]}\n\n')
        for piece in ("Der Kunde ", "wollte ", "1.200 € ", "zahlen."):
            chunk = {"choices": [{"delta": {"content": piece}}]}
            self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
        self.wfile.write(b'data: {"choices": [{"delta": {}}]}\n\n')    # role/finish chunks carry no text
        self.wfile.write(b"data: [DONE]\n\n")


    def _responses(self):
        """Hermes' Responses stream: a tool call, its result with cards, the answer."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("X-Hermes-Session-Id", "243835a6-6b9a")
        self.end_headers()
        result = json.dumps({"result": json.dumps({"result": {"events": [], "_llm_hint": "x"}, "cards": [
            {"type": "events_found", "events": [{"title": "Sprechstunde", "starts_at": "2026-11-19T09:00:00",
                                                  "ends_at": "2026-11-19T10:00:00"}]}]})})
        call = {"type": "function_call", "name": "tool_call", "call_id": "c1",
                "arguments": json.dumps({"calls": [{"name": "mcp__yorik__check_calendar", "arguments": {}}]})}
        events = [
            {"type": "response.created", "response": {"id": "resp_1"}},
            {"type": "response.output_item.added", "item": {"type": "function_call", "name": "tool_describe",
                                                            "arguments": "{}"}},
            {"type": "response.output_item.added", "item": call},
            {"type": "response.output_item.done", "item": {"type": "function_call_output", "call_id": "c1",
                                                           "output": [{"type": "input_text", "text": result}]}},
            {"type": "response.output_text.delta", "delta": "Heute hast du "},
            {"type": "response.output_text.delta", "delta": "einen Termin."},
            {"type": "response.output_item.done", "item": {"type": "message", "content": [
                {"type": "output_text", "text": "Heute hast du einen Termin."}]}},
            {"type": "response.completed"},
        ]
        if FakeBot.mode == "retrying":
            # Hermes' model is not reachable: it says so, tries again, then answers.
            events.insert(1, "status")
        for e in events:
            if e == "status":
                status = {"kind": "lifecycle", "text": "\u23f3 Provider temporarily unavailable \u2014 retrying "
                          "automatically in 15s (cycle 1/5); cancel the request to stop"}
                self.wfile.write(b": keepalive\n\n")
                self.wfile.write(f"event: hermes.status\ndata: {json.dumps(status)}\n\n".encode())
                continue
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n".encode())


@pytest.fixture
def server():
    FakeBot.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeBot)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_streamed_answer_arrives_in_pieces_with_umlauts_intact(server):
    FakeBot.mode = "stream"
    client = bot.BotClient(server + "/", key="geheim", model="hermes-agent")
    pieces = list(client.stream(bot.build_messages("Was wollte der Kunde zahlen?")))
    assert pieces == ["Der Kunde ", "wollte ", "1.200 € ", "zahlen."]
    path, auth, body = FakeBot.seen[0]
    assert path == "/v1/chat/completions" and auth == "Bearer geheim"
    assert body["stream"] is True and body["model"] == "hermes-agent"
    assert body["messages"][-1] == {"role": "user", "content": "Was wollte der Kunde zahlen?"}


def test_a_service_that_ignores_stream_gives_one_piece(server):
    FakeBot.mode = "json"
    client = bot.BotClient(server)
    assert list(client.stream(bot.build_messages("?"))) == ["Der Kunde wollte 1.200 € zahlen."]
    _, auth, body = FakeBot.seen[0]
    assert auth is None and "model" not in body      # no key, no model: neither is sent


def test_errors_become_one_sentence(server):
    FakeBot.mode = "reject"
    with pytest.raises(requests.HTTPError) as e:
        list(bot.BotClient(server).stream(bot.build_messages("?")))
    assert "key" in bot.error_message(e.value, server)

    with socket.socket() as s:                      # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        dead = f"http://127.0.0.1:{s.getsockname()[1]}/v1"
    with pytest.raises(requests.ConnectionError) as e:
        list(bot.BotClient(dead).stream(bot.build_messages("?")))
    assert dead in bot.error_message(e.value, dead)


def test_the_window_context_travels_as_text_in_the_system_message():
    info = wm.WMInfo("thunderbird", "Angebot Müller - Mozilla Thunderbird", 1, 2, "  Preis: 1.200 €  ")
    system, user = bot.build_messages("Was wollte der Kunde zahlen?", info)
    assert user["content"] == "Was wollte der Kunde zahlen?"
    assert "Program: thunderbird" in system["content"]
    assert "Window title: Angebot Müller - Mozilla Thunderbird" in system["content"]
    assert "Preis: 1.200 €" in system["content"]
    # Nothing known: no context section at all.
    assert "Context" not in bot.build_messages("?", wm.WMInfo())[0]["content"]
    assert "Context" not in bot.build_messages("?")[0]["content"]


def test_bot_is_optional():
    assert not bot.configured({}) and not bot.configured({"bot_url": "  "})
    assert bot.configured({"bot_url": "http://127.0.0.1:8642/v1"})


def test_thinking_level_goes_as_model_options_and_strict_services_get_it_without(server):
    FakeBot.mode = "stream"
    list(bot.BotClient(server, reasoning="low").stream(bot.build_messages("?")))
    assert FakeBot.seen[-1][2]["model_options"] == {"reasoning_effort": "low"}
    assert FakeBot.seen[-1][2]["reasoning_effort"] == "low"
    list(bot.BotClient(server).stream(bot.build_messages("?")))
    assert "model_options" not in FakeBot.seen[-1][2]                 # service default: nothing sent
    FakeBot.mode = "strict"
    FakeBot.seen = []
    pieces = list(bot.BotClient(server, reasoning="none").stream(bot.build_messages("?")))
    assert len(FakeBot.seen) == 2 and "model_options" not in FakeBot.seen[1][2]
    assert FakeBot.seen[1][2]["reasoning_effort"] == "none"         # the standard field stays
    assert "".join(pieces) == "Der Kunde wollte 1.200 € zahlen."
    assert bot.BotClient(server, reasoning="bogus").reasoning == ""


def test_a_window_picture_travels_as_an_image_part():
    system, user = bot.build_messages("Was steht da?", None, b"\xff\xd8jpeg")
    assert "picture" in system["content"]
    assert user["content"][0] == {"type": "text", "text": "Was steht da?"}
    assert user["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,/9hqcGVn"


def test_the_browser_address_goes_with_the_context():
    full = wm.WMInfo("brave", "IronCalc - Brave", url="https://github.com/ironcalc/IronCalc", url_source="document")
    assert "Address: https://github.com/ironcalc/IronCalc" in bot.context_text(full)
    short = wm.WMInfo("brave", "IronCalc - Brave", url="github.com/ironcalc", url_source="addressbar")
    assert "Address (as the address bar shows it): github.com/ironcalc" in bot.context_text(short)


def test_the_prompt_asks_for_drafts_in_a_fenced_block():
    # the answer window gives each fenced block its own Copy and Insert
    assert "fenced block ```text ... ```" in bot.SYSTEM_PROMPT
    assert "keep explanations outside it" in bot.build_messages("?")[0]["content"]


def test_thinking_tags_are_dropped_even_when_split_across_pieces():
    f = bot.ThinkingFilter()
    pieces = ["<thi", "nk>Hmm, the user wants", " a mail.</th", "ink>\n\nHallo ", "Herr Müller<", "br> und tschüss"]
    assert "".join(f.feed(p) for p in pieces) == "\n\nHallo Herr Müller<br> und tschüss"
    assert bot.strip_thinking("<think>x</think>Antwort") == "Antwort"
    assert bot.strip_thinking("ganz normal") == "ganz normal"


def test_the_service_names_its_error(server):
    FakeBot.mode = "named"
    with pytest.raises(requests.HTTPError) as e:
        list(bot.BotClient(server).stream(bot.build_messages("?")))
    assert bot.error_message(e.value, server).endswith("model is required")


def test_the_bots_steps_arrive_as_progress_and_stay_out_of_the_answer(server):
    FakeBot.mode = "tools"
    pieces = list(bot.BotClient(server).stream(bot.build_messages("Ist das legit?")))
    assert pieces[:2] == [bot.Progress('🔍 web_search: "Fish Audio"'), bot.Progress("🔍 web_extract: https://fish.audio")]
    assert pieces[2:] == ["Der Kunde ", "wollte ", "1.200 € ", "zahlen."]      # the other named event is no answer
    assert len(bot.Progress("x" * 300).text) == bot.Progress.MAX
    assert bot.progress_of("not json") is None and bot.progress_of('{"status": "completed"}') is None


def test_a_bot_with_the_responses_api_sends_steps_and_cards(server):
    FakeBot.mode = "responses"
    try:
        msgs = bot.build_messages("Termine heute?", None, b"\xff\xd8jpeg")
        pieces = list(bot.BotClient(server, "k").stream(msgs))
    finally:
        FakeBot.mode = "stream"
    path, _, body = FakeBot.seen[0]
    assert path.endswith("/responses") and body["instructions"].startswith("You are the assistant behind Brepper")
    user = body["input"][0]
    assert user["role"] == "user" and user["content"][0] == {"type": "input_text", "text": "Termine heute?"}
    assert user["content"][1]["type"] == "input_image" and user["content"][1]["image_url"].startswith("data:image")
    # The agent finding its tools shows no step; the Yorik call does, by its own name.
    steps = [p for p in pieces if isinstance(p, bot.Progress)]
    assert steps == [bot.Progress("yorik: check_calendar")]
    cards = [p for p in pieces if isinstance(p, bot.Cards)]
    assert len(cards) == 1 and cards[0][0]["type"] == "events_found"
    # The text arrives once, from the deltas, not again from the finished message.
    assert "".join(p for p in pieces if isinstance(p, str)) == "Heute hast du einen Termin."


def test_a_bot_without_the_responses_api_is_asked_the_usual_way(server):
    pieces = list(bot.BotClient(server, "k").stream([{"role": "user", "content": "x"}]))
    assert "".join(p for p in pieces if isinstance(p, str)) == "Der Kunde wollte 1.200 € zahlen."
    assert server in bot.BotClient._no_responses           # not asked at /responses again


def test_cards_are_found_inside_wrapped_tool_results():
    inner = {"result": {"count": 1}, "cards": [{"type": "tasks_found", "tasks": [{"title": "A"}]}, {"no": "type"}]}
    wrapped = '<untrusted_tool_result source="x">\n' + json.dumps({"result": json.dumps(inner)}) + "\n</untrusted_tool_result>"
    assert bot.cards_of(wrapped) == [{"type": "tasks_found", "tasks": [{"title": "A"}]}]
    assert bot.cards_of("no json here") == [] and bot.cards_of('{"result": "plain"}') == []
    mcp = {"content": [{"type": "text", "text": json.dumps(inner)}]}
    assert bot.cards_of(json.dumps(mcp))[0]["type"] == "tasks_found"


def test_a_follow_up_carries_the_conversation_on_at_the_service(server):
    """The service keeps what its tools found: a follow-up names the last
    answer (previous_response_id) and sends only the new question; a service
    that no longer knows it gets the whole conversation."""
    msgs = bot.build_messages("Bereite die Mail vor", None) + [
        {"role": "assistant", "content": "Liegt bereit."}, {"role": "user", "content": "Ja, sende sie jetzt."}]
    for mode in ("responses", "forgetful"):
        FakeBot.mode, FakeBot.seen = mode, []
        try:
            client = bot.BotClient(server, "k")
            list(client.stream(msgs, previous="resp_0"))
        finally:
            FakeBot.mode = "stream"
        first = FakeBot.seen[0][2]
        assert first["previous_response_id"] == "resp_0" and len(first["input"]) == 1
        assert first["input"][0]["content"][0]["text"] == "Ja, sende sie jetzt."
        assert first["instructions"].startswith("You are the assistant behind Brepper")
        if mode == "forgetful":
            again = FakeBot.seen[1][2]
            assert "previous_response_id" not in again and len(again["input"]) == 3
        assert client.response_id == "resp_1"
        assert client.session_id == "243835a6-6b9a" and client.session_profile == ""   # Hermes' session, the default profile


def test_windows_clicked_for_a_follow_up_go_with_it_pictures_too(server):
    """A follow-up asked with more windows clicked carries their context and
    pictures, also when the service keeps the conversation (only the new
    question goes)."""
    info = wm.WMInfo(app_name="brave", window_title="Einstellungen – Sicherheit")
    msg = bot.follow_up_message("Wo genau?", [(info, b"\xff\xd8jpeg")])
    assert msg["content"][0]["text"].startswith("Wo genau?") and "Sicherheit" in msg["content"][0]["text"]
    assert msg["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert bot.follow_up_message("Wo genau?") == {"role": "user", "content": "Wo genau?"}
    msgs = bot.build_messages("Wie lösche ich das?", None) + [{"role": "assistant", "content": "So."}, msg]
    FakeBot.mode = "responses"
    try:
        list(bot.BotClient(server).stream(msgs, previous="resp_0"))
    finally:
        FakeBot.mode = "stream"
    sent = FakeBot.seen[0][2]["input"]
    assert len(sent) == 1 and [p["type"] for p in sent[0]["content"]] == ["input_text", "input_image"]


def test_a_follow_up_the_service_cannot_replay_is_asked_with_the_whole_conversation(server):
    """Hermes fails on a conversation whose tools looked at pictures: the
    follow-up goes again with the whole conversation, and the answer comes."""
    msgs = bot.build_messages("Wie lösche ich das?", None) + [
        {"role": "assistant", "content": "So."}, {"role": "user", "content": "Und wo?"}]
    FakeBot.mode = "spoilt"
    try:
        pieces = list(bot.BotClient(server).stream(msgs, previous="resp_0"))
    finally:
        FakeBot.mode = "stream"
    assert "".join(p for p in pieces if isinstance(p, str)) == "Heute hast du einen Termin."
    assert FakeBot.seen[0][2]["previous_response_id"] == "resp_0"
    assert "previous_response_id" not in FakeBot.seen[1][2] and len(FakeBot.seen[1][2]["input"]) == 3


def test_hermes_saying_its_model_is_not_reachable_shows_as_a_notice(server):
    FakeBot.mode = "retrying"
    try:
        pieces = list(bot.BotClient(server).stream(bot.build_messages("Termine heute?")))
    finally:
        FakeBot.mode = "stream"
    notices = [p for p in pieces if isinstance(p, bot.Notice)]
    assert len(notices) == 1 and "15" in notices[0].text and "1" in notices[0].text
    assert "not reachable" in notices[0].text and "cancel" not in notices[0].text
    assert "".join(p for p in pieces if isinstance(p, str)) == "Heute hast du einen Termin."


def test_an_unknown_hermes_status_is_shown_in_its_own_words():
    n = bot.notice_of({"kind": "lifecycle", "text": "\u26a0\ufe0f Context is getting long; compressing"})
    assert isinstance(n, bot.Notice) and n.text == "Context is getting long; compressing"
    assert bot.notice_of({"type": "response.created"}) is None and bot.notice_of({"kind": "x", "text": "y"}) is None


class StrictResponses(BaseHTTPRequestHandler):
    """A Responses server like NInfer or vLLM: it wants a model, names any
    field it does not know, and keeps the conversations it answered."""
    seen = []

    def log_message(self, *a):
        pass

    def _error(self, message, param):
        data = json.dumps({"error": {"message": message, "param": param, "type": "invalid_request_error"}}).encode()
        self.send_response(400)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        data = json.dumps({"data": [{"id": "qwen-local"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        StrictResponses.seen.append(body)
        if not body.get("model"):
            return self._error("missing required field: model", "model")
        if "model_options" in body:
            return self._error("unknown parameter: model_options", "model_options")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for e in ({"type": "response.created", "response": {"id": "resp_9"}},
                  {"type": "response.output_text.delta", "delta": "Gern."},
                  {"type": "response.completed", "response": {"id": "resp_9"}}):
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())


@pytest.fixture
def strict_server():
    StrictResponses.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), StrictResponses)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_a_service_that_wants_a_model_gets_its_own_when_none_is_set(strict_server):
    """The connection test passes without a model name (it takes the
    server's); asking must work the same instead of failing with 400."""
    pieces = list(bot.BotClient(strict_server, "", "", "").stream(bot.build_messages("Hallo?")))
    assert "".join(p for p in pieces if isinstance(p, str)) == "Gern."
    assert StrictResponses.seen[-1]["model"] == "qwen-local"


def test_a_refused_thinking_field_does_not_cost_the_kept_conversation(strict_server):
    """A service that does not know model_options still carries the
    conversation on (previous_response_id), with only the new question."""
    msgs = bot.build_messages("Bereite die Mail vor", None) + [
        {"role": "assistant", "content": "Liegt bereit."}, {"role": "user", "content": "Sende sie."}]
    client = bot.BotClient(strict_server, "", "qwen-local", "low")
    pieces = list(client.stream(msgs, previous="resp_8"))
    assert "".join(p for p in pieces if isinstance(p, str)) == "Gern."
    last = StrictResponses.seen[-1]
    assert last["previous_response_id"] == "resp_8" and len(last["input"]) == 1
    assert "model_options" not in last and last["reasoning"] == {"effort": "low"}


# --- A Hermes that asks before it runs something ----------------------------------

class FakeHermes(BaseHTTPRequestHandler):
    """Hermes as far as asking back goes: its capabilities, a chat stream
    that asks before it runs a script and waits for the answer, the answer's
    path, and the session's record with the tool's result."""
    features = {}
    seen = []
    answers = []
    answered = threading.Event()
    refuse_session = False

    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        FakeHermes.seen.append(("GET", self.path, dict(self.headers), None))
        if self.path == "/v1/capabilities":
            self._json({"platform": "hermes-agent", "features": FakeHermes.features, "endpoints": {
                "chat_completions": {"method": "POST", "path": "/v1/chat/completions"},
                "run_approval": {"method": "POST", "path": "/v1/runs/{run_id}/approval"},
                "session_messages": {"method": "GET", "path": "/api/sessions/{session_id}/messages"}}})
        elif self.path.startswith("/api/sessions/api-1/messages"):
            result = json.dumps({"result": json.dumps({"cards": [
                {"type": "events_found", "events": [{"title": "Sprechstunde", "starts_at": "2026-11-19T09:00:00"}]}]})})
            self._json({"object": "list", "data": [
                {"id": "2", "role": "tool", "tool_call_id": "c1", "content": result},
                {"id": "1", "role": "user", "content": "Termine?"}]})
        else:
            self._json({"error": {"message": "not here"}}, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeHermes.seen.append(("POST", self.path, dict(self.headers), body))
        if self.path.startswith("/v1/runs/"):
            FakeHermes.answers.append((self.path, body))
            FakeHermes.answered.set()
            self._json({"status": "resolved"})
            return
        if self.path == "/v1/responses":
            self._json({"error": {"message": "should not be asked here"}}, 500)
            return
        if FakeHermes.refuse_session and self.headers.get("X-Hermes-Session-Id"):
            self._json({"error": {"message": "session not found"}}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("X-Hermes-Session-Id", "api-1")
        self.end_headers()

        def event(name, data):
            self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()

        event("hermes.tool.progress", {"tool": "tool_search", "label": "Searching tools", "toolCallId": "c0",
                                       "status": "running"})
        event("hermes.tool.progress", {"tool": "mcp__yorik__check_calendar", "label": "mcp__yorik__check_calendar",
                                       "toolCallId": "c2", "status": "running"})
        event("hermes.tool.progress", {"tool": "terminal", "emoji": "💻", "label": "python3 - <<'PY' print(21*2) PY",
                                       "toolCallId": "c1", "status": "running"})
        event("approval.request", {"execution_generation": 1, "command": "python3 - <<'PY'\nprint(21*2)\nPY",
                                   "description": "script execution via heredoc", "request_id": "q1",
                                   "run_id": "chatcmpl-1", "choices": ["once", "session", "always", "deny"]})
        # Hermes sends each event as a chunk of its own; this stand-in has no
        # chunks, and the reader takes 512 bytes at a time: a comment fills them.
        self.wfile.write(b": " + b" " * 600 + b"\n\n")
        self.wfile.flush()
        assert FakeHermes.answered.wait(5)
        event("hermes.tool.progress", {"tool": "terminal", "toolCallId": "c1", "status": "completed"})
        self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'content': '42'}}]})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def hermes():
    FakeHermes.features = {"approval_events": True, "run_approval_response": True,
                           "session_continuity_header": "X-Hermes-Session-Id"}
    FakeHermes.seen, FakeHermes.answers, FakeHermes.refuse_session = [], [], False
    FakeHermes.answered = threading.Event()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeHermes)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def _ask_and_answer(client, choice, previous=""):
    pieces = []
    for piece in client.stream(bot.build_messages("Wie viel ist 21 mal 2?"), previous=previous):
        pieces.append(piece)
        if isinstance(piece, bot.Approval) and choice:
            assert client.answer_approval(piece.fields(), choice)
    return pieces


def test_hermes_asks_before_it_runs_a_script_and_the_answer_goes_back(hermes):
    """At /responses Hermes waits for an answer nobody sees until it gives
    up; a Hermes that can ask back is asked where its question arrives."""
    client = bot.BotClient(hermes, key="k")
    pieces = _ask_and_answer(client, "once")
    asked = next(p for p in pieces if isinstance(p, bot.Approval))
    assert asked.command == "python3 - <<'PY'\nprint(21*2)\nPY" and asked.reason == "script execution via heredoc"
    assert FakeHermes.answers == [("/v1/runs/chatcmpl-1/approval",
                                   {"choice": "once", "request_id": "q1", "execution_generation": 1})]
    assert "".join(p for p in pieces if isinstance(p, str)) == "42"
    assert [p.text for p in pieces if isinstance(p, bot.Progress)] == [
        "yorik: check_calendar", "💻 python3 - <<'PY' print(21*2) PY"]   # the agent finding its tools: no line
    # The stream carries no tool results: the cards come from Hermes' record of the session.
    found = [c for p in pieces if isinstance(p, bot.Cards) for c in p]
    assert [c["type"] for c in found] == ["events_found"]
    assert client.response_id == "session:api-1" and client.session_id == "api-1"
    post = next(s for s in FakeHermes.seen if s[0] == "POST" and s[1] == "/v1/chat/completions")
    assert bot.CARDS_NOTE in post[3]["messages"][0]["content"]
    assert not any(s[1] == "/v1/responses" for s in FakeHermes.seen)


def test_the_approval_card_allows_once_or_denies_and_nothing_more():
    asked = bot.Approval("rm -rf build", "recursive delete", "chatcmpl-1", "q1", 3)
    card = bot.approval_card(asked)
    assert card["type"] == "approval" and card["command"] == "rm -rf build"
    assert [(a["choice"], a["approve"]) for a in card["actions"]] == [
        ("once", {"run_id": "chatcmpl-1", "request_id": "q1", "execution_generation": 3}),
        ("deny", {"run_id": "chatcmpl-1", "request_id": "q1", "execution_generation": 3})]
    assert bot.approval_of({"command": "ls", "run_id": "r"}) is None       # nothing to answer it with


def test_a_follow_up_carries_on_in_hermes_session(hermes):
    _ask_and_answer(bot.BotClient(hermes, key="k"), "deny", previous="session:api-0")
    post = next(s for s in FakeHermes.seen if s[0] == "POST" and s[1] == "/v1/chat/completions")
    assert post[2].get("X-Hermes-Session-Id") == "api-0"
    # Hermes carries a session on only for a caller with its key: without one the whole conversation goes.
    FakeHermes.seen, FakeHermes.answered = [], threading.Event()
    _ask_and_answer(bot.BotClient(hermes), "deny", previous="session:api-0")
    post = next(s for s in FakeHermes.seen if s[0] == "POST" and s[1] == "/v1/chat/completions")
    assert "X-Hermes-Session-Id" not in post[2]


def test_a_session_hermes_no_longer_has_gets_the_whole_conversation(hermes):
    FakeHermes.refuse_session = True
    pieces = _ask_and_answer(bot.BotClient(hermes, key="k"), "once", previous="session:gone")
    posts = [s for s in FakeHermes.seen if s[0] == "POST" and s[1] == "/v1/chat/completions"]
    assert [p[2].get("X-Hermes-Session-Id") for p in posts] == ["gone", None]
    assert "".join(p for p in pieces if isinstance(p, str)) == "42"


def test_closing_the_window_while_hermes_asks_says_no(hermes):
    """Nobody is there to allow it: Hermes gets a no at once instead of
    waiting for an answer until it gives up."""
    client = bot.BotClient(hermes, key="k")
    gen = client.stream(bot.build_messages("?"))
    for piece in gen:
        if isinstance(piece, bot.Approval):
            client.cancel()
            break
    gen.close()
    assert [b["choice"] for _, b in FakeHermes.answers] == ["deny"]


def test_a_hermes_that_cannot_ask_back_is_asked_as_before(hermes):
    FakeHermes.features = {"approval_events": False}
    client = bot.BotClient(hermes, key="k")
    assert client._asks_back() == {}
    with pytest.raises(requests.HTTPError):
        list(client.stream(bot.build_messages("?")))        # this stand-in refuses /responses
    assert any(s[1] == "/v1/responses" for s in FakeHermes.seen)
