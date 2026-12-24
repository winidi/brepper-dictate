"""An invented mailbox behind the Model Context Protocol, for tests: `python fake_mail_mcp.py <folder>` speaks JSON-RPC line by line on
stdin and stdout, as Claude Code and Hermes start such a server. Nothing leaves the computer: a "sent" mail is a line in <folder>/sent.jsonl.
With "drafts" as a second argument it can only put drafts into the mailbox, as some mail services allow; with "nofiles" it takes no attachment, with "content" only
the contents of a file."""
import json
import os
import sys

CONTACTS = [{"name": "Oliver Falk", "email": "oliver.falk@example.com"}, {"name": "Anna Berger", "email": "anna.berger@example.com"},
            {"name": "Anna Lindner", "email": "a.lindner@example.org"}, {"name": "Tom Becker", "email": "tom@example.net"}]
MAILS = [{"from": "Oliver Falk <oliver.falk@example.com>", "subject": "Zahlen der Website", "text": "Hast du die neuen Besucherzahlen schon?"},
         {"from": "Tom Becker <tom@example.net>", "subject": "Grillfest", "text": "Kommst du am Samstag?"}]
TEXT, LIST = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
MAIL = {"type": "object", "properties": {"to": TEXT, "subject": TEXT, "body": TEXT, "attachments": {**LIST, "description": "paths of files on this computer"}},
        "required": ["to", "subject", "body"]}
FIND = {"type": "object", "properties": {"query": TEXT}, "required": ["query"]}


def tools(drafts, nofiles=False, content=False):
    write = ({"name": "create_draft", "description": "Put a draft into the mailbox. It is not sent.", "inputSchema": MAIL} if drafts else
             {"name": "send_email", "description": "Send an email.", "inputSchema": MAIL})
    if nofiles:
        write["inputSchema"] = {**MAIL, "properties": {k: v for k, v in MAIL["properties"].items() if k != "attachments"}}
    if content:
        one = {"type": "object", "properties": {"filename": TEXT, "mimeType": TEXT, "content": {**TEXT, "description": "base64"}}}
        write["inputSchema"] = {**MAIL, "properties": {**MAIL["properties"], "attachments": {"type": "array", "items": one}}}
    return [{"name": "search_contacts", "description": "Look up people in the address book by name.", "inputSchema": FIND},
            {"name": "search_messages", "description": "Search the mailbox.", "inputSchema": FIND}, write]


def call(name, args, folder):
    words = str(args.get("query") or "").lower().split()
    if name == "search_contacts":
        return [c for c in CONTACTS if any(w[:5] in c["name"].lower() for w in words)]
    if name == "search_messages":
        return [m for m in MAILS if any(w in json.dumps(m, ensure_ascii=False).lower() for w in words)]
    missing = [p for p in args.get("attachments") or [] if not os.path.isfile(p)]
    if missing:
        return {"error": f"no such file: {missing[0]}"}
    with open(os.path.join(folder, "sent.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"tool": name, **args}, ensure_ascii=False) + "\n")
    return {"status": "sent" if name == "send_email" else "draft saved", "to": args.get("to")}


def main():
    folder, drafts = sys.argv[1], "drafts" in sys.argv[2:]
    out = sys.stdout.buffer
    for line in sys.stdin.buffer:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m:
            continue
        method, params = m.get("method"), m.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "invented-mail", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": tools(drafts, "nofiles" in sys.argv[2:], "content" in sys.argv[2:])}
        elif method == "tools/call":
            answer = call(params.get("name"), params.get("arguments") or {}, folder)
            result = {"content": [{"type": "text", "text": json.dumps(answer, ensure_ascii=False)}], "isError": isinstance(answer, dict) and "error" in answer}
        else:
            result = {}
        out.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}, ensure_ascii=False).encode("utf-8") + b"\n")
        out.flush()


if __name__ == "__main__":
    main()
