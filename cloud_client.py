"""A cloud model in the shape of local_model.LocalModel, for people without a
graphics card who chose one on purpose (cloud_models.py).

The callers notice nothing: chat, json and stream take and give the same. What
differs is in here:

* Three languages. "openai" (chat completions: OpenAI, Mistral, Groq,
  OpenRouter and any other address), "anthropic" (messages) and "gemini"
  (interactions). Each has its own way to say who speaks, to force an answer
  into a form, to switch the thinking off, to stream and to count.
* Nothing goes out without a last look: secrets are covered and put back into
  the answer (cloud_guard.Cover), places that are nobody's business are refused
  (may_see, _last_look), pictures only when allowed separately.
* Money: every call is written down, a day has a limit (cloud_guard.ledger).
* A busy or broken service is asked again a moment later, a wrong key or an
  empty account is not. Every failure is a sentence.

What a provider refuses in a request though its documentation allows it (a
field, a strict form) is left out from then on, for that model, as long as
Brepper runs. It never goes to another provider or model by itself.
"""
import base64
import json
import random
import re
import time
from dataclasses import dataclass
from typing import Iterator
from urllib.parse import urlsplit

import requests

import cloud_guard
import cloud_models
import core
from i18n import tr
from local_model import TIMEOUT, LocalModel, NoModel, Stopped, fits, form_in_words, is_own, json_in, without_thinking

TRIES = 3                           # for a call: two more after a busy or broken server
LONGEST_WAIT = 20.0                 # s; a server that wants more is told of, not waited for
AGAIN = {408, 429, 500, 502, 503, 504, 529}
MOST_CHARS = 160_000                # of a question; ours are a tenth of it, and beyond 100,000 tokens some prices jump
_refused = {}                       # (address, model) -> {"form", "extras"}: what it did not take


class CloudError(RuntimeError):
    """str() is a sentence for the person. kind: "key", "credit", "limit",
    "forbidden", "model", "long", "busy", "down", "offline", "slow",
    "refused", "form", "private", "answer"."""

    def __init__(self, kind, sentence):
        super().__init__(sentence)
        self.kind = kind


@dataclass
class Used:
    """The tokens of a call. usd: what the provider says it cost, if it does."""
    fresh: int = 0
    cached: int = 0
    written: int = 0
    out: int = 0
    usd: float = None

    @property
    def total_in(self):
        return self.fresh + self.cached + self.written


def _n(d, *path) -> int:
    for key in path:
        d = d.get(key) if isinstance(d, dict) else None
    return int(d) if isinstance(d, (int, float)) and d > 0 else 0


# ================================================================ the form of an answer

def closed(schema, every_field=True, drop=()):
    """The schema as strict modes want it: no object takes other fields,
    every field is required (one that was not may then be null), and without
    the words in drop."""
    if isinstance(schema, list):
        return [closed(s, every_field, drop) for s in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for k, v in schema.items():
        if k in drop:
            continue
        if k == "properties":
            out[k] = {name: closed(s, every_field, drop) for name, s in v.items()}
        elif k in ("items", "anyOf"):
            out[k] = closed(v, every_field, drop)
        else:
            out[k] = v
    if "properties" in out:
        out["additionalProperties"] = False
        need = list(out.get("required") or [])
        if every_field:
            for name in out["properties"]:
                if name not in need:
                    out["properties"][name] = {"anyOf": [out["properties"][name], {"type": "null"}]}
                    need.append(name)
        out["required"] = need
    return out


def without_nulls(value, schema):
    """Takes the nulls out again that stand for fields left out (closed)."""
    if isinstance(value, dict):
        known, need = schema.get("properties") or {}, schema.get("required") or []
        return {k: without_nulls(v, known.get(k) or {}) for k, v in value.items() if not (v is None and k in known and k not in need)}
    if isinstance(value, list):
        return [without_nulls(v, schema.get("items") or {}) for v in value]
    return value


# ================================================================ the languages

def _parts(content) -> list:
    """[("text", str) | ("image", kind, base64)] of a message's content."""
    if isinstance(content, str):
        return [("text", content)]
    out = []
    for p in content or []:
        if p.get("type") == "text":
            out.append(("text", p.get("text") or ""))
        elif p.get("type") == "image_url":
            m = re.match(r"data:image/(\w+);base64,(.*)", (p.get("image_url") or {}).get("url") or "", re.S)
            if m:
                out.append(("image", m.group(1), m.group(2)))
    return out


class _OpenAI:
    """Chat completions, with what each provider calls things."""
    path = "/chat/completions"

    def __init__(self, provider):
        self.who = provider

    def headers(self, key):
        head = {"Authorization": f"Bearer {key}"} if key else {}
        if self.who == "openrouter":
            head["X-OpenRouter-App-Visibility"] = "hidden"
        return head

    def body(self, model, messages, max_tokens, temperature, schema, stream, extras, cache):
        out = []
        for m in messages:
            parts = _parts(m["content"])
            if all(p[0] == "text" for p in parts):
                out.append({"role": m["role"], "content": "\n".join(p[1] for p in parts)})
                continue
            content = []
            for p in parts:
                if p[0] == "text":
                    content.append({"type": "text", "text": p[1]})
                else:
                    url = f"data:image/{p[1]};base64,{p[2]}"
                    content.append({"type": "image_url", "image_url": {"url": url, "detail": "high"} if self.who == "openai" else {"url": url}})
            out.append({"role": m["role"], "content": content})
        body = {"model": model.id, "messages": out}
        if self.who == "openai":
            body["max_completion_tokens"] = max_tokens      # and no temperature: its newer models refuse one
            body["store"] = False
        else:
            body["max_completion_tokens" if self.who == "groq" else "max_tokens"] = max_tokens
            body["temperature"] = temperature
        if schema is not None:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": closed(schema)}}
        if stream:
            body["stream"] = True
            if self.who in ("openai", "groq") or self.who == "own" and extras:
                body["stream_options"] = {"include_usage": True}
        if extras:
            body.update(model.body)
            if self.who in ("openai", "mistral"):
                body["prompt_cache_key"] = cache
        if self.who == "openrouter":
            # Only companies that store nothing and train on nothing, and that do what the request says.
            body["provider"] = {"data_collection": "deny", "zdr": True, "require_parameters": True}
        return body

    def answer(self, data):
        choice = data["choices"][0]
        said = choice["message"]
        if said.get("refusal"):
            return "", "refused", self.used(data.get("usage"))
        return self._text(said.get("content")), self._end(choice.get("finish_reason")), self.used(data.get("usage"))

    @staticmethod
    def _text(content) -> str:
        if isinstance(content, list):               # Mistral, when it thought: a list of thoughts and text
            return "".join(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") == "text")
        return str(content or "")

    @staticmethod
    def _end(reason):
        return {"length": "cut", "content_filter": "refused"}.get(reason, "")

    @staticmethod
    def used(u):
        if not isinstance(u, dict):
            return None
        cached, written = _n(u, "prompt_tokens_details", "cached_tokens"), _n(u, "prompt_tokens_details", "cache_write_tokens")
        cost = u.get("cost")
        return Used(max(_n(u, "prompt_tokens") - cached - written, 0), cached, written, _n(u, "completion_tokens"),
                    float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None)

    def event(self, name, data):
        """(piece, end, used, error) of an event of a stream."""
        if data.get("error"):
            return "", "", None, data["error"]
        choice = (data.get("choices") or [{}])[0] or {}
        if choice.get("error"):
            return "", "", None, choice["error"]
        delta = choice.get("delta") or {}
        end = "refused" if delta.get("refusal") else self._end(choice.get("finish_reason"))
        used = data.get("usage") or (data.get("x_groq") or {}).get("usage")
        return self._text(delta.get("content")), end, self.used(used), None


class _Anthropic:
    """The Messages API."""
    path = "/messages"
    VERSION = "2026-10-21"
    # refused in a schema, see "schema rules"
    NOT_IN_A_FORM = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "maxItems", "uniqueItems", "minItems")
    CACHE_FROM = 2000                               # characters of instructions; it keeps nothing below 512 tokens

    def headers(self, key):
        return {"x-api-key": key, "anthropic-version": self.VERSION}

    def body(self, model, messages, max_tokens, temperature, schema, stream, extras, cache):
        system = "\n\n".join(t for m in messages if m["role"] == "system" for k, t, *_ in _parts(m["content"]) if k == "text")
        out = []
        for m in messages:
            if m["role"] == "system":
                continue
            content = [{"type": "text", "text": p[1]} if p[0] == "text" else
                       {"type": "image", "source": {"type": "base64", "media_type": f"image/{p[1]}", "data": p[2]}}
                       for p in _parts(m["content"]) if p[0] != "text" or p[1].strip()]
            out.append({"role": m["role"], "content": content})
        body = {"model": model.id, "max_tokens": max_tokens, "messages": out}
        if system:
            part = {"type": "text", "text": system}
            if len(system) >= self.CACHE_FROM:
                part["cache_control"] = {"type": "ephemeral"}       # the rules are the same in every step of a task
            body["system"] = [part]
        if extras:
            body.update(json.loads(json.dumps(model.body)))
        if schema is not None:
            body.setdefault("output_config", {})["format"] = {"type": "json_schema", "schema": closed(schema, False, self.NOT_IN_A_FORM)}
        if stream:
            body["stream"] = True
        return body

    @staticmethod
    def _end(reason):
        return {"max_tokens": "cut", "model_context_window_exceeded": "cut", "refusal": "refused", "schema_enforcement_failed": "form"}.get(reason, "")

    def answer(self, data):
        text = "".join(b.get("text") or "" for b in data["content"] if b.get("type") == "text")
        return text, self._end(data.get("stop_reason")), self.used(data.get("usage"))

    @staticmethod
    def used(u):
        if not isinstance(u, dict):
            return None
        return Used(_n(u, "input_tokens"), _n(u, "cache_read_input_tokens"), _n(u, "cache_creation_input_tokens"), _n(u, "output_tokens"))

    def event(self, name, data):
        kind = data.get("type")
        if kind == "error":
            return "", "", None, data.get("error") or {}
        if kind == "message_start":
            return "", "", self.used((data.get("message") or {}).get("usage")), None
        if kind == "content_block_delta" and (data.get("delta") or {}).get("type") == "text_delta":
            return data["delta"].get("text") or "", "", None, None
        if kind == "message_delta":
            return "", self._end((data.get("delta") or {}).get("stop_reason")), self.used(data.get("usage")), None
        return "", "", None, None


class _Gemini:
    """Google's Interactions API."""
    path = "/interactions"

    def headers(self, key):
        return {"x-goog-api-key": key}

    def body(self, model, messages, max_tokens, temperature, schema, stream, extras, cache):
        system = "\n\n".join(t for m in messages if m["role"] == "system" for k, t, *_ in _parts(m["content"]) if k == "text")
        steps = []
        for m in messages:
            if m["role"] == "system":
                continue
            content = [{"type": "text", "text": p[1]} if p[0] == "text" else
                       {"type": "image", "data": p[2], "mime_type": f"image/{p[1]}", "resolution": "high"} for p in _parts(m["content"])]
            steps.append({"type": "model_output" if m["role"] == "assistant" else "user_input", "content": content})
        body = {"model": model.id, "input": steps, "store": False, "generation_config": {"max_output_tokens": max_tokens}}
        if system:
            body["system_instruction"] = system
        if extras:
            body["generation_config"].update(model.body)
        if schema is not None:
            body["response_format"] = {"type": "text", "mime_type": "application/json", "schema": closed(schema, False)}
        if stream:
            body["stream"] = True
        return body

    @staticmethod
    def _end(status):
        return {"incomplete": "cut", "failed": "failed"}.get(status, "")

    def answer(self, data):
        text = "".join(c.get("text") or "" for s in data["steps"] if s.get("type") == "model_output"
                       for c in s.get("content") or [] if c.get("type") == "text")
        return text, self._end(data.get("status")), self.used(data.get("usage"))

    @staticmethod
    def used(u):
        if not isinstance(u, dict):
            return None
        cached = _n(u, "total_cached_tokens")
        return Used(max(_n(u, "total_input_tokens") - cached, 0), cached, 0, _n(u, "total_output_tokens") + _n(u, "total_thought_tokens"))

    def event(self, name, data):
        kind = data.get("event_type") or name
        if kind == "error" or data.get("error"):
            return "", "", None, data.get("error") or {}
        if kind == "step.delta" and (data.get("delta") or {}).get("type") == "text":
            return data["delta"].get("text") or "", "", None, None
        if kind == "interaction.completed":
            whole = data.get("interaction") or {}
            return "", self._end(whole.get("status")), self.used(whole.get("usage")), None
        return "", "", None, None


def _language(provider):
    return {"openai": lambda: _OpenAI(provider.key), "anthropic": _Anthropic, "gemini": _Gemini}[provider.dialect]()


# ================================================================ what went wrong

NO_CREDIT = re.compile(r"credit|insufficient_quota|insufficient funds|billing|balance|spend[_ ]?limit|spending|usage_limit_exceeded|payment_required|"
                       r"quota_exceeded|prepay|failed_precondition", re.I)
WRONG_KEY = re.compile(r"api[_ -]?key (?:not valid|is invalid|not found)|(?:invalid|incorrect)[_ ](?:x-)?api[_ -]?key|invalid_api_key|authentication", re.I)
TOO_LONG = re.compile(r"context[_ ](?:length|window)|too[_ ](?:long|large)|maximum (?:number of |context |prompt )|exceeds? the (?:maximum|limit)|request_too_large", re.I)
NO_MODEL = re.compile(r"model[_ ]not[_ ]found|not_found|does not exist|no such model|unknown model|invalid model|not a valid model|no endpoints found", re.I)
THE_FORM = re.compile(r"schema|response_format|output_config\.format|json_schema|structured", re.I)


def _error_in(data) -> dict:
    """The error object of an answer, whatever language it is in."""
    e = data.get("error") if isinstance(data, dict) else None
    if isinstance(e, str):
        return {"message": e}
    if isinstance(e, dict):
        return e
    return {"message": str(data.get("message") or data.get("detail") or "")} if isinstance(data, dict) else {}


def _words_of(error) -> str:
    """Everything the error says, for looking something up in it. Never shown and never logged: it may quote the question."""
    return " ".join(str(error.get(k) or "") for k in ("type", "code", "status", "param", "message", "details", "metadata"))[:2000]


def _tag(error) -> str:
    """The error's own name, safe to log: "invalid_request_error/unknown_parameter/reasoning_effort"."""
    return "/".join(t for t in (str(error.get(k) or "") for k in ("type", "code", "param")) if re.fullmatch(r"[\w.\-\[\]]{1,60}", t))


def fault(status, error) -> str:
    """Which kind of failure it is; see CloudError."""
    words = _words_of(error)
    limit_source = str((error.get("metadata") or {}).get("limit_source") or "") if isinstance(error.get("metadata"), dict) else ""
    codes = " ".join(str(error.get(k) or "") for k in ("type", "code", "status")) + str(error.get("details") or "")
    if status == 402:
        return "busy" if limit_source == "openrouter_in_flight_budget" else "credit"
    if status == 401 or status in (400, 403) and WRONG_KEY.search(words):
        return "key"
    # "Too many requests" is often said with a hint to the plan and its billing: there the error's own name decides.
    if status in (400, 403) and NO_CREDIT.search(words) or status == 429 and NO_CREDIT.search(codes):
        return "credit"
    if status == 403:
        return "forbidden"
    if status == 413 or status in (400, 422) and TOO_LONG.search(words):
        return "long"
    if status == 404 or status in (400, 503) and NO_MODEL.search(words):
        return "model"
    if status == 429:
        return "busy"
    if status in (408, 504):
        return "slow"
    if status >= 500:
        return "down"
    return "form" if THE_FORM.search(words) else "request"


def sentence(kind, name, model="", status=0, wait=0) -> str:
    if kind == "busy" and wait >= 1:
        return tr("{name} takes no more questions from this key for the moment. Try again in {n} seconds.", name=name, n=int(wait + 0.99))
    return {
        "key": tr("{name} does not accept the key. Check it in the settings.", name=name),
        "credit": tr("The account at {name} has no credit left, or its own limit is reached.", name=name),
        "forbidden": tr("{name} does not allow this: with this key, for this model or from this country.", name=name),
        "model": tr("{name} does not have the model “{model}” for this key. Choose another one in the settings.", name=name, model=model),
        "long": tr("That is too much text for the model at {name}.", name=name),
        "busy": tr("{name} takes no more questions from this key for the moment. Try again in a minute.", name=name),
        "slow": tr("{name} took too long to answer.", name=name),
        "down": tr("{name} has a fault at the moment (error {code}). Try again later.", name=name, code=status),
        "offline": tr("{name} cannot be reached. Is this computer online?", name=name),
        "refused": tr("{name} did not want to answer this.", name=name),
        "answer": tr("{name} gave no usable answer.", name=name),
    }.get(kind) or tr("{name} could not use the question (error {code}).", name=name, code=status)


def _wait_said(headers) -> float:
    """The seconds a server asks for; -1: it does not say."""
    for name, unit in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        try:
            return max(float(headers.get(name)) / unit, 0.0)
        except (TypeError, ValueError):
            continue
    return -1.0


# ================================================================ pictures

def smaller(data: bytes, side: int) -> tuple:
    """(bytes, kind): the picture with its long side at most that many pixels, as JPEG. As it is when it fits, or cannot be read here."""
    kind = "png" if data[:4] == b"\x89PNG" else "jpeg"
    from PyQt6.QtCore import QBuffer, QIODevice, Qt
    from PyQt6.QtGui import QImage
    img = QImage.fromData(data)                     # no window and no application needed
    if img.isNull() or max(img.width(), img.height()) <= side and len(data) < 3_000_000:
        return data, kind
    if max(img.width(), img.height()) > side:
        img = img.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    img.convertToFormat(QImage.Format.Format_RGB888).save(buffer, "JPEG", 85)
    return bytes(buffer.data()), "jpeg"


# ================================================================ the model

FRONT = re.compile(r'^(?P<head>(?:Web page|Window|Dialog box) in front: )"(?P<title>[^\n]*)"(?:  (?P<url>\S+)| \((?P<program>[^()\n]*)\)$)?', re.M)
LOOKED = re.compile(r"^Window: (?P<title>[^\n]*?)(?:  (?P<url>[a-z][\w+.\-]*:\S+))?$", re.M)
BESIDE = re.compile(r'^(?P<head>In front of them: )"(?P<title>[^\n]*?)" \((?P<program>[^()\n]*)\)', re.M)
PRIVATE = "A private window is in front"        # pc_agent.screen_text, when may_see said no
OTHERS = re.compile(r"^(Other open windows: )([^\n]+)$", re.M)
READ_AT = re.compile(r"^\[\d+\] (?P<title>[^\n|]*) \| (?P<host>[\w.\-]+)(?= \|)", re.M)


class CloudModel(LocalModel):
    """The model at a provider. eyes: another one for messages with a picture."""
    cloud = True

    def __init__(self, choice, key="", cfg=None, ledger=None):
        super().__init__(choice.url, choice.model.id, key, "cloud", anywhere=True)
        self.choice, self.provider, self.cfg = choice, choice.provider, cfg or {}
        self.sees = choice.eyes is not None and (None if choice.provider.key == "own" else True)
        self.name = choice.provider.name or urlsplit(choice.url).hostname or ""
        self.cover = cloud_guard.Cover()
        self.ledger = ledger or cloud_guard.ledger
        self.spent = {"calls": 0, "in": 0, "cached": 0, "out": 0, "eur": 0.0}      # by this task
        self._language = _language(choice.provider)
        self._session.auth = lambda r: r            # else a .netrc could put another key in place of ours
        self._call = self._gone = 0                 # the number of the running call, and of the last one nobody waits for
        if not self.url.startswith("https://") and not is_own(self.url):
            raise NoModel(tr("The address of the cloud model has to begin with https://, else others can read along."))

    # ------------------------------------------------------------ what may be seen
    def may_see(self, url="", title="", program=""):
        """Raises CloudError with a sentence for a place whose words are not sent."""
        kind = cloud_guard.cloud_kind(url, title, program, self.cfg)
        if kind:
            core.log.info("cloud: not sent, kind of place: %s", kind)
            raise CloudError("private", cloud_guard.refusal(kind))
        return True

    def allows(self, url="", title="", program="") -> bool:
        return cloud_guard.cloud_allowed(url, title, program, self.cfg)

    def _last_look(self, text) -> str:
        """The places named in our own questions (pc_agent.screen_text and the
        like), looked at once more here, whoever asks. A title that only
        stands beside the matter is taken out, a page that is the matter ends it."""
        for m in FRONT.finditer(text):
            self.may_see(m["url"] or "", m["title"], m["program"] or "")
        for m in LOOKED.finditer(text):
            self.may_see(m["url"] or "", m["title"])
        for m in READ_AT.finditer(text):
            self.may_see(m["host"])
        text = BESIDE.sub(lambda m: m.group() if self.allows("", m["title"], m["program"]) else m["head"] + "a private window", text)

        def others(m):
            titles = [t for t in re.findall(r'"([^"]*)"', m[2]) if self.allows("", t)]
            return m[1] + ("; ".join(f'"{t}"' for t in titles) or "none")
        return OTHERS.sub(others, text)

    def _prepared(self, messages) -> tuple:
        """(messages, with a picture?) as they may go out."""
        out, pictures, size = [], False, 0
        for m in messages:
            content = []
            for p in _parts(m["content"]):
                if p[0] == "text":
                    text = self.cover.hide(self._last_look(p[1]))
                    size += len(text)
                    content.append({"type": "text", "text": text})
                elif self.choice.eyes is None:
                    raise CloudError("refused", tr("Pictures are not sent to the cloud model. You can allow it in the settings."))
                else:
                    data, kind = smaller(base64.b64decode(p[2]), self.choice.eyes.side)
                    pictures = True
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/{kind};base64," + base64.b64encode(data).decode("ascii")}})
            if len(content) == 1 and content[0]["type"] == "text":
                content = content[0]["text"]
            out.append({"role": m["role"], "content": content})
        if size > MOST_CHARS:
            raise CloudError("long", sentence("long", self.name))
        if pictures and any(p["type"] == "text" and PRIVATE in p["text"] for m in out if isinstance(m["content"], list) for p in m["content"]):
            raise CloudError("private", cloud_guard.refusal("private window"))      # its words were kept back: its picture as well
        return out, pictures

    # ------------------------------------------------------------ the money
    def over_limit(self) -> str:
        """"" or, when today's limit is reached, the sentence that says so."""
        if self.ledger.left(self.choice.limit) > 0:
            return ""
        return tr("Today's limit of {limit} for the cloud model is reached ({spent} used). You can raise it in the settings.",
                  limit=cloud_models.euros(self.choice.limit), spent=cloud_models.euros(self.ledger.today().get("eur", 0)))

    def allow_more(self):
        """The person said: go on for today. As much again as a day's limit."""
        self.ledger.allow_more(max(self.choice.limit, 0.10))

    def _check_limit(self):
        left, limit = self.ledger.left(self.choice.limit), self.choice.limit
        if left <= 0 and (not self.spent["calls"] or -left >= limit * (cloud_guard.OVER - 1)):
            raise CloudError("limit", self.over_limit())

    def _write_down(self, model, used):
        eur = (used.usd if used.usd is not None else model.usd(used.fresh, used.cached, used.written, used.out) * self.choice.factor) * cloud_models.EUR_PER_USD
        first = not self.spent["calls"]
        for k, n in (("calls", 1), ("in", used.total_in), ("cached", used.cached), ("out", used.out), ("eur", eur)):
            self.spent[k] += n
        self.ledger.add(self.provider.key, eur, used.total_in, used.out, first)

    # ------------------------------------------------------------ the call
    def hang_up(self):
        self._gone = self._call
        super().hang_up()

    def _headers(self):
        return self._language.headers(self.key)

    def alive(self, timeout=6.0) -> bool:
        """Does it take the key? Costs nothing."""
        try:
            return self._session.get(self.url + "/models", headers=self._headers(), timeout=timeout, allow_redirects=False).status_code == 200
        except requests.RequestException:
            return False

    def _still(self, mine):
        if self._stopped.is_set():
            raise Stopped()
        if self._gone >= mine:
            raise CloudError("slow", sentence("slow", self.name))

    def _send(self, model, messages, max_tokens, temperature, schema, stream, timeout, mine):
        """The provider's answer to the request, asked again where that makes sense. A CloudError otherwise."""
        connect, read = timeout if isinstance(timeout, (tuple, list)) else (min(timeout, 10), timeout)
        end = time.monotonic() + connect + read
        learnt = _refused.setdefault((self.url, model.id), set())
        cache = "brepper-" + hash_of(messages)
        tries = 0
        while True:
            self._still(mine)
            room = model.room if "extras" not in learnt else model.room * 2 + 1500      # it thinks then, and that counts
            body = self._language.body(model, messages, max_tokens + room, temperature, None if "form" in learnt else schema,
                                       stream, "extras" not in learnt, cache)
            kind, status, error, wait = "", 0, {}, -1.0
            try:
                r = self._session.post(self.url + self._language.path, json=body, headers=self._headers(), stream=stream,
                                       timeout=(connect, max(end - time.monotonic(), 1.0)), allow_redirects=False)
                status = r.status_code
                if status == 200:
                    return r
            except requests.exceptions.ReadTimeout:
                raise CloudError("slow", sentence("slow", self.name)) from None      # it may have answered, and that is paid for: not again
            except (requests.exceptions.ConnectionError, requests.exceptions.ChunkedEncodingError, OSError) as e:
                if isinstance(e, NoModel):
                    raise
                self._still(mine)
                core.log.info("cloud: %s cannot be reached: %s", self.provider.key, type(e).__name__)
                kind = "offline"
            except (requests.RequestException, ValueError) as e:
                core.log.info("cloud: the request to %s failed: %s", self.provider.key, type(e).__name__)
                raise CloudError("request", sentence("request", self.name)) from None
            if not kind:
                try:
                    error = _error_in(r.json())
                except ValueError:
                    pass
                finally:
                    r.close()
                kind, wait = fault(status, error), _wait_said(r.headers)
                core.log.info("cloud: %s answered with error %d %s, taken as %s", self.provider.key, status, _tag(error), kind)
                if kind in ("form", "request") and status in (400, 422) and self._leave_out(learnt, kind, error, schema, model):
                    continue                                        # asked again at once, without what it does not take
            tries += 1
            again = kind == "offline" and tries < 2 or status in AGAIN and kind in ("busy", "slow", "down") or kind == "busy" and wait >= 0
            if again and status and r.headers.get("x-should-retry", "").lower() == "false":
                again = False
            pause = wait if wait >= 0 else min(0.5 * 2 ** (tries - 1), 8.0) * random.uniform(0.75, 1.25)
            if not again or tries >= TRIES or pause > LONGEST_WAIT or time.monotonic() + pause > end:
                raise CloudError(kind, sentence(kind, self.name, model.id, status, wait))
            until = time.monotonic() + pause
            while time.monotonic() < until:
                self._stopped.wait(min(0.1, max(until - time.monotonic(), 0)))
                self._still(mine)

    @staticmethod
    def _leave_out(learnt, kind, error, schema, model) -> bool:
        """After a refused request: what to try without. The thinking switch when the error names it, else the strict form, else the switch."""
        about_thinking = re.search(r"reasoning|thinking|effort|cache_key|chat_template|stream_options|\bextra", _words_of(error), re.I)
        order = ["extras", "form"] if about_thinking else ["form", "extras"]
        for what in order:
            if what not in learnt and (what == "form" and schema is not None or what == "extras" and model.body):
                learnt.add(what)
                core.log.info("cloud: %s is asked without %s from now on", model.id, {"form": "a strict form", "extras": "the switch for thinking"}[what])
                return True
        return False

    def _ask(self, messages, max_tokens, temperature, timeout, schema=None) -> tuple:
        """(text, how it ended) of a whole answer, secrets still covered."""
        self._check_limit()
        self._call += 1
        mine = self._call
        ready, pictures = self._prepared(messages)
        model = self.choice.eyes if pictures else self.choice.model

        def work():
            r = self._send(model, ready, max_tokens, temperature, schema, False, timeout, mine)
            try:
                data = r.json()
                if isinstance(data, dict) and data.get("error") and "choices" not in data:      # OpenRouter: 200, and the fault inside
                    error = _error_in(data)
                    code = error.get("code") if isinstance(error.get("code"), int) else 502
                    kind = fault(code, error)
                    raise CloudError(kind, sentence(kind, self.name, model.id, code))
                text, end, used = self._language.answer(data)
            except (ValueError, LookupError, TypeError, AttributeError):
                raise CloudError("answer", sentence("answer", self.name)) from None
            self._write_down(model, used or self._guess(ready, text))
            yield text, end
        [(text, end)] = list(self._reading(work))
        if end in ("refused", "failed"):
            raise CloudError("refused", sentence("refused", self.name))
        return without_thinking(text), end

    @staticmethod
    def _guess(messages, text) -> Used:
        """The tokens when the provider did not say, or the answer was broken off: rather too many than too few."""
        chars = sum(len(p[1]) if p[0] == "text" else 6000 for m in messages for p in _parts(m["content"]))
        return Used(fresh=chars // 3 + 20, out=len(text) // 3 + 1)

    def chat(self, messages, max_tokens=800, temperature=0.0, timeout=TIMEOUT, schema=None) -> str:
        return self.cover.show(self._ask(messages, max_tokens, temperature, timeout, schema)[0])

    def json(self, messages, schema, max_tokens=800, timeout=TIMEOUT, tries=2) -> dict:
        text = ""
        for n in range(tries):
            ask = [dict(m) for m in messages]
            if n or "form" in _refused.get((self.url, self._model_for(messages).id), ()):
                note = "\n\nAnswer with one JSON object only, in exactly this form, no other words:\n" + form_in_words(schema)
                last = ask[-1]["content"]
                ask[-1]["content"] = last + note if isinstance(last, str) else [*last, {"type": "text", "text": note.strip()}]
            text, end = self._ask(ask, max_tokens * (3 if n else 1), 0.3 if n else 0.0, timeout, schema)
            value = json_in(text)
            if isinstance(value, dict):
                value = without_nulls(value, schema)
                if fits(value, schema) or n == tries - 1 and all(k in value for k in schema.get("required") or []):
                    return self.cover.show_in(value)
        raise ValueError(f"no usable JSON from the model ({len(text)} characters)")

    def _model_for(self, messages):
        seen = self.choice.eyes is not None and any(p[0] == "image" for m in messages for p in _parts(m["content"]))
        return self.choice.eyes if seen else self.choice.model

    def stream(self, messages, max_tokens=1200, temperature=0.2, timeout=TIMEOUT) -> Iterator[str]:
        """The answer in pieces. The limit and the last look come before the first of them."""
        yield from self.cover.pieces(self._pieces(messages, max_tokens, temperature, timeout))

    def _pieces(self, messages, max_tokens, temperature, timeout):
        import bot
        self._check_limit()
        self._call += 1
        mine = self._call
        ready, pictures = self._prepared(messages)
        model = self.choice.eyes if pictures else self.choice.model
        thinking = bot.ThinkingFilter()
        said, count, ended = [], Used(), []

        def work():
            with self._send(model, ready, max_tokens, temperature, None, True, timeout, mine) as r:
                r.encoding = "utf-8"
                name = ""
                for line in r.iter_lines(decode_unicode=True):
                    if not line:
                        name = ""
                    elif line.startswith("event:"):
                        name = line[6:].strip()
                    elif line.startswith("data:"):
                        if line[5:].strip() == "[DONE]":
                            return
                        yield name, line[5:]
        got = False
        try:
            for name, payload in self._reading(work):
                try:
                    data = json.loads(payload)
                    piece, end, used, error = self._language.event(name, data)
                except (ValueError, LookupError, TypeError, AttributeError):
                    continue
                if used:
                    got = True
                    # Anthropic says what the question had at the beginning, and again with the length of the answer at the end.
                    count = Used(max(count.fresh, used.fresh), max(count.cached, used.cached), max(count.written, used.written),
                                 max(count.out, used.out), used.usd if used.usd is not None else count.usd)
                if error is not None:
                    code = error.get("code") if isinstance(error.get("code"), int) else {"rate_limit_error": 429}.get(error.get("type"), 503)
                    core.log.info("cloud: %s broke off: %s", self.provider.key, _tag(error))
                    kind = fault(code, error)
                    raise CloudError(kind, sentence(kind, self.name, model.id, code))
                if end:
                    ended.append(end)
                piece = thinking.feed(piece)
                if piece:
                    said.append(piece)
                    yield piece
            if thinking.held and not thinking.inside:
                yield thinking.held
            if not said and "refused" in ended or "failed" in ended:
                raise CloudError("refused", sentence("refused", self.name))
        except requests.RequestException as e:
            core.log.info("cloud: the answer of %s broke off: %s", self.provider.key, type(e).__name__)
            raise CloudError("offline", tr("The connection to {name} broke off.", name=self.name)) from None
        finally:
            if got and (count.out or not said):
                self._write_down(model, count)
            elif said or got:                       # broken off: what was read and written until then is paid for all the same
                guess = self._guess(ready, "".join(said))
                self._write_down(model, Used(count.fresh or guess.fresh, count.cached, count.written, guess.out))


def hash_of(messages) -> str:
    """The same for questions with the same instructions: providers find what they kept by it. Not the words themselves."""
    import hashlib
    first = next((p[1] for m in messages if m["role"] == "system" for p in _parts(m["content"]) if p[0] == "text"), "")
    return hashlib.sha256(first.encode("utf-8")).hexdigest()[:12]


def for_config(cfg, ledger=None) -> CloudModel:
    """The cloud model the settings name. Raises NoModel with a sentence when
    something is missing: the key, or the person's yes."""
    try:
        choice = cloud_models.chosen(cfg)
    except ValueError as e:
        raise NoModel(str(e)) from None
    p = choice.provider
    keys = cfg.get("cloud_keys")
    kept = keys.get(p.key) if isinstance(keys, dict) else ""
    key = cloud_guard.reveal(kept or "")
    if kept and not key:
        raise NoModel(tr("The key for {name} was stored by another Windows account. Enter it again in the settings.",
                         name=cloud_models.provider_name(p)))
    if not key and p.key != "own":
        raise NoModel(tr("The key for {name} is missing. Enter it in the settings.", name=p.name))
    if not cloud_models.agreed(cfg, p):
        raise NoModel(tr("You have not yet agreed that your questions go to {name}. Brepper asks you in the settings.",
                         name=cloud_models.provider_name(p)))
    return CloudModel(choice, key, cfg, ledger)
