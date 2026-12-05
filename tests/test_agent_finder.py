import types

import pytest

import agent_finder


def fake_get(answers):
    """requests.get that answers per address: status code and models, or raises."""
    def get(url, headers=None, timeout=None):
        key = (url, (headers or {}).get("Authorization", ""))
        if key not in answers:
            raise agent_finder.requests.ConnectionError("nothing there")
        code, models = answers[key]
        return types.SimpleNamespace(status_code=code, json=lambda: {"data": [{"id": m} for m in models]})
    return get


def test_servers_found_here_with_hermes_own_key(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("OTHER=1\nAPI_SERVER_KEY='hk-123'\n")
    monkeypatch.setattr(agent_finder.requests, "get", fake_get({
        ("http://127.0.0.1:8642/v1/models", ""): (401, []),
        ("http://127.0.0.1:8642/v1/models", "Bearer hk-123"): (200, ["hermes-agent"]),
        ("http://127.0.0.1:11434/v1/models", ""): (200, ["gemma4:e2b", "qwen3:8b"]),
    }))
    found = agent_finder.servers(home=tmp_path)
    assert [(s["name"], s["key"], s["model"], s["ok"]) for s in found] == [
        ("Hermes", "hk-123", "hermes-agent", True), ("Ollama", "", "", True)]


def test_a_server_that_wants_a_key_brepper_lacks_is_still_listed(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_finder.requests, "get", fake_get({
        ("http://127.0.0.1:8642/v1/models", ""): (401, []),
    }))
    assert [(s["name"], s["ok"]) for s in agent_finder.servers(home=tmp_path)] == [("Hermes", False)]
    assert agent_finder.hermes_key(tmp_path) == ""


def test_claude_install_command_fits_the_system(monkeypatch):
    monkeypatch.setattr(agent_finder.sys, "platform", "win32")
    assert agent_finder.claude_install_command().startswith("irm ") and agent_finder.claude_install_shell() == "PowerShell"
    monkeypatch.setattr(agent_finder.sys, "platform", "linux")
    assert "install.sh | bash" in agent_finder.claude_install_command()


def test_hermes_lives_in_localappdata_on_windows(monkeypatch, tmp_path):
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setattr(agent_finder.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert agent_finder.hermes_home() == tmp_path / "hermes"
    (tmp_path / "hermes").mkdir()
    (tmp_path / "hermes" / ".env").write_text("API_SERVER_KEY=win-key-0123456789\n")
    assert agent_finder.hermes_key() == "win-key-0123456789"
    monkeypatch.setattr(agent_finder.shutil, "which", lambda name: None)
    assert agent_finder.hermes_program() == ""
    (tmp_path / "hermes" / "bin").mkdir()
    (tmp_path / "hermes" / "bin" / "hermes.exe").write_text("")
    assert agent_finder.hermes_program() == str(tmp_path / "hermes" / "bin" / "hermes.exe")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "elsewhere"))
    assert agent_finder.hermes_home() == tmp_path / "elsewhere"


def test_hermes_url_follows_its_port(tmp_path):
    assert agent_finder.hermes_url(tmp_path) == "http://127.0.0.1:8642/v1"
    (tmp_path / ".env").write_text("export API_SERVER_PORT=8650\n")
    assert agent_finder.hermes_url(tmp_path) == "http://127.0.0.1:8650/v1"


def fake_hermes(monkeypatch, tmp_path, fail=()):
    """hermes that writes API_SERVER_KEY into tmp_path/.env like `config set` does; fail: commands that fail."""
    calls = []

    def run(prog, args, timeout=120):
        calls.append(" ".join(args))
        if any(" ".join(args).startswith(f) for f in fail):
            raise agent_finder.HermesSetupError(" ".join(args[:2]) + ": refused")
        if args[:3] == ["config", "set", "API_SERVER_KEY"]:
            (tmp_path / ".env").write_text(f"API_SERVER_KEY={args[3]}\n")
        return ""
    monkeypatch.setattr(agent_finder, "_hermes", run)
    monkeypatch.setattr(agent_finder, "hermes_program", lambda: "/usr/bin/hermes")
    return calls


def test_enable_hermes_makes_a_key_switches_the_api_on_and_waits(monkeypatch, tmp_path):
    calls = fake_hermes(monkeypatch, tmp_path)
    tries = []

    def probe(url, key="", timeout=1.0):
        tries.append(key)
        return ("ok", ["hermes-agent"]) if len(tries) >= 2 else ("", [])
    monkeypatch.setattr(agent_finder, "probe", probe)
    monkeypatch.setattr(agent_finder.time, "sleep", lambda s: None)
    steps = []
    srv = agent_finder.enable_hermes(progress=steps.append, home=tmp_path)
    key = agent_finder.hermes_key(tmp_path)
    assert len(key) >= agent_finder.KEY_MIN and srv == {
        "name": "Hermes", "url": "http://127.0.0.1:8642/v1", "key": key, "model": "hermes-agent", "ok": True}
    assert calls == ["config set API_SERVER_KEY " + key, "config set API_SERVER_ENABLED true",
                     "gateway install --if-missing --start-on-login --no-start-now", "gateway restart"]
    assert steps == ["key", "api", "gateway", "wait"] and set(tries) == {key}


def test_enable_hermes_keeps_an_existing_key_and_starts_a_stopped_gateway(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("API_SERVER_KEY=already-there-0123456789\n")
    calls = fake_hermes(monkeypatch, tmp_path, fail=("gateway restart",))
    monkeypatch.setattr(agent_finder, "probe", lambda url, key="", timeout=1.0: ("ok", ["a", "b"]))
    srv = agent_finder.enable_hermes(home=tmp_path)
    assert srv["key"] == "already-there-0123456789" and srv["model"] == ""
    assert not any(c.startswith("config set API_SERVER_KEY") for c in calls)
    assert calls[-2:] == ["gateway restart", "gateway start"]


def test_enable_hermes_that_never_answers_says_so(monkeypatch, tmp_path):
    fake_hermes(monkeypatch, tmp_path)
    monkeypatch.setattr(agent_finder, "probe", lambda url, key="", timeout=1.0: ("", []))
    monkeypatch.setattr(agent_finder.time, "sleep", lambda s: None)
    with pytest.raises(agent_finder.HermesSetupError, match="did not answer"):
        agent_finder.enable_hermes(home=tmp_path, wait_s=0)


def test_hermes_setup_errors_speak_the_language_of_the_window(monkeypatch, tmp_path):
    import i18n
    import subprocess

    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "no service manager here")
    monkeypatch.setattr(agent_finder.subprocess, "run", run)
    monkeypatch.setattr(agent_finder, "hermes_program", lambda: "/usr/bin/hermes")
    before = i18n.language()
    i18n.set_language("de")
    try:
        with pytest.raises(agent_finder.HermesSetupError) as e:
            agent_finder.enable_hermes(home=tmp_path, wait_s=0)
        assert str(e.value) == "„hermes config set“ ist fehlgeschlagen: no service manager here"
        monkeypatch.setattr(agent_finder, "hermes_program", lambda: "")
        with pytest.raises(agent_finder.HermesSetupError, match="nicht installiert"):
            agent_finder.enable_hermes(home=tmp_path)
    finally:
        i18n.set_language(before)
