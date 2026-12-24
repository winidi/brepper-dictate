"""Pie menu: pick a mode for this dictation while the hotkey is held.

Hold the hotkey, move the mouse a little in a direction (or tap an arrow
key), release: the segment the pointer points into is the mode — "English",
"Email", whatever is configured. No movement means Standard: the
text as spoken, on one line. Only the direction counts, so the pointer may leave the circle.

The selection never depends on the picture. GestureTracker works from raw
pointer motion on every platform (absolute positions from pynput, relative
counts from evdev on Wayland). PieOverlay is the feedback where a window
can be drawn at the pointer without taking focus (Windows, X11); on GNOME
Wayland the shell's own OSD shows the current mode instead.

Where the circle is drawn, a click on one of its places picks that mode
for good and folds the circle into a small pill (PillOverlay): the pointer
is then free to switch windows, and the release takes the picked mode.
Resting the pointer on the pill opens the circle again.
"""
import functools
import math
import os
import re
import shutil
import subprocess
import sys
import threading

from PyQt6.QtCore import QEasingCurve, Qt, QPoint, QPointF, QRectF, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen,
                         QPolygonF)
from PyQt6.QtWidgets import QLabel, QLineEdit, QWidget

import bot
import core
from i18n import tr

DEAD_ZONE = 60   # pointer must move this far (px / mouse counts) before a segment counts
RING = 170       # radius of the drawn circle
LABEL_RADIUS = (DEAD_ZONE + RING) / 2   # labels sit between the centre and the rim
# A place can open arcs outside the circle (Kando's idea), one ring after
# the other: "Ask your bot" offers Local or Claude, then Claude's model,
# then how long to think. Past SUB_ZONE the direction picks a piece of the
# first arc, each ring further out one of the next. Every ring spans the
# whole place, so its pieces stay as wide as the first ring's.
SUB_ZONE = RING                  # pointer distance where the outer arcs take over
ARC_W, ARC_GAP = 64, 6           # width of one ring of arcs, and the gap before it
ARC_IN, ARC_OUT = RING + 8, RING + 8 + ARC_W    # the first ring
MAX_LEVELS = 3


def arc_ring(level):
    """Inner and outer radius of the ring of arcs at level (0 = first)."""
    inner = ARC_IN + level * (ARC_W + ARC_GAP)
    return inner, inner + ARC_W


PIECE_MIN = 22.5                 # degrees each piece of a first ring gets at least: four on a quarter
MAX_PIECES = int(360 // PIECE_MIN)   # pieces on a first ring around the whole circle


def arc_span(n, k) -> float:
    """Degrees the rings of arcs of one place of n span, for k pieces on
    its first ring, centred on the place. A place of six or eight is
    narrow; its arcs still get a quarter of the circle, so "Thorough" and
    "Sonnet" keep room. More pieces than four (Spot's Trails) take more,
    PIECE_MIN each, up to the whole circle."""
    return min(360.0, max(360.0 / n, 90.0, k * PIECE_MIN)) if n > 0 else 0.0


def label_width(n, r, wide, narrow) -> float:
    """Room for a place's name at radius r: what the place leaves between its
    neighbours, at most wide (top and bottom) or narrow (left and right)."""
    return min(wide if narrow is None else narrow, 2 * r * math.sin(math.pi / n) - 6) if n > 2 else wide


def chosen_pieces(entry, path) -> list:
    """The pieces a path picked on the rings of entry's arcs, first ring first."""
    out, nodes = [], list((entry or {}).get("children") or [])
    for i in path or []:
        if not 0 <= i < len(nodes):
            break
        out.append(nodes[i])
        nodes = list(nodes[i].get("children") or [])
    return out


def level_at(d):
    """The ring of arcs at pointer distance d, or None inside the circle."""
    if d < SUB_ZONE:
        return None
    return int((d - SUB_ZONE) // (ARC_W + ARC_GAP))


def pieces_along(tree, path):
    """The pieces of each ring a path through tree shows: the first ring,
    then the children of each chosen piece that has some."""
    rings, nodes = [], list(tree or [])
    for i in range(MAX_LEVELS):
        if not nodes:
            break
        rings.append(nodes)
        if i >= len(path) or path[i] >= len(nodes):
            break
        nodes = list(nodes[path[i]].get("children") or [])
    return rings

# Clockwise from 12 o'clock; each arrow key picks the segment nearest its direction.
DEFAULT_MODES = [
    {"name": "English",   "instructions": "Translate the text into natural English."},
    {"name": "Email",     "instructions": "Write the dictation as a complete email in the language of the dictation (a German dictation: \"Betreff:\", \"Hallo\"; an English one: \"Subject:\", \"Hi\"): a subject line that names what the dictation is about in a few words of its own, a greeting, the body. The body contains every fact, name, date and number from the dictation and nothing else. When the dictation says who to write to (\"schreib dem Peter, dass ich morgen komme\"), that person is the recipient: greet them by name and write the message itself to them (\"Hallo Peter, ich komme morgen.\"). Use a placeholder in square brackets, like [Name], for anything else an email needs that was not said; the subject is never a placeholder. The email ends with the last sentence of the body: closing and signature are added later. {signature}"},
    {"name": "Short message", "instructions": "Write only the message the speaker wants to send, in the language of the dictation, in as few words as possible. Keep every fact, name, date, number and reason. Use short correct sentences; cut greetings, politeness and everything that repeats. Words like \"schreib dem Peter\" or \"sag der Anna\" name the recipient and stay out of the message, which speaks directly to that person. Examples: \"also ich wollte sagen dass ich heute leider später komme so gegen halb zehn weil die bahn ausgefallen ist\" -> \"Komme heute gegen halb zehn, die Bahn ist ausgefallen.\" | \"schreib dem jonas dass ich krank bin und er die präsentation am freitag übernehmen soll\" -> \"Ich bin krank. Übernimm bitte am Freitag die Präsentation.\" | \"sag der lena bitte ob sie mir bis montag die rechnung schicken kann\" -> \"Kannst du mir bis Montag die Rechnung schicken?\""},
]

# Earlier wordings of the examples, as a list saved back then still holds them;
# today's wording takes their place (the first Email one let the model write
# "Betreff: [Betreff]").
RETIRED_INSTRUCTIONS = {
    "Write the dictation as a complete email, everything in the language of the dictation (in German: \"Betreff:\", \"Hallo\"): a subject line, a greeting, the body. The body contains every fact, name, date and number from the dictation and nothing else. When the dictation says who to write to (\"schreib dem Peter, dass ich morgen komme\"), that person is the recipient: greet them by name and write the message itself to them (\"Hallo Peter, ich komme morgen.\"). Use a placeholder in square brackets, like [Name], for anything an email needs that was not said. The email ends with the last sentence of the body: closing and signature are added later. {signature}":
        DEFAULT_MODES[1]["instructions"],
}


def current_instructions(text):
    """A mode's instructions in today's wording."""
    return RETIRED_INSTRUCTIONS.get(text, text)


def modes_for(cfg):
    """Configured modes, or the examples when nothing was ever saved."""
    m = cfg.get("polish_modes")
    if m is None:
        m = [{**x, "name": tr(x["name"])} for x in DEFAULT_MODES]
    return [{**x, "instructions": current_instructions(x.get("instructions", ""))}
            for x in m if (x.get("name") or "").strip()]


def draw_label(p, box, text):
    """A name in a place of the circle: on one line if it fits, else on two
    lines split at the middle space, else in a smaller font (not below 7 pt),
    elided only as a last resort."""
    font = QFont(p.font())
    fm = QFontMetrics(font)
    lines = [text]
    if fm.horizontalAdvance(text) > box.width() and " " in text:
        cut = min((i for i, ch in enumerate(text) if ch == " "), key=lambda i: abs(i - len(text) / 2))
        lines = [text[:cut], text[cut + 1:]]
    # The circle's font is set in pixels (pointSizeF() is then -1): shrink in those.
    pixels = font.pixelSize() > 0
    size = font.pixelSize() if pixels else font.pointSizeF()
    floor = 10 if pixels else 7
    while size > floor and max(QFontMetrics(font).horizontalAdvance(t) for t in lines) > box.width():
        size -= 1 if pixels else 0.5
        font.setPixelSize(int(size)) if pixels else font.setPointSizeF(size)
    p.setFont(font)
    fm = QFontMetrics(font)
    p.drawText(box, Qt.AlignmentFlag.AlignCenter,
               "\n".join(fm.elidedText(t, Qt.TextElideMode.ElideRight, int(box.width())) for t in lines))


PIECE_PAD = 4          # px between a name and the sides of its piece of an arc: past the seam


@functools.lru_cache(maxsize=2048)
def piece_room(r_in, r_out, a0, sweep, h) -> float:
    """How wide a block of text h high may be, centred in the piece of a
    ring of arcs between radius r_in and r_out, sweep degrees clockwise
    from a0 (from 12 o'clock), to stay inside it: PIECE_PAD from its sides,
    within its arcs. 0 when not even a sliver fits."""
    mid, rr = math.radians(a0 + sweep / 2), (r_in + r_out) / 2
    cx, cy = math.sin(mid) * rr, -math.cos(mid) * rr
    sides = [(math.cos(math.radians(a)), math.sin(math.radians(a)), sign)
             for a, sign in ((a0, 1), (a0 + sweep, -1))]     # towards the inside of each side

    def fits(w):
        x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        if math.hypot(max(x0, 0.0, -x1), max(y0, 0.0, -y1)) < r_in:
            return False                                    # into the ring inside
        for x in (x0, x1):
            for y in (y0, y1):
                if math.hypot(x, y) > r_out or x * cx + y * cy <= 0:
                    return False
                if any(sign * (x * cs + y * sn) < PIECE_PAD for cs, sn, sign in sides):
                    return False
        return True
    if not fits(0.0):
        return 0.0
    lo, hi = 0.0, 2.0 * r_out
    for _ in range(20):
        w = (lo + hi) / 2
        lo, hi = (w, hi) if fits(w) else (lo, w)
    return lo


@functools.lru_cache(maxsize=1024)
def piece_label(font_key, text, r_in, r_out, a0, sweep) -> tuple:
    """A name in the piece of a ring of arcs between radius r_in and r_out,
    sweep degrees clockwise from a0, in the font font_key
    (QFont.toString), as draw_label puts the places' names: on as few
    lines (up to three) as hold it whole, broken at spaces and after
    hyphens ("KI-" "Werkzeuge"), else in a smaller font (not below 10 px),
    and only then cut with …, the lines that show the most whole words.
    (pixel size, lines, line height, widest line)."""
    def words(t):
        return re.findall(r"[^ -]*-+|[^ -]+", t)

    def joined(a, b):
        return a + b if a.endswith("-") else a + " " + b
    font = QFont()
    font.fromString(font_key)
    for size in range(font.pixelSize(), 9, -1):
        font.setPixelSize(size)
        fm = QFontMetrics(font)
        best = None                      # the most whole words in this size
        for count in (1, 2, 3):
            width = piece_room(r_in, r_out, a0, sweep, count * fm.lineSpacing())
            rest, lines = words(text), []
            while rest and len(lines) < count:
                line = rest.pop(0)
                while rest and fm.horizontalAdvance(joined(line, rest[0])) <= width:
                    line = joined(line, rest.pop(0))
                lines.append(line)
            for w in rest:
                lines[-1] = joined(lines[-1], w)
            shown = [fm.elidedText(t, Qt.TextElideMode.ElideRight, int(width)) for t in lines]
            if shown == lines:
                return size, lines, fm.lineSpacing(), max((fm.horizontalAdvance(t) for t in lines), default=0)
            whole = sum(len(words(t)) if s == t else max(0, len(words(s)) - 1) for t, s in zip(lines, shown))
            if best is None or whole > best[0]:
                best = (whole, shown)
    return size, best[1], fm.lineSpacing(), max(fm.horizontalAdvance(t) for t in best[1])


# --- what sits where on the circle ----------------------------------------------
# The places are filled from a list of entries: the configured modes, "written
# text" (the model tidies the sentence as it was spoken) and a few
# translations. The centre is "as spoken" (no model at all), or written text
# when the user sets it so (cfg["pie_centre"], centre_writes): then "Verbatim"
# is an entry to put on a place (VERBATIM_ID).
# cfg["pie_slots"] holds the ids, the first at 12 o'clock, clockwise; None =
# the default: written text at the bottom, the modes around it (and Spot, on
# settings made new since it comes on the circle: cfg["circle_spot"]).
SLOTS = 4        # places on a circle nobody changed; Settings > Circle offers 4, 6 or 8
COUNTS = (4, 6, 8)
BOTTOM = 2       # the place at 6 o'clock (of four)
CLEAN_ID = "builtin:clean"
VERBATIM_ID = "builtin:verbatim"   # as spoken, on a place of its own (the centre may write instead)
CENTRE_VERBATIM, CENTRE_CLEAN = "verbatim", "clean"   # cfg["pie_centre"]
ASK_ID ="builtin:ask"       # Ask your bot: the agents set up (bot.py, claude_code.py, pi_agent.py)
# Earlier "Ask Claude" and "Ask Pi" had places of their own; a circle saved
# back then gets "Ask your bot" there instead (slot_ids).
ASK_CLAUDE_ID = "builtin:ask_claude"
ASK_PI_ID = "builtin:ask_pi"
# With six or eight places and pictures on, "Ask your bot" takes two places
# side by side: the upper one sends the picture, this one does not.
ASK_NOPIC_ID = "builtin:ask_nopic"
ASK_IDS = (ASK_ID, ASK_NOPIC_ID, ASK_CLAUDE_ID, ASK_PI_ID)
# Spot (Brepper Trail): the page in front and the words said about it go to
# the Spot window (spot_window.py), to be posted into a Trail. Needs no model.
SPOT_ID = "builtin:spot"
# Recall ("Where did I see that?", recall_agent.py) and "Do it" ("Open …",
# pc_agent.py): optional, each waits ("setup") until it is switched on
# under Settings > Recall & Do it. They need no written text and no bot.
RECALL_ID = "builtin:recall"
PC_ID = core.PC_PLACE
ASSIST_IDS = (RECALL_ID, PC_ID)
ASSIST_SWITCH = {RECALL_ID: "recall_enabled", PC_ID: "pc_enabled"}
# The older "Do it" had a place of its own; a circle saved with it is taken
# over when the settings are read (core.take_over_do_it).
# A tile is a place of the circle that opens a circle of its own: up to
# eight entries the user put in it (modes, translations, "Ask your bot" …).
# Resting on it for TILE_DWELL or clicking it opens that circle around the
# pointer; out past its rim by TILE_LEAVE the circle of before comes back.
# Saved in cfg["pie_tiles"] as {"name", "count", "slots"}; on the circle a
# tile sits as "tile:" + its name.
TILE_PREFIX = "tile:"
TILE_DWELL = 0.7
# With pie_confirm a place counts only once the pointer rested on it this
# long (it fills meanwhile): one passed over when letting go does not.
CONFIRM_S = 0.25
TILE_LEAVE = 30

# The last dictation again, through another place: the corner of the square
# around the circle, bottom right, one seam away from the circle and never
# past the square. Resting on it for REDO_DWELL opens a circle of the same
# entries; where the hotkey is let go there, the last dictation goes again
# (gui.py).
REDO_DWELL = 1.0
SEAM = 4                                   # the lines between the places, and the circle's rim
REDO_EDGE = RING + SEAM / 2                # the circle's outer edge as seen: the square around it has its sides here
REDO_INNER = REDO_EDGE + SEAM              # the corner's inner edge: one seam out from the circle
REDO_SLACK = 40                            # past the square, unseen, the corner still counts this far


def redo_spot(centre) -> QPoint:
    """The middle of the corner of the last dictation (where its icon
    sits), for a circle around centre."""
    d = (REDO_INNER + REDO_EDGE * math.sqrt(2)) / 2 / math.sqrt(2)
    return QPoint(round(centre.x() + d), round(centre.y() + d))


def on_redo_spot(centre, pos) -> bool:
    """Is pos on the corner of the last dictation: on it as drawn, or a
    little past the square in its direction (the pointer may go on), but
    not beside the circle at three or six o'clock."""
    dx, dy = pos.x() - centre.x(), pos.y() - centre.y()
    if dx <= 0 or dy <= 0 or math.hypot(dx, dy) < REDO_INNER:
        return False
    if max(dx, dy) <= REDO_EDGE:
        return True
    return max(dx, dy) <= REDO_EDGE + REDO_SLACK and min(dx, dy) >= REDO_EDGE / 2


def place_count(cfg) -> int:
    n = cfg.get("pie_count")
    return n if n in COUNTS else SLOTS


def two_ask_places(cfg) -> bool:
    """ "Ask your bot" with and without the picture on places of their own."""
    return place_count(cfg) >= 6 and bool(cfg.get("bot_send_screenshot"))


def ask_places(n) -> tuple:
    """Where "Ask your bot" goes by default: the place on the left, and the
    one below it for "without picture" (n places)."""
    return {4: (3, 2), 6: (5, 4), 8: (6, 5)}.get(n, (3, 2))


def spot_place(n) -> int:
    """Where Spot goes on a new circle (cfg["circle_spot"]): the place before
    the bottom, on the right as "Ask your bot" is on the left; never one of
    written text or "Ask your bot", so an agent set up later moves nothing."""
    return n // 2 - 1
LEFT = 3                     # the place at 9 o'clock
LANGUAGES = [("es", "Spanish"), ("fr", "French"), ("it", "Italian"), ("tr", "Turkish"), ("pl", "Polish")]


def mode_id(name):
    return "mode:" + name


def centre_writes(cfg) -> bool:
    """Does letting go in the centre give written text? Only when the user
    chose so and written text is on; otherwise the centre is as spoken."""
    return cfg.get("pie_centre") == CENTRE_CLEAN and bool(cfg.get("polish_enabled"))


def centre_label(cfg) -> str:
    """What the centre says on the circle, the pill and the card."""
    return tr("Written text") if centre_writes(cfg) else tr("Verbatim")


def clean_entry(cfg) -> dict:
    """"Written text" as an entry, as the circle offers it: the centre uses
    it when it writes (centre_writes)."""
    clean = {"id": CLEAN_ID, "name": tr("Written text"), "instructions": builtin_instructions(cfg, CLEAN_ID)}
    style = (cfg.get("pie_styles") or {}).get(CLEAN_ID)
    if isinstance(style, str):
        clean["style"] = style
    return clean


def builtin_default(entry_id) -> str:
    """The instructions a built-in entry has until the user writes their own:
    a translation says what to translate into; written text and "Ask your
    bot" have none (the written-text rules, the question as said)."""
    if entry_id.startswith("builtin:lang:"):
        english = dict(LANGUAGES).get(entry_id.rsplit(":", 1)[1])
        return f"Translate the text into natural {english}." if english else ""
    return ""


def builtin_instructions(cfg, entry_id) -> str:
    """A built-in entry's instructions: the user's own (pie_instructions),
    else its default."""
    own = (cfg.get("pie_instructions") or {}).get(entry_id)
    return own.strip() if isinstance(own, str) and own.strip() else builtin_default(entry_id)


def tile_id(name) -> str:
    return TILE_PREFIX + name


def is_tile(entry_id) -> bool:
    return isinstance(entry_id, str) and entry_id.startswith(TILE_PREFIX)


def tiles_for(cfg) -> list:
    """The user's tiles, each {"name", "count", "slots"}: its places hold
    entry ids ("" empty), never another tile."""
    out, seen = [], set()
    for t in cfg.get("pie_tiles") or []:
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        count = t.get("count") if t.get("count") in COUNTS else SLOTS
        slots = ["" if is_tile(x) else str(x or "") for x in (t.get("slots") or []) if isinstance(x, (str, type(None)))]
        out.append({"name": name, "count": count, "slots": fit_slots(slots, count)})
    return out


def catalog(cfg, modes=None):
    """Everything that can be put on the circle, as dicts with id, name and
    instructions; the tiles last (with "tile": True)."""
    out, seen = [], set()
    for m in (modes_for(cfg) if modes is None else modes):
        name = (m.get("name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(mode_entry(cfg, m, name))
    out.append(clean_entry(cfg))
    out.append({"id": VERBATIM_ID, "name": tr("Verbatim"), "instructions": ""})
    out.extend(ask_entries(cfg))
    for code, english in LANGUAGES:
        entry_id = "builtin:lang:" + code
        out.append({"id": entry_id, "name": tr(english), "instructions": builtin_instructions(cfg, entry_id)})
    out.append(spot_entry(cfg))
    out.extend(assist_entry(cfg, entry_id) for entry_id in ASSIST_IDS)
    for t in tiles_for(cfg):
        out.append({"id": tile_id(t["name"]), "name": t["name"], "instructions": "", "tile": True})
    return out


# Where a mode's words go: "" the written-text model (as ever), an agent
# ("bot", "claude", "pi"), "choose": the agent is picked on the circle's
# arcs, as with "Ask your bot", or "webhook": an address of the user's own
# (Home Assistant, n8n …, webhook.py). What comes back: OUT_WINDOW the answer
# window (Insert, follow-ups), OUT_TYPE typed where the cursor is, OUT_QUIET
# nothing: done in the background, a short message (a note, a switch).
TARGETS = ("", "bot", "claude", "pi", "choose", "webhook")
OUT_WINDOW, OUT_TYPE, OUT_QUIET = "window", "type", "quiet"
OUTPUTS = (OUT_WINDOW, OUT_TYPE, OUT_QUIET)


def is_agent_mode(entry) -> bool:
    """A mode whose words go to an agent, not to the written-text model."""
    return (entry or {}).get("target") in ("bot", "claude", "pi", "choose")


def is_webhook_mode(entry) -> bool:
    """A mode whose words go to a webhook (webhook.py)."""
    return (entry or {}).get("target") == "webhook"


def is_spot(entry) -> bool:
    return (entry or {}).get("id") == SPOT_ID


def assist_entry(cfg, entry_id) -> dict:
    """Recall or "Do it" for the circle; off, it waits ("setup")."""
    e = {"id": entry_id, "name": "Recall" if entry_id == RECALL_ID else tr("Do it"), "instructions": ""}
    return e if cfg.get(ASSIST_SWITCH[entry_id]) else dict(e, setup=True)


def is_assist(entry) -> bool:
    return (entry or {}).get("id") in ASSIST_IDS


def has_entry(cfg, entry_id) -> bool:
    """The entry sits on the circle or in a tile."""
    return entry_id in slot_ids(cfg) or any(entry_id in t["slots"] for t in tiles_for(cfg))


# Spot's arc: one piece per Trail the account may post in ("trail:" + its
# slug), so letting go on one opens the Spot window on that Trail.
TRAIL_PREFIX = "trail:"
MORE_TRAILS = "trails:more"      # the last piece when they do not all fit around the circle


def centre_out(items) -> list:
    """items in the order of an arc's pieces, clockwise from its start."""
    # The earlier an item is in the list, the nearer its piece lies to the
    # middle of the place, the next ones beside it by turns, clockwise first:
    # straight out through Spot lies "My Spots", and the last ("More …") at
    # an outer end.
    k = len(items)
    places = sorted(range(k), key=lambda j: (abs(2 * j + 1 - k), 2 * j + 1 < k))
    out = [None] * k
    for item, j in zip(items, places):
        out[j] = item
    return out


def spot_entry(cfg) -> dict:
    """Spot for the circle. Signed in with more than one Trail to post in
    (kept by trail_client), its arc offers them: "My Spots" first, the
    others in the order Trail lists them, laid out from the middle by
    centre_out. More than fit around the whole circle: the last is
    "More …", which opens the window with its list of Trails."""
    import trail_client
    spot = {"id": SPOT_ID, "name": "Spot", "instructions": ""}
    trails = trail_client.kept_trails() if trail_client.signed_in(cfg) else []
    if len(trails) < 2:
        return spot
    trails.sort(key=lambda t: t["kind"] != "personal")         # stable: the others keep Trail's order
    pieces = [{"id": TRAIL_PREFIX + t["slug"], "name": trail_client.trail_name(t)} for t in trails]
    if len(pieces) > MAX_PIECES:
        pieces = pieces[:MAX_PIECES - 1] + [{"id": MORE_TRAILS, "name": tr("More\u00a0…")}]
    return dict(spot, children=centre_out(pieces))


def trail_of(mode) -> str:
    """The Trail a chosen Spot's arc picked: its slug, MORE_TRAILS, or ""
    when it picked none (the window takes the one used last)."""
    choice = (mode or {}).get("choice") or ""
    if choice.startswith(TRAIL_PREFIX):
        return choice[len(TRAIL_PREFIX):]
    return MORE_TRAILS if choice == MORE_TRAILS else ""


def has_spot(cfg) -> bool:
    """Spot sits on the circle or in a tile: the page's address is read at the press."""
    return has_entry(cfg, SPOT_ID)


def has_webhook(cfg) -> bool:
    """Does an entry send to a webhook? Then the window's address and
    marked text are read at the press, as for an agent."""
    return any(m.get("target") == "webhook" and (m.get("webhook") or "").strip() for m in modes_for(cfg))


NEW_WEBHOOK_ID = "new:webhook"   # an empty place offering the webhook on the clipboard (gui.py)


def move_style_into_entries(cfg) -> bool:
    """Older settings had one style sample for all and one email signature
    (polish_style, polish_signature). Now each entry has its own: give them
    to the entries that go to the written-text model (the signature to those
    whose instructions ask for it, like Email) and to "Written text", and
    empty the old ones. True when cfg changed (then save it)."""
    import polish
    style = (cfg.get("polish_style") or "").strip()
    signature = (cfg.get("polish_signature") or "").strip()
    if not style and not signature:
        return False
    modes = [dict(m) for m in modes_for(cfg)]
    for m in modes:
        if m.get("target"):
            continue
        if style and not m.get("style"):
            m["style"] = style
        if signature and polish.SIGNATURE_MARK in (m.get("instructions") or "") and not m.get("signature"):
            m["signature"] = signature
    cfg["polish_modes"] = modes
    if style:
        cfg["pie_styles"] = {**(cfg.get("pie_styles") or {}), CLEAN_ID: style}
    cfg["polish_style"] = cfg["polish_signature"] = ""
    return True


def free_name(cfg, name) -> str:
    """name, or "name 2", "name 3" … when an entry or a tile has it already."""
    taken = {str(m.get("name", "")).strip().casefold() for m in modes_for(cfg)}
    taken |= {t["name"].casefold() for t in tiles_for(cfg)}
    out, n = name, 2
    while out.casefold() in taken:
        out, n = f"{name} {n}", n + 1
    return out


def put_entry(cfg, entry, tile, place) -> bool:
    """A new own entry (as in polish_modes) onto an empty place: of the tile
    named tile, or of the circle when tile is "". False, and cfg as it was,
    when that place is not empty (any more)."""
    if tile:
        current = next((t for t in tiles_for(cfg) if t["name"] == tile), None)
        raw = next((t for t in cfg.get("pie_tiles") or []
                    if isinstance(t, dict) and str(t.get("name") or "").strip() == tile), None)
        if current is None or raw is None or not 0 <= place < len(current["slots"]) or current["slots"][place]:
            return False
        slots = list(current["slots"])
        slots[place] = mode_id(entry["name"])
        raw["slots"] = slots
    else:
        slots = slot_ids(cfg)
        if not 0 <= place < len(slots) or slots[place]:
            return False
        slots[place] = mode_id(entry["name"])
        cfg["pie_slots"] = slots
    cfg["polish_modes"] = [dict(m) for m in modes_for(cfg)] + [dict(entry)]
    return True


def mode_entry(cfg, m, name) -> dict:
    """A mode as an entry of the circle. One for an agent carries the agent
    (backend) or, for "choose", the arcs to pick it; while that agent is not
    set up it waits ("setup") and its place stays empty when dictating. One
    for a webhook carries its address and waits until it has a valid one."""
    entry = {"id": mode_id(name), "name": name, "instructions": m.get("instructions", "")}
    for key in ("style", "signature"):       # for the written-text model: how you write, what ends it
        if isinstance(m.get(key), str):
            entry[key] = m[key]
    if m.get("skill"):
        entry["skill"] = m["skill"]          # made from an agent's skill (skills.entry_for)
    target = m.get("target") or ""
    if target not in TARGETS or not target:
        return entry
    entry.update(target=target, output=m.get("output") if m.get("output") in OUTPUTS else OUT_WINDOW)
    if target == "webhook":
        import webhook
        entry["webhook"] = (m.get("webhook") or "").strip()
        if not webhook.valid_url(entry["webhook"]):
            entry["setup"] = True
        return entry
    found = agents(cfg)
    if target == "choose":
        backend, children = agent_tree(found)
        if not found:
            entry["setup"] = True
        elif backend:
            entry.update(backend=backend, children=children)
        else:
            entry["children"] = children
    elif target not in [b.split(":", 1)[1] for b, _, _ in found]:
        entry["setup"] = True
    else:
        entry["backend"] = target
    return entry


def agent_tree(found) -> tuple:
    """(backend, arcs) for agents found: one agent gives its own arcs and
    its name, several give a first arc that picks the agent."""
    if len(found) == 1:
        backend, _, arcs = found[0]
        return backend.split(":", 1)[1], arcs()
    return "", [{"id": backend, "name": label, "children": arcs()} for backend, label, arcs in found]


def agents(cfg) -> list:
    """The agents "Ask your bot" can ask, as (backend id, label, arcs):
    the bot service set up (Hermes, Ollama …), Claude Code, Pi."""
    import claude_code
    import pi_agent
    out = []
    if bot.configured(cfg):
        import terminal
        out.append((BACKEND_BOT, tr("Local") if terminal.is_here(cfg.get("bot_url")) else tr("Server"), bot_arcs))
    if claude_code.enabled(cfg):
        out.append((BACKEND_CLAUDE, "Claude", claude_arcs))
    if pi_agent.enabled(cfg):
        out.append((BACKEND_PI, "Pi", pi_arcs))
    return out


def ask_entry(cfg) -> dict:
    """ "Ask your bot", on every system the same: with one agent its arcs
    follow at once, with more the first arc picks the agent. Without any
    agent it is still offered for the circle ("setup"), so it can be placed;
    it then waits for an agent under Settings > Bot."""
    found = agents(cfg)
    ask = {"id": ASK_ID, "name": tr("Ask your bot"), "instructions": builtin_instructions(cfg, ASK_ID)}
    if not found:
        return dict(ask, setup=True)
    backend, children = agent_tree(found)
    ask["children"] = children
    if backend:
        ask["backend"] = backend
    if cfg.get("bot_send_screenshot") and not two_ask_places(cfg):
        # Two halves: the upper one sends the picture of the window, the
        # lower one does not ("put X on my list" needs no picture).
        ask["halves"] = {"picture": tr("With picture"), "none": tr("Without picture")}
    return ask


def ask_entries(cfg) -> list:
    """ "Ask your bot" for the circle; with six or eight places and pictures
    on, as two entries: with the picture and without."""
    ask = ask_entry(cfg)
    if not two_ask_places(cfg):
        return [ask]
    return [dict(ask, name=tr("Ask with picture"), picture=True, camera="on"),
            dict(ask, id=ASK_NOPIC_ID, name=tr("Ask without picture"), picture=False, camera="off",
                 instructions=builtin_instructions(cfg, ASK_NOPIC_ID))]


def default_slots(cfg, modes=None):
    """Written text sits at the bottom, the modes fill the other places in
    their order. With a bot or another agent set up, "Ask your bot" takes the
    place on the left (and the one below it for "without picture" when it
    has two). Settings made new since Spot comes on the circle have it on
    spot_place: there the modes fill what is left in their order. Older
    ones, four places: with four or more modes the third one gives up its
    place, as ever."""
    n = place_count(cfg)
    bottom = n // 2
    ids = [""] * n
    ids[bottom] = CLEAN_ID
    spot = bool(cfg.get("circle_spot"))
    if spot:
        ids[spot_place(n)] = SPOT_ID
    if agents(cfg):
        ask, nopic = ask_places(n)
        ids[ask] = ASK_ID
        if two_ask_places(cfg):
            ids[nopic] = ASK_NOPIC_ID
    modes_ = [c["id"] for c in catalog(cfg, modes) if c["id"].startswith("mode:")]
    if n == SLOTS and not spot:
        # Four places as ever: the first two modes on top and right, on the
        # left the third (the fourth, when there are four or more), unless
        # "Ask your bot" sits there.
        modes_ = modes_[:2] + (modes_[3:4] if len(modes_) >= SLOTS else modes_[2:3])
        order = [0, 1, 3]
    else:
        order = list(range(n))
    for i, mode in zip([i for i in order if not ids[i]], modes_):
        ids[i] = mode
    return ids


def slot_ids(cfg, modes=None):
    saved = cfg.get("pie_slots")
    if isinstance(saved, list) and len(saved) >= SLOTS and any(saved):
        ids = fit_slots([str(x or "") for x in saved], place_count(cfg))
        for old in (ASK_CLAUDE_ID, ASK_PI_ID):      # one "Ask your bot" for every agent now
            if old in ids:
                ids[ids.index(old)] = "" if ASK_ID in ids else ASK_ID
        if not two_ask_places(cfg) and ASK_NOPIC_ID in ids:
            ids[ids.index(ASK_NOPIC_ID)] = ""         # "without picture" is a half of "Ask your bot" again
        return ids
    return default_slots(cfg, modes)


def circle_places(cfg, slots, modes=None) -> list:
    """What sits on each of the places slots, as entries; None where the
    place is empty or its entry is gone (the editor shows "empty" there)."""
    by_id = {e["id"]: e for e in catalog(cfg, modes)}
    return [by_id.get(x) for x in slots]


# The places by where they sit, for each number of places: the first at
# 12 o'clock, then clockwise (segment_for). English, for tr().
PLACE_NAMES = {4: ("Top", "Right", "Bottom", "Left"),
               6: ("Top", "Top right", "Bottom right", "Bottom", "Bottom left", "Top left"),
               8: ("Top", "Top right", "Right", "Bottom right", "Bottom", "Bottom left", "Left", "Top left")}


def fit_slots(ids, n) -> list:
    """The places for a circle of n: more places are empty; with fewer, what
    sat on a place that goes moves to an empty place that stays, if any."""
    ids = list(ids)
    if len(ids) <= n:
        return ids + [""] * (n - len(ids))
    kept, gone = ids[:n], [x for x in ids[n:] if x]
    for x in gone:
        if "" in kept:
            kept[kept.index("")] = x
    return kept


def ring(cfg):
    """The places of the circle as entries; None where nothing sits, and
    where "Ask your bot" waits for an agent to be set up. A tile carries
    its own places ("places", entries or None); one with nothing in it is
    an empty place."""
    by_id = {c["id"]: c for c in catalog(cfg)}
    tiles = {tile_id(t["name"]): t for t in tiles_for(cfg)}

    def entry(i):
        e = by_id.get(i)
        return None if not e or e.get("setup") else e
    out = []
    for i in slot_ids(cfg):
        e = entry(i)
        if e is not None and e.get("tile"):
            places = [None if is_tile(x) else entry(x) for x in tiles[i]["slots"]]
            e = dict(e, places=places) if any(places) else None
        out.append(e)
    return out


# The pieces of "Ask your bot"'s first arc when it is split between the two.
BACKEND_BOT = "backend:bot"
BACKEND_CLAUDE = "backend:claude"
BACKEND_PI = "backend:pi"
# Claude Code's models (its aliases for the latest of each) and how long it
# thinks (its --effort).
CLAUDE_MODELS = [("fable", "Fable"), ("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku")]
CLAUDE_EFFORTS = [("low", "Short"), ("medium", "Normal"), ("high", "Thorough"), ("max", "Maximum")]


def bot_arcs():
    """The bot's arc: how long it thinks."""
    return [{"id": level, "name": tr(label)} for level, label in bot.REASONING_CHOICES]


PI_THINKING = [("none", "Off"), ("low", "Short"), ("medium", "Normal"), ("high", "Thorough")]


def pi_arcs():
    """Pi's arc: how long it thinks (the model is Pi's own setting)."""
    return [{"id": "effort:" + level, "name": tr(label)} for level, label in PI_THINKING]


def claude_arcs():
    """Claude's arcs: the model, then how long it thinks."""
    efforts = [{"id": "effort:" + e, "name": tr(label)} for e, label in CLAUDE_EFFORTS]
    return [{"id": "model:" + m, "name": name, "children": efforts} for m, name in CLAUDE_MODELS]


def backend_of(mode) -> tuple:
    """(backend, reasoning, model) of a chosen "Ask" entry: "bot", "claude"
    or "pi", the thinking level and Claude's model its arcs chose ("" for
    the setting's)."""
    mode = mode or {}
    backend = mode.get("backend") or {ASK_CLAUDE_ID: "claude", ASK_PI_ID: "pi"}.get(mode.get("id"), "bot")
    reasoning = model = ""
    for choice in mode.get("choices") or ([mode["choice"]] if mode.get("choice") else []):
        if choice in (BACKEND_BOT, BACKEND_CLAUDE, BACKEND_PI):
            backend = choice.split(":", 1)[1]
        elif choice.startswith("model:"):
            model = choice[6:]
        elif choice.startswith("effort:"):
            reasoning = choice[7:]
        else:
            reasoning = choice
    return backend, reasoning, model


def drop(slots, item_id, target):
    """item_id dropped on place target. An entry sits on the circle once: when
    it already has a place, the two places swap. "" empties the place."""
    out = list(slots)
    if not 0 <= target < len(out):
        return out
    if item_id and item_id in out and out.index(item_id) != target:
        out[out.index(item_id)] = out[target]
    out[target] = item_id
    return out


def segment_for(dx, dy, n):
    """Index of the segment the vector (dx right, dy down) points into, or
    None inside the dead zone. Segment 0 is centred at 12 o'clock, the rest
    follow clockwise."""
    if n <= 0 or math.hypot(dx, dy) < DEAD_ZONE:
        return None
    ang = math.degrees(math.atan2(dx, -dy)) % 360     # 0 = up, 90 = right
    step = 360.0 / n
    return int(((ang + step / 2) % 360) // step)


_ARROW_ANGLES = {"up": 0, "right": 90, "down": 180, "left": 270}


def sub_for(dx, dy, n, segment, k, span):
    """Which of the k pieces of a ring of segment's arcs (spanning span,
    arc_span) the vector points into, or None before SUB_ZONE. The pieces
    split the span clockwise."""
    if segment is None or k <= 0 or n <= 0 or math.hypot(dx, dy) < SUB_ZONE:
        return None
    off = _into_arcs(dx, dy, n, segment, span)
    if off >= span:
        return None
    return min(int(off // (span / k)), k - 1)


def within_arcs(dx, dy, n, segment, span) -> bool:
    """Out past the circle, inside the span of segment's arcs (arc_span):
    with arcs around the whole circle, anywhere out there."""
    if segment is None or n <= 0 or math.hypot(dx, dy) < SUB_ZONE:
        return False
    return _into_arcs(dx, dy, n, segment, span) < span


def _into_arcs(dx, dy, n, segment, span) -> float:
    """Degrees clockwise from where segment's arcs begin to the vector, 0 up to 360."""
    ang = math.degrees(math.atan2(dx, -dy))
    off = (ang - (segment * 360.0 / n - span / 2)) % 360.0
    return off if off < 360.0 else 0.0           # a hair below 0 comes back as 360.0


def half_for(dx, dy, n, segment):
    """0 or 1: the first or second half (clockwise) of segment the vector
    points into; None in the dead zone or outside the segment's angle."""
    if segment is None or n <= 0 or math.hypot(dx, dy) < DEAD_ZONE:
        return None
    step = 360.0 / n
    ang = math.degrees(math.atan2(dx, -dy)) % 360
    off = (ang - (segment * step - step / 2)) % 360
    if off >= step:
        return None
    return 0 if off < step / 2 else 1


def windows_text(n: int) -> str:
    """How many windows the question carries, for the circle and the pill."""
    return tr("1 window") if n == 1 else tr("{n} windows", n=n)


def upper_half(segment, n):
    """The half of segment (0 or 1, clockwise) that sits higher on the
    screen, the left one when both are level. "Ask your bot" sends the
    picture from there."""
    step = 360.0 / n
    mids = [math.radians(segment * step - step / 4), math.radians(segment * step + step / 4)]
    return min((0, 1), key=lambda h: (-round(math.cos(mids[h]), 6), round(math.sin(mids[h]), 6)))


def draw_camera(p, centre, color, crossed=False):
    """A small camera; struck through for "no picture"."""
    x, y = centre.x(), centre.y()
    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, 2))
    p.drawRoundedRect(QRectF(x - 10, y - 6, 20, 14), 3, 3)
    p.drawRect(QRectF(x - 4, y - 9, 8, 3))
    p.drawEllipse(QPointF(x, y + 1), 4, 4)
    if crossed:
        p.drawLine(QPointF(x - 12, y + 10), QPointF(x + 12, y - 10))
    p.restore()


def segment_for_arrow(name, n):
    """The segment an arrow key stands for: the one whose centre is nearest."""
    if n <= 0:
        return None
    step = 360.0 / n
    return int(((_ARROW_ANGLES[name] + step / 2) % 360) // step)


def use_overlay():
    """Can a window be drawn at the pointer without touching focus? Not on
    Wayland, where the compositor places windows and hands out focus."""
    return not (core.IS_LINUX and os.environ.get("XDG_SESSION_TYPE") == "wayland")


def follows_pointer():
    """Does the circle sit on the real pointer: centred on it (the pointer
    moved to the centre when the circle had to move in from the edge of the
    screen), and on Linux tracking its real position instead of evdev's mouse
    counts? Wherever the circle is drawn."""
    return use_overlay()


class GestureTracker:
    """Pointer motion since the hotkey went down, reduced to a segment.
    Called from listener threads; cheap. on_change(segment) fires only when
    the segment changes."""

    def __init__(self, on_change):
        self._lock = threading.Lock()
        self._on_change = on_change
        self.active = False
        self.n = 0
        self.dx = self.dy = 0.0
        self._origin = None
        self.segment = None
        self.path = []             # the piece chosen on each ring of arcs, from the first out
        self._subs = {}            # segment -> its arcs (a tree of pieces)
        self.half = None           # half of the segment (0/1 clockwise) where it is split
        self._halves = set()       # segments split in two halves
        self._scale = 1.0          # listener units per pixel of the circle
        self._absolute = False     # only the pointer's real position counts, no mouse counts
        self.keyed = None          # (segment,) chosen by an arrow key: no rest needed for it (pie_confirm)

    def start(self, n, origin=None, subs=None, halves=(), scale=1.0, absolute=False):
        """origin and the positions abs_move gets are in the listener's
        units (pointer_origin); scale of those make one pixel."""
        with self._lock:
            self.active = True
            self.n = n
            self.dx = self.dy = 0.0
            self._origin = origin
            self._scale = scale or 1.0
            self._absolute = absolute
            self.segment = None
            self.keyed = None
            self.path = []
            # A number stands for that many pieces without rings after them.
            self._subs = {k: ([{}] * v if isinstance(v, int) else list(v)) for k, v in (subs or {}).items()}
            self.half = None
            self._halves = set(halves)

    def stop(self):
        with self._lock:
            self.active = False
            return self.segment

    def abs_move(self, x, y):
        with self._lock:
            if not self.active:
                return
            if self._origin is None:
                self._origin = (x, y)
                return
            self.dx = (x - self._origin[0]) / self._scale
            self.dy = (y - self._origin[1]) / self._scale
            self._update()

    def rel_move(self, ddx, ddy):
        """Raw mouse counts (evdev): no pointer acceleration, so they drift
        from where the pointer really is. Ignored when the real position
        comes in (absolute)."""
        with self._lock:
            if not self.active or self._absolute:
                return
            self.dx += ddx
            self.dy += ddy
            self._update()

    def set_segment(self, segment):
        """From an arrow key: jump straight to a segment (None = centre)."""
        with self._lock:
            if not self.active:
                return
            self.dx = self.dy = 0.0
            self.keyed = (segment,)
            if segment != self.segment or self.path or self.half is not None:
                self.segment = segment
                self.path = []
                self.half = None
                self._on_change(segment)

    @property
    def sub(self):
        """The piece of the first arc, or None."""
        return self.path[0] if self.path else None

    def vector(self):
        return self.dx, self.dy

    def _path(self, seg):
        """The pieces chosen on the rings of arcs. Each ring keeps the piece
        the pointer left it through; going back in lets go of the rings
        further out, so the way out can be taken again."""
        tree = self._subs.get(seg)
        level = level_at(math.hypot(self.dx, self.dy))
        if not tree or level is None:
            return []
        path = list(self.path) if seg == self.segment else []
        rings = pieces_along(tree, path)
        level = min(level, len(rings) - 1)
        if level > len(path):
            level = len(path)            # a ring is only open once the one before it has a piece
        piece = sub_for(self.dx, self.dy, self.n, seg, len(rings[level]), arc_span(self.n, len(tree)))
        if piece is None:
            return path[:level + 1]
        return path[:level] + [piece]

    def _update(self):
        seg = segment_for(self.dx, self.dy, self.n)
        if self.segment in self._subs and within_arcs(self.dx, self.dy, self.n, self.segment,
                                                      arc_span(self.n, len(self._subs[self.segment]))):
            seg = self.segment            # out on its arcs, which may be wider than the place
        path = self._path(seg)
        half = None
        if seg in self._halves:
            # Out on the arc the half stays the one the pointer left through,
            # so every piece of the arc can be reached from either half.
            half = self.half if seg == self.segment else None
            if half is None or math.hypot(self.dx, self.dy) < SUB_ZONE:
                half = half_for(self.dx, self.dy, self.n, seg)
        if seg != self.segment or path != self.path or half != self.half:
            self.segment = seg
            self.path = path
            self.half = half
            self._on_change(seg)


def ring_outer(modes, segment, path=()):
    """How far out the circle reaches in segment's direction: its rim, or
    the last ring of arcs it shows there ("Ask your bot")."""
    if not modes:
        return DEAD_ZONE                 # the centre alone
    rings = pieces_along(modes[segment].get("children"), path) if (
        segment is not None and segment < len(modes)) else []
    return arc_ring(len(rings) - 1)[1] if rings else RING


def pointer_origin(pos):
    """The pointer's position in the units the mouse listener reports, and
    how many of those make one pixel of the circle.

    On Windows pynput reports physical pixels (Qt makes the process DPI
    aware) while Qt's pos is logical: at 150 % scaling the two lay half a
    screen apart, so the first twitch of the mouse picked a place on the
    circle instead of the centre."""
    if sys.platform != "win32":
        return (pos.x(), pos.y()), 1.0
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            raise OSError("GetCursorPos")
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        return (pt.x, pt.y), screen.devicePixelRatio()
    except Exception:  # noqa: BLE001 — the first move then becomes the origin
        return None, 1.0


def gnome_osd(label, icon="audio-input-microphone-symbolic"):
    """Show text in GNOME Shell's own on-screen display (the volume pill).
    Drawn by the shell, so it never takes focus and works on Wayland. Fire
    and forget; returns False when gdbus is missing."""
    if not shutil.which("gdbus"):
        return False
    label = label.replace("'", "").replace("\\", "")
    try:
        subprocess.Popen(
            ["gdbus", "call", "--session", "--dest", "org.gnome.Shell",
             "--object-path", "/org/gnome/Shell", "--method", "org.gnome.Shell.ShowOSD",
             f"{{'icon': <'{icon}'>, 'label': <'{label}'>}}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        )
        return True
    except Exception:
        core.log.exception("gnome osd failed")
        return False


GLOW_MS = 90           # a place lighting up when the pointer gets there: fast, it happens all the time


def blend(a: QColor, b: QColor, t: float) -> QColor:
    """The colour t of the way from a to b."""
    t = max(0.0, min(1.0, t))
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t), round(a.alpha() + (b.alpha() - a.alpha()) * t))


class PieOverlay(QWidget):
    """Translucent circle at the pointer. Never takes focus: a tool window
    shown without activation, above everything, bypassing the window
    manager on X11. Clicks go through to the window below, except while the
    pointer is on a place or an arc (set_catching): a click there picks it
    and must not reach what lies under it."""

    def __init__(self):
        # WindowTransparentForInput: a click goes through to the window below
        # (X11: an empty input shape; WA_TransparentForMouseEvents alone only
        # makes Qt ignore it, and the window below never got it).
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.WindowTransparentForInput)
        if core.IS_LINUX:
            flags |= Qt.WindowType.X11BypassWindowManagerHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # macOS hides a tool window whenever another program is in front, which is
        # always so while dictating: this one stays.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        size = 2 * arc_ring(MAX_LEVELS - 1)[1] + 40      # room for every ring of arcs on any side
        self.resize(size, size)
        self.modes = []
        self.segment = None
        self.path = []
        self.half = None
        self.vec = (0.0, 0.0)
        self.badge = 0                   # windows double-clicked into the question
        self.title = ""                  # a tile's circle: its name, above it
        self.tile_progress = 0.0         # how far the rest on the tile under the pointer has come (0..1)
        self.redo = False                # the corner of the last dictation shows (show_at)
        self.again = False               # this is the circle of the last dictation (or a tile's opened there)
        self.redo_progress = None        # the pointer on it: how far its rest has come (0..1); None: not on it
        self.pending = None              # pie_confirm: the place the pointer is on, not yet counting (index or "centre")
        self.pending_progress = 0.0      # how far its rest has come (0..1)
        self.centre = QPoint()           # where the circle sits, global
        self.centre_name = tr("Verbatim")   # what the centre does (centre_label)
        self._catching = False
        # The chosen place lights up in GLOW_MS instead of jumping to green.
        self._lit = None
        self._glow = 1.0
        self._glow_anim = QVariantAnimation(self)
        self._glow_anim.setDuration(GLOW_MS)
        self._glow_anim.setStartValue(0.0)
        self._glow_anim.setEndValue(1.0)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glow_anim.valueChanged.connect(self._on_glow)

    def show_at(self, modes, pos: QPoint, title: str = "", redo: bool = False, again: bool = False) -> QPoint:
        """Shows the circle around pos, moved in as far as it must to fit
        the screen. Returns its centre, which is then not pos. title: the
        circle of a tile, named above it, with the line past which the
        circle of before comes back. redo: with the corner of the last
        dictation. again: the circle of the last dictation, ◀ in its centre."""
        self.modes = modes
        self.title = title
        self.redo = redo
        self.again = again
        self.redo_progress = None
        self.pending = None
        self.tile_progress = 0.0
        self.segment = None
        self.path = []
        self.half = None
        self.vec = (0.0, 0.0)
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        w, h = self.width(), self.height()
        x = min(max(pos.x() - w // 2, g.left()), g.right() - w)
        y = min(max(pos.y() - h // 2, g.top()), g.bottom() - h)
        self.move(x, y)
        self.set_catching(False)
        self.show()
        self.raise_()
        self.update()
        self.centre = QPoint(x + w // 2, y + h // 2)
        return self.centre

    def on_places(self, pos: QPoint, centre=False) -> bool:
        """Is pos (global) on a place of the circle or on one of its arcs,
        where a click picks it? Never beside the circle; in the centre
        ("Verbatim") only when asked (centre)."""
        if not self.isVisible():
            return False
        d = math.hypot(pos.x() - self.centre.x(), pos.y() - self.centre.y())
        return (0 if centre else DEAD_ZONE) <= d <= ring_outer(self.modes, self.segment, self.path)

    def on_redo(self, pos: QPoint) -> bool:
        """Is pos (global) on the corner of the last dictation?"""
        return (self.isVisible() and self.redo and bool(self.modes) and not self._arcs_in_corner()
                and on_redo_spot(self.centre, pos))

    def set_redo(self, progress):
        """The pointer on the corner (progress 0..1 of its rest), or off it (None)."""
        if progress != self.redo_progress:
            self.redo_progress = progress
            self.update()

    def set_pending(self, place, progress=0.0):
        """pie_confirm: the place the pointer is on fills until it counts
        (place: its index, "centre", or None for none)."""
        if (place, progress) != (self.pending, self.pending_progress):
            self.pending, self.pending_progress = place, progress
            self.update()

    def set_catching(self, on: bool):
        """Catch clicks (on) or let them through to the window below. The
        window stays shown; only its input region changes."""
        on = bool(on)
        handle = self.windowHandle()
        if on == self._catching or handle is None:
            self._catching = on if handle is not None else False
            return
        handle.setFlag(Qt.WindowType.WindowTransparentForInput, not on)
        self._catching = on

    def hideEvent(self, event):
        self.set_catching(False)
        super().hideEvent(event)

    def set_state(self, segment, vec, path=(), half=None, tile_progress=0.0):
        self.segment = segment
        self.path = list(path or [])
        self.half = half
        self.vec = vec
        self.tile_progress = tile_progress
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        # The look "Tinte" (theme.py): ink fields, the chosen one signal green with ink text.
        import theme
        active = QColor(theme.SIGNAL)
        idle = QColor(theme.SURFACE)
        idle.setAlpha(245)
        edge = QPen(QColor(theme.INK), 4)                 # the seams between the places: ink, like the site
        white = QColor(theme.TEXT)
        ink = QColor(theme.INK)
        font = QFont(theme.heading_family() or QFont().family())
        font.setPixelSize(theme.TYPE["lead"])
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        n = len(self.modes)
        # The corner of the last dictation first: a tile's band beside the
        # rim and the rings of arcs lie over it.
        if self.redo and n and not self._arcs_in_corner():
            self._paint_redo(p, c)
        # A hairline around the whole circle, so it holds on a light desktop
        # too; with no places only the centre shows, ringed the same way.
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, (RING if n else DEAD_ZONE + 3) + 1.5, (RING if n else DEAD_ZONE + 3) + 1.5)

        rect = QRectF(c.x() - RING, c.y() - RING, 2 * RING, 2 * RING)
        if n:
            step = 360.0 / n
            for i, m in enumerate(self.modes):
                p.setBrush(self._segment_colour(i, active, idle))
                p.setPen(edge)
                # Qt angles: 0 at 3 o'clock, counter-clockwise, 1/16 degree.
                start = 90 - i * step + step / 2
                p.drawPie(rect, int(start * 16), int(-step * 16))
                if i == self.pending and i != self.segment and self.pending_progress > 0:
                    # Filling from the centre out while the pointer rests on it.
                    r = DEAD_ZONE + (RING - DEAD_ZONE) * min(1.0, self.pending_progress)
                    reach = QPainterPath()
                    reach.addEllipse(c, r, r)
                    p.save()
                    p.setClipPath(reach)
                    p.setBrush(blend(idle, active, 0.85))
                    p.drawPie(rect, int(start * 16), int(-step * 16))
                    p.restore()
                mid = math.radians(i * step)
                lx = c.x() + math.sin(mid) * LABEL_RADIUS
                ly = c.y() - math.cos(mid) * LABEL_RADIUS
                if m.get("halves"):
                    self._paint_halves(p, c, rect, i, step, i == self.segment, ink, white)
                p.setPen(ink if i == self.segment else white)
                w = label_width(n, LABEL_RADIUS, 160, RING - DEAD_ZONE - 8 if abs(math.sin(mid)) > 0.5 else None)
                draw_label(p, QRectF(lx - w / 2, ly - 24, w, 48), m["name"])
                if m.get("camera"):
                    draw_camera(p, QPointF(lx, ly + 30), ink if i == self.segment else white,
                                crossed=m["camera"] == "off")
                if m.get("places"):
                    self._paint_tile(p, c, i, step, m, i == self.segment, font)
                p.setFont(font)
        # The rings of arcs of the chosen place, if it has some ("Ask your
        # bot"): the first one, and after each chosen piece its own.
        rings = pieces_along(self.modes[self.segment].get("children"), self.path) if (
            n and self.segment is not None and self.segment < n) else []
        if rings:
            step = 360.0 / n
            span = arc_span(n, len(rings[0]))
            small = QFont(font)
            small.setPixelSize(theme.TYPE["body"])
            p.setFont(small)
            for level, pieces in enumerate(rings):
                r_in, r_out = arc_ring(level)
                outer = QRectF(c.x() - r_out, c.y() - r_out, 2 * r_out, 2 * r_out)
                inner = QRectF(c.x() - r_in, c.y() - r_in, 2 * r_in, 2 * r_in)
                picked = self.path[level] if level < len(self.path) else None
                k = len(pieces)
                for j, ch in enumerate(pieces):
                    a0 = self.segment * step - span / 2 + j * span / k        # clockwise from 12 o'clock
                    shape = QPainterPath()
                    shape.arcMoveTo(outer, 90 - a0)
                    shape.arcTo(outer, 90 - a0, -span / k)
                    shape.arcTo(inner, 90 - a0 - span / k, span / k)
                    shape.closeSubpath()
                    p.setBrush(active if j == picked else idle)
                    p.setPen(edge)
                    p.drawPath(shape)
                    mid = math.radians(a0 + span / k / 2)
                    rr = (r_in + r_out) / 2
                    lx, ly = c.x() + math.sin(mid) * rr, c.y() - math.cos(mid) * rr
                    p.setPen(ink if j == picked else white)
                    # The name inside its piece, never across the seam to the next one.
                    size, lines, line_h, widest = piece_label(small.toString(), ch.get("name", ""), r_in, r_out,
                                                              round(a0 % 360, 3), span / k)
                    if size != small.pixelSize():
                        smaller = QFont(small)
                        smaller.setPixelSize(size)
                        p.setFont(smaller)
                    h, w = max(28, len(lines) * line_h), max(100, widest + 2)
                    p.drawText(QRectF(lx - w / 2, ly - h / 2, w, h), Qt.AlignmentFlag.AlignCenter, "\n".join(lines))
                    p.setFont(small)
            p.setFont(font)
        if self.title:
            self._paint_title(p, c, font)
        # Centre: no movement, typed as spoken (no model) or as written text (centre_writes).
        p.setBrush(active if self.segment is None else QColor(theme.SURFACE_HIGH))
        p.setPen(QPen(QColor(theme.INK), 6))           # the centre stands apart, as on the site
        p.drawEllipse(c, DEAD_ZONE, DEAD_ZONE)
        if self.pending == "centre" and self.segment is not None and self.pending_progress > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(blend(QColor(theme.SURFACE_HIGH), active, 0.85))
            r = (DEAD_ZONE - 3) * min(1.0, self.pending_progress)
            p.drawEllipse(c, r, r)
        p.setPen(ink if self.segment is None else white)
        if self.again:
            # The circle of the last dictation: its ◀ in the centre, above the word.
            mark = ink if self.segment is None else white
            s = QPointF(c.x(), c.y() - 16)
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(mark)
            p.drawPolygon(QPolygonF([QPointF(s.x() - 9, s.y()), QPointF(s.x() + 7, s.y() - 9),
                                     QPointF(s.x() + 7, s.y() + 9)]))
            p.restore()
            draw_label(p, QRectF(c.x() - DEAD_ZONE + 12, c.y() + 2, 2 * DEAD_ZONE - 24, 24 if self.badge > 0 else 40),
                       self.centre_name)
        else:
            # Two words ("Geschriebener Text") go on two lines; above the count when there is one.
            draw_label(p, QRectF(c.x() - DEAD_ZONE + 4, c.y() - DEAD_ZONE, 2 * DEAD_ZONE - 8,
                                 DEAD_ZONE + 8 if self.badge > 0 else 2 * DEAD_ZONE), self.centre_name)
        if self.badge > 0:
            small = QFont(font)
            small.setPointSize(9)
            small.setBold(False)
            p.setFont(small)
            p.drawText(QRectF(c.x() - DEAD_ZONE, c.y() + (26 if self.again else 10), 2 * DEAD_ZONE, 22),
                       Qt.AlignmentFlag.AlignCenter, windows_text(self.badge))
            p.setFont(font)
        # Pointer dot, clamped to the ring so it stays visible.
        dx, dy = self.vec
        d = math.hypot(dx, dy)
        if d > 0 and n:
            s = min(d, (arc_ring(len(rings) - 1)[1] if rings else RING) - 12) / d
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(white)
            p.drawEllipse(QPointF(c.x() + dx * s, c.y() + dy * s), 6, 6)
        p.end()


    def _paint_tile(self, p, c, i, step, m, chosen, font):
        """A tile: a band just outside the rim that fills while the pointer
        rests on it, and under its name how many entries it opens."""
        import theme
        r_in, r_out = REDO_EDGE, REDO_INNER              # right on the rim, in the seam before the corner
        a0, span = i * step - step / 2 + 2, step - 4             # clockwise from 12 o'clock
        outer = QRectF(c.x() - r_out, c.y() - r_out, 2 * r_out, 2 * r_out)
        inner = QRectF(c.x() - r_in, c.y() - r_in, 2 * r_in, 2 * r_in)

        def band(start, length, colour):
            shape = QPainterPath()
            shape.arcMoveTo(outer, 90 - start)
            shape.arcTo(outer, 90 - start, -length)
            shape.arcTo(inner, 90 - start - length, length)
            shape.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            p.drawPath(shape)
        band(a0, span, QColor(theme.LINE_CONTROL))
        if chosen and self.tile_progress > 0:
            band(a0, span * min(1.0, self.tile_progress), QColor(theme.SIGNAL))
        small = QFont(font)
        small.setPixelSize(theme.TYPE["caption"])
        small.setWeight(QFont.Weight.Normal)
        p.setFont(small)
        mid = math.radians(i * step)
        lx, ly = c.x() + math.sin(mid) * LABEL_RADIUS, c.y() - math.cos(mid) * LABEL_RADIUS
        p.setPen(QColor(theme.INK) if chosen else QColor(theme.TEXT_FAINT))
        n = sum(1 for x in m["places"] if x)
        p.drawText(QRectF(lx - 50, ly + 20, 100, 18), Qt.AlignmentFlag.AlignCenter, f"{n} ›")

    def _paint_redo(self, p, c):
        """The corner of the last dictation: bottom right in the square
        around the circle, one seam away from it, its stroke inside the
        square. It fills from the circle into the corner while the pointer
        rests on it."""
        import theme
        o = REDO_EDGE - SEAM / 2                     # its path: so the stroke ends on the square
        inner = REDO_INNER + SEAM / 2                # its arc's path: so the stroke starts one seam out
        tip = math.sqrt(inner * inner - o * o)       # where the arc meets the square's sides
        a0 = math.degrees(math.atan2(tip, o))
        shape = QPainterPath()
        shape.moveTo(c.x() + o, c.y() + tip)
        shape.lineTo(c.x() + o, c.y() + o)
        shape.lineTo(c.x() + tip, c.y() + o)
        # Qt angles: 0 at 3 o'clock, counter-clockwise.
        shape.arcTo(QRectF(c.x() - inner, c.y() - inner, 2 * inner, 2 * inner), -(90 - a0), 90 - 2 * a0)
        shape.closeSubpath()
        hot = self.redo_progress is not None
        pen = QPen(QColor(theme.INK), SEAM)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        p.setBrush(QColor(theme.SURFACE_HIGH) if hot else QColor(theme.SURFACE))
        p.drawPath(shape)
        if hot and self.redo_progress > 0:
            reach = inner + (o * math.sqrt(2) - inner) * min(1.0, self.redo_progress)
            grow = QPainterPath()
            grow.addEllipse(c, reach, reach)
            p.save()
            p.setClipPath(shape.intersected(grow))
            p.fillRect(QRectF(c.x(), c.y(), REDO_EDGE, REDO_EDGE), blend(QColor(theme.SURFACE), QColor(theme.SIGNAL), 0.85))
            p.restore()
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(shape)
        # ◀ halfway between the arc and the corner: back to the last dictation.
        s = QPointF(redo_spot(QPoint(0, 0))) + c
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.INK) if hot and self.redo_progress >= 0.6 else QColor(theme.TEXT))
        p.drawPolygon(QPolygonF([QPointF(s.x() - 9, s.y()), QPointF(s.x() + 7, s.y() - 9), QPointF(s.x() + 7, s.y() + 9)]))

    def _arcs_in_corner(self) -> bool:
        """Does the place chosen show rings of arcs ("Ask your bot") towards
        the bottom right? Then they have that room, and the corner of the
        last dictation steps back."""
        n = len(self.modes)
        if not n or self.segment is None or self.segment >= n:
            return False
        rings = pieces_along(self.modes[self.segment].get("children"), self.path)
        if not rings:
            return False
        mid, span = self.segment * 360.0 / n, arc_span(n, len(rings[0]))     # clockwise from 12 o'clock
        return mid + span / 2 > 90 and mid - span / 2 < 180

    def _paint_title(self, p, c, font):
        """A tile's circle: the line past which the circle of before comes
        back, and above it the way here ("Circle › Mail")."""
        import theme
        line = QColor(theme.TEXT)
        line.setAlpha(110)
        pen = QPen(line, 1, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, RING + TILE_LEAVE, RING + TILE_LEAVE)
        text = f"{tr('Circle')} › {self.title}"
        small = QFont(font)
        small.setPixelSize(theme.TYPE["body"])
        p.setFont(small)
        w = QFontMetrics(small).horizontalAdvance(text) + 24
        box = QRectF(c.x() - w / 2, c.y() - RING - TILE_LEAVE - 34, w, 26)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.SURFACE))
        p.drawRoundedRect(box, 13, 13)
        p.setPen(QColor(theme.TEXT))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.setFont(font)

    def _on_glow(self, value):
        self._glow = float(value)
        self.update()

    def _segment_colour(self, i, active, idle):
        """The place's fill: green when chosen, on its way there while it lights up."""
        if i != self.segment:
            return idle
        if self.segment != self._lit:
            self._lit = self.segment
            self._glow = 0.0
            self._glow_anim.stop()
            self._glow_anim.start()
        return blend(idle, active, self._glow)

    def _paint_halves(self, p, c, rect, i, step, chosen, ink, white):
        """A place split in two ("Ask your bot": with or without the
        picture): a line between the halves, a camera in each, and on the
        chosen place the other half veiled."""
        up = upper_half(i, len(self.modes))
        picked = up if self.half is None else self.half
        if chosen:
            other = 1 - picked
            a0 = i * step - step / 2 + other * step / 2           # clockwise from 12 o'clock
            p.setPen(Qt.PenStyle.NoPen)
            veil = QColor(ink)
            veil.setAlpha(110)
            p.setBrush(veil)
            p.drawPie(rect, int((90 - a0) * 16), int(-step / 2 * 16))
        mid = math.radians(i * step)
        line = QColor(ink if chosen else white)
        line.setAlpha(200 if chosen else 70)
        p.setPen(QPen(line, 1))
        p.drawLine(QPointF(c.x() + math.sin(mid) * DEAD_ZONE, c.y() - math.cos(mid) * DEAD_ZONE),
                   QPointF(c.x() + math.sin(mid) * RING, c.y() - math.cos(mid) * RING))
        for h in (0, 1):
            a = math.radians(i * step + (h * 2 - 1) * step / 4)
            pos = QPointF(c.x() + math.sin(a) * (RING - 24), c.y() - math.cos(a) * (RING - 24))
            color = ink if chosen else white
            if chosen and h != picked:
                color = QColor(ink)
                color.setAlpha(120)
            draw_camera(p, pos, color, crossed=(h != up))


PILL_H = 34            # height of the pill
PILL_OFFSET = (18, 14)  # from the click to the pill's top left: beside the pointer, not under it
PILL_DWELL = 0.35     # seconds the pointer rests on the pill before the circle opens again


class PillOverlay(QWidget):
    """The circle folded small while windows are clicked: a red dot that
    breathes (it is recording), the mode the release will take, and the
    number of windows double-clicked. Never takes focus or clicks."""

    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.WindowTransparentForInput)
        if core.IS_LINUX:
            flags |= Qt.WindowType.X11BypassWindowManagerHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # macOS hides a tool window whenever another program is in front, which is
        # always so while dictating: this one stays.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.label = ""
        self.windows = 0
        self.sign = None                 # "paused" / "on": the short sign of a pause (show_sign)
        self.anchor = QPoint()           # the click the pill sits beside
        self._pulse = 1.0
        self._pulse_anim = QVariantAnimation(self)
        self._pulse_anim.setDuration(1200)
        self._pulse_anim.setStartValue(1.0)
        self._pulse_anim.setKeyValueAt(0.5, 0.35)
        self._pulse_anim.setEndValue(1.0)
        self._pulse_anim.setLoopCount(-1)
        self._pulse_anim.valueChanged.connect(self._on_pulse)

    def _font(self):
        import theme
        font = QFont(theme.heading_family() or QFont().family())
        font.setPixelSize(theme.TYPE["body"])
        font.setWeight(QFont.Weight.Bold)
        return font

    def text(self):
        if self.windows > 0:
            return f"{self.label} · {windows_text(self.windows)}"
        return self.label

    def show_at(self, label, windows, anchor: QPoint):
        """Show the pill beside anchor (the click), inside the screen."""
        self.sign = None
        self.anchor = QPoint(anchor)
        self.set_text(label, windows)
        if self._pulse_anim.state() != QVariantAnimation.State.Running:
            self._pulse_anim.start()
        self.show()
        self.raise_()

    def show_sign(self, label, anchor: QPoint, sign):
        """The pill as a short sign beside the pointer: red with two bars
        when Brepper pauses ("paused"), green when it goes on ("on")."""
        self._pulse_anim.stop()
        self.sign = sign
        self.anchor = QPoint(anchor)
        self.set_text(label, 0)
        self.show()
        self.raise_()

    def set_text(self, label, windows):
        self.label, self.windows = label, windows
        width = QFontMetrics(self._font()).horizontalAdvance(self.text()) + PILL_H + 18
        self.resize(width, PILL_H)
        screen = QGuiApplication.screenAt(self.anchor) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        x, y = self.anchor.x() + PILL_OFFSET[0], self.anchor.y() + PILL_OFFSET[1]
        if x + width > g.right():
            x = self.anchor.x() - PILL_OFFSET[0] - width     # left of the pointer at the right edge
        if y + PILL_H > g.bottom():
            y = self.anchor.y() - PILL_OFFSET[1] - PILL_H
        self.move(max(x, g.left()), max(y, g.top()))
        self.update()

    def hideEvent(self, event):
        self._pulse_anim.stop()
        super().hideEvent(event)

    def _on_pulse(self, value):
        self._pulse = float(value)
        self.update()

    def paintEvent(self, event):
        import theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.sign is not None:
            paused = self.sign == "paused"
            ink = QColor("#ffffff") if paused else QColor(theme.INK)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ERROR if paused else theme.SIGNAL))
            p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            p.setBrush(ink)
            cx, cy = PILL_H / 2, self.height() / 2
            if paused:
                p.drawRoundedRect(QRectF(cx - 5, cy - 6, 3.5, 12), 1, 1)
                p.drawRoundedRect(QRectF(cx + 1.5, cy - 6, 3.5, 12), 1, 1)
            else:
                p.drawPolygon(QPolygonF([QPointF(cx - 4, cy - 6), QPointF(cx + 6, cy), QPointF(cx - 4, cy + 6)]))
            p.setPen(ink)
            p.setFont(self._font())
            p.drawText(QRectF(PILL_H - 4, 0, self.width() - PILL_H, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
            p.end()
            return
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.SURFACE))
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        dot = QColor(theme.ERROR)
        dot.setAlphaF(self._pulse)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot)
        p.drawEllipse(QPointF(PILL_H / 2, self.height() / 2), 5, 5)
        p.setPen(QColor(theme.TEXT))
        p.setFont(self._font())
        p.drawText(QRectF(PILL_H - 4, 0, self.width() - PILL_H, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


# The text heard so far, in place of the circle while the pointer rests
# (gui.MainWindow._live_card_step): a square as large as the circle, the
# whole text in it, the newest words at the bottom.
CARD_SIDE = 2 * RING
CARD_STILL_S = 1.5     # the pointer rests this long: the circle gives way to the card
CARD_MOVE_PX = 12      # resting: the pointer stays within this
CARD_LEAVE_PX = 24     # the circle is back once the pointer is this far outside the card ...
CARD_LEAVE_S = 0.3     # ... for this long: a slip over the edge keeps the card
CARD_FADE_MS = 450     # new words fade in


class LiveCard(QWidget):
    """The text of the running dictation, where the circle was. Never takes
    the focus; the pointer moves over it freely (it covers no word for long)
    and the wheel scrolls it. Its head names the place the dictation goes to
    when the hotkey is let go, and the time."""

    PAD = 18
    HEAD_H = 28

    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        if core.IS_LINUX:
            flags |= Qt.WindowType.X11BypassWindowManagerHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.resize(CARD_SIDE, CARD_SIDE)
        self.text = ""
        self.place = ""          # the place the dictation goes to; "" = the centre
        self.centre_name = tr("Verbatim")   # what the centre does (centre_label)
        self.elapsed = ""
        self.edit = False        # clicked: the words open to edit at the release (EditCard)
        self.scroll = 0.0        # pixels scrolled up from the end; 0 follows the newest words
        self._fresh = len(self.text)   # where the words still fading in begin
        self._shown_h = 0.0      # height of the text last drawn
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setDuration(CARD_FADE_MS)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(lambda _v: self.update())
        self._fade_from_h = 0.0  # the text's height before the new words came

    def show_at(self, centre: QPoint):
        """Show the card centred where the circle is, inside the screen."""
        screen = QGuiApplication.screenAt(centre) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        x = min(max(centre.x() - CARD_SIDE // 2, g.left()), g.right() - CARD_SIDE)
        y = min(max(centre.y() - CARD_SIDE // 2, g.top()), g.bottom() - CARD_SIDE)
        self.move(x, y)
        self.scroll = 0.0
        self._fresh = len(self.text)
        self.show()
        self.raise_()

    def holds(self, p: QPoint, margin: int = 0) -> bool:
        """p (screen) is on the card or within margin of it."""
        return self.isVisible() and self.geometry().adjusted(-margin, -margin, margin, margin).contains(p)

    def set_content(self, text=None, place=None, elapsed=None, edit=None):
        changed = False
        if text is not None and text != self.text:
            if self.isVisible() and text.startswith(self.text) and self.text:
                # More words: they fade in, the lines above move up to make room.
                self._fresh = len(self.text)
                self._fade_from_h = self._shown_h
                self._fade.stop()
                self._fade.start()
            else:
                self._fresh = len(text)
            grew = self._doc(text).size().height() - self._doc(self.text).size().height()
            if self.scroll > 0:
                self.scroll += max(0.0, grew)   # read further up: those lines stay where they are
            self.text = text
            changed = True
        for name, value in (("place", place), ("elapsed", elapsed), ("edit", edit)):
            if value is not None and value != getattr(self, name):
                setattr(self, name, value)
                changed = True
        if changed:
            self.update()

    def wheelEvent(self, event):
        self.scroll = max(0.0, min(self.scroll + event.angleDelta().y() / 120 * 48, self._overflow()))
        self.update()
        event.accept()

    def _area(self) -> QRectF:
        pad, w = self.PAD, self.width() - 2 * self.PAD
        top = pad + self.HEAD_H + 10
        foot_top = self.height() - pad - self._foot_h()
        return QRectF(pad, top, w, foot_top - 10 - top)

    def _foot_h(self):
        f = QFont()
        f.setPixelSize(_type("caption"))
        return QFontMetrics(f).height() + 4

    def _doc(self, text, fresh_alpha=1.0, fresh_from=None):
        """The text laid out to the card's width; the words from fresh_from
        on drawn at fresh_alpha (fading in)."""
        from PyQt6.QtGui import QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument
        import theme
        doc = QTextDocument()
        font = QFont()
        font.setPixelSize(_type("lead"))
        doc.setDefaultFont(font)
        doc.setDocumentMargin(0)
        doc.setTextWidth(self._area().width())
        doc.setPlainText(text)
        cur = QTextCursor(doc)
        cur.select(QTextCursor.SelectionType.Document)
        block = QTextBlockFormat()
        block.setLineHeight(130.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cur.mergeBlockFormat(block)
        ink = QTextCharFormat()
        ink.setForeground(QColor(theme.TEXT))
        cur.mergeCharFormat(ink)
        if fresh_from is not None and fresh_from < len(text) and fresh_alpha < 1.0:
            c = QColor(theme.TEXT)
            c.setAlphaF(max(0.0, fresh_alpha))
            cur.setPosition(fresh_from)
            cur.setPosition(len(text), QTextCursor.MoveMode.KeepAnchor)
            faded = QTextCharFormat()
            faded.setForeground(c)
            cur.mergeCharFormat(faded)
        return doc

    def _overflow(self) -> float:
        return max(0.0, self._doc(self.text).size().height() - self._area().height())

    def paintEvent(self, event):
        import theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        ground = QColor(theme.SURFACE)
        ground.setAlpha(245)
        p.setPen(QPen(QColor(theme.SIGNAL), 2) if self.edit else QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(ground)
        p.drawRoundedRect(box, 18, 18)
        pad, w = self.PAD, self.width() - 2 * self.PAD
        head = QFont(theme.heading_family() or QFont().family())
        head.setPixelSize(_type("body"))
        head.setWeight(QFont.Weight.Bold)
        small = QFont()
        small.setPixelSize(_type("caption"))
        # Head: the red dot (it records), the place as a chip, the time.
        cy = pad + self.HEAD_H / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ERROR))
        p.drawEllipse(QPointF(pad + 5, cy), 5, 5)
        p.setFont(head)
        label = self.place or self.centre_name
        chip_w = QFontMetrics(head).horizontalAdvance(label) + 22
        chip = QRectF(pad + 18, cy - 12, min(chip_w, w - 80), 24)
        p.setBrush(QColor(theme.SIGNAL if self.place else theme.SURFACE_HIGH))
        p.drawRoundedRect(chip, 12, 12)
        p.setPen(QColor(theme.INK if self.place else theme.TEXT))
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, label)
        p.setFont(small)
        p.setPen(QColor(theme.TEXT_FAINT))
        p.drawText(QRectF(pad, cy - 12, w, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   self.elapsed)
        # Foot: how to get the circle back, scroll, or throw it all away.
        foot = QRectF(pad, self.height() - pad - self._foot_h(), w, self._foot_h())
        p.drawText(foot, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   tr("Let go: edit the text · Esc: discard") if self.edit
                   else tr("Out: the circle · Wheel: scroll · Esc: discard"))
        # The text: all of it, its end in view unless scrolled up. New words
        # fade in while the lines above glide up to make room.
        area = self._area()
        t = float(self._fade.currentValue()) if self._fade.state() == QVariantAnimation.State.Running else 1.0
        doc = self._doc(self.text, t, self._fresh)
        need = doc.size().height()
        self._shown_h = need
        self.scroll = min(self.scroll, max(0.0, need - area.height()))
        rise = 0.0
        if t < 1.0 and self.scroll == 0:
            rise = (need - max(self._fade_from_h, area.height())) * (1.0 - t) if need > area.height() else 0.0
        top = area.top() - max(0.0, need - area.height()) + self.scroll + max(0.0, rise)
        p.save()
        p.setClipRect(area)
        p.translate(area.left(), top)
        doc.drawContents(p)
        p.restore()
        solid, clear = QColor(theme.SURFACE), QColor(theme.SURFACE)
        clear.setAlpha(0)
        if top < area.top() - 1:                      # more above
            fade = QLinearGradient(0, area.top(), 0, area.top() + 28)
            fade.setColorAt(0, solid)
            fade.setColorAt(1, clear)
            p.fillRect(QRectF(area.left(), area.top(), w, 28), fade)
        if self.scroll > 0:                           # more below
            fade = QLinearGradient(0, area.bottom() - 28, 0, area.bottom())
            fade.setColorAt(0, clear)
            fade.setColorAt(1, solid)
            p.fillRect(QRectF(area.left(), area.bottom() - 28, w, 28), fade)
        if need > area.height():                      # where in the text the view is
            bar_h = max(24.0, area.height() * area.height() / need)
            span = area.height() - bar_h
            y = area.top() + span * (1.0 - self.scroll / max(1.0, need - area.height()))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.LINE_STRONG))
            p.drawRoundedRect(QRectF(self.width() - pad / 2 - 2, y, 3, bar_h), 1.5, 1.5)
        p.end()


class EditCard(QWidget):
    """The words of a take whose LiveCard was clicked, to edit before they
    go on (gui.MainWindow._on_edit_take): where the card was, wider, with
    the focus. Enter sends them (sent), Shift+Enter starts a new line,
    Escape throws them away (discarded)."""

    sent = pyqtSignal(str)
    discarded = pyqtSignal()
    PAD = LiveCard.PAD
    HEAD_H = LiveCard.HEAD_H
    WIDTH = int(CARD_SIDE * 1.5)

    def __init__(self):
        import theme
        from PyQt6.QtWidgets import QFrame, QPlainTextEdit
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.place = ""
        self.centre_name = tr("Verbatim")
        self.edit = QPlainTextEdit(self)
        self.edit.setFrameShape(QFrame.Shape.NoFrame)
        font = QFont()
        font.setPixelSize(_type("lead"))
        self.edit.setFont(font)
        self.edit.setStyleSheet(
            f"QPlainTextEdit {{ background: transparent; color: {theme.TEXT}; "
            f"selection-background-color: {theme.SIGNAL}; selection-color: {theme.INK}; }}"
            f"QScrollBar:vertical {{ width: 6px; background: transparent; margin: 0; }}"
            f"QScrollBar::handle:vertical {{ background: {theme.LINE_STRONG}; border-radius: 3px; min-height: 24px; }}"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }")
        self.edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.edit.installEventFilter(self)
        self.resize(self.WIDTH, CARD_SIDE)

    def open(self, text: str, place: str, centre_name: str, spot: QPoint):
        """Show the words with the cursor at their end, the card's top left
        at spot (where the LiveCard was), inside the screen."""
        from PyQt6.QtGui import QTextCursor
        self.place, self.centre_name = place, centre_name
        self.edit.setPlainText(text)
        self.edit.moveCursor(QTextCursor.MoveOperation.End)
        screen = QGuiApplication.screenAt(spot) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        doc_h = self.edit.fontMetrics().lineSpacing() * max(3, self._lines(text)) + 12
        h = int(min(max(CARD_SIDE, self._chrome_h() + doc_h), g.height() * 0.7))
        self.resize(self.WIDTH, h)
        x = min(max(spot.x(), g.left()), g.right() - self.WIDTH)
        y = min(max(spot.y(), g.top()), g.bottom() - h)
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.edit.setFocus()

    def _lines(self, text):
        fm = self.edit.fontMetrics()
        width = self.WIDTH - 2 * self.PAD - 8
        return sum(max(1, math.ceil(fm.horizontalAdvance(line) / width)) for line in (text or "").split("\n"))

    def _foot_h(self):
        f = QFont()
        f.setPixelSize(_type("caption"))
        return QFontMetrics(f).height() + 4

    def _chrome_h(self):
        return 2 * self.PAD + self.HEAD_H + 20 + self._foot_h()

    def resizeEvent(self, event):
        pad = self.PAD
        top = pad + self.HEAD_H + 10
        self.edit.setGeometry(pad - 4, top, self.width() - 2 * pad + 8,
                              self.height() - top - pad - self._foot_h() - 10)
        super().resizeEvent(event)

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if obj is self.edit and event.type() == QEvent.Type.KeyPress:
            key, shift = event.key(), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not shift:
                text = self.edit.toPlainText()
                self.hide()
                self.sent.emit(text)
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                self.discarded.emit()
                return True
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        import theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        ground = QColor(theme.SURFACE)
        ground.setAlpha(250)
        p.setPen(QPen(QColor(theme.SIGNAL), 2))
        p.setBrush(ground)
        p.drawRoundedRect(box, 18, 18)
        pad, w = self.PAD, self.width() - 2 * self.PAD
        head = QFont(theme.heading_family() or QFont().family())
        head.setPixelSize(_type("body"))
        head.setWeight(QFont.Weight.Bold)
        small = QFont()
        small.setPixelSize(_type("caption"))
        cy = pad + self.HEAD_H / 2
        p.setFont(head)
        label = self.place or self.centre_name
        chip_w = QFontMetrics(head).horizontalAdvance(label) + 22
        chip = QRectF(pad, cy - 12, min(chip_w, w - 80), 24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SIGNAL if self.place else theme.SURFACE_HIGH))
        p.drawRoundedRect(chip, 12, 12)
        p.setPen(QColor(theme.INK if self.place else theme.TEXT))
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, label)
        p.setFont(small)
        p.setPen(QColor(theme.TEXT_FAINT))
        p.drawText(QRectF(pad, cy - 12, w, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   tr("Edit"))
        foot = QRectF(pad, self.height() - pad - self._foot_h(), w, self._foot_h())
        p.drawText(foot, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   tr("Enter: send · Shift+Enter: new line · Esc: discard"))
        p.end()


def _type(name):
    import theme
    return theme.TYPE[name]


class RingEditor(QWidget):
    """The circle as the pie menu shows it, and below it everything that can
    sit on it. Drag an entry onto a place; from one place to another the two
    swap; off the circle the place becomes empty. A click on a tile shows
    its circle instead (open_tile), filled the same way; show_tile(None)
    goes back."""

    R, DEAD, CHIP_H, GAP = 128, 42, 30, 8
    # Wide enough, the circle stands on the left and the entries on the right,
    # in groups: each under the square button that adds to it, the built-in
    # ones last. Narrow, the entries come below the circle.
    GROUPS = ("own", "tile", "skill", "webhook", "builtin")
    COL_GAP, PALETTE_MIN = 48, 380
    changed = pyqtSignal()       # the places changed (a drop, a reset, other modes)
    picked = pyqtSignal(str)     # an entry clicked (not dragged): its id, to show what it does
    view_changed = pyqtSignal()  # a tile's circle shown, or the circle again

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.modes = modes_for(cfg)
        self.tiles = [dict(t, slots=list(t["slots"])) for t in tiles_for(cfg)]
        self.open_tile = None       # the name of the tile whose circle is shown
        self.centre_name = centre_label(cfg)   # Settings > Circle > Centre, as chosen there
        self._slots = slot_ids(cfg, self.modes)
        self.R = self._radius()
        self.touched = isinstance(cfg.get("pie_slots"), list) and any(cfg.get("pie_slots"))
        self.drag = None            # (id, place it came from or -1)
        self.pos = QPointF()
        self.press_at = QPointF()
        self.selected = ""          # the entry whose details show below the circle
        self.chips = []             # (QRectF, entry)
        self._heads = {}            # group -> the button that adds to it (set_group_heads)
        self._hints = {}            # group -> a few words after its button
        self._under = None          # under the circle: how it works, Reset (set_under_ring)
        self._ring_c = QPointF(self.R + 8, self.R + 8)
        self._hint_at = []          # (QPointF, text) painted after the buttons
        self._none_at = None        # where "nothing matches" is painted
        self.search = QLineEdit(self)
        self.search.setPlaceholderText(tr("Search entries …"))
        self.search.setClearButtonEnabled(True)
        try:
            import theme
            self.search.addAction(theme.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        except Exception:  # noqa: BLE001
            pass
        self.search.textChanged.connect(lambda _: (self._layout(), self.update()))
        self._builtin_label = QLabel(tr("Built in").upper(), self)
        self._builtin_label.setStyleSheet("letter-spacing: 1px; font-size: 12px; color: #8A91A3;")
        self.setMouseTracking(True)
        self.setMinimumWidth(420)
        self._layout()

    # -- data -----------------------------------------------------------------
    def _tile(self, name=None):
        name = self.open_tile if name is None else name
        return next((t for t in self.tiles if t["name"] == name), None) if name else None

    @property
    def slots(self):
        """The places shown: the open tile's, else the circle's."""
        tile = self._tile()
        return tile["slots"] if tile else self._slots

    @slots.setter
    def slots(self, ids):
        tile = self._tile()
        if tile:
            tile["slots"] = list(ids)
        else:
            self._slots = list(ids)

    def placed(self, entry_id) -> bool:
        """Does the entry sit on the circle or in a tile?"""
        return entry_id in self._slots or any(entry_id in t["slots"] for t in self.tiles)

    def show_tile(self, name):
        """Show a tile's circle (name), or the circle again (None)."""
        self.open_tile = name if self._tile(name) else None
        self.R = self._radius()
        self._layout()
        self.update()
        self.view_changed.emit()

    def add_tile(self, name) -> str:
        """A new, empty tile, on the first empty place of the circle if there is one."""
        self.tiles.append({"name": name, "count": 6, "slots": [""] * 6})
        entry_id = tile_id(name)
        if "" in self._slots:
            self._slots[self._slots.index("")] = entry_id
        self.touched = True
        self._layout()
        self.update()
        self.changed.emit()
        return entry_id

    def remove_tile(self, name):
        """The tile goes, and its place on the circle is empty; what was in it stays in the list."""
        self.tiles = [t for t in self.tiles if t["name"] != name]
        self._slots = ["" if x == tile_id(name) else x for x in self._slots]
        self.touched = True
        if self.open_tile == name:
            self.show_tile(None)
        self._layout()
        self.update()
        self.changed.emit()

    def rename_tile(self, old, new):
        tile = self._tile(old)
        if tile is None:
            return
        tile["name"] = new
        self._slots = [tile_id(new) if x == tile_id(old) else x for x in self._slots]
        if self.open_tile == old:
            self.open_tile = new
        if self.selected == tile_id(old):
            self.selected = tile_id(new)
        self._layout()
        self.update()
        self.view_changed.emit()

    def tiles_out(self) -> list:
        """What to save as pie_tiles."""
        return [{"name": t["name"], "count": t["count"], "slots": list(t["slots"])} for t in self.tiles]

    def shown_count(self) -> int:
        """Places of what is shown: the open tile, else the circle."""
        tile = self._tile()
        return tile["count"] if tile else place_count(self.cfg)

    def set_modes(self, modes):
        """The mode list was edited: an untouched circle follows it."""
        self.modes = [m for m in modes if (m.get("name") or "").strip()]
        if not self.touched:
            self._slots = default_slots(self.cfg, self.modes)
        self._normalise()
        self._layout()
        self.update()
        self.changed.emit()

    def _radius(self):
        return {4: 128, 6: 146, 8: 164}.get(self.shown_count(), 128)

    def rename(self, old_id, new_id):
        """A mode got a new name (new_id) or was removed (""): on the circle and in every tile."""
        if old_id in self._slots:
            self._slots = [new_id if x == old_id else x for x in self._slots]
            self.touched = True
        for tile in self.tiles:
            tile["slots"] = [new_id if x == old_id else x for x in tile["slots"]]
        if self.selected == old_id:
            self.selected = new_id

    def swap_centre(self, writes: bool):
        """The centre turned to written text: "Written text" on the circle
        gives its place to "Verbatim", so as spoken stays one move away;
        turned back, the other way round. Only when the other one is on no
        place yet."""
        old, new = (CLEAN_ID, VERBATIM_ID) if writes else (VERBATIM_ID, CLEAN_ID)
        if old in self._slots and not self.placed(new):
            self.rename(old, new)
            self.update()
            self.changed.emit()

    def place(self, entry_id):
        """A new entry goes onto the first empty place, if there is one."""
        if entry_id not in self.slots and "" in self.slots:
            self.slots[self.slots.index("")] = entry_id
            self.touched = True
            self.update()
            self.changed.emit()

    def put(self, entry_id, place):
        """entry_id onto a place of the circle, as if dropped there; the
        circle's, also while a tile is shown."""
        self._slots = drop(self._slots, entry_id, place)
        self.touched = True
        self.update()
        self.changed.emit()

    def circle_places(self) -> list:
        """The circle's places as entries (circle_places), also while a tile is shown."""
        return circle_places(dict(self.cfg, pie_tiles=self.tiles), self._slots, self.modes)

    def set_count(self, n):
        """4, 6 or 8 places, of the open tile or of the circle. A circle
        arranged by hand keeps what it can."""
        tile = self._tile()
        if tile:
            tile["count"] = n
            tile["slots"] = fit_slots(tile["slots"], n)
            self.R = self._radius()
            self._layout()
            self.update()
            self.changed.emit()
            return
        self.cfg = dict(self.cfg, pie_count=n)
        self.R = self._radius()
        self._layout()
        if self.touched:
            self._slots = fit_slots(self._slots, place_count(self.cfg))
        else:
            self._slots = default_slots(self.cfg, self.modes)
        self._normalise()
        self.update()
        self.changed.emit()

    def count(self) -> int:
        return place_count(self.cfg)

    def _normalise(self):
        """ "Ask without picture" sits next to "Ask your bot" when it has two
        places, and nowhere when it has one."""
        s = self._slots
        if not two_ask_places(self.cfg):
            self._slots = ["" if x == ASK_NOPIC_ID else x for x in s]
        elif ASK_ID in s and ASK_NOPIC_ID not in s:
            beside = (s.index(ASK_ID) - 1) % len(s)
            if not s[beside]:
                s[beside] = ASK_NOPIC_ID
            elif "" in s:
                s[s.index("")] = ASK_NOPIC_ID

    def waiting_ask(self) -> bool:
        """ "Ask your bot" sits on the circle, but no agent is set up yet."""
        return self.placed(ASK_ID) and bool(ask_entry(self.cfg).get("setup"))

    def slot_ids(self):
        """What to save: None while the user never changed the circle."""
        return list(self._slots) if self.touched else None

    def reset(self):
        """The circle as it comes; the tiles stay, off the circle."""
        self.touched = False
        self._slots = default_slots(self.cfg, self.modes)
        self._normalise()
        if self.open_tile:
            self.show_tile(None)
        self._layout()
        self.update()
        self.changed.emit()

    def _entries(self):
        """What can be put on the places shown; a tile never into a tile."""
        entries = catalog(dict(self.cfg, pie_tiles=self.tiles), self.modes)
        return [e for e in entries if not e.get("tile")] if self.open_tile else entries

    @staticmethod
    def _chip_text(e):
        return f"{e['name']} ›" if e.get("tile") else e["name"]

    @staticmethod
    def group_of(e) -> str:
        """Which group an entry is listed in: own entries (the modes, also
        the ones Brepper brings), tiles, skills, webhooks, built in."""
        if e.get("tile"):
            return "tile"
        if e.get("skill"):
            return "skill"
        if e.get("target") == "webhook":
            return "webhook"
        return "own" if e["id"].startswith("mode:") else "builtin"

    def set_group_heads(self, heads, hints=None):
        """The buttons that add to a group ({group: button}), shown on top of
        it, and a few words after them ({group: text})."""
        self._heads = dict(heads)
        self._hints = dict(hints or {})
        for b in self._heads.values():
            b.setParent(self)
            b.show()
        self._layout()

    def set_under_ring(self, widget):
        """What stands under the circle (how it works, Reset)."""
        self._under = widget
        widget.setParent(self)
        widget.show()
        self._layout()

    # -- geometry ---------------------------------------------------------------
    def _centre(self):
        return self._ring_c

    def _two_columns(self) -> bool:
        return self.width() >= 2 * self.R + 16 + self.COL_GAP + self.PALETTE_MIN

    def _layout(self):
        W = max(self.width(), 420)
        ring_w = 2 * self.R + 16
        two = self._two_columns()
        self._ring_c = QPointF(self.R + 2 if two else W / 2, self.R + 8)     # on the left: flush with the text
        y_ring = 2 * self.R + 16
        if self._under is not None:
            uw = ring_w + 24 if two else W
            uh = self._under.heightForWidth(uw) if self._under.hasHeightForWidth() else -1
            uh = uh if uh > 0 else self._under.sizeHint().height()
            self._under.setGeometry(0, y_ring + 18, uw, uh)
            y_ring += 18 + uh
        px, pw = (ring_w + self.COL_GAP, W - ring_w - self.COL_GAP) if two else (0, W)
        y = 0 if two else y_ring + 26
        self.search.setGeometry(px, y, pw, max(self.search.sizeHint().height(), 36))
        y += self.search.height() + 22
        fm = self.fontMetrics()
        wanted = self.search.text().strip().casefold()
        entries = [e for e in self._entries() if not wanted or wanted in e["name"].casefold()]
        self.chips, self._hint_at, self._none_at = [], [], None
        for group in self.GROUPS:
            mine = [e for e in entries if self.group_of(e) == group]
            head = self._builtin_label if group == "builtin" else self._heads.get(group)
            # A tile holds no tile; while searching, a group without a match goes.
            hide = (group == "tile" and self.open_tile) or ((wanted or group == "builtin") and not mine)
            if head is not None:
                head.setVisible(not hide)
            if hide or (head is None and not mine):
                continue
            if head is not None:
                head.adjustSize()
                head.move(int(px), int(y))
                if self._hints.get(group):
                    self._hint_at.append((QPointF(px + head.width() + 12, y + head.height() / 2), self._hints[group]))
                y += head.height() + 10
            x = px
            for e in mine:
                w = fm.horizontalAdvance(self._chip_text(e)) + 28
                if x > px and x + w > px + pw:
                    x, y = px, y + self.CHIP_H + self.GAP
                self.chips.append((QRectF(x, y, w, self.CHIP_H), e))
                x += w + self.GAP
            y += (self.CHIP_H if mine else -10) + 24
        if wanted and not entries:
            self._none_at = QPointF(px, y + 4)
            y += 30
        self.setFixedHeight(int(max(y, y_ring if two else 0) + 4))

    def resizeEvent(self, event):
        self._layout()

    def _place_at(self, p):
        d = p - self._centre()
        if math.hypot(d.x(), d.y()) > self.R + 14:
            return None
        return segment_for(d.x(), d.y(), len(self.slots)) if math.hypot(d.x(), d.y()) >= self.DEAD else None

    # -- mouse ------------------------------------------------------------------
    def mousePressEvent(self, event):
        p = event.position()
        place = self._place_at(p)
        if place is not None and self.slots[place]:
            self.drag = (self.slots[place], place)
        else:
            hit = [e for r, e in self.chips if r.contains(p)]
            self.drag = (hit[0]["id"], -1) if hit else None
        self.pos = self.press_at = p
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag:
            self.pos = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        if not self.drag:
            return
        item, origin = self.drag
        self.drag = None
        p = event.position()
        if (p - self.press_at).manhattanLength() < 6:
            # A click, not a drag: show what the entry does; a tile shows its circle too.
            self.selected = item
            if is_tile(item) and not self.open_tile:
                self.show_tile(item[len(TILE_PREFIX):])
            self.update()
            self.picked.emit(item)
            return
        place = self._place_at(p)
        d = p - self._centre()
        if place is not None:
            self.slots = drop(self.slots, item, place)
            self.touched = True
        elif origin >= 0 and math.hypot(d.x(), d.y()) > self.R + 14:
            self.slots = drop(self.slots, "", origin)
            self.touched = True
        self.update()
        self.changed.emit()

    # -- picture ----------------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        import theme
        active, idle = QColor(theme.SIGNAL), QColor(theme.SURFACE)
        edge = QPen(QColor(theme.INK), 4)
        white, ink, faint = QColor(theme.TEXT), QColor(theme.INK), QColor(theme.TEXT_FAINT)
        by_id = {e["id"]: e for e in self._entries()}
        c = self._centre()
        n = len(self.slots)
        target = self._place_at(self.pos) if self.drag else None
        rect = QRectF(c.x() - self.R, c.y() - self.R, 2 * self.R, 2 * self.R)
        font = QFont(theme.heading_family() or self.font().family())
        font.setPixelSize(theme.TYPE["body"] + 1)
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, self.R + 1.5, self.R + 1.5)
        step = 360.0 / n
        for i, item_id in enumerate(self.slots):
            p.setBrush(active if i == target else idle)
            p.setPen(edge)
            p.drawPie(rect, int((90 - i * step + step / 2) * 16), int(-step * 16))
            entry = by_id.get(item_id)
            moving = self.drag is not None and self.drag[1] == i
            label = "" if moving else (self._chip_text(entry) if entry else tr("empty"))
            mid = math.radians(i * step)
            r = (self.DEAD + self.R) / 2
            lx, ly = c.x() + math.sin(mid) * r, c.y() - math.cos(mid) * r
            p.setPen(ink if i == target else (white if entry and not entry.get("setup") else faint))
            # Left and right the ring is narrow: there long names wrap or shrink.
            w = label_width(n, r, 150, self.R - self.DEAD - 4 if abs(math.sin(mid)) > 0.5 else None)
            draw_label(p, QRectF(lx - w / 2, ly - 22, w, 44), label)
            p.setFont(font)
        p.setBrush(QColor(theme.SURFACE_HIGH))
        p.setPen(QPen(QColor(theme.INK), 6))
        p.drawEllipse(c, self.DEAD, self.DEAD)
        p.setPen(white)
        draw_label(p, QRectF(c.x() - self.DEAD + 3, c.y() - self.DEAD, 2 * self.DEAD - 6, 2 * self.DEAD),
                   self.centre_name)
        chip_font = QFont(self.font())
        small = QFont(self.font())
        small.setPixelSize(12)
        p.setFont(small)
        p.setPen(faint)
        for at, text in self._hint_at:
            p.drawText(QRectF(at.x(), at.y() - 10, 400, 20), Qt.AlignmentFlag.AlignVCenter, text)
        if self._none_at is not None:
            p.setFont(chip_font)
            p.drawText(QRectF(self._none_at.x(), self._none_at.y(), 400, 22), Qt.AlignmentFlag.AlignVCenter,
                       tr("No entry matches."))
        p.setFont(chip_font)
        for r, e in self.chips:
            on_ring = e["id"] in self.slots
            lifted = self.drag is not None and self.drag == (e["id"], -1)
            p.setBrush(Qt.BrushStyle.NoBrush)
            # On the circle: a line in the text colour; the green stays for the place a chip is dropped on,
            # and for the entry whose details show below.
            p.setPen(QPen(active, 2.5) if e["id"] == self.selected else
                     QPen(white if on_ring else QColor(theme.LINE_STRONG), 1.5))
            p.drawRoundedRect(r, self.CHIP_H / 2, self.CHIP_H / 2)
            p.setPen(faint if lifted else white)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._chip_text(e))
        if self.drag:
            name = by_id.get(self.drag[0], {}).get("name", "")
            w = p.fontMetrics().horizontalAdvance(name) + 26
            r = QRectF(self.pos.x() - w / 2, self.pos.y() - self.CHIP_H - 6, w, self.CHIP_H)
            p.setBrush(active)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, self.CHIP_H / 2, self.CHIP_H / 2)
            p.setPen(ink)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, name)
