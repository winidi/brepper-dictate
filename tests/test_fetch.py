"""Downloads over a line that breaks: nothing is fetched twice, nothing half or damaged is taken for whole, and the reason is said."""
import hashlib
import os
import threading
import time

import pytest

import core
import fetch
import local_stt
from fake_hub import FakeHub

BIG = os.urandom(900_000)
FILES = {"encoder.onnx": BIG, "decoder.onnx": b"d" * 5000, "joiner.onnx": b"j" * 700, "tokens.txt": b"a 1\nb 2\n"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(fetch, "PAUSE_S", 0.01)
    with FakeHub(FILES) as h:
        monkeypatch.setenv("HF_ENDPOINT", h.url)
        yield h


@pytest.fixture
def model(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "DATA_DIR", tmp_path)
    git = "git:" + hashlib.sha1(b"blob %d\0" % len(FILES["tokens.txt"]) + FILES["tokens.txt"]).hexdigest()
    files = {n: (len(b), git if n == "tokens.txt" else sha(b)) for n, b in FILES.items()}
    monkeypatch.setitem(local_stt.MODELS, "small", {"dir": "small", "repo": "x/y", "revision": "1", "files": files})
    return tmp_path / "models" / "small"


def whole(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == FILES


def test_a_model_arrives_with_a_share_that_only_grows(hub, model):
    shares, lines = [], []
    local_stt.download_model(lines.append, shares.append, "small")
    assert local_stt.model_installed("small") and whole(model)
    assert shares == sorted(shares) and shares[-1] == 1.0
    assert "Model downloaded." in lines or "Modell heruntergeladen." in lines


def test_a_line_that_keeps_breaking_brings_the_file_all_the_same(hub, model):
    hub.cut_after = 200_000                 # five times for the large file: more often than it tries without a byte in between
    local_stt.download_model(model="small")
    assert whole(model)
    assert hub.sent < sum(map(len, FILES.values())) + 6 * fetch.CHUNK        # and hardly anything came twice


def test_what_came_before_the_program_was_closed_is_kept(hub, model):
    stop, hub.pace = threading.Event(), 0.001
    with pytest.raises(fetch.Trouble) as e:
        local_stt.download_model(fraction_cb=lambda f: f and f > .3 and stop.set(), model="small", stop=stop)
    assert e.value.kind == "stopped" and not local_stt.model_installed("small")
    kept = (model / "encoder.onnx.part").stat().st_size
    assert kept > 0
    hub.asked.clear()
    local_stt.download_model(model="small")
    assert whole(model) and ("/bytes/encoder.onnx", f"bytes={kept}-") in hub.asked


def test_without_internet_a_half_full_folder_is_no_success(hub, model):
    model.mkdir(parents=True)
    (model / "tokens.txt").write_bytes(FILES["tokens.txt"])
    hub.gone = True
    with pytest.raises(fetch.Trouble) as e:
        local_stt.download_model(model="small")
    assert e.value.kind == "offline" and "HTTP" not in str(e.value) and "127.0.0.1" not in str(e.value)


@pytest.mark.parametrize("how, kind", [({"page": b"<html>please sign in</html>"}, "page"), ({"status": 503}, "server"), ({"status": 404}, "server")])
def test_the_reason_is_named(hub, model, how, kind):
    for k, v in how.items():
        setattr(hub, k, v)
    with pytest.raises(fetch.Trouble) as e:
        local_stt.download_model(model="small")
    assert e.value.kind == kind and not local_stt.model_installed("small")


def test_no_room_is_said_before_the_first_byte(hub, model, monkeypatch):
    monkeypatch.setattr(fetch.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000})())
    with pytest.raises(fetch.Trouble) as e:
        local_stt.download_model(model="small")
    assert e.value.kind == "disk" and hub.asked == []


def test_a_damaged_file_is_fetched_anew_and_never_kept(hub, model):
    hub.damaged = 1
    local_stt.download_model(model="small")
    assert whole(model)
    (model / "encoder.onnx").unlink()
    hub.damaged = 9
    with pytest.raises(fetch.Trouble) as e:
        local_stt.download_model(model="small")
    assert e.value.kind == "server" and not (model / "encoder.onnx").exists()


def test_a_server_that_knows_no_parts_starts_over_and_the_file_is_right(hub, model):
    model.mkdir(parents=True)
    (model / "encoder.onnx.part").write_bytes(BIG[:1000])
    hub.ranges = False
    local_stt.download_model(model="small")
    assert whole(model)


def test_the_leftovers_of_the_old_download_go(hub, model):
    old = model / ".cache" / "huggingface" / "download" / "x.incomplete"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"1" * 999)
    local_stt.download_model(model="small")
    assert not old.exists()


def test_two_windows_at_once_fetch_it_once(hub, model):
    hub.pace = 0.001
    both = [threading.Thread(target=local_stt.download_model, kwargs={"model": "small"}) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(20)
    assert whole(model) and sum(p.startswith("/bytes/encoder") for p, _ in hub.asked) == 1


def test_every_model_says_size_and_checksum_of_every_file():
    for name, m in local_stt.MODELS.items():
        for size, digest in m["files"].values():
            assert size > 0 and len(digest.removeprefix("git:")) == (40 if digest.startswith("git:") else 64)
        assert 400 < local_stt.download_mb(name) < 700


# --- the download that belongs to the program ---------------------------------------------------------------------------------------------

def wait_for(app, cond, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not cond():
        app.processEvents()
        time.sleep(0.005)
    assert cond()


def test_it_waits_for_the_internet_and_goes_on_by_itself(hub, model, monkeypatch):
    import loads
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(loads, "WAITS", (0.05,))
    load, seen = loads.Load(lambda say, share, stop: local_stt.download_model(say, share, "small", stop)), []
    load.changed.connect(lambda: seen.append(load.state))
    hub.gone = True
    load.start()
    load.start()                            # a second click changes nothing
    wait_for(app, lambda: load.state == loads.WAITING)
    assert load.busy() and load.text
    hub.gone = False
    wait_for(app, lambda: load.state == loads.READY)
    assert whole(model) and loads.FAILED not in seen


def test_anything_else_is_said_and_can_be_tried_again(hub, model):
    import loads
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    load, ends = loads.Load(lambda say, share, stop: local_stt.download_model(say, share, "small", stop)), []
    load.finished.connect(ends.append)
    hub.status = 500
    load.start()
    wait_for(app, lambda: load.state == loads.FAILED)
    assert load.text and not load.busy()
    hub.status = None
    load.start()
    wait_for(app, lambda: load.state == loads.READY)
    assert ends == [False, True] and whole(model)
