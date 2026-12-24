"""screen_hand.py with a fake desk, and win_hand.Win32's keys, on Linux (Qt offscreen)."""
import base64
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtGui import QColor, QImage  # noqa: E402

import doer  # noqa: E402
import screen_hand  # noqa: E402
import win_hand  # noqa: E402


class FakeWin:
    def __init__(self):
        self.events = []
        self.at = (500, 400)
        self.colour = QColor(255, 255, 255)
        self.clip = "before"

    def foreground(self):
        return 77

    in_front = True

    def activate(self, hwnd):
        self.events.append(("activate", hwnd))
        return self.in_front

    def scale(self, hwnd):
        return 1.5

    def clipboard_lock(self):
        import threading
        return threading.Lock()

    def window_rect(self, hwnd):
        return (100, 50, 800, 600) if hwnd == 77 else None

    def monitor_at(self, x, y):
        return (0, 0, 1920, 1080)

    def grab(self, x, y, w, h):
        image = QImage(w, h, QImage.Format.Format_RGB32)
        image.fill(self.colour)
        return image

    def cursor(self):
        return self.at

    def move(self, x, y):
        self.at = (x, y)
        self.events.append(("move", x, y))

    def button(self, which, down):
        self.events.append(("button", which, down))

    def wheel(self, notches):
        self.events.append(("wheel", notches))

    def press(self, keys, hwnd=0):
        if "nonsense" in keys:
            raise ValueError("unknown key 'nonsense'")
        self.events.append(("press", tuple(keys), hwnd))
        if keys == ["ctrl", "c"]:
            self.clip = "the page's text"

    def clipboard_text(self):
        return self.clip

    def clipboard_snapshot(self):
        return [(13, self.clip)]

    def clipboard_restore(self, items):
        self.clip = items[0][1]


@pytest.fixture
def hand(monkeypatch):
    screen_hand._LEFT_AT[0] = None
    monkeypatch.setattr(screen_hand, "USER_REST_S", 0.05)
    monkeypatch.setattr(screen_hand, "paused", lambda: False)
    monkeypatch.setattr(screen_hand.time, "sleep", lambda s: None)
    h = screen_hand.ScreenHand(FakeWin())
    h.call("open", window=77)
    return h


def test_it_sees_the_window_and_clicks_at_a_share_of_it(hand):
    assert hand.area == (100, 50, 800, 600)
    frame = hand.call("frame", max_w=400)["jpeg"]
    assert QImage.fromData(base64.b64decode(frame), "JPEG").width() == 400
    assert hand.call("click_share", fx=0.5, fy=0.5)["how"] == "clicked"
    assert ("move", 100 + round(0.5 * 799), 50 + round(0.5 * 599)) in hand.desk.events
    assert [e for e in hand.desk.events if e[0] == "button"] == [("button", 1, True), ("button", 1, False)]


def test_right_and_double_clicks(hand):
    hand.call("click_share", fx=0.1, fy=0.1, button=3)
    hand.call("click_share", fx=0.1, fy=0.1, double=True)
    buttons = [e[1:] for e in hand.desk.events if e[0] == "button"]
    assert buttons == [(3, True), (3, False), (1, True), (1, False), (1, True), (1, False)]


def test_no_window_means_the_monitor(monkeypatch):
    screen_hand._LEFT_AT[0] = None
    h = screen_hand.ScreenHand(FakeWin())
    out = h.call("open", window=5)
    assert out["window"] is False and out["area"] == [0, 0, 1920, 1080]


def test_wheel_turns_notch_by_notch(hand):
    hand.call("wheel", fx=0.5, fy=0.55, ticks=-3)
    assert [e for e in hand.desk.events if e[0] == "wheel"] == [("wheel", -1)] * 3


def test_drag_holds_the_button_along_the_way(hand):
    out = hand.call("drag", points=[[0.1, 0.1], [0.9, 0.9]], drop=True)
    assert out["how"] == "dragged"
    kinds = [e[0] for e in hand.desk.events]
    assert kinds.index("button") < len(kinds) - 1 and kinds[-1] == "button"
    assert sum(1 for k in kinds if k == "move") > 5


def test_keys_go_to_the_desk_for_the_task_window(hand):
    hand.call("keys", keys=["ctrl", "L"])
    assert ("activate", 77) in hand.desk.events and ("press", ("ctrl", "L"), 77) in hand.desk.events


class KeyWin:
    """win_hand.Win32 with only what press needs; '@' is AltGr+Q (German)."""
    user32 = type("U", (), {"VkKeyScanExW": staticmethod(lambda ch, layout: 0x0651 if ch == "@" else -1)})()

    def __init__(self):
        self.keys = []

    def layout(self, hwnd=0):
        return "de-DE"

    def key(self, vk, down, layout=None):
        self.keys.append((vk, down))


def test_a_window_that_was_closed_is_not_in_front():
    w = type("W", (), {"user32": type("U", (), {"IsWindow": staticmethod(lambda h: 0)})()})()
    assert win_hand.Win32.activate(w, 77) is False      # else its keys would go to the window that is in front now
    assert win_hand.Win32.activate(w, 0) is True


def test_windows_keys_as_on_x11():
    w = KeyWin()
    w.vk_of = win_hand.Win32.vk_of.__get__(w)
    win_hand.Win32.press(w, ["ctrl", "L"])
    assert w.keys == [(0x11, True), (ord("L"), True), (ord("L"), False), (0x11, False)]   # no shift
    w.keys.clear()
    win_hand.Win32.press(w, ["@"])
    assert w.keys[:2] == [(0x12, True), (0x11, True)] and (ord("Q"), True) in w.keys
    with pytest.raises(ValueError):
        win_hand.Win32.press(w, ["nonsense"])


def test_page_text_puts_the_clipboard_back(hand):
    assert hand.call("page_text")["text"] == "the page's text"
    assert hand.desk.clip == "before"


def test_settle_sees_a_change(hand):
    hand.call("frame")
    hand.desk.colour = QColor(0, 0, 0)
    assert hand.call("settle", least_s=0, most_s=1)["changed"] is True
    hand.call("frame")
    assert hand.call("settle", least_s=0, most_s=1)["changed"] is False


def test_ring_marks_the_place(hand):
    jpeg = hand.call("frame")["jpeg"]
    marked = QImage.fromData(base64.b64decode(hand.call("ring", jpeg=jpeg, fx=0.5, fy=0.5)["jpeg"]), "JPEG")
    r = max(16, marked.width() // 80)
    c = marked.pixelColor(marked.width() // 2 + r, marked.height() // 2)
    assert c.red() > 150 and c.green() < 120


def test_the_user_at_the_mouse_is_waited_for(hand, monkeypatch):
    hand.call("click_share", fx=0.5, fy=0.5)
    hand.desk.at = (10, 10)                         # the user moved it away
    monkeypatch.setattr(screen_hand, "HOLD_WAIT_S", 0.3)
    clock = iter(range(1000))
    monkeypatch.setattr(screen_hand.time, "monotonic", lambda: next(clock) * 0.01)
    assert hand.call("click_share", fx=0.2, fy=0.2)["how"] == "clicked"


def test_win32_errors_are_a_failed_step(hand):
    def broken(*a):
        raise OSError("SendInput was blocked")
    hand.desk.button = broken
    with pytest.raises(doer.BridgeError):
        hand.call("click_share", fx=0.5, fy=0.5)
    assert screen_hand._HAND.acquire(blocking=False)      # the hand is free again
    screen_hand._HAND.release()


def test_keys_while_the_hand_is_held_do_not_wait_for_it(hand):
    import time as real_time
    assert "busy" not in hand.call("grab")
    begun = real_time.perf_counter()
    assert hand.call("keys", keys=["ctrl", "a"]) == {}
    assert hand.call("page_text")["text"] == "the page's text"
    assert real_time.perf_counter() - begun < 1
    hand.call("let_go")
    assert screen_hand._HAND.acquire(blocking=False)
    screen_hand._HAND.release()


def test_an_unknown_key_is_a_failed_step(hand):
    with pytest.raises(doer.BridgeError):
        hand.call("keys", keys=["nonsense"])


def test_keys_never_go_to_another_program(hand):
    hand.desk.in_front = False
    assert "busy" in hand.call("keys", keys=["enter"])
    assert not [e for e in hand.desk.events if e[0] == "press"]
    assert "busy" in hand.call("grab")
    assert hand._held is None and screen_hand._HAND.acquire(blocking=False)
    screen_hand._HAND.release()


def test_the_window_scale_goes_to_the_page_tree(hand):
    assert hand.call("open", window=77)["dip"] == 1.5


def test_what_the_hand_cannot_do_is_said(hand):
    assert "not done" in hand.call("point", instruction="x")["how"]
    assert "not done" in hand.call("choose", number=1)["how"]


class LayoutWin:
    """Win32 with only what vk_of needs, a layout without Latin letters."""
    user32 = type("U", (), {"VkKeyScanExW": staticmethod(lambda ch, layout: -1)})()


def test_letters_and_digits_are_the_same_keys_on_every_layout():
    vk_of = win_hand.Win32.vk_of
    assert vk_of(LayoutWin(), "a", "ru-RU") == (ord("A"), set())
    assert vk_of(LayoutWin(), "1", "fr-FR") == (ord("1"), set())
    with pytest.raises(ValueError):
        vk_of(LayoutWin(), "@", "ru-RU")


def test_a_failed_key_while_filling_is_a_failed_step(monkeypatch):
    monkeypatch.setattr(doer, "SETTLE_S", 0)
    monkeypatch.setattr(doer, "CHECK_EACH_STEP", False)
    monkeypatch.setattr(doer, "CHECK_FINISH", False)
    monkeypatch.setattr(doer, "GROUND_CLICKS", False)
    monkeypatch.setattr(doer, "PLAN_FIRST", False)
    from tests.test_doer import AimlessHand, FakePlanner, run

    class Broken(AimlessHand):
        def call(self, op, wait=0, **args):
            if op == "keys":
                raise doer.BridgeError("keys: unknown key")
            return super().call(op, wait, **args)
    planner = FakePlanner([("type_text", {"text": "Hannover", "replace": True}),
                           ("finish", {"summary": "ok"})])
    hand = Broken()
    out = run(planner, hand, typed=[])
    assert out.status == "done" and hand.ops("let_go")


def test_its_window_comes_to_the_front_before_it_looks_or_clicks(hand):
    desk = hand.desk
    desk.events.clear()
    hand.call("frame")
    hand.call("click_share", fx=0.5, fy=0.5)
    assert [e for e in desk.events if e[0] == "activate"] == [("activate", 77), ("activate", 77)]
    assert desk.events.index(("activate", 77), 1) < [i for i, e in enumerate(desk.events) if e[0] == "move"][0]


def test_a_window_that_cannot_come_forward_is_still_seen_and_clicked(hand):
    hand.desk.in_front = False
    assert hand.call("frame")["jpeg"]
    assert hand.call("click_share", fx=0.5, fy=0.5)["how"] == "clicked"
