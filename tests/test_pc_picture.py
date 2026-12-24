"""The picture hand of "Do it" (pc_picture.py) inside a turn of the PC agent,
with a scripted planner and a made-up mouse: what it may do, when it stops,
and that nothing it does goes past the guard."""
import threading
from types import SimpleNamespace as NS

import pytest

import bot
import doer
import pc_agent
import pc_guard
import pc_picture
import screen_hand
from test_pc_agent import Desk, Model, client, run, step, yes

SEEN = {"on": True, "reads": "", "does": "none", "asks": ""}


class Planner:
    """Gives the steps it was told to; what stands at a place comes from places."""

    def __init__(self, steps, places=None, before=None):
        self.steps, self.places, self.before = list(steps), places or {}, before or (lambda n: None)
        self.goals, self.histories = [], []

    def next(self, goal, history, *a, **kw):
        self.before(len(self.goals))
        self.goals.append(goal)
        self.histories.append(list(history))
        return self.steps.pop(0) if self.steps else ("give_up", {"reason": "nichts mehr"})

    def locate(self, target, frame):
        return (0.5, 0.5)

    def there(self, target, marked):
        return {**SEEN, **next((v for k, v in self.places.items() if k in target), {})}

    def keys_do(self, keys, jpeg):
        return {"reads": "", "does": "none", "asks": "", **self.places.get(keys, {})}

    def close(self):
        pass


class Hand:
    """The mouse: keeps what it was told, moves nothing."""
    pointer_model = False

    def __init__(self):
        self.did, self.closed, self.same = [], False, True

    def call(self, op, wait=0, **args):
        self.did.append((op, args))
        if op == "same":
            return {"same": self.same}
        return {"frame": {"jpeg": "abc"}, "ring": {"jpeg": "abc"}, "changed": {"changed": True}, "settle": {"changed": True}}.get(op, {"how": "done"})

    def acts(self):
        return [op for op, _ in self.did if op in ("click_share", "drag", "keys", "click_at", "wheel", "click_control")]

    def close(self):
        self.closed = True


@pytest.fixture
def painted(monkeypatch):
    """A window that tells nothing of itself. painted(steps, places) -> (client, desk, hand, planner)."""
    monkeypatch.setattr(doer, "settle_poll", 0, raising=False)
    monkeypatch.setattr(pc_picture.sys, "platform", "win32")
    monkeypatch.setattr(pc_picture, "WINDOWS", False)            # no real window behind it: no list, no covers

    def make(steps, places=None, model=None, before=None, parts=(), **cfg):
        hand, planner = Hand(), Planner(steps, places, before)
        monkeypatch.setattr(screen_hand, "for_this_desktop", lambda **asks: hand)
        monkeypatch.setattr(pc_picture, "planner_for", lambda client: planner)
        desk = Desk(list(parts), app="zeichner", title="Zeichner")
        return client(model or Model([step("hand")]), desk, **cfg), desk, hand, planner
    return make


def click(words, **more):
    return "point", {"instruction": f'Click the "{words}" button', **more}


DONE = ("finish", {"summary": "Erledigt."})


def asked(pieces):
    return [p for p in pieces if isinstance(p, bot.Approval)]


# --- the way it should go -----------------------------------------------------------

def test_a_painted_window_is_worked_by_its_picture_and_each_step_is_told(painted):
    c, _, hand, planner = painted([click("Linie"), ("drag", {"points": [[0.1, 0.5], [0.9, 0.5]]}), DONE])
    text, pieces = run(c, "Zeichne eine Linie")
    assert hand.acts() == ["click_share", "drag"] and hand.closed and not asked(pieces)
    assert planner.goals[0].startswith("Zeichne eine Linie\n") and "one part of" not in planner.goals[0]
    said = [p.text for p in pieces if isinstance(p, bot.Progress)]
    assert len(said) == 2 and "Linie" in said[0]
    assert c.outcome in ("done", "unsure") and text


def test_a_model_that_gives_up_before_the_painted_window_goes_on_with_its_picture(painted):
    c, _, hand, _ = painted([click("Linie"), DONE], model=Model([step("stop", text="keine Bedienelemente")]))
    run(c, "Zeichne eine Linie")
    assert hand.acts() == ["click_share"]


def test_with_controls_the_hand_does_its_part_only_and_the_loop_goes_on(painted):
    parts = [("button", n, "") for n in ("Neu", "Öffnen", "Sichern", "Ansicht")]
    m = Model([step("hand", text="Zieh den Griff nach rechts"), step("done", text="Zeichner")], [yes("Zeichner", "Der Griff ist rechts.")])
    c, _, hand, planner = painted([("drag", {"points": [[0.1, 0.5], [0.9, 0.5]]}), DONE], model=m, parts=parts)
    text, _ = run(c, "Zieh den Griff nach rechts und sag Bescheid")
    assert hand.acts() == ["drag"] and "Do this part only" in planner.goals[0]
    assert text == "Der Griff ist rechts." and c.outcome == "done"
    assert "with the mouse: Zieh den Griff nach rechts" in m.asked[1]


# --- the guard ----------------------------------------------------------------------

@pytest.mark.parametrize("answer, clicked", [("once", True), ("deny", False)])
def test_sending_is_asked_first_from_the_words_or_from_what_stands_there(painted, answer, clicked):
    for words, places in (("Senden", {}), ("Pfeil", {"Pfeil": {"reads": "Senden"}}), ("Pfeil", {"Pfeil": {"does": "send"}})):
        c, _, hand, _ = painted([click(words), DONE], places)
        _, pieces = run(c, "Mach weiter", answer=answer)
        assert len(asked(pieces)) == 1, words
        assert ("click_share" in hand.acts()) is clicked
        assert clicked or c.outcome == "refused"


def test_what_the_planner_itself_fears_is_asked_first(painted):
    c, _, hand, _ = painted([click("Ablage", risk="delete"), DONE])
    _, pieces = run(c, "Räum auf", answer="deny")
    assert len(asked(pieces)) == 1 and hand.acts() == []


def test_paying_never_even_when_the_words_are_harmless(painted):
    c, _, hand, _ = painted([click("Weiter"), DONE], {"Weiter": {"reads": "Zahlungspflichtig bestellen"}})
    text, pieces = run(c, "Mach weiter", answer="once")
    assert hand.acts() == [] and not asked(pieces) and c.outcome == "refused"
    assert pc_agent.tr(pc_guard.NEVER_WHY["pay"]) in text


def test_really_delete_right_after_an_allowed_deletion_is_not_asked_again(painted):
    box = {"Ja": {"reads": "Ja", "does": "delete", "asks": "Bericht endgültig löschen?"}}
    drag = ("point", {"instruction": "Drag the file Bericht onto the Papierkorb"})
    c, _, hand, _ = painted([drag, click("Ja"), DONE], box)
    _, pieces = run(c, "Wirf Bericht weg", answer="once")
    assert len(asked(pieces)) == 1 and hand.acts() == ["drag", "click_share"]
    c, _, hand, _ = painted([drag, click("Weiter"), click("Ja"), DONE], box)        # not the very next step: asked
    _, pieces = run(c, "Wirf Bericht weg", answer="once")
    assert len(asked(pieces)) == 2


def test_a_name_read_in_part_is_shown_whole(painted):
    c, _, hand, _ = painted([click("In den Korb"), DONE], {"In den Korb": {"reads": "den Kor"}})
    _, pieces = run(c, "Leg eine Brezel in den Korb", answer="once")
    assert any("In den Korb" in getattr(p, "text", "") for p in pieces if isinstance(p, bot.Progress)) or "In den Korb" in asked(pieces)[0].command


def test_dragging_into_the_bin_is_asked_first(painted):
    c, _, hand, _ = painted([("point", {"instruction": "Drag the file Bericht onto the Papierkorb"}), DONE])
    _, pieces = run(c, "Räum auf", answer="deny")
    assert len(asked(pieces)) == 1 and hand.acts() == []


def test_enter_on_a_button_that_sends_is_asked_first(painted):
    c, _, hand, _ = painted([("press_keys", {"keys": ["enter"]}), DONE], {"enter": {"reads": "Senden", "does": "send"}})
    _, pieces = run(c, "Mach weiter", answer="deny")
    assert len(asked(pieces)) == 1 and hand.acts() == []


def test_a_window_that_changed_while_the_person_was_asked_is_looked_at_again(painted):
    c, _, hand, planner = painted([click("Senden"), click("Senden"), DONE])
    hand.same = False
    _, pieces = run(c, "Mach weiter", answer="once")
    assert len(asked(pieces)) == 1 and hand.acts() == ["click_share"]       # allowed for this very step, not asked twice
    assert "the window changed" in planner.histories[1][-1]


def test_a_step_nobody_judged_is_not_done():
    task = NS(allowed=False, told=False, going=lambda: True, person_moved=lambda h: None)
    hand = Hand()
    with pytest.raises(doer.BridgeError):
        pc_picture._Judged(hand, task).call("drag", points=[[0, 0], [1, 1]])
    assert hand.did == []


# --- what it keeps out of -----------------------------------------------------------

def test_no_picture_of_a_window_brepper_keeps_out_of(painted):
    c, _, hand, _ = painted([click("Linie"), DONE], pc_never="Zeichner, tagebuch.example")
    run(c, "Zeichne eine Linie")
    assert hand.did == []


def test_a_window_that_becomes_a_bank_ends_it_before_the_next_picture(painted):
    def turn(n):
        if n == 1:
            desk.w.title = "Online-Banking - Sparkasse"
    c, desk, hand, _ = painted([click("Weiter"), click("Weiter"), DONE], before=turn)
    run(c, "Mach weiter")
    after = [op for op, _ in hand.did]
    assert hand.acts().count("click_share") <= 2 and c.outcome == "refused"
    assert after.count("frame") <= 2


def test_without_pictures_it_says_so_and_does_nothing(painted):
    c, _, hand, _ = painted([click("Linie"), DONE], pc_pictures=False)
    text, _ = run(c, "Zeichne eine Linie")
    assert hand.did == [] and c.outcome == "gave up" and "Recall & Do it" in text


# --- the stop -----------------------------------------------------------------------

def test_stop_ends_it_before_the_next_click(painted):
    c, _, hand, _ = painted([click("Eins"), click("Zwei"), DONE], before=lambda n: n == 1 and c.cancel())
    with pytest.raises(Exception) as e:
        run(c, "Mach weiter")
    assert isinstance(e.value, RuntimeError) and hand.acts() == ["click_share"]


def test_the_persons_mouse_ends_it_before_the_next_click(painted):
    c, desk, hand, _ = painted([click("Eins"), click("Zwei"), DONE], before=lambda n: n == 1 and setattr(desk.watch, "taken", True))
    run(c, "Mach weiter")
    assert hand.acts() == ["click_share"]


def test_another_window_in_front_gives_the_task_back(painted):
    other = NS(hwnd=99, pid=2, program="Anderes", exe="anderes", title="Anderes", own=False, minimized=False)

    def turn(n):
        if n == 1:
            desk.front = lambda: other
    c, desk, hand, planner = painted([click("Eins"), click("Zwei"), DONE], before=turn,
                                     model=Model([step("hand"), step("stop", text="Da ist jetzt ein anderes Fenster vorn.")]))
    run(c, "Mach weiter")
    assert hand.acts() == ["click_share"]                       # not even the click thought of before
    assert next(s for s in c.steps if s[0] == "hand")[2].startswith("elsewhere")


# --- facts about the person ---------------------------------------------------------

def test_a_fact_about_the_person_comes_from_their_bot_only_when_allowed(monkeypatch):
    got = []
    monkeypatch.setattr(pc_picture.bot, "look_up", lambda cfg, q: got.append(q) or "Musterweg 3")
    for allowed in (True, False):
        m = Model([step("ask", text="Wie ist deine Adresse?"), step("type", 1, "Musterweg 3"), step("done", text="Musterweg 3")], [yes("Musterweg 3")])
        c = client(m, Desk([("field", "Adresse", "")]), do_ask_bot=allowed, bot_url="http://127.0.0.1:1/v1", bot_model="x")
        run(c, "Trag meine Adresse ein", answer="once")
        assert (got == ["Wie ist deine Adresse?"]) is allowed and (c.outcome == "asked") is not allowed
        got.clear()


def test_the_hotkey_among_its_own_keys_is_known():
    watch = pc_agent.Watch()
    c = NS(desk=NS(watch=watch))
    watch._quiet_until = 0.0
    assert not pc_picture.pressing(c)
    with watch.own():
        assert pc_picture.pressing(c)
    assert pc_picture.pressing(c)                    # its echo comes a moment later
    assert not pc_picture.pressing(NS())             # a client without a desk
    assert threading.current_thread() is threading.main_thread()


def test_typing_blindly_into_a_painted_window_goes_to_the_hand_too(painted):
    c, desk, hand, _ = painted([click("Eins"), DONE], model=Model([step("type", text="47+38=")]))
    run(c, "Tipp hier 47+38= ein")
    assert hand.acts() == ["click_share"] and desk.did == []


def test_opening_something_from_a_painted_window_does_not(painted, monkeypatch):
    c, desk, hand, _ = painted([click("Eins"), DONE], model=Model([step("open", text="Rechner"), step("stop", text="nichts")]))
    monkeypatch.setattr(desk, "launch", lambda target: False, raising=False)
    run(c, "Mach den Taschenrechner auf")
    assert ("hand", "click") not in [s[:2] for s in c.steps[:1]] and c.steps and c.steps[0][0] == "open"


def test_the_persons_language_is_asked_for_and_a_sign_without_words_is_not_named_in_english(painted):
    c, _, hand, planner = painted([("point", {"instruction": "Click the red swatch in the toolbar"}),
                                   ("point", {"instruction": "Click the blue swatch in the toolbar", "say": "Blau wählen"}), DONE])
    _, pieces = run(c, "Mach es bitte erst rot und dann blau")
    said = [p.text for p in pieces if isinstance(p, bot.Progress)]
    assert "in German" in planner.goals[0] and said == ["Clicking there", "Blau wählen"]


# --- the same click again -----------------------------------------------------------

def test_a_click_that_just_worked_is_not_made_twice_by_mistake(painted):
    """One pretzel was asked for, and the planner named the button four times."""
    c, _, hand, planner = painted([click("In den Korb")] * 3 + [DONE])
    run(c, "Leg eine Brezel in den Korb")
    assert hand.acts() == ["click_share"]
    assert "not done: " + doer.ONCE_ONLY in planner.histories[2][-1]


def test_the_same_click_on_purpose_is_made(painted):
    c, _, hand, _ = painted([click("Plus"), click("Plus", again=True), click("Minus"), click("Plus"), DONE])
    run(c, "Zweimal Plus")
    assert hand.acts() == ["click_share"] * 4
    twice = [{"tool": "point", "instruction": 'Click the "8" button'}] * 2
    c, _, hand, _ = painted([("steps", {"steps": twice}), DONE])
    run(c, "Tippe 88")
    assert hand.acts() == ["click_share"] * 2


@pytest.mark.parametrize("said, blind", [
    ('The model reports error 500: {"error":{"code":500,"message":"image input is not supported - hint: if this is unexpected, you may need to provide the mmproj"}}', True),
    ("The model reports error 400: this is not a multimodal model", True), ("The model reports error 500: out of memory", False)])
def test_a_model_that_takes_no_pictures_is_not_shown_another_one(said, blind):
    client = NS(_model=NS(sees=None))
    assert pc_picture._no_eyes(client, RuntimeError(said)) is blind
    assert client._model.sees is (False if blind else None)


@pytest.mark.parametrize("ends, often", [(["stuck"] * 6, 3), (["stuck", "done", "stuck", "done", "stuck", "done"], 6)])
def test_the_hand_that_is_stuck_three_times_in_a_window_is_not_sent_there_again(painted, monkeypatch, ends, often):
    """In other words, and on a screen that is a little different each time, it was the same thing again."""
    ran = []
    c, desk, _, _ = painted([], model=Model([step("hand", text=f"Markiere den {i}. Absatz") for i in range(6)], said="Das ging nicht."),
                            parts=[("button", n, "") for n in ("Neu", "Öffnen", "Sichern", "Ansicht")])

    def goes(*a, **k):
        ran.append(1)
        desk.texts = [f"Zeile {len(ran)}"]
        return doer.Outcome(ends[len(ran) - 1], "Absatz")
    monkeypatch.setattr(doer, "run", goes)
    run(c, "Mach die Absätze schöner")
    assert len(ran) == often and c.outcome == "gave up"


@pytest.mark.parametrize("what, told", [
    ("Ziehe von links oben (x=150, y=150) nach rechts unten (x=350, y=250), um ein Rechteck zu zeichnen.", "Ziehe von links oben nach rechts unten, um ein Rechteck zu zeichnen."),
    ("Zeichne ein Rechteck auf der Tafel: Klicke und ziehe von etwa (200, 150) nach (350, 250), um das erste Kästchen zu zeichnen.",
     "Zeichne ein Rechteck auf der Tafel: Klicke und ziehe, um das erste Kästchen zu zeichnen."),
    ("Zeichne ein Rechteck in der linken Hälfte der Tafel (ca. von Position 200,150 bis 350,300)", "Zeichne ein Rechteck in der linken Hälfte der Tafel"),
    ("Schreibe 'App' in das erste Rechteck (bei x=250, y=200).", "Schreibe 'App' in das erste Rechteck."),
    ("Draw a rectangle on the left side of the canvas by clicking and dragging from approximately (200, 150) to (350, 250).", "Draw a rectangle on the left side of the canvas by clicking and dragging."),
    ("Ziehe die Maus von der Position (450, 150) zur Position (650, 280), um ein zweites Rechteck zu zeichnen", "Ziehe die Maus, um ein zweites Rechteck zu zeichnen"),
    ("Klicke in die Nähe des zweiten Rechtecks bei x=550, y=200.", "Klicke in die Nähe des zweiten Rechtecks."),
    ("Zeichne ein Rechteck in der linken Hälfte der Tafel (ca. 200,150 bis 400,300).", "Zeichne ein Rechteck in der linken Hälfte der Tafel."),
    ("Ziehe von Position 450,150 zu Position 600,250 ein zweites Rechteck für das Server-Kästchen", "Ziehe ein zweites Rechteck für das Server-Kästchen"),
    ("Ziehe ein Rechteck für das erste Kästchen (z.B. von Position 200,150 zu 350,250), das App heißt", "Ziehe ein Rechteck für das erste Kästchen, das App heißt"),
    ("Zeichne ein Rechteck auf der linken Seite (ca. von (150, 150) bis (300, 250)), um das erste Kästchen zu erstellen.", "Zeichne ein Rechteck auf der linken Seite, um das erste Kästchen zu erstellen."),
    ("Zeichne ein Rechteck auf der rechten Seite der Tafel (ca. (450, 150) bis (600, 250)).", "Zeichne ein Rechteck auf der rechten Seite der Tafel."),
    ("Zeichne ein Rechteck (ca. bei x=150-300, y=150-250)", "Zeichne ein Rechteck (ca. bei x=150-300, y=150-250)"),
    ("Zieh den Regler auf 25 Kilometer", "Zieh den Regler auf 25 Kilometer"), ("Markiere die Zeilen 10, 11 und 12", "Markiere die Zeilen 10, 11 und 12"),
    ("Klicke (200, 150)", "Klicke (200, 150)")])
def test_places_in_pixels_are_made_up_and_left_out(what, told):
    assert pc_picture.unmeasured(what, "Zeichne zwei Kästchen und verbinde sie mit einem Pfeil") == told


def test_the_numbers_of_the_person_stay():
    what = "Ziehe von (200, 150) nach (350, 250)"
    assert pc_picture.unmeasured(what, "Zieh eine Linie von 200, 150 nach 350, 250") == what
