"""The language model behind Recall and "Do it on this PC" (recall_agent.py,
pc_agent.py): any OpenAI-compatible server the person already runs.

Which one (for_config): the address set for them under Settings
("assist_url"); without one, what is set up already, in this order: the
planner of "Do it", the server for written text, the bot service when it is a
plain model and not an agent of its own (Hermes answers with its tools, which
is not what is asked here), and last Brepper's own written-text model
(polish.py), which is small but always there once downloaded.

What Recall read and what is on the screen are private. They go to a model on
this computer or in the person's own network (is_own); a server elsewhere is
refused unless "assist_allow_remote" says otherwise. A name alone proves
nothing (a provider may answer for every name, a server may send on to another
one), so each connection is looked at again when it stands (_at_home), before
a word goes over it. A proxy set for the internet is not used for them.

A model of a cloud provider is another matter (cloud_client.py): only when the
person chose the cloud, then only that one, and never instead of a local model
that does not answer.

No Qt. Every call may take seconds: call it off the GUI thread.
"""
import base64
import ipaddress
import json
import os
import queue
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

import cloud_models
import core
from i18n import tr

TIMEOUT = (5, 90)
AGENTS = re.compile(r"hermes|agent", re.I)      # a bot service with tools of its own, by its model's name
# Loopback, the private ranges, addresses a network gives itself, Tailscale's. Not ipaddress.is_private: that
# also says yes to ranges that lead to somebody else (2002::/16).
OWN = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10",
    "::1/128", "fc00::/7", "fe80::/10")]


class NoModel(RuntimeError):
    """No model is set up, or the one set up may not see this. str() is a
    sentence for the person."""


class Stopped(RuntimeError):
    """cancel() ended the call."""


def _ip(text):
    """The address, an IPv4 one also when it is written as IPv6 (::ffff:8.8.8.8). ValueError: it is a name."""
    ip = ipaddress.ip_address(text)
    return getattr(ip, "ipv4_mapped", None) or ip


def _own_address(ip) -> bool:
    return ip.is_unspecified or any(ip in net for net in OWN if net.version == ip.version)


def _at_home(sock) -> bool:
    """Does this connection end in the person's own network? By its two
    addresses: at home a computer may well have a public IPv6 address, but one
    that begins like ours (the same /64 is the same network)."""
    try:
        there, here = (_ip(name[0].split("%")[0]) for name in (sock.getpeername(), sock.getsockname()))
    except (OSError, ValueError):
        return False
    return _own_address(there) or there == here or (there.version == here.version == 6 and int(there) >> 64 == int(here) >> 64)


def is_own(url: str) -> bool:
    """Is this server on this computer or in the person's own network, by its
    address (loopback, a private address, a name without dots, .local, .lan,
    .home.arpa, Tailscale's .ts.net or its addresses)? What a name leads to
    shows when it is connected (_at_home)."""
    host = (urlsplit(url if "//" in url else "//" + url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    try:
        return _own_address(_ip(host))
    except ValueError:
        if re.fullmatch(r"\d+|0x[0-9a-f]+", host):
            return False                # an address written as one number: 134744072 is 8.8.8.8
        return "." not in host or host.endswith((".localhost", ".local", ".lan", ".home.arpa", ".ts.net"))


def choices(cfg) -> list:
    """The servers that could be asked, best first: (where it comes from,
    address, model, key). Brepper's own written-text model is not in it."""
    out = []

    def add(source, url, model, key):
        url = (url or "").strip().rstrip("/")
        if url and all(url != u for _, u, _, _ in out):
            out.append((source, url, (model or "").strip(), (key or "").strip()))
    if cloud_models.where(cfg) != "here":       # "on this computer" was chosen: an address entered before stays unused
        add("assist", cfg.get("assist_url"), cfg.get("assist_model"), cfg.get("assist_key"))
    if out:
        return out                      # set for this: nothing else is tried behind the person's back
    add("do", cfg.get("do_planner_url"), cfg.get("do_planner_model"), cfg.get("do_planner_key"))
    if cfg.get("polish_enabled") and cfg.get("polish_backend") == "external":
        add("polish", cfg.get("polish_external_url"), cfg.get("polish_external_model"), cfg.get("polish_external_key"))
    if not AGENTS.search(cfg.get("bot_model") or "") and ":8642" not in (cfg.get("bot_url") or ""):
        add("bot", cfg.get("bot_url"), cfg.get("bot_model"), cfg.get("bot_key"))
    return out


def for_config(cfg, probe=True) -> "LocalModel":
    """The model to ask, ready to use. Raises NoModel with a sentence for the
    person. probe: ask each server for its models first, so one that is not
    running is passed over (False: the first one, unasked)."""
    if cloud_models.where(cfg) == "cloud":
        import cloud_client
        return cloud_client.for_config(cfg)     # chosen on purpose: no other is tried, before it or after it
    refused, asked = "", []
    for source, url, model, key in choices(cfg):
        if not is_own(url) and not cfg.get("assist_allow_remote"):
            refused = refused or urlsplit(url).hostname or url
            continue
        asked.append(LocalModel(url, model, key, source, anywhere=bool(cfg.get("assist_allow_remote"))))
    if asked and not probe:
        return asked[0]
    # All at once: the first of them that runs is the one, and none that is
    # off holds up the others.
    with ThreadPoolExecutor(max_workers=max(len(asked), 1), thread_name_prefix="local-model") as pool:
        for m, runs in zip(asked, pool.map(LocalModel.alive, asked)):
            if runs:
                return m
            core.log.info("assist: no answer from the model at %s (%s)", urlsplit(m.url).hostname, m.source)
            if m.elsewhere:
                refused = refused or urlsplit(m.url).hostname
    own = _own_polish(cfg)
    if own is not None:
        return own
    if refused:
        raise _not_yours(refused)
    raise NoModel(tr("No local model answers. Enter one under Settings (Ollama, LM Studio, llama-server …), or let "
                     "Brepper download one under \"Written text\"."))


def _not_yours(host) -> NoModel:
    return NoModel(tr("The model at {host} is not in your own network. Recall and Do it only use a "
                      "local model, unless you allow it in the settings.", host=host))


def _own_polish(cfg):
    """Brepper's own written-text model, when it is downloaded and on."""
    if not cfg.get("polish_enabled") or cfg.get("polish_backend") == "external":
        return None
    try:
        import polish
        if not polish.installed(cfg):
            return None
        server = polish.get_server(cfg)
        server.wait_ready(60)
        return LocalModel(f"http://127.0.0.1:{server.port}/v1", "", "", "builtin")
    except Exception as e:  # noqa: BLE001 — it is the last choice: without it there is none
        core.log.info("assist: Brepper's own model is not ready: %s", e)
        return None


def _listens(url) -> bool:
    """Is there a server at all? Windows takes two seconds to say that
    nothing listens on a port of this computer; one that runs answers at once."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    here = host in ("localhost", "127.0.0.1", "::1")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        socket.create_connection((host, port), timeout=0.4 if here else 2.0).close()
        return True
    except (OSError, ValueError):
        return False


def image_part(data: bytes, kind="jpeg") -> dict:
    """A picture (JPEG or PNG bytes) as a part of a user message."""
    return {"type": "image_url",
            "image_url": {"url": f"data:image/{kind};base64," + base64.b64encode(data).decode("ascii")}}


def without_thinking(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    return re.sub(r"^.*?</think>", "", text, flags=re.S).strip()      # the opening tag is often in the prompt


def json_in(text: str):
    """The JSON object in an answer, also inside a ``` block or between
    words; None without one."""
    text = without_thinking(text)
    for m in re.finditer(r"[{\[]", text):
        for part in (lambda: text[m.start():], lambda: _quotes_kept(text[m.start():])):
            try:
                value, _ = json.JSONDecoder().raw_decode(part())
            except ValueError:
                continue
            if isinstance(value, (dict, list)):
                return value
    return None


def _quotes_kept(text: str) -> str:
    """A model that quotes („so" is how it writes German) ends its JSON string
    in the middle of it: a quote mark inside a string that nothing of JSON
    comes after is one of its letters."""
    out, inside, i = [], False, 0
    while i < len(text):
        c = text[i]
        if c == "\\" and inside:
            out.append(text[i:i + 2])
            i += 2
            continue
        if c == '"':
            if inside and not re.match(r"\s*(?:[,:}\]]|$)", text[i + 1:]):
                c = '\\"'
            else:
                inside = not inside
        out.append(c)
        i += 1
    return "".join(out)


# Some servers force an answer into a form at a crawl: Yasakani takes 0.1 s for every token then, 0.005 s without, which
# made two seconds out of every step. Where that is so the form is asked for in words and checked here; a strict
# answer is still asked for when that fails. Known per server, for as long as Brepper runs.
SLOW_FORM_S = 0.04              # for each token of a strict answer, the least that counts as a crawl
_slow_form = {}                 # server -> True, or how often a strict answer came quickly


def fits(value, schema) -> bool:
    """Does value have the form of schema? The parts of JSON Schema that our
    forms use: type, enum, properties, required, items, anyOf."""
    if "anyOf" in schema:
        return any(fits(value, s) for s in schema["anyOf"])
    if "enum" in schema and value not in schema["enum"]:
        return False
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds] if kinds else []
    is_a = {"object": lambda: isinstance(value, dict), "array": lambda: isinstance(value, list),
            "string": lambda: isinstance(value, str), "boolean": lambda: isinstance(value, bool),
            "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
            "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool), "null": lambda: value is None}
    if kinds and not any(is_a[k]() for k in kinds if k in is_a):
        return False
    if isinstance(value, dict):
        known = schema.get("properties") or {}
        return (all(k in value for k in schema.get("required") or [])
                and all(fits(v, known[k]) for k, v in value.items() if k in known)
                and (schema.get("additionalProperties") is not False or all(k in known for k in value)))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return all(fits(v, schema["items"]) for v in value)
    return True


def form_in_words(schema) -> str:
    """{"kind": "do" | "look", "number": integer}: shorter than the schema and clearer to a model."""
    if "anyOf" in schema:
        return " | ".join(form_in_words(s) for s in schema["anyOf"])
    if "enum" in schema:
        return " | ".join(json.dumps(v, ensure_ascii=False) for v in schema["enum"])
    kind = schema.get("type")
    if kind == "object":
        return "{" + ", ".join(f"{json.dumps(k)}: {form_in_words(v)}" for k, v in (schema.get("properties") or {}).items()) + "}"
    if kind == "array":
        return "[" + form_in_words(schema.get("items") or {}) + ", …]"
    return " | ".join(kind) if isinstance(kind, list) else str(kind or "anything")


class _Adapter(HTTPAdapter):
    """Tells its LocalModel the socket of the running request, so it can hang
    up (LocalModel.hang_up): the server then stops writing an answer nobody
    waits for. Closing the response would wait for the thread that reads it."""

    def __init__(self, owner):
        self.owner = owner
        super().__init__(max_retries=0)

    def get_connection_with_tls_context(self, *args, **kwargs):
        pool = super().get_connection_with_tls_context(*args, **kwargs)
        kind, owner = pool.ConnectionCls, self.owner
        if not getattr(kind, "tells_socket", False):
            class Connection(kind):
                tells_socket = True

                def connect(self):
                    super().connect()
                    if not owner.anywhere and not _at_home(self.sock):
                        owner.elsewhere = True
                        self.close()
                        raise _not_yours(self.host)         # nothing of the question has been sent yet
                    owner._uses(self.sock)

                def request(self, *a, **kw):
                    if self.sock is not None:
                        owner._uses(self.sock)          # kept open from the call before
                    return super().request(*a, **kw)
            pool.ConnectionCls = Connection
        return pool


class LocalModel:
    """One server and model. Not for several calls at the same time.
    anywhere: the person allowed a server outside their own network; without
    it a call to one raises NoModel."""
    cloud = False                            # True: cloud_client.CloudModel, a provider's model with the person's own key

    def __init__(self, url, model="", key="", source="assist", anywhere=False):
        self.url = url.strip().rstrip("/")
        self.model, self.key, self.source = model.strip(), key.strip(), source
        self.anywhere = anywhere
        self.elsewhere = False               # True once a connection was refused because it left the own network
        self.sees = None                     # does it read pictures? None: not known yet
        self._schema = True                  # False once it refused response_format
        self._thinking_field = True          # False once it refused chat_template_kwargs
        self._socket = None                  # of the running call; None between two
        self._here = threading.local()       # .used: the connections of the call this thread reads
        self._call = self._gone = 0          # (CloudModel counts its calls)
        self._stopped = threading.Event()
        self._session = requests.Session()   # keeps the connection open: no new handshake for every call
        if is_own(self.url) or not anywhere:
            # HTTP_PROXY and the proxy of Windows are for the internet: they would read all of it
            self._session.trust_env = False
            self._session.verify = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE") or True
        for kind in ("http://", "https://"):
            self._session.mount(kind, _Adapter(self))

    # ------------------------------------------------------------------ what a cloud model does otherwise (cloud_client.py)
    def may_see(self, url="", title="", program=""):
        """Raises RuntimeError with a sentence when words from this place must
        not go to the model. At home everything may."""
        return True

    def allows(self, url="", title="", program="") -> bool:
        return True

    def over_limit(self) -> str:
        """The sentence that says the day's money is used up; "" else."""
        return ""

    # ------------------------------------------------------------------ the server
    def _headers(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def alive(self, timeout=2.5) -> bool:
        """Does it list its models? Takes the first one when none is set."""
        if not _listens(self.url):
            return False
        try:
            r = self._session.get(self.url + "/models", headers=self._headers(), timeout=timeout)
            r.raise_for_status()
            names = [str(m.get("id")) for m in r.json().get("data") or [] if isinstance(m, dict) and m.get("id")]
        except Exception as e:  # noqa: BLE001 — whatever it is, this server cannot be asked
            core.log.debug("assist: %s: %s", urlsplit(self.url).hostname, type(e).__name__)
            return False
        if names and (not self.model or (self.source != "assist" and self.model not in names)):
            self.model = names[0]
        return True

    def cancel(self):
        """Ends the running call from another thread; every later one raises Stopped."""
        self._stopped.set()
        self.hang_up()

    def hang_up(self):
        """Ends the running call only: nobody waits for its answer any more."""
        self._end(self._socket)

    @staticmethod
    def _end(sock):
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (OSError, ValueError):
                pass                              # closed already

    def _uses(self, sock):
        """The connection a call goes over, told by the connection itself (_Adapter)."""
        self._socket = sock
        used = getattr(self._here, "used", None)
        if used is not None:
            used.append(sock)

    def _post(self, body, timeout, stream):
        """POST, and again without what this server refuses (a strict answer
        format, the switch that turns thinking off)."""
        for _ in range(4):
            if self._stopped.is_set():
                raise Stopped()
            sent = dict(body)
            if self.model:
                sent["model"] = self.model
            if not self._schema:
                sent.pop("response_format", None)
            if self._thinking_field:
                sent["chat_template_kwargs"] = {"enable_thinking": False}
            r = self._session.post(self.url + "/chat/completions", json=sent, headers=self._headers(),
                                   timeout=timeout, stream=stream)
            if r.status_code not in (400, 404, 422, 500, 501):
                break
            said = r.text[:400].lower()
            if self._thinking_field and ("chat_template" in said or "extra" in said or "unknown" in said):
                self._thinking_field = False
            elif "response_format" in sent and self._schema:
                self._schema = False
            elif self._thinking_field:
                self._thinking_field = False
            else:
                break
        if self._stopped.is_set():
            raise Stopped()
        if r.status_code >= 400:
            said, asked = r.text[:200], json.dumps(body["messages"], ensure_ascii=False)
            if any(said[i:i + 24] in asked for i in range(0, max(1, len(said) - 24), 4)):
                # Some servers quote the question back, and with it a page; the error is shown and logged.
                raise RuntimeError(tr("The model answered with error {code}.", code=r.status_code))
            raise RuntimeError(tr("The model answered with error {code}: {detail}", code=r.status_code, detail=said))
        return r

    def _reading(self, work) -> Iterator:
        """What work() yields, read in a thread of its own: a cancel() reaches
        the caller at once, also while the server is silent (on Windows a
        socket that is shut down does not wake the thread that reads it)."""
        got, used, call = queue.SimpleQueue(), [], self._call

        def run():
            self._here.used = used
            try:
                for x in work():
                    got.put(("item", x))
                got.put(("end", None))
            except BaseException as e:  # noqa: BLE001 — raised again in the caller's thread
                got.put(("error", e))
        threading.Thread(target=run, name="local-model", daemon=True).start()
        done = False
        try:
            while True:
                if self._stopped.is_set():
                    raise Stopped()
                try:
                    kind, value = got.get(timeout=0.1)
                except queue.Empty:
                    continue
                if kind == "item":
                    yield value
                    continue
                done = True
                if kind == "end":
                    return
                raise (Stopped() if self._stopped.is_set() else value)
        finally:
            # Only its own connection: Python may close an answer that was given up long after, while the next question runs.
            if not done:
                self._gone = max(self._gone, call)
                self._end(used[-1] if used else None)
            if used and self._socket is used[-1]:
                self._socket = None

    # ------------------------------------------------------------------ asking
    def chat(self, messages, max_tokens=800, temperature=0.0, timeout=TIMEOUT, schema=None) -> str:
        """The whole answer as text."""
        body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "answer", "strict": True, "schema": schema}}
        def work():
            began = time.monotonic()
            r = self._post(body, timeout, stream=False)
            try:
                answer = r.json()
                if schema is not None and self._schema:
                    self._time_form(answer, time.monotonic() - began)
                yield str(answer["choices"][0]["message"].get("content") or "")
            except (ValueError, LookupError, TypeError, AttributeError):       # another program listens there
                raise RuntimeError(tr("The local model gave no usable answer.")) from None
        return without_thinking("".join(self._reading(work)))

    def _time_form(self, answer, took):
        """Is a strict answer slow here? Learnt from the answers themselves:
        the time for each token, the reading of the question left out by
        taking only what is far beyond any reading."""
        used = answer.get("usage") if isinstance(answer, dict) else None
        tokens = used.get("completion_tokens") if isinstance(used, dict) else None
        if not isinstance(tokens, int) or tokens < 5 or _slow_form.get(self.url) is True or not is_own(self.url):
            return                  # a server elsewhere: the call that measures its pace would cost money
        reading = int(used.get("prompt_tokens") or 0) / 4000          # s; slower readers are slow at everything
        if took - reading > tokens * SLOW_FORM_S and _slow_form.get(self.url, 0) < 3:
            free = self._pace()
            if free is not None and took - reading > 4 * free * tokens:
                core.log.info("assist: strict answers are slow on this server, asking in words from now on")
                _slow_form[self.url] = True
                return
        _slow_form[self.url] = _slow_form.get(self.url, 0) + 1

    def _pace(self):
        """Seconds for a token without a form; None when it cannot be told."""
        began = time.monotonic()
        try:
            r = self._post({"messages": [{"role": "user", "content": "Count from 1 to 12, only the numbers."}],
                            "max_tokens": 40, "temperature": 0.0}, 20, stream=False).json()
            return (time.monotonic() - began) / max(1, int(r["usage"]["completion_tokens"]))
        except (RuntimeError, requests.RequestException, ValueError, LookupError, TypeError):
            return None

    def _in_words(self, messages, schema, max_tokens, timeout):
        """The form asked for in words; None when the answer does not have it,
        the second time neither (that costs less than a forced one)."""
        ask = [dict(m) for m in messages]
        note = "\n\nAnswer with one JSON object only, in exactly this form, no other words:\n" + form_in_words(schema)
        if isinstance(ask[-1].get("content"), str):
            ask[-1]["content"] += note
        else:
            ask[-1]["content"] = list(ask[-1]["content"]) + [{"type": "text", "text": note.strip()}]
        for again in (True, False):
            said = self.chat(ask, max_tokens=max_tokens, timeout=timeout)
            value = json_in(said)
            if isinstance(value, dict) and fits(value, schema):
                return value
            if again:
                ask += [{"role": "assistant", "content": said[:4000]},
                        {"role": "user", "content": "That does not have the form asked for: every key, and only those. Once more, the whole object:\n"
                                                    + form_in_words(schema)}]
        return None

    def json(self, messages, schema, max_tokens=800, timeout=TIMEOUT, tries=2) -> dict:
        """An answer as a JSON object in the form of schema (strict where the
        server can, else asked for in words and read out of the text). Keys
        the schema requires are there; anything else raises ValueError."""
        messages = [dict(m) for m in messages]
        if _slow_form.get(self.url) is True and self._schema:
            value = self._in_words(messages, schema, max_tokens, timeout)
            if value is not None:
                return value
        last = ""
        for n in range(tries):
            ask = messages
            if not self._schema or n:
                ask = messages + [{"role": "user", "content":
                                   "Answer with one JSON object only, in this form, no other words:\n"
                                   + json.dumps(schema, ensure_ascii=False)}]
            last = self.chat(ask, max_tokens=max_tokens, temperature=0.0 if not n else 0.3, timeout=timeout,
                             schema=schema)
            value = json_in(last)
            if isinstance(value, dict) and all(k in value for k in schema.get("required") or []):
                return value
        # Without its words: callers log this, and it may have quoted a page or what was typed.
        raise ValueError(f"no usable JSON from the model ({len(last)} characters)")

    def stream(self, messages, max_tokens=1200, temperature=0.2, timeout=TIMEOUT) -> Iterator[str]:
        """The answer in pieces, without what the model thinks."""
        import bot
        body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "stream": True}
        thinking = bot.ThinkingFilter()

        def work():
            with self._post(body, timeout, stream=True) as r:
                r.encoding = "utf-8"
                for line in r.iter_lines(decode_unicode=True):
                    if line and line.startswith("data:"):
                        if line[5:].strip() == "[DONE]":
                            return
                        yield line[5:]
        for payload in self._reading(work):
            try:
                delta = json.loads(payload)["choices"][0].get("delta") or {}
            except (ValueError, LookupError, TypeError):
                continue
            piece = thinking.feed(delta.get("content") or "")
            if piece:
                yield piece
        if thinking.held and not thinking.inside:
            yield thinking.held                   # "<" at the very end was no tag
