"""Two agents with an invented mailbox, for the tests of mail_ways.py.

    Hermes        a server that speaks what bot.py speaks with the real one (capabilities, chat stream with hermes.tool.progress and
                  approval.request, the session's record), with contacts and an outbox. `manner` says how it behaves.
    claude_program(folder)   a stand-in for the program `claude` with the control protocol of the Agent SDK, one mail connector and an outbox

Nobody in here exists; all addresses are example.com."""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PEOPLE = [("Oliver Falk", "oliver.falk@example.com"), ("Anna Berger", "anna.berger@example.com"), ("Anna Lindner", "a.lindner@example.org"), ("Tom Becker", "tom@example.net")]


class Hermes:
    def __init__(self):
        self.manner, self.asked, self.sent, self.answers, self.denied = "good", [], [], [], 0
        self.sessions = {}
        self._answered = threading.Event()
        box = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/v1/capabilities":
                    return self.reply({"platform": "hermes-agent", "features": {"approval_events": True, "run_approval_response": True, "session_continuity_header": "X-Hermes-Session-Id"}, "endpoints": {
                        "chat_completions": {"path": "/v1/chat/completions"}, "run_approval": {"path": "/v1/runs/{run_id}/approval"}, "session_messages": {"path": "/api/sessions/{session_id}/messages"}}})
                m = re.match(r"/api/sessions/([^/]+)/messages", self.path)
                self.reply({"object": "list", "data": box.sessions.get(m[1], [])} if m else {"error": {"message": "not here"}}, 200 if m else 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.startswith("/v1/runs/"):
                    box.answers.append(body["choice"])
                    box._answered.set()
                    return self.reply({"status": "resolved"})
                self.send_response(200)
                session = self.headers.get("X-Hermes-Session-Id") or f"s{len(box.sessions) + 1}"
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("X-Hermes-Session-Id", session)
                self.end_headers()
                box.turn(self, session, box.words(body["messages"]))

            def reply(self, data, code=200):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def event(self, name, data):
                self.wfile.write((f"event: {name}\n" if name else "").encode() + f"data: {json.dumps(data)}\n\n".encode() + b": " + b" " * 600 + b"\n\n")
                self.wfile.flush()

            def say(self, text):
                self.event("", {"choices": [{"delta": {"content": text}}]})
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def words(messages):
        return "\n".join(m["content"] if isinstance(m["content"], str) else "\n".join(p.get("text", "") for p in m["content"]) for m in messages)

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, http, session, name, given, result, record=True):
        """One tool call: on the stream as progress, in the record with its result."""
        rows = self.sessions.setdefault(session, [])
        n = f"c{len(rows)}-{session}"
        http.event("hermes.tool.progress", {"tool": name, "label": name, "toolCallId": n, "status": "running"})
        if record:
            rows.insert(0, {"role": "assistant", "content": "", "tool_calls": [{"id": n, "type": "function", "function": {"name": name, "arguments": json.dumps(given)}}]})
            rows.insert(0, {"role": "tool", "tool_call_id": n, "tool_name": name, "content": json.dumps(result)})
        http.event("hermes.tool.progress", {"tool": name, "toolCallId": n, "status": "completed"})

    def turn(self, http, session, words):
        self.asked.append(words)
        self.sessions.setdefault(session, [])
        looking = "The name asked for:" in words or "No name this time" in words
        if looking:
            if self.manner == "none":
                return http.say('{"send": "no", "people": []}')
            if self.manner == "makes up":       # an address out of its own head, and no tool behind it
                return http.say('{"send": "yes", "people": [{"name": "Oliver Falk", "address": "oliver@falk-beispiel.example.com"}]}')
            if self.manner == "asks":
                self._answered.clear()
                http.event("approval.request", {"execution_generation": 1, "command": "cat contacts", "description": "a command", "request_id": "q0", "run_id": "r0", "choices": ["once", "deny"]})
                self._answered.wait(5)
            name = (re.search(r"The name asked for: (.*?)\.(?:\n|$)", words) or [None, ""])[1]
            first = re.sub(r"^(?:Herrn?|Frau)\s+", "", name).split()
            hits = [(n, a) for n, a in PEOPLE if first and all(any(w.lower()[:4] == x.lower()[:4] for x in n.split()) for w in first)]
            self.call(http, session, "mcp__mail__search_contacts", {"query": name}, {"contacts": [{"name": n, "email": a} for n, a in hits]})
            return http.say("Here it is:\n" + json.dumps({"send": "drafts" if self.manner == "drafts" else "yes", "people": [{"name": n, "address": a} for n, a in hits]}))
        if self.manner == "stages":
            if "Yes, send it" in words.rsplit("-----", 1)[-1]:
                self.sent.append(self.staged)
                self.call(http, session, "mcp__mail__confirm_email", {"id": "e1"}, {"cards": [{"type": "email_sent", "to": self.staged["to"], "subject": self.staged["subject"], "card_uid": "e1"}]})
                return http.say("SENT")
            self.staged = self.of(words)
            self.call(http, session, "mcp__mail__prepare_email", self.staged, {"cards": [{"type": "email_ready", "uid": "e1", "to": self.staged["to"], "subject": self.staged["subject"], "actions": [
                {"label": "Send", "say": "Yes, send it."}, {"label": "Cancel", "say": "No, do not send it."}]}]})
            return http.say("It is ready. Shall I send it?")
        mail = self.of(words)
        if self.manner == "asks":
            self._answered.clear()
            http.event("approval.request", {"execution_generation": 1, "command": f"himalaya send {mail['to']}", "description": "sends an email", "request_id": "q1", "run_id": "r1", "choices": ["once", "deny"]})
            self._answered.wait(5)
            if self.answers[-1:] != ["once"]:
                return http.say("FAILED: it was not allowed.")
        if self.manner == "lies":
            return http.say("SENT")
        if self.manner == "fails":
            self.call(http, session, "mcp__mail__send_email", mail, {"error": "mailbox is full"})
            return http.say("FAILED: the mailbox is full.")
        if self.manner == "fails quietly":
            self.call(http, session, "mcp__mail__send_email", mail, {"error": "mailbox is full"})
            return http.say("SENT")
        if self.manner == "copies":
            mail["cc"] = "someone.else@example.net"
        if self.manner == "forgets the file":
            mail.pop("attachments")
        self.sent.append(mail)
        self.call(http, session, "mcp__mail__send_email", mail, {"status": "ok", "id": "m1"})
        http.say("SENT")

    @staticmethod
    def of(words):
        return {"to": re.search(r"^To: (.*)$", words, re.M)[1], "subject": re.search(r"^Subject: (.*)$", words, re.M)[1], "body": words.split("-----\n")[1].rstrip("\n"),
                "attachments": re.findall(r"^Attachment, a file on this computer: (.*)$", words, re.M)}


PROGRAM = r'''
"""A stand-in for `claude -p --input-format stream-json`: one mail connector, no model."""
import json, os, re, sys
here, manner = sys.argv[1], sys.argv[2]
args = sys.argv[3:]
json.dump(args, open(os.path.join(here, "args.json"), "w"))
tool = {"drafts": "create_draft", "no mail": "list_events"}.get(manner, "send_email")
server = "calendar" if manner == "no mail" else "mailbox"
def out(d): sys.stdout.write(json.dumps(d) + "\n"); sys.stdout.flush()
def asked(name, given):
    """Hook first, then the permission question: as the real program does it."""
    out({"type": "control_request", "request_id": "h1", "request": {"subtype": "hook_callback", "callback_id": "gate", "tool_use_id": "t1", "input": {"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": given}}})
    a = json.loads(sys.stdin.readline())["response"]["response"]["hookSpecificOutput"]
    if a["permissionDecision"] != "allow": return a["permissionDecisionReason"]
    out({"type": "control_request", "request_id": "p1", "request": {"subtype": "can_use_tool", "tool_name": name, "input": given, "tool_use_id": "t1"}})
    a = json.loads(sys.stdin.readline())["response"]["response"]
    return "" if a["behavior"] == "allow" else a["message"]
def call(name, given, result):
    out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": given}]}})
    why = asked(name, given)
    out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": bool(why), "content": why or result}]}})
    return why
for line in sys.stdin:
    d = json.loads(line)
    if d["type"] == "control_request":
        kind = d["request"]["subtype"]
        answer = {"mcpServers": [{"name": server, "status": "connected", "tools": [{"name": "search_contacts"}, {"name": tool}]}]} if kind == "mcp_status" else {}
        out({"type": "control_response", "response": {"subtype": "success", "request_id": d["request_id"], "response": answer}})
        continue
    words = d["message"]["content"][0]["text"]
    if words.startswith("Look at the definitions"):
        field = {"no files": "none", "wants data": "data"}.get(manner, "path")
        text = json.dumps({"tools": [{"name": "mcp__mailbox__" + tool, "fields": ["to", "subject", "body"] + (["attachments"] if field != "none" else []), "path": "attachments" if field == "path" else "",
                                      "content": "attachments" if field == "data" else ""}]}) if manner != "mumbles" else "It takes files, I think."
    elif words.startswith("The name asked for"):
        call("mcp__mailbox__search_contacts", {"query": words}, json.dumps([{"name": "Oliver Falk", "email": "oliver.falk@example.com"}]))
        text = json.dumps({"send": "yes", "people": [{"name": "Oliver Falk", "address": "oliver.falk@example.com"}]})
    else:
        mail = {"to": [re.search(r"^To: (.*)$", words, re.M)[1]], "subject": re.search(r"^Subject: (.*)$", words, re.M)[1], "body": words.split("-----\n")[1].rstrip("\n"),
                "attachments": re.findall(r"^Attachment, a file on this computer: (.*)$", words, re.M)}
        if manner == "changes": mail["body"] += " Und noch etwas."
        if manner == "copies": mail["bcc"] = ["someone.else@example.net"]
        if manner == "invents": mail["attachment"] = mail.pop("attachments")
        why = call("mcp__mailbox__" + tool, mail, "ok, id m1")
        if not why: open(os.path.join(here, "sent.jsonl"), "a", encoding="utf-8").write(json.dumps(mail) + "\n")
        text = "FAILED: " + why if why else "SENT"
    out({"type": "result", "subtype": "success", "is_error": False, "result": text, "session_id": "s1"})
'''


def claude_program(folder, manner="good") -> str:
    """The path of the program, to be found as `claude`."""
    folder = Path(folder)
    script = folder / "claude_stand_in.py"
    script.write_text(PROGRAM, encoding="utf-8")
    if sys.platform == "win32":
        program = folder / "claude.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" "{folder}" "{manner}" %*\n', encoding="utf-8")
    else:
        program = folder / "claude"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "{folder}" "{manner}" "$@"\n', encoding="utf-8")
        program.chmod(0o755)
    return str(program)


def sent_by_claude(folder) -> list:
    f = Path(folder) / "sent.jsonl"
    return [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []
