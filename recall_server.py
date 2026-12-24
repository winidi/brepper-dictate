"""The line between Brepper and its browser extension: a small server on
127.0.0.1 only.

Two things pass through it (docs/recall-and-pc.md). POST /ingest takes what
the extension read along, for Recall. GET /bridge is a WebSocket on which
Brepper asks the extension to show a place, click a button, open a tab
(Bridge.call). Nothing stored can be read over HTTP and no page is served.

Who may talk to it: only the extension. A web page in the same browser cannot
pretend to be it, because the browser itself writes the Origin; a page that
points its own name at 127.0.0.1 (DNS rebinding) fails at the Host check. Any
other program can write what it likes there, and another user of the computer
can take the port before Brepper does. So both sides prove that they can read
pair.json in the extension's folder, a file of this user alone (pair_secret,
Bridge._prove), before either believes the other a word; and every batch
carries a proof over its bytes.

The WebSocket half (RFC 6455) is written here on the standard library: the
few hundred lines of a dependency would need the same care, and the server
only ever speaks to one kind of client.

    python recall_server.py --db PATH --port N      receiver and bridge alone, for tests
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import struct
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import core
from i18n import tr

PORT = 28791
# The id the browser gives the extension: made from the "key" in its manifest,
# which it took over from "Brepper Do it" (extension_id; checked in the tests).
EXTENSION_ID = "jnminmkbdigdimjghihcccpjokdkmpjc"

MAX_BODY = 32 * 1024 * 1024         # one batch; the extension's whole outbox is about 9 MB at most
MAX_MESSAGE = 16 * 1024 * 1024      # one message on the bridge (the text or the tree of a long page)
MAX_HELLO = 64 * 1024               # one message of somebody who has not proven yet who they are
MAX_CONNECTIONS = 64
FIRST_REQUEST_S = 10                # a new connection says what it wants within this
HEADERS_S = 10
STOP_LOOK_S = 0.1                   # how often the listening thread looks up whether it should end
IDLE_S = 15                         # a kept connection without a request
PING_AFTER_S = 30                   # nothing heard on the bridge for this long: ask
SEND_S = 10                         # the browser takes nothing for this long: gone
GOODBYE_S = 0.3                     # the goodbye is a courtesy: nobody waits for a browser that does not take it
DEAD_AFTER_S = 95                   # ... and for this long: gone (the extension speaks every 20 s)
PROOF_S = 5                         # for the hello, and again for the proof after it
STRANGER_S = 90                     # an extension without the right proof is told of for this long (it tries again and again)


def extension_id(key: str) -> str:
    """The id Chromium gives an extension whose manifest has this key: the
    first 16 bytes of the key's SHA-256, each half byte as a letter a to p."""
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


# --- the pair ------------------------------------------------------------------------

NOT_PROVEN = 4401                   # the close code for somebody who could not prove who they are
_HEX64 = re.compile(r"[0-9a-f]{64}")
_pair_lock = threading.Lock()


def pair_secret(path) -> bytes:
    """The 32 bytes Brepper and its extension share, from pair.json at path.
    Made when there is none yet or what stands there is none. A file that only
    cannot be read now (a virus scanner has it) is not replaced: OSError, as
    when a new one cannot be written."""
    path = Path(path)
    with _pair_lock:
        secret = _read_pair(path)
        if not secret:
            secret = secrets.token_bytes(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, fresh = tempfile.mkstemp(prefix="pair-", suffix=".new", dir=path.parent)    # 0600 from its first byte
            try:
                with os.fdopen(fd, "w", encoding="ascii") as f:
                    json.dump({"secret": secret.hex()}, f)
                _patiently(lambda: os.replace(fresh, path))
            except BaseException:
                try:
                    os.unlink(fresh)
                except OSError:
                    pass
                raise
            core.log.info("recall: a new key for the browser extension was made")
        return secret


def _read_pair(path) -> bytes:
    try:
        with _patiently(lambda: open(path, "rb")) as f:
            got = json.loads(f.read(4096))
        secret = got.get("secret") if isinstance(got, dict) else None
        return bytes.fromhex(secret) if isinstance(secret, str) and _HEX64.fullmatch(secret) else b""
    except (FileNotFoundError, ValueError, RecursionError):
        return b""


def _patiently(do):
    """On Windows a file somebody else reads just now is refused for a moment."""
    for _ in range(5):
        try:
            return do()
        except PermissionError:
            time.sleep(0.05)
    return do()


def proof(secret: bytes, message: bytes) -> str:
    """Shows that one knows the secret without saying it (docs/recall-and-pc.md, "Who is who")."""
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def proven(secret: bytes, message: bytes, given) -> bool:
    """Is `given` the proof for this message? Without a secret nothing is."""
    return bool(secret) and isinstance(given, str) and hmac.compare_digest(
        proof(secret, message).encode("ascii"), given.encode("utf-8", "replace"))


# --- WebSocket (RFC 6455) ------------------------------------------------------------

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10


class Closed(OSError):
    """The WebSocket is at its end; code is the close code sent or received."""

    def __init__(self, code=1006, why=""):
        super().__init__(why or f"closed ({code})")
        self.code = code


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1(key.encode("ascii") + GUID).digest()).decode("ascii")


def _unmask(data: bytes, mask: bytes) -> bytes:
    n = len(data)
    if not n:
        return b""
    long_mask = (mask * (n // 4 + 1))[:n]       # one XOR of two big numbers: fast also for megabytes
    return (int.from_bytes(data, "little") ^ int.from_bytes(long_mask, "little")).to_bytes(n, "little")


class WebSocket:
    """The server's end of one connection, after the handshake. receive() is
    for one thread, send() and close() for any."""

    def __init__(self, sock, max_message=MAX_MESSAGE, ping_after=PING_AFTER_S, dead_after=DEAD_AFTER_S):
        self.sock = sock
        self.max_message = max_message
        self.ping_after = ping_after
        self.dead_after = dead_after
        self._in = bytearray()
        self._send_lock = threading.Lock()
        self._close_sent = False
        self._heard = self._asked = time.monotonic()
        self._over = False
        self.deadline = None        # until then (monotonic) the next message has to be here, else Closed(NOT_PROVEN)
        # Windows does not wake a thread that waits for data when another one ends the connection
        # here: it looks up once a second.
        self._look_s = min(1.0, ping_after)
        sock.settimeout(self._look_s)

    # -- sending
    def _frame(self, op, payload: bytes):
        n = len(payload)
        if n < 126:
            head = struct.pack("!BB", 0x80 | op, n)
        elif n < 65536:
            head = struct.pack("!BBH", 0x80 | op, 126, n)
        else:
            head = struct.pack("!BBQ", 0x80 | op, 127, n)
        patience = GOODBYE_S if op == CLOSE else SEND_S
        if not self._send_lock.acquire(timeout=patience):
            raise TimeoutError("the browser takes nothing")
        try:
            if self._close_sent:
                raise Closed(1006, "closed")
            if op == CLOSE:
                self._close_sent = True
            self._send_all(memoryview(head + payload), patience)
        finally:
            self._send_lock.release()

    def _send_all(self, data, patience):
        """sendall() would give up after the socket's one second; a browser
        that is busy may take nothing for longer."""
        end = time.monotonic() + patience
        while data:
            try:
                data = data[self.sock.send(data):]
            except TimeoutError:
                if self._over or time.monotonic() > end:
                    raise

    def send(self, text: str):
        """One text message. OSError when the other side is gone or takes
        nothing any more (the connection is then of no further use)."""
        try:
            self._frame(TEXT, text.encode("utf-8", "replace"))
        except OSError:
            self.drop()
            raise

    def close(self, code=1000, why=""):
        """Says goodbye and ends the connection, without waiting for an answer."""
        try:
            self._frame(CLOSE, struct.pack("!H", code) + why.encode("utf-8")[:120])
        except OSError:
            pass
        self.drop()

    def drop(self):
        self._over = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    # -- receiving
    def _read(self, n):
        """n bytes. While nothing comes, asks with a ping and gives up after
        dead_after seconds; bytes that came before a pause are kept."""
        while len(self._in) < n:
            if self.deadline is not None:
                left = self.deadline - time.monotonic()
                if left <= 0:
                    raise Closed(NOT_PROVEN, "no proof in time")
                self.sock.settimeout(min(self._look_s, left))
            try:
                got = self.sock.recv(65536)
            except TimeoutError:
                now = time.monotonic()
                if self._over:
                    raise Closed(1006, "ended here") from None
                if now - self._heard >= self.dead_after:
                    raise Closed(1006, "nothing heard any more") from None
                if now - max(self._heard, self._asked) >= self.ping_after:
                    self._asked = now
                    self._frame(PING, b"")
                continue
            if not got:
                raise Closed(1006, "the other side is gone")
            self._heard = time.monotonic()
            self._in += got
        out = bytes(self._in[:n])
        del self._in[:n]
        return out

    def _next_frame(self, room):
        b0, b1 = self._read(2)
        fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
        if b0 & 0x70:
            raise Closed(1002, "an extension nobody agreed on")
        if not b1 & 0x80:
            raise Closed(1002, "a client's frame has to be masked")
        if op >= CLOSE:
            if not fin or n > 125 or op > PONG:
                raise Closed(1002, "a wrong control frame")
        elif op > BINARY:
            raise Closed(1002, "an unknown kind of frame")
        if n == 126:
            n = struct.unpack("!H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self._read(8))[0]
        if op < CLOSE and n > room:
            raise Closed(1009, "too long")          # before a byte of it is read
        mask = self._read(4)
        return fin, op, _unmask(self._read(n), mask)

    def believed(self):
        """The other side has proven who it is: it may take its time and send long messages."""
        self.deadline, self.max_message = None, MAX_MESSAGE
        self.sock.settimeout(self._look_s)

    def receive(self) -> str:
        """The next text message. Raises Closed at the end (the close code in
        .code), having told the other side why."""
        try:
            return self._receive()
        except Closed as e:
            if e.code != 1006:
                self.close(e.code)
            else:
                self.drop()
            raise
        except OSError as e:
            self.drop()
            raise Closed(1006, str(e)) from e

    def _receive(self):
        parts, size, kind = [], 0, None
        while True:
            fin, op, data = self._next_frame(self.max_message - size)
            if op == PING:
                self._frame(PONG, data)
                continue
            if op == PONG:
                continue
            if op == CLOSE:
                if len(data) == 1:
                    raise Closed(1002, "a wrong close frame")
                code = struct.unpack("!H", data[:2])[0] if data else 1000
                raise Closed(code if 1000 <= code <= 4999 and code not in (1004, 1005, 1006, 1015) else 1002, "goodbye")
            if (op == 0) != (kind is not None):
                raise Closed(1002, "frames out of order")
            if op == BINARY:
                raise Closed(1003, "text only")
            kind = TEXT
            parts.append(data)
            size += len(data)
            if fin:
                try:
                    return b"".join(parts).decode("utf-8")
                except UnicodeDecodeError:
                    raise Closed(1007, "not UTF-8") from None


# --- the bridge ----------------------------------------------------------------------

class BridgeError(RuntimeError):
    """A sentence for the person. kind: "offline" (no extension connected),
    "timeout", "lost" (the connection ended meanwhile), "refused" (the
    extension answered with an error)."""

    def __init__(self, text, kind="refused"):
        super().__init__(text)
        self.kind = kind


class _Client:
    def __init__(self, ws, hello):
        def word(key, limit=40):
            v = hello.get(key)
            return str(v)[:limit] if isinstance(v, (str, int, float)) else ""
        self.ws = ws
        self.version, self.build, self.browser = word("version"), word("build"), word("browser")
        self.since = time.time()
        self.used = 0.0             # when one of its windows last came to the front
        self.waiting = {}           # id of a question -> [Event, answer or None]
        self.wants = 0              # questions of its own that are being answered
        self.told_update = set()    # the builds it was told to update to
        self.secret = b""           # the one it proved to know


class Bridge:
    """Brepper's questions to the extension in the browser. Thread-safe.
    settings: gives the settings every extension is told when it connects and
    on push_settings(). build: gives the extension build that belongs to this
    Brepper ("" = unknown); an extension of another build is told to update.
    on_want: answers what an extension asks by itself ({"want": …}, notes.js):
    gets the message, returns the answer, in a thread of its own."""

    UPDATE_TRIES, UPDATE_WITHIN_S = 3, 3600
    WANTS_AT_ONCE = 4       # of one extension; what comes meanwhile is answered with "busy"

    def __init__(self, settings=None, build=None, on_change=None, on_want=None):
        self._settings = settings or (lambda: {"recall": False})
        self._build = build or (lambda: "")
        self._on_change = on_change or (lambda: None)
        self._on_want = on_want
        self._lock = threading.Condition()
        self._clients = []
        self._last_id = 0
        self._used_before = {}      # browser -> when it was in front last, kept over a reconnect
        self._update_told = {}      # (browser, its build, the wanted one) -> times it was told
        self._strangers = {}        # browser -> when an extension in it last failed to prove itself (monotonic)

    def connected(self) -> bool:
        """Is there an extension that has proven to be Brepper's own?"""
        return bool(self._clients)

    def stranger(self) -> bool:
        """Did an extension try to connect in the last minute or so that does
        not know the secret (loaded from another folder than Brepper's)?"""
        now = time.monotonic()
        with self._lock:
            return any(now - t < STRANGER_S for t in self._strangers.values())

    def wait_connected(self, timeout=5.0) -> bool:
        """Waits for an extension (a browser that was just started)."""
        with self._lock:
            return self._lock.wait_for(lambda: bool(self._clients), timeout)

    def clients(self) -> list:
        """The connected extensions, the one asked first in front."""
        with self._lock:
            return [{"browser": c.browser, "version": c.version, "build": c.build, "since": c.since, "used": c.used}
                    for c in self._ranked()]

    def _ranked(self) -> list:
        """The one in front last comes first, then the one that connected last: by its place in the list, as two can
        connect within one tick of the clock (15 ms on Windows)."""
        return sorted(reversed(self._clients), key=lambda c: c.used, reverse=True)

    def call(self, op, timeout=10, **args) -> dict:
        """Asks the extension in the browser used last and waits for its
        answer. Raises BridgeError with a sentence."""
        with self._lock:
            if not self._clients:
                raise BridgeError(tr("No browser with the Brepper extension is connected."), "offline")
            client = self._ranked()[0]
            self._last_id += 1
            number = self._last_id
            slot = client.waiting[number] = [threading.Event(), None]
        try:
            try:
                client.ws.send(json.dumps({"id": number, "op": op, **args}, ensure_ascii=False))
            except OSError:
                raise BridgeError(tr("The connection to the browser was lost."), "lost") from None
            if not slot[0].wait(timeout):
                raise BridgeError(tr("The browser did not answer in time."), "timeout")
        finally:
            with self._lock:
                client.waiting.pop(number, None)
        answer = slot[1]
        if answer is None:
            raise BridgeError(tr("The connection to the browser was lost."), "lost")
        if answer.get("error"):
            raise BridgeError(tr(str(answer["error"])[:500]), "refused")
        return answer

    def _wanted(self, client, msg):
        """An extension asks something. Its line is read on meanwhile: the answer may need a question of ours (the file of a PDF)."""
        ask = msg.get("ask")
        if self._on_want is None or not isinstance(ask, int) or isinstance(ask, bool):
            return
        with self._lock:
            busy = client.wants >= self.WANTS_AT_ONCE
            client.wants += not busy
        if busy:
            self._tell(client, "answer", ask=ask, error="busy")
            return

        def run():
            try:
                answer = self._on_want(msg)
            except Exception as e:  # noqa: BLE001 — a store that is just being closed …
                core.log.warning("recall: a question of the extension failed (%s)", type(e).__name__)
                answer = {"error": "failed"}
            finally:
                with self._lock:
                    client.wants -= 1
            self._tell(client, "answer", **{**answer, "ask": ask})
        threading.Thread(target=run, daemon=True, name="recall-want").start()

    def _tell(self, client, op, **args):
        """Something the extension is told; its answer does not matter."""
        with self._lock:
            self._last_id += 1
            number = self._last_id
        try:
            client.ws.send(json.dumps({"id": number, "op": op, **args}, ensure_ascii=False))
        except OSError:
            pass            # it is gone; its thread notices

    def push_settings(self, wait=0.0):
        """Tells every connected extension the settings as they are now.
        Returns at once; wait: give it up to so many seconds to get out."""
        def run():
            with self._lock:
                clients = list(self._clients)
            for c in clients:
                self._tell(c, "settings", **self._settings())
                self._offer_update(c)
        if not self._clients:
            return
        t = threading.Thread(target=run, daemon=True, name="recall-settings")
        t.start()
        if wait:
            t.join(wait)

    def _offer_update(self, client):
        """Another build than the one in the extension's folder runs: told
        once per connection, and not again and again when it stays the old one
        (loaded from somewhere else: it would reload for ever)."""
        wanted = str(self._build() or "")
        if not wanted or client.build == wanted or wanted in client.told_update:
            return
        client.told_update.add(wanted)
        key, now = (client.browser, client.build, wanted), time.monotonic()
        told = [t for t in self._update_told.get(key, ()) if now - t < self.UPDATE_WITHIN_S]
        if len(told) < self.UPDATE_TRIES:
            self._update_told[key] = told + [now]
            self._tell(client, "update", build=wanted)

    def _changed(self):
        try:
            self._on_change()
        except Exception:
            core.log.exception("recall: on_change failed")

    @staticmethod
    def _message(ws) -> dict:
        """The next message that is a JSON object; whatever else comes is passed over."""
        while True:
            try:
                msg = json.loads(ws.receive())
            except (ValueError, RecursionError):        # no JSON, or thousands of brackets in each other
                continue
            if isinstance(msg, dict):
                return msg

    def _prove(self, ws, secret, port) -> dict:
        """Brepper and the extension show each other that they know the
        secret, each over a number the other one just made up, so nothing
        overheard before helps, and over the port each of them is on, so
        nobody between them can pass it through from another port. Returns the hello. Closed (NOT_PROVEN) when
        the other side cannot; whatever else it said until then counts for
        nothing."""
        ws.max_message, ws.deadline = MAX_HELLO, time.monotonic() + PROOF_S
        hello = {}
        while hello.get("hello") != "brepper":
            hello = self._message(ws)
        try:
            theirs = hello.get("nonce")
            if not secret or not isinstance(theirs, str) or not _HEX64.fullmatch(theirs):
                ws.close(NOT_PROVEN)
                raise Closed(NOT_PROVEN, "a hello without a nonce")
            ours = secrets.token_hex(32)
            both = f"{port}:{theirs}:{ours}"
            ws.send(json.dumps({"nonce": ours, "proof": proof(secret, f"brepper:{both}".encode())}))
            ws.deadline = time.monotonic() + PROOF_S
            answer = {}
            while "proof" not in answer:
                answer = self._message(ws)
            if not proven(secret, f"extension:{both}".encode(), answer["proof"]):
                ws.close(NOT_PROVEN)
                raise Closed(NOT_PROVEN, "a wrong proof")
        except Closed as e:
            # it also is one when it left because Brepper's proof was wrong to it; not when the line broke (1006)
            # or the browser was closed (1001)
            if secret and e.code not in (1001, 1006):
                self._met_stranger(_Client(ws, hello).browser)
            raise
        ws.believed()
        return hello

    def _met_stranger(self, browser):
        new, now = not self.stranger(), time.monotonic()
        with self._lock:
            self._strangers = {b: t for b, t in self._strangers.items() if now - t < STRANGER_S}
            if len(self._strangers) < 20:           # the name is only what somebody says
                self._strangers[browser] = now
        if new:
            core.log.warning("recall: an extension that does not know this Brepper's key tried to connect")
            self._changed()

    def serve(self, ws, secret=b"", port=PORT):
        """One extension's connection, from its hello to its end (runs in the
        server's thread for it). Without the right proof it never becomes a
        client: it is told no settings, asked nothing and not listened to."""
        client, code = None, 1006
        try:
            hello = self._prove(ws, secret, port)
            client = _Client(ws, hello)
            client.secret = secret
            with self._lock:
                client.used = self._used_before.get(client.browser, 0.0)
                self._strangers.pop(client.browser, None)
                self._clients.append(client)
                self._lock.notify_all()
            core.log.info("recall: extension connected (%s, version %s, build %s)",
                          client.browser or "?", client.version or "?", client.build or "?")
            if hello.get("focus") is True:
                self._in_front(client)
            self._tell(client, "settings", **self._settings())
            self._offer_update(client)
            self._changed()
            while True:
                msg = self._message(ws)
                if msg.get("focus") is True:
                    self._in_front(client)
                if isinstance(msg.get("want"), str):
                    self._wanted(client, msg)
                    continue
                number = msg.get("id")
                if isinstance(number, int) and not isinstance(number, bool):
                    with self._lock:
                        slot = client.waiting.get(number)
                        if slot:
                            slot[1] = {k: v for k, v in msg.items() if k != "id"}
                            slot[0].set()
        except Closed as e:
            code = e.code
        except OSError:
            pass                        # it went while it was told something
        finally:
            if client is not None:
                with self._lock:
                    if client in self._clients:
                        self._clients.remove(client)
                    for slot in client.waiting.values():
                        slot[0].set()           # whoever waits learns it at once
                core.log.info("recall: extension disconnected (%s, code %s)", client.browser or "?", code)
                self._changed()

    def _in_front(self, client):
        with self._lock:
            # later than every other one, also within one tick of the clock (15 ms on Windows) or after it was set back
            latest = max(self._used_before.values(), default=0.0)
            client.used = self._used_before[client.browser] = max(time.time(), latest + 1e-4)

    def drop_outdated(self, secret):
        """pair.json was made anew while an extension was connected: what it sends is refused from then on, so its
        line is ended; it reads the file again when it connects again. Nobody who knows the secret is touched."""
        with self._lock:
            clients = [c for c in self._clients if secret and c.secret != secret]
        for c in clients:
            c.ws.close(1001)

    def drop_all(self):
        """Ends every connection (the server stops)."""
        with self._lock:
            clients = list(self._clients)
        for c in clients:
            c.ws.close(1001)


# --- the server ----------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    server_version = "brepper"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = IDLE_S                    # nothing at all for so long; the deadlines below end what trickles in
    disable_nagle_algorithm = True

    def log_message(self, fmt, *args):
        pass                            # addresses of pages never come here, but nobody needs a line per batch either

    def setup(self):
        super().setup()
        self.server.deadline(self.connection, FIRST_REQUEST_S)

    def finish(self):
        try:
            super().finish()
        except OSError:
            pass

    def parse_request(self):
        self.server.deadline(self.connection, HEADERS_S)
        return super().parse_request()

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionError, TimeoutError, ValueError):
            self.close_connection = True    # the other side went, or the server ended it
        if not self.close_connection:
            self.server.deadline(self.connection, IDLE_S)

    # -- answers
    def _send(self, status, body=b"", ctype=None, close=False):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if ctype:
            self.send_header("Content-Type", ctype)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _refuse(self, status):
        self._send(status, close=True)      # closed: a body that was not read would be taken for the next request

    def _host_ok(self):
        return (self.headers.get("Host") or "").lower() in self.server.own_hosts

    def _origin_ok(self):
        return (self.headers.get("Origin") or "") in self.server.origins

    # -- requests
    def do_GET(self):
        if not self._host_ok():
            return self._refuse(421)
        path = urlsplit(self.path).path
        if path == "/hello":
            body = json.dumps({"brepper": self.server.app_version}).encode("utf-8")
            return self._send(200, body, "application/json; charset=utf-8")
        if path == "/bridge" and self.command == "GET":
            return self._bridge()
        return self._refuse(404)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._host_ok():
            return self._refuse(421)
        if urlsplit(self.path).path != "/ingest":
            return self._refuse(404)
        if not self._origin_ok():
            return self._refuse(403)
        given = self.headers.get("X-Brepper-Proof") or ""
        if not _HEX64.fullmatch(given):
            return self._refuse(401)                    # before a byte of the body is read
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self._refuse(415)
        length = self.headers.get("Content-Length") or ""
        if not length.isascii() or not length.isdigit() or self.headers.get("Transfer-Encoding"):
            return self._refuse(411)
        length = int(length)
        if length > MAX_BODY:
            return self._refuse(413)
        self.server.deadline(self.connection, 20 + length / 1e6)
        body = self.rfile.read(length)
        if len(body) < length:
            self.close_connection = True
            return None
        secret = self.server.secret()
        if not proven(secret, body, given):
            self.server.service.bridge.drop_outdated(secret)
            return self._refuse(401)
        try:
            batch = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            return self._refuse(400)
        self.server.deadline(self.connection, None)     # what follows is our own work
        try:
            taken = self.server.service.take(batch)
        except Exception as e:                          # never page text in the log: only what kind of fault
            core.log.warning("recall: a batch could not be stored (%s)", type(e).__name__)
            taken = False
        return self._send(204 if taken else 503)        # 503: the extension keeps it and comes again

    def _bridge(self):
        h = self.headers
        if not self._origin_ok():
            return self._refuse(403)
        key = (h.get("Sec-WebSocket-Key") or "").strip()
        try:
            key_ok = len(base64.b64decode(key, validate=True)) == 16
        except ValueError:
            key_ok = False
        if ((h.get("Upgrade") or "").lower() != "websocket"
                or "upgrade" not in [p.strip().lower() for p in (h.get("Connection") or "").split(",")] or not key_ok):
            return self._refuse(400)
        if (h.get("Sec-WebSocket-Version") or "").strip() != "13":
            self.send_response(426)
            self.send_header("Sec-WebSocket-Version", "13")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return None
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept_key(key))
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        self.server.deadline(self.connection, None)
        self.server.service.bridge.serve(WebSocket(self.connection), self.server.secret(), self.server.server_port)
        return None

    def _no(self):
        return self._refuse(405)

    do_PUT = do_DELETE = do_OPTIONS = do_PATCH = _no


class _Http(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32
    # On Windows SO_REUSEADDR lets a second program take a port that is in
    # use, and either of them then gets the connections. There the port is
    # taken for this program alone; elsewhere the option only skips the wait
    # after a restart.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port, service, ids, secret):
        self.service = service
        self._secret = secret
        self.origins = {f"chrome-extension://{i}" for i in ids}
        self.app_version = _app_version()
        self._deadlines = {}            # connection -> when it has to be done (time.monotonic) or None
        self._conn_lock = threading.Lock()
        super().__init__(("127.0.0.1", port), _Handler)
        port = self.server_address[1]
        self.own_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # HTTPServer.server_bind would look up this computer's full name: seconds on some networks.
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def secret(self) -> bytes:
        """The pair's secret as it is now, b"" when there is none: then nobody is believed."""
        if not callable(self._secret):
            return self._secret or b""
        try:
            return self._secret()
        except OSError as e:
            core.log.warning("recall: the key for the browser extension cannot be read (%s)", type(e).__name__)
            return b""

    def deadline(self, conn, seconds):
        with self._conn_lock:
            self._deadlines[conn] = None if seconds is None else time.monotonic() + seconds

    def process_request(self, request, client_address):
        with self._conn_lock:
            full = len(self._deadlines) >= MAX_CONNECTIONS
        if full:
            self.shutdown_request(request)
            return
        self.deadline(request, FIRST_REQUEST_S)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        with self._conn_lock:
            self._deadlines.pop(request, None)
        super().shutdown_request(request)

    def service_actions(self):
        """Between two looks for new connections: ends those whose time is up
        (a request that trickles in byte by byte never runs into a timeout)."""
        now = time.monotonic()
        with self._conn_lock:
            late = [c for c, t in self._deadlines.items() if t is not None and t < now]
        self._end(late)

    def end_all(self):
        with self._conn_lock:
            conns = list(self._deadlines)
        self._end(conns)

    @staticmethod
    def _end(conns):
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def handle_error(self, request, client_address):
        kind = sys.exc_info()[0]
        if kind is not None and not issubclass(kind, (ConnectionError, TimeoutError)):
            core.log.warning("recall: a request failed (%s)", kind.__name__)


def _app_version():
    import updater
    return updater.current_version()


class RecallServer:
    """service: an object with take(batch) -> bool (stored? False: 503, the
    extension keeps the batch) and bridge (a Bridge). ids: the extensions that
    may talk to it; more than Brepper's own only in tests. secret: the pair's
    32 bytes, or a function that gives them (looked at anew for every
    connection and batch: the file may have been made anew meanwhile); without
    it nobody is believed."""

    def __init__(self, service, port=PORT, ids=(EXTENSION_ID,), secret=b""):
        self.service = service
        self.port = port
        self.ids = tuple(ids)
        self.secret = secret
        self.error = ""
        self._http = None
        self._thread = None

    @property
    def running(self) -> bool:
        return self._http is not None

    def start(self) -> bool:
        """True when it listens. False with .error, a sentence, when it cannot;
        it may be tried again. port 0 takes any free port (see .port then)."""
        if self._http is not None:
            return True
        try:
            port = int(self.port)
            if not 0 <= port <= 65535:
                raise ValueError(port)
            http = _Http(port, self.service, self.ids, self.secret)
        except (OSError, ValueError) as e:
            self.error = tr("Port {port} on this computer is in use by another program, so the browser extension cannot "
                            "reach Brepper. Close that program or choose another port in the settings.", port=self.port)
            core.log.warning("recall: cannot listen on port %s (%s)", self.port, e)
            return False
        self.error = ""
        self.port = http.server_address[1]
        self._http = http
        self._thread = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": STOP_LOOK_S}, daemon=True,
                                        name="recall-server")
        self._thread.start()
        core.log.info("recall: listening on 127.0.0.1:%s", self.port)
        return True

    def stop(self):
        """Ends the server and its connections; returns within about a second."""
        http, self._http = self._http, None
        if http is None:
            return
        http.shutdown()
        http.server_close()             # the port is free again
        self.service.bridge.drop_all()
        http.end_all()
        self._thread.join(2)
        core.log.info("recall: server stopped")


# --- on its own, for tests -----------------------------------------------------------

class Receiver:
    """Store and bridge with Recall on, without the rest of Brepper."""

    def __init__(self, store, settings=None):
        self.store = store
        self.settings = {"recall": True, "paused": False, "typed": True, "secretPages": True, "categories": {},
                         "blocklist": [], **(settings or {})}
        self.bridge = Bridge(lambda: self.settings)

    def take(self, batch) -> bool:
        if not self.settings["recall"] or self.settings["paused"]:
            return False
        self.store.ingest(batch)
        return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Brepper's Recall receiver and browser bridge alone (127.0.0.1 only)")
    ap.add_argument("--db", required=True, help="the SQLite file")
    ap.add_argument("--port", type=int, default=PORT, help="0 takes a free one")
    ap.add_argument("--allow-id", action="append", default=[], help="a further extension id that may connect (tests)")
    who = ap.add_mutually_exclusive_group()
    who.add_argument("--pair", metavar="FILE", help="the pair.json in the folder the extension was loaded from; made when "
                                                    "there is none")
    who.add_argument("--secret", metavar="HEX", help="the secret itself, 64 hex digits. Without --pair and --secret one is "
                                                     "made up and stands in the first line")
    ap.add_argument("--stdin", action="store_true",
                    help='each line read is a question as JSON, each answer one line: {"op": "tabs"} goes to the '
                         'extension, {"search": "words", …} and {"stats": true} to the store, {"settings": {…}} changes them')
    a = ap.parse_args(argv)
    if a.secret and not _HEX64.fullmatch(a.secret):
        ap.error("--secret: 64 hex digits, lower case")
    made_up = {} if a.pair or a.secret else {"secret": secrets.token_hex(32)}
    secret = (lambda: pair_secret(a.pair)) if a.pair else bytes.fromhex(a.secret or made_up["secret"])
    if a.pair:
        pair_secret(a.pair)
    import recall_store
    store = recall_store.RecallStore(a.db)
    service = Receiver(store)
    server = RecallServer(service, a.port, (EXTENSION_ID, *a.allow_id), secret)
    if not server.start():
        print(server.error, file=sys.stderr, flush=True)
        store.close()
        return 1
    print(json.dumps({"port": server.port, "db": str(a.db), **made_up}), flush=True)

    def answer(q):
        if "op" in q:
            return service.bridge.call(**q)
        if "search" in q:
            return store.search(q.pop("search"), **q)
        if "settings" in q:
            service.settings.update(q["settings"])
            service.bridge.push_settings()
            return service.settings
        if "clients" in q:
            return {"clients": service.bridge.clients(), "stranger": service.bridge.stranger()}
        return store.stats()
    try:
        if a.stdin:
            for line in sys.stdin:
                if line.strip():
                    try:
                        out = answer(json.loads(line))
                    except Exception as e:
                        out = {"error": f"{type(e).__name__}: {e}"}
                    print(json.dumps(out), flush=True)
        else:
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        pass
    server.stop()
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
