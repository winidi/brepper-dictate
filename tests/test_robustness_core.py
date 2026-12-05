"""Regressions found in the pre-launch verification (part A): config file
encoding and atomic save, history with a damaged line, the style sheet with a
non-ASCII home folder, test builds offered the public release as an update."""
import io
import json
from pathlib import Path

import pytest

import core
import history
import theme
import updater


@pytest.fixture
def cfg_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(core, "CONFIG_PATH", tmp_path / "config.json")
    return tmp_path


def _windows_ansi(monkeypatch):
    """Text files opened without an encoding use cp1252, as on a German Windows."""
    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: encoding or "cp1252")


def test_config_with_utf8_bom_is_read(cfg_dir):
    # PowerShell 5.1 `Set-Content -Encoding UTF8` (server/join.ps1) writes a BOM.
    (cfg_dir / "config.json").write_bytes(
        b"\xef\xbb\xbf" + json.dumps({"provider": "dictate_server", "server_url": "http://ws:8000"}).encode())
    cfg = core.load_config()
    assert (cfg["provider"], cfg["server_url"]) == ("dictate_server", "http://ws:8000")


def test_config_is_read_as_utf8_on_windows(cfg_dir, monkeypatch):
    _windows_ansi(monkeypatch)
    (cfg_dir / "config.json").write_bytes(
        json.dumps({"provider": "groq", "api_key": "gsk_x", "vocabulary": "Łódź Müller"}, ensure_ascii=False).encode())
    cfg = core.load_config()
    assert (cfg["api_key"], cfg["vocabulary"]) == ("gsk_x", "Łódź Müller")


def test_failed_save_keeps_the_old_config(cfg_dir, monkeypatch):
    core.save_config({"bot_url": "http://old"})
    real_open = io.open

    class Half:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, s):
            self.f.write(s[: len(s) // 2])
            raise OSError(28, "No space left on device")

        def __getattr__(self, name):
            return getattr(self.f, name)

    def failing_open(file, mode="r", *a, **k):
        f = real_open(file, mode, *a, **k)
        mine = isinstance(file, int) or Path(file).parent == cfg_dir     # save_config opens its .tmp by fd
        return Half(f) if "w" in mode and mine else f

    monkeypatch.setattr("builtins.open", failing_open)
    monkeypatch.setattr(io, "open", failing_open)        # Path.write_text goes through io.open
    with pytest.raises(OSError):
        core.save_config({"bot_url": "http://new"})
    assert json.loads((cfg_dir / "config.json").read_bytes())["bot_url"] == "http://old"


def test_log_file_takes_any_text(tmp_path, monkeypatch):
    _windows_ansi(monkeypatch)
    monkeypatch.setattr(core, "LOG_PATH", tmp_path / "dictate.log")
    before = list(core.log.handlers)
    try:
        core.setup_logging()
        handler = [h for h in core.log.handlers if h not in before][0]
        failed = []
        monkeypatch.setattr(handler, "handleError", lambda record: failed.append(record))
        core.log.info("window: %s", "Chat 💬 – Łódź")
        handler.flush()
        assert not failed
        assert "Łódź" in (tmp_path / "dictate.log").read_text(encoding="utf-8")
    finally:
        for h in core.log.handlers[:]:
            if h not in before:
                core.log.removeHandler(h)
                h.close()


def test_history_survives_a_line_cut_inside_a_character(tmp_path):
    path = tmp_path / "history.jsonl"
    cfg = {"history_days": -1}
    entry = history.make_entry("Grüße", "Grüße", 2.0)
    history.add(cfg, entry, path=path)
    with open(path, "ab") as f:              # a crash in the middle of the next line
        f.write(b'{"time": "' + entry["time"].encode() + b'", "text": "Gr\xc3')
    assert [e["text"] for e in history.load(cfg, path)] == ["Grüße"]
    history.add(cfg, entry, path=path)       # and the next dictation is kept
    assert len(history.load(cfg, path)) == 2


@pytest.mark.parametrize("folder", ["C:/Users/Jürgen/.cache/dictate/theme",
                                    "C:/Users/O'Brien/AppData/Local/Temp/dictate-theme"])
def test_style_sheet_parses_with_any_home_folder(folder, monkeypatch):
    from PyQt6.QtCore import qInstallMessageHandler
    from PyQt6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(theme, "arrow_dir", lambda: folder)
    said = []
    previous = qInstallMessageHandler(lambda kind, ctx, msg: said.append(str(msg)))
    old_sheet = app.styleSheet()
    try:
        app.setStyleSheet(theme.style_sheet())
        b = QPushButton("x")
        b.show()
        app.processEvents()
        b.close()
    finally:
        qInstallMessageHandler(previous)
        app.setStyleSheet(old_sheet)
    assert not [m for m in said if "Could not parse" in m]


def test_test_build_is_not_offered_the_release():
    # Manual workflow runs are versioned 0.0.<run number> (release.yml):
    # the public 0.9.x is not an update for them.
    assert not updater.is_newer("0.9.12", "0.0.44")
    assert updater.is_newer("0.9.13", "0.9.12")
    assert updater.is_newer("0.9.12", "0.9.11+dev3")


def test_old_update_downloads_are_cleared_but_not_a_running_one(tmp_path):
    import os
    import time
    import updater
    old = tmp_path / "dictate-update-old"
    fresh = tmp_path / "dictate-update-fresh"
    other = tmp_path / "someone-else-old"
    for d in (old, fresh, other):
        d.mkdir()
        (d / "Dictate-Setup-0.9.12.exe").write_bytes(b"x" * 10)
    long_ago = time.time() - 2 * updater.DOWNLOAD_KEEP_S
    for d in (old, other):
        os.utime(d, (long_ago, long_ago))
    assert updater.remove_old_downloads(base=tmp_path) == 1
    assert not old.exists() and fresh.exists() and other.exists()
