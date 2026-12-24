"""Stand-ins for the cloud providers, as their documentation of 23 December
2026 describes them (docs/cloud.md): what a request has to have and must not
have, the form of an answer, of a stream and of an error. A request the real
one would refuse is refused here as well, so a test that passes says that the
request keeps to the documentation, not that the provider was ever asked.

    with FakeCloud() as cloud:
        cloud.answer = lambda messages, schema: '{"kind": "do"}'
        cloud.base("anthropic")          # the address to put in place of the provider's
        cloud.faults.append((429, {...}, {"retry-after": "1"}))

cloud.answer = Bridge(url, model) passes the question on to a real model on
this network, so that whole tasks run through each provider's language.
"""
import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "good-key-0123456789"
BASES = {"openai": "/oa/v1", "mistral": "/mi/v1", "groq": "/gq/openai/v1", "openrouter": "/or/api/v1", "own": "/ow/v1",
         "anthropic": "/an/v1", "gemini": "/ge/v1beta"}

# The models each has, and what is special about them.
MODELS = {
    "openai": {"gpt-6-luna": {}, "gpt-6.1-terra": {}},
    "anthropic": {"claude-haiku-5-5": {}, "claude-sonnet-5-6": {"always thinks": True}},
    "gemini": {"gemini-3.5-flash-lite": {}, "gemini-helium": {}},
    "mistral": {"mistral-small-2603": {"efforts": ("none", "high")}, "mistral-large-4-0": {"efforts": ("low", "medium", "high")}},
    "openrouter": {"qwen/qwen4-35b-a3b": {}, "openai/gpt-6-luna": {}, "anthropic/claude-haiku-5.5": {}},
    "groq": {"openai/gpt-oss-120b": {"efforts": ("low", "medium", "high"), "blind": True},
             "openai/gpt-oss-20b": {"efforts": ("low", "medium", "high"), "blind": True},
             "qwen/qwen3.8-27b": {"efforts": ("none", "default", "low", "medium", "high")}},
    "own": {"some-model": {}},
}
# The fields of a request, from each reference (those that could matter here; any other is unknown).
FIELDS = {
    "openai": {"model", "messages", "max_completion_tokens", "max_tokens", "store", "stream", "stream_options", "response_format", "reasoning_effort",
               "prompt_cache_key", "prompt_cache_options", "temperature", "top_p", "verbosity", "seed", "stop", "tools", "tool_choice", "metadata", "service_tier"},
    "mistral": {"model", "messages", "max_tokens", "stream", "response_format", "reasoning_effort", "prompt_cache_key", "temperature", "top_p",
                "random_seed", "stop", "safe_prompt", "tools", "tool_choice", "prediction", "presence_penalty", "frequency_penalty"},
    "groq": {"model", "messages", "max_completion_tokens", "max_tokens", "stream", "stream_options", "response_format", "reasoning_effort",
             "reasoning_format", "include_reasoning", "temperature", "top_p", "seed", "stop", "tools", "tool_choice", "service_tier"},
    "openrouter": {"model", "messages", "max_tokens", "max_completion_tokens", "stream", "response_format", "reasoning", "provider", "temperature", "top_p",
                   "seed", "stop", "tools", "tool_choice", "models", "plugins", "usage", "stream_options", "verbosity"},
    "own": {"model", "messages", "max_tokens", "stream", "stream_options", "response_format", "temperature", "chat_template_kwargs"},
    "anthropic": {"model", "messages", "max_tokens", "system", "stream", "thinking", "output_config", "stop_sequences", "metadata", "tools",
                  "tool_choice", "service_tier", "cache_control", "inference_geo", "fallbacks"},
    "gemini": {"model", "input", "system_instruction", "generation_config", "response_format", "stream", "store", "tools", "previous_interaction_id", "background"},
}


class Refuse(Exception):
    def __init__(self, status, code, message, param=None):
        super().__init__(message)
        self.status, self.code, self.param = status, code, param


def check_schema(schema, who, at="schema"):
    """The rules for a form: OpenAI's (Groq and OpenRouter have the same for strict) and Anthropic's."""
    if who in ("openai", "groq", "openrouter", "mistral"):
        known = {"type", "properties", "required", "additionalProperties", "items", "enum", "const", "anyOf", "description", "title", "minimum", "maximum",
                 "minItems", "maxItems", "minLength", "maxLength", "pattern", "format", "multipleOf", "exclusiveMinimum", "exclusiveMaximum", "$ref", "$defs"}
        all_required = True
    elif who == "anthropic":
        known = {"type", "properties", "required", "additionalProperties", "items", "enum", "const", "anyOf", "allOf", "description", "title", "default",
                 "minItems", "minLength", "maxLength", "format", "$ref", "$defs", "pattern"}
        all_required = False
    else:
        known, all_required = None, False
    if at == "schema" and schema.get("type") != "object":
        raise Refuse(400, "invalid_json_schema", "schema must be a JSON Schema of 'type: \"object\"'", "response_format")
    for k in schema:
        if known is not None and k not in known:
            raise Refuse(400, "invalid_json_schema", f"In context={at}, '{k}' is not permitted.", "response_format")
    if who == "anthropic" and schema.get("minItems", 0) not in (0, 1):
        raise Refuse(400, "invalid_request_error", "For 'array' type, 'minItems' values other than 0 or 1 are not supported")
    if who == "anthropic" and "anyOf" in schema and ({"type", "properties"} & set(schema)):
        raise Refuse(400, "invalid_request_error", "anyOf cannot stand beside type")
    if schema.get("type") == "object" and known is not None:
        if schema.get("additionalProperties") is not False:
            raise Refuse(400, "invalid_json_schema", f"In context={at}, 'additionalProperties' is required to be supplied and to be false.", "response_format")
        names = set(schema.get("properties") or {})
        if all_required and set(schema.get("required") or []) != names:
            raise Refuse(400, "invalid_json_schema", f"In context={at}, 'required' is required to be supplied and to be an array including every key in properties.",
                         "response_format")
    for name, s in (schema.get("properties") or {}).items():
        check_schema(s, who, f"{at}.{name}")
    if isinstance(schema.get("items"), dict):
        check_schema(schema["items"], who, at + ".items")
    for s in schema.get("anyOf") or []:
        check_schema(s, who, at + ".anyOf")


def _picture(data, kind):
    if kind not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        raise Refuse(400, "invalid_image", f"unsupported picture type {kind}")
    raw = base64.b64decode(data, validate=True)
    if raw[:2] != b"\xff\xd8" and raw[:4] != b"\x89PNG":
        raise Refuse(400, "invalid_image", "this is no picture")
    return {"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}}


class FakeCloud:
    """All providers on one port of this computer."""

    def __init__(self):
        self.requests = []              # (who, headers, body) of every accepted or refused call
        self.faults = []                # what the next calls get instead of an answer: (status, body, headers) or a function of the handler
        self.answer = lambda messages, schema: "ready"
        self.pieces = 5                 # letters in each piece of a stream
        self.usage = None               # {"in", "cached", "written", "out"}; None: counted from the letters
        self.end = ""                   # "cut", "refused": how the next answers end
        self.thoughts = False           # does the model show thoughts before the answer?
        self.break_after = None         # a stream breaks off after so many pieces, with the provider's own error
        self._server = None

    def __enter__(self):
        fake = self

        class Handler(_Handler):
            cloud = fake
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *a):
        self._server.shutdown()
        self._server.server_close()

    def base(self, who) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}{BASES[who]}"

    # ------------------------------------------------------ reading a request
    def read(self, who, body):
        """(messages as chat completions have them, schema, stream) or Refuse."""
        for k in body:
            if k not in FIELDS[who]:
                raise Refuse(*{"mistral": (422, "extra_forbidden", f"Extra inputs are not permitted: {k}"),
                               "anthropic": (400, "invalid_request_error", f"{k}: Extra inputs are not permitted"),
                               "gemini": (400, "parameter_unknown", f"Unknown parameter '{k}'.")}.get(
                    who, (400, "unknown_parameter", f"Unrecognized request argument supplied: {k}")), k)
        model = MODELS[who].get(body.get("model"))
        if model is None:
            raise Refuse(404, {"openai": "model_not_found", "anthropic": "not_found_error", "gemini": "model_not_found"}.get(who, "model_not_found"),
                         f"The model '{body.get('model')}' does not exist or you do not have access to it.", "model")
        return {"anthropic": self._anthropic, "gemini": self._gemini}.get(who, self._chat)(who, model, body)

    def _chat(self, who, model, body):
        if who == "openai" and "max_tokens" in body:
            raise Refuse(400, "unsupported_parameter", "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.",
                         "max_tokens")
        if who == "openai" and "temperature" in body and body.get("reasoning_effort", "medium") != "none":
            raise Refuse(400, "unsupported_parameter", "'temperature' is not supported with this model", "temperature")
        effort = body.get("reasoning_effort")
        if effort is not None and effort not in model.get("efforts", ("none", "minimal", "low", "medium", "high", "xhigh")):
            raise Refuse(400, "invalid_value", f"reasoning_effort: '{effort}' is not supported by this model", "reasoning_effort")
        if who == "groq" and "include_reasoning" in body and "reasoning_format" in body:
            raise Refuse(400, "invalid_request_error", "include_reasoning cannot be used with reasoning_format")
        if "stream_options" in body and not body.get("stream"):
            raise Refuse(400, "invalid_request_error", "stream_options needs stream", "stream_options")
        if who == "openrouter":
            p = body.get("provider") or {}
            if set(p) - {"order", "allow_fallbacks", "require_parameters", "data_collection", "zdr", "only", "ignore", "quantizations", "sort", "max_price"}:
                raise Refuse(400, 400, "provider: unknown field")
            if set(body.get("reasoning") or {}) - {"effort", "max_tokens", "exclude", "enabled"}:
                raise Refuse(400, 400, "reasoning: unknown field")
        messages, pictures = [], 0
        if not body.get("messages"):
            raise Refuse(400, "invalid_request_error", "messages is empty", "messages")
        for m in body["messages"]:
            if m.get("role") not in ("system", "user", "assistant", "developer") or set(m) - {"role", "content"}:
                raise Refuse(400, "invalid_request_error", "a message has a role and content", "messages")
            content = m["content"]
            if isinstance(content, list):
                for part in content:
                    if part.get("type") == "text":
                        continue
                    if part.get("type") != "image_url" or model.get("blind"):
                        raise Refuse(400, "invalid_request_error", "messages[].content must be a string", "messages")
                    image = part["image_url"]
                    if set(image) - {"url", "detail"} or image.get("detail", "auto") not in ("low", "high", "auto", "original"):
                        raise Refuse(400, "invalid_request_error", "image_url", "messages")
                    m2 = re.fullmatch(r"data:(image/\w+);base64,(.+)", image["url"], re.S)
                    if not m2:
                        raise Refuse(400, "invalid_image_url", "image_url")
                    _picture(m2.group(2), m2.group(1))
                    pictures += 1
            elif not isinstance(content, str):
                raise Refuse(400, "invalid_request_error", "content", "messages")
            messages.append({"role": m["role"], "content": content})
        if who == "groq" and pictures > 3:
            raise Refuse(400, "invalid_request_error", "at most 3 images")
        form = body.get("response_format")
        schema = None
        if form is not None:
            js = form.get("json_schema") or {}
            if form.get("type") != "json_schema" or not js.get("name") or js.get("strict") is not True:
                raise Refuse(400, "invalid_request_error", "response_format", "response_format")
            schema = js["schema"]
            check_schema(schema, who)
            if who == "groq" and body.get("stream"):
                raise Refuse(400, "invalid_request_error", "Streaming is not supported with structured outputs", "response_format")
        return messages, schema, bool(body.get("stream"))

    def _anthropic(self, who, model, body):
        if not isinstance(body.get("max_tokens"), int) or body["max_tokens"] < 1:
            raise Refuse(400, "invalid_request_error", "max_tokens: Field required")
        thinking = (body.get("thinking") or {}).get("type")
        if thinking and (thinking not in ("adaptive", "disabled") or thinking == "disabled" and model.get("always thinks")):
            raise Refuse(400, "invalid_request_error", f"thinking.type: '{thinking}' is not supported by this model")
        config = body.get("output_config") or {}
        if set(config) - {"effort", "format"} or config.get("effort", "low") not in ("low", "medium", "high", "xhigh", "max"):
            raise Refuse(400, "invalid_request_error", "output_config: Extra inputs are not permitted")
        messages = []
        system = body.get("system")
        if system:
            blocks = [{"type": "text", "text": system}] if isinstance(system, str) else system
            if any(set(b) - {"type", "text", "cache_control"} or b.get("type") != "text" or not b.get("text") for b in blocks):
                raise Refuse(400, "invalid_request_error", "system: text blocks only")
            messages.append({"role": "system", "content": "\n".join(b["text"] for b in blocks)})
        if not body.get("messages") or body["messages"][0].get("role") != "user" or body["messages"][-1].get("role") != "user":
            raise Refuse(400, "invalid_request_error", "messages: the first and the last message must use the user role")
        for m in body["messages"]:
            if m.get("role") not in ("user", "assistant"):
                raise Refuse(400, "invalid_request_error", "messages: Unexpected role. The Messages API accepts a top-level `system` parameter")
            blocks = [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]
            content = []
            for b in blocks:
                if b.get("type") == "text":
                    if not b.get("text"):
                        raise Refuse(400, "invalid_request_error", "messages: text content blocks must be non-empty")
                    content.append({"type": "text", "text": b["text"]})
                elif b.get("type") == "image" and (b.get("source") or {}).get("type") == "base64":
                    content.append(_picture(b["source"]["data"], b["source"]["media_type"]))
                else:
                    raise Refuse(400, "invalid_request_error", f"messages: unknown block {b.get('type')}")
            if not content:
                raise Refuse(400, "invalid_request_error", "messages: content must not be empty")
            messages.append({"role": m["role"], "content": content})
        schema = None
        if config.get("format"):
            if config["format"].get("type") != "json_schema" or set(config["format"]) - {"type", "schema"}:
                raise Refuse(400, "invalid_request_error", "output_config.format")
            schema = config["format"]["schema"]
            check_schema(schema, "anthropic")
        return messages, schema, bool(body.get("stream"))

    def _gemini(self, who, model, body):
        if set(body.get("generation_config") or {}) - {"max_output_tokens", "thinking_level", "stop_sequences", "seed", "thinking_summaries"}:
            raise Refuse(400, "parameter_unknown", "Unknown parameter in 'generation_config'.")
        if (body.get("generation_config") or {}).get("thinking_level", "low") not in ("minimal", "low", "medium", "high", "xhigh"):
            raise Refuse(400, "invalid_request", "thinking_level")
        messages = [{"role": "system", "content": body["system_instruction"]}] if body.get("system_instruction") else []
        steps = body.get("input")
        if isinstance(steps, str):
            steps = [{"type": "user_input", "content": [{"type": "text", "text": steps}]}]
        if not steps:
            raise Refuse(400, "invalid_request", "input is required")
        for s in steps:
            if s.get("type") not in ("user_input", "model_output"):
                raise Refuse(400, "invalid_request", f"input: unknown step {s.get('type')}")
            content = []
            for c in s["content"]:
                if c.get("type") == "text":
                    content.append({"type": "text", "text": c["text"]})
                elif c.get("type") == "image" and not set(c) - {"type", "data", "mime_type", "uri", "resolution"} \
                        and c.get("resolution", "high") in ("low", "medium", "high", "ultra_high"):
                    content.append(_picture(c["data"], c["mime_type"]))
                else:
                    raise Refuse(400, "invalid_request", "input: unknown content")
            messages.append({"role": "assistant" if s["type"] == "model_output" else "user", "content": content})
        form, schema = body.get("response_format"), None
        if form:
            if form.get("type") != "text" or form.get("mime_type") != "application/json" or set(form) - {"type", "mime_type", "schema"}:
                raise Refuse(400, "invalid_request", "response_format")
            schema = form["schema"]
            check_schema(schema, "gemini")
        return messages, schema, bool(body.get("stream"))


def _letters(messages) -> int:
    return sum(len(m["content"]) if isinstance(m["content"], str) else sum(len(p.get("text") or "") for p in m["content"]) for m in messages)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    cloud = None

    def log_message(self, *a):
        pass

    def _who(self):
        return next(((w, self.path[len(b):]) for w, b in BASES.items() if self.path.startswith(b + "/")), ("", ""))

    def _send(self, status, data, headers=None):
        raw = json.dumps(data).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def error(self, who, status, code, message, param=None):
        """An error the way each of them says it."""
        if who == "anthropic":
            kind = {400: "invalid_request_error", 401: "authentication_error", 402: "billing_error", 403: "permission_error", 404: "not_found_error",
                    413: "request_too_large", 429: "rate_limit_error", 500: "api_error", 529: "overloaded_error"}.get(status, "api_error")
            return {"type": "error", "error": {"type": kind, "message": message}, "request_id": "req_1"}
        if who == "gemini":
            return {"error": {"code": code, "message": message}}
        if who == "openrouter":
            return {"error": {"code": status, "message": message}}
        if who == "mistral":
            return {"object": "error", "message": message, "type": code, "param": param, "code": None}
        return {"error": {"message": message, "type": "invalid_request_error", "param": param, "code": code}}

    def _key_ok(self, who):
        given = {"anthropic": self.headers.get("x-api-key"), "gemini": self.headers.get("x-goog-api-key")}.get(
            who, (self.headers.get("Authorization") or "").removeprefix("Bearer "))
        return given == KEY or who == "own" and not given

    def do_GET(self):
        who, rest = self._who()
        if not self._key_ok(who):
            return self._send(401, self.error(who, 401, "authentication", "invalid x-api-key"))
        self._send(200, {"data": [{"id": m} for m in MODELS[who]]} if rest == "/models" else {})

    def do_POST(self):
        who, rest = self._who()
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        cloud = self.cloud
        body = json.loads(raw)
        cloud.requests.append((who, dict(self.headers), body))
        if cloud.faults:
            fault = cloud.faults.pop(0)
            if callable(fault):
                return fault(self)
            status, data, headers = fault
            return self._send(status, self.error(who, status, data, data) if isinstance(data, str) else data, headers)
        try:
            if rest != {"anthropic": "/messages", "gemini": "/interactions"}.get(who, "/chat/completions"):
                raise Refuse(404, "not_found", "no such address")
            if not self._key_ok(who):
                raise Refuse(401, "invalid_api_key", "Incorrect API key provided")
            if who == "anthropic" and self.headers.get("anthropic-version") != "2026-10-21":
                raise Refuse(400, "invalid_request_error", "anthropic-version: header is required")
            messages, schema, stream = cloud.read(who, body)
        except Refuse as e:
            return self._send(e.status, self.error(who, e.status, e.code, str(e), e.param))
        text = cloud.answer(messages, schema)
        usage = dict(getattr(cloud.answer, "usage", None) or cloud.usage or {"in": _letters(messages) // 4 + 1, "cached": 0, "written": 0, "out": len(text) // 4 + 1})
        (self._stream if stream else self._whole)(who, body["model"], text, usage)

    # ------------------------------------------------------ answers
    @staticmethod
    def chat_usage(who, u):
        out = {"prompt_tokens": u["in"] + u.get("cached", 0) + u.get("written", 0), "completion_tokens": u["out"],
               "total_tokens": u["in"] + u.get("cached", 0) + u.get("written", 0) + u["out"],
               "prompt_tokens_details": {"cached_tokens": u.get("cached", 0), "cache_write_tokens": u.get("written", 0)}}
        if who == "openrouter":
            out["cost"] = 0.000123
        return out

    def _whole(self, who, model, text, u):
        end = self.cloud.end
        if who == "anthropic":
            content = [{"type": "thinking", "thinking": "", "signature": "x"}] if self.cloud.thoughts else []
            return self._send(200, {"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": content + [{"type": "text", "text": text}],
                                    "stop_reason": {"cut": "max_tokens", "refused": "refusal"}.get(end, "end_turn"), "stop_sequence": None,
                                    "usage": {"input_tokens": u["in"], "cache_read_input_tokens": u.get("cached", 0),
                                              "cache_creation_input_tokens": u.get("written", 0), "output_tokens": u["out"]}})
        if who == "gemini":
            steps = [{"type": "thought", "signature": "x"}] if self.cloud.thoughts else []
            return self._send(200, {"id": "v1_1", "object": "interaction", "model": model, "status": {"cut": "incomplete", "refused": "failed"}.get(end, "completed"),
                                    "steps": steps + [{"type": "model_output", "content": [{"type": "text", "text": text}]}],
                                    "usage": {"total_input_tokens": u["in"] + u.get("cached", 0), "total_cached_tokens": u.get("cached", 0),
                                              "total_output_tokens": u["out"], "total_thought_tokens": 0}})
        content = [{"type": "thinking", "thinking": [{"type": "text", "text": "hm"}]}, {"type": "text", "text": text}] if who == "mistral" and self.cloud.thoughts else text
        message = {"role": "assistant", "content": content}
        if end == "refused" and who == "openai":
            message = {"role": "assistant", "content": None, "refusal": "I can't help with that."}
        self._send(200, {"id": "c1", "object": "chat.completion", "model": model, "usage": self.chat_usage(who, u),
                         "choices": [{"index": 0, "message": message, "finish_reason": {"cut": "length", "refused": "content_filter"}.get(end, "stop")}]})

    def _event(self, data, name=""):
        raw = ((f"event: {name}\n" if name else "") + "data: " + (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)) + "\n\n").encode()
        self.wfile.write(f"{len(raw):x}\r\n".encode() + raw + b"\r\n")
        self.wfile.flush()

    def _stream(self, who, model, text, u):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        n = self.cloud.pieces
        pieces = [text[i:i + n] for i in range(0, len(text), n)]
        broken = self.cloud.break_after
        try:
            if who == "anthropic":
                self._event({"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "content": [], "model": model, "stop_reason": None,
                             "usage": {"input_tokens": u["in"], "cache_read_input_tokens": u.get("cached", 0), "cache_creation_input_tokens": u.get("written", 0),
                                       "output_tokens": 1}}}, "message_start")
                self._event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}, "content_block_start")
                self._event({"type": "ping"}, "ping")
                for i, p in enumerate(pieces):
                    if broken == i:
                        self._event({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, "error")
                        return
                    self._event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": p}}, "content_block_delta")
                self._event({"type": "content_block_stop", "index": 0}, "content_block_stop")
                self._event({"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": u["out"]}}, "message_delta")
                self._event({"type": "message_stop"}, "message_stop")
            elif who == "gemini":
                self._event({"event_type": "interaction.created", "interaction": {"id": "v1_1", "model": model, "status": "in_progress"}}, "interaction.created")
                self._event({"event_type": "step.start", "index": 0, "step": {"type": "model_output"}}, "step.start")
                for i, p in enumerate(pieces):
                    if broken == i:
                        self._event({"event_type": "error", "error": {"code": "service_unavailable", "message": "overloaded"}}, "error")
                        return
                    self._event({"event_type": "step.delta", "index": 0, "delta": {"type": "text", "text": p}}, "step.delta")
                self._event({"event_type": "step.stop", "index": 0}, "step.stop")
                self._event({"event_type": "interaction.completed", "interaction": {"id": "v1_1", "status": "completed", "usage": {
                    "total_input_tokens": u["in"] + u.get("cached", 0), "total_cached_tokens": u.get("cached", 0), "total_output_tokens": u["out"], "total_thought_tokens": 0}}},
                    "interaction.completed")
                self._event("[DONE]", "done")
            else:
                def chunk(delta, end=None, **more):
                    return {"id": "c1", "object": "chat.completion.chunk", "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": end}], **more}
                if who == "openrouter":
                    raw = b": OPENROUTER PROCESSING\n\n"
                    self.wfile.write(f"{len(raw):x}\r\n".encode() + raw + b"\r\n")
                self._event(chunk({"role": "assistant", "content": ""}))
                for i, p in enumerate(pieces):
                    if broken == i:
                        self._event({**chunk({"content": ""}, "error"), "error": {"code": 502, "message": "Provider disconnected"}} if who == "openrouter" else
                                    {"error": {"message": "The server had an error", "type": "server_error", "code": None}})
                        return
                    self._event(chunk({"content": p}))
                usage = self.chat_usage(who, u)
                options = (self.cloud.requests[-1][2].get("stream_options") or {}).get("include_usage")
                if who in ("mistral", "openrouter"):
                    self._event(chunk({"content": ""}, "stop", usage=usage))
                elif who == "groq":
                    self._event(chunk({}, "stop", x_groq={"id": "req_1", "usage": usage}))
                    if options:
                        self._event({"id": "c1", "object": "chat.completion.chunk", "model": model, "choices": [], "usage": usage})
                else:
                    self._event(chunk({}, "stop"))
                    if options:
                        self._event({"id": "c1", "object": "chat.completion.chunk", "model": model, "choices": [], "usage": usage})
                self._event("[DONE]")
        except OSError:                             # hung up in the middle, as a test may want it
            self.close_connection = True
            return
        finally:
            try:
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                self.close_connection = True


class Bridge:
    """Passes the question on to a real model on this network (chat
    completions), one at a time. usage: the tokens of the last answer, for the bill."""

    def __init__(self, url, model, key="", strict=True):
        self.url, self.model, self.key, self.strict = url.rstrip("/"), model, key, strict
        self.usage, self.calls, self.lock = None, 0, threading.Lock()

    def __call__(self, messages, schema):
        import requests
        body = {"model": self.model, "messages": messages, "max_tokens": 1500, "temperature": 0.0, "chat_template_kwargs": {"enable_thinking": False}}
        if schema is not None and self.strict:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
        with self.lock:
            self.calls += 1
            r = requests.post(self.url + "/chat/completions", json=body, headers={"Authorization": f"Bearer {self.key}"} if self.key else {}, timeout=120)
            r.raise_for_status()
            data = r.json()
            u = data.get("usage") or {}
            cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            self.usage = {"in": max(u.get("prompt_tokens", 0) - cached, 0), "cached": cached, "written": 0, "out": u.get("completion_tokens", 0)}
            return str(data["choices"][0]["message"].get("content") or "")
