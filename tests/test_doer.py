"""doer.py ("Do it"): the steps a planner picks reach the hand, it answers
or reads the page, the user stops it with the hotkey, and a step the user's
hand on the mouse kept from happening is told to the planner. The planner is
a real HTTP server on this computer that answers as told; the hand is a fake
with the bridge's calls."""
import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import doer


class FakePlanner:
    """An OpenAI-compatible server that answers each call with the next tool call."""

    def __init__(self, calls):
        self.calls = list(calls)
        self.got = []
        self.plan_reply = None             # the answer to a plan's call (doer.PLAN); None: plan calls take the next call
        planner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                planner.got.append({"path": self.path, "json": json.loads(self.rfile.read(size))})
                first = (planner.got[-1]["json"].get("messages") or [{}])[0].get("content") or ""
                if planner.plan_reply is not None and str(first).startswith(doer.PLAN[:20]):
                    name, args = "_text", {"text": planner.plan_reply}
                else:
                    name, args = planner.calls.pop(0) if planner.calls else ("give_up", {"reason": "no more"})
                if name == "_text":                  # a plain answer, no tool call
                    body = json.dumps({"choices": [{"message": {"role": "assistant", "content": args["text"]}}]})
                else:
                    body = json.dumps({"choices": [{"message": {"role": "assistant", "tool_calls": [
                        {"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *a):
                pass
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class FakeHand:
    def __init__(self, moved_at=None):
        self.got = []
        self.moved_at = moved_at       # the user takes the mouse before this step
        self.points = 0
        self.changes = True            # each step changes the screen

    def call(self, op, wait=0, **args):
        self.got.append((op, args))
        if op == "pointer":
            if self.points and self.moved_at is not None and self.points >= self.moved_at:
                return {"x": 900, "y": 700, "commanded": [100, 100]}
            return {"x": 100, "y": 100, "commanded": [100, 100] if self.points else None}
        if op == "frame":
            return {"jpeg": "AAAA"}
        if op == "ring":
            return {"jpeg": "RING"}
        if op == "point":
            self.points += 1
            return {"how": "released", "seconds": 0.3}
        if op == "settle":
            return {"changed": self.changes}
        return {}

    def ops(self, op):
        return [a for o, a in self.got if o == op]


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(doer, "SETTLE_S", 0)
    monkeypatch.setattr(doer, "CHECK_EACH_STEP", False)   # each planner call is a step; their own tests turn them on
    monkeypatch.setattr(doer, "CHECK_FINISH", False)
    monkeypatch.setattr(doer, "GROUND_CLICKS", False)
    monkeypatch.setattr(doer, "PLAN_FIRST", False)          # each planner call is a step; the plan's own tests turn it on


def run(planner, hand, stopped=None, typed=None, goal="fill in the form", **kw):
    typed = [] if typed is None else typed
    return doer.run(goal, doer.Planner(planner.url, "qwen4-35b-a3b"), hand, typed.append,
                    stopped or threading.Event(), **kw)


def test_the_steps_reach_the_hand_and_the_planner_sees_the_screen_and_what_was_done(fast):
    planner = FakePlanner([("point", {"instruction": "Click the Name text field"}),
                           ("type_text", {"text": "Ada Lovelace"}),
                           ("press_keys", {"keys": ["tab"]}),
                           ("finish", {"summary": "Das Formular ist ausgefüllt."})])
    hand, typed = FakeHand(), []
    try:
        out = run(planner, hand, typed=typed)
    finally:
        planner.close()
    assert out.status == "done" and out.summary == "Das Formular ist ausgefüllt."
    assert hand.ops("point") == [{"instruction": "Click the Name text field", "timeout": doer.POINTER_TIMEOUT_S,
                                  "until": "release"}]
    assert typed == ["Ada Lovelace"] and hand.ops("keys") == [{"keys": ["tab"]}]
    assert out.steps == ["point: Click the Name text field -> released; the screen changed",
                         "type_text: 'Ada Lovelace'; the screen changed", "press_keys: ['tab']; the screen changed"]
    last = planner.got[-1]["json"]
    assert planner.got[0]["path"] == "/v1/chat/completions"
    assert last["model"] == "qwen4-35b-a3b" and last["tool_choice"] == "required"
    text, picture = last["messages"][1]["content"]
    assert "Goal: fill in the form" in text["text"] and "3. press_keys: ['tab']" in text["text"]
    assert picture["image_url"]["url"] == "data:image/jpeg;base64,AAAA"
    assert hand.ops("frame") == [{"max_w": doer.FRAME_MAX_W}] * 4


def test_scrolling_ends_on_dexters_word_not_on_a_click(fast):
    planner = FakePlanner([("point", {"instruction": "Scroll down until the Save button shows"}),
                           ("finish", {"summary": ""})])
    hand = FakeHand()
    try:
        run(planner, hand)
    finally:
        planner.close()
    assert hand.ops("point")[0]["until"] == "status"


def test_a_click_that_sends_goes_without_a_question(fast):
    """Nothing is asked on the way: the user watches and stops it with a key."""
    planner = FakePlanner([("point", {"instruction": "Click the Send button"}), ("finish", {"summary": "Gesendet."})])
    hand = FakeHand()
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "done" and hand.ops("point")[0]["instruction"] == "Click the Send button"
    assert "confirm" not in [t["function"]["name"] for t in doer.TOOLS] and "confirm" not in doer.SYSTEM


def test_the_hotkey_stops_it_before_the_next_step(fast):
    stopped = threading.Event()
    planner = FakePlanner([("point", {"instruction": "Click A"}), ("point", {"instruction": "Click B"})])
    hand = FakeHand()
    real = hand.call

    def call(op, wait=0, **args):
        out = real(op, wait, **args)
        if op == "point":
            stopped.set()              # pressed while Dexter clicked A
        return out
    hand.call = call
    try:
        out = run(planner, hand, stopped=stopped)
    finally:
        planner.close()
    assert out.status == "stopped" and [p["instruction"] for p in hand.ops("point")] == ["Click A"]


def test_a_step_not_done_while_the_user_is_at_the_mouse_is_told_and_the_task_goes_on(fast):
    planner = FakePlanner([("point", {"instruction": "Click A"}), ("finish", {"summary": "ok"})])
    hand = FakeHand()
    real = hand.call

    def call(op, wait=0, **args):
        out = real(op, wait, **args)
        return {"how": "not done", "busy": "the user is at the mouse"} if op == "point" else out
    hand.call = call
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "done"
    assert "not done, the user was at the mouse" in planner.got[1]["json"]["messages"][1]["content"][0]["text"]


def test_it_ends_after_max_steps_and_says_what_was_tried(fast):
    planner = FakePlanner([("point", {"instruction": f"Click {i}"}) for i in range(10)])
    hand = FakeHand()
    try:
        out = run(planner, hand, max_steps=3)
    finally:
        planner.close()
    assert out.status == "limit" and len(out.steps) == 3


def test_a_failed_click_is_told_to_the_planner_and_it_goes_on(fast):
    planner = FakePlanner([("point", {"instruction": "Click the tiny button"}), ("give_up", {"reason": "zu klein"})])
    hand = FakeHand()
    real = hand.call

    def call(op, wait=0, **args):
        if op == "point":
            raise doer.BridgeError("timed out")
        return real(op, wait, **args)
    hand.call = call
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "gave_up" and out.summary == "zu klein"
    assert out.steps == ["point: Click the tiny button -> failed (timed out)"]


def test_what_it_types_and_presses_is_marked_as_its_own(fast):
    planner = FakePlanner([("type_text", {"text": "Brocken"}), ("press_keys", {"keys": ["enter"]}),
                           ("finish", {"summary": "ok"})])
    hand, inside = FakeHand(), []
    marked = [False]

    @contextlib.contextmanager
    def own_keys():
        marked[0] = True
        yield
        marked[0] = False
    real = hand.call

    def call(op, wait=0, **args):
        if op == "keys":
            inside.append(("keys", marked[0]))
        return real(op, wait, **args)
    hand.call = call
    try:
        doer.run(
            "search", doer.Planner(planner.url, ""), hand, lambda t: inside.append(("type", marked[0])),
            threading.Event(), own_keys=own_keys)
    finally:
        planner.close()
    assert inside == [("type", True), ("keys", True)] and marked == [False]


def test_the_user_moving_the_mouse_during_a_click_stops_that_click_and_the_task_goes_on(fast):
    planner = FakePlanner([("point", {"instruction": "Click A"}), ("finish", {"summary": "ok"})])
    hand = FakeHand()
    real = hand.call

    def call(op, wait=0, **args):
        out = real(op, wait, **args)
        return dict(out, how="stopped", taken=True) if op == "point" else out
    hand.call = call
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "done" and len(hand.ops("point")) == 1
    assert "stopped: the user moved the mouse" in planner.got[1]["json"]["messages"][1]["content"][0]["text"]


def test_a_mouse_step_that_did_nothing_twice_is_not_done_again_and_the_planner_is_told(fast):
    again = ("point", {"instruction": "Click the Anmelden button"})
    planner = FakePlanner([again, again, again, ("type_text", {"text": "Ada"}), ("finish", {"summary": "x"})])
    hand = FakeHand()
    hand.changes = False
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "done" and len(hand.ops("point")) == 2
    told = planner.got[3]["json"]["messages"][1]["content"][0]["text"]
    assert "not done: it did nothing 2 times already" in told


def test_going_round_in_circles_three_times_is_stuck(fast):
    again = ("point", {"instruction": "Click the Anmelden button"})
    planner = FakePlanner([again] * 5 + [("finish", {"summary": "x"})])
    hand = FakeHand()
    hand.changes = False
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "stuck" and out.summary == "Click the Anmelden button"
    assert len(hand.ops("point")) == 2


def test_a_mouse_step_that_changes_the_screen_may_come_again(fast):
    again = ("point", {"instruction": "Click the Next button"})
    planner = FakePlanner([again, again, again, again, ("finish", {"summary": "Seite 5."})])
    hand = FakeHand()
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "done" and len(hand.ops("point")) == 4


def test_replace_selects_what_the_field_holds_before_typing(fast):
    planner = FakePlanner([("type_text", {"text": "Hannover", "replace": True}),
                           ("type_text", {"text": " Mitte"}), ("finish", {"summary": "ok"})])
    hand, typed = FakeHand(), []
    try:
        run(planner, hand, typed=typed)
    finally:
        planner.close()
    assert hand.ops("keys") == [{"keys": ["ctrl", "a"]}]
    assert typed == ["Hannover", " Mitte"]


def test_the_planner_hears_whether_the_screen_changed_only_when_allowed(fast, monkeypatch):
    for allowed, said in ((False, "point: Click Suchen -> released"),
                          (True, "point: Click Suchen -> released; nothing on the screen changed")):
        monkeypatch.setattr(doer, "NOTE_CHANGES", allowed)
        planner = FakePlanner([("point", {"instruction": "Click Suchen"}), ("finish", {"summary": "ok"})])
        hand = FakeHand()
        hand.changes = False
        try:
            out = run(planner, hand)
        finally:
            planner.close()
        assert out.steps == [said]


def test_a_trace_keeps_each_screen_and_what_was_chosen(fast, tmp_path):
    planner = FakePlanner([("point", {"instruction": "Click the Name text field"}), ("finish", {"summary": "ok"})])
    folder = tmp_path / "do-runs" / "2026-12-15-060000"
    try:
        run(planner, FakeHand(), trace=folder)
    finally:
        planner.close()
    import json as _json
    record = _json.loads((folder / "run.json").read_text())
    assert sorted(p.name for p in folder.iterdir()) == ["01.jpg", "02.jpg", "run.json"]
    assert record["status"] == "done" and [c["tool"] for c in record["chosen"]] == ["point", "finish"]


def test_the_same_mouse_step_a_fifth_time_is_stuck_even_when_it_changes_the_screen(fast):
    again = ("point", {"instruction": "Checkbox Teilzeit in the left sidebar"})
    planner = FakePlanner([again] * 7 + [("finish", {"summary": "x"})])
    hand = FakeHand()
    try:
        out = run(planner, hand)
    finally:
        planner.close()
    assert out.status == "stuck" and len(hand.ops("point")) == 4


def test_an_answer_comes_with_finish_and_no_answer_tool_is_offered(fast):
    planner = FakePlanner([("finish", {"summary": "  Der Artikel sagt drei Dinge.  "})])
    out = run(planner, FakeHand())
    planner.close()
    assert out.status == "done" and out.summary == "Der Artikel sagt drei Dinge."
    assert "answer" not in [t["function"]["name"] for t in doer.TOOLS] and "read_page" in doer.SYSTEM


def test_read_page_gives_the_planner_the_text_once_with_its_own_keys(fast):
    planner = FakePlanner([("read_page", {}), ("finish", {"summary": "kurz"})])
    hand = FakeHand()
    real = hand.call

    def call(op, wait=0, **args):
        out = real(op, wait, **args)
        return {"text": "Seite " * 5000} if op == "page_text" else out
    hand.call = call
    owned = []

    @contextlib.contextmanager
    def own_keys():
        owned.append(True)
        yield
    try:
        out = run(planner, hand, own_keys=own_keys)
    finally:
        planner.close()
    told = planner.got[1]["json"]["messages"][1]["content"][0]["text"]
    assert out.status == "done" and owned
    assert "The text of the page (read_page):" in told and len(told) < doer.PAGE_TEXT_MAX + 2000
    assert "read_page: 30000 characters" in told


def test_typing_holds_the_hand_and_lets_go_after(fast):
    planner = FakePlanner([("type_text", {"text": "Hannover"}), ("finish", {"summary": "ok"})])
    hand = FakeHand()
    typed = []
    try:
        run(planner, hand, typed=typed)
    finally:
        planner.close()
    names = [o for o, _ in hand.got]
    assert typed == ["Hannover"] and names.index("grab") < names.index("let_go")


def test_the_waiting_for_the_other_tasks_does_not_count_against_the_time(fast):
    planner = FakePlanner([("point", {"instruction": "Click A"}), ("finish", {"summary": "ok"})])
    hand = FakeHand()
    real = hand.call

    def call(op, wait=0, **args):
        out = real(op, wait, **args)
        return dict(out, waited=500.0) if op == "point" else out
    hand.call = call
    try:
        out = run(planner, hand, budget_s=1.0)
    finally:
        planner.close()
    assert out.status == "done"


def test_the_server_is_started_from_the_install_beside_its_python(tmp_path):
    bin_ = tmp_path / "server/.venv/bin"
    bin_.mkdir(parents=True)
    (bin_ / "python").write_text("")
    assert doer.server_command({"do_dexter_python": str(bin_ / "python")}) == []
    (bin_ / "dexter-server").write_text("")
    assert doer.server_command({"do_dexter_python": str(bin_ / "python"), "do_dexter_url": "ws://127.0.0.1:9911/ws",
                                "do_dexter_device": "cuda:1"}) == [
        str(bin_ / "dexter-server"), "serve", "--host", "127.0.0.1", "--port", "9911", "--device", "cuda:1"]


def test_a_server_that_answers_is_left_alone_and_only_its_own_is_stopped(monkeypatch):
    server = doer.DexterServer()
    monkeypatch.setattr(doer, "port_open", lambda url, timeout=0.5: True)
    monkeypatch.setattr(doer.subprocess, "Popen", lambda *a, **kw: pytest.fail("started a second server"))
    server.ensure({"do_dexter_python": "/x/python"})
    server.stop_if_idle(0, busy=False)              # none of its own: nothing to stop
    assert server.proc is None


@pytest.mark.parametrize("text", ["DE89 3704 0044 0532 0130 00", "DE89370400440532013000", "4111 1111 1111 1111",
                                  "4111-1111-1111-1111"])
def test_made_up_payment_details_are_never_typed(fast, text):
    planner = FakePlanner([("type_text", {"text": text}), ("finish", {"summary": "bestellt"})])
    typed = []
    out = run(planner, FakeHand(), typed=typed)
    planner.close()
    assert typed == [] and out.status == "gave_up" and out.summary == doer.PAYMENT_STOP


def test_payment_details_the_user_said_are_typed_and_other_numbers_too():
    assert not doer.payment_data("DE89 3704 0044 0532 0130 00", "Zahl mit DE89370400440532013000")
    assert not doer.payment_data("0511 446 2810", "Ruf an")                    # a phone number
    assert not doer.payment_data("12345", "Postleitzahl")
    assert not doer.payment_data("Max Mustermann", "x")


def test_the_trace_clears_only_old_runs_named_by_time(tmp_path, monkeypatch):
    monkeypatch.setattr(doer, "TRACE_KEEP", 2)
    for name in ("2026-12-15-070000", "2026-12-15-070100", "2026-12-15-070200", "dd-01"):
        (tmp_path / name).mkdir()
    doer.Trace(tmp_path / "2026-12-15-080000", "x")
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == ["2026-12-15-070100", "2026-12-15-070200", "2026-12-15-080000", "dd-01"]


@pytest.mark.parametrize("instruction", ['Click the "Zahlungspflichtig bestellen" button', "Click Buy now",
                                         "Click the Place order button", "Click Jetzt kaufen"])
def test_the_last_click_to_buy_is_never_made(fast, instruction):
    planner = FakePlanner([("point", {"instruction": instruction}), ("finish", {"summary": "bestellt"})])
    hand = FakeHand()
    out = run(planner, hand)
    planner.close()
    assert hand.ops("point") == [] and out.status == "gave_up" and out.summary == doer.ORDER_STOP


def test_putting_into_the_cart_is_no_purchase():
    for step in ("Click the In den Warenkorb button", "Click Add to cart", "Click the Bestellungen link"):
        assert not doer.ORDER.search(step)


class TreeHand(FakeHand):
    """A hand in a browser with the page's controls."""
    LINES = ['[1] field "Vorname" (empty)', '[2] checkbox "Datenschutz" (unchecked)',
             '[3] button "Zahlungspflichtig bestellen"']

    def call(self, op, wait=0, **args):
        if op == "controls":
            self.got.append((op, args))
            return {"lines": self.LINES, "below": 0}
        if op in ("click_control", "find", "drag", "choose"):
            self.got.append((op, args))
            return {"how": "clicked"}
        return super().call(op, wait, **args)


def test_with_the_page_s_controls_the_planner_sees_them_and_clicks_by_number(fast):
    planner = FakePlanner([("click", {"number": 2}), ("finish", {"summary": "ok"})])
    hand = TreeHand()
    out = run(planner, hand)
    planner.close()
    first = planner.got[0]["json"]
    assert '[2] checkbox "Datenschutz" (unchecked)' in first["messages"][1]["content"][0]["text"]
    assert "click" in [t["function"]["name"] for t in first["tools"]]
    assert hand.ops("click_control") == [{"number": 2}] and out.status == "done"
    assert '-> clicked; the screen changed' in planner.got[1]["json"]["messages"][1]["content"][0]["text"]


def test_without_controls_click_and_find_are_not_offered(fast):
    planner = FakePlanner([("finish", {"summary": "ok"})])
    run(planner, FakeHand())
    planner.close()
    names = [t["function"]["name"] for t in planner.got[0]["json"]["tools"]]
    assert "click" not in names and "find" not in names and "drag" in names


def test_a_listed_control_to_buy_is_never_clicked(fast):
    planner = FakePlanner([("click", {"number": 3}), ("finish", {"summary": "bestellt"})])
    hand = TreeHand()
    out = run(planner, hand)
    planner.close()
    assert hand.ops("click_control") == [] and out.status == "gave_up" and out.summary == doer.ORDER_STOP


def test_drag_and_find_reach_the_hand(fast):
    planner = FakePlanner([("find", {"text": "Zaunkönig"}), ("drag", {"points": [[0.1, 0.5], [0.9, 0.5]], "number": 1}),
                           ("finish", {"summary": "ok"})])
    hand = TreeHand()
    run(planner, hand)
    planner.close()
    assert hand.ops("find") == [{"text": "Zaunkönig"}]
    assert hand.ops("drag") == [{"points": [[0.1, 0.5], [0.9, 0.5]], "number": 1}]


def test_fill_clicks_the_field_then_replaces_what_it_holds(fast):
    planner = FakePlanner([("fill", {"number": 1, "text": "Erika"}), ("choose", {"number": 2, "option": "Umzug"}),
                           ("finish", {"summary": "ok"})])
    hand = TreeHand()
    typed = []
    run(planner, hand, typed=typed)
    planner.close()
    names = [o for o, _ in hand.got]
    assert typed == ["Erika"] and hand.ops("click_control") == [{"number": 1}]
    assert names.index("click_control") < names.index("grab") < names.index("keys") < names.index("let_go")
    assert hand.ops("keys") == [{"keys": ["ctrl", "a"]}] and hand.ops("choose") == [{"number": 2, "option": "Umzug"}]


def test_stuck_but_the_goal_shows_as_reached_ends_as_done(fast):
    again = ("point", {"instruction": "Click the Send button"})
    planner = FakePlanner([again] * 5 + [("_text", {"text": '{"reached": true, "summary": "Abgeschickt."}'})])
    hand = FakeHand()
    hand.changes = False
    out = run(planner, hand)
    planner.close()
    assert out.status == "done" and out.summary == "Abgeschickt."
    assert planner.got[-1]["json"]["messages"][0]["content"] == doer.REACHED


def test_stuck_and_not_reached_stays_stuck(fast):
    again = ("point", {"instruction": "Click the Send button"})
    planner = FakePlanner([again] * 5 + [("_text", {"text": '{"reached": false, "summary": ""}'})])
    hand = FakeHand()
    hand.changes = False
    out = run(planner, hand)
    planner.close()
    assert out.status == "stuck"


TREE = {"title": "Kontakt", "dpr": 1, "below": 0, "screen": [100, 50, 1200, 900, 1200, 800],
        "controls": [{"id": 1, "kind": "field", "name": "Vorname", "state": ["empty"], "x": 200, "y": 100, "w": 300, "h": 30},
                     {"id": 2, "kind": "dropdown", "name": "Betreff", "state": [], "x": 200, "y": 200, "w": 300, "h": 30}]}


class FakeSource:
    def __init__(self, tree=TREE):
        self.tree, self.got = tree, []

    def request(self, op, timeout=4.0, **args):
        self.got.append((op, args))
        if op == "tree":
            return {"tree": json.dumps(self.tree)}
        return {"how": f"{op} ok"}


def test_tree_view_puts_each_control_on_the_screen_below_the_toolbars():
    view = doer.tree_view(TREE)
    assert view["lines"] == ['[1] field "Vorname" (empty)', '[2] dropdown "Betreff"']
    assert view["page"] == (100, 150, 1200, 800)             # 100 px of toolbars above the page
    assert view["points"][1] == (300, 250) and view["boxes"][2] == (150, 335, 300, 30)


def test_the_tree_hand_clicks_a_control_where_it_is_and_asks_the_browser_for_the_rest():
    hand = FakeHand()
    tree = doer.TreeHand(hand, FakeSource())
    hand.call = lambda op, wait=0, **a: (hand.got.append((op, a)), {"area": [90, 40, 1220, 920]} if op == "open" else {"how": "clicked"})[1]
    tree.call("open", url="ws://x", window=7)
    assert tree.call("controls")["lines"][0] == '[1] field "Vorname" (empty)'
    tree.call("click_control", number=1)
    assert hand.ops("click_at") == [{"x": 300, "y": 250}]
    assert tree.call("choose", number=2, option="Umzug") == {"how": "choose ok"}
    tree.call("drag", points=[[0, 0], [1, 1]], number=2)
    assert hand.ops("drag") == [{"points": [[0, 0], [1, 1]], "box": (150, 335, 300, 30)}]


def test_a_browser_page_outside_the_task_s_window_is_not_used():
    hand = FakeHand()
    hand.call = lambda op, wait=0, **a: {"area": [2000, 0, 800, 600]} if op == "open" else {}
    tree = doer.TreeHand(hand, FakeSource())
    tree.call("open", url="ws://x", window=7)
    assert tree.call("controls") == {}
    assert tree.call("click_control", number=1) == {"how": "no such control"}


def test_a_plan_is_laid_beside_the_first_step_and_guides_the_steps_after_it(fast, monkeypatch):
    monkeypatch.setattr(doer, "PLAN_FIRST", True)
    planner = FakePlanner([("point", {"instruction": "Click the Name field"}),
                           ("replan", {"steps": ["Type Ada into Name", "Click Send"]}),
                           ("finish", {"summary": "Sent."})])
    planner.plan_reply = '{"steps": ["1. Click the Name field", "2. Type Ada into Name", "3. Click Send"]}'
    out = run(planner, FakeHand())
    planner.close()
    steps = [g["json"] for g in planner.got if g["json"]["messages"][0]["content"] != doer.PLAN]
    said = [s["messages"][1]["content"][0]["text"] for s in steps]
    assert out.status == "done" and len(steps) == 3
    assert "The plan" not in said[0]                         # the first step does not wait for the plan
    assert "1. Click the Name field\n2. Type Ada into Name\n3. Click Send" in said[1]
    assert "replan" in [t["function"]["name"] for t in steps[1]["tools"]]
    assert "1. Type Ada into Name\n2. Click Send" in said[2] and "replan: a new plan of 2 steps" in out.steps


PLAN_REPLY = json.dumps({"steps": [{"tool": "type_text", "into": "Vorname", "text": "Ada"},
                                   {"tool": "type_text", "into": "Nachname", "text": "Lovelace"},
                                   {"tool": "point", "instruction": 'Click the "Weiter" button'},
                                   {"tool": "point", "instruction": 'Click the "Senden" button'}]})


def test_the_plan_s_actions_are_done_one_after_the_other_without_a_turn_each(fast, monkeypatch):
    monkeypatch.setattr(doer, "PLAN_FIRST", True)
    planner = FakePlanner([("type_text", {"text": "Ada", "into": "Vorname"}),
                           ("_text", {"text": '{"fits": true, "next": 2}'}),      # the plan, from its 2nd action
                           ("_text", {"text": '{"fits": true, "next": 1}'}),      # after "Weiter": still the plan
                           ("finish", {"summary": "Sent."})])
    planner.plan_reply = PLAN_REPLY
    hand, typed = FakeHand(), []
    out = run(planner, hand, typed=typed, goal="Trag Ada Lovelace ein und schick es ab")
    planner.close()
    asked = [g["json"]["messages"][0]["content"] for g in planner.got]
    assert out.status == "done" and typed == ["Ada", "Lovelace"]
    assert asked.count(doer.CHECK_PLAN) == 2 and len(hand.ops("point")) >= 2
    assert "plan: its actions from 2 on, one after the other" in out.steps


def test_a_plan_that_no_longer_fits_the_screen_goes_back_to_the_planner(fast, monkeypatch):
    monkeypatch.setattr(doer, "PLAN_FIRST", True)
    planner = FakePlanner([("type_text", {"text": "Ada", "into": "Vorname"}),
                           ("_text", {"text": '{"fits": true, "next": 2}'}),
                           ("_text", {"text": '{"fits": false}'}),                 # after "Weiter": another page
                           ("give_up", {"reason": "Eine Anmeldung."})])
    planner.plan_reply = PLAN_REPLY
    out = run(planner, FakeHand(), typed=[], goal="Trag Ada Lovelace ein und schick es ab")
    planner.close()
    assert out.status == "gave_up" and "plan: the other 1 actions no longer fit the screen" in out.steps


def test_a_plan_run_types_only_the_user_s_own_words_and_nothing_into_a_password_field(fast, monkeypatch):
    monkeypatch.setattr(doer, "PLAN_FIRST", True)
    planner = FakePlanner([("point", {"instruction": 'Click the "E-Mail" field'}),
                           ("_text", {"text": '{"fits": true, "next": 1}'}),
                           ("give_up", {"reason": "Eine Anmeldung: das machst du."})])
    planner.plan_reply = json.dumps({"steps": [{"tool": "type_text", "into": "E-Mail", "text": "DEINE_EMAIL"},
                                               {"tool": "type_text", "into": "Passwort", "text": "geheim"},
                                               {"tool": "point", "instruction": 'Click the "Anmelden" button'}]})
    typed = []
    out = run(planner, FakeHand(), typed=typed)
    planner.close()
    assert typed == [] and out.status == "gave_up"
    assert not any(s.startswith("plan: its actions") for s in out.steps)


def test_the_planner_thinks_at_its_effort_but_finding_a_place_does_not(fast):
    planner = FakePlanner([("point", {"instruction": "Click the Name field"}), ("_text", {"text": '{"bbox_2d": [1, 1, 9, 9]}'}),
                           ("finish", {"summary": "Done."})])
    out = doer.run("fill in the form", doer.Planner(planner.url, "qwen4-35b-a3b", effort="low"), FakeHand(), [].append,
                   threading.Event())
    p2 = doer.Planner(planner.url, "m", effort="low")
    p2.locate("the Name field", "AAAA")
    planner.close()
    sent = [g["json"] for g in planner.got]
    assert out.status == "done" and sent[0]["reasoning_effort"] == "low" and sent[0]["max_tokens"] > 1000
    assert "reasoning_effort" not in sent[-1]


def test_without_a_plan_the_steps_go_on_as_before(fast, monkeypatch):
    monkeypatch.setattr(doer, "PLAN_FIRST", True)
    planner = FakePlanner([("point", {"instruction": "Click the Name field"}), ("finish", {"summary": "Done."})])
    planner.plan_reply = "no idea"
    out = run(planner, FakeHand())
    planner.close()
    steps = [g["json"] for g in planner.got if g["json"]["messages"][0]["content"] != doer.PLAN]
    assert out.status == "done" and "The plan" not in steps[1]["messages"][1]["content"][0]["text"]
    assert "replan" not in [t["function"]["name"] for t in steps[1]["tools"]]


def test_a_form_s_fields_go_in_one_turn_one_after_the_other_and_quickly(fast):
    planner = FakePlanner([("steps", {"steps": [{"tool": "type_text", "text": "Ada", "into": "Vorname"},
                                                {"tool": "type_text", "text": "Lovelace", "into": "Nachname"},
                                                {"tool": "point", "instruction": "Click the Senden button"},
                                                {"tool": "open_door"}]}),
                           ("finish", {"summary": "Sent."})])
    hand = FakeHand()
    typed = []
    out = run(planner, hand, typed=typed)
    planner.close()
    assert out.status == "done" and len(planner.got) == 2          # the planner: the batch, then finish
    assert typed == ["Ada", "Lovelace"] and len(hand.ops("point")) >= 1
    assert out.steps[0] == "steps: 3 at once"
    assert {a["most_s"] for a in hand.ops("settle")} == {doer.QUICK_SETTLE_S[1]}


def test_a_batch_stops_at_its_first_step_that_did_not_work(fast):
    planner = FakePlanner([("steps", {"steps": [{"tool": "press_keys", "keys": ["tab"]},
                                                {"tool": "type_text", "text": "Ada"},
                                                {"tool": "type_text", "text": "Lovelace"}]}),
                           ("finish", {"summary": "Done."})])
    hand = FakeHand()
    hand.changes = False                                   # nothing changes: the first step did not work
    typed = []
    out = run(planner, hand, typed=typed)
    planner.close()
    assert typed == [] and out.status == "done"
    assert any(h.startswith("steps: the other 2 left out") for h in out.steps)


def test_each_request_to_the_browser_says_where_the_task_s_window_is(caplog):
    hand = FakeHand()
    hand.call = lambda op, wait=0, **a: {"area": [2000, 0, 800, 600], "dip": 1.5} if op == "open" else {}
    source = FakeSource()
    tree = doer.TreeHand(hand, source)
    tree.call("open", url="ws://x", window=7)
    with caplog.at_level("INFO", logger="dictate"):
        tree.call("controls")
        tree.call("controls")
    tree.call("choose", number=2, option="Umzug")
    assert [a for _, a in source.got] == [{"area": [2000, 0, 800, 600], "dip": 1.5}] * 2 + \
        [{"number": 2, "option": "Umzug", "area": [2000, 0, 800, 600], "dip": 1.5}]
    said = [r.getMessage() for r in caplog.records if "left out" in r.getMessage()]
    assert len(said) == 1 and "outside the window" in said[0]


def test_after_a_step_that_changed_the_screen_the_planner_hears_the_goal_shows_as_reached(fast, monkeypatch):
    monkeypatch.setattr(doer, "CHECK_EACH_STEP", True)
    planner = FakePlanner([("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"shows": "Schritt 3", "reached": true, "summary": "Weiter."}'}),
                           ("finish", {"summary": "Einen Schritt weiter."})])
    hand = FakeHand()
    out = run(planner, hand)
    planner.close()
    assert out.status == "done" and out.summary == "Einen Schritt weiter." and len(hand.ops("point")) == 1
    assert "A second look at this screen says the goal shows as reached (Weiter.)" in \
        planner.got[2]["json"]["messages"][1]["content"][0]["text"]


def test_a_pointer_step_with_a_number_is_a_click_on_that_control(fast):
    planner = FakePlanner([("point", {"number": 2}), ("point", {"instruction": '[1] field "Vorname"'}),
                           ("finish", {"summary": "ok"})])
    hand = TreeHand()
    run(planner, hand)
    planner.close()
    assert hand.ops("point") == [] and hand.ops("click_control") == [{"number": 2}, {"number": 1}]


def test_a_vague_pointer_step_and_pixel_drag_points_are_refused(fast):
    planner = FakePlanner([("point", {"instruction": "button"}), ("drag", {"points": [[1692, 331], [1850, 331]]}),
                           ("click", {"number": "[2]"}), ("finish", {"summary": "ok"})])
    hand = TreeHand()
    run(planner, hand)
    planner.close()
    assert hand.ops("point") == [] and hand.ops("drag") == [] and hand.ops("click_control") == [{"number": 2}]


def test_a_finish_the_screen_does_not_show_is_sent_back_once(fast, monkeypatch):
    monkeypatch.setattr(doer, "CHECK_FINISH", True)
    no = ("_text", {"text": '{"shows": "the start page", "reached": false, "summary": ""}'})
    planner = FakePlanner([("finish", {"summary": "Done."}), no, ("point", {"instruction": "Click the Suchen button"}),
                           ("finish", {"summary": "Gesucht."}), no])
    hand = FakeHand()
    out = run(planner, hand)
    planner.close()
    assert out.status == "done" and out.summary == "Gesucht." and len(hand.ops("point")) == 1
    assert "not taken" in planner.got[2]["json"]["messages"][1]["content"][0]["text"]


def test_the_planner_gets_today_and_the_weekdays_of_the_next_months():
    import datetime
    hint = doer.calendar_hint(datetime.date(2026, 12, 15))
    assert hint.startswith("Today is Tuesday, 15 December 2026.")
    assert "January 2027: Mon 4 11 18 25;" in hint and "February 2027" in hint


def test_a_click_that_names_exactly_one_listed_control_lands_on_it():
    lines = ['[4] button "Kleinkinder mehr"', '[5] button "Kinder mehr"', '[6] button "Löschen" in "Haas"',
             '[7] button "Löschen" in "Wolf"']
    assert doer.named_control('Click the "Kinder mehr" button.', lines) == 5
    assert doer.named_control("Click the „Kinder mehr“ button", lines) == 5
    assert doer.named_control('Click the "Löschen" button in the row of Haas', lines) is None   # two of them
    assert doer.named_control('Drag the card "Kinder mehr" onto Done', lines) is None


def test_move_drags_a_listed_card_from_its_centre_onto_the_place_with_the_text():
    hand = FakeHand()
    hand.call = lambda op, wait=0, **a: (hand.got.append((op, a)), {"area": [90, 40, 1220, 920]} if op == "open" else {"how": "dragged"})[1]

    class Source(FakeSource):
        def request(self, op, timeout=4.0, **args):
            if op == "where":
                self.got.append((op, args))
                return {"at": {"x": 700, "y": 60, "w": 80, "h": 20}}
            return super().request(op, timeout, **args)
    source = Source()
    tree = doer.TreeHand(hand, source)
    tree.call("open", url="ws://x", window=7)
    tree.call("controls")
    assert tree.call("move", number=1, onto="Done") == {"how": "dragged"}
    assert ("where", {"text": "Done", "area": [90, 40, 1220, 920], "dip": 1.0}) in source.got
    assert hand.ops("drag") == [{"points": [[300, 250], [800, 210]], "absolute": True}]


def test_the_first_click_measures_where_the_page_sees_the_pointer_and_corrects_the_sums():
    hand = FakeHand()
    hand.call = lambda op, wait=0, **a: (hand.got.append((op, a)), {"area": [90, 40, 1220, 920]} if op == "open" else {"how": "ok"})[1]

    class Source(FakeSource):          # the browser has a 10 px shadow left and 5 px more on top than the sums say
        def request(self, op, timeout=4.0, **args):
            if op == "pointer":
                return {"at": {"x": 190, "y": 95}}
            return super().request(op, timeout, **args)
    tree = doer.TreeHand(hand, Source())
    tree.call("open", url="ws://x", window=7)
    tree.call("controls")
    tree.call("click_control", number=1)
    tree.call("click_control", number=2)
    assert hand.ops("hover_at") == [{"x": 300, "y": 250}]                     # measured once
    assert hand.ops("click_at") == [{"x": 310, "y": 255}, {"x": 310, "y": 355}]


def test_odd_numbers_from_the_planner_are_a_failed_step_not_a_crash():
    hand = FakeHand()
    hand.call = lambda op, wait=0, **a: (hand.got.append((op, a)), {"area": [90, 40, 1220, 920]} if op == "open" else {"how": "ok"})[1]
    tree = doer.TreeHand(hand, FakeSource())
    tree.call("open", url="ws://x", window=7)
    tree.call("controls")
    assert tree.call("drag", points=[[0, 0], [1, 1]], number=[1, 2]) == {"how": "ok"}     # the first number counts
    assert tree.call("click_control", number=["x"]) == {"how": "no such control"}
    assert tree.call("click_control", number="[2]")["how"] == "ok"


def test_without_controls_a_click_goes_where_the_planner_finds_its_target(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": 'Right-click the "Senden" button'}),
                           ("_text", {"text": '```json\n[{"bbox_2d": [100, 200, 300, 400], "label": "x"}]\n```'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    out = run(planner, hand)
    assert out.status == "done" and hand.ops("point") == []
    assert hand.ops("click_share") == [{"fx": 0.2, "fy": 0.3, "button": 3, "double": False}]
    asked = planner.got[1]["json"]["messages"][1]["content"][1]["text"]
    assert asked.startswith('Locate the "Senden" button.')


@pytest.mark.parametrize("answer, at", [
    ('```json\n[{"bbox_2d": [728, 321], "label": "the center of the right box"}]\n```', (0.728, 0.321)),
    ('```json\n{\n    "bbox_2d": [728, 321],\n}\n```', (0.728, 0.321)),
    ('{"point_2d": [728, 321]}', (0.728, 0.321)),
    ('{"bbox_2d": [600, 140, 860, 500]}', (0.73, 0.32)),
    ('{"bbox_2d": [728, 3210]}', None),
    ('{"bbox_2d": [728, 321, 800]}', None),
    ('{"bbox_2d": []}', None)])
def test_the_middle_of_something_is_a_point_and_no_box(answer, at, monkeypatch):
    planner = doer.Planner("http://x/v1", "m")
    monkeypatch.setattr(planner, "_text", lambda *a, **k: answer)
    assert planner.locate("the center of the right box", "AAAA") == at


def test_a_target_the_planner_does_not_find_is_left_to_dexter(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Double-click the file Bericht"}),
                           ("_text", {"text": "I cannot see it."}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert hand.ops("click_share") == [] and [p["instruction"] for p in hand.ops("point")] == ["Double-click the file Bericht"]


def test_a_found_click_that_did_nothing_is_tried_again_by_dexter(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("point", {"instruction": "Click the Weiter button"}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    hand.changes = False
    run(planner, hand)
    assert len(hand.ops("click_share")) == 1 and len(hand.ops("point")) == 1


def test_without_controls_a_scroll_turns_the_wheel_over_the_middle(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": 'Scroll down until "Impressum" shows'}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert hand.ops("wheel") == [{"fx": 0.5, "fy": 0.55, "ticks": -doer.SCROLL_TICKS}] and hand.ops("point") == []


def test_a_scroll_inside_a_list_turns_the_wheel_over_the_list(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Scroll up within the animal list on the left to reveal more."}),
                           ("_text", {"text": '{"bbox_2d": [100, 300, 300, 700]}'}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert hand.ops("wheel") == [{"fx": 0.2, "fy": 0.5, "ticks": doer.SCROLL_TICKS}]
    assert "Locate the animal list on the left." in planner.got[1]["json"]["messages"][1]["content"][1]["text"]


def test_a_found_place_a_second_look_rejects_is_told_once_then_left_to_dexter(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    no = [("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}), ("_text", {"text": '{"on": false}'})]
    step = ("point", {"instruction": "Click the Speichern button"})
    planner = FakePlanner([step, *no, step, *no, ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert hand.ops("click_share") == [] and [p["instruction"] for p in hand.ops("point")] == ["Click the Speichern button"]
    assert hand.ops("ring")[0] == {"jpeg": "AAAA", "fx": 0.015, "fy": 0.015}
    assert "not seen where it was looked for" in json.dumps(planner.got[3]["json"]["messages"])


def test_a_card_is_dragged_from_where_it_is_found_to_where_its_place_is_found(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": 'Drag the card "Login" onto the column "Done"'}),
                           ("_text", {"text": '{"bbox_2d": [100, 100, 200, 200]}'}), ("_text", {"text": '{"on": true}'}),
                           ("_text", {"text": '{"bbox_2d": [800, 500, 900, 600]}'}), ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert hand.ops("drag") == [{"points": [[0.15, 0.15], [0.85, 0.55]], "drop": True}] and hand.ops("point") == []
    assert 'Locate the card "Login".' in planner.got[1]["json"]["messages"][1]["content"][1]["text"]
    assert 'Locate the column "Done".' in planner.got[3]["json"]["messages"][1]["content"][1]["text"]


class Paper(FakeHand):
    """A window with one text; dragging carries its marked words off."""
    text, stuck = "Brot, Käse und Trauben", False

    def call(self, op, wait=0, **args):
        if op == "controls":
            return {"lines": [f'[1] field "Notiz" (holds "{self.text[:40]}")', '[2] button "Fett"']}
        if op == "holds":
            return {"text": self.text} if args["number"] == 1 else {}
        if op == "drag":
            self.text = "Käse Brot, und Trauben"
        if op == "keys" and args.get("keys") == ["ctrl", "z"] and not self.stuck:
            self.text = Paper.text
        return super().call(op, wait, **args)


def test_a_drag_that_carries_words_off_is_taken_back(fast):
    planner = FakePlanner([("drag", {"points": [[0.1, 0.1], [0.3, 0.1]]}), ("finish", {"summary": "ok"})])
    hand = Paper()
    run(planner, hand, goal="Markiere Käse")
    assert hand.text == Paper.text and "moved marked words" in json.dumps(planner.got[1]["json"]["messages"])
    hand = Paper()
    hand.stuck = True
    out = run(FakePlanner([("drag", {"points": [[0.1, 0.1], [0.3, 0.1]]}), ("finish", {"summary": "ok"})]), hand, goal="Markiere Käse")
    assert out.status == "gave_up" and out.summary == doer.SPOILT


def test_a_circle_is_not_dragged_as_a_flat_line(fast):
    planner = FakePlanner([("drag", {"points": [[0.2, 0.5], [0.8, 0.5]]}), ("drag", {"points": [[0.35, 0.3], [0.65, 0.7]]}), ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand, goal="Zeichne einen Kreis")
    assert hand.ops("drag") == [{"points": [[0.35, 0.3], [0.65, 0.7]], "number": None, "drop": True, "even": "square"}] and doer.FLAT in json.dumps(planner.got[1]["json"]["messages"])
    level = [[0.2, 0.5], [0.8, 0.5]]
    assert not doer.flat_ring({}, "Zeichne eine Linie", level) and not doer.flat_ring({}, "Schieb die Karte Kreis nach rechts", level)


def test_moving_the_mouse_over_something_stays_with_dexter(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    assert doer.DRAGGING.match("Move the mouse over the Hilfe menu") is None
    assert doer.DRAGGING.match("Move the pointer onto the logo") is None
    assert doer.DRAGGING.match("Drag the slider to the right end").group(2) == "the right end"


def test_what_counts_as_a_click():
    assert doer.click_parts('Right-click the "Senden" button.') == ("right-click", 'the "Senden" button')
    assert doer.click_parts("the Postleitzahl input field") == ("click", "the Postleitzahl input field")
    assert doer.click_parts("radio Wohnung im Obergeschoss") == ("click", "radio Wohnung im Obergeschoss")
    assert doer.click_parts("Double-click on the file Bericht") == ("double-click", "the file Bericht")
    assert doer.click_parts("Toggle the switch for Push") == ("toggle", "the switch for Push")
    for other in ("Scroll down until Impressum shows", "Drag the card onto Done", "Hover over Hilfe",
                  "Move the mouse over the logo", "Show search results for Fundbüro"):
        assert doer.click_parts(other) is None


def test_a_point_that_copies_the_history_line_is_cut_to_its_instruction(fast):
    planner = FakePlanner([("point", {"instruction": "Betreff dropdown -> clicked; the screen changed"}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert [p["instruction"] for p in hand.ops("point")] == ["Betreff dropdown"]


def test_a_point_that_only_echoes_a_step_is_not_done(fast):
    planner = FakePlanner([("point", {"instruction": "the screen changed"}),
                           ("point", {"instruction": "Nothing on the screen changed."}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert hand.ops("point") == []
    assert "that is what a step said" in json.dumps(planner.got[2]["json"]["messages"])


def test_the_run_folder_needs_no_getuid(monkeypatch):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.delattr(doer.os, "getuid", raising=False)
    assert doer._run_dir().name == "brepper"


class AimlessHand(FakeHand):
    """Windows: no pointer model behind the hand."""
    pointer_model = False


def test_without_a_pointer_model_a_target_not_found_is_told_to_the_planner(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Double-click the file Bericht"}),
                           ("_text", {"text": "I cannot see it."}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    run(planner, hand)
    assert hand.ops("point") == [] and hand.ops("click_share") == []
    told = planner.got[2]["json"]["messages"][-1]["content"]
    assert "not found on the screen" in json.dumps(told)


def test_without_a_pointer_model_a_click_that_did_nothing_is_found_again(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    hand.changes = False
    run(planner, hand)
    assert len(hand.ops("click_share")) == 2 and hand.ops("point") == []


def test_without_a_pointer_model_an_unconfirmed_place_is_told_each_time(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
                           ("_text", {"text": '{"on": false}'}),
                           ("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
                           ("_text", {"text": '{"on": false}'}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    run(planner, hand)
    assert hand.ops("click_share") == [] and hand.ops("point") == []


def test_without_a_pointer_model_hovering_goes_to_the_found_place(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Hover over the Produkte menu"}),
                           ("_text", {"text": '{"bbox_2d": [100, 200, 300, 400]}'}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    run(planner, hand)
    assert hand.ops("hover_share") == [{"fx": 0.2, "fy": 0.3}] and hand.ops("point") == []


def test_without_a_pointer_model_a_failed_hover_is_a_failed_step(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)

    class Broken(AimlessHand):
        def call(self, op, wait=0, **args):
            if op == "hover_share":
                raise doer.BridgeError("hover_share: SendInput was blocked")
            return super().call(op, wait, **args)
    planner = FakePlanner([("point", {"instruction": "Hover over the Produkte menu"}),
                           ("_text", {"text": '{"bbox_2d": [100, 200, 300, 400]}'}),
                           ("finish", {"summary": "ok"})])
    out = run(planner, Broken())
    assert out.status == "done"


def test_without_a_pointer_model_a_target_never_seen_ends_as_stuck(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    calls = []
    for _ in range(6):
        calls += [("point", {"instruction": "Click the Weiter button"}),
                  ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
                  ("_text", {"text": '{"on": false}'})]
    planner = FakePlanner(calls)
    out = run(planner, AimlessHand())
    assert out.status == "stuck"


def test_the_browser_window_place_is_scaled_to_screen_pixels():
    tree = {"screen": [0, 0, 1280, 680, 1280, 600], "dpr": 1.5,
            "controls": [{"id": 1, "kind": "button", "name": "OK", "x": 100, "y": 50, "w": 40, "h": 20}]}
    view = doer.tree_view(tree, dip=1.5)
    assert view["points"][1] == (150, round(680 * 1.5 - 600 * 1.5 + 50 * 1.5))


def test_the_trace_keeps_each_hand_call_each_found_place_and_the_ring_pictures(fast, monkeypatch, tmp_path):
    import base64
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Click the Weiter button"}),
                           ("_text", {"text": '{"bbox_2d": [100, 200, 300, 400]}'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])

    class Picturing(AimlessHand):
        opened = {"area": [0, 0, 800, 600], "dip": 1.5}

        def call(self, op, wait=0, **args):
            out = super().call(op, wait, **args)
            if op in ("frame", "ring"):
                return {"jpeg": base64.b64encode(b"jpg").decode()}
            return {"how": "clicked", "at": [160, 180]} if op == "click_share" else out
    run(planner, Picturing(), trace=tmp_path / "2026-12-15-120000-1")
    folder = tmp_path / "2026-12-15-120000-1"
    got = json.loads((folder / "run.json").read_text())
    assert got["status"] == "done" and got["opened"]["dip"] == 1.5
    events = got["events"]
    assert any(e.get("locate") == "the Weiter button" and e.get("out") == [0.2, 0.3] for e in events)
    assert any(e.get("confirm") and e.get("out") is True and '"on": true' in e.get("said") for e in events)
    assert any(e.get("op") == "click_share" and e["out"]["at"] == [160, 180] for e in events)
    assert any(e.get("op") == "ring" and e["args"]["jpeg"] == "(picture)" for e in events)
    assert (folder / "01.jpg").exists() and (folder / "01-ring-1.jpg").exists()


def test_a_fact_about_the_user_is_asked_and_the_answer_comes_back(fast):
    asked = []
    planner = FakePlanner([("ask_about_user", {"question": "Wie lautet meine E-Mail-Adresse?"}),
                           ("finish", {"summary": "ok"})])
    run(planner, AimlessHand(), ask=lambda q: asked.append(q) or "erika@example.org")
    assert asked == ["Wie lautet meine E-Mail-Adresse?"]
    first = planner.got[0]["json"]
    assert "ask_about_user" in [t["function"]["name"] for t in first["tools"]]
    assert "ask_about_user for a fact about the user" in first["messages"][0]["content"]
    told = json.dumps(planner.got[1]["json"]["messages"][1]["content"])
    assert "erika@example.org" in told


def test_without_an_assistant_the_ask_tool_is_not_offered(fast):
    planner = FakePlanner([("finish", {"summary": "ok"})])
    run(planner, AimlessHand())
    first = planner.got[0]["json"]
    assert "ask_about_user" not in [t["function"]["name"] for t in first["tools"]]
    assert "ask_about_user" not in first["messages"][0]["content"]


def test_payment_details_from_the_assistant_are_withheld(fast):
    planner = FakePlanner([("ask_about_user", {"question": "Meine IBAN?"}),
                           ("finish", {"summary": "ok"})])
    run(planner, AimlessHand(), ask=lambda q: "DE89 3704 0044 0532 0130 00")
    told = json.dumps(planner.got[1]["json"]["messages"][1]["content"])
    assert "withheld" in told and "3704" not in told


def test_an_answer_of_the_assistant_may_be_typed(fast):
    typed = []
    planner = FakePlanner([("ask_about_user", {"question": "Meine Kundennummer?"}),
                           ("type_text", {"text": "4111111111111111"}),
                           ("finish", {"summary": "ok"})])
    run(planner, AimlessHand(), typed=typed, ask=lambda q: "4111111111111111")
    assert typed == []                     # a card number stays out even from the assistant
    planner = FakePlanner([("ask_about_user", {"question": "Meine Telefonnummer?"}),
                           ("type_text", {"text": "0511 987654"}),
                           ("finish", {"summary": "ok"})])
    run(planner, AimlessHand(), typed=typed, ask=lambda q: "0511 987654")
    assert typed == ["0511 987654"]


def test_text_into_a_named_field_clicks_the_field_first(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("type_text", {"text": "30159", "into": "PLZ"}),
                           ("_text", {"text": '{"bbox_2d": [100, 300, 300, 340]}'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])
    hand, typed = AimlessHand(), []
    run(planner, hand, typed=typed)
    assert typed == ["30159"]
    clicks = [i for i, (op, _) in enumerate(hand.got) if op == "click_share"]
    grabs = [i for i, (op, _) in enumerate(hand.got) if op == "grab"]
    assert len(clicks) == 1 and clicks[0] < grabs[0]
    assert 'the input field \\"PLZ\\"' in json.dumps(planner.got[1]["json"])
    told = json.dumps(planner.got[3]["json"]["messages"][1]["content"])
    assert "type_text: '30159' into 'PLZ'; the screen changed" in told


def test_text_into_a_field_not_seen_is_not_typed(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("type_text", {"text": "30159", "into": "PLZ"}),
                           ("_text", {"text": "nothing"}),
                           ("finish", {"summary": "ok"})])
    hand, typed = AimlessHand(), []
    run(planner, hand, typed=typed)
    assert typed == [] and hand.ops("click_share") == []
    assert "that field was not seen" in json.dumps(planner.got[2]["json"]["messages"][1]["content"])


def test_after_a_deletion_worked_a_finish_is_not_sent_back(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": 'Click the "Endgültig löschen" button'}),
                           ("_text", {"text": '{"bbox_2d": [100, 100, 200, 200]}'}),
                           ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "gelöscht"})])
    out = run(planner, AimlessHand())
    assert out.status == "done" and len(planner.got) == 4          # no second look that could send it back


def test_a_drag_from_one_column_to_another_finds_both_ends(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": 'Drag the card "Fix login" from the TO DO column to the IN PROGRESS column.'}),
                           ("_text", {"text": '{"bbox_2d": [100, 100, 200, 200]}'}), ("_text", {"text": '{"on": true}'}),
                           ("_text", {"text": '{"bbox_2d": [500, 100, 600, 200]}'}), ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    run(planner, hand)
    asked = [json.dumps(g["json"]) for g in planner.got[1:5]]
    assert 'Locate the card \\"Fix login\\".' in asked[0] and "Locate the IN PROGRESS column." in asked[2]
    assert len(hand.ops("drag")) == 1


def test_after_a_scroll_a_target_not_found_before_is_looked_for_again(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    nothing = ("_text", {"text": "none"})
    planner = FakePlanner([("point", {"instruction": "Click the Earl Grey button"}), nothing,
                           ("point", {"instruction": "Click the Earl Grey button"}), nothing,
                           ("point", {"instruction": "Scroll down the page"}),
                           ("point", {"instruction": "Click the Earl Grey button"}),
                           ("_text", {"text": '{"bbox_2d": [100, 100, 200, 200]}'}), ("_text", {"text": '{"on": true}'}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    run(planner, hand)
    assert len(hand.ops("click_share")) == 1


def test_scrolling_a_named_list_turns_the_wheel_over_that_list(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "Scroll down the birth year list to reveal 1987."}),
                           ("_text", {"text": '{"bbox_2d": [600, 400, 800, 600]}'}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    run(planner, hand)
    assert "Locate the birth year list." in json.dumps(planner.got[1]["json"])
    wheel, = hand.ops("wheel")
    assert (wheel["fx"], wheel["fy"]) == (0.7, 0.5)


def test_keys_that_close_the_window_are_never_pressed(fast):
    planner = FakePlanner([("press_keys", {"keys": ["Alt", "F4"]}),
                           ("press_keys", {"keys": ["control", "w"]}),
                           ("press_keys", {"keys": ["ctrl", "shift", "w"]}),
                           ("press_keys", {"keys": ["escape"]}),
                           ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    assert [a["keys"] for a in hand.ops("keys")] == [["escape"]]
    assert "closes the tab or the window" in json.dumps(planner.got[1]["json"]["messages"][1]["content"])


def test_drag_points_in_thousandths_are_taken_as_shares(fast):
    planner = FakePlanner([("drag", {"points": [[294, 315], [480, 315]]}), ("finish", {"summary": "ok"})])
    hand = FakeHand()
    run(planner, hand)
    (drag,) = hand.ops("drag")
    assert drag["points"] == [[0.294, 0.315], [0.48, 0.315]]


# --- the second look, taken for a target, and the same click twice --------------------

def test_the_second_looks_own_words_are_no_target_but_the_end(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    planner = FakePlanner([("point", {"instruction": "the goal shows as reached, finish now"}),
                           ("finish", {"summary": "ok"})])
    hand = AimlessHand()
    out = run(planner, hand)
    assert out.status == "done" and hand.ops("click_share") == [] and hand.ops("point") == []


def test_the_same_click_again_says_that_a_switch_is_back(fast, monkeypatch):
    monkeypatch.setattr(doer, "GROUND_CLICKS", True)
    turn = [("point", {"instruction": "Click the Stumm button"}), ("_text", {"text": '{"bbox_2d": [10, 10, 20, 20]}'}),
            ("_text", {"text": '{"on": true}'})]
    planner = FakePlanner(turn + turn + [("finish", {"summary": "ok"})])
    out = run(planner, AimlessHand())
    assert "back as it was" not in out.steps[0] and out.steps[1].endswith("is now back as it was")


def test_only_a_sentence_about_the_goal_counts_as_the_end():
    assert all(doer.SAID_REACHED.match(x) for x in ("the goal shows as reached, finish now", "Goal reached", "finish now"))
    assert not any(doer.SAID_REACHED.match(x) for x in ("Click Finish", "the Goal button", "finish the form", "Click the goal reached badge"))
