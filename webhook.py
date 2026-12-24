"""A webhook entry of the circle: the words go to an address of the user's
own (Home Assistant, n8n, Node-RED …) as JSON, with the window they were
said in. What comes back is the answer: plain text, or the text in one of a
few usual JSON fields. Nothing at all is fine too: Home Assistant's webhooks
always answer with nothing.

The address of a webhook is its secret (Home Assistant's webhook id, n8n's
path), so the log and the messages name only its host.

No Qt: send() blocks, so it runs in a worker thread.
"""
import json
from datetime import datetime
from urllib.parse import urlsplit

import requests

from i18n import tr

TIMEOUT = (5, 120)       # connect, read: an n8n flow with a language model in it takes its time
# Where the text of a JSON answer is looked for, in this order ("output": n8n's
# AI agent node; "message": a short status, as n8n's "Respond immediately").
TEXT_KEYS = ("text", "answer", "output", "reply", "response", "message", "result")
MAX_REPLY = 20000


def valid_url(url) -> bool:
    try:
        parts = urlsplit((url or "").strip())
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def host_of(url) -> str:
    """The host (and port) of the address, for the log and messages."""
    try:
        return urlsplit((url or "").strip()).netloc or "?"
    except ValueError:
        return "?"


def payload(words, entry="", instructions="", info=None, session="", follow_up=False) -> dict:
    """What a webhook gets. Always the same fields, empty when unknown, so a
    flow can rely on them. info: the window the hotkey was pressed in
    (wm.WMInfo), None when the window is not to be sent."""
    return {
        "text": words or "",
        "entry": entry or "",
        "instructions": (instructions or "").strip(),
        "app": getattr(info, "app_name", "") or "",
        "title": getattr(info, "window_title", "") or "",
        "url": getattr(info, "url", "") or "",
        "selection": getattr(info, "selection", "") or "",
        "session_id": session or "",
        "follow_up": bool(follow_up),
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "brepper",
    }


def text_of(data) -> str:
    """The answer in a JSON reply: a string, the first usual text field of
    an object, the texts of a list (n8n's "all entries") one per line, else
    the JSON itself."""
    if data is None:
        return ""
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, (int, float, bool)):
        return json.dumps(data)
    if isinstance(data, list):
        return "\n".join(t for t in (text_of(x) for x in data) if t)
    if isinstance(data, dict):
        for key in TEXT_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        if len(data) == 1 and isinstance(next(iter(data.values())), (dict, list)):
            return text_of(next(iter(data.values())))
        if not data:
            return ""
    return json.dumps(data, ensure_ascii=False, indent=2)


def reply_text(response) -> str:
    """The text of a webhook's reply; "" for an empty one or a web page."""
    body = (response.text or "").strip()
    if not body:
        return ""
    kind = (response.headers.get("Content-Type") or "").lower()
    if "json" in kind or body[:1] in "[{\"":
        try:
            return text_of(json.loads(body))[:MAX_REPLY]
        except ValueError:
            pass
    if "html" in kind or body[:1] == "<":
        return ""          # a page (a login, a proxy's): no answer to show or type
    return body[:MAX_REPLY]


def send(url, body, timeout=TIMEOUT, http=None) -> str:
    """POST body as JSON to url; the reply's text. Raises RuntimeError with a
    sentence for the user when the address is wrong, not reachable or says
    no (HTTP 400 and up)."""
    url = (url or "").strip()
    if not valid_url(url):
        raise RuntimeError(tr("the webhook address must start with http:// or https://"))
    host = host_of(url)
    try:
        r = (http or requests).post(url, json=body, timeout=timeout, headers={"User-Agent": "Brepper"})
    except requests.ConnectTimeout:
        # Nothing took the connection: a machine that is off, or (Windows) a
        # closed port, which Windows retries for about 2 s before giving up.
        raise RuntimeError(tr("{host} cannot be reached", host=host)) from None
    except requests.Timeout:
        raise RuntimeError(tr("{host} did not answer in time", host=host)) from None
    except requests.RequestException:
        raise RuntimeError(tr("{host} cannot be reached", host=host)) from None
    if r.status_code >= 400:
        detail = reply_text(r)[:200]
        raise RuntimeError(f"{host}: HTTP {r.status_code}" + (f" ({detail})" if detail else ""))
    return reply_text(r)


def last_question(messages) -> str:
    """The text of the newest user message (its text parts, when it carries pictures)."""
    for m in reversed(messages or []):
        if m.get("role") != "user":
            continue
        content = m.get("content")
        if isinstance(content, list):
            return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
        return content or ""
    return ""


class WebhookClient:
    """One turn of the answer window: the newest question goes to the
    webhook, its reply is the answer. Follow-ups carry the same session_id,
    so a flow with a memory (n8n's AI agent) can keep the conversation."""

    def __init__(self, url, entry="", instructions="", info=None, session=""):
        self.url = url
        self.entry = entry
        self.instructions = instructions
        self.info = info
        self.session = session
        self.response_id = ""
        self._http = requests.Session()

    def stream(self, messages, timeout=TIMEOUT, previous=""):
        asked = sum(1 for m in messages or [] if m.get("role") == "user")
        body = payload(last_question(messages), self.entry, self.instructions, self.info, self.session,
                       follow_up=asked > 1)
        text = send(self.url, body, timeout, self._http)
        yield text or tr("Sent to {host}. It sent no text back.", host=host_of(self.url))

    def cancel(self):
        """The answer window closed while waiting: the connection goes."""
        try:
            self._http.close()
        except Exception:  # noqa: BLE001 — closing is best effort
            pass
