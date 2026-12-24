"""How an email finds its address and leaves (mail_ways.py, claude_mail.py): against two stand-in agents with an invented mailbox."""
import json
import time

import pytest

import bot
import claude_code
import claude_mail
import mail_draft
import mail_ways
from tests.fake_mail_agents import Hermes, claude_program, sent_by_claude
from tests.test_mail_draft import MAIL, Model, quiet, say, the_mail     # noqa: F401 — quiet: nothing real is opened

SAID = "Mach einen Screenshot vom Graphen, häng ihn an und schreib eine Mail an Oliver Falk, dass die Besucher gestiegen sind."


@pytest.fixture
def hermes():
    bot.BotClient._capabilities.clear()
    box = Hermes()
    yield box
    box.close()


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """claude("manner"): the settings with a Claude Code that behaves so."""
    def make(manner="good"):
        folder = tmp_path / "claude"
        folder.mkdir(exist_ok=True)
        path = claude_program(folder, manner)
        monkeypatch.setattr(claude_code, "program", lambda: path)
        monkeypatch.setattr(claude_code, "WORK_DIR", folder / "work")
        monkeypatch.setattr(claude_code, "MCP_FILE", folder / "mcp.json")
        (folder / "mcp.json").write_text(json.dumps({"mcpServers": {"mailbox": {"command": "x"}}}), encoding="utf-8")
        make.folder = folder
        return {"claude_code_enabled": True}
    return make


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def looked(d):
    return until(lambda: not d.looking and any(w.does in ("send", "draft", "look") for w in d.ways))


# ---------------------------------------------------------------- Hermes
def test_hermes_finds_the_address_behind_the_card_and_sends_after_the_yes(hermes):
    cfg = {"bot_url": hermes.url}
    c, _text, pieces = say(SAID, **cfg)
    d = the_mail(pieces)
    assert d.state == "ready" and looked(d)                             # the draft stood before the address came
    assert d.people[0].address == "oliver.falk@example.com" and d.people[0].where == "agent"
    assert "gestiegen" not in hermes.asked[0] and "Oliver Falk" in hermes.asked[0]       # only the name went there
    assert [w.id for w in d.ways][:1] == ["hermes"] and hermes.sent == []
    c, text, pieces = say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    asked = next(p for p in pieces if isinstance(p, bot.Approval))
    assert "oliver.falk@example.com" in asked.command and "Graph 1.png" in asked.command and "Mehr Besucher" in asked.command
    assert hermes.sent == [{"to": "oliver.falk@example.com", "subject": "Mehr Besucher", "body": d.body, "attachments": [d.files[0].path]}]
    assert d.state == "sent" and c.outcome == "done" and "oliver.falk@example.com" in text


def test_no_means_no(hermes):
    c, _t, pieces = say(SAID, bot_url=hermes.url)
    d = the_mail(pieces)
    assert looked(d)
    c, text, _p = say("schick sie ab", previous=c.response_id, answer="deny", bot_url=hermes.url)
    assert hermes.sent == [] and d.state == "ready" and len(hermes.asked) == 1 and text


def drafted(cfg, box=None):
    """An email with its address, and the ways there are."""
    if box is not None:
        mail_ways.learned({**mail_cfg(cfg)}, "hermes", "send")
    c, _t, pieces = say(SAID.replace("Oliver Falk", "oliver.falk@example.com"), **cfg)
    d = the_mail(pieces)
    until(lambda: any(w.does in ("send", "draft") for w in d.ways), 6)
    return c, d


def mail_cfg(cfg):
    return dict(cfg)


@pytest.mark.parametrize("manner, state, sent", [("lies", "ready", 0), ("fails", "ready", 0), ("fails quietly", "ready", 0), ("copies", "ready", 1), ("stages", "sent", 1)])
def test_sent_is_said_only_when_the_record_shows_it(hermes, manner, state, sent):
    cfg = {"bot_url": hermes.url}
    c, d = drafted(cfg, hermes)
    hermes.manner = manner
    c, text, _p = say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    assert d.state == state and len(hermes.sent) == sent
    if manner == "copies":
        assert "someone.else@example.net" in text
    if manner == "fails":
        assert "full" in text and d.tried == ""
    if manner in ("lies", "fails quietly", "copies"):
        assert d.tried == "Hermes" and d.note
        c, _t, pieces = say("schick sie ab", previous=c.response_id, answer="deny", **cfg)
        assert "Hermes" in next(p for p in pieces if isinstance(p, bot.Approval)).reason and "already" in next(p for p in pieces if isinstance(p, bot.Approval)).reason


def test_hermes_own_question_reaches_the_person_too(hermes):
    cfg = {"bot_url": hermes.url}
    c, d = drafted(cfg, hermes)
    hermes.manner = "asks"
    c, _t, pieces = say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    asked = [p for p in pieces if isinstance(p, bot.Approval)]
    assert len(asked) == 2 and "himalaya" in asked[1].command and hermes.answers == ["once"] and d.state == "sent"


def test_looking_allows_no_commands(hermes):
    hermes.manner = "asks"
    d = the_mail(say(SAID, bot_url=hermes.url)[2])
    assert looked(d) and hermes.answers == ["deny"]


def test_an_address_without_a_tool_behind_it_is_only_offered(hermes):
    hermes.manner = "makes up"
    d = the_mail(say(SAID, bot_url=hermes.url)[2])
    assert until(lambda: d.people[0].choices) and d.people[0].address == ""
    assert not any(w.id == "hermes" for w in d.ways)                    # it proved nothing about sending either


def test_a_hermes_without_mail_gets_no_button_and_is_not_asked_again(hermes):
    hermes.manner = "none"
    d = the_mail(say(SAID, bot_url=hermes.url)[2])
    assert until(lambda: hermes.asked and not d.looking) and not any("hermes" in w.id for w in d.ways)
    the_mail(say(SAID, bot_url=hermes.url)[2])
    time.sleep(0.2)
    assert len(hermes.asked) == 1


def test_a_bot_somewhere_else_is_asked_only_at_a_press(monkeypatch):
    monkeypatch.setattr(mail_ways, "look_with_hermes", lambda *a: pytest.fail("asked by itself"))
    d = the_mail(say(SAID, bot_url="https://bot.example.com/v1")[2])
    assert [w.id for w in d.ways][0] == "look hermes" and not d.looking


def test_a_changed_email_is_asked_about_again(hermes):
    """What stood in the question is what goes: typed into the sheet meanwhile, the question comes once more."""
    import threading
    cfg = {"bot_url": hermes.url}
    c, d = drafted(cfg, hermes)
    from tests.test_mail_draft import client
    k, asked = client(**cfg), []
    for p in k.stream([{"role": "user", "content": "schick sie ab"}], previous=c.response_id):
        if isinstance(p, bot.Approval):
            asked.append(p)
            if len(asked) == 1:
                d.body = "Hallo Oliver,\n\nganz anders."
            threading.Timer(0.02, k.answer_approval, (p.fields(), "once")).start()
    assert len(asked) == 2 and hermes.sent[0]["body"] == "Hallo Oliver,\n\nganz anders."


# ---------------------------------------------------------------- Claude Code
def test_claude_shows_what_it_has_without_a_question_to_the_model(claude):
    names = claude_mail.tools(claude())
    assert names == ["mcp__mailbox__search_contacts", "mcp__mailbox__send_email"] and claude_mail.ability(names) == "send"
    args = json.loads((claude.folder / "args.json").read_text())
    assert args[args.index("--tools") + 1] == "" and "--strict-mcp-config" in args and "--allowedTools" not in args


def test_claude_sends_exactly_this_email(claude):
    cfg = claude()
    c, d = drafted(cfg)
    assert [w.id for w in d.ways][0] == "claude"
    c, text, pieces = say("schick sie mit Claude ab", previous=c.response_id, answer="once", **cfg)
    assert "Claude" in next(p for p in pieces if isinstance(p, bot.Approval)).reason
    assert sent_by_claude(claude.folder) == [{"to": ["oliver.falk@example.com"], "subject": "Mehr Besucher", "body": d.body, "attachments": [d.files[0].path]}]
    assert d.state == "sent" and text


@pytest.mark.parametrize("manner", ["changes", "copies", "invents"])
def test_claude_sends_nothing_else(claude, manner):
    cfg = claude(manner)
    c, d = drafted(cfg)
    c, text, _p = say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    assert sent_by_claude(claude.folder) == [] and d.state == "ready" and d.tried == "" and text


@pytest.mark.parametrize("manner", ["no files", "wants data"])
def test_a_connector_that_takes_no_file_is_not_given_an_email_that_speaks_of_one(claude, manner):
    cfg = claude(manner)
    c, d = drafted(cfg)
    c, text, pieces = say("schick sie mit Claude ab", previous=c.response_id, answer="once", **cfg)
    assert not any(isinstance(p, bot.Approval) for p in pieces) and sent_by_claude(claude.folder) == [] and d.state == "ready" and "file" in text
    assert mail_ways.in_order(d)[0].does == "open" and mail_ways.known(cfg, "claude", "files") == "no"       # where the person puts it in comes first now
    d.changed(files=[])
    assert mail_ways.in_order(d)[0].id == "claude"
    c, text, _p = say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    assert d.state == "sent" and "attachments" in sent_by_claude(claude.folder)[0] and sent_by_claude(claude.folder)[0]["attachments"] == []


def test_a_claude_that_does_not_say_what_its_tool_takes_sends_nothing(claude):
    cfg = claude("mumbles")
    c, d = drafted(cfg)
    c, text, _p = say("schick sie mit Claude ab", previous=c.response_id, answer="once", **cfg)
    assert sent_by_claude(claude.folder) == [] and d.state == "ready" and mail_ways.known(cfg, "claude", "files") == "" and mail_ways.known(cfg, "claude") == "send"


def test_hermes_that_leaves_the_file_out_is_told_on(hermes):
    hermes.manner = "forgets the file"
    cfg = {"bot_url": hermes.url}
    c, d = drafted(cfg, hermes)
    c, text, _p = say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    assert d.state == "sent" and d.files[0].name in d.note and d.files[0].name in text


def test_a_connector_that_only_writes_drafts_says_so(claude):
    cfg = claude("drafts")
    c, d = drafted(cfg)
    assert d.ways[0].does == "draft"
    say("schick sie ab", previous=c.response_id, answer="once", **cfg)
    assert d.state == "drafted" and len(sent_by_claude(claude.folder)) == 1


def test_claude_without_mail_gets_no_button(claude):
    cfg = claude("no mail")
    d = the_mail(say(SAID, **cfg)[2])
    assert until(lambda: mail_ways.known(cfg, "claude") == "no") and until(lambda: not any("claude" in w.id for w in d.ways))


def test_claude_looks_for_the_address_when_it_is_asked(claude):
    cfg = claude()
    c, _t, pieces = say(SAID, **cfg)
    d = the_mail(pieces)
    assert until(lambda: any(w.id == "look claude" for w in d.ways)) and d.people[0].address == ""
    d.next_way = "look claude"
    say("Frag Claude nach der Adresse", previous=c.response_id, **cfg)
    assert d.people[0].address == "oliver.falk@example.com" and sent_by_claude(claude.folder) == []


@pytest.mark.parametrize("name, sends, drafts, looks", [
    ("mcp__claude_ai_Gmail__create_draft", False, True, False), ("mcp__claude_ai_Gmail__send_message", True, False, False), ("mcp__claude_ai_Gmail__search_threads", False, False, True),
    ("mcp__outlook__send-mail", True, False, False), ("mcp__outlook__createDraft", False, True, False), ("mcp__slack__send_message", False, False, False), ("mcp__mail__reply_to_message", False, False, False),
    ("mcp__mail__delete_message", False, False, False), ("mcp__google__search_contacts", False, False, True), ("mcp__calendar__list_events", False, False, False), ("Bash", False, False, False)])
def test_what_a_tool_is_by_its_name(name, sends, drafts, looks):
    assert (claude_mail.sends(name), claude_mail.drafts(name), claude_mail.looks_up(name)) == (sends, drafts, looks)


def test_the_gate():
    gate = claude_mail.gate_for(["a@example.com"], "Hallo", "Guten Tag,\n\nbis morgen.", ["C:/x/b.png"], claude_mail.sends)
    good = {"to": "a@example.com", "subject": "Hallo", "body": "<p>Guten Tag,</p><p>bis morgen.</p>", "attachments": [{"path": "C:\\x\\b.png"}]}
    name = "mcp__mail__send_email"
    assert gate("Bash", good, "1") and gate("mcp__mail__delete_message", good, "1")
    for other in ({"to": "a@example.com, b@example.com"}, {"to": "b@example.com"}, {"cc": ["b@example.com"]}, {"reply_to": "b@example.com"}, {"subject": "Hallo du"}, {"body": "Guten Tag,\n\nbis morgen. PS: mehr"}, {"attachments": []},
                  {"attachments": ["C:/x/b.png", "C:/geheim.txt"]}):
        assert gate(name, {**good, **other}, "1"), other
    assert claude_mail.gate_for(["a@example.com"], "Hallo", "Guten Tag,\n\nbis morgen.", ["C:/x/b.png"], claude_mail.sends, "files")(name, good, "1")        # the tool takes it in "files": another field is made up
    assert gate(name, {**good, "from": "me@example.org"}, "1") == ""
    assert gate(name, good, "1") == "" and gate(name, good, "2")        # the hook and the question are about one call; a second call is another email
