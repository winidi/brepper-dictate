"""Brepper's own receiver and bridge (recall_server.py) for real.mjs, without Brepper around it: takes commands
as JSON lines ({"op", "args"} for the bridge, {"secret"} for a new pair, {"settings"}), answers with JSON lines."""
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import recall_server  # noqa: E402

lock = threading.Lock()


def say(**what):
    with lock:
        sys.stdout.write(json.dumps(what) + "\n")
        sys.stdout.flush()


class Service:
    settings = {"recall": True, "paused": False, "typed": True, "secretPages": True, "categories": {}, "blocklist": []}
    secret = bytes.fromhex(sys.argv[1])

    def __init__(self):
        self.bridge = recall_server.Bridge(settings=lambda: self.settings, build=lambda: "")

    def take(self, batch):
        say(batch=[b.get("text", "") for b in batch.get("blocks", [])])
        return True


service = Service()
server = recall_server.RecallServer(service, 0, secret=lambda: service.secret)
if not server.start():
    say(error=server.error)
    sys.exit(1)
say(port=server._http.server_port)


def ask(number, op, args):
    try:
        say(id=number, answer=service.bridge.call(op, timeout=40, **args))
    except recall_server.BridgeError as e:
        say(id=number, error=str(e), kind=e.kind)


for line in sys.stdin:
    m = json.loads(line)
    if "secret" in m:
        service.secret = bytes.fromhex(m["secret"])
        say(id=m["id"], answer={})
    elif "settings" in m:
        service.settings = m["settings"]
        service.bridge.push_settings()
        say(id=m["id"], answer={})
    elif m["op"] == "clients":
        say(id=m["id"], answer={"clients": service.bridge.clients()})
    else:
        threading.Thread(target=ask, args=(m["id"], m["op"], m.get("args", {})), daemon=True).start()
server.stop()
