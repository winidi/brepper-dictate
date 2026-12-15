"""Webhooks to put on the circle, read from what the user pastes or drops:
addresses (one a line, a name in front if they like), an n8n workflow or
nodes copied from it, a Node-RED flow, Home Assistant automations, or any
JSON with addresses in it. Each webhook found becomes a suggested entry;
the text model (suggest) names the ones that came without a clear name.

A file names a webhook by its path only (n8n, Node-RED, Home Assistant's
webhook id): its server's address comes from the addresses pasted with it,
from the user's other webhook entries, or from looking in the local network
(search).

The random part of an address (the key in Home Assistant's webhook id, a
UUID path of n8n) never goes to the text model: it sees the words of a path
only, and never a server's address.

No Qt; search() and suggest() take a few seconds, so they run in a thread.
"""
import json
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import requests

from i18n import tr

HA, N8N, NODE_RED = "home-assistant", "n8n", "node-red"
LABELS = {HA: "Home Assistant", N8N: "n8n", NODE_RED: "Node-RED"}
PORTS = {HA: 8123, N8N: 5678, NODE_RED: 1880}
MAX_FILE = 4 * 1024 * 1024        # bytes of a dropped file that are read
MAX_NAME = 32
CONTEXT = 600                     # characters about one webhook that go to the text model

_URL = re.compile(r"https?://[^\s<>\"'`]+")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
# Words around an address that are not a name for it.
_NOT_NAMES = {"url", "webhook", "webhook url", "production url", "test url", "adresse", "address", "link",
              "webhook-adresse", "produktions-url"}
_DEFAULT_NAMES = {"my workflow", "flow 1", "new automation", "neue automation", "webhook", "http in", ""}


def kind_of(url) -> str:
    """Which server an address is for, as far as the address tells."""
    path = urlsplit(url).path if "://" in url else url
    if path.startswith("/api/webhook/"):
        return HA
    if path.startswith(("/webhook/", "/webhook-test/")):
        return N8N
    return ""


def base_of(url) -> str:
    """scheme://host:port of an address."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else ""


def join(base, path) -> str:
    return base.strip().rstrip("/") + "/" + path.lstrip("/") if base.strip() else ""


def _random(word) -> bool:
    """A piece of a path that is a key, not a word: a UUID, or long with
    letters and digits mixed."""
    return bool(_UUID.match(word)) or (len(word) >= 12 and bool(re.search(r"\d", word))
                                       and bool(re.search(r"[A-Za-z]", word)))


def name_from_path(path) -> str:
    """The words of an address's last piece: .../steckdose-an -> "Steckdose an".
    Home Assistant's webhook ids end in 24 random characters (the automation's
    name may come before them); n8n's are a UUID unless the user gave a path."""
    last = [p for p in (urlsplit(path).path if "://" in path else path).split("/") if p]
    if not last:
        return ""
    word = last[-1]
    if _UUID.match(word):
        return ""
    if kind_of(path) == HA and len(word) >= 24:
        tail = word[-24:]
        if _random(tail) or re.search(r"[A-Z]", tail):
            word = word[:-24]
    words = [w for w in re.split(r"[-_.+\s]+", word) if w and not _random(w) and not w.isdigit()]
    name = " ".join(words)
    return (name[:1].upper() + name[1:])[:MAX_NAME] if name else ""


def _hint(line, url) -> str:
    """A name the user wrote on the line of an address: "Licht an: http://…"."""
    text = line.replace(url, " ")
    text = re.sub(r"^\s*(\d+[.)]|[-*•>#])\s+", "", text)
    text = text.strip(" \t:-–—=|•*>#\"'„“()[].,;")
    text = re.sub(r"\s+", " ", text)
    return "" if text.lower() in _NOT_NAMES or len(text) > 60 else text[:MAX_NAME]


def _clean(context) -> str:
    """What the text model may see of a webhook: no address, no key, no
    webhook id, one line, not too long."""
    text = _URL.sub("…", context or "")
    text = re.sub(r"(webhook_?[iI]d\"?\s*[:=]\s*)\S+", r"\1…", text)
    text = re.sub(r"[A-Za-z0-9_-]{16,}", lambda m: "…" if _random(m.group(0)) else m.group(0), text)
    return re.sub(r"\s+", " ", text).strip()[:CONTEXT]


def _item(name="", how="", url="", path="", kind="", context="", output="quiet", note="") -> dict:
    """A webhook found. how: where its name came from ("line": the user wrote
    it, "file": the flow's own, "path": from the address, "": none yet).
    url: the whole address; path: the address without its server, when only
    that is known (kind says which server it needs)."""
    if not kind:
        kind = kind_of(url or path)
    if not name:
        name = name_from_path(url or path)
        how = "path" if name else ""
    return {"name": name, "how": how, "url": url, "path": path, "kind": kind,
            "context": _clean(context), "output": output, "note": note}


# --- what can be pasted or dropped -------------------------------------------------

def _from_lines(text) -> list:
    out = []
    for line in text.splitlines():
        for url in _URL.findall(line):
            url = url.rstrip(".,;:)]}>»“\"'")
            hint = _hint(line, url)
            note = tr("This is n8n's test address: it works only while the workflow listens for a test. "
                      "Use its production address.") if "/webhook-test/" in url else ""
            out.append(_item(hint, "line" if hint else "", url=url, context=hint, note=note))
    return out


def _methods(value) -> list:
    if isinstance(value, list):
        return [str(v).upper() for v in value]
    return [str(value or "GET").upper()]


def _n8n(workflow) -> list:
    """The Webhook nodes of an n8n workflow (an export, or nodes copied from
    the canvas: {"nodes": [...], "connections": ...})."""
    nodes = [n for n in workflow.get("nodes") or [] if isinstance(n, dict)]
    flow = str(workflow.get("name") or "").strip()
    others = [f"{n.get('name')} ({str(n.get('type', '')).split('.')[-1]})" for n in nodes
              if n.get("type") != "n8n-nodes-base.webhook"]
    out = []
    for n in nodes:
        if n.get("type") != "n8n-nodes-base.webhook" or n.get("disabled"):
            continue
        p = n.get("parameters") or {}
        path = str(p.get("path") or n.get("webhookId") or "").strip("/")
        if not path or "{" in path or ":" in path:
            continue                     # a path with parts filled in per call: not for a fixed address
        own = str(n.get("name") or "").strip()
        if flow.lower() not in _DEFAULT_NAMES:
            name = flow
        elif own.lower() not in _DEFAULT_NAMES and not own.lower().startswith("webhook"):
            name = own
        else:
            name = ""
        mode = p.get("responseMode") or "onReceived"
        notes = []
        if "POST" not in _methods(p.get("httpMethod")):
            notes.append(tr("It listens for GET only: set its HTTP method to POST in n8n."))
        if workflow.get("active") is False:
            notes.append(tr("The workflow is off: switch it on in n8n, or the address answers 404."))
        out.append(_item(name[:MAX_NAME], "file" if name else "", path="webhook/" + path, kind=N8N,
                         context=f"n8n workflow \"{flow}\": " + ", ".join(others[:15]),
                         output="quiet" if mode == "onReceived" else "window", note=" ".join(notes)))
    return out


def _node_red(nodes) -> list:
    """The "http in" nodes of a Node-RED flow (an export: a list of nodes)."""
    tabs = {n.get("id"): str(n.get("label") or "") for n in nodes if n.get("type") == "tab"}
    out = []
    for n in nodes:
        if n.get("type") != "http in" or not str(n.get("url") or "").strip():
            continue
        tab = n.get("z")
        same = [m for m in nodes if m.get("z") == tab and m is not n]
        others = [f"{m.get('name') or ''} ({m.get('type')})".strip() for m in same if m.get("type") != "tab"]
        own = str(n.get("name") or "").strip()
        method = str(n.get("method") or "get").upper()
        out.append(_item(own[:MAX_NAME], "file" if own else "", path=str(n["url"]).strip(), kind=NODE_RED,
                         context=f"Node-RED flow \"{tabs.get(tab, '')}\": " + ", ".join(others[:15]),
                         output="window" if any(m.get("type") == "http response" for m in same) else "quiet",
                         note="" if method == "POST" else tr("It listens for {method} only: set it to POST "
                                                             "in Node-RED.", method=method)))
    if out and not any(i["name"] for i in out):
        # Unnamed nodes: the name of their flow, if there is one webhook in it.
        for i, n in zip(out, [n for n in nodes if n.get("type") == "http in" and str(n.get("url") or "").strip()]):
            label = tabs.get(n.get("z"), "")
            if label.lower() not in _DEFAULT_NAMES and sum(m.get("z") == n.get("z") and m.get("type") == "http in"
                                                          for m in nodes) == 1:
                i.update(name=label[:MAX_NAME], how="file")
    return out


def _ha_trigger(d) -> str:
    """The webhook id of a Home Assistant trigger (a dict), else ""."""
    if (d.get("trigger") or d.get("platform")) == "webhook" and d.get("webhook_id"):
        return str(d["webhook_id"])
    return ""


def _from_json(data) -> list:
    """Webhooks anywhere in a JSON document."""
    out = []

    def walk(x, around=""):
        if isinstance(x, dict):
            if isinstance(x.get("nodes"), list) and any(isinstance(n, dict) and "type" in n for n in x["nodes"]):
                out.extend(_n8n(x))
                return
            triggers = x.get("triggers") or x.get("trigger")
            if isinstance(triggers, list) and (x.get("alias") is not None or x.get("actions") or x.get("action")):
                alias = str(x.get("alias") or "").strip()
                for t in triggers:
                    hook = _ha_trigger(t) if isinstance(t, dict) else ""
                    if hook:
                        out.append(_item(alias[:MAX_NAME], "file" if alias else "", path="api/webhook/" + hook,
                                         kind=HA, context=json.dumps(x, ensure_ascii=False)))
                return
            label = next((str(x[k]) for k in ("name", "title", "label", "alias") if isinstance(x.get(k), str)), "")
            for v in x.values():
                walk(v, label)
        elif isinstance(x, list):
            if x and all(isinstance(n, dict) for n in x) and any(n.get("type") == "http in" for n in x):
                out.extend(_node_red(x))
                return
            for v in x:
                walk(v, around)
        elif isinstance(x, str) and _URL.fullmatch(x.strip()):
            name = around if around.lower() not in _DEFAULT_NAMES else ""
            out.append(_item(name[:MAX_NAME], "file" if name else "", url=x.strip(), context=around))

    walk(data)
    return out


def _from_yaml(text) -> list:
    """Home Assistant automations as YAML: one ("alias: …") or a list of them
    (automations.yaml, "- id: …"). Read line by line, without a YAML package."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("- ")] or [0]
    out = []
    for a, b in zip(starts, starts[1:] + [len(lines)]):
        block = "\n".join(lines[a:b])
        hooks = re.findall(r"webhook_id:\s*[\"']?([^\"'\s#]+)", block)
        if not hooks:
            continue
        alias = re.search(r"^[-\s]*alias:\s*[\"']?(.*?)[\"']?\s*$", block, re.M)
        alias = alias.group(1).strip() if alias else ""
        for hook in hooks:
            out.append(_item(alias[:MAX_NAME], "file" if alias else "", path="api/webhook/" + hook, kind=HA,
                             context=block))
    return out


def find(text, existing=()) -> list:
    """The webhooks in a pasted text or a dropped file's text, each once.
    existing: addresses already on the circle; those come back with known=True."""
    text = (text or "").strip()
    if not text:
        return []
    found = []
    if text[:1] in "[{":
        try:
            found = _from_json(json.loads(text))
        except ValueError:
            found = []
    if not found:
        # Addresses first: one pasted with its automation keeps its server, and gets the automation's name.
        found = _from_lines(text) + (_from_yaml(text) if "webhook_id" in text else [])
    out, seen = [], {}
    known = {u.strip() for u in existing if u}
    for i in found:
        k = key(i)
        if k in seen:
            first = seen[k]
            if first["how"] in ("", "path") and i["how"] == "file":
                first.update(name=i["name"], how="file")
            first["context"] = first["context"] or i["context"]
            continue
        seen[k] = i
        i["known"] = bool(i["url"]) and i["url"] in known
        out.append(i)
    return out


def key(item) -> str:
    """The same webhook, whether found with its whole address or its path."""
    if item["kind"]:
        path = (urlsplit(item["url"]).path if item["url"] else item["path"]).strip("/")
        return f"{item['kind']}:{path}"
    return item["url"]


def looks_like_webhook(url) -> bool:
    """An address that says it is a webhook (Home Assistant, n8n, Make's
    hook.…, Zapier's hooks.…), not just any link that was copied."""
    return bool(kind_of(url)) or "hook" in urlsplit(url).netloc.lower() or "/hook" in urlsplit(url).path.lower()


def from_clipboard(text, existing=()):
    """The one new webhook on the clipboard, with its whole address, or None:
    the quick way in the circle (gui.py) takes no guess between several, and
    none already on the circle. One copied without its server (Home
    Assistant's trigger as YAML: only its webhook_id) gets the server of the
    user's other webhooks; without one it is not offered."""
    text = (text or "")[:20000]
    if "hook" not in text.lower():
        return None
    existing = [u for u in existing if u]
    found = find(text, existing)
    servers = bases(found, existing)
    out = []
    for i in found:
        url = address(i, servers)
        if url and url not in existing and looks_like_webhook(url):
            out.append(dict(i, url=url, known=False))
    return out[0] if len(out) == 1 else None


def bases(items, existing=()) -> dict:
    """Server addresses by kind, from whole addresses pasted and the user's
    webhook entries: where a webhook that came with its path only belongs."""
    out = {}
    for url in [i["url"] for i in items if i["url"]] + list(existing):
        kind = kind_of(url)
        if kind and kind not in out and base_of(url):
            out[kind] = base_of(url)
    return out


def address(item, servers) -> str:
    """The whole address of a webhook found, "" while its server is unknown."""
    return item["url"] or join(servers.get(item["kind"], ""), item["path"])


# --- where the server is --------------------------------------------------------------

def _local_ip() -> str:
    """This computer's address in the local network (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return ""


def _is(kind, base, timeout) -> bool:
    """Does a server answering at base look like that kind?"""
    try:
        if kind == HA:
            r = requests.get(base + "/api/onboarding", timeout=timeout)
            return r.ok and isinstance(r.json(), list)
        r = requests.get(base + "/", timeout=timeout)
        return r.ok and ("n8n" if kind == N8N else "Node-RED") in r.text[:20000]
    except (requests.RequestException, ValueError):
        return False


def search(kind, hosts=None, port=None, timeout=0.4) -> list:
    """Servers of a kind in the local network: this computer and the others
    of its /24, on the kind's usual port. Each "http://host:port"."""
    port = port or PORTS[kind]
    if hosts is None:
        hosts = ["127.0.0.1"]
        ip = _local_ip()
        if ip and not ip.startswith("127."):
            net = ip.rsplit(".", 1)[0]
            hosts += [f"{net}.{n}" for n in range(1, 255)]

    def open_port(host):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return host
        except OSError:
            return None
    with ThreadPoolExecutor(max_workers=64) as pool:
        up = [h for h in pool.map(open_port, hosts) if h]
    return [f"http://{h}:{port}" for h in up if _is(kind, f"http://{h}:{port}", 2.0)]


# --- names from the text model -----------------------------------------------------------

_PROMPT = (
    "You name webhooks for a dictation app. Each webhook becomes an entry of a circle menu: the user holds a "
    "key, speaks, and lets go on the entry, which sends the spoken words to the webhook. For each webhook "
    "write a name for the entry of at most three words and one short sentence saying what it does, both in "
    "{language}. Keep a given name when it is already clear. Answer with a JSON array only, like "
    "[{{\"n\": 1, \"name\": \"…\", \"about\": \"…\"}}].")


def _language() -> str:
    import i18n
    return {"de": "German"}.get(i18n.language(), "English")


def parse_names(reply) -> dict:
    """n -> {"name", "about"} from the model's answer (a JSON array, maybe in
    a code block or with words around it)."""
    a, b = reply.find("["), reply.rfind("]")
    if a < 0 or b < a:
        return {}
    try:
        rows = json.loads(reply[a:b + 1])
    except ValueError:
        return {}
    out = {}
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            n = int(r.get("n"))
        except (TypeError, ValueError):
            continue
        name = re.sub(r"\s+", " ", str(r.get("name") or "")).strip().strip("\"'„“")[:MAX_NAME]
        about = re.sub(r"\s+", " ", str(r.get("about") or "")).strip()[:200]
        if name or about:
            out[n] = {"name": name, "about": about}
    return out


def suggest(cfg, items, timeout=90.0):
    """Names and a sentence each for the webhooks, from the user's text
    model: n (1-based, in the order of items) -> {"name", "about"}. None
    when no text model is set up."""
    import polish
    server = polish.get_server(cfg)
    if server is None:
        return None
    server.wait_ready(timeout)
    rows = [{"n": n, "server": LABELS.get(i["kind"], ""), "name": i["name"],
             "address_words": name_from_path(i["url"] or i["path"]), "context": i["context"]}
            for n, i in enumerate(items, 1)]
    messages = [{"role": "system", "content": _PROMPT.format(language=_language())},
                {"role": "user", "content": json.dumps(rows, ensure_ascii=False)}]
    return parse_names(server.chat(messages, max_tokens=120 + 60 * len(items), timeout=timeout))


def read_file(path) -> str:
    with open(path, "rb") as f:
        return f.read(MAX_FILE).decode("utf-8-sig", errors="replace")
