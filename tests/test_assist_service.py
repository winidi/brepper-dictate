"""What the settings switch on and off behind Recall and the PC control, and
the extension's folder that Brepper keeps up to date."""
import json
import os
import socket
import threading
import time

import pytest

import assist_service as sv
import core
import recall_server
import recall_store
import test_recall_server as line
from test_recall_server import BATCH, JSON, ask, until


@pytest.fixture(autouse=True)
def folders(monkeypatch, tmp_path):
    """A data folder of its own and a small extension to hand out."""
    source = tmp_path / "source" / "browser-extension"
    (source / "icons").mkdir(parents=True)
    for name, text in {"manifest.json": "{}", "worker.js": "one", "icons/a.png": "x"}.items():
        (source / name).write_text(text)
    (source / "build.json").write_text('{"version": "1.0.0", "build": "12"}')
    monkeypatch.setattr(core, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(recall_server, "STOP_LOOK_S", 0.01)
    monkeypatch.setattr(sv, "extension_source", lambda: source)
    return source


def cfg(**k):
    return {**core.DEFAULT_CONFIG, "assist_port": free_port(), **k}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def service():
    s = sv.AssistService()
    yield s
    s.stop()


def page(sid, text, at=None):
    t = int(at or time.time() * 1000)
    return json.dumps({"session": {"sid": sid, "url": f"https://a.de/{sid}", "title": sid, "startedAt": t}, "blocks": [
        {"id": f"{sid}.1", "text": text, "hash": "h", "at": f"https://a.de/{sid}", "seen": True, "seenAt": t, "loadedAt": t}]}).encode()


class Server:
    def __init__(self, port):
        self.port = port


def closed(port):
    with socket.socket() as s:
        s.settimeout(0.3)               # Windows tries a closed port for two seconds
        return s.connect_ex(("127.0.0.1", port)) != 0


def secret():
    """As the extension reads it from its folder."""
    return bytes.fromhex(json.loads((core.DATA_DIR / "browser-extension" / "pair.json").read_text())["secret"])


def Ws(port, **k):
    return line.Ws(port, secret=secret(), **k)


def post(service, body):
    return ask(Server(service.status()["port"]), "POST", "/ingest", body, secret=secret(), **JSON)[0]


# --- on and off ----------------------------------------------------------------------

def test_nothing_runs_and_nothing_is_written_until_it_is_switched_on(service):
    before = threading.active_count()
    assert service.apply(cfg()) is True
    assert threading.active_count() == before and not core.DATA_DIR.exists()
    s = service.status()
    assert not s["running"] and not s["connected"] and s["error"] == "" and s["blocks"] == 0 and service.store is None
    assert not service.bridge.connected()


def test_recall_on_paused_and_off(service):
    c = cfg(recall_enabled=True)
    assert service.apply(c, wait=10)
    assert service.status()["running"] and (core.DATA_DIR / "recall" / "recall.sqlite").exists()
    assert post(service, page("s1", "Der Igel schläft")) == 204
    assert service.store.search("Igel")["hits"]
    assert until(lambda: service.status()["blocks"] == 1) and service.status()["bytes"] > 0 and service.status()["last_batch_at"]
    store, server = service.store, service._server
    assert service.apply({**c, "recall_paused": True}, wait=10)
    assert post(service, page("s2", "Nicht jetzt")) == 503 and service.store is store and service._server is server
    assert service.apply(c, wait=10) and post(service, page("s2", "Jetzt")) == 204
    assert service.apply({**c, "recall_enabled": False}, wait=10)
    assert service.store is None and not service.status()["running"]
    assert closed(server.port)
    with pytest.raises(recall_store.StoreError):
        store.search("Igel")
    assert service.apply(c, wait=10) and len(service.store.places()) == 2       # what was there is still there


def test_the_pc_control_alone_has_the_line_but_keeps_nothing(service):
    c = cfg(pc_enabled=True)
    assert service.apply(c, wait=10)
    ws = Ws(c["assist_port"], hello={})
    got = ws.json()
    assert got["op"] == "settings" and got["recall"] is False
    assert post(service, BATCH) == 503 and service.store is None and not (core.DATA_DIR / "recall").exists()
    ws.close()


def test_the_extension_hears_every_change(service):
    changes = []
    service.on_change = lambda: changes.append(service.status()["connected"])
    c = cfg(recall_enabled=True, recall_blocklist=["bank.de"], recall_categories={"mail": False})
    assert service.apply(c, wait=10)
    ws = Ws(c["assist_port"], hello={})
    assert {k: v for k, v in ws.json().items() if k != "id"} == {
        "op": "settings", "recall": True, "paused": False, "typed": True, "secretPages": True, "categories": {"mail": False},
        "blocklist": ["bank.de"], "notes": {}}
    assert until(lambda: changes and changes[-1])
    s = service.status()
    assert s["connected"] and s["browser"] == "Brave" and s["build"] == "12" and s["outdated"] is False
    assert s["expected"] == {"version": "1.0.0", "build": "12"}
    service.apply({**c, "recall_typed": False, "recall_paused": True}, wait=10)
    got = ws.json()
    assert got["typed"] is False and got["paused"] is True
    service.apply({**c, "recall_typed": False, "recall_paused": True, "threshold": 5}, wait=10)      # nothing for the extension
    service.apply({**c, "recall_enabled": False}, wait=10)
    got = ws.json()
    assert got["op"] == "settings" and got["recall"] is False                   # before the line ends
    assert ws.close_code() == 1001 and until(lambda: changes[-1] is False)


def test_an_old_extension_is_told_and_shown(service):
    c = cfg(recall_enabled=True)
    service.apply(c, wait=10)
    ws = Ws(c["assist_port"], hello={"build": "11"})
    assert ws.json()["op"] == "settings"
    got = ws.json()
    assert got["op"] == "update" and got["build"] == "12" and service.status()["outdated"] is True


def test_an_extension_from_another_folder_is_told_of(service):
    c = cfg(recall_enabled=True)
    changes = []
    service.on_change = lambda: changes.append(service.status()["stranger"])
    service.apply(c, wait=10)
    assert service.status()["stranger"] is False
    old = line.Ws(c["assist_port"])
    old.hello()                             # it has no pair.json
    assert old.close_code() == 4401 and until(lambda: changes and changes[-1])
    s = service.status()
    assert s["stranger"] and not s["connected"] and s["browser"] == "" and s["error"] == ""
    assert ask(Server(c["assist_port"]), "POST", "/ingest", BATCH, secret=b"\x02" * 32, **JSON)[0] == 401
    ws = Ws(c["assist_port"], hello={})     # the right one was loaded
    assert ws.json()["op"] == "settings" and until(lambda: service.status()["connected"]) and not service.status()["stranger"]


def test_a_key_that_cannot_be_written_is_said_and_tried_again(service, monkeypatch):
    monkeypatch.setattr(sv, "RETRY_S", 0.1)
    real = recall_server.pair_secret
    monkeypatch.setattr(recall_server, "pair_secret", lambda path: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    c = cfg(recall_enabled=True)
    service.apply(c, wait=10)
    s = service.status()
    assert not s["running"] and "No space left" in s["error"] and closed(c["assist_port"])
    monkeypatch.setattr(recall_server, "pair_secret", real)
    assert until(lambda: service.status()["running"], 5) and service.status()["error"] == "" and post(service, BATCH) == 204


def test_another_port(service):
    c = cfg(recall_enabled=True)
    service.apply(c, wait=10)
    other = {**c, "assist_port": free_port()}
    assert service.apply(other, wait=10)
    assert ask(Server(other["assist_port"]), "GET", "/hello")[0] == 200
    assert closed(c["assist_port"])


def test_a_port_written_as_text_does_not_start_the_receiver_again_and_again(service):
    c = cfg(recall_enabled=True)
    c["assist_port"] = str(c["assist_port"])
    service.apply(c, wait=10)
    first = service._server
    assert service.apply({**c, "recall_paused": True}, wait=10) and service._server is first is not None


def test_a_port_in_use_is_said_and_tried_again(service, monkeypatch):
    monkeypatch.setattr(sv, "RETRY_S", 0.1)
    c = cfg(recall_enabled=True)
    other = socket.socket()
    other.bind(("127.0.0.1", c["assist_port"]))
    other.listen()
    service.apply(c, wait=10)
    s = service.status()
    assert not s["running"] and str(c["assist_port"]) in s["error"] and service.store is not None    # what is there can be searched
    other.close()
    assert until(lambda: service.status()["running"], 5) and service.status()["error"] == ""


def test_a_memory_that_cannot_be_opened_does_not_stop_the_rest(service, monkeypatch):
    monkeypatch.setattr(sv, "RETRY_S", 0.1)
    real = recall_store.RecallStore

    def refuse(path):
        raise recall_store.StoreError("in use")
    monkeypatch.setattr(recall_store, "RecallStore", refuse)
    c = cfg(recall_enabled=True)
    assert service.apply(c, wait=10)
    assert service.status()["error"] == "in use" and service.status()["running"] and post(service, BATCH) == 503
    monkeypatch.setattr(recall_store, "RecallStore", real)
    assert until(lambda: service.store is not None, 5) and post(service, BATCH) == 204 and service.status()["error"] == ""


def test_apply_does_not_wait_for_a_slow_disk(service, monkeypatch):
    real, go = recall_store.RecallStore, threading.Event()
    monkeypatch.setattr(recall_store, "RecallStore", lambda path: (go.wait(5), real(path))[1])
    start = time.monotonic()
    assert service.apply(cfg(recall_enabled=True), wait=0.2) is False and time.monotonic() - start < 1
    go.set()
    assert until(lambda: service.status()["running"], 5)


def test_what_is_too_old_goes(service):
    c = cfg(recall_enabled=True)
    service.apply(c, wait=10)
    now = time.time() * 1000
    assert post(service, page("alt", "Alter Text", now - 40 * 86400000)) == 204 and post(service, page("neu", "Neuer Text")) == 204
    service.apply({**c, "recall_days": 30}, wait=10)
    assert until(lambda: len(service.store.places()) == 1, 5) and service.store.places()[0]["title"] == "neu"


def test_stop_and_start_again(service):
    c = cfg(recall_enabled=True)
    for _ in range(3):
        assert service.apply(c, wait=10) and service.status()["running"]
        ws = Ws(c["assist_port"], hello={})
        assert until(service.bridge.connected)
        start = time.monotonic()
        service.stop()
        assert time.monotonic() - start < 2.5 and service.store is None and not service.status()["running"]
        ws.close()
    service.stop()


def test_many_changes_at_once(service):
    c = cfg(recall_enabled=True)
    threads = [threading.Thread(target=service.apply, args=({**c, "recall_enabled": i % 2 == 0},)) for i in range(12)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert service.apply(c, wait=10) and service.status()["running"] and post(service, BATCH) == 204


# --- the extension's folder ----------------------------------------------------------

def test_the_folder_is_made_and_renewed(folders):
    target = sv.extension_dir()
    assert target == core.DATA_DIR / "browser-extension" and (target / "icons" / "a.png").read_text() == "x"
    (target / "mine.txt").write_text("the person's")
    stamp = (target / "worker.js").stat().st_mtime_ns
    sv.extension_dir()
    assert (target / "worker.js").stat().st_mtime_ns == stamp       # nothing to do
    (folders / "worker.js").write_text("two and more")
    (folders / "build.json").write_text('{"version": "1.0.1", "build": "13"}')
    sv.extension_dir()
    assert (target / "worker.js").read_text() == "two and more" and sv.extension_build(target)["build"] == "13"
    assert (target / "mine.txt").read_text() == "the person's"
    (target / "worker.js").unlink()
    assert (sv.extension_dir() / "worker.js").exists()
    assert sorted(os.listdir(core.DATA_DIR)) == ["browser-extension"]


def test_the_key_stays_when_the_files_are_renewed(folders):
    (folders / "pair.json").write_text('{"secret": "' + "ab" * 32 + '"}')      # one that lies in the source is nobody's
    target = sv.extension_dir()
    first = secret()
    assert len(first) == 32 and first.hex() != "ab" * 32
    if os.name != "nt":
        assert (target / "pair.json").stat().st_mode & 0o777 == 0o600
    (folders / "worker.js").write_text("two and more")
    (folders / "build.json").write_text('{"version": "1.0.1", "build": "13"}')
    sv.extension_dir()
    assert (target / "worker.js").read_text() == "two and more" and secret() == first
    (target / "worker.js").unlink()
    sv.extension_dir()
    assert (target / "worker.js").exists() and secret() == first
    (target / "pair.json").write_bytes(b"")                                     # the disk was full, the power went
    sv.extension_dir()
    assert len(secret()) == 32 and secret() != first
    assert sorted(os.listdir(core.DATA_DIR)) == ["browser-extension"]
    assert sorted(os.listdir(target)) == ["build.json", "icons", "manifest.json", "pair.json", "worker.js"]


def test_an_interrupted_copy_is_done_again(folders, monkeypatch, tmp_path):
    real = os.replace
    monkeypatch.setattr(sv.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("full")) if str(b).endswith("worker.js") else real(a, b))
    with pytest.raises(OSError):
        sv.extension_dir()
    assert sv.extension_build(core.DATA_DIR / "browser-extension") == {}
    # the settings page asks again and again: it does not wait for the same file every time
    monkeypatch.setattr(sv, "_copy", lambda *a: pytest.fail("tried again at once"))
    assert sv.extension_dir() == core.DATA_DIR / "browser-extension"
    monkeypatch.undo()
    monkeypatch.setattr(core, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(sv, "extension_source", lambda: folders)
    monkeypatch.setattr(sv, "RETRY_S", 0)
    assert (sv.extension_dir() / "worker.js").read_text() == "one"
    assert sorted(os.listdir(core.DATA_DIR)) == ["browser-extension"]


def test_the_window_and_the_service_ask_for_the_folder_at_once(folders):
    """The settings page and the service's thread, on a fresh installation and when a new build came."""
    for i in range(40):
        (folders / f"part{i}.js").write_text("x" * 5000)
    keys = set()
    for build in ("12", "13", "14"):
        (folders / "build.json").write_text(json.dumps({"version": "1.0.0", "build": build}))
        gate, wrong = threading.Barrier(12), []

        def go():
            gate.wait()
            try:
                target = sv.extension_dir()
                assert sv.extension_build(target)["build"] == build
                keys.add(secret())
                assert all((target / p.relative_to(folders)).read_bytes() == p.read_bytes() for p in folders.rglob("*") if p.is_file())
            except Exception as e:
                wrong.append(repr(e))
        threads = [threading.Thread(target=go) for _ in range(12)]
        [t.start() for t in threads]
        [t.join(20) for t in threads]
        assert not wrong
    assert len(keys) == 1
    assert sorted(os.listdir(core.DATA_DIR)) == ["browser-extension"]


def test_without_an_extension_to_copy(folders, monkeypatch, tmp_path):
    monkeypatch.setattr(sv, "extension_source", lambda: tmp_path / "nowhere")
    assert sv.extension_dir() == core.DATA_DIR / "browser-extension" and not core.DATA_DIR.exists()
    assert sv.extension_build() == {}


def test_the_real_extension_is_ours():
    source = sv.Path(sv.__file__).parent / "browser-extension"
    if not (source / "build.json").exists():
        pytest.skip("not in this checkout")
    built = sv.extension_build(source)
    assert built["build"] and json.loads((source / "manifest.json").read_text(encoding="utf-8"))["version"] == built["version"]
    assert recall_server.EXTENSION_ID


def test_the_code_names_the_port_and_the_secret_of_pair_json(tmp_path, monkeypatch):
    monkeypatch.setattr(sv, "extension_home", lambda: tmp_path)
    code = sv.pair_code(28791)
    secret = json.loads((tmp_path / "pair.json").read_text())["secret"]
    assert code == f"brepper:28791:{secret}" == sv.pair_code(28791)
