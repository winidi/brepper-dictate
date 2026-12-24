"""Brepper Trail from the desktop app: pairing this computer with an account,
and the calls the Spot window makes (docs/trail-api.md).

All HTTP goes through TrailClient, with timeouts; it raises TrailError with
a sentence for people (German through i18n) and never logs the device token.
Call it off the GUI thread (spot_window.run_in_thread).
"""
import difflib
import html
import http.server
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.parse

import requests

import core
from i18n import tr

DEFAULT_URL = "https://brepper.com"
API = "/api/trail"
TIMEOUT = 10            # seconds for an ordinary call
PREVIEW_TIMEOUT = 12    # the server fetches the page for up to 5 s, then answers
POLISH_TIMEOUT = 40     # "Schrifttext": a language model writes
STT_TIMEOUT = 60
PAIR_INTERVAL = 2.0     # polling while the browser approves the pairing
PAIR_LIMIT = 600.0      # the pairing expires after 10 minutes
DRAFT_HEADER = "X-Trail-Draft"

WORD = re.compile(r"[\w'-]+", re.UNICODE)
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CALLBACK_PATH = "/trail-paired"
CALLBACK_CODE = re.compile(r"[A-Za-z0-9_-]{20,200}")


def words(text: str) -> list:
    return WORD.findall((text or "").lower())


def spoken_share(draft_text: str, final_text: str) -> int:
    """ "% gesprochen", exactly as the server computes it (docs/trail-api.md):
    lowercase both, split into words, round(100 * matched / len(final words))
    with difflib's matching blocks; an empty final text gives 0."""
    final_words = words(final_text)
    if not final_words:
        return 0
    matcher = difflib.SequenceMatcher(None, words(draft_text), final_words, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return round(100 * matched / len(final_words))


# --- the fingerprint of a page (as the server's trail/urls.py makes it) --------------
# The same rules as normalize() there, so the address read from the browser
# gives the key the page has on the server: host lowercased and without
# "www.", no scheme, no "/" at the end, no "#…", tracking parameters out, the
# others sorted. Only for comparing: an address with an access key cannot
# have Spots, so that check is left out here.
_TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src",
             "ref_url", "si", "feature", "_ga", "_gl", "yclid", "spm"}
_HOST = re.compile(r"[a-z0-9._\-]+|\[[0-9a-f:.]+\]")
_BARE = re.compile(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:[/:?#]|$)")
KEY = re.compile(r"[0-9a-f]{64}")


def page_key(raw: str) -> str:
    """sha256 hex of the address without its scheme, or "" when it is no web address."""
    import hashlib
    raw = (raw or "").strip()
    if not raw or len(raw) > 4000 or any(ch.isspace() for ch in raw):
        return ""
    if "://" not in raw and _BARE.match(raw):
        raw = "https://" + raw          # the address bar leaves the scheme out
    try:
        parts = urllib.parse.urlsplit(raw)
        port = parts.port
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or parts.username is not None or parts.password is not None \
            or "@" in parts.netloc:
        return ""
    host = parts.hostname or ""
    if ":" in host:
        host = "[" + host + "]"
    host = host.strip().lower().rstrip(".")
    if not host:
        return ""
    if not host.startswith("[") and any(ord(ch) > 127 for ch in host):
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return ""
    if host.startswith("www."):
        host = host[4:]
    if not _HOST.fullmatch(host):
        return ""
    netloc = host if port is None or (scheme, port) in (("http", 80), ("https", 443)) else f"{host}:{port}"
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    kept = []
    for pair in parts.query.split("&"):
        if not pair:
            continue
        name = urllib.parse.unquote_plus(pair.partition("=")[0]).strip().lower()
        if name.startswith("utm_") or name in _TRACKING:
            continue
        kept.append((name, pair))
    kept.sort()
    query = "&".join(pair for _, pair in kept)
    url = urllib.parse.urlunsplit((scheme, netloc, path, query, ""))
    return hashlib.sha256(url.split("://", 1)[1].encode("utf-8")).hexdigest()


def page_keys(raw: str) -> list:
    """The keys an address may have on the server: as read, and with its
    non-ASCII letters percent-encoded or decoded (the address bar shows
    "ü" where the page's address says "%C3%BC")."""
    raw = (raw or "").strip()
    forms = [raw, urllib.parse.quote(raw, safe=":/?#[]@!$&'()*+,;=%~"), urllib.parse.unquote(raw)]
    out = []
    for form in forms:
        key = page_key(form)
        if key and key not in out:
            out.append(key)
    return out


def base_url(cfg) -> str:
    return ((cfg or {}).get("trail_url") or DEFAULT_URL).strip().rstrip("/")


def signed_in(cfg) -> bool:
    return bool((cfg or {}).get("trail_token"))


def transcription_url(cfg) -> str:
    """Where "Brepper Online" sends the audio (OpenAI transcription API shape)."""
    return base_url(cfg) + API + "/v1/audio/transcriptions"


def device_name() -> str:
    try:
        name = socket.gethostname().split(".")[0]
    except OSError:
        name = ""
    return f"Brepper Dictate ({name})" if name else "Brepper Dictate"


def platform_name() -> str:
    return {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")


class TrailError(Exception):
    """A call that did not work. code: the server's error code, or
    "network" / "invalid_answer"; status: the HTTP status (0 without one);
    str(): what to tell the person."""

    def __init__(self, message, code="", status=0):
        super().__init__(message)
        self.code = code
        self.status = status


# What to say for a code; the server's own sentence where it is more precise.
def _message(code, status, server_message) -> str:
    if code == "network":
        return tr("No connection to Brepper Trail. Check the internet connection and try again.")
    if status == 401 or code == "not_signed_in":
        return tr("Not signed in to Trail (any more). Sign in again in Settings > Trail.")
    if code == "unavailable" or status == 503:
        return tr("Trail is not available right now. Try again in a moment.")
    if code == "rate_limited" or status == 429:
        return tr("Too many requests. Wait a moment and try again.")
    if code == "token_url":
        return tr("This address carries an access key and is not stored. Use the address without it.")
    if server_message:
        return server_message
    if code == "forbidden" or status == 403:
        return tr("You may not post in this Trail.")
    if code == "not_found" or status == 404:
        return tr("Not found on Trail.")
    if code == "invalid" or status == 422:
        return tr("Trail did not accept that. Check the address and the text.")
    return tr("Trail answered with an error ({status}).", status=status)


class TrailClient:
    """One account's (or no account's) calls to a Trail server."""

    def __init__(self, url=DEFAULT_URL, token="", session=None):
        self.url = (url or DEFAULT_URL).strip().rstrip("/")
        self.token = token or ""
        self.http = session or requests.Session()

    @classmethod
    def from_config(cls, cfg):
        return cls(base_url(cfg), (cfg or {}).get("trail_token") or "")

    def __repr__(self):              # never the token
        return f"TrailClient({self.url!r}, signed_in={bool(self.token)})"

    # -- plumbing -----------------------------------------------------------------
    def _headers(self, auth=True):
        h = {"Accept": "application/json"}
        if auth and self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _call(self, method, path, json=None, params=None, auth=True, timeout=TIMEOUT, raw=False, headers=None):
        if auth and not self.token:
            raise TrailError(_message("not_signed_in", 401, ""), "not_signed_in", 401)
        url = self.url + API + path
        try:
            r = self.http.request(method, url, json=json, params=params,
                                  headers={**self._headers(auth), **(headers or {})}, timeout=timeout)
        except requests.RequestException as e:
            core.log.info("trail %s %s: no connection (%s)", method, path.split("?")[0], type(e).__name__)
            raise TrailError(_message("network", 0, ""), "network", 0) from None
        if r.status_code >= 400:
            code, said = "", ""
            try:
                body = r.json()
                code, said = str(body.get("error") or ""), str(body.get("message") or "")
            except ValueError:
                pass
            core.log.info("trail %s %s: %d %s", method, path.split("?")[0], r.status_code, code)
            if r.status_code == 401 and auth:
                forget_trails()             # this computer's sign-in is gone on the server
            raise TrailError(_message(code, r.status_code, said), code, r.status_code)
        if raw:
            return r
        try:
            return r.json()
        except ValueError:
            raise TrailError(tr("Trail gave an answer Brepper does not understand."), "invalid_answer",
                             r.status_code) from None

    # -- pairing --------------------------------------------------------------------
    def pair_start(self, name=None, platform_=None, callback_port=None) -> dict:
        """{pair_id, secret, approve_url, expires_at}: open approve_url in the browser.
        callback_port: where PairCallback listens for the browser's redirect."""
        body = {"device_name": name or device_name(), "platform": platform_ or platform_name()}
        if callback_port:
            body["callback_port"] = int(callback_port)
        return self._call("POST", "/devices/pair", json=body, auth=False)

    def pair_status(self, pair_id, secret, code=None) -> dict:
        params = {"secret": secret}
        if code:
            params["code"] = code
        return self._call("GET", f"/devices/pair/{pair_id}", params=params, auth=False)

    def pair_wait(self, pair_id, secret, stopped=lambda: False, interval=PAIR_INTERVAL, limit=PAIR_LIMIT,
                  sleep=time.sleep, clock=time.monotonic, code=lambda: None) -> dict:
        """Polls until the pairing is approved: {"device_token", "me"}. The
        server hands the token out only with the code the browser brought to
        PairCallback, so code() gives it once it is there. None when stopped
        or after limit seconds; TrailError when it expired."""
        end = clock() + limit
        while not stopped() and clock() < end:
            try:
                got = self.pair_status(pair_id, secret, code())
            except TrailError as e:
                if e.code != "network":
                    raise
                got = {"status": "pending"}       # a moment without network: keep trying
            status = got.get("status")
            if status == "approved" and got.get("device_token"):
                return {"device_token": got["device_token"], "me": got.get("me") or {}}
            if status == "expired":
                raise TrailError(tr("The sign-in expired. Start it again."), "expired", 0)
            sleep(interval)
        return None

    # -- account --------------------------------------------------------------------
    def me(self) -> dict:
        """{me, trails}."""
        return self._call("GET", "/me")

    def devices(self) -> list:
        return self._call("GET", "/devices").get("devices") or []

    def revoke_device(self, device_id) -> None:
        self._call("DELETE", f"/devices/{device_id}")

    def sign_out(self) -> None:
        """Revokes this device's token on the server, where it can."""
        for d in self.devices():
            if d.get("current"):
                self.revoke_device(d["id"])
                return

    def usage(self) -> dict:
        return self._call("GET", "/usage")

    # -- a Spot -----------------------------------------------------------------------
    def page_preview(self, url) -> dict:
        return self._call("POST", "/pages/preview", json={"url": url}, timeout=PREVIEW_TIMEOUT).get("page") or {}

    def create_draft(self, text, seconds=None) -> str:
        body = {"text": text, "source": "brepper"}
        if seconds:
            body["seconds"] = round(float(seconds), 1)
        return self._call("POST", "/drafts", json=body)["draft_id"]

    def suggest_topic(self, slug, text, url="", title=""):
        body = {"text": text}
        if url:
            body["url"] = url
        if title:
            body["title"] = title
        return self._call("POST", f"/t/{slug}/suggest-topic", json=body).get("topic_id")

    def polish(self, text, language="") -> str:
        body = {"text": text}
        if language:
            body["language"] = language
        return self._call("POST", "/polish", json=body, timeout=POLISH_TIMEOUT)["text"]

    def post_spot(self, slug, url, text, draft_id=None, topic_id=None, confirm_private=False) -> dict:
        """confirm_private: posted although the page looks private ("Post anyway")."""
        body = {"url": url, "text": text}
        if confirm_private:
            body["confirm_private"] = True
        if draft_id:
            body["draft_id"] = draft_id
        if topic_id:
            body["topic_id"] = topic_id
        got = self._call("POST", f"/t/{slug}/spots", json=body)
        # One thread per page and Trail: on a page with a Spot there already
        # the server adds the words as a reply and gives that first Spot back.
        return dict(got["spot"], threaded=bool(got.get("threaded")))

    # -- Spots on the page in front (page_watch.py) -----------------------------------
    def page_index(self, etag="") -> tuple:
        """(keys, etag): the fingerprints of all pages with Spots in this
        account's Trails; keys is None when nothing changed since etag."""
        r = self._call("GET", "/me/page-keys", raw=True, headers={"If-None-Match": etag} if etag else None)
        new_etag = r.headers.get("ETag", "")
        if r.status_code == 304:
            return None, new_etag or etag
        try:
            keys = r.json().get("keys") or []
        except ValueError:
            raise TrailError(tr("Trail gave an answer Brepper does not understand."), "invalid_answer",
                             r.status_code) from None
        return [k for k in keys if isinstance(k, str) and KEY.fullmatch(k)], new_etag

    def page_spots(self, key) -> dict:
        """{page, spots: [... each with its replies]} for one fingerprint."""
        if not KEY.fullmatch(key or ""):
            return {"page": None, "spots": []}
        return self._call("GET", f"/me/page-spots/{key}")

    def reply(self, spot_id, text) -> dict:
        spot_id = str(spot_id or "")
        if not UUID.fullmatch(spot_id):
            raise TrailError(tr("Not found on Trail."), "not_found", 404)
        return self._call("POST", f"/s/{spot_id}/replies", json={"text": text})["reply"]

    def spot_url(self, spot) -> str:
        spot_id = str((spot or {}).get("id") or "")
        return f"{self.url}/s/{spot_id}" if UUID.fullmatch(spot_id) else ""

    def media(self, url) -> bytes:
        """An image the server made (thumbnail, favicon): only from the
        server's own address, never from a third party."""
        if not url:
            return b""
        if url.startswith("/"):
            url = self.url + url
        if not url.startswith(self.url + "/"):
            return b""
        try:
            r = self.http.get(url, timeout=TIMEOUT)
        except requests.RequestException:
            return b""
        return r.content if r.status_code == 200 and len(r.content) < 8_000_000 else b""


class PairCallback:
    """A one-shot listener on 127.0.0.1 for the browser's redirect after the
    pairing was approved (loopback redirect as in RFC 8252). The server hands
    the device token only to the poll that brings the code arriving here, so
    a pairing link someone else started and sent around gets them nothing:
    the approving browser carries the code to its own computer, not theirs.
    Only the pairing this app started counts (pair_id is set after
    pair_start); anything else gets a plain 400."""

    def __init__(self):
        self.pair_id = None
        self.code = None
        self.arrived = threading.Event()
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            timeout = 5                          # an idle browser connection must not hold close()

            def do_GET(self):
                owner._answer(self)

            def log_message(self, *args):        # the code is in the path: never logged
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True, name="trail-pair-callback").start()

    def _answer(self, handler):
        parts = urllib.parse.urlsplit(handler.path)
        query = urllib.parse.parse_qs(parts.query)
        pair_id = (query.get("pair_id") or [""])[0]
        code = (query.get("code") or [""])[0]
        ok = (handler.headers.get("Host", "") == f"127.0.0.1:{self.port}" and parts.path == CALLBACK_PATH
              and self.pair_id is not None and pair_id == self.pair_id and self.code is None
              and CALLBACK_CODE.fullmatch(code) is not None)
        if ok:
            self.code = code
            self.arrived.set()
        title = tr("Brepper is connected") if ok else tr("This link is not for this Brepper")
        text = (tr("You can close this tab and go back to Brepper.") if ok else
                tr("Start signing in again from Brepper on this computer."))
        body = ("<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>" + html.escape(title) +
                "</title><meta name=\"viewport\" content=\"width=device-width\"></head>"
                "<body style=\"font-family: sans-serif; background: #10131C; color: #F3F4EE; display: grid; "
                "place-items: center; min-height: 90vh; margin: 0\"><div style=\"max-width: 26em; padding: 2em\">"
                "<h1 style=\"font-size: 1.4em\">" + html.escape(title) + "</h1><p style=\"color: #B4B9C6\">" +
                html.escape(text) + "</p></div></body></html>").encode("utf-8")
        handler.send_response(200 if ok else 400)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        handler.end_headers()
        handler.wfile.write(body)

    def get_code(self):
        return self.code

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def writable_trails(me_answer) -> list:
    """The Trails of GET /me the user may post in (every member may), the
    personal one ("Meine Spots") first as the server orders them."""
    return [t for t in (me_answer or {}).get("trails") or [] if t.get("my_role")]


def trail_name(trail) -> str:
    """A Trail's name as shown: the personal one is "My Spots" in the user's language."""
    if trail.get("kind") == "personal":
        return tr("My Spots")
    return trail.get("name") or trail.get("slug", "")


# --- the Trails kept for the circle --------------------------------------------------
# Spot's arc on the circle (pie.spot_entry) offers the Trails the account may
# post in, and the circle never waits for the network: they are kept here,
# slug, name and kind only, and fetched again in the background
# (spot_window.TrailList). Gone at sign-out and whenever Trail answers 401.

def trails_path():
    """Read at each use: it follows core.STATE_DIR when that is set after the import."""
    return core.STATE_DIR / "trails.json"


def keep_trails(cfg, token, trails):
    """Keep trails (writable_trails of GET /me asked with token), unless
    the sign-in changed meanwhile: an answer for an account signed out of
    since is dropped. Written in full or not at all, readable only by the user."""
    if not token or (cfg or {}).get("trail_token") != token:
        return
    kept = [{"slug": t["slug"], "name": t.get("name") or "", "kind": t.get("kind") or ""}
            for t in trails if isinstance(t.get("slug"), str) and t["slug"]]
    path = trails_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w", encoding="utf-8") as f:
            json.dump({"trails": kept}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        core.log.exception("could not keep the Trails")


def kept_trails() -> list:
    """The Trails kept, each {"slug", "name", "kind"}; none when nothing (readable) is kept."""
    try:
        data = json.loads(trails_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    trails = data.get("trails") if isinstance(data, dict) else None
    if not isinstance(trails, list):
        return []
    return [{"slug": t["slug"], "name": str(t.get("name") or ""), "kind": str(t.get("kind") or "")}
            for t in trails if isinstance(t, dict) and isinstance(t.get("slug"), str) and t["slug"]]


def trails_age() -> float:
    """Seconds since the Trails were kept; infinite when none are."""
    try:
        return time.time() - trails_path().stat().st_mtime
    except OSError:
        return float("inf")


def forget_trails():
    try:
        trails_path().unlink()
    except FileNotFoundError:
        pass
    except OSError:
        core.log.exception("could not remove the kept Trails")
