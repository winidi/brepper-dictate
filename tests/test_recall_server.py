"""The line to the browser extension: who may talk to it and how both sides
prove it, the WebSocket by the letter of RFC 6455, questions and answers, and
that nothing in it can hang."""
import base64
import hashlib
import hmac
import http.client
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import recall_server as rs

ORIGIN = f"chrome-extension://{rs.EXTENSION_ID}"
# the key of the manifest that "Brepper Do it" 0.1.0 was published with, and the merged extension keeps
KEY = ("MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAndCxDGBKNAifCh0HALf1iBo4+KSC/qfT0r5/hlu0UNFujaPm5N/5Ytpb9wsfZQJDrQ1BN7"
       "ISeJskYthtPvOKy7wpIVxIscKStogUxqlynvWB+NibIdFETiboh3aptx/YxBD3QY1P43IMek8vHOzzVu/bjLm9cF68Nm9aAt2IpgH0S6gtRkYBoXnqaEaB"
       "mA088NnlgxyioyPXCeQ8TveWDbnzQg9ZxYCDnIHl2OdOqwZ09gLFl2PwzlhK/d+ddlw0DRCBTHSqUzL+C5jIKF3/gvp1rod0+Tc2/NlAElVO7h9Dwm7Rir3"
       "MNUZXV8UWnAr76sg5jNHt3ZbZxamA/zZTjQIDAQAB")


SECRET = bytes(range(32))


def by(secret, text):
    """A proof, reckoned here and not with the server's own function."""
    return hmac.new(secret, text if isinstance(text, bytes) else text.encode(), hashlib.sha256).hexdigest()


class Service:
    def __init__(self):
        self.batches, self.on, self.fails = [], True, False
        self.settings = {"recall": True}
        self.changes = 0
        self.build = ""
        self.bridge = rs.Bridge(lambda: dict(self.settings), lambda: self.build, self._change)

    def _change(self):
        self.changes += 1

    def take(self, batch):
        if self.fails:
            raise OSError("disk")
        if self.on:
            self.batches.append(batch)
        return self.on


@pytest.fixture
def service():
    return Service()


@pytest.fixture(autouse=True)
def quick_stops(monkeypatch):
    monkeypatch.setattr(rs, "STOP_LOOK_S", 0.01)


@pytest.fixture
def server(service):
    s = rs.RecallServer(service, 0, secret=SECRET)
    assert s.start(), s.error
    yield s
    s.stop()


def ask(server, method, path, body=None, secret=SECRET, **headers):
    if path == "/ingest" and "X_Brepper_Proof" not in headers:
        headers["X_Brepper_Proof"] = by(secret, body or b"")
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    c.putrequest(method, path, skip_host="Host" in headers, skip_accept_encoding=True)
    if body is not None and "Content_Length" not in headers:
        c.putheader("Content-Length", str(len(body)))
    for k, v in headers.items():
        if v is not None:
            c.putheader(k.replace("_", "-"), v)
    c.endheaders(body)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data, r


BATCH = json.dumps({"session": {"sid": "s"}, "blocks": []}).encode()
JSON = {"Content_Type": "application/json", "Origin": ORIGIN}


class Ws:
    """A client that can also be rude. hello: with it the client proves who it is, as the extension does."""

    def __init__(self, port, origin=ORIGIN, path="/bridge", hello=None, secret=SECRET, meant=None, **headers):
        self.port = meant or port           # the port the extension believes to be on
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.key = base64.b64encode(os.urandom(16)).decode()
        h = {"Host": f"127.0.0.1:{port}", "Upgrade": "websocket", "Connection": "keep-alive, Upgrade",
             "Sec-WebSocket-Key": self.key, "Sec-WebSocket-Version": "13", "Origin": origin, **headers}
        self.s.sendall((f"GET {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items() if v) + "\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            got = self.s.recv(1)
            if not got:
                break
            head += got
        self.head = head.decode("latin-1")
        self.status = int(self.head.split()[1]) if head else 0
        if hello is not None:
            self.nonce = os.urandom(32).hex()
            self.hello(nonce=self.nonce, **hello)
            self.prove(secret)

    def hello(self, **more):
        self.send(json.dumps({"hello": "brepper", "version": "1.0.0", "build": "12", "browser": "Brave", **more}))

    def prove(self, secret=SECRET):
        got = self.json()
        assert set(got) == {"nonce", "proof"} and len(got["nonce"]) == 64
        both = f"{self.port}:{self.nonce}:{got['nonce']}"
        self.brepper_proved = got["proof"] == by(secret, "brepper:" + both)
        assert self.brepper_proved or secret != SECRET or self.port != self.s.getpeername()[1]
        self.proof = by(secret, "extension:" + both)
        self.send(json.dumps({"proof": self.proof}))

    def frame(self, op, data=b"", fin=True, mask=True, rsv=0, length=None):
        n = len(data) if length is None else length
        b1 = 0x80 if mask else 0
        head = bytes([(0x80 if fin else 0) | rsv | op])
        head += bytes([b1 | n]) if n < 126 else bytes([b1 | 126]) + struct.pack("!H", n) if n < 65536 else \
            bytes([b1 | 127]) + struct.pack("!Q", n)
        if mask:
            m = os.urandom(4)
            data = m + bytes(c ^ m[i % 4] for i, c in enumerate(data))
        self.s.sendall(head + data)

    def send(self, text):
        self.frame(1, text.encode())

    def _n(self, n):
        out = b""
        while len(out) < n:
            got = self.s.recv(n - len(out))
            if not got:
                raise EOFError
            out += got
        return out

    def get(self):
        """(op, data) of the next frame; (None, None) at the end of the connection."""
        try:
            b0, b1 = self._n(2)
            n = b1 & 0x7F
            assert not b1 & 0x80, "a server does not mask"
            if n == 126:
                n = struct.unpack("!H", self._n(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._n(8))[0]
            return b0 & 0x0F, self._n(n)
        except (EOFError, ConnectionError):
            return None, None

    def json(self):
        op, data = self.get()
        assert op == 1, (op, data)
        return json.loads(data)

    def close_code(self):
        while True:
            op, data = self.get()
            if op is None:
                return None
            if op == 8:
                return struct.unpack("!H", data[:2])[0]

    def close(self):
        self.s.close()


def until(what, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return False


# --- who may talk to it --------------------------------------------------------------

def test_the_id_is_the_one_the_browser_makes_of_the_manifests_key():
    assert rs.extension_id(KEY) == rs.EXTENSION_ID
    manifest = Path(rs.__file__).parent / "browser-extension" / "manifest.json"
    if manifest.exists():
        assert rs.extension_id(json.loads(manifest.read_text(encoding="utf-8"))["key"]) == rs.EXTENSION_ID


def test_a_batch_arrives_and_is_answered_204(server, service):
    status, body, r = ask(server, "POST", "/ingest", BATCH, **JSON)
    assert (status, body) == (204, b"") and service.batches == [json.loads(BATCH)]
    assert "Content-Length" not in r.headers


def test_503_while_recall_is_off_and_when_storing_fails(server, service):
    service.on = False
    assert ask(server, "POST", "/ingest", BATCH, **JSON)[0] == 503
    service.on, service.fails = True, True
    assert ask(server, "POST", "/ingest", BATCH, **JSON)[0] == 503


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "chrome-extension://" + "a" * 32, "", ORIGIN + ".evil", ORIGIN + "/"])
def test_only_our_extension_may_post_or_connect(server, service, origin):
    assert ask(server, "POST", "/ingest", BATCH, Content_Type="application/json", **({"Origin": origin} if origin else {}))[0] == 403
    assert Ws(server.port, origin=origin).status == 403
    assert not service.batches and not service.bridge.connected()


@pytest.mark.parametrize("host", ["evil.example:{p}", "127.0.0.1", "127.0.0.1:1", "localhost.evil:{p}", "[::1]:{p}"])
def test_a_page_that_points_its_name_here_gets_nothing(server, service, host):
    host = host.format(p=server.port)
    assert ask(server, "GET", "/hello", Host=host)[0] == 421
    assert ask(server, "POST", "/ingest", BATCH, Host=host, **JSON)[0] == 421
    assert Ws(server.port, Host=host).status == 421
    assert not service.batches


def test_nothing_else_is_there(server):
    status, body, r = ask(server, "GET", "/hello")
    assert status == 200 and set(json.loads(body)) == {"brepper"} and "Access-Control-Allow-Origin" not in r.headers
    assert ask(server, "GET", "/hello", Host=f"localhost:{server.port}")[0] == 200
    for path in ("/", "/api/search?q=a", "/api/stats", "/ingest", "/hello/", "/../recall.sqlite"):
        assert ask(server, "GET", path)[:2] == (404, b"")
    for method in ("PUT", "DELETE", "OPTIONS", "PATCH"):
        assert ask(server, method, "/ingest", Origin=ORIGIN)[0] == 405
    assert ask(server, "POST", "/hello", BATCH, **JSON)[0] == 404


@pytest.mark.parametrize("body,headers,status", [
    (b"{", {}, 400), (b"\xff", {}, 400), (b"[" * 100000, {}, 400),
    (BATCH, {"Content_Type": "text/plain"}, 415),
    (None, {"Content_Length": "x"}, 411), (None, {"Content_Length": "-1"}, 411),
    (None, {"Content_Length": str(rs.MAX_BODY + 1)}, 413),
    (None, {"Transfer_Encoding": "chunked"}, 411)])
def test_a_broken_request_is_refused(server, service, body, headers, status):
    assert ask(server, "POST", "/ingest", body, **{**JSON, **headers})[0] == status
    assert not service.batches
    assert ask(server, "GET", "/hello")[0] == 200


def test_a_request_that_trickles_in_is_ended(service, monkeypatch):
    monkeypatch.setattr(rs, "FIRST_REQUEST_S", 0.3)
    monkeypatch.setattr(rs, "HEADERS_S", 0.3)
    server = rs.RecallServer(service, 0, secret=SECRET)
    assert server.start()
    try:
        s = socket.create_connection(("127.0.0.1", server.port), timeout=5)
        start = time.monotonic()
        ended = False
        for ch in b"GET /hello HTTP/1.1\r\nHost: " + b"a" * 1000:
            try:
                s.sendall(bytes([ch]))
                s.settimeout(0.02)
                if s.recv(1) == b"":
                    ended = True
                    break
            except TimeoutError:
                continue
            except ConnectionError:
                ended = True
                break
        assert ended and time.monotonic() - start < 3
    finally:
        server.stop()


def test_too_many_connections_do_not_pile_up(server, monkeypatch):
    monkeypatch.setattr(rs, "MAX_CONNECTIONS", 5)
    idle = [socket.create_connection(("127.0.0.1", server.port), timeout=2) for _ in range(12)]
    assert until(lambda: len(server._http._deadlines) >= 5)
    time.sleep(0.2)
    assert len(server._http._deadlines) == 5
    for s in idle:
        s.close()
    assert until(lambda: not server._http._deadlines)
    assert ask(server, "GET", "/hello")[0] == 200


# --- the pair ------------------------------------------------------------------------

def refused(service, ws):
    """It is sent away, was told nothing but Brepper's own proof, and never counted."""
    said = []
    while True:
        op, data = ws.get()
        if op != 1:
            break
        said.append(set(json.loads(data)))
    assert op == 8 and struct.unpack("!H", data[:2])[0] == 4401
    assert all(s == {"nonce", "proof"} for s in said) and len(said) <= 1
    assert not service.bridge.connected() and service.bridge.clients() == []
    ws.close()
    return True


def test_the_proofs_are_the_ones_of_the_contract():
    # the first example of RFC 4231
    assert rs.proof(bytes.fromhex("0b" * 20), b"Hi There") == "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"
    assert not rs.proven(b"", b"x", rs.proof(b"", b"x"))
    for odd in (None, 5, [], "", "ü", rs.proof(SECRET, b"x").upper()):
        assert not rs.proven(SECRET, b"x", odd)


def test_who_knows_the_secret_is_a_client_and_only_then(server, service):
    ws = Ws(server.port)
    ws.nonce = os.urandom(32).hex()
    ws.hello(nonce=ws.nonce, focus=True)
    ws.send('{"focus": true}')
    time.sleep(0.1)
    assert not service.bridge.connected() and service.changes == 0 and service.bridge.clients() == []
    with pytest.raises(rs.BridgeError):
        service.bridge.call("tabs")
    service.bridge.push_settings()
    ws.prove()                          # the next thing it hears is the proof, no settings
    assert ws.json()["op"] == "settings" and service.bridge.wait_connected(2) and not service.bridge.stranger()
    ws.close()


@pytest.mark.parametrize("hello", [{}, {"nonce": None}, {"nonce": 5}, {"nonce": ""}, {"nonce": "ab" * 31}, {"nonce": "AB" * 32},
                                   {"nonce": "ab" * 32 + "\n"}, {"nonce": "x:" * 32}])
def test_a_hello_without_a_nonce(server, service, hello):
    ws = Ws(server.port)
    ws.hello(**hello)
    assert refused(service, ws)
    assert until(service.bridge.stranger) and until(lambda: service.changes == 1)


def test_a_wrong_secret(server, service, monkeypatch):
    for i in range(3):
        ws = Ws(server.port)
        ws.hello(nonce="1" * 64)
        n2 = ws.json()["nonce"]
        ws.send(json.dumps({"proof": by(b"\x01" * 32, f"extension:{'1' * 64}:{n2}")}))
        assert refused(service, ws)
    assert until(service.bridge.stranger)
    time.sleep(0.05)
    assert service.changes == 1                         # said once, not at each of its attempts
    monkeypatch.setattr(rs, "STRANGER_S", 0)
    assert not service.bridge.stranger()


def test_the_right_one_ends_the_talk_of_a_stranger_in_the_same_browser(server, service):
    for browser in ("Brave", "Edge"):
        ws = Ws(server.port)
        ws.hello(browser=browser)
        assert refused(service, ws)
    assert until(lambda: len(service.bridge._strangers) == 2)
    a = Ws(server.port, hello={})
    assert a.json()["op"] == "settings" and service.bridge.stranger()       # the one in Edge is still there
    b = Ws(server.port, hello={"browser": "Edge"})
    assert b.json()["op"] == "settings" and not service.bridge.stranger()


def test_an_extension_that_does_not_believe_brepper_is_a_stranger_too(server, service):
    ws = Ws(server.port)
    ws.hello(nonce="2" * 64)
    ws.json()
    ws.frame(8, struct.pack("!H", 1000))                # its pair.json is another one: it leaves without a proof
    assert until(service.bridge.stranger) and not service.bridge.connected()


@pytest.mark.parametrize("end", [lambda ws: ws.close(), lambda ws: ws.frame(8, struct.pack("!H", 1001))])
def test_a_browser_that_is_closed_in_between_is_no_stranger(server, service, end):
    ws = Ws(server.port)
    ws.hello(nonce="2" * 64)
    ws.json()
    end(ws)
    assert until(lambda: not server._http._deadlines) and not service.bridge.stranger()


@pytest.mark.parametrize("what", ["the proof of the connection before", "Brepper's own proof", "no text", "in capitals"])
def test_a_proof_that_was_overheard_is_worth_nothing(server, service, what):
    seen = Ws(server.port, hello={})
    seen.json()
    seen.close()
    assert until(lambda: not service.bridge.connected())
    ws = Ws(server.port)
    ws.hello(nonce=seen.nonce)                          # the same nonce as then: Brepper's is another one
    got = ws.json()
    both = f"{server.port}:{seen.nonce}:{got['nonce']}"
    ws.send(json.dumps({"proof": {"the proof of the connection before": seen.proof, "Brepper's own proof": got["proof"],
                                  "no text": [by(SECRET, "extension:" + both)],
                                  "in capitals": by(SECRET, "extension:" + both).upper()}[what]}))
    assert refused(service, ws) and until(service.bridge.stranger)


def test_a_handshake_passed_through_from_another_port_is_worth_nothing(server, service):
    """Somebody holds the usual port and hands every word on to Brepper on another one."""
    ws = Ws(server.port, hello={}, meant=server.port + 1)
    assert not ws.brepper_proved                        # the extension would leave here already
    assert refused(service, ws) and until(service.bridge.stranger)


def test_silence_after_the_hello_and_before_it(server, service, monkeypatch):
    monkeypatch.setattr(rs, "PROOF_S", 0.3)
    mute = Ws(server.port)
    assert refused(service, mute) and not service.bridge.stranger()     # it never said it was an extension
    start = time.monotonic()
    half = Ws(server.port)
    half.hello(nonce="3" * 64)
    half.send('{"id": 1}')
    chatty = Ws(server.port)

    def chat():                                         # talking all the time is no proof either
        try:
            while True:
                chatty.send('{"ping": 1}')
                time.sleep(0.02)
        except OSError:
            pass
    threading.Thread(target=chat, daemon=True).start()
    assert refused(service, half) and until(service.bridge.stranger)
    assert chatty.close_code() in (4401, None) and time.monotonic() - start < 3
    monkeypatch.undo()
    ws = Ws(server.port, hello={})                      # afterwards nobody is in a hurry
    ws.json()
    time.sleep(0.4)
    assert service.bridge.connected()


def test_a_stranger_cannot_send_much(server, service):
    ws = Ws(server.port)
    ws.frame(1, b"", length=rs.MAX_HELLO + 1)
    assert ws.close_code() == 1009


def test_without_a_secret_nobody_is_believed(service):
    def cannot():
        raise PermissionError(13, "in use")
    for secret in (b"", None, cannot):
        s = rs.RecallServer(service, 0, secret=secret)
        assert s.start()
        ws = Ws(s.port)
        ws.nonce = "4" * 64
        ws.hello(nonce=ws.nonce)
        assert refused(service, ws)
        assert ask(s, "POST", "/ingest", BATCH, secret=b"", **JSON)[0] == 401 and not service.batches
        s.stop()


@pytest.mark.parametrize("given", [None, "", "x", "0" * 64, by(b"\x01" * 32, BATCH), by(SECRET, BATCH + b" "), by(SECRET, BATCH).upper(),
                                   by(SECRET, BATCH) + "0", "\xfc" * 64])
def test_a_forged_batch(server, service, given):
    assert ask(server, "POST", "/ingest", BATCH, X_Brepper_Proof=given, **JSON)[0] == 401
    assert not service.batches
    assert ask(server, "POST", "/ingest", BATCH, **JSON)[0] == 204 and len(service.batches) == 1


def test_the_proof_of_one_batch_is_none_for_another(server, service):
    other = BATCH.replace(b'"s"', b'"t"')
    assert ask(server, "POST", "/ingest", other, X_Brepper_Proof=by(SECRET, BATCH), **JSON)[0] == 401
    # what Brepper signs on the bridge for anybody who asks is no batch
    ws = Ws(server.port)
    ws.hello(nonce="5" * 64)
    got = ws.json()
    signed = f"brepper:{server.port}:{'5' * 64}:{got['nonce']}".encode()
    assert ask(server, "POST", "/ingest", signed, X_Brepper_Proof=got["proof"], **JSON)[0] == 400 and not service.batches


def test_the_file_of_the_pair(tmp_path, monkeypatch):
    path = tmp_path / "ext" / "pair.json"
    secret = rs.pair_secret(path)
    assert len(secret) == 32 and json.loads(path.read_text()) == {"secret": secret.hex()} and os.listdir(path.parent) == ["pair.json"]
    assert rs.pair_secret(path) == secret
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
    for damaged in (b"", b"{", b"[]", b"[" * 5000, b"\xff\xfe", b'{"secret": 5}', b'{"secret": "ab"}', b'{"secret": "' + b"g" * 64 + b'"}'):
        path.write_bytes(damaged)
        new = rs.pair_secret(path)
        assert len(new) == 32 and new != secret and rs.pair_secret(path) == new
        secret = new
    # one that somebody reads just now is not replaced
    before = path.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(rs.time, "sleep", lambda s: None)
        m.setattr("builtins.open", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "in use")))
        with pytest.raises(PermissionError):
            rs.pair_secret(path)
    assert path.read_bytes() == before
    # and one that cannot be written leaves nothing behind
    path.unlink()
    with monkeypatch.context() as m:
        m.setattr(rs.time, "sleep", lambda s: None)
        m.setattr(rs.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "in use")))
        with pytest.raises(PermissionError):
            rs.pair_secret(path)
    assert os.listdir(path.parent) == []


def test_the_secret_is_looked_at_anew(service, tmp_path):
    """The folder was deleted and made again while Brepper runs."""
    path = tmp_path / "pair.json"
    s = rs.RecallServer(service, 0, secret=lambda: rs.pair_secret(path))
    assert s.start()
    first = rs.pair_secret(path)
    early = Ws(s.port, hello={}, secret=first)
    assert service.bridge.wait_connected(2)
    path.unlink()
    second = rs.pair_secret(path)
    old = service.bridge.clients()
    assert second != first and ask(s, "POST", "/ingest", BATCH, secret=first, **JSON)[0] == 401
    assert old and early.json()["op"] == "settings" and early.close_code() == 1001      # it comes again and reads the file again
    assert until(lambda: not service.bridge.connected()) and not service.bridge.stranger()
    ws = Ws(s.port, hello={}, secret=second)
    assert ws.json()["op"] == "settings" and ask(s, "POST", "/ingest", BATCH, secret=second, **JSON)[0] == 204
    assert ask(s, "POST", "/ingest", BATCH, secret=first, **JSON)[0] == 401 and service.bridge.connected()   # a forger ends nobody
    s.stop()


def run_alone(tmp_path, *args):
    env = {**os.environ, "LOCALAPPDATA": str(tmp_path), "APPDATA": str(tmp_path), "HOME": str(tmp_path)}
    p = subprocess.Popen([sys.executable, rs.__file__, "--db", str(tmp_path / "r.sqlite"), "--port", "0", "--stdin", *args],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    return p, json.loads(p.stdout.readline())


@pytest.mark.parametrize("how", ["--pair", "--secret", ""])
def test_the_command_line(tmp_path, how):
    pair = tmp_path / "extension" / "pair.json"
    p, said = run_alone(tmp_path, *{"--pair": ("--pair", str(pair)), "--secret": ("--secret", SECRET.hex())}.get(how, ()))
    try:
        secret = bytes.fromhex(json.loads(pair.read_text())["secret"] if how == "--pair" else said.get("secret") or SECRET.hex())
        assert ("secret" in said) == (how == "")
        ws = Ws(said["port"], hello={}, secret=secret)
        assert ws.json()["op"] == "settings"
        p.stdin.write('{"clients": 1}\n')
        p.stdin.flush()
        got = json.loads(p.stdout.readline())
        assert len(got["clients"]) == 1 and got["stranger"] is False
        ws.close()
        p.communicate(timeout=10)
    finally:
        p.kill()


# --- starting and stopping -----------------------------------------------------------

def test_a_port_in_use_gives_a_sentence_and_may_be_tried_again(service):
    other = socket.socket()
    if os.name == "nt":
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # as Python's own http.server does
    other.bind(("127.0.0.1", 0))
    other.listen()
    port = other.getsockname()[1]
    server = rs.RecallServer(service, port)
    assert server.start() is False and str(port) in server.error and not server.running
    other.close()
    assert until(lambda: server.start(), 5) and server.error == "" and ask(server, "GET", "/hello")[0] == 200
    # nobody takes the port away while it listens
    thief = socket.socket()
    if os.name == "nt":
        thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    with pytest.raises(OSError):
        thief.bind(("127.0.0.1", port))
    thief.close()
    server.stop()
    assert rs.RecallServer(service, 70000).start() is False


def test_stop_is_quick_with_clients_and_the_port_is_free_again(service):
    server = rs.RecallServer(service, 0, secret=SECRET)
    assert server.start()
    clients = [Ws(server.port, hello={}) for _ in range(3)]
    idle = socket.create_connection(("127.0.0.1", server.port))
    assert until(lambda: len(service.bridge.clients()) == 3)
    start = time.monotonic()
    server.stop()
    assert time.monotonic() - start < 1.5
    assert clients[0].json()["op"] == "settings" and clients[0].close_code() == 1001
    assert until(lambda: not service.bridge.connected())
    again = rs.RecallServer(service, server.port)
    assert until(again.start, 3), again.error
    again.stop()
    server.stop()
    idle.close()


# --- the WebSocket -------------------------------------------------------------------

def test_stop_does_not_wait_for_a_browser_that_takes_nothing(server, service):
    w = Ws(server.port, hello={})
    assert w.json()["op"] == "settings" and until(service.bridge.connected)
    sock = service.bridge._clients[0].ws.sock
    sock.settimeout(0.05)
    for size in (65536, 1):             # until not one more byte fits
        with pytest.raises(TimeoutError):
            while True:
                sock.send(b"x" * size)
    began = time.monotonic()
    server.stop()
    assert time.monotonic() - began < 3
    w.close()


def test_the_handshake_of_the_rfc():
    assert rs.accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


def test_connecting(server):
    ws = Ws(server.port)
    assert ws.status == 101 and rs.accept_key(ws.key) in ws.head
    assert Ws(server.port, **{"Sec-WebSocket-Version": "8"}).status == 426
    assert Ws(server.port, **{"Sec-WebSocket-Key": "short"}).status == 400
    assert Ws(server.port, Upgrade="").status == 400
    assert Ws(server.port, path="/other").status == 404


def test_pieces_pings_and_lengths(server, service):
    ws = Ws(server.port)
    ws.nonce = "0f" * 32
    hello = json.dumps({"hello": "brepper", "browser": "Müller", "nonce": ws.nonce, "pad": "ä" * 25000}, ensure_ascii=False).encode()
    ws.frame(1, hello[:40001], fin=False)
    ws.frame(9, b"are you there")
    ws.frame(0, hello[40001:40002], fin=False)          # in the middle of a letter
    ws.frame(10, b"")
    ws.frame(0, hello[40002:])
    assert ws.get() == (10, b"are you there")
    ws.prove()
    assert ws.json()["op"] == "settings" and service.bridge.clients()[0]["browser"] == "Müller"
    for n in (0, 1, 125, 126, 127, 65535, 65536, 1_000_003):
        threading.Thread(target=lambda n=n: ws.send(json.dumps({"id": ws.json()["id"], "text": "x" * n})), daemon=True).start()
        assert service.bridge.call("text", pad="y" * n)["text"] == "x" * n


@pytest.mark.parametrize("rude,code", [
    (lambda w: w.frame(1, b"{}", mask=False), 1002),
    (lambda w: w.frame(1, b"{}", rsv=0x40), 1002),
    (lambda w: w.frame(3, b"{}"), 1002),
    (lambda w: w.frame(0, b"{}"), 1002),
    (lambda w: (w.frame(1, b"{", fin=False), w.frame(1, b"}")), 1002),
    (lambda w: w.frame(9, b"", fin=False), 1002),
    (lambda w: w.frame(9, b"x" * 126), 1002),
    (lambda w: w.frame(2, b"{}"), 1003),
    (lambda w: w.frame(1, b"\xc3\x28"), 1007),
    (lambda w: w.frame(1, b"", length=rs.MAX_MESSAGE + 1), 1009),
    (lambda w: (w.frame(1, b"a" * 1000, fin=False), w.frame(0, b"", length=rs.MAX_MESSAGE - 500)), 1009),
    (lambda w: w.frame(8, struct.pack("!H", 4001) + b"bye"), 4001),
    (lambda w: w.frame(8), 1000),
    (lambda w: w.frame(8, b"\x03"), 1002),
    (lambda w: w.frame(8, struct.pack("!H", 1006)), 1002)])
def test_what_is_against_the_rules_ends_the_connection_with_its_code(server, service, rude, code):
    ws = Ws(server.port, hello={})
    ws.json()
    rude(ws)
    assert ws.close_code() == code
    assert until(lambda: not service.bridge.connected())


def test_a_silent_client_is_asked_and_then_let_go(monkeypatch):
    a, b = socket.socketpair()
    ws = rs.WebSocket(a, ping_after=0.05, dead_after=0.3)
    got = []
    t = threading.Thread(target=lambda: got.append(pytest.raises(rs.Closed, ws.receive)), daemon=True)
    start = time.monotonic()
    t.start()
    b.settimeout(2)
    assert b.recv(2) == b"\x89\x00"
    t.join(3)
    assert got and 0.25 < time.monotonic() - start < 2
    b.close()


# --- the bridge ----------------------------------------------------------------------

def answering(ws, answers):
    """The other end of the bridge: answers each question with answers(question) until the line ends."""
    def run():
        while True:
            op, data = ws.get()
            if op != 1:
                return
            q = json.loads(data)
            a = answers(q)
            if a is not None:
                ws.send(json.dumps({"id": q["id"], **a}))
    threading.Thread(target=run, daemon=True).start()


def test_questions_and_answers(server, service):
    assert not service.bridge.connected()
    with pytest.raises(rs.BridgeError) as e:
        service.bridge.call("tabs")
    assert e.value.kind == "offline" and str(e.value)
    ws = Ws(server.port, hello={})
    assert service.bridge.wait_connected(2) and until(lambda: service.changes == 1)
    seen = []

    def answers(q):
        seen.append(q)
        return {"tabs": {"tabs": [1]}, "click": {"error": "no page in front"}, "show": {"how": q.get("url")}}.get(q["op"], {})
    answering(ws, answers)
    assert service.bridge.call("tabs") == {"tabs": [1]}
    with pytest.raises(rs.BridgeError, match="no page in front") as e:
        service.bridge.call("click", number=3)
    assert e.value.kind == "refused"
    # many at once: each gets its own answer
    got = {}
    threads = [threading.Thread(target=lambda i=i: got.update({i: service.bridge.call("show", url=str(i))["how"]})) for i in range(30)]
    [t.start() for t in threads]
    [t.join(5) for t in threads]
    assert got == {i: str(i) for i in range(30)}
    assert seen[0]["op"] == "settings" and seen[0]["recall"] is True


def test_a_message_that_is_no_json_or_nested_without_end_is_passed_over(server, service):
    w = Ws(server.port, hello={})
    assert w.json()["op"] == "settings"
    for odd in ("{", "[" * 100000, "7", "null", '{"id": 1}', '{"id": true, "error": 5}'):
        w.send(odd)
    answers = []
    t = threading.Thread(target=lambda: answers.append(service.bridge.call("tabs", timeout=5)))
    t.start()
    asked = w.json()
    w.send(json.dumps({"id": asked["id"], "tabs": []}))
    t.join(5)
    assert answers == [{"tabs": []}]
    w.close()


def test_no_answer_and_a_lost_line(server, service):
    ws = Ws(server.port, hello={})
    assert service.bridge.wait_connected(2)
    start = time.monotonic()
    with pytest.raises(rs.BridgeError) as e:
        service.bridge.call("tabs", timeout=0.2)
    assert e.value.kind == "timeout" and time.monotonic() - start < 1
    ws.send('{"id": 2, "tabs": []}')         # too late: nobody waits any more
    ws.send("not json")
    ws.send("[1]")
    threading.Timer(0.2, ws.close).start()
    with pytest.raises(rs.BridgeError) as e:
        service.bridge.call("tabs", timeout=10)
    assert e.value.kind == "lost" and time.monotonic() - start < 3
    assert until(lambda: not service.bridge.connected())


def test_the_browser_used_last_is_asked(server, service):
    brave, edge = Ws(server.port, hello={}), None
    assert service.bridge.wait_connected(2)
    brave.json()
    edge = Ws(server.port, hello={"browser": "Edge"})
    edge.json()

    def first():
        return service.bridge.clients()[0]["browser"]
    assert first() == "Edge"                                   # nobody was in front yet: the newest
    brave.send('{"focus": true}')
    assert until(lambda: first() == "Brave")
    edge.send('{"focus": true}')
    assert until(lambda: first() == "Edge")
    # Brave's service worker comes back: that alone does not bring it to the front, and Edge keeps its place too
    brave.close()
    assert until(lambda: len(service.bridge.clients()) == 1)
    brave = Ws(server.port, hello={})
    assert brave.json()["op"] == "settings" and first() == "Edge"
    edge.close()
    assert until(lambda: first() == "Brave")
    edge = Ws(server.port, hello={"browser": "Edge"})
    assert edge.json()["op"] == "settings" and first() == "Edge"


def test_of_two_that_connect_within_one_tick_of_the_clock_the_newer_is_asked(server, service, monkeypatch):
    monkeypatch.setattr(rs.time, "time", lambda: 1000.0)
    lines = []
    for n, name in enumerate(("Brave", "Edge", "Chrome"), 1):
        lines.append(Ws(server.port, hello={"browser": name}))
        assert until(lambda: len(service.bridge.clients()) == n)
    assert [c["browser"] for c in service.bridge.clients()] == ["Chrome", "Edge", "Brave"]
    [w.close() for w in lines]


def test_the_browser_used_last_is_asked_whatever_the_clock_says(server, service, monkeypatch):
    clock = iter(range(10 ** 6, 0, -1))         # it is set back all the time
    monkeypatch.setattr(rs.time, "time", lambda: next(clock))
    lines = {name: Ws(server.port, hello={"browser": name}) for name in ("Brave", "Edge")}
    assert until(lambda: len(service.bridge.clients()) == 2)
    for name in ("Brave", "Edge", "Brave", "Edge"):
        lines[name].send('{"focus": true}')
        assert until(lambda: service.bridge.clients()[0]["browser"] == name)
    [w.close() for w in lines.values()]


def test_settings_go_to_everyone(server, service):
    all_of_them = [Ws(server.port, hello={}), Ws(server.port, hello={"browser": "Edge"})]
    assert until(lambda: len(service.bridge.clients()) == 2)
    for ws in all_of_them:
        assert ws.json()["recall"] is True
    service.settings["recall"] = False
    service.bridge.push_settings()
    for ws in all_of_them:
        got = ws.json()
        assert got["op"] == "settings" and got["recall"] is False


def test_an_old_build_is_told_to_update_but_not_for_ever(server, service):
    service.build = "13"
    told = 0
    for _ in range(5):
        ws = Ws(server.port, hello={})
        assert ws.json()["op"] == "settings"
        ws.frame(9, b"")
        op, data = ws.get()
        if op == 1:
            assert json.loads(data)["op"] == "update" and json.loads(data)["build"] == "13"
            told += 1
        ws.close()
        assert until(lambda: not service.bridge.connected())
    assert told == rs.Bridge.UPDATE_TRIES
    ws = Ws(server.port, hello={"build": "13"})
    assert ws.json()["op"] == "settings"
    ws.frame(9, b"up to date")
    assert ws.get() == (10, b"up to date")


# --- a real client -------------------------------------------------------------------

NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="needs Node 22 or later")
def test_nodes_own_websocket(server, service, tmp_path):
    script = tmp_path / "client.mjs"
    script.write_text("""
        import { createHmac, randomBytes } from 'node:crypto';
        const [port, origin, secret] = process.argv.slice(2);
        const by = (text) => createHmac('sha256', Buffer.from(secret, 'hex')).update(text).digest('hex');
        const nonce = randomBytes(32).toString('hex');
        if (typeof WebSocket !== 'function') { console.log('old'); process.exit(0); }
        const ws = new WebSocket(`ws://127.0.0.1:${port}/bridge`, { headers: { origin } });
        ws.onopen = () => ws.send(JSON.stringify({ hello: 'brepper', version: '1', build: '2', browser: 'Node', nonce }));
        ws.onmessage = (ev) => { const q = JSON.parse(ev.data);
          if (q.proof) {
            if (q.proof !== by(`brepper:${port}:${nonce}:${q.nonce}`)) { console.log('not Brepper'); process.exit(1); }
            return ws.send(JSON.stringify({ proof: by(`extension:${port}:${nonce}:${q.nonce}`) }));
          }
          ws.send(JSON.stringify({ id: q.id, op: q.op, back: 'ü€😀'.repeat(q.n || 0) })); };
        ws.onclose = (ev) => { console.log('closed', ev.code, ev.wasClean); process.exit(0); };
        ws.onerror = () => {};
    """, encoding="utf-8")
    p = subprocess.Popen([NODE, str(script), str(server.port), ORIGIN, SECRET.hex()], stdout=subprocess.PIPE, text=True)
    try:
        if not service.bridge.wait_connected(8):
            p.kill()
            if "old" in p.communicate()[0]:
                pytest.skip("this Node has no WebSocket")
            pytest.fail("Node did not connect")
        assert service.bridge.call("text", n=70000)["back"] == "ü€😀" * 70000
        assert service.bridge.call("x")["op"] == "x"
        server.stop()
        assert p.communicate(timeout=5)[0].strip() == "closed 1001 true"
    finally:
        p.kill()
