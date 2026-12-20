"""Spot's Trails on the circle: one piece of its arc per Trail the account
may post in, kept on this computer and fetched anew in the background;
letting go on a piece opens the Spot window on that Trail."""
import json
import math
import os
import threading
import time

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtGui import QColor, QFont  # noqa: E402

import core  # noqa: E402
import gui  # noqa: E402
import i18n  # noqa: E402
import pie  # noqa: E402
import spot_window  # noqa: E402
import theme  # noqa: E402
import trail_client  # noqa: E402
from test_gui import app, wait_for, window  # noqa: E402,F401  (fixtures)
from test_trail import (FakeClient, FakeResponse, FakeSession, SPOT_CFG, _spot, _spot_take,  # noqa: E402,F401
                        spot_env)

SIGNED = {"trail_url": "http://trail.test", "trail_token": "tok"}
NAMES = ["Lesekreis", "Rezepte", "KI-Werkzeuge", "Lesekreis Informatik 3. Semester", "Gartenfreunde",
         "Elternbeirat 4b", "Laufgruppe", "Fotografie", "Buchclub", "Musikschule", "Wohnungssuche", "Kochkurs",
         "Nachbarschaft", "Datenschutz-Recht", "Brettspiele", "Fahrradwerkstatt", "Podcasts", "Sprachen",
         "Urlaub", "Vereinsvorstand"] * 2


def _trails(k):
    """k Trails to post in: the personal one first, as GET /me lists them."""
    return ([{"slug": "meine", "name": "Meine Spots", "kind": "personal"}]
            + [{"slug": f"t{i}", "name": NAMES[i - 1], "kind": "normal"} for i in range(1, k)])


def _keep(k, cfg=SIGNED):
    trail_client.keep_trails(cfg, cfg["trail_token"], _trails(k))


def _at(deg, r):
    """A vector from the centre at deg clockwise from 12 o'clock."""
    return r * math.sin(math.radians(deg)), -r * math.cos(math.radians(deg))


def _piece_mid(n, seg, k, j):
    span = pie.arc_span(n, k)
    return seg * 360.0 / n - span / 2 + (j + 0.5) * span / k


R_ARC = (pie.ARC_IN + pie.ARC_OUT) / 2       # the middle of the first ring of arcs


# --- the Trails kept -------------------------------------------------------------------------------

def test_the_trails_are_kept_with_slug_name_and_kind_only():
    me = FakeClient().me()
    trail_client.keep_trails(SIGNED, "tok", trail_client.writable_trails(me))
    path = core.STATE_DIR / "trails.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {"trails": [
        {"slug": "meine", "name": "Meine Spots", "kind": "personal"},
        {"slug": "ki", "name": "KI und Alltag", "kind": "normal"}]}           # no roles, no topics
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    assert [t["slug"] for t in trail_client.kept_trails()] == ["meine", "ki"]
    assert not path.with_name("trails.json.tmp").exists()


def test_the_kept_trails_follow_the_state_folder(monkeypatch, tmp_path):
    """A second Brepper with its own folders sets core.STATE_DIR after the import."""
    monkeypatch.setattr(core, "STATE_DIR", tmp_path / "zweites")
    _keep(3)
    assert (tmp_path / "zweites" / "trails.json").exists() and len(trail_client.kept_trails()) == 3


def test_an_answer_for_a_sign_in_gone_since_is_not_kept():
    trail_client.keep_trails(dict(SIGNED, trail_token="neu"), "tok", _trails(3))
    trail_client.keep_trails(dict(SIGNED, trail_token=""), "tok", _trails(3))
    assert trail_client.kept_trails() == [] and not trail_client.trails_path().exists()


def test_a_file_that_cannot_be_read_keeps_nothing():
    trail_client.trails_path().parent.mkdir(parents=True, exist_ok=True)
    for text in ("kaputt", "[]", '{"trails": 3}', '{"trails": [{"name": "ohne slug"}, 7]}'):
        trail_client.trails_path().write_text(text, encoding="utf-8")
        assert trail_client.kept_trails() == []


def test_trail_answering_401_forgets_the_trails():
    _keep(3)
    session = FakeSession({"GET /me": FakeResponse(401, {"error": "unauthorized", "message": "Abgemeldet."})})
    with pytest.raises(trail_client.TrailError):
        trail_client.TrailClient("http://trail.test/", token="tok", session=session).me()
    assert trail_client.kept_trails() == []


def test_another_error_keeps_them():
    _keep(3)
    session = FakeSession({"GET /me": FakeResponse(503, {"error": "unavailable"})})
    with pytest.raises(trail_client.TrailError):
        trail_client.TrailClient("http://trail.test/", token="tok", session=session).me()
    assert len(trail_client.kept_trails()) == 3


# --- fetched in the background -------------------------------------------------------------------

def test_the_spot_window_keeps_the_trails_it_asks_for(spot_env, app):
    w = _spot()
    w.begin("https://example.org/a", "", live=False)
    assert [t["slug"] for t in trail_client.kept_trails()] == ["meine", "ki"]
    w.hide()


def test_they_are_fetched_without_waiting_for_the_server(app):
    """The press never waits: the answer comes on a thread, the next press shows it."""
    go = threading.Event()

    class Slow:
        def me(self):
            go.wait(5)
            return FakeClient().me()
    cfg = dict(SIGNED)
    trails = spot_window.TrailList(cfg, client_factory=Slow)
    start = time.monotonic()
    trails.refresh()
    assert time.monotonic() - start < 0.5 and trail_client.kept_trails() == []
    go.set()
    assert wait_for(lambda: trail_client.kept_trails(), app)
    assert [t["slug"] for t in trail_client.kept_trails()] == ["meine", "ki"]


def test_signed_in_at_the_start_they_are_fetched(spot_env, monkeypatch, app):
    monkeypatch.setitem(core.DEFAULT_CONFIG, "trail_token", "tok")
    monkeypatch.setattr(core, "load_config", lambda: dict(core.DEFAULT_CONFIG, provider="groq", api_key="gsk_x"))
    monkeypatch.setattr(core, "save_config", lambda c: None)
    monkeypatch.setattr(gui, "_make_listener", lambda *a, **kw: None)
    monkeypatch.setattr(gui.MainWindow, "_start_page_watch", lambda self: None)
    win = gui.MainWindow()
    assert ("me",) in spot_env["client"].calls
    assert [t["slug"] for t in trail_client.kept_trails()] == ["meine", "ki"]
    win.hide()


def test_signing_in_fetches_them_and_signing_out_forgets_them(spot_env, window, app):
    window._on_trail_ready({"trail_token": "tok", "trail_handle": "lena"})
    assert [t["slug"] for t in trail_client.kept_trails()] == ["meine", "ki"]
    window._on_trail_ready({"trail_token": "", "trail_handle": ""})
    assert trail_client.kept_trails() == [] and not trail_client.trails_path().exists()


def test_a_press_with_spot_fetches_them_again_only_now_and_then(spot_env, window, app, monkeypatch):
    calls = spot_env["client"].calls
    _spot_take(window, monkeypatch, gui.wm.WMInfo(app_name="brave", window_title="Seite"))
    _keep(2, window.cfg)

    def press():
        window.on_press()
        window.cancel_recording()
        window.on_release()
    press()
    assert ("me",) not in calls                                          # kept a moment ago
    old = time.time() - spot_window.TRAILS_EVERY_S - 1
    os.utime(trail_client.trails_path(), (old, old))
    press()
    assert calls.count(("me",)) == 1
    press()
    assert calls.count(("me",)) == 1                                     # fetched just now


def test_after_a_failed_fetch_the_next_waits_a_minute(spot_env, monkeypatch):
    def offline():
        raise trail_client.TrailError("weg", "network", 0)
    tries = []
    client = type("Offline", (), {"me": lambda self: tries.append(1) or offline()})()
    trails = spot_window.TrailList(dict(SIGNED), client_factory=lambda: client)
    trails.due()
    trails.due()
    assert len(tries) == 1
    later = time.monotonic() + spot_window.TRAILS_RETRY_S + 1
    monkeypatch.setattr(spot_window.time, "monotonic", lambda: later)
    trails.due()
    assert len(tries) == 2


def test_without_spot_on_the_circle_a_press_fetches_nothing(spot_env, window, app, monkeypatch):
    _spot_take(window, monkeypatch, gui.wm.WMInfo(app_name="brave", window_title="Seite"))
    window.cfg.update(pie_slots=["", "", "", ""])
    window.on_press()
    window.cancel_recording()
    window.on_release()
    assert ("me",) not in spot_env["client"].calls


# --- how wide the arc is, and what the pointer picks -----------------------------------------------

@pytest.mark.parametrize("n", [4, 6, 8])
@pytest.mark.parametrize("k, span", [(2, 90), (3, 90), (4, 90), (5, 112.5), (10, 225), (15, 337.5), (16, 360)])
def test_the_arc_grows_with_its_pieces_up_to_the_whole_circle(n, k, span):
    assert pie.arc_span(n, k) == span          # up to four ("Ask your bot") as ever: a quarter


@pytest.mark.parametrize("n", [4, 6, 8])
@pytest.mark.parametrize("k", [2, 5, 10, 15, 16])
def test_the_pointer_picks_each_piece_where_it_is_drawn(app, n, k):
    """The tracker and the picture agree: the piece the pointer is over is
    the one that lights up, on every place count, Spot on the left."""
    seg = n * 3 // 4
    modes = [{"name": ""}] * n
    modes[seg] = {"id": pie.SPOT_ID, "name": "Spot", "children": [{"id": f"p{j}", "name": ""} for j in range(k)]}
    o = pie.PieOverlay()
    o.show_at(modes, QPoint(960, 540))
    signal = QColor(theme.SIGNAL).name()
    for j in sorted({0, k // 2, k - 1}):
        t = pie.GestureTracker(lambda s: None)
        t.start(n, origin=(0, 0), subs={seg: k})
        t.abs_move(*_at(seg * 360.0 / n, 100))                             # onto Spot
        deg = _piece_mid(n, seg, k, j)
        t.abs_move(*_at(deg, R_ARC))
        assert (t.segment, t.path) == (seg, [j])
        o.set_state(seg, _at(deg, R_ARC), [j])
        img = o.grab().toImage()
        c = QPoint(o.width() // 2, o.height() // 2)

        def colour(d):
            x, y = _at(d, pie.ARC_IN + 10)                               # clear of the pointer's dot
            return img.pixelColor(round(c.x() + x), round(c.y() + y)).name()
        assert colour(deg) == signal
        assert colour(_piece_mid(n, seg, k, (j + 1) % k)) != signal or k == 1
    o.hide()


@pytest.mark.parametrize("n", [4, 6, 8])
def test_on_the_whole_circle_the_pointer_stays_on_spots_pieces(n):
    """Out past the rim it never falls to another place; back inside the
    circle it does."""
    seg, k = n * 3 // 4, 16
    t = pie.GestureTracker(lambda s: None)
    t.start(n, origin=(0, 0), subs={seg: k})
    t.abs_move(*_at(seg * 360.0 / n, 100))
    for deg in range(0, 360, 15):
        t.abs_move(*_at(deg, R_ARC))
        assert t.segment == seg and t.path == [pie.sub_for(*_at(deg, R_ARC), n, seg, k, 360.0)]
    t.abs_move(*_at(90, 100))                                             # back inside: the place there
    assert t.segment == segment_at(90, n) and t.path == []


def segment_at(deg, n):
    return pie.segment_for(*_at(deg, 100), n)


def test_past_the_end_of_a_shorter_arc_the_place_there_counts():
    n, seg, k = 4, 3, 5                                                     # 213.75 .. 326.25 degrees
    t = pie.GestureTracker(lambda s: None)
    t.start(n, origin=(0, 0), subs={seg: k})
    t.abs_move(*_at(270, 100))
    t.abs_move(*_at(215, R_ARC))
    assert (t.segment, t.path) == (seg, [0])
    t.abs_move(*_at(205, R_ARC))
    assert (t.segment, t.path) == (2, [])


def test_ask_your_bot_keeps_its_arcs():
    """Four places of Claude on a quarter, centred on the place, as ever."""
    n, seg = 4, 3
    t = pie.GestureTracker(lambda s: None)
    t.start(n, origin=(0, 0), subs={seg: pie.claude_arcs()})
    t.abs_move(*_at(270, 100))
    for deg, piece in ((226, 0), (247, 0), (248, 1), (269, 1), (271, 2), (314, 3)):
        t.abs_move(*_at(deg, R_ARC))
        assert t.path == [piece], deg
    t.abs_move(*_at(224, R_ARC))
    assert (t.segment, t.path) == (2, [])                                 # past its quarter


@pytest.mark.parametrize("k, corner", [(5, True), (10, False), (16, False)])
def test_the_corner_of_the_last_dictation_steps_back_while_the_arc_covers_it(app, k, corner):
    modes = [{"name": "A"}, {"name": "B"}, {"name": "C"},
             {"id": pie.SPOT_ID, "name": "Spot", "children": [{"id": f"p{j}", "name": ""} for j in range(k)]}]
    o = pie.PieOverlay()
    centre = o.show_at(modes, QPoint(960, 540), redo=True)
    o.set_state(3, (-100, 0))
    assert o.on_redo(pie.redo_spot(centre)) == corner
    o.set_state(None, (0, 0))
    assert o.on_redo(pie.redo_spot(centre))                               # with no place chosen it is there
    o.hide()


# --- the names in the pieces -----------------------------------------------------------------------

def _arc_font():
    """The font of the names on the arcs, as PieOverlay paints them."""
    font = QFont(theme.heading_family() or QFont().family())
    font.setPixelSize(theme.TYPE["body"])
    font.setWeight(QFont.Weight.Bold)
    return font.toString()


@pytest.mark.parametrize("lang", ["en", "de"])
def test_the_names_on_the_arcs_of_ask_your_bot_stay_as_they_were(app, lang, monkeypatch):
    """Every piece of every agent's arcs, on every place: one line, full size."""
    monkeypatch.setattr(i18n, "_lang", lang)
    rings = [[pie.tr("Local"), pie.tr("Server"), "Claude", "Pi"], [c["name"] for c in pie.claude_arcs()],
             [c["name"] for c in pie.claude_arcs()[0]["children"]], [c["name"] for c in pie.bot_arcs()],
             [c["name"] for c in pie.pi_arcs()]]
    for n in (4, 6, 8):
        for seg in range(n):
            for names in rings:
                for k in (2, 3, 4):
                    span = pie.arc_span(n, k)
                    for level in range(pie.MAX_LEVELS):
                        for j, name in enumerate(names[:k]):
                            a0 = round((seg * 360.0 / n - span / 2 + j * span / k) % 360, 3)
                            got = pie.piece_label(_arc_font(), name, *pie.arc_ring(level), a0, span / k)
                            assert got[:2] == (theme.TYPE["body"], [name]), (n, seg, level, name)


def test_a_long_name_stays_inside_its_piece(app, monkeypatch):
    """On sixteen pieces around the circle: broken into lines, smaller, cut
    with … only where nothing else fits; never over the seam to the next."""
    monkeypatch.setattr(i18n, "_lang", "de")
    font = _arc_font()
    n, seg, k = 4, 3, 16
    span = pie.arc_span(n, k)
    for j in range(k):
        a0 = round((seg * 90 - span / 2 + j * span / k) % 360, 3)
        for name in ("Lesekreis Informatik 3. Semester", "KI-Werkzeuge", "Rezepte", "Meine Spots", "Weitere\u00a0…"):
            size, lines, line_h, widest = pie.piece_label(font, name, pie.ARC_IN, pie.ARC_OUT, a0, span / k)
            assert 10 <= size <= theme.TYPE["body"] and 1 <= len(lines) <= 3
            assert widest <= pie.piece_room(pie.ARC_IN, pie.ARC_OUT, a0, span / k, len(lines) * line_h)
            if name in ("Rezepte", "Meine Spots", "KI-Werkzeuge"):
                assert "".join(lines).replace(" ", "").replace("-", "") == name.replace(" ", "").replace("-", "")
            assert "…" not in lines[:-1] and lines != ["Weitere", "…"]


def test_names_break_after_a_hyphen(app):
    size, lines, _, _ = pie.piece_label(_arc_font(), "KI-Werkzeuge", pie.ARC_IN, pie.ARC_OUT, 247.5, 22.5)
    assert lines == ["KI-", "Werkzeuge"]


# --- Spot's arc ------------------------------------------------------------------------------------

@pytest.mark.parametrize("items, pieces", [("", ""), ("a", "a"), ("ab", "ba"), ("abc", "cab"), ("abcd", "dbac"),
                                           ("abcde", "ecabd"), ("abcdef", "fdbace")])
def test_the_first_lies_in_the_middle_the_next_beside_it_by_turns(items, pieces):
    """Clockwise from the arc's start: odd, the first in the middle piece and
    the second clockwise of it; even, the first just clockwise of the middle
    and the second just counter-clockwise."""
    assert "".join(pie.centre_out(list(items))) == pieces


def test_on_sixteen_pieces_the_last_lies_at_the_start_of_the_arc():
    assert pie.centre_out(list(range(16))) == [15, 13, 11, 9, 7, 5, 3, 1, 0, 2, 4, 6, 8, 10, 12, 14]


def test_spots_arc_offers_the_trails_my_spots_in_the_middle():
    trails = _trails(4)
    trail_client.keep_trails(SIGNED, "tok", trails[1:3] + trails[:1] + trails[3:])   # the personal one third
    spot = pie.spot_entry(SIGNED)
    assert [c["name"] for c in spot["children"]] == ["KI-Werkzeuge", "Lesekreis", "My Spots", "Rezepte"]
    assert [c["id"] for c in spot["children"]] == ["trail:t3", "trail:t1", "trail:meine", "trail:t2"]
    assert spot["name"] == "Spot" and pie.is_spot(spot)
    # On the circle, and in a tile, the same.
    cfg = dict(SIGNED, pie_slots=[pie.SPOT_ID, "tile:T", "", ""],
               pie_tiles=[{"name": "T", "count": 4, "slots": [pie.SPOT_ID, "", "", ""]}])
    ring = pie.ring(cfg)
    assert ring[0]["children"] == spot["children"] and ring[1]["places"][0]["children"] == spot["children"]


def test_my_spots_in_german(monkeypatch):
    monkeypatch.setattr(i18n, "_lang", "de")
    _keep(2)
    assert [c["name"] for c in pie.spot_entry(SIGNED)["children"]] == ["Lesekreis", "Meine Spots"]


@pytest.mark.parametrize("k", [0, 1])
def test_with_no_trail_or_one_spot_has_no_arc(k):
    if k:
        _keep(k)
    assert pie.spot_entry(SIGNED) == {"id": pie.SPOT_ID, "name": "Spot", "instructions": ""}


def test_signed_out_spot_has_no_arc_whatever_is_kept():
    _keep(5)
    assert "children" not in pie.spot_entry({"trail_token": ""})


@pytest.mark.parametrize("k, pieces, more", [(15, 15, False), (16, 16, False), (17, 16, True), (40, 16, True)])
def test_more_trails_than_fit_around_the_circle_end_in_more(k, pieces, more, monkeypatch):
    monkeypatch.setattr(i18n, "_lang", "de")
    _keep(k)
    children = pie.spot_entry(SIGNED)["children"]
    assert len(children) == pieces and pie.arc_span(4, len(children)) <= 360
    assert (children[0] == {"id": pie.MORE_TRAILS, "name": "Weitere\u00a0…"}) == more   # at the start, farthest
    if more:
        assert children[-1]["id"] == "trail:t14"                       # the first fifteen, the last at the end
    assert children[pieces // 2]["id"] == "trail:meine"


@pytest.mark.parametrize("k, ends", [(16, ("trail:t15", "trail:t14")), (17, (pie.MORE_TRAILS, "trail:t14"))])
def test_sixteen_trails_fill_the_circle_and_seventeen_end_in_more(k, ends):
    _keep(k)
    children = pie.spot_entry(SIGNED)["children"]
    assert [c["id"] for c in children[7:10]] == ["trail:t1", "trail:meine", "trail:t2"]
    assert (children[0]["id"], children[-1]["id"]) == ends


@pytest.mark.parametrize("n", [4, 6, 8])
@pytest.mark.parametrize("k", range(2, 17))
def test_straight_out_through_spot_lies_my_spots(n, k):
    """The piece of "My Spots" holds the direction of the middle of Spot's
    place (odd) or starts at it, clockwise (even); the pointer pushed
    straight out lands on it, on every place."""
    _keep(k)
    children = pie.spot_entry(SIGNED)["children"]
    j = [c["id"] for c in children].index("trail:meine")
    span = pie.arc_span(n, k)
    for seg in range(n):
        mid = seg * 360.0 / n
        a0, a1 = mid - span / 2 + j * span / k, mid - span / 2 + (j + 1) * span / k
        if k % 2:
            assert a0 < mid < a1
        else:
            assert a0 == pytest.approx(mid) and children[j - 1]["id"] == "trail:t1"   # the second just before
        t = pie.GestureTracker(lambda s: None)
        t.start(n, origin=(0, 0), subs={seg: k})
        t.abs_move(*_at(mid, 100))                                         # onto Spot
        t.abs_move(*_at(mid + (0 if k % 2 else 0.5), R_ARC))
        assert (t.segment, t.path) == (seg, [j])
        if k % 2 == 0:
            t.abs_move(*_at(mid - 0.5, R_ARC))
            assert t.path == [j - 1]


def test_with_spot_on_the_left_my_spots_lies_above_the_second_below():
    _keep(2)
    children = pie.spot_entry(SIGNED)["children"]
    ups = {c["id"]: _at(_piece_mid(4, 3, 2, j), R_ARC)[1] < 0 for j, c in enumerate(children)}
    assert ups == {"trail:meine": True, "trail:t1": False}


def test_the_piece_chosen_says_the_trail():
    assert pie.trail_of({"id": pie.SPOT_ID, "choice": "trail:rezepte"}) == "rezepte"
    assert pie.trail_of({"id": pie.SPOT_ID, "choice": pie.MORE_TRAILS}) == pie.MORE_TRAILS
    assert pie.trail_of({"id": pie.SPOT_ID}) == "" and pie.trail_of(None) == ""


def test_the_circle_editor_shows_spot_as_before(app):
    _keep(5)
    cfg = dict(SIGNED, pie_slots=["", pie.SPOT_ID, "", ""])
    ed = pie.RingEditor(dict(cfg))
    ed.resize(1000, 700)
    ed.grab()
    assert [e["name"] for _, e in ed.chips if e["id"] == pie.SPOT_ID] == ["Spot"]
    assert pie.circle_places(cfg, pie.slot_ids(cfg))[1]["name"] == "Spot"


# --- letting go, and the window open while the hotkey is held -------------------------------------

def _out_on(window, where, j, k):
    """The pointer onto Spot (at 12 o'clock), then out on piece j of its arc."""
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)
    window._pie_tick()
    x, y = _at(_piece_mid(4, 0, k, j), R_ARC)
    where["pos"] = QPoint(round(c.x() + x), round(c.y() + y))
    window._pie_tick()


def _inside(window, where):
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x(), c.y() - 110)
    window._pie_tick()


def _reopen(window, where):
    where["pos"] = window._pill.geometry().center()
    window._pie_tick()
    window._pill_hover_since -= 1
    window._pie_tick()
    assert window._pie_open and window._pie_reopened


def _setup(window, monkeypatch, spot_env):
    where = _spot_take(window, monkeypatch, gui.wm.WMInfo(app_name="firefox", window_title="Ein Artikel",
                                                         url="https://example.org/artikel"))
    trail_client.keep_trails(window.cfg, "tok", trail_client.writable_trails(spot_env["client"].me()))
    spot_env["client"].calls.clear()
    return where


def _release(window, app):
    window.press_time -= 2
    window.on_release()
    spot = window._spot
    assert spot is not None and spot.isVisible()
    assert wait_for(lambda: not spot.live, app)
    return spot


def test_letting_go_on_a_piece_opens_the_window_on_that_trail_and_remembers_it(spot_env, window, app,
                                                                                monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    window.on_press()
    _out_on(window, where, 1, 2)                                          # "My Spots", clockwise of the middle
    assert window._pie.path == [1]
    spot = _release(window, app)
    assert spot.slug == "meine" and spot.trail_btn.text().startswith("My Spots")
    assert window.cfg["trail_last"] == "meine"                            # the one used last from now on
    assert not spot.topic_btn.isVisible() or spot.topic_id is None
    spot.hide()


def test_letting_go_on_spot_inside_the_circle_keeps_the_trail_used_last(spot_env, window, app, monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    window.on_press()
    _inside(window, where)
    spot = _release(window, app)
    assert spot.slug == "ki" and window.cfg["trail_last"] == "ki"
    spot.hide()


def test_a_click_on_a_piece_opens_the_window_on_its_trail_at_once(spot_env, window, app, monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    window.on_press()
    _out_on(window, where, 1, 2)
    window.on_click()
    spot = window._spot
    assert spot.live and window._pill.isVisible()
    assert spot.slug == "meine" and window.cfg["trail_last"] == "meine"
    spot = _release(window, app)                                          # folded: the piece clicked counts
    assert spot.slug == "meine"
    spot.hide()


def test_a_piece_clicked_with_the_window_open_already_is_kept(spot_env, window, app, monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    window.on_press()
    _inside(window, where)
    window.on_click()                                                     # Spot itself: the window, on "ki"
    spot = window._spot
    assert spot.live and spot.slug == "ki"
    _reopen(window, where)
    _out_on(window, where, 1, 2)
    window.on_click()                                                     # then "My Spots"
    assert spot.slug == "meine" and window.cfg["trail_last"] == "meine"
    where["pos"] = QPoint(50, 50)                                         # off to another window
    window._pie_tick()
    assert _release(window, app).slug == "meine"
    spot.hide()


def test_the_open_window_shows_the_trail_the_pointer_is_on(spot_env, window, app, monkeypatch):
    """With the window open (Spot clicked), the circle opened again from the
    pill: a piece shows its Trail, nothing remembered; back inside the
    circle, or folded, the Trail clicked before is back. Let go on a piece:
    that one."""
    where = _setup(window, monkeypatch, spot_env)
    window.on_press()
    _inside(window, where)
    window.on_click()
    spot = window._spot
    _reopen(window, where)
    _out_on(window, where, 1, 2)
    assert spot.slug == "meine" and window.cfg["trail_last"] == "ki"      # shown, not chosen
    _inside(window, where)
    assert spot.slug == "ki"                                              # back inside: the one used last
    _out_on(window, where, 1, 2)
    assert spot.slug == "meine"
    c = QPoint(window._pie.centre)
    where["pos"] = QPoint(c.x() - 30, c.y() - 400)                        # far out: the circle folds
    window._pie_tick()
    assert not window._pie_open and spot.slug == "ki"
    _reopen(window, where)
    _out_on(window, where, 1, 2)
    spot = _release(window, app)
    assert spot.slug == "meine" and window.cfg["trail_last"] == "meine"
    spot.hide()


def test_while_the_pointer_runs_over_the_pieces_no_topic_is_asked_for(spot_env, window, app, monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    window.on_press()
    _inside(window, where)
    window.on_click()
    window._on_live_text("Ein Gedanke")
    _reopen(window, where)
    for j in (0, 1, 0, 1):
        _out_on(window, where, j, 2)
    assert not [c for c in spot_env["client"].calls if c[0] == "suggest"]
    window._spot.cancel_take()


def test_letting_go_on_more_opens_the_window_with_its_trails(spot_env, window, app, monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    trail_client.keep_trails(window.cfg, "tok", _trails(20))
    window.on_press()
    _out_on(window, where, 0, 16)                                         # "More …", at the start of the arc
    spot = _release(window, app)
    assert spot.slug == "ki"                                              # the one used last, its menu open
    assert wait_for(lambda: spot.trail_menu.isVisible(), app)
    spot.trail_menu.hide()
    spot.hide()


def test_with_one_trail_spot_takes_the_pointer_out_past_the_rim_as_ever(spot_env, window, app, monkeypatch):
    where = _setup(window, monkeypatch, spot_env)
    trail_client.keep_trails(window.cfg, "tok", _trails(1))
    window.on_press()
    _out_on(window, where, 0, 1)
    assert window.tracker.segment == 0 and window.tracker.path == []
    spot = _release(window, app)
    assert spot.slug == "ki"
    spot.hide()
