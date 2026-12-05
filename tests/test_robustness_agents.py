"""Regressions found in the pre-launch verification (part B): Claude Code and
Pi ending before they read the question, hermes without a console window,
Continue in terminal without the session folder, Hermes' .env from a Windows
editor."""
import os
import subprocess
import sys

import claude_code  # noqa: E402
import hermes_profiles  # noqa: E402
import pi_agent  # noqa: E402
import terminal  # noqa: E402

PICTURE = [{"type": "text", "text": "Was ist das?"},
           {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + "A" * 400_000}}]


def _quitter(tmp_path, name):
    exe = tmp_path / name
    exe.write_text("#!/bin/sh\necho 'Not logged in. Please run /login' >&2\nexit 1\n")
    exe.chmod(0o755)
    return str(exe)


def test_claude_that_ends_at_once_says_why_also_with_a_picture(monkeypatch, tmp_path):
    """Claude Code ended before it read the question (not logged in, unknown
    option): its own words, not "Broken pipe" / "Invalid argument"."""
    if sys.platform == "win32":
        import pytest
        pytest.skip("POSIX shell script as the fake program")
    monkeypatch.setattr(claude_code, "program", lambda: _quitter(tmp_path, "claude"))
    monkeypatch.setattr(claude_code, "WORK_DIR", tmp_path / "work")
    try:
        list(claude_code.ClaudeCodeClient({}).stream([{"role": "user", "content": PICTURE}]))
    except RuntimeError as e:
        assert "Not logged in" in str(e)
    else:
        raise AssertionError("no error")


def test_pi_that_ends_at_once_says_why_also_with_a_picture(monkeypatch, tmp_path):
    if sys.platform == "win32":
        import pytest
        pytest.skip("POSIX shell script as the fake program")
    monkeypatch.setattr(pi_agent, "program", lambda: _quitter(tmp_path, "pi"))
    monkeypatch.setattr(pi_agent, "WORK_DIR", tmp_path / "work")
    try:
        list(pi_agent.PiClient({}).stream([{"role": "user", "content": PICTURE}]))
    except RuntimeError as e:
        assert "Not logged in" in str(e)
    else:
        raise AssertionError("no error")


def test_hermes_profiles_run_hermes_without_a_console_window(monkeypatch, tmp_path):
    """Brepper has no console on Windows: without CREATE_NO_WINDOW every
    hermes call (several per new profile) flashes a console window."""
    seen = {}
    monkeypatch.setattr(hermes_profiles, "program", lambda: "hermes")
    monkeypatch.setattr(hermes_profiles.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)

    def run(args, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(args, 0, "null\n", "")
    monkeypatch.setattr(hermes_profiles.subprocess, "run", run)
    hermes_profiles._hermes(["config", "get", "model"], tmp_path)
    assert seen.get("creationflags") == 0x08000000


def test_continue_in_terminal_when_the_sessions_folder_is_gone(monkeypatch, tmp_path):
    """A conversation opened from the history after the cache folder was
    cleared: the terminal still opens there (Claude Code finds the session
    by that folder's name), instead of "No terminal found"."""
    started = []
    monkeypatch.setattr(terminal, "launch_args", lambda argv, cwd: ["term", "-e"] + argv)

    def popen(args, **kw):
        if not os.path.isdir(kw["cwd"]):
            raise FileNotFoundError(2, "No such file or directory", kw["cwd"])
        started.append(args)
    monkeypatch.setattr(terminal.subprocess, "Popen", popen)
    assert terminal.open_terminal(["claude", "--resume", "s1"], str(tmp_path / "gone" / "claude"))
    assert started == [["term", "-e", "claude", "--resume", "s1"]]


def test_hermes_env_written_by_a_windows_editor(tmp_path):
    """A .env saved with a BOM (PowerShell Set-Content -Encoding UTF8) still
    gives its key; one in UTF-16 gives none instead of breaking the whole
    look for agents (Claude Code and Pi vanished with it)."""
    import agent_finder
    (tmp_path / ".env").write_bytes("API_SERVER_KEY=abcdefghijklmnopqrstuvwxyz\n".encode("utf-8-sig"))
    assert agent_finder.hermes_key(tmp_path) == "abcdefghijklmnopqrstuvwxyz"
    (tmp_path / ".env").write_bytes("API_SERVER_KEY=abcdefghijklmnopqrstuvwxyz\n".encode("utf-16"))
    assert agent_finder.hermes_key(tmp_path) == ""


def test_a_profile_key_written_with_a_bom_is_found(tmp_path):
    import hermes_profiles
    env = tmp_path / "profiles" / "ben" / ".env"
    env.parent.mkdir(parents=True)
    env.write_bytes(b"\xef\xbb\xbfAPI_SERVER_KEY=ben-key-0123456789\r\n")
    assert hermes_profiles.api_key("ben", tmp_path) == "ben-key-0123456789"


def test_claude_from_npm_is_found_when_path_is_not_yet_updated(monkeypatch, tmp_path):
    import claude_code
    monkeypatch.setattr(claude_code.shutil, "which", lambda name: None)
    monkeypatch.setattr(claude_code.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(claude_code.os.path, "expanduser", lambda p: str(tmp_path / "home" / p.lstrip("~/")))
    assert claude_code.program() == ""
    (tmp_path / "npm").mkdir()
    (tmp_path / "npm" / "claude.cmd").write_text("@echo off\n")
    assert claude_code.program() == str(tmp_path / "npm" / "claude.cmd")


def test_the_tailscale_signature_check_survives_any_powershell_output(monkeypatch, tmp_path):
    import subprocess
    import tailscale_util
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        out = "Valid|CN=Tailscale Inc., O=Tailscale Inc."
        return subprocess.CompletedProcess(cmd, 0, out, "Pfad wurde nicht gefunden: Jürgen")
    monkeypatch.setattr(tailscale_util.subprocess, "run", run)
    ok, subject = tailscale_util.windows_signature(tmp_path / "Jürgen's tailscale.exe")
    assert seen["encoding"] == "utf-8" and seen["errors"] == "replace"
    assert ok == (tailscale_util.WINDOWS_SIGNER in subject)
