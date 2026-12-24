"""An email out of the card through Claude Code, with the person's own mail connector, one step at a time under Brepper's eye.

    tools(cfg)              the names of the tools Claude has there; asked of the program itself, without a question to the model
    ability(names)          "send", "draft" or "": what these tools can do with an email
    Runner(cfg, gate)       one short conversation in which every single tool call is put to gate(name, input) first

claude_code.ClaudeCodeClient allows a server's tools as a whole, which is right for a talk in the answer window. Here one exact email
goes out, so each call is looked at before it runs: Claude Code asks through its hook "PreToolUse" (it comes before every rule in the
person's own settings), and only the tool for this email, with this address, this subject, this text and this file, gets a yes
(gate_for). No file tools, no shell, no web: the file is named by its path, and the connector takes it from there.

The control lines are those of the Claude Agent SDK (MIT): "initialize" with hooks, "mcp_status", "hook_callback", "can_use_tool".
"""
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time

import bot
import claude_code
import core
from i18n import tr

START_S = 12                    # the servers need a moment until they are there
TURN_S = 120

_MAIL = re.compile(r"mail|outlook|smtp|imap|exchange|himalaya|fastmail|proton", re.I)
_SEND = re.compile(r"(?:^|_)(?:send|reply|forward)(?:_|$)|send(?:e?mail|message)|(?:mail|message)_?send", re.I)
_DRAFT = re.compile(r"(?:create|save|make|new|compose|write|add)_?(?:an?_)?(?:e?mail_?)?draft|draft_?(?:e?mail|create|message)", re.I)
_READS = re.compile(r"(?:^|_)(?:search|find|list|get|read|lookup|look_up|query|fetch)(?:_|$)", re.I)
_WRITES = re.compile(r"send|create|delete|remove|update|modify|trash|move|label|archive|reply|forward|draft|write|set|add|mark|unsubscribe|upload|share", re.I)
_PEOPLE = re.compile(r"contact|people|person|address|directory|mail|message|thread", re.I)


def _parts(name) -> tuple:
    server, _, tool = name[len("mcp__"):].partition("__") if name.startswith("mcp__") else ("", "", name)
    return server, re.sub(r"(?<=[a-z])(?=[A-Z])", "_", tool).lower().replace("-", "_")


def _of_mail(name) -> bool:
    server, tool = _parts(name)
    return bool(_MAIL.search(server) or _MAIL.search(tool))


def sends(name) -> bool:
    return _of_mail(name) and bool(_SEND.search(_parts(name)[1])) and not _DRAFT.search(_parts(name)[1]) and not re.search(r"reply|forward", _parts(name)[1])


def drafts(name) -> bool:
    return _of_mail(name) and bool(_DRAFT.search(_parts(name)[1]))


def looks_up(name) -> bool:
    """Does this tool only read, and people or mails at that?"""
    server, tool = _parts(name)
    return bool(_READS.search(tool)) and not _WRITES.search(re.sub(r"address", "", tool)) and bool(_PEOPLE.search(tool) or _MAIL.search(server))


def ability(names) -> str:
    return "send" if any(map(sends, names)) else "draft" if any(map(drafts, names)) else ""


def ready(cfg) -> bool:
    """Is Claude Code on, and is there anything it could have mail through?"""
    return claude_code.enabled(cfg) and (claude_code.own_setup(cfg) or bool(claude_code.mcp_servers()))


def command(cfg, system_file, model="") -> list:
    args = [claude_code.program(), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-chrome", "--system-prompt-file", str(system_file),
            "--tools", "", "--permission-prompt-tool", "stdio", "--model", model or str(cfg.get("claude_code_model") or "").strip() or "haiku"]
    args += ["--setting-sources", "user" if claude_code.own_setup(cfg) else "", "--disable-slash-commands"]
    if not claude_code.own_setup(cfg):
        args.append("--strict-mcp-config")
    if claude_code.mcp_servers():
        args += ["--mcp-config", str(claude_code.MCP_FILE)]
    return args


class Runner:
    """Claude Code with an open line to it. gate(name, input): "" lets the call run, a sentence refuses it and says why."""

    def __init__(self, cfg, system="You help the email program Brepper.", gate=None, model=""):
        self.cfg, self.system, self.gate, self.model = cfg, system, gate or (lambda name, given, call=None: "Not now."), model
        self.calls = []                 # [name, input, result, went wrong] of every call that was let through
        self.refused = []               # (name, why)
        self._ids, self._n = {}, 0
        self._proc = self._file = None
        self._lines = queue.Queue()
        self._lock = threading.Lock()
        self._cancelled = False

    def __enter__(self):
        claude_code.WORK_DIR.mkdir(parents=True, exist_ok=True)
        fd, self._file = tempfile.mkstemp(prefix="mail-", suffix=".txt", dir=claude_code.WORK_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(self.system)
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            self._proc = subprocess.Popen(command(self.cfg, self._file, self.model), cwd=claude_code.WORK_DIR, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=flags)
        except OSError:
            os.unlink(self._file)
            raise
        threading.Thread(target=self._pump, args=(self._proc,), name="claude-mail", daemon=True).start()
        self._say({"type": "control_request", "request_id": "begin", "request": {"subtype": "initialize", "hooks": {"PreToolUse": [{"matcher": None, "hookCallbackIds": ["gate"]}]}}})
        return self

    def __exit__(self, *exc):
        core.kill_tree(self._proc)
        self._proc.wait()
        try:
            os.unlink(self._file)
        except OSError:
            pass

    def cancel(self):
        self._cancelled = True
        core.kill_tree(self._proc)

    def _pump(self, proc):
        for line in proc.stdout:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                self._lines.put(data)
        self._lines.put(None)

    def _say(self, what):
        with self._lock:
            try:
                self._proc.stdin.write(json.dumps(what) + "\n")
                self._proc.stdin.flush()
            except (OSError, ValueError):
                pass                    # it ended: the pump says so

    def _next(self, until):
        """The next line, None when the time is up. RuntimeError when the program ended."""
        while True:
            if self._cancelled:
                raise RuntimeError(tr("Stopped."))
            left = until - time.monotonic()
            if left <= 0:
                return None
            try:
                data = self._lines.get(timeout=min(left, 0.2))
            except queue.Empty:
                continue
            if data is None:
                raise RuntimeError(tr("Claude Code ended without an answer."))
            return data

    def tools(self, wait=START_S) -> list:
        """The names of all tools of the servers that are connected."""
        until = time.monotonic() + wait
        names = []
        while time.monotonic() < until:
            self._n += 1
            mine = f"status{self._n}"
            self._say({"type": "control_request", "request_id": mine, "request": {"subtype": "mcp_status"}})
            while True:
                data = self._next(until)
                if data is None:
                    return names
                response = data.get("response") if data.get("type") == "control_response" else None
                if isinstance(response, dict) and response.get("request_id") == mine:
                    break
            servers = (response.get("response") or {}).get("mcpServers") or []
            names = [f"mcp__{re.sub(r'[^A-Za-z0-9_-]', '_', str(s.get('name')))}__{t.get('name')}" for s in servers if isinstance(s, dict) and s.get("status") == "connected"
                     for t in s.get("tools") or [] if isinstance(t, dict) and t.get("name")]
            if not any(isinstance(s, dict) and s.get("status") == "pending" for s in servers):
                return names
            time.sleep(0.3)
        return names

    def ask(self, text, limit=TURN_S):
        """One question. bot.Progress per tool; the whole answer is in .answer afterwards."""
        self.answer = ""
        self._say({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}})
        until = time.monotonic() + limit
        while True:
            data = self._next(until)
            if data is None:
                raise RuntimeError(tr("Claude did not answer in time."))
            kind = data.get("type")
            if kind == "control_request":
                self._answer(data)
            elif kind == "assistant":
                for block in (data.get("message") or {}).get("content") or []:
                    if block.get("type") == "tool_use":
                        self._ids[block.get("id")] = [block.get("name") or "", block.get("input") or {}, "", False]
                        step = bot.progress_of_call(block.get("name") or "", "")
                        if step is not None:
                            yield step
            elif kind == "user":
                content = (data.get("message") or {}).get("content")
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id") in self._ids:
                        call = self._ids.pop(block["tool_use_id"])
                        call[2], call[3] = claude_code._text_of(block.get("content")), bool(block.get("is_error"))
                        self.calls.append(call)
            elif kind == "result":
                self.answer = str(data.get("result") or "")
                if data.get("is_error"):
                    raise RuntimeError(self.answer[:300] or tr("Claude Code reported an error."))
                return

    def _answer(self, data):
        """May this call run? Asked twice by Claude Code: by its hook, always, and by its question for a permission, where no rule allows the tool yet."""
        asked = data.get("request") or {}
        kind = asked.get("subtype")
        if kind == "hook_callback":
            given = asked.get("input") or {}
            why = self._judge(given.get("tool_name") or "", given.get("tool_input") or {}, asked.get("tool_use_id") or given.get("tool_use_id"))
            answer = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny" if why else "allow", "permissionDecisionReason": why or "The person said yes to it."}}
        elif kind == "can_use_tool":
            why = self._judge(asked.get("tool_name") or "", asked.get("input") or {}, asked.get("tool_use_id"))
            answer = {"behavior": "deny", "message": why} if why else {"behavior": "allow", "updatedInput": asked.get("input") or {}}
        else:
            self._say({"type": "control_response", "response": {"subtype": "error", "request_id": data.get("request_id"), "error": "not known here"}})
            return
        self._say({"type": "control_response", "response": {"subtype": "success", "request_id": data.get("request_id"), "response": answer}})

    def _judge(self, name, given, call) -> str:
        try:
            why = self.gate(name, given, call)
        except Exception as e:  # noqa: BLE001 — a gate that fails stays shut
            core.log.exception("claude mail: the gate")
            why = f"Brepper could not look at it ({type(e).__name__})."
        if why:
            self.refused.append((name, why))
            core.log.info("claude mail: %s refused: %s", claude_code.tool_label(name), why)
        return why


def tools(cfg) -> list:
    """What Claude has at hand here. Costs a second and no question to the model."""
    with Runner(cfg) as r:
        return r.tools()


# ---------------------------------------------------------------- what may run

_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")


def _strings(value, key=""):
    """(the key it stands under, the text) of every text in a call."""
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v, key)
    elif value is not None and not isinstance(value, bool):
        yield key, str(value)


def _same_text(a, b) -> bool:
    plain = lambda t: re.sub(r"\W+", " ", re.sub(r"&(?:nbsp|amp|lt|gt|quot|#\d+);", " ", re.sub(r"<[^>\n]{1,200}>", " ", t))).strip().lower()     # noqa: E731
    return plain(a) == plain(b)


_MINE = re.compile(r"^(?:from|sender|account|user|user_?id|identity|mailbox)\w*$", re.I)        # who sends it: not a receiver


def gate_for(addresses, subject, body, paths, may, field=""):
    """A gate for exactly this email. may(name): is it a tool for it? field: where the tool takes a file. One call goes through; the same call may be asked about twice."""
    mine, let = {a.lower() for a in addresses}, []

    def gate(name, given, call=None):
        if not may(name):
            return "Only the one tool that is needed for this email may run."
        if let and call != let[0]:
            return "It went out already. Say SENT."
        texts = list(_strings(given))
        whom = {a.lower() for k, t in texts if not (_MINE.match(k) or _same_text(t, subject) or _same_text(t, body)) for a in _ADDRESS.findall(t)}
        if whom - mine:
            return f"Only to {', '.join(sorted(mine))}, as the person said yes to."
        if mine - whom:
            return f"It has to go to {', '.join(sorted(mine))}."
        if not any(re.match(r"subject|title", k, re.I) and _same_text(t, subject) for k, t in texts):
            return "The subject has to be exactly the one given."
        if not any(_same_text(t, body) for k, t in texts if not re.match(r"subject|title", k, re.I)):
            return "The text has to be exactly the one given, word for word."
        there = [t.replace("\\", "/").lower() for _k, t in _strings(given.get(field) if field else given) if len(t) < 1000 and not _same_text(t, body)]
        lost = [p for p in paths if not any(p.replace("\\", "/").lower() in t for t in there)]
        if lost:
            return f"The file is missing{f' in {field}' if field else ''}: {', '.join(lost)}. If this tool takes no file, say FAILED: no attachment."
        if [t for k, t in texts if re.search(r"attach|file|path", k, re.I) and re.search(r"[\\/]", t) and t.replace("\\", "/").lower() not in {p.replace("\\", "/").lower() for p in paths}]:
            return "Only the files the person said yes to."
        if not let:
            let.append(call)
        return ""
    return gate


def gate_to_look_up(name, given, call=None):
    return "" if looks_up(name) else "Only looking for the address: search contacts or messages."
