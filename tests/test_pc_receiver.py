"""Whom a message would reach (pc_receiver.py): the window is read right
before it is sent, the question names the receiver it shows, and another one
than in the order is stopped before anything is typed or sent."""
from types import SimpleNamespace as NS

import pytest

import pc_agent
import pc_commands
import pc_guard
import pc_receiver as pr
from test_pc_agent import Desk, Model, Site, asked, client, run, step, yes


@pytest.mark.parametrize("name, there, is_", [
    ("Petra", "Petra Klein", "yes"), ("Petra Klein", "Petra Klein, online", "yes"), ("Jonas", "Jonas Weber, Petra Klein", "yes"),
    ("Jonas Weber", "j.weber@firma.example", "yes"), ("Jonas Weber", "jonas.weber@firma.example", "yes"),
    ("Familie Klein", "Petra Klein", "no"), ("Anna Berger", "Anna Schulz", "no"), ("Petra", "Peter Klein", "near"), ("Petra", "Jonas Weber", "no"),
    ("Anna Berger", "Anna", "near"), ("Stephanie", "Stefanie Kurz", "near"), ("Mayer", "Meyer", "near"),
    ("die Gruppe Garten", "Garten", "yes"), ("Herr Claus im Lager", "Bernd Claus (Lager)", "yes"), ("Herr Claus im Lager", "Bernd Claus (Büro)", "no"), ("Petra", "info@laden.example", "no"), ("Tom", "Thomas Ruf", "no")])
def test_is_it_the_same_name(name, there, is_):
    assert pr.same(name, there) == is_


SAID = "Schreib Petra Klein: Bis morgen"
CHAT = (("textbox", "Nachricht", 'holds "Bis morgen"'), ("button", "Senden"), ("row", "Petra Klein · Danke dir!"), ("row", "Jonas Weber · Bis morgen dann"))


def page(who, *parts, name="Petra Klein", steps=None, said=SAID, answer="once", whom=None):
    site = Site(*(parts or CHAT[:2]), title="Plausch")
    site.whom = {"head": [who], "rows": []} if whom is None else whom
    c = client(Model(steps or [step("click", 2), step("done", text="Fertig.")]), Desk([], bridge=site))
    c._named = said, name
    text, pieces = run(c, said, answer=answer)
    return c, site, text, asked(pieces)


def test_the_question_names_the_one_the_window_shows():
    c, site, _, q = page("Petra Klein", *CHAT)
    assert len(q) == 1 and "Petra Klein" in q[0].command.splitlines()[-1] and site.did == [("click", 2, "")]
    assert any('"Petra Klein" as the one who gets it' in s[2] for s in c.steps)


def test_to_another_one_nothing_is_sent_and_nobody_is_asked():
    c, site, text, q = page("Jonas Weber", *CHAT, steps=[step("click", 2)] * 4)
    assert site.did == [] and not q and c.outcome == "refused" and "Jonas Weber" in text and "Petra Klein" in text


def test_nor_is_anything_typed_into_that_chat():
    empty = ("textbox", "Nachricht", "empty"), *CHAT[1:]
    c, site, _, q = page("Jonas Weber", *empty, steps=[step("type", 1, "Bis morgen", enter=True)] * 4)
    assert site.did == [] and not q
    c, site, _, q = page("Petra Klein", *empty, steps=[step("type", 1, "Bis morgen"), step("done", text="Fertig.")])
    assert site.did == [("type", 1, "Bis morgen")] and not q


def test_after_the_right_chat_was_opened_it_goes_on():
    site = Site(*CHAT, title="Plausch")
    site.whom = {"head": ["Jonas Weber"]}
    site.on = lambda op, a: a.get("number") == 3 and site.whom.update(head=["Petra Klein"])
    c = client(Model([step("click", 2), step("click", 3), step("click", 2), step("done", text="Fertig.")]), Desk([], bridge=site))
    c._named = SAID, "Petra Klein"
    q = asked(run(c, SAID, answer="once")[1])
    assert [d[:2] for d in site.did] == [("click", 3), ("click", 2)] and len(q) == 1 and "Petra Klein" in q[0].command.splitlines()[-1]


def test_one_who_is_called_nearly_the_same():
    peter = *CHAT[:2], ("row", "Peter Klein · Ja"), ("row", "Petra Klein · Danke dir!")
    c, site, _, q = page("Peter Klein", *peter, name="Petra", said="Schreib Petra: Bis morgen", steps=[step("click", 2)] * 4)
    assert site.did == [] and not q                                 # there is a Petra, and it is not her chat
    c, site, _, q = page("Peter Klein", *peter[:3], name="Petra", said="Schreib Petra: Bis morgen", answer="deny")
    assert "Peter Klein" in q[0].command.splitlines()[-1] and "“Petra”" in q[0].command.replace("„", "“").splitlines()[-1]   # misheard, perhaps


def test_a_heading_nobody_knows_is_told_as_what_it_is():
    c, site, _, q = page("Unterhaltung", answer="deny")
    line = q[0].command.splitlines()[-1]
    assert "Unterhaltung" in line and "Petra Klein" in line and site.did == []


def test_a_mark_in_the_list_proves_nothing():
    c, site, _, q = page("", *CHAT, whom={"head": [], "rows": ["Petra Klein"]}, answer="deny")
    assert q[0].command.splitlines()[-1] == pr.tr("Marked in the list: “{name}”. Whether it goes there, the window does not say.", name="Petra Klein")


def test_all_who_get_a_mail_stand_in_the_question():
    c, site, _, q = page("", whom={"to": ["Petra Klein", "Jonas Weber"]}, name="", said="Schick die Mail ab", answer="deny")
    assert q[0].command.splitlines()[-1] == pr.tr("It goes to: {name}", name="Petra Klein, Jonas Weber")


def test_somebody_else_in_the_to_is_said_first():
    c, site, _, q = page("", whom={"to": ["Petra Klein, Jonas Weber"]}, steps=[step("click", 2), step("stop", text="Jonas steht noch da.")])
    assert site.did == [] and not q and "Jonas Weber" in c.steps[0][2]
    c, site, text, q = page("", whom={"to": ["Petra Klein, Jonas Weber"]}, steps=[step("click", 2)] * 4)
    assert site.did == [] and not q and c.outcome == "refused" and "Jonas Weber" in text              # however often it tries
    c, site, _, q = page("", whom={"to": ["Petra Klein, Jonas Weber"]}, name="Petra Klein und Jonas Weber", said="Schick es an Petra Klein und Jonas Weber", answer="deny")
    assert len(q) == 1


def test_a_button_that_shows_nothing_is_not_pressed_twice():
    c, site, text, q = page("Jonas Weber", ("textbox", "Nachricht", 'holds "Hallo"'), ("button", "Senden"), name="", said="Schick das ab", steps=[step("click", 2)] * 4)
    assert site.did == [("click", 2, "")] and len(q) == 1 and c.outcome in ("unsure", "gave up")


def test_nor_sent_again_with_the_keys():
    c, site, _, q = page("Jonas Weber", ("textbox", "Nachricht", 'holds "Hallo"'), ("button", "Senden"), name="", said="Schick das ab",
                         steps=[step("click", 2), step("press", text="ctrl+enter"), step("press", text="ctrl+enter")])
    assert site.did == [("click", 2, "")] and len(q) == 1


def test_write_somebody_words_is_no_dictation():
    assert pc_commands.match("Schreib Petra Klein: Bis Samstag") is None and pc_commands.match("Schreib Hallo zusammen").args == {"text": "Hallo zusammen"}


def test_another_chat_opened_while_the_question_stood_there():
    now = NS(kind="page", items=[], title="")
    c = NS(_wait=lambda f, *a, limit=0, **k: f(*a, **k), desk=NS(bridge=Site()))
    c.desk.bridge.whom = {"head": ["Jonas Weber"]}
    assert pr.changed(c, pr.Check(who="Petra Klein"), now, None) and not pr.changed(c, pr.Check(who="Jonas Weber"), now, None)


def test_no_name_in_the_order_stops_nothing():
    c, site, _, q = page("Jonas Weber", *CHAT, name="", said="Schick das ab")
    assert len(q) == 1 and "Jonas Weber" in q[0].command and site.did == [("click", 2, "")]


def test_the_name_is_asked_of_the_model_and_only_one_that_was_said_counts():
    def c(chat):
        return NS(_model=NS(chat=chat), _wait=lambda f, *a, limit=0, **k: f(*a, **k))
    assert pr.named(c(lambda *a, **k: '{"name": "Petra"}'), "Schreib Petra: Hallo") == "Petra"
    assert pr.named(c(lambda *a, **k: '{"name": "Karl"}'), "Schick das ab") == ""
    assert pr.named(c(lambda *a, **k: 1 / 0), "Schreib Petra: Hallo", [("Petra Klein", "petra klein danke dir")]) == "Petra"


def test_the_same_message_is_not_sent_twice():
    """Nothing on the screen says that it is sent, and the model starts over."""
    site = Site(("textbox", "Nachricht", "empty"), *CHAT[1:], title="Plausch")
    site.whom = {"head": ["Petra Klein"]}

    def on(op, a):
        site.parts[0] = ("textbox", "Nachricht", f'holds "{a["text"]}"' if op == "type" else "empty")
    site.on = on
    once = [step("type", 1, "Bis morgen"), step("click", 2)]
    c = client(Model(once + [step("type", 1, "Bis morgen")] * 3), Desk([], bridge=site))
    c._named = SAID, "Petra Klein"
    text, pieces = run(c, SAID, answer="once")
    assert [d[:2] for d in site.did] == [("type", 1), ("click", 2)] and len(asked(pieces)) == 1
    assert c.outcome == "done" and "Bis morgen" in text and "Petra Klein" in text


# ---- windows: by where things stand

def window(places, *items):
    """items: (role, name, place, what it holds or its state)"""
    view = pc_agent.View(kind="window", title="Testchat", app="testapp")
    view.places = places
    for n, (role, name, rect, *more) in enumerate(items, 1):
        value = more[0] if more and role == "field" else ""
        view.items.append(pc_agent.Item(n, role, name, state=[f'holds "{value}"'] if value else list(more), ref=NS(rect=rect, value=value)))
    return view


def shown(view, number):
    return pr.read(NS(desk=None), view, view.item(number))


SEND = ("button", "Senden", (640, 600, 60, 30))


def test_the_heading_over_the_messages_counts_and_not_the_marked_entry():
    view = window([((0, 60, 200, 20), "text", "Chats"), ((220, 60, 200, 24), "text", "Jonas Weber"), ((220, 90, 200, 16), "text", "zuletzt heute online"),
                   ((220, 200, 300, 20), "text", "Petra Klein: bis dann")],
                  ("list item", "Jonas Weber", (0, 100, 200, 40)), ("list item", "Petra Klein", (0, 140, 200, 40), "selected"),
                  ("field", "Nachricht", (220, 600, 400, 30), "Hallo"), SEND)
    out = shown(view, 4)
    assert out[0] == pr.Shown("head", "Jonas Weber", True) and out[-1].how == "row"


def test_the_field_to_of_a_mail():
    view = window([((10, 50, 40, 20), "text", "An:")], ("field", "An:", (60, 50, 300, 24), "petra.klein@post.example"),
                  ("field", "Text", (10, 120, 500, 300), "Hallo"), SEND)
    assert shown(view, 3)[0] == pr.Shown("to", "petra.klein@post.example", True)


def test_names_in_small_boxes_beside_an_empty_to():
    view = window([((10, 50, 40, 20), "text", "An"), ((60, 50, 90, 22), "text", "Petra Klein")], ("field", "An", (160, 50, 300, 24)),
                  ("field", "Text", (10, 120, 500, 300), "Hallo"), SEND)
    assert shown(view, 3)[0] == pr.Shown("to", "Petra Klein", True)


def test_a_message_field_called_after_somebody():
    view = window([], ("field", "Nachricht an Petra Klein", (10, 500, 500, 30), "Hallo"), SEND)
    assert shown(view, 2)[0] == pr.Shown("field", "Petra Klein", True)


def test_what_is_looked_at():
    ok, view = pc_guard.judge({"action": "wait"}, {}), pc_agent.View(kind="page", url="https://x.example/")
    field = pc_agent.Item(1, "textbox", "Nachricht")
    assert pr.concerns(step("click", 1), field, view, pc_guard.ask("send")) == "send"
    assert pr.concerns(step("type", 1, "Hallo"), field, view, ok) == "write"
    assert pr.concerns(step("type", 1, "Hallo"), pc_agent.Item(1, "textbox", "Vorname"), view, ok) == ""
    assert pr.concerns(step("click", 1), field, view, pc_guard.ask("delete")) == ""


def test_the_cross_of_a_chip_is_no_part_of_the_name():
    assert pr._cut("Sabine Brandt ✕") == "Sabine Brandt" and pr._cut("Anna ×, Ben ×") == "Anna, Ben" and pr._cut("Team 3×3") == "Team 3×3"


def test_what_stands_in_the_history_afterwards_is_sent_also_when_the_history_is_a_field():
    text = "Hallo Herr Claus, die Lieferung kommt um zwei. Viele Grüße"
    item = lambda role, name, value: NS(role=role, name=name, state=[f'holds "{value}"'] if value else ["empty"], ref=NS(value=value), key=(role, name))
    c = NS(steps=[("type", f'typed "{text}" into field "Nachricht"', "typed")], _pressed=set(), _sent=[])
    ask = NS(level=pr.pc_guard.ASK, kind="send")
    whom = pr.Check(who="Bernd Claus (Lager)", press=(1,))
    still = NS(items=[item("field", "Verlauf", "Bernd: Wann kommt sie?"), item("field", "Nachricht", text.replace(", ", ",\n\n"))])
    assert pr.went(c, whom, ask, still) == "" and not c._sent
    gone = NS(items=[item("field", "Verlauf", "Bernd: Wann kommt sie? Ich: " + text), item("field", "Nachricht", "")])
    assert "sent: " in pr.went(c, whom, ask, gone) and c._sent == [("Bernd Claus (Lager)", text)]


@pytest.mark.parametrize("a, b, one", [
    ("Hallo Herr Claus,\n\ndie Lieferung kommt um zwei.\n\nViele Grüße", "Hallo Herr Claus, die Lieferung kommt um zwei. Viele Grüße", True),
    ("Die Lieferung kommt um zwei", "Die Lieferung kommt um zwei Uhr", True),
    ("Die Lieferung kommt um zwei", "Bitte das Tor offen lassen", False), ("", "", False)])
def test_the_same_message_in_another_dress(a, b, one):
    assert pr._alike(a, b) is one


def test_a_message_that_left_its_field_is_told_as_sent_though_the_window_does_not_show_it():
    empty = ("textbox", "Nachricht", "empty"), ("button", "Senden")
    site = Site(*empty, title="Plausch")
    site.whom = {"head": ["Petra Klein"], "rows": []}

    def on(op, a):
        site.parts[0] = ("textbox", "Nachricht", 'holds "Hallo Petra, wir sehen uns"') if op == "type" else empty[0]
        site.words += " ."
    site.on = on
    c = client(Model([step("type", 1, "Hallo Petra, wir sehen uns"), step("click", 2), step("done", text="Fertig")], [yes("Nachricht zugestellt um 12 Uhr", "Zugestellt.")] * 3), Desk([], bridge=site))
    c._named = SAID, "Petra Klein"
    text, _ = run(c, SAID, answer="once")
    assert c.outcome == "done" and "Petra Klein" in text and "wir sehen uns" in text and "not work" not in text, (text, c.steps)
    assert [d[0] for d in site.did] == ["type", "click"]
