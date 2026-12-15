"""Webhooks found in what is pasted or dropped (webhook_import.py)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import webhook_import as wi

HA = "http://192.168.0.20:8123"
KEY = "Qw3rTy7uIo9pAs1dFg5hJk2L"            # the 24 random characters of a Home Assistant webhook id


def test_lines_with_a_name_in_front_and_addresses_alone():
    text = (f"Licht an: {HA}/api/webhook/licht-{KEY}\n"
            f"{HA}/api/webhook/steckdose-an-{KEY[::-1]}\n"
            "- https://n8n.example.com/webhook/0f2c1a3e-1111-2222-3333-444455556666\n"
            "Mail sortieren – https://n8n.example.com/webhook-test/mail.\n"
            "URL: https://hooks.example.com/abc\n")
    found = wi.find(text)
    assert [(i["name"], i["how"], i["kind"]) for i in found] == [
        ("Licht an", "line", wi.HA), ("Steckdose an", "path", wi.HA), ("", "", wi.N8N),
        ("Mail sortieren", "line", wi.N8N), ("Abc", "path", "")]
    assert found[3]["url"] == "https://n8n.example.com/webhook-test/mail"          # the full stop is not in it
    assert "test address" in found[3]["note"]
    assert all(i["output"] == "quiet" for i in found)
    assert all(not i["context"] or "http" not in i["context"] for i in found)


def test_the_same_address_twice_is_one_and_one_on_the_circle_is_marked():
    url = f"{HA}/api/webhook/licht-{KEY}"
    found = wi.find(f"{url}\nLicht: {url}", existing=[url])
    assert len(found) == 1 and found[0]["known"]


def test_an_n8n_workflow_gives_its_webhooks_with_what_is_wrong_with_them():
    flow = {"name": "Steckdose schalten", "active": False, "nodes": [
        {"type": "n8n-nodes-base.webhook", "name": "Webhook",
         "parameters": {"path": "steckdose", "httpMethod": "POST", "responseMode": "lastNode"}},
        {"type": "n8n-nodes-base.webhook", "name": "Status abfragen", "parameters": {"path": "status"}},
        {"type": "n8n-nodes-base.webhook", "name": "Off", "disabled": True, "parameters": {"path": "x"}},
        {"type": "n8n-nodes-base.webhook", "name": "Per user", "parameters": {"path": "user/:id"}},
        {"type": "n8n-nodes-base.homeAssistant", "name": "Schalten", "parameters": {}}]}
    found = wi.find(json.dumps(flow))
    assert [(i["name"], i["path"], i["output"]) for i in found] == [
        ("Steckdose schalten", "webhook/steckdose", "window"), ("Steckdose schalten", "webhook/status", "quiet")]
    assert "switch it on" in found[0]["note"] and "GET" not in found[0]["note"]
    assert "GET" in found[1]["note"]                                        # n8n's Webhook node listens for GET by default
    assert "Schalten (homeAssistant)" in found[0]["context"]
    # Nodes copied from the canvas: no workflow name, the node's own name.
    copied = {"nodes": [dict(flow["nodes"][1], parameters={"path": "status", "httpMethod": ["GET", "POST"]})],
              "connections": {}}
    [one] = wi.find(json.dumps(copied))
    assert one["name"] == "Status abfragen" and not one["note"]


def test_a_node_red_flow_gives_its_http_in_nodes():
    nodes = [{"id": "t1", "type": "tab", "label": "Haus"},
             {"id": "a", "z": "t1", "type": "http in", "url": "/licht", "method": "post", "name": ""},
             {"id": "b", "z": "t1", "type": "http response"},
             {"id": "t2", "type": "tab", "label": "Flow 1"},
             {"id": "c", "z": "t2", "type": "http in", "url": "/status", "method": "get", "name": "Status"}]
    found = wi.find(json.dumps(nodes))
    assert [(i["name"], i["path"], i["kind"], i["output"]) for i in found] == [
        ("Licht", "/licht", wi.NODE_RED, "window"), ("Status", "/status", wi.NODE_RED, "quiet")]
    assert not found[0]["note"] and "GET" in found[1]["note"]


AUTOMATIONS = f"""- id: '1'
  alias: Steckdose an
  triggers:
  - trigger: webhook
    webhook_id: steckdose-an-{KEY}
    local_only: true
  actions:
  - action: switch.turn_on
    target:
      entity_id: switch.steckdose
- id: '2'
  alias: Licht
  triggers:
  - trigger: time
    at: '07:00'
"""


def test_home_assistant_automations_need_their_server_and_keep_their_id_from_the_model():
    [one] = wi.find(AUTOMATIONS)
    assert (one["name"], one["how"], one["kind"]) == ("Steckdose an", "file", wi.HA)
    assert one["path"] == f"api/webhook/steckdose-an-{KEY}" and not one["url"]
    assert KEY not in one["context"] and "switch.turn_on" in one["context"]
    assert wi.address(one, {}) == ""
    servers = wi.bases([one], existing=[f"{HA}/api/webhook/other", "https://n8n.example.com/webhook/x"])
    assert servers == {wi.HA: HA, wi.N8N: "https://n8n.example.com"}
    assert wi.address(one, servers) == f"{HA}/api/webhook/steckdose-an-{KEY}"


def test_an_address_pasted_with_its_automation_takes_the_automations_name():
    single = f"alias: Steckdose an\ntriggers:\n  - trigger: webhook\n    webhook_id: \"x-{KEY}\"\nactions: []\n"
    [one] = wi.find(f"{HA}/api/webhook/x-{KEY}\n{single}")
    assert one["url"] == f"{HA}/api/webhook/x-{KEY}" and one["name"] == "Steckdose an"
    assert KEY not in one["context"] and HA not in one["context"]


def test_json_from_the_home_assistant_api_and_any_json_with_addresses():
    auto = {"alias": "Licht", "triggers": [{"trigger": "webhook", "webhook_id": f"l-{KEY}"}], "actions": []}
    assert [i["path"] for i in wi.find(json.dumps([auto]))] == [f"api/webhook/l-{KEY}"]
    other = {"hooks": [{"title": "Rechnung ablegen", "url": "https://make.example.com/hook/abc"}]}
    [one] = wi.find(json.dumps(other))
    assert (one["name"], one["url"]) == ("Rechnung ablegen", "https://make.example.com/hook/abc")


@pytest.mark.parametrize("path,name", [
    (f"/api/webhook/-{KEY}", ""), (f"/api/webhook/{KEY}", ""), ("/api/webhook/kaffee_maschine", "Kaffee maschine"),
    ("/webhook/0f2c1a3e-1111-2222-3333-444455556666", ""), ("/webhook/mail-sortieren", "Mail sortieren"),
    ("/hook/a1b2c3d4e5f6g7h8", ""), ("/", "")])
def test_names_from_an_address(path, name):
    assert wi.name_from_path("https://h" + path) == name


def test_the_text_models_answer_is_read_also_in_a_code_block():
    reply = 'Gern:\n```json\n[{"n": 1, "name": "Licht an", "about": "Schaltet das Licht ein."},\n {"n": "x"}]\n```'
    assert wi.parse_names(reply) == {1: {"name": "Licht an", "about": "Schaltet das Licht ein."}}
    assert wi.parse_names("Keine Ahnung.") == {} and wi.parse_names("[nicht json]") == {}


def test_the_text_model_sees_no_address_and_no_key(monkeypatch):
    import polish
    seen = []

    class Model:
        def wait_ready(self, timeout=None):
            return True

        def chat(self, messages, max_tokens, timeout):
            seen.append(messages)
            return '[{"n": 1, "name": "Steckdose", "about": "Schaltet sie."}]'
    monkeypatch.setattr(polish, "get_server", lambda cfg: Model())
    items = wi.find(f"{HA}/api/webhook/steckdose-{KEY}\n{AUTOMATIONS}")
    assert wi.suggest({}, items) == {1: {"name": "Steckdose", "about": "Schaltet sie."}}
    sent = json.dumps(seen[0])
    assert KEY not in sent and "192.168.0.20" not in sent and "steckdose" in sent.lower()
    monkeypatch.setattr(polish, "get_server", lambda cfg: None)
    assert wi.suggest({}, items) is None


def test_looking_in_the_network_finds_the_server_by_what_it_answers():
    class HomeAssistant(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'[{"step": "user", "done": true}]' if self.path == "/api/onboarding" else b"<title>x</title>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), HomeAssistant)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        assert wi.search(wi.HA, hosts=["127.0.0.1"], port=port) == [f"http://127.0.0.1:{port}"]
        assert wi.search(wi.N8N, hosts=["127.0.0.1"], port=port) == []          # open, but not n8n
    finally:
        server.shutdown()
        server.server_close()


def test_the_one_new_webhook_on_the_clipboard_is_taken_and_nothing_else():
    base = "http://192.168.0.223:8123/api/webhook/"
    item = wi.from_clipboard(f"{base}steckdose-{KEY}")
    assert item["url"] == f"{base}steckdose-{KEY}" and item["name"] == "Steckdose" and item["output"] == "quiet"
    assert wi.from_clipboard(f"Licht an: {base}-{KEY}")["name"] == "Licht an"
    assert wi.from_clipboard("https://hook.eu1.make.com/abc123def456")["url"] == "https://hook.eu1.make.com/abc123def456"
    assert wi.from_clipboard("https://example.org/rezepte/kuchen") is None           # a link, no webhook
    assert wi.from_clipboard(f"{base}a-{KEY}\n{base}b-{KEY}") is None                # two: no guess
    assert wi.from_clipboard(f"{base}steckdose-{KEY}", [f"{base}steckdose-{KEY}"]) is None   # on the circle
    # Home Assistant's trigger copied as YAML: only the webhook_id; the
    # server comes from the user's other webhooks, without one it is not offered.
    trigger = (f"trigger: webhook\nwebhook_id: steckdose-aus-{KEY}\nallowed_methods:\n  - POST\n"
               "local_only: true\n")
    assert wi.from_clipboard(trigger) is None
    item = wi.from_clipboard(trigger, [f"{base}haus-{KEY}", ""])
    assert item["url"] == f"{base}steckdose-aus-{KEY}" and item["name"] == "Steckdose aus"
    assert wi.from_clipboard(trigger, [f"{base}haus-{KEY}", f"{base}steckdose-aus-{KEY}"]) is None   # on the circle
    assert wi.from_clipboard("") is None and wi.from_clipboard(None) is None
