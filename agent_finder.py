"""What "Ask your bot" could talk to on this computer, found for the set-up:
Claude Code, Pi and Hermes (programs), and chat servers on their usual ports
(Hermes, Ollama, LM Studio, llama.cpp). No Qt; scan() may take a second or
two, so it runs in a thread.

Only this computer is looked at (127.0.0.1), and only for a list of models:
nothing is asked and nothing is sent.

Hermes answers other programs only through its gateway's API server, which
is off until switched on. enable_hermes() does what Hermes' own guide says
(hermes config set API_SERVER_ENABLED true, an API_SERVER_KEY, hermes gateway
install / restart), when the person clicks for it.
"""
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

from i18n import tr

# Usual addresses of OpenAI-compatible servers on this computer.
SERVERS = [
    ("Hermes", "http://127.0.0.1:8642/v1"),
    ("Ollama", "http://127.0.0.1:11434/v1"),
    ("LM Studio", "http://127.0.0.1:1234/v1"),
    ("llama.cpp / vLLM", "http://127.0.0.1:8080/v1"),
]

# Claude Code's own installer, as its documentation gives it.
CLAUDE_INSTALL = {
    "win32": "irm https://claude.ai/install.ps1 | iex",
    "other": "curl -fsSL https://claude.ai/install.sh | bash",
}


def claude_install_command() -> str:
    return CLAUDE_INSTALL["win32" if sys.platform == "win32" else "other"]


def claude_install_shell() -> str:
    """Where the command goes: PowerShell on Windows, a terminal elsewhere."""
    return "PowerShell" if sys.platform == "win32" else "Terminal"


# Hermes' own installer, as its documentation gives it.
HERMES_INSTALL = {
    "win32": "iex (irm https://hermes-agent.nousresearch.com/install.ps1)",
    "other": "curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash",
}
HERMES_PORT = 8642            # API_SERVER_PORT unless Hermes' .env says otherwise
HERMES_URL_DEFAULT = f"http://127.0.0.1:{HERMES_PORT}/v1"
HERMES_WAIT_S = 90.0          # after a restart, until the API answers
KEY_MIN = 16                  # Hermes refuses a shorter API_SERVER_KEY


class HermesSetupError(Exception):
    """Switching Hermes' API on did not work; the text says why."""


def hermes_install_command() -> str:
    return HERMES_INSTALL["win32" if sys.platform == "win32" else "other"]


def hermes_home() -> Path:
    """Where Hermes keeps its settings: HERMES_HOME, else %LOCALAPPDATA%\\hermes
    on Windows and ~/.hermes elsewhere (as Hermes itself decides)."""
    env = (os.environ.get("HERMES_HOME") or "").strip()
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = (os.environ.get("LOCALAPPDATA") or "").strip()
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "hermes"
    return Path.home() / ".hermes"


def hermes_program() -> str:
    """The hermes program, or "" when Hermes is not installed."""
    found = shutil.which("hermes")
    if found:
        return found
    if sys.platform == "win32":
        guesses = [hermes_home() / "bin" / "hermes.exe", hermes_home() / "bin" / "hermes.cmd"]
    else:
        guesses = [Path.home() / ".local" / "bin" / "hermes"]
    for guess in guesses:
        if guess.is_file() and (sys.platform == "win32" or os.access(guess, os.X_OK)):
            return str(guess)
    return ""


def hermes_env(name: str, home=None) -> str:
    """A value from Hermes' own .env, or ""."""
    home = Path(home) if home else hermes_home()
    try:
        text = (home / ".env").read_text(encoding="utf-8-sig")    # a BOM, as Windows editors write
    except (OSError, ValueError):                               # unreadable: as if it had no such line
        return ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def hermes_key(home=None) -> str:
    """The API_SERVER_KEY of Hermes on this computer (its own .env), or ""."""
    return hermes_env("API_SERVER_KEY", home)


def hermes_url(home=None) -> str:
    """Where Hermes' API answers: its port from the .env, else 8642."""
    port = hermes_env("API_SERVER_PORT", home)
    return f"http://127.0.0.1:{port if port.isdigit() else HERMES_PORT}/v1"


def _hermes(prog: str, args, timeout: float = 120) -> str:
    try:
        done = subprocess.run([prog, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise HermesSetupError(tr("“hermes {cmd}” did not finish within {s} seconds",
                                  cmd=" ".join(args[:2]), s=int(timeout)))
    except OSError as e:
        raise HermesSetupError(tr("“hermes {cmd}” could not start: {why}", cmd=" ".join(args[:2]), why=e))
    if done.returncode != 0:
        # Hermes' own words (English) after Brepper's sentence.
        why = (done.stderr or done.stdout or "").strip()[-300:] or str(done.returncode)
        raise HermesSetupError(tr("“hermes {cmd}” failed: {why}", cmd=" ".join(args[:2]), why=why))
    return done.stdout


def enable_hermes(progress=None, home=None, wait_s: float = HERMES_WAIT_S) -> dict:
    """Switch on Hermes' API for Brepper: keep its key or make one, turn the
    API server on, install the gateway to start at login (if it is not yet),
    restart it so it reads the change, and wait until the API answers.
    Returns the server, as servers() lists it. progress(text) tells each step."""
    say = progress or (lambda text: None)
    prog = hermes_program()
    if not prog:
        raise HermesSetupError(tr("Hermes is not installed on this computer"))
    key = hermes_key(home)
    say("key")
    if len(key) < KEY_MIN:
        key = "brepper-" + secrets.token_urlsafe(24)
        _hermes(prog, ["config", "set", "API_SERVER_KEY", key])
    say("api")
    _hermes(prog, ["config", "set", "API_SERVER_ENABLED", "true"])
    say("gateway")
    _hermes(prog, ["gateway", "install", "--if-missing", "--start-on-login", "--no-start-now"], timeout=180)
    try:
        _hermes(prog, ["gateway", "restart"], timeout=180)
    except HermesSetupError:
        _hermes(prog, ["gateway", "start"], timeout=180)
    say("wait")
    url = hermes_url(home)
    end = time.monotonic() + wait_s
    while True:
        status, models = probe(url, key, timeout=2.0)
        if status == "ok":
            return {"name": "Hermes", "url": url, "key": key, "model": models[0] if len(models) == 1 else "",
                    "ok": True}
        if time.monotonic() > end:
            raise HermesSetupError(
                tr("Hermes' gateway did not answer at {url}; it wants a different key", url=url)
                if status == "key" else tr("Hermes' gateway did not answer at {url}", url=url))
        time.sleep(1.0)


def probe(url: str, key: str = "", timeout: float = 1.0):
    """(status, models): "ok" with the model names, "key" when the server
    wants a key, "" when nothing answers there."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        r = requests.get(url.rstrip("/") + "/models", headers=headers, timeout=timeout)
    except requests.RequestException:
        return "", []
    if r.status_code in (401, 403):
        return "key", []
    if r.status_code != 200:
        return "", []
    try:
        data = r.json().get("data") or []
        return "ok", [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
    except (ValueError, AttributeError):
        return "", []


def servers(timeout: float = 1.0, home=None) -> list:
    """The chat servers answering on this computer, as dicts with name, url,
    key (Hermes' own, when it wants one and has it here), model (the only
    one, else "") and ok (False: it wants a key Brepper does not have)."""
    found = []
    for name, url in SERVERS:
        if name == "Hermes":
            url = hermes_url(home)
        status, models = probe(url, timeout=timeout)
        key = ""
        if status == "key" and name == "Hermes":
            key = hermes_key(home)
            if key:
                status, models = probe(url, key, timeout)
        if not status:
            continue
        found.append({"name": name, "url": url, "key": key if status == "ok" else "",
                      "model": models[0] if len(models) == 1 else "", "ok": status == "ok"})
    return found


def scan(timeout: float = 1.0, home=None) -> dict:
    """Everything at once: {"claude": path or "", "pi": path or "", "hermes": path or "",
    "servers": [...]}."""
    import claude_code
    import pi_agent
    return {"claude": claude_code.program(), "pi": pi_agent.program(), "hermes": hermes_program(),
            "servers": servers(timeout, home)}
