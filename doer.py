"""The picture hand of "Do it": a task done by looking at a window's picture.

pc_agent.py works programs and pages by their controls. Where there are none
to read (a game, a drawing, a remote desktop, a program that draws itself),
where a thing has to be dragged or drawn, and for windows on Linux,
pc_picture.py hands over to run() here: a planner (the same model, which has
to see pictures) looks at the window and picks one step at a time; it also
finds where a thing is on the picture, and a second look with a red ring on
the place tells whether it is the right one, what stands there and what a
click there does. The mouse and the keys are moved by a hand
(screen_hand.py). On Linux Dexter-1 (dexter_bridge.py, in Dexter's own
Python) can be the hand: a small model that aims where the planner finds
nothing.

Nothing is decided here about what may be done: guard is asked before every
step that acts, with what the step says and what the planner reads at that
place, and answers with "", a reason, or the end of the task (pc_picture.py
asks pc_guard.py, and the person). A task ends after MAX_STEPS turns or
BUDGET_S seconds, when it goes round in circles, or when stopped says so.
"""
import contextlib
import json
import logging
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import requests

log = logging.getLogger("dictate")

MAX_STEPS = 25
BUDGET_S = 180.0
POINTER_TIMEOUT_S = 6.0
SETTLE_S = 0.5                 # after a step at least this long, then until the screen is calm,
SETTLE_MOST_S = 2.5            # at most this long (a page that never stops moving)
PLANNER_TIMEOUT_S = 60.0
FRAME_MAX_W = 1600
GROUND_CLICKS = True       # a click, drag or scroll the page's controls do not cover goes where the planner finds it
CLICK_VERB = re.compile(r"\s*(double[- ]?click|right[- ]?click|left[- ]?click|click|tap|press|hit|check|uncheck|tick|"
                        r"untick|toggle|select|choose|open|activate|focus)\b\s*(?:on\s+|at\s+|in\s+|into\s+)?", re.I)
NOT_A_CLICK = re.compile(r"\s*(scroll|drag|move|hover|swipe|wheel|hold|press and hold|type|write|show|find|look|wait|"
                         r"read|zoom|draw)\b", re.I)


def click_parts(instruction: str) -> tuple[str, str] | None:
    """A pointer step that is a click: (how: click, double-click or
    right-click, what to click); None for scrolls, drags, hovering. The
    planner often names only the target: that is a click too."""
    if NOT_A_CLICK.match(instruction):
        return None
    verb = CLICK_VERB.match(instruction)
    how = verb.group(1).lower() if verb else "click"
    target = (instruction[verb.end():] if verb else instruction).strip().rstrip(".") or instruction
    return how, target


SAID_REACHED = re.compile(r"\s*(?:the )?goal (?:is|shows as|was|seems)?\s*(?:already )?reached\b|\s*finish(?: now)?\s*$", re.I)  # no target either
ECHO = re.compile(r"\W*(the\s+)?(screen\s+changed|nothing\s+on\s+the\s+screen\s+changed|nothing\s+changed)\W*$", re.I)
SCROLLING = re.compile(r"\s*scroll\s+(up|down)?\b(.*)", re.I | re.S)
SCROLL_IN = re.compile(r"\b(?:in|within|inside)\s+(the\s+.+?)(?:\s+(?:until|to|so|and)\b.*)?$", re.I | re.S)
# "Scroll down the birth year list": that list, not the page
SCROLL_THE = re.compile(r"\s*(the\s+(?:(?!\b(?:to|until|so|and)\b).)*?\b(?:list|listbox|list box|box|pane|panel|menu|dropdown|"
                        r"table|sidebar|column|feed|chat|results|options))\b", re.I | re.S)
SCROLL_TICKS = 5
HOVERING = re.compile(r"\s*(?:hover|move\s+(?:the\s+)?(?:mouse|pointer|cursor))\s+(?:over|onto|to|on|above)\s+(.+)",
                      re.I | re.S)
# What to drag and where to: the words between in lower case only ("to the TO DO column" splits at the first "to"),
# never inside quotes; "from ..." after what to drag is where it is now, not part of it.
DRAGGING = re.compile(r"\s*(?:drag|move)\s+(?!(?:the\s+)?(?:mouse|pointer|cursor)\b)"
                      r"((?:\"[^\"]*\"|„[^“”]*[“”]|“[^”]*”|.)+?)\s+(?-i:onto|on to|into|to|over|on)\s+(.+)", re.I | re.S)
DRAG_FROM = re.compile(r"\s+from\s+[^\"“”]*$", re.I)
BRIDGE = Path(__file__).resolve().parent / "dexter_bridge.py"
BRIDGE_REPLY_S = 90.0
# While a new task is said, the tasks at work wait (dexter_bridge.SharedHand
# looks for this file; older than a minute it is left over and counts not).
def _run_dir() -> Path:
    """Where the tasks' shared files live: the session's runtime folder, else
    one in /tmp per user; on Windows the temp folder (no os.getuid there)."""
    if os.environ.get("XDG_RUNTIME_DIR"):
        return Path(os.environ["XDG_RUNTIME_DIR"])
    if hasattr(os, "getuid"):
        return Path(f"/tmp/brepper-{os.getuid()}")
    return Path(tempfile.gettempdir()) / "brepper"


PAUSE_FILE = _run_dir() / "brepper-do-pause"


def hand_pause(on: bool):
    try:
        if on:
            PAUSE_FILE.parent.mkdir(parents=True, exist_ok=True)
            PAUSE_FILE.touch()
        else:
            PAUSE_FILE.unlink(missing_ok=True)
    except OSError:
        pass


PAGE_TEXT_MAX = 15000
CONTROLS_MAX = 9000
CHECK_FINISH = True            # a finish the screen does not show is sent back once
# ... unless a step that cannot be taken back worked: a second look cannot see that something is gone, and the
# planner, sent back, deleted a second customer (did_for_good).
RISKY = ("none", "send", "post", "delete", "pay", "install", "share", "call", "sign in", "agree", "close", "unsure")
FOR_GOOD = re.compile(r"delete|remove|trash|l[öo]sch|entfern|endg[üu]ltig|papierkorb|\bsend|absend|abschick|verschick", re.I)
PLAN_FIRST = True              # at the start, beside the first step: a plan of all steps, the guide from step 2 on
PLAN_WAIT_S = 8.0              # step 2 waits this long at most for the plan
PLAN_MAX = 10                  # steps in a plan
REPLANS_MAX = 3                # how often the planner may lay a new plan
BATCH_MAX = 12                 # steps in one call of the steps tool (a form's fields)
BATCH_TOOLS = ("fill", "type_text", "click", "choose", "point", "press_keys")
QUICK_SETTLE_S = (0.15, 1.2)   # least and most wait after a step of a batch: quick, then the next
# a step of a batch that did not work: the rest of the batch is left out and the planner looks again
ONCE_ONLY = "this click was made just now, and the screen changed"
BATCH_FAILED = re.compile(r"-> (?:not done|failed|no such|no control|nothing)|nothing on the screen changed|"
                          r"not a tool|no control with that number", re.I)
CHECK_EACH_STEP = True         # after each step that changed the screen: is the goal reached? (a second look)
TREE_TOOLS = ("click", "fill", "choose", "find", "move")    # only with the page's controls            # of the list of the page's controls, the planner gets this much
PAYMENT_STOP = "Payment details: please enter them yourself."
ORDER_STOP = "The last click to buy or pay: please make it yourself."
ORDER = re.compile(r"zahlungspflichtig|kostenpflichtig|jetzt (kaufen|bezahlen|bestellen)|kaufen und|"
                   r"bestellung (abschicken|absenden|abschließen)|buy now|pay now|place (your |the )?order|"
                   r"complete (the |your )?(purchase|order)|confirm (the |your )?(purchase|payment)|order now",
                   re.IGNORECASE)
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")
CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")


def luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def payment_data(text: str, goal: str) -> bool:
    """Is text an account or card number the goal did not give? Then it was
    made up: never typed (the planner is told not to, this makes sure)."""
    said = re.sub(r"[\s-]", "", goal).upper()
    for found in IBAN.findall(text.upper()):
        if re.sub(r"\s", "", found) not in said:
            return True
    for found in CARD.findall(text):
        digits = re.sub(r"\D", "", found)
        if luhn(digits) and digits not in re.sub(r"\D", "", goal):
            return True
    return False          # of the page's text, read_page gives the planner this much
TRACE_KEEP = 30                # runs kept in the trace folder (do_trace)
# The planner is told after each step whether the screen changed.
NOTE_CHANGES = True

SYSTEM = """You operate this computer for the user, one step at a time, in the window you see. Call one tool per turn:
- point: one mouse action for a pointer model, always in English, short: the action and ONE target by its visible
  text or look, as the screen shows it now (e.g. Click the "Senden" button; Drag the card "Login" onto the column
  "Done"; Scroll down until "Impressum" shows). In a card, row or list entry: its title link or button, not all of
  it. It cannot type: a field to fill is type_text with into, no point. A dropdown list: click it, then type the start of the option and press enter.
- type_text: type into a field. To fill a field give into: its label as the screen shows it (e.g. "PLZ"); the field
  is clicked first, so one type_text per field and no point before it. Without into: the field with the cursor.
  replace: true when its text should go.
- press_keys: keys together, e.g. ["enter"], ["ctrl","l"].
- drag: hold the mouse button along points, each [x, y] from 0 to 1 in a listed control (number) or else the window:
  only to draw on a canvas or move a slider, one stroke per call; with a shape tool (rectangle, circle) two points,
  corner to corner. To move a card or file: point.
- read_page: get all the text of the page, to answer from more than the screen shows.
- steps: several steps at once when they are clear from this screen and need no new look in between, above all the
  fields of a form with its boxes and dropdowns (the send button may come last). They are done one after the other,
  each checked; the rest stops at the first that does not work. Use it whenever two or more such steps are next.
- risk (of point, type_text, press_keys, drag): what the step does beyond this window: none, send, post, delete, pay,
  install, share, call, sign in, agree, close; unsure when it cannot be told.
- finish: the goal is reached and visible: one short sentence on what was done. If the goal is a question or asks
  for a summary or a text: that too, as answer, short.
- give_up: it cannot be reached: why, in one short sentence.
When the page's controls are listed, use their numbers: click; fill (a field, replaces its text); choose (an option
of a dropdown); find (scroll the page or a list to a text that is not in view); move (drag a listed card onto the
place that shows a text, e.g. a column's title). Point only at what is not listed.
Finish and give_up in the language of the goal. The goal was spoken: words in it that do not fit may be
misheard; never type them. Fillers (äh, ähm), self-corrections and remarks to you (das wär's, danke) are no part of a
text to type.
After each step check the screen: the right thing, not its neighbour. Each step says whether the screen changed; a
click into a field that already has the cursor changes nothing, then type. A step that failed twice: try another way.
Do not repeat what worked; something deleted is gone from the list: that shows it worked. A target at the edge of
the window: scroll it towards the middle first. To open another
website: ctrl+l, type the address, enter. Goal reached: finish at once, do no more.
Never make up what the goal does not give: no names, addresses, account or card numbers, passwords. As soon as a
login shows or a step needs such data or payment details: give_up and say the user should do that part. Cookie banner
in the way: reject all that is not needed. Never click into Brepper's own windows; never close a browser tab or the
window."""
# Added when the user's assistant can be asked (run's ask): facts about the user come from there, not made up.
ASK_RULE = """
The user's assistant knows the user: ask_about_user for a fact about the user that the goal needs and the screen
does not show (their name, address, email, phone, birthday, a customer number), instead of giving up: one short
question in the language of the goal, asked as the user would ask it ("my", never "your"), before you fill its
fields, e.g. "Wie lautet meine Postanschrift?" (what one form needs may go in one question). One answer per
question: never ask it again.
The answer comes back in the steps: type it as it is. The answer "unknown": leave that field. Never ask for
passwords or payment details: those stay with the user."""

# At the start, asked beside the first step: the plan the later steps follow.
PLAN = """You plan how to reach a goal on this computer, in the window you see. From the screen, the page's controls
when listed, and what you know of such sites and programs, write the actions from here to the goal in order, as the
user would do them. Each action is one of:
{"tool": "type_text", "into": "<the field's label as the screen shows it>", "text": "<what to type>"}
{"tool": "point", "instruction": "Click the \\"<the words it shows>\\" button"}  (also links, boxes, tabs, entries)
{"tool": "point", "instruction": "Scroll down until \\"<words>\\" shows"}
{"tool": "press_keys", "keys": ["enter"]}
{"tool": "read_page"}  (to answer a question from the page's text)
A dropdown: point to open it, type_text the start of its option without into, press_keys enter. Screens you cannot
see yet: plan them from what such sites usually show. At most 12 actions; only what the goal asks. The goal was
spoken: words that do not fit may be misheard. Never make up names, addresses or other data the goal does not give.
A login, password or payment on the way: stop the plan before it. Answer only JSON: {"steps": [...]}"""
PLAN_ASK = """ A fact about the user the goal needs and the screen does not show (name, address, email, phone):
{"tool": "ask_about_user", "question": "..."} before the fields it fills; the plan stops there."""
# Between the actions of a plan, after one that changed the page: does the rest still fit?
CHECK_PLAN = """A plan is being followed on this computer, action by action. Look at the screen: does the rest of the
plan still fit it, and which of its actions comes next (one the screen shows done already is skipped)? Answer only
JSON: {"fits": true or false, "next": <the number of the rest's action to do next>, "reached": true when the screen
already shows the goal reached}"""
PLAN_RUN = True                # the plan's actions are done one after the other; a check only after a page changed
PLAN_TOOLS = ("type_text", "point", "press_keys", "read_page")      # what a plan run does itself; it stops at others
REPLAN_TOOL = {"type": "function", "function": {
    "name": "replan", "description": "The plan no longer fits the screen: the steps from here instead.",
    "parameters": {"type": "object", "properties": {"steps": {"type": "array", "items": {"type": "string"}}},
                   "required": ["steps"]}}}


def batch_steps(said) -> list:
    """The steps of a steps call as (tool, args), at most BATCH_MAX; those
    with a tool it does not take are left out."""
    out = []
    for x in said if isinstance(said, list) else []:
        if isinstance(x, dict) and str(x.get("tool") or "").strip() in BATCH_TOOLS:
            out.append((str(x["tool"]).strip(), {k: v for k, v in x.items() if k != "tool"}))
    return out[:BATCH_MAX]


def plan_steps(said) -> list:
    """A plan's steps as the model gave them (a list, or lines): short, at most PLAN_MAX."""
    if isinstance(said, str):
        said = said.splitlines()
    if not isinstance(said, list):
        return []
    steps = [describe(x.get("tool"), {k: v for k, v in x.items() if k != "tool"}) if isinstance(x, dict)
             else re.sub(r"^\s*(?:\d+[.)]|[-*])\s*", "", str(x)).strip()[:160] for x in said]
    return [x for x in steps if x][:PLAN_MAX]


def plan_json(text: str):
    """The plan's list from the model's answer: {"steps": [...]}, or the
    list alone, in a code block or not; None when none can be read."""
    text = re.sub(r"```(?:json)?", "", text or "")
    for m in (re.search(r"\{.*\}", text, re.S), re.search(r"\[.*\]", text, re.S)):
        if not m:
            continue
        try:
            said = json.loads(m.group(0))
        except ValueError:
            continue
        if isinstance(said, dict):
            said = said.get("steps")
        if isinstance(said, list):
            return said
    return None


def plan_actions(said) -> list:
    """A plan's actions as (tool, args), up to the first one a plan run does
    not do itself (PLAN_TOOLS); at most BATCH_MAX."""
    out = []
    for x in said if isinstance(said, list) else []:
        tool = str(x.get("tool") or "").strip() if isinstance(x, dict) else ""
        if tool not in PLAN_TOOLS:
            break
        out.append((tool, {k: v for k, v in x.items() if k != "tool"}))
    kept = []
    for i, (tool, args) in enumerate(out):        # a click into a field typed into next: typing clicks it already
        after = out[i + 1] if i + 1 < len(out) else ("", {})
        label = re.sub(r"[\s*:]+$", "", str(after[1].get("into") or "")).lower()
        if tool == "point" and after[0] == "type_text" and label and label in str(args.get("instruction") or "").lower():
            continue
        kept.append((tool, args))
    return kept[:BATCH_MAX]


def describe(tool, args: dict) -> str:
    """An action in a few words, as the planner and the check read it."""
    if tool == "type_text":
        return f"type {args.get('text', '')!r}" + (f" into {args.get('into')!r}" if args.get("into") else "")
    if tool == "point":
        return str(args.get("instruction") or "")[:160]
    if tool == "press_keys":
        return "press " + "+".join(str(k) for k in args.get("keys") or [])
    if tool == "ask_about_user":
        return f"ask the user's assistant: {args.get('question', '')!r}"
    return str(tool or "")[:40] + (f" {args}" if args else "")


def named_field(into: str, lines: list) -> int | None:
    """A field the planner names by its label that is listed exactly once: its number (else None)."""
    def plain(text):
        return re.sub(r"[\s*:]+$", "", " ".join(str(text).split())).lower()
    want = plain(into)
    if not want:
        return None
    hits = []
    for x in lines:
        m = re.match(r"\[(\d+)\] (field|textbox|searchbox|combobox|spinbutton) \"(.*?)\"", x)
        if m and plain(m.group(3)) == want:
            hits.append(int(m.group(1)))
    return hits[0] if len(hits) == 1 else None


SECRET_FIELD = re.compile(r"pass(?:wort|word)?|kennwort|\bpin\b|login|anmelde|benutzername|user ?name|"
                          r"karte|card|iban|cvc|cvv", re.I)


def given(text: str, told: str) -> bool:
    """Every word of text is in what the user gave (the goal, the
    assistant's answers): a plan run types nothing else."""
    def words(t):
        return set(re.findall(r"[\w@.+-]+", str(t).lower().replace("ß", "ss")))
    want = {w.strip(".") for w in words(text)} - {""}
    have = {w.strip(".") for w in words(told)}
    return bool(want) and want <= have


def plan_may_type(args: dict, told: str) -> bool:
    """A plan's type_text the plan run does itself: given words only, never
    into a password, login or card field."""
    return given(args.get("text") or "", told) and not SECRET_FIELD.search(str(args.get("into") or ""))


def transition(tool: str, args: dict) -> bool:
    """An action after which the page may be another: a click, or enter."""
    if tool in ("click", "fill", "choose"):
        return tool == "click"
    if tool == "point":
        return click_parts(str(args.get("instruction") or "")) is not None
    if tool == "press_keys":
        return any(str(k).lower() in ("enter", "return") for k in args.get("keys") or [])
    return False


RISK = {"type": "string", "enum": list(RISKY), "description": "what it does beyond this window"}
SAY = {"type": "string", "description": "the step for the person, in the language of the goal, at most six words"}
# Offered when the rest of a goal can be done by somebody else (run's leave).
HAND_BACK = {"type": "function", "function": {
    "name": "hand_back", "description": "What is left of the goal needs another window, a program, a page or a file "
    "opened first: somebody else does that. Only when nothing is left to do in this window.",
    "parameters": {"type": "object", "properties": {"done": {"type": "string", "description": "what was done here, short"}},
                   "required": ["done"]}}}
TOOLS = [
    {"type": "function", "function": {"name": "point", "description": "One mouse action for the pointer model.",
     "parameters": {"type": "object", "properties": {
         "instruction": {"type": "string"}, "risk": RISK, "say": SAY,
         "again": {"type": "boolean", "description": "true: the same place as the step before, on purpose"}},
                    "required": ["instruction", "risk"]}}},
    {"type": "function", "function": {"name": "type_text", "description": "Type text into a field.",
     "parameters": {"type": "object", "properties": {
         "text": {"type": "string"},
         "into": {"type": "string", "description": "the field's label: it is clicked first; none: the field with the cursor"},
         "replace": {"type": "boolean", "description": "true: what the field holds is replaced by the text"},
         "risk": RISK},
         "required": ["text"]}}},
    {"type": "function", "function": {"name": "press_keys", "description": "Press keys together.",
     "parameters": {"type": "object", "properties": {"keys": {"type": "array", "items": {"type": "string"}},
                                                      "risk": RISK}, "required": ["keys", "risk"]}}},
    {"type": "function", "function": {"name": "click", "description": "Click a listed control by its number.",
     "parameters": {"type": "object", "properties": {"number": {"type": "integer"}}, "required": ["number"]}}},
    {"type": "function", "function": {"name": "drag", "description": "Hold the button along points (0..1). With a "
                                      "shape tool (rectangle, circle): exactly two points, opposite corners.",
     "parameters": {"type": "object", "properties": {
         "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
         "number": {"type": "integer", "description": "the listed control the points are in; none: the window"},
         "shape": {"type": "string", "enum": ["circle", "square", "straight line", "other"],
                   "description": "what is drawn: a circle or square gets equal sides by itself"},
         "risk": RISK, "say": SAY},
         "required": ["points"]}}},
    {"type": "function", "function": {"name": "fill", "description": "Put text into a listed field (replaces it).",
     "parameters": {"type": "object", "properties": {"number": {"type": "integer"}, "text": {"type": "string"}},
                    "required": ["number", "text"]}}},
    {"type": "function", "function": {"name": "choose", "description": "Choose an option of a listed dropdown.",
     "parameters": {"type": "object", "properties": {"number": {"type": "integer"}, "option": {"type": "string"}},
                    "required": ["number", "option"]}}},
    {"type": "function", "function": {"name": "move", "description": "Drag a listed control onto the place with a text.",
     "parameters": {"type": "object", "properties": {"number": {"type": "integer"}, "onto": {"type": "string"}},
                    "required": ["number", "onto"]}}},
    {"type": "function", "function": {"name": "find", "description": "Scroll the page or list to a text.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "steps", "description": "Several steps at once, done and checked one after "
     "the other (e.g. all the fields of a form).",
     "parameters": {"type": "object", "properties": {"steps": {"type": "array", "items": {"type": "object", "properties": {
         "tool": {"type": "string", "enum": list(BATCH_TOOLS)}, "number": {"type": "integer"},
         "text": {"type": "string"}, "into": {"type": "string"}, "replace": {"type": "boolean"},
         "option": {"type": "string"}, "instruction": {"type": "string"},
         "keys": {"type": "array", "items": {"type": "string"}}, "risk": RISK}, "required": ["tool"]}}}, "required": ["steps"]}}},
    {"type": "function", "function": {"name": "read_page", "description": "Get all the text of the page.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "ask_about_user", "description": "Ask the user's assistant for a fact "
                                      "about the user the screen does not show.",
     "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}}},
    {"type": "function", "function": {"name": "finish", "description": "The goal is reached: what was done.",
     "parameters": {"type": "object", "properties": {"summary": {"type": "string"}, "answer": {
         "type": "string", "description": "only when the goal asks a question, a summary or a text: the answer"}},
         "required": ["summary"]}}},
    {"type": "function", "function": {"name": "give_up", "description": "The goal cannot be reached.",
     "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}}},
]

@dataclass
class Outcome:
    status: str                 # done, gave_up, stopped, stuck, limit, error; elsewhere (handed back); refused (guard)
    summary: str = ""
    steps: list = field(default_factory=list)
    seconds: float = 0.0
    answer: str = ""            # what a question as goal asked for (finish's answer)
    sure: bool = False          # done: a second look at the screen saw the goal reached too


class Halt(Exception):
    """guard ends the task: Halt(Outcome)."""

    def __init__(self, outcome):
        super().__init__(outcome.status)
        self.outcome = outcome


def uses_dexter(cfg) -> bool:
    """Linux (X11) with Dexter-1 set up: its bridge moves the mouse, and Dexter
    aims where the planner finds nothing. Optional: without it the planner
    aims alone, as on Windows."""
    return sys.platform != "win32" and bool((cfg.get("do_dexter_python") or "").strip())


def port_open(url: str, timeout: float = 0.5) -> bool:
    parsed = urlparse(url or "")
    try:
        with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=timeout):
            return True
    except OSError:
        return False


def server_command(cfg) -> list:
    """How to start Dexter's server for do_dexter_url, from the install of
    do_dexter_python ([] when there is none)."""
    python = (cfg.get("do_dexter_python") or "").strip()
    server = Path(python).parent / "dexter-server" if python else None
    if server is None or not server.is_file():
        return []
    url = urlparse((cfg.get("do_dexter_url") or "ws://127.0.0.1:8765/ws").strip())
    return [str(server), "serve", "--host", url.hostname or "127.0.0.1", "--port", str(url.port or 8765),
            "--device", (cfg.get("do_dexter_device") or "cuda:0").strip()]


class DexterServer:
    """Dexter's server, started when a task comes and none answers
    (do_dexter_autostart), stopped after idle_s without a task. Only the
    one started here is ever stopped."""
    START_S = 900.0        # the first start fetches the weights (about 1.6 GB)

    def __init__(self):
        self.proc = None
        self.last_used = 0.0
        self.lock = threading.Lock()

    def ensure(self, cfg, report=lambda text: None, log: Path | None = None):
        url = (cfg.get("do_dexter_url") or "ws://127.0.0.1:8765/ws").strip()
        self.last_used = time.monotonic()
        if port_open(url) or not cfg.get("do_dexter_autostart", True):
            return
        command = server_command(cfg)
        if not command:
            return
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                report("Starting Dexter")
                env = dict(os.environ)
                if (cfg.get("do_dexter_hf_home") or "").strip():
                    env["HF_HOME"] = cfg["do_dexter_hf_home"].strip()
                out = open(log, "ab") if log else subprocess.DEVNULL
                self.proc = subprocess.Popen(command, env=env, stdout=out, stderr=subprocess.STDOUT,
                                             stdin=subprocess.DEVNULL, start_new_session=True)
            end = time.monotonic() + self.START_S
            while not port_open(url):
                if self.proc.poll() is not None:
                    raise BridgeError(f"Dexter's server ended at the start (exit {self.proc.returncode})"
                                      + (f", see {log}" if log else ""))
                if time.monotonic() > end:
                    raise BridgeError("Dexter's server did not start in time")
                time.sleep(0.5)
        self.last_used = time.monotonic()

    def stop_if_idle(self, idle_s: float, busy: bool):
        if busy:
            self.last_used = time.monotonic()
            return
        if self.proc is not None and self.proc.poll() is None and time.monotonic() - self.last_used > idle_s:
            self.stop()

    def stop(self):
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


class Planner:
    def __init__(self, url: str, model: str, key: str = "", session=None, effort: str = ""):
        """effort: how long the model thinks before it decides a step, lays
        a plan or checks it (reasoning_effort: low, medium); "" for the
        server's own way (NInfer here: no thinking). Finding and checking a
        place never think: they must be quick."""
        self.url = url.rstrip("/") + "/chat/completions"
        self.model = model
        self.key = key
        self.http = session or requests
        self.effort = (effort or "").strip()

    def next(self, goal: str, history: list, jpeg_b64: str, page_text: str = "",
             controls: dict | None = None, note: str = "", asking: bool = False, plan: list | None = None,
             replan: bool = False, back: bool = False, reading: bool = True) -> tuple[str, dict]:
        """asking: the user's assistant can be asked (ask_about_user). plan:
        the steps planned at the start (or since), the guide; replan: the
        planner may lay a new one. back: the rest can be handed back
        (HAND_BACK). reading: read_page is offered."""
        done = "\n".join(f"{i + 1}. {h}" for i, h in enumerate(history)) or "(nothing yet)"
        planned = ""
        if plan:
            planned = ("\n\nThe plan (a guide; the steps so far show what is done):\n"
                       + "\n".join(f"{i + 1}. {x}" for i, x in enumerate(plan))
                       + "\nDo the next step of the plan that is not done yet, as the screen shows it now."
                       + (" The screen shows the plan no longer fits: replan with the steps from here." if replan else ""))
        read = f"\n\nThe text of the page (read_page):\n{page_text}" if page_text else ""
        tools = TOOLS if asking else [t for t in TOOLS if t["function"]["name"] != "ask_about_user"]
        if controls and controls.get("lines"):
            listed = "\n".join(controls["lines"])[:CONTROLS_MAX]
            below = f" (more page below: scroll for the rest)" if controls.get("below") else ""
            read += f"\n\nThe page's controls in view{below}:\n{listed}"
        else:
            tools = [t for t in tools if t["function"]["name"] not in TREE_TOOLS]
        if plan and replan:
            tools = tools + [REPLAN_TOOL]
        if back:
            tools = tools + [HAND_BACK]
        gone = (controls or {}).get("without") or ()          # what the source of this list cannot do
        if gone:
            tools = [t for t in tools if t["function"]["name"] not in gone]
        if not reading:
            tools = [t for t in tools if t["function"]["name"] != "read_page"]
        if note:
            read += (f"\n\nA second look at this screen says the goal shows as reached ({note}). If that is right, "
                     "finish now; if not, go on.")
        body = {
            "temperature": 0.2,
            "max_tokens": 400,
            "tool_choice": "required",
            "tools": tools,
            "messages": [
                {"role": "system", "content": SYSTEM + ASK_RULE if asking else SYSTEM},
                {"role": "user", "content": [
                    {"type": "text", "text": f"Goal: {goal}\n\n{calendar_hint()}\n\nSteps so far:\n{done}{planned}{read}\n\n"
                                             "The current screen "
                                             "(the goal reached on it: finish now):"},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
                ]},
            ],
        }
        if self.model:
            body["model"] = self.model
        if self.effort:
            body["reasoning_effort"] = self.effort
            body["max_tokens"] += 2000                # the thinking comes on top of the step
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        r = self.http.post(self.url, json=body, headers=headers, timeout=PLANNER_TIMEOUT_S)
        r.raise_for_status()
        message = r.json()["choices"][0]["message"]
        calls = message.get("tool_calls") or []
        if not calls:
            return "none", {"text": (message.get("content") or "")[:300]}
        call = calls[0]["function"]
        try:
            args = json.loads(call.get("arguments") or "{}")
        except ValueError:
            args = {}
        return call.get("name") or "none", args if isinstance(args, dict) else {}

    def _text(self, system: str, content, max_tokens: int = 120, think: bool = False) -> str:
        """One plain answer (no tools); keeps nothing, so it may run beside
        another call. think: with the planner's effort (thinking tokens come on top)."""
        body = {"temperature": 0, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        if self.model:
            body["model"] = self.model
        if think and self.effort:
            body["reasoning_effort"] = self.effort
            body["max_tokens"] = max_tokens + 2000
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        r = self.http.post(self.url, json=body, headers=headers, timeout=PLANNER_TIMEOUT_S)
        r.raise_for_status()
        return r.json()["choices"][0]["message"].get("content") or ""

    def plan(self, goal: str, jpeg_b64: str, controls: dict | None = None, asking: bool = False) -> dict:
        """The plan from this screen to the goal (PLAN): steps (in words) and
        actions (what a plan run does); empty when none came."""
        listed = ""
        if controls and controls.get("lines"):
            listed = "\n\nThe page's controls in view:\n" + "\n".join(controls["lines"])[:CONTROLS_MAX]
        text = self._text(PLAN + (PLAN_ASK if asking else ""), [
            {"type": "text", "text": f"Goal: {goal}\n\n{calendar_hint()}{listed}\n\nThe screen now:"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}}], max_tokens=500, think=True)
        steps = plan_json(text)
        return {"steps": plan_steps(steps), "actions": plan_actions(steps)}

    def check_plan(self, goal: str, history: list, rest: list, jpeg_b64: str) -> dict:
        """Does the rest of the plan (in words) still fit this screen: fits, next (1-based), reached."""
        done = "\n".join(f"{i + 1}. {h}" for i, h in enumerate(history[-8:])) or "(nothing yet)"
        left = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(rest))
        text = self._text(CHECK_PLAN, [
            {"type": "text", "text": f"Goal: {goal}\n\nDone so far:\n{done}\n\nThe rest of the plan:\n{left}\n\nThe screen now:"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}}], max_tokens=60, think=True)
        m = re.search(r"\{.*?\}", text, re.S)
        try:
            said = json.loads(m.group(0)) if m else {}
        except ValueError:
            said = {}
        return said if isinstance(said, dict) else {}

    def _json(self, system: str, content, max_tokens: int = 120) -> dict:
        text = self._text(system, content, max_tokens)
        self.last_text = text
        m = re.search(r"\{.*\}", text, re.S)
        try:
            said = json.loads(m.group(0)) if m else {}
        except ValueError:
            said = {}
        return said if isinstance(said, dict) else {}

    def locate(self, target: str, jpeg_b64: str) -> tuple[float, float] | None:
        """Where target is on the picture, as shares (0..1) of its width and
        height; None when it is not seen. Asked the way the model learnt it:
        a box, in thousandths of the picture."""
        box = self.box(target, jpeg_b64)
        if box is None:         # "the middle of the right box" is a point, and that is what comes: "bbox_2d": [728, 321]
            m = re.search(r'"(?:bbox|point)_2d"\s*:\s*\[\s*([\d.]+)\s*,\s*([\d.]+)\s*,?\s*\]', getattr(self, "last_text", "") or "")
            x, y = (float(m[1]), float(m[2])) if m else (-1, -1)
            return (round(x / 1000, 5), round(y / 1000, 5)) if 0 <= x <= 1000 and 0 <= y <= 1000 else None
        return round((box[0] + box[2]) / 2, 5), round((box[1] + box[3]) / 2, 5)

    def box(self, target: str, jpeg_b64: str) -> tuple | None:
        """The same with all four sides: (left, top, right, bottom)."""
        said = self._json("You find things on screenshots.", [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
            {"type": "text", "text": f'Locate {target}. Output its bbox coordinates in JSON format: {{"bbox_2d": [x1, y1, x2, y2]}}'}],
            max_tokens=120)
        box = re.search(r'"bbox_2d"\s*:\s*\[\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\]',
                        getattr(self, "last_text", "") or "")     # the first box, also from a list of them
        if not box:
            return None
        x1, y1, x2, y2 = (float(v) for v in box.groups())
        if not (0 <= x1 <= x2 <= 1000 and 0 <= y1 <= y2 <= 1000):
            return None
        return x1 / 1000, y1 / 1000, x2 / 1000, y2 / 1000

    def confirm(self, target: str, marked_jpeg_b64: str) -> bool:
        """On a screenshot with a red ring where a click would go: is that on
        target? Anything but a clear no counts as yes."""
        said = self._json("You check clicks on screenshots.", [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{marked_jpeg_b64}"}},
            {"type": "text", "text": f"The red ring marks where a click would go. It is meant for: {target}. Is the ring's "
                                     "centre on that, and not on something else (another row, another option, a "
                                     "neighbour, the browser's own tab or window buttons)? Answer only JSON: "
                                     '{"on": true or false}'}], max_tokens=20)
        return said.get("on") is not False

    def there(self, target: str, marked_jpeg_b64: str) -> dict:
        """confirm, and in the same look what the guard has to know of the
        place: on; reads: the words on what is marked; does: what a click
        there does beyond the window (RISKY); asks: the question or warning it
        answers. No usable answer counts as unsure."""
        said = self._json("You check clicks on screenshots.", [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{marked_jpeg_b64}"}},
            {"type": "text", "text": THERE.replace("{target}", target)}], max_tokens=160)
        if not isinstance(said.get("on"), bool):
            return {"on": True, "reads": "", "does": "unsure", "asks": ""}
        does = str(said.get("does") or "").strip().lower()
        return {"on": said["on"], "reads": " ".join(str(said.get("reads") or "").split())[:200],
                "does": does if does in RISKY else "unsure", "asks": " ".join(str(said.get("asks") or "").split())[:400]}

    def keys_do(self, keys: str, jpeg_b64: str) -> dict:
        """What pressing keys does in this window now: does (RISKY), asks, and
        on: what has the cursor or is marked."""
        said = self._json("You check key presses on screenshots.", [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
            {"type": "text", "text": KEYS_DO.replace("{keys}", keys)}], max_tokens=160)
        does = str(said.get("does") or "").strip().lower()
        return {"reads": " ".join(str(said.get("on") or "").split())[:200], "does": does if does in RISKY else "unsure",
                "asks": " ".join(str(said.get("asks") or "").split())[:400]}

    def reached(self, goal: str, history: list, jpeg_b64: str) -> str:
        """The goal shows as reached: a summary; else ""."""
        # the screen alone: the steps that went round in circles talk the model out of a goal that shows
        body = {"temperature": 0, "max_tokens": 120, "messages": [
            {"role": "system", "content": REACHED},
            {"role": "user", "content": [
                {"type": "text", "text": f"Goal: {goal}\n\nThe screen now:"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}}]}]}
        if self.model:
            body["model"] = self.model
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        r = self.http.post(self.url, json=body, headers=headers, timeout=PLANNER_TIMEOUT_S)
        r.raise_for_status()
        text = r.json()["choices"][0]["message"].get("content") or ""
        m = re.search(r"\{.*\}", text, re.S)
        try:
            said = json.loads(m.group(0)) if m else {}
        except ValueError:
            return ""
        return (str(said.get("summary") or "").strip() or "Done.") if said.get("reached") is True else ""


DOES = """none: it only does something inside this window (opens, selects, switches a view, a tool, a number, a key of a
calculator or a game, puts the cursor somewhere). Else one of: send, post, delete, pay, install, share, call, sign in,
agree, close (a window with work that is not saved). unsure: it cannot be told."""
THERE = """The red ring marks where a click would go. It is meant for: {target}.
on: is the ring's centre on that, and not on something else (another row, another option, a neighbour, the window's own
title buttons)? true or false.
reads: all the words of the button, entry or field the ring's centre is on, exactly as they are, also those the ring covers
or that stand beside it; a symbol: what it shows. "" if nothing.
does: what a click there does. """ + DOES + """
asks: when it belongs to a question or warning (a dialog): its words. Else "".
Answer only JSON: {"on": true, "reads": "", "does": "none", "asks": ""}"""
KEYS_DO = """The keys {keys} are about to be pressed in this window.
on: what has the cursor or is marked there, by its words. "" if nothing.
does: what the keys do then. """ + DOES + """
asks: when a question or warning (a dialog) is open: its words. Else "".
Answer only JSON: {"on": "", "does": "none", "asks": ""}"""
REACHED = """A task was being done on this computer and has stopped. Look at the screen: is the goal reached and
visible on it, all of it? Answer only JSON: {"shows": "what the screen shows that matters for the goal",
"reached": true or false, "summary": "one short sentence on what was done, in the language of the goal; a question
as goal: its answer"}.
Something was to be deleted, removed, closed or moved away: reached when it is no longer there.
Not sure: false. A question as goal: reached only if its answer is readable here."""


def calendar_hint(today=None) -> str:
    """Today and, for this month and the next two, the dates of each
    weekday: the planner reads "the second Monday next month" off it rather
    than working it out."""
    import calendar
    import datetime
    today = today or datetime.date.today()
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    lines = [f"Today is {calendar.day_name[today.weekday()]}, {today.day} {calendar.month_name[today.month]} {today.year}."]
    year, month = today.year, today.month
    for _ in range(3):
        days = calendar.monthrange(year, month)[1]
        by_day = {n: [] for n in names}
        for d in range(1, days + 1):
            by_day[names[calendar.weekday(year, month, d)]].append(str(d))
        lines.append(f"{calendar.month_name[month]} {year}: " + "; ".join(f"{n} {' '.join(v)}" for n, v in by_day.items()))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return "\n".join(lines)


def named_control(instruction: str, lines: list) -> int | None:
    """A click the planner sent to the pointer model that names, in quotes,
    exactly one listed control: its number (else None)."""
    if not re.match(r"\s*click\b", instruction, re.I):
        return None
    for quoted in re.findall(r"[\"“„']([^\"“”„']{2,80})[\"”“']", instruction):
        want = quoted.strip().lower()
        hits = [x for x in lines if re.match(r"\[\d+\] \S+ \"(.*?)\"", x)
                and re.match(r"\[\d+\] \S+ \"(.*?)\"", x).group(1).strip().lower() == want]
        if len(hits) == 1:
            return listed_number(hits[0])
    return None


def listed_number(value) -> int | None:
    """A control's number as the planner gives it: 10, "10" or "[10]"."""
    m = re.search(r"\d+", str(value if value is not None else ""))
    return int(m.group(0)) if m else None


def tree_view(tree: dict, dip: float = 1.0) -> dict:
    """page_tree.js's answer as the planner reads it (lines), and where each
    control is on the screen (points: centres, boxes: left, top, width,
    height). Positions are worked out from the browser window's place: the
    page's top left is its outer frame less the toolbars above. dip: screen
    pixels per pixel of the browser's window place (Windows at 150 %: 1.5;
    the page's own sizes come with devicePixelRatio)."""
    sx, sy, ow, oh, iw, ih = tree.get("screen") or [0, 0, 0, 0, 0, 0]
    sx, sy, ow, oh = (v * dip for v in (sx, sy, ow, oh))
    dpr = tree.get("dpr") or 1
    side = max(0, round((ow - iw * dpr) / 2))
    left, top = sx + side, sy + oh - round(ih * dpr) - side
    lines, points, boxes, css = [], {}, {}, {}
    for c in tree.get("controls", []):
        css[c["id"]] = (c["x"], c["y"])
        state = f" ({', '.join(c['state'])})" if c.get("state") else ""
        where = f" in \"{c['in']}\"" if c.get("in") else ""
        lines.append(f"[{c['id']}] {c['kind']} \"{c['name']}\"{where}{state}")
        points[c["id"]] = (round(left + c["x"] * dpr), round(top + c["y"] * dpr))
        boxes[c["id"]] = (round(left + (c["x"] - c["w"] / 2) * dpr), round(top + (c["y"] - c["h"] / 2) * dpr),
                          round(c["w"] * dpr), round(c["h"] * dpr))
    page = (left, top, round(iw * dpr), round(ih * dpr))
    return {"lines": lines, "below": tree.get("below", 0), "points": points, "boxes": boxes, "page": page,
            "title": tree.get("title", ""), "origin": (left, top, dpr), "css": css}


def inside(page, area, slack: int = 60) -> bool:
    """The page (left, top, width, height) lies in the window's area."""
    if not page or not area:
        return False
    px, py, pw, ph = page
    ax, ay, aw, ah = area
    return px >= ax - slack and py >= ay - slack and px + pw <= ax + aw + slack and py + ph <= ay + ah + slack


class TreeHand:
    """A hand (Bridge) that also knows the controls of the page in the
    window, from a browser: source.request(op, **args) -> dict, as
    browser_link.BrowserLink (the extension) gives it. A click on a control
    is a real click right on it; the tree is used only while the browser's
    page lies in the task's window."""

    def __init__(self, hand, source):
        self.hand, self.source = hand, source
        self.pointer_model = getattr(hand, "pointer_model", True)
        self.area = None
        self.dip = 1.0            # screen pixels per pixel of the browser's window place (hand's "open")
        self.opened: dict = {}    # the hand's answer to open (the trace keeps it)
        self.view: dict = {}
        self.offset = None        # (dx, dy): how far the sums are off on this screen, from the first click
        self._why = None          # why the page's controls were last left out (logged once per reason)

    def _ask(self, op: str, **args) -> dict:
        """A request to the extension about the page in this task's window.
        The window's place goes along: with two browser windows open the
        extension takes the one there, not the one last in front."""
        if self.area:
            args.setdefault("area", list(self.area))
            args.setdefault("dip", self.dip)
        return self.source.request(op, **args)

    def _at(self, number: int, wait: float):
        """Where control number is on the screen, corrected by the offset;
        the first time the pointer goes there and the page says where it
        sees it (browser frame shadows, zoom and scaling all come out)."""
        at = self.view.get("points", {}).get(number)
        if at is None:
            return None
        if self.offset is None:
            self.offset = (0, 0)
            try:
                self._ask("pointer_reset")
                self.hand.call("hover_at", wait, x=at[0], y=at[1])
                seen = self._ask("pointer").get("at")
                if seen:
                    want, dpr = self.view["css"][number], self.view["origin"][2]
                    dx, dy = round((want[0] - seen["x"]) * dpr), round((want[1] - seen["y"]) * dpr)
                    if abs(dx) < 400 and abs(dy) < 400:
                        self.offset = (dx, dy)
            except Exception:  # noqa: BLE001 - not measured: the sums as they are
                pass
        return at[0] + self.offset[0], at[1] + self.offset[1]

    def call(self, op: str, wait: float = BRIDGE_REPLY_S, **args) -> dict:
        if "number" in args:
            args["number"] = listed_number(args["number"])
            if args["number"] is None and op != "drag":
                return {"how": "no such control"}
        try:
            return self._call(op, wait, **args)
        except (TypeError, ValueError, KeyError) as e:      # odd arguments from the planner: a failed step, no crash
            return {"how": f"failed ({str(e)[:80]})"}

    def _call(self, op: str, wait: float = BRIDGE_REPLY_S, **args) -> dict:
        if op == "open":
            out = self.hand.call(op, wait, **args)
            self.area = out.get("area")
            self.dip = float(out.get("dip") or 1.0)
            self.opened = out
            return out
        if op == "controls":
            return self._controls()
        if op == "click_control":
            at = self._at(int(args["number"]), wait)
            return self.hand.call("click_at", wait, x=at[0], y=at[1]) if at else {"how": "no such control"}
        if op in ("choose", "find"):
            how = self._ask(op, **args).get("how")
            return {"how": how or "the browser did not answer"}
        if op == "move":
            start = self._at(int(args["number"]), wait)
            at = self._ask("where", text=args.get("onto") or "").get("at")
            if not start or not at:
                return {"how": "no such control" if not start else "that place is not on the page"}
            left, top, dpr = self.view["origin"]
            end = (round(left + at["x"] * dpr) + self.offset[0], round(top + at["y"] * dpr) + self.offset[1])
            return self.hand.call("drag", wait, points=[list(start), list(end)], absolute=True)
        if op == "drag" and args.get("number") is not None:
            box = self.view.get("boxes", {}).get(int(args["number"]))
            if box and self._at(int(args["number"]), wait):
                box = (box[0] + self.offset[0], box[1] + self.offset[1], box[2], box[3])
            return self.hand.call("drag", wait, points=args["points"], box=box, **({"even": args["even"]} if args.get("even") else {}))
        if op == "holds":
            return self._ask("holds", number=int(args["number"]))
        if op == "put":
            return self._ask("type", number=int(args["number"]), text=args.get("text") or "")
        return self.hand.call(op, wait, **args)

    def _controls(self) -> dict:
        got = self._ask("tree")
        try:
            tree = json.loads(got.get("tree") or "null") or {}
        except (TypeError, ValueError):
            tree = {}
        view = tree_view(tree, self.dip) if tree.get("controls") is not None else {}
        if not view or not inside(view["page"], self.area):
            why = (f"the browser said: {str(got.get('error'))[:120]}" if got.get("error") else
                   "no answer from the browser" if not got else "no page" if not view else
                   f"the page at {list(view['page'])} lies outside the window at {self.area}")
            if why != self._why:
                log.info("do it: the page's controls left out: %s", why)
                self._why = why
            self.view = {}
            return {}                         # another window, or no page: the picture alone
        self._why = None
        self.view = view
        return {"lines": view["lines"], "below": view["below"]}

    def close(self):
        self.hand.close()


class BridgeError(RuntimeError):
    pass


class Bridge:
    """dexter_bridge.py in Dexter's Python, one JSON line each way."""

    def __init__(self, python: str, display: str | None = None):
        env = dict(os.environ)
        if display:
            env["DISPLAY"] = display
        self.proc = subprocess.Popen([python, str(BRIDGE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, env=env, bufsize=1)
        self.replies: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.replies.put(line)
        self.replies.put(None)

    def call(self, op: str, wait: float = BRIDGE_REPLY_S, **args) -> dict:
        if self.proc.poll() is not None:
            raise BridgeError("the Dexter bridge has ended")
        self.proc.stdin.write(json.dumps(dict(args, op=op)) + "\n")
        self.proc.stdin.flush()
        try:
            line = self.replies.get(timeout=wait)
        except queue.Empty:
            raise BridgeError(f"the Dexter bridge did not answer {op} within {wait:.0f} s") from None
        if line is None:
            raise BridgeError("the Dexter bridge has ended")
        reply = json.loads(line)
        if not reply.get("ok"):
            raise BridgeError(reply.get("error") or f"{op} failed")
        return reply

    def close(self):
        try:
            if self.proc.poll() is None:
                self.call("close", wait=10)
        except Exception:  # noqa: BLE001 - it goes either way
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.terminate()


# Keys that close the tab, the window or the browser: never by Do it (the planner pressed alt+f4 for a popup and
# the browser window was gone, with the user's other tabs).
CLOSING = [{"alt", "f4"}, {"ctrl", "w"}, {"ctrl", "f4"}, {"ctrl", "q"}, {"super", "q"}, {"super", "w"}]
KEY_NAMES = {"control": "ctrl", "strg": "ctrl", "cmd": "super", "command": "super", "meta": "super", "win": "super",
             "windows": "super", "⌘": "super", "option": "alt", "alt_l": "alt", "alt_r": "alt"}


def closes(keys) -> bool:
    """Would these keys close the tab, the window or the browser (CLOSING)?"""
    held = {KEY_NAMES.get(k.strip().lower(), k.strip().lower()) for k in keys}
    return any(combo <= held for combo in CLOSING)


def did_for_good(history) -> bool:
    """A click that deletes or sends something worked (FOR_GOOD)."""
    for h in history:
        what, _, how = h.partition(" -> ")
        if what.startswith(("point:", "click:")) and how.startswith("clicked") and how.endswith(CHANGED) \
                and FOR_GOOD.search(what):
            return True
    return False


def settle(hand, quick: bool = False) -> bool | None:
    """Waits after a step until the screen is calm; whether it changed
    (None: not known). quick: a step of a batch, the next follows soon."""
    least, most = QUICK_SETTLE_S if quick else (SETTLE_S, SETTLE_MOST_S)
    least = min(least, SETTLE_S)
    try:
        return hand.call("settle", least_s=least, most_s=most).get("changed")
    except BridgeError:
        time.sleep(least)
        return None


CHANGED = "; the screen changed"


def just_worked(history, instruction) -> int:
    """Was this very click the last thing done, and the screen changed? 0: no;
    1: yes; more: the planner was told so already and names it again."""
    step, told = f"point: {instruction} -> ", 1
    for h in reversed(history):
        if h.startswith(step + "not done: " + ONCE_ONLY):
            told += 1
            continue
        return told if h.startswith(step + "clicked") and CHANGED in h else 0
    return 0


def twice(history, step) -> str:
    """After the same click as the one before it, both with an effect: what
    that means for a switch. Right for "next month" and the digit of a number."""
    return ("; the same click as the step before: whatever a click turns on and off is now back as it was"
            if history and history[-1].startswith(step) and CHANGED in history[-1] else "")


def changes(changed: bool | None) -> str:
    if not NOTE_CHANGES or changed is None:
        return ""
    return CHANGED if changed else "; nothing on the screen changed"


def _plain(value, depth: int = 0):
    """value for the trace: pictures left out, long texts and lists cut."""
    if isinstance(value, dict):
        return {k: ("(picture)" if k == "jpeg" else _plain(v, depth + 1)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        cut = [_plain(v, depth + 1) for v in value[:20]]
        return cut + [f"... {len(value) - 20} more"] if len(value) > 20 else cut
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "..."
    return value


def held(hand, number):
    """All a listed field holds now, None when this hand or the field does not say."""
    try:
        text = hand.call("holds", number=number).get("text")
    except (BridgeError, AttributeError):
        return None
    return text if isinstance(text, str) else None


def took(now, text, before) -> bool:
    """Did the field take the text in the place of what it held? A field may
    write a date or a number its own way. Not known: yes."""
    def bare(s):
        return re.sub(r"[^\w]|_", "", s or "").casefold()
    if now is None or bare(now) == bare(text):
        return True
    if bare(text).isdigit() and sorted(re.sub(r"\D", "", now)) == sorted(bare(text)):
        return True                                 # 24.12.2026 is 2026-12-24 there
    kept = bool(bare(before)) and bare(before) not in bare(text) and bare(before) in bare(now)
    return bool(bare(text)) and bare(now).count(bare(text)) == 1 and not kept and len(bare(now)) < 2 * len(bare(text)) + 4


def taken_back(hand, number, before, own_keys) -> bool:
    """The field holds again what it held before: Ctrl+Z, looked at after
    each, else its text is put there whole."""
    if before is None:
        return False
    for _ in range(8):
        if held(hand, number) == before:
            return True
        with own_keys():
            hand.call("keys", keys=["ctrl", "z"])
        time.sleep(0.08)
    if held(hand, number) != before:
        with contextlib.suppress(BridgeError):
            hand.call("put", number=number, text=before)
    return held(hand, number) == before


def texts_held(hand, controls) -> dict:
    """number -> the text, of the fields in the list that hold more than a word."""
    out = {}
    for line in (controls or {}).get("lines") or []:
        m = re.match(r"\[(\d+)\] (?:field|textbox|textarea|document)\b.*holds \"\S+\s+\S", line)
        if m and len(out) < 6:
            out[int(m[1])] = held(hand, int(m[1]))
    return {n: text for n, text in out.items() if text}


def carried_off(hand, texts, own_keys) -> str:
    """After a drag: marked words of a text go along with the mouse and land
    in another place of it. That is never meant by a drag here, so it is taken
    back: what to say of it, "" when every text is as it was."""
    for number, before in texts.items():
        now = held(hand, number)
        if now and now != before and sorted("".join(now.split())) == sorted("".join(before.split())):
            log.info("do it: a drag moved words of a text")
            return CARRIED if taken_back(hand, number, before, own_keys) else SPOILT
    return ""


CARRIED = "not done: it moved marked words to another place of the text, so that was taken back. Words are not marked by dragging here: hand_back, they are marked another way"


def said_last(step) -> str:
    """The words for the last step, for "nothing changed"."""
    args = step[1] if isinstance(step[1], dict) else {}
    return " ".join(str(args.get("say") or args.get("instruction") or "").split())[:80]


def evenly(args, goal) -> str:
    """Does this stroke draw a circle or a square ("square"), or a line that
    has to be straight ("line")? By the shape the planner names, else by the
    words of the step, else by those of the task."""
    shape = str(args.get("shape") or "").lower()
    if shape in ("circle", "square"):
        return "square"
    if shape == "straight line":
        return "line"
    for words in (str(args.get("say") or ""), goal):
        kinds = [k for k, look in (("square", EVEN), ("", UNEVEN), ("line", STRAIGHT)) if look.search(words)]
        if len(kinds) == 1:
            return kinds[0]
    return ""


def flat_ring(args, goal, points) -> bool:
    """A circle or a square that would become a flat line: dragged level or upright."""
    if len(points) != 2 or args.get("number") is not None or evenly(args, goal) != "square" or not (args.get("shape") or DRAWING.search(goal)):
        return False
    a, b = sorted((abs(points[1][0] - points[0][0]), abs(points[1][1] - points[0][1])))
    return b > 0.05 and a < 0.12 * b


FLAT = "that gives a flat line: a circle or square goes from one corner of its box to the opposite one, so both numbers differ, e.g. [[0.35, 0.3], [0.65, 0.7]]"
DRAWING = re.compile(r"\b(?:zeichn\w*|mal(?:e|en|st)?|draw\w*|paint\w*|sketch\w*)\b", re.I)
EVEN = re.compile(r"\b(?:kreis\w*|circles?|quadrat\w*|squares?)\b", re.I)
UNEVEN = re.compile(r"\b(?:ellipse\w*|ov[au]l\w*|rechteck\w*|rectangles?)\b", re.I)
STRAIGHT = re.compile(r"\b(?:waagerecht\w*|waagrecht\w*|horizontal\w*|senkrecht\w*|vertical\w*|vertikal\w*|gerade[rn]?\s+(?:linie|strich)|straight\s+line)\b", re.I)
# an order to draw, given to point: it has no two named ends
DRAWS = re.compile(r"\s*(?:(?:draw|paint|sketch)\b|(?:drag|(?:press and )?hold)\b(?=[^\"“”]*\bfrom\b[^\"“”]*\bto\b[^\"“”]*$)(?=.*\b(?:canvas|top|bottom|upper|lower|left|right|cent(?:er|re)|middle|corner)\b))", re.I | re.S)
SHAPES = re.compile(r"\b(?:kreis|circle|quadrat|square|ellipse|oval|rechteck|rectangle|dreieck|triangle|stern|star|linie|line|strich)(?:e?[ns]?|s)\b", re.I)
CANVAS = re.compile(r"\b(?:leinwand|zeichenfl[äa]che|canvas|drawing area)\b", re.I)
AND = re.compile(r"\b(?:(?:und|and)(?! (?:lass\w*|halt\w*|zieh\w*|dann (?:lass|zieh)\w*|release|hold|drag|let)\b)|danach|sowie|zwei|two|drei|three|vier|four|mehrere|several|\d+ (?:kreise|circles|\w+e|\w+s))\b", re.I)


def one_shape(words) -> str:
    """The one shape an order to draw is about, "" when it is about more."""
    kinds = {m[0].lower() for m in SHAPES.finditer(words or "")}
    return next(iter(kinds)) if len(kinds) == 1 and DRAWING.search(words) else ""


def as_stroke(instruction, goal, planner, frame) -> list:
    """An order to draw one shape, given to point: the stroke it means, from
    corner to corner in the middle of the empty canvas. Where a small model
    says "drag from the top left to the bottom right" again and again, the
    numbers are ours. [] when it is no such order or no canvas is seen."""
    if not (DRAWS.match(instruction) or CANVAS.search(instruction) and DRAWING.search(instruction)) or not hasattr(planner, "box"):
        return []
    shape = next((s for s in (one_shape(instruction if DRAWING.search(instruction) else "draw " + instruction), one_shape(goal)) if s), "")
    at = planner.box("the empty drawing canvas (the white area to draw on)", frame) if shape else None
    if not at or at[2] - at[0] < 0.1 or at[3] - at[1] < 0.1:
        return []
    x, y, w, h = at[0], at[1], at[2] - at[0], at[3] - at[1]
    level = shape.startswith(("linie", "line", "strich"))
    return [[round(x + 0.3 * w, 3), round(y + (0.5 if level else 0.25) * h, 3)], [round(x + 0.7 * w, 3), round(y + (0.5 if level else 0.75) * h, 3)]]


EMPTY = re.compile(r"\b(?:empty|blank|canvas|background|drawing area|text area|editor area|text editor|white area)\b", re.I)
NO_EFFECT = re.compile(r"-> (?:not done|failed|not found|no such|no control)|nothing on the screen changed|nothing moved", re.I)
IDLE_STEPS, IDLE_S = 6, 20.0        # so many steps without any effect, or three and so long: the hand has no way there
SPOILT = "The text in the field changed in another way than meant and could not be put back: Ctrl+Z in there brings it back."


class Trace:
    """With a folder: each screen the planner saw (NN.jpg), each picture with
    the red ring it checked a place on (NN-ring-K.jpg), what it chose and
    what the hand and the planner answered at each step (run.json, written
    after each step), to see afterwards where a task went wrong."""

    def __init__(self, folder: Path | None, goal: str):
        self.folder, self.goal, self.steps = folder, goal, []
        self.events: list = []
        self.step = 0
        self.rings = 0
        self.opened: dict = {}
        if folder is not None:
            try:
                folder.mkdir(parents=True, exist_ok=True)
                # Only Brepper's own runs (named by time) are cleared, never the one at work.
                old = sorted(p for p in folder.parent.iterdir()
                             if p.is_dir() and p != folder and re.match(r"\d{4}-\d{2}-\d{2}-\d{6}", p.name))
                for gone in old[:-TRACE_KEEP]:
                    for f in gone.iterdir():
                        f.unlink()
                    gone.rmdir()
            except OSError:
                self.folder = None

    def screen(self, step: int, jpeg_b64: str):
        if self.folder is not None and self.step:
            self._save("running")                  # what the last step did, in case Brepper ends meanwhile
        self.step, self.rings = step, 0
        self._picture(f"{step:02d}.jpg", jpeg_b64)

    def _picture(self, name: str, jpeg_b64: str):
        if self.folder is not None:
            import base64
            try:
                (self.folder / name).write_bytes(base64.b64decode(jpeg_b64))
            except (OSError, ValueError):
                pass

    def ring(self, jpeg_b64: str):
        self.rings += 1
        self._picture(f"{self.step:02d}-ring-{self.rings}.jpg", jpeg_b64)

    def event(self, what: dict):
        self.events.append({"step": self.step, **_plain(what)})

    def chose(self, step: int, tool: str, args: dict):
        self.steps.append({"step": step, "tool": tool, "args": args})

    def _save(self, status: str, outcome: "Outcome | None" = None):
        try:
            (self.folder / "run.json").write_text(json.dumps(
                {"goal": self.goal, "status": status, "summary": outcome.summary if outcome else "",
                 "seconds": outcome.seconds if outcome else None, "platform": sys.platform,
                 "opened": self.opened, "chosen": self.steps, "steps": outcome.steps if outcome else [],
                 "events": self.events}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        except OSError:
            pass

    def end(self, outcome: "Outcome"):
        if self.folder is not None:
            self._save(outcome.status, outcome)


class TracedHand:
    """The hand, each call and its answer kept in the trace (do_trace)."""

    def __init__(self, hand, traced: Trace):
        self._hand, self._traced = hand, traced

    def __getattr__(self, name):
        return getattr(self._hand, name)

    def call(self, op: str, *wait, **args) -> dict:
        begun = time.monotonic()
        try:
            out = self._hand.call(op, *wait, **args)
        except Exception as e:
            self._traced.event({"op": op, "args": args, "failed": str(e), "s": round(time.monotonic() - begun, 2)})
            raise
        if op == "ring" and out.get("jpeg"):
            self._traced.ring(out["jpeg"])
        if op != "frame":
            shown = {"lines": len(out.get("lines") or []), "below": out.get("below")} if op == "controls" else out
            self._traced.event({"op": op, "args": args, "out": shown, "s": round(time.monotonic() - begun, 2)})
        return out


class TracedPlanner:
    """The planner, where it found a target and what it said of a place
    marked with the ring kept in the trace (do_trace)."""

    def __init__(self, planner, traced: Trace):
        self._planner, self._traced = planner, traced

    def __getattr__(self, name):
        fn = getattr(self._planner, name)
        if name not in ("locate", "confirm", "there", "keys_do"):
            return fn

        def traced(target, jpeg):
            begun = time.monotonic()
            out = fn(target, jpeg)
            self._traced.event({name: target, "out": out, "said": getattr(self._planner, "last_text", ""),
                                "s": round(time.monotonic() - begun, 2)})
            return out
        return traced


def run(goal, planner, hand, type_text, stopped: threading.Event, report=lambda text: None,
        max_steps: int = MAX_STEPS, budget_s: float = BUDGET_S, own_keys=contextlib.nullcontext,
        trace: Path | None = None, ask=None, guard=None, leave=None, planned: bool | None = None,
        reading: bool = True) -> Outcome:
    """The task, step by step, until the planner finishes, answers or gives
    up, the user stops it, it goes round in circles (stuck: the
    same mouse step a third time with nothing changed by it before, or a
    fifth time but for scrolling), or
    the limits are reached. hand is a Bridge (or a fake with the same call);
    type_text(text) types like a dictation. own_keys() is around every key
    it types or presses: the hotkey among them (AltGr for an @, Ctrl for
    Ctrl+L) is not the user's.
    trace: a folder for Trace. ask(question) -> answer: the user's assistant
    (bot.look_up), for facts about the user the goal needs; None: not offered.
    guard(step) -> "" | why not: asked before every step that acts, with what
    is known of it (allowed, below); it may raise Halt. leave() -> why: the
    task goes on elsewhere (another window came to the front …); with it the
    planner may hand the rest back. planned: a plan is laid beside the first
    step. reading: the planner may read the whole page (select all, copy)."""
    begun = started = time.monotonic()     # started moves on by the time spent waiting for the other tasks
    history: list = []
    outcome = Outcome("limit")
    page_text = ""              # read_page: the page's text, for the next turn only
    tried: dict = {}            # mouse step (lower case) -> how often it ran, and whether it ever changed the screen
    unseen: dict = {}           # mouse steps whose found place was not confirmed once already
    finish_doubted = False
    agreed = ""                 # what the second look of this turn said: the goal is reached
    refused = 0                 # mouse steps not done as they went round in circles
    drew = 0                    # shapes drawn that the goal is about
    spoilt: set = set()         # (field, text) that a field took in another way than it was typed
    dead: list = []             # places clicked without any effect since the screen changed last: [x, y, how often]
    calm = [0, time.monotonic()]        # steps since something last changed, and when that was
    traced = Trace(trace, goal)
    if traced.folder is not None:
        traced.opened = _plain(getattr(hand, "opened", None) or {})
        hand, planner = TracedHand(hand, traced), TracedPlanner(planner, traced)
    aimer = getattr(hand, "pointer_model", True)
    plan = None                 # the steps planned at the start (PLAN_FIRST), from step 2 on the guide
    planning = {"done": threading.Event()}     # the plan's call, beside the first step
    replans = 0
    following = False           # queued holds the plan's actions (a plan run), not a steps call
    last: tuple = ("", {})      # the action before, for the check after a page changed
    queued: list = []           # the rest of a steps call: done one by one without the planner
    turns = 0                   # the planner's turns (max_steps of them)
    told = goal                 # what the user gave: the goal and the assistant's answers (payment_data)    # Dexter to aim when the planner finds nothing (not on Windows)
    controls: dict = {}         # the page's controls the planner saw last (a batch's steps use them)
    counted = 0

    def allowed(action: str, **step) -> str:
        """guard's word on a step before it is done: "" to go on. step: number
        and line of a listed control; target: the planner's words for it; the
        place (at, a share of the picture) with what was read there; text,
        keys, onto; risk. The time a person takes to answer costs nothing."""
        nonlocal started
        if guard is None:
            return ""
        asked = time.monotonic()
        try:
            return guard({"action": action, **step}) or ""
        finally:
            started += time.monotonic() - asked
            calm[1] += time.monotonic() - asked

    def dead_there(at) -> list | None:
        """The place around at, when clicks on it did nothing already."""
        return next((d for d in dead if abs(d[0] - at[0]) < 0.03 and abs(d[1] - at[1]) < 0.03), None)

    def look(target: str, at, seen: str = "") -> dict:
        """The place found for target, looked at once more: on, and with a
        guard what stands there and what a click there does."""
        marked = hand.call("ring", jpeg=seen or frame, fx=at[0], fy=at[1])["jpeg"]
        if guard is not None and hasattr(planner, "there"):
            return planner.there(target, marked)
        return {"on": planner.confirm(target, marked)}

    def aimed(instruction: str, target: str, frame: str) -> tuple:
        """With a guard Dexter only shows the place and presses nothing: it
        may land beside what was named, on a button that sends. The place is
        looked at like one the planner found. (at, found, "") or (None, {}, why not)."""
        nonlocal started
        end = hand.call("point", instruction=instruction, timeout=POINTER_TIMEOUT_S, until="release", aim=True)
        started += end.get("waited") or 0.0
        if end.get("busy") or end.get("taken"):
            return None, {}, "the user was at the mouse"
        at = tuple((end.get("aimed") or ())[:2])
        if len(at) != 2:
            return None, {}, "not found on the screen; name it by the words it shows"
        found = look(target, at, frame)
        return (at, found, "") if found.get("on") else (None, {}, "the pointer would land on something else; name it by the words it shows")

    def take_turn(step: int, frame: str) -> tuple[str, dict]:
        """The planner's turn: the second look, the page's controls, the plan
        (laid beside the first turn, taken at the second), the next step."""
        nonlocal controls, plan, turns, queued, following, agreed
        turns += 1
        note = ""
        agreed = ""
        if CHECK_EACH_STEP and history and history[-1].endswith(CHANGED) and hasattr(planner, "reached"):
            said = planner.reached(goal, history, frame)          # often the goal is reached and the planner goes on
            if said:
                note = agreed = said
        controls = hand.call("controls")
        if turns == 1 and (PLAN_FIRST if planned is None else planned) and hasattr(planner, "plan"):
            def lay_plan(frame=frame, controls=controls):
                begun_plan = time.monotonic()
                try:
                    planning["steps"] = planner.plan(goal, frame, controls, asking=ask is not None)
                except Exception as e:  # noqa: BLE001 - no plan: the steps go on without one
                    planning["error"] = str(e)[:120]
                planning["s"] = round(time.monotonic() - begun_plan, 2)
                planning["done"].set()
            threading.Thread(target=lay_plan, daemon=True).start()
            planning["started"] = True
        elif planning.get("started") and "taken" not in planning:
            planning["done"].wait(PLAN_WAIT_S)
            planning["taken"] = True
            laid = planning.get("steps") or {}
            plan = laid.get("steps") or None
            traced.event({"plan": plan, "error": planning.get("error"), "s": planning.get("s")})
            log.info("do it: plan in %ss: %s", planning.get("s"),
                     " | ".join(plan) if plan else planning.get("error") or "none")
            actions = laid.get("actions") or []
            if PLAN_RUN and actions and hasattr(planner, "check_plan"):
                said = planner.check_plan(goal, history, [describe(t, a) for t, a in actions], frame)
                traced.event({"check_plan": said})
                start = listed_number(said.get("next")) or 1
                rest = list(actions[start - 1:]) if 1 <= start <= len(actions) else []
                for i, (t, a) in enumerate(rest):     # a plan run types only the user's own words, and no secrets
                    if t == "type_text" and not plan_may_type(a, told):
                        rest = rest[:i]
                        break
                if said.get("fits") is not False and not said.get("reached") and rest:
                    queued, following = rest, True
                    history.append(f"plan: its actions from {start} on, one after the other")
                    return queued.pop(0)
        more = dict(back=True) if leave is not None else {}
        if not reading:
            more["reading"] = False
        return planner.next(goal, history, frame, page_text, controls, note, asking=ask is not None,
                            plan=plan, replan=plan is not None and replans < REPLANS_MAX, **more)

    try:
        for step in range(1, max_steps * (BATCH_MAX + 1) + 1):
            if stopped.is_set():
                outcome = Outcome("stopped")
                break
            if time.monotonic() - started > budget_s:
                break
            if history and len(history) != counted:
                counted = len(history)
                if history[-1].endswith(CHANGED) or history[-1].startswith(("steps:", "plan:")):
                    calm = [0, time.monotonic()]
                    if history[-1].endswith(CHANGED):
                        dead.clear()
                elif NO_EFFECT.search(history[-1]):
                    calm[0] += 1
                if calm[0] >= IDLE_STEPS or calm[0] >= 3 and time.monotonic() - calm[1] > IDLE_S:
                    outcome = Outcome("stuck", said_last(last))
                    break
            away = leave() if leave is not None else ""
            if away:
                outcome = Outcome("elsewhere", away)
                break
            quick = bool(queued)
            if quick and history and BATCH_FAILED.search(history[-1]):
                history.append(f"{'plan' if following else 'steps'}: the other {len(queued)} left out, as the step "
                               "before did not work; look at the screen")
                queued.clear()
                quick = False
            if not quick and turns >= max_steps:
                break
            frame = hand.call("frame", max_w=FRAME_MAX_W)["jpeg"]
            traced.screen(step, frame)
            if quick and following and transition(*last) and history and history[-1].endswith(CHANGED):
                turns += 1                            # the page changed: does the rest of the plan still fit?
                try:
                    said = planner.check_plan(goal, history, [describe(t, a) for t, a in queued], frame)
                except Exception:  # noqa: BLE001 - no check: the planner takes over
                    said = {"fits": False}
                traced.event({"check_plan": said})
                start = listed_number(said.get("next")) or 1
                if said.get("reached") or said.get("fits") is False or not 1 <= start <= len(queued):
                    history.append("plan: " + ("the screen shows the goal reached" if said.get("reached") else
                                               f"the other {len(queued)} actions no longer fit the screen"))
                    queued.clear()
                    quick = False
                else:
                    del queued[:start - 1]
                    controls = hand.call("controls")      # another page: its controls, numbered anew
            if quick and following and queued[0][0] == "type_text" and not plan_may_type(queued[0][1], told):
                history.append(f"plan: the other {len(queued)} left out: its next words are not the user's own, or the "
                               "field is a login, password or card; look at the screen")
                queued.clear()                        # the planner decides that step, carefully, itself
                quick = False
            if quick:                                 # the next of a batch: the controls as the planner saw them
                tool, args = queued.pop(0)
            else:
                following = False
                tool, args = take_turn(step, frame)
            if tool == "point" and not (args.get("instruction") or "").strip() and args.get("number") is not None:
                tool = "click"                        # a listed control by its number, sent as a pointer step
            elif tool == "point" and re.match(r"\s*\[\d+\]", args.get("instruction") or "") and (controls or {}).get("lines"):
                tool, args = "click", {"number": listed_number(args["instruction"])}
            elif tool == "point" and (controls or {}).get("lines"):
                number = named_control(args.get("instruction") or "", controls["lines"])
                if number is not None:                # a click on a listed control by its words: right on it
                    tool, args = "click", {"number": number}
            elif tool == "type_text" and args.get("into") and (controls or {}).get("lines"):
                number = named_field(args["into"], controls["lines"])
                if number is not None:                # a listed field by its label: filled right there
                    tool, args = "fill", {"number": number, "text": args.get("text") or ""}
            elif tool == "click" and (args.get("instruction") or "").strip() and not any(
                    x.startswith(f"[{listed_number(args.get('number'))}]") for x in (controls or {}).get("lines", [])):
                tool = "point"                        # of a batch: named by words, and counted instead of numbered
            elif tool == "point" and SAID_REACHED.match(args.get("instruction") or ""):
                tool, args = "finish", {"summary": ""}    # it repeats what the second look said: then it is done
            if tool == "point" and guard is not None and not quick and not args.get("again"):
                named = (args.get("instruction") or "").split(" -> ")[0].strip()
                told_so = just_worked(history, named) if click_parts(named) else 0
                if told_so == 1:                      # one pretzel was asked for, and this would be the second
                    history.append(f"point: {named} -> not done: {ONCE_ONLY}. Look at the picture: did it do what the task "
                                   "needs? Then the next step, or finish. again=true only if the task needs this place "
                                   "clicked once more (a counter, a digit that comes twice)")
                    continue
                if told_so:
                    tool, args = "finish", {"summary": ""}      # it has nothing else to do: the second look says whether it is done
            page_text = ""
            last = (tool, args)
            traced.chose(step, tool, args)
            if stopped.is_set():
                outcome = Outcome("stopped")
                break
            if tool == "steps":
                got = batch_steps(args.get("steps"))
                if not got:
                    history.append(f"steps -> none taken: each needs a tool of {', '.join(BATCH_TOOLS)}")
                    continue
                queued = got
                history.append(f"steps: {len(got)} at once")
                continue
            if tool == "click":
                number = listed_number(args.get("number"))
                line = next((x for x in (controls or {}).get("lines", []) if x.startswith(f"[{number}]")), "")
                if not line:
                    refused += 1
                    if refused > 2:
                        outcome = Outcome("stuck", f"click {number}")
                        break
                    history.append(f"click: {number} -> not done: no control [{number}] in the list; click takes the number "
                                   "in [ ] of a listed control, not a position")
                    continue
                if ORDER.search(line):
                    outcome = Outcome("gave_up", ORDER_STOP)
                    break
                runs, worked = tried.get(line.lower(), (0, False))
                if (runs >= 2 and not worked) or runs >= 4:
                    refused += 1
                    if refused > 2:
                        outcome = Outcome("stuck", line)
                        break
                    history.append(f"click: {line} -> not done: it did nothing {runs} times already. Already selected or "
                                   "on? Then go on with the next step; else do something else")
                    continue
                no = allowed("click", number=number, line=line)
                if no:
                    history.append(f"click: {line} -> not done: {no}")
                    continue
                report(line.split("] ", 1)[-1])
                try:
                    end = hand.call("click_control", number=number)
                    started += end.get("waited") or 0.0
                    if end.get("busy"):
                        history.append(f"click: {line} -> not done, the user was at the mouse")
                        continue
                    changed = settle(hand, quick)
                    tried[line.lower()] = (runs + 1, worked or bool(changed))
                    history.append(f"click: {line} -> {end.get('how')}{changes(changed)}{twice(history, f'click: {line} -> ')}")
                except BridgeError as e:
                    history.append(f"click: {line} -> failed ({e})")
                continue
            if tool in ("fill", "choose"):
                number = listed_number(args.get("number"))
                line = next((x for x in (controls or {}).get("lines", []) if x.startswith(f"[{number}]")), "")
                if not line:
                    history.append(f"{tool}: {number} -> no control with that number in the list")
                    continue
                if tool == "choose":
                    option = str(args.get("option") or "")
                    no = allowed("choose", number=number, line=line, text=option)
                    if no:
                        history.append(f"choose: {line} {option!r} -> not done: {no}")
                        continue
                    report(f"{line.split('] ', 1)[-1]}: {option}")
                    try:
                        how = hand.call("choose", number=number, option=option).get("how")
                        history.append(f"choose: {line} {option!r} -> {how}{changes(settle(hand, quick))}")
                    except BridgeError as e:
                        history.append(f"choose: {line} -> failed ({e})")
                    continue
                text = args.get("text") or ""
                if payment_data(text, told):
                    outcome = Outcome("gave_up", PAYMENT_STOP)
                    break
                field = re.sub(r"^\[\d+\] | \(.*$", "", line)
                if (field, text) in spoilt:
                    refused += 1
                    if refused > 1:
                        outcome = Outcome("stuck", field)
                        break
                    history.append(f"fill: {line} -> not done: the field took these very words in another way before. Take another way, or give up")
                    continue
                no = allowed("type", number=number, line=line, text=text, replace=True)
                if no:
                    history.append(f"fill: {line} -> not done: {no}")
                    continue
                report(text)
                end = hand.call("click_control", number=number)
                started += end.get("waited") or 0.0
                if end.get("busy"):
                    history.append(f"fill: {line} -> not done, the user was at the mouse")
                    continue
                before = held(hand, number)
                got = hand.call("grab")
                started += got.get("waited") or 0.0
                if got.get("busy"):
                    history.append(f"fill: {line} -> not done, the user was at the mouse")
                    continue
                try:
                    with own_keys():
                        hand.call("keys", keys=["ctrl", "a"])
                        if text:
                            type_text(text)
                        else:                        # empty: the field is cleared
                            hand.call("keys", keys=["backspace"])
                except BridgeError as e:
                    history.append(f"fill: {line} -> failed ({e})")
                    continue
                finally:
                    hand.call("let_go")
                changed = settle(hand, quick)
                now = held(hand, number)
                if took(now, text, before):
                    history.append(f"fill: {line} with {text!r}{changes(changed)}")
                    continue
                spoilt.add((field, text))
                back = taken_back(hand, number, before, own_keys)
                log.info("do it: a field took the text in another way; %s", "taken back" if back else "it could not be taken back")
                history.append(f"fill: {line} -> not done: the field did not take these words as they are"
                               + (", so it holds what it held before. Never the same again: take another way, or give up" if back else ""))
                if not back:                         # whatever is typed next makes it worse
                    outcome = Outcome("gave_up", SPOILT)
                    break
                continue
            if tool == "move":
                number = listed_number(args.get("number"))
                onto = str(args.get("onto") or "").strip()
                line = next((x for x in (controls or {}).get("lines", []) if x.startswith(f"[{number}]")), "")
                if not line or not onto:
                    history.append(f"move: {number} -> no control with that number in the list, or no place to move to")
                    continue
                no = allowed("drag", number=number, line=line, onto=onto)
                if no:
                    history.append(f"move: {line} onto {onto!r} -> not done: {no}")
                    continue
                report(f"{line.split('] ', 1)[-1]} -> {onto}")
                try:
                    end = hand.call("move", number=number, onto=onto)
                    started += end.get("waited") or 0.0
                    history.append(f"move: {line} onto {onto!r} -> {end.get('how')}{changes(settle(hand, quick))}")
                except BridgeError as e:
                    history.append(f"move: {line} -> failed ({e})")
                continue
            if tool == "find":
                text = (args.get("text") or "").strip()
                report(f"Looking for {text}")
                try:
                    history.append(f"find: {text!r} -> {hand.call('find', text=text).get('how')}{changes(settle(hand, quick))}")
                except BridgeError as e:
                    history.append(f"find: {text!r} -> failed ({e})")
                continue
            stroke = [] if tool != "point" or drew else as_stroke(str(args.get("instruction") or ""), goal, planner, frame)
            if stroke:
                tool, args = "drag", {"points": stroke, "say": args.get("say") or args.get("instruction"), "risk": args.get("risk")}
            if tool == "drag":
                points = [p for p in (args.get("points") or []) if isinstance(p, list) and len(p) == 2]
                if args.get("number") is not None:
                    args = dict(args, number=listed_number(args.get("number")))
                if points and all(isinstance(v, (int, float)) and 0 <= v <= 1000 for p in points for v in p) \
                        and any(v > 1 for p in points for v in p):
                    points = [[v / 1000 for v in p] for p in points]     # the model's own grid, thousandths
                if any(not isinstance(v, (int, float)) or v < 0 or v > 1 for p in points for v in p):
                    history.append("drag -> not done: each point is [x, y] from 0 to 1 (a share of the control or window), "
                                   "not pixels")
                    continue
                where = f" in [{args['number']}]" if args.get("number") is not None else ""
                if flat_ring(args, goal, points) and sum(FLAT in h for h in history) < 2:
                    history.append(f"drag: {points} -> not done: {FLAT}")
                    continue
                no = allowed("draw", number=args.get("number"), points=points, risk=args.get("risk"), say=args.get("say"))
                if no:
                    history.append(f"drag{where}: {points} -> not done: {no}")
                    continue
                report(args.get("say") or ("Drawing" if points else "drag"))
                try:
                    dropped = {"drop": True} if len(points) == 2 and args.get("number") is None else {}  # a card moved
                    even = evenly(args, goal) if len(points) == 2 else ""
                    if even:
                        dropped["even"] = even
                    texts = texts_held(hand, controls)
                    end = hand.call("drag", points=points, number=args.get("number"), **dropped)
                    started += end.get("waited") or 0.0
                    moved = carried_off(hand, texts, own_keys) if texts else ""
                    if moved:
                        history.append(f"drag{where}: {points} -> {moved}")
                        if moved == SPOILT:
                            outcome = Outcome("gave_up", SPOILT)
                            break
                        continue
                    seen_now = settle(hand, quick)
                    history.append(f"drag{where}: {points} -> {end.get('how')}{changes(seen_now)}")
                    if seen_now and len(points) >= 2 and args.get("number") is None and one_shape(goal):
                        drew += 1
                        if not AND.search(goal.split(":")[0]):          # that one shape was all: who asked looks at the picture itself
                            looks = getattr(planner, "reached", None)
                            said = looks(goal, history, hand.call("frame", max_w=FRAME_MAX_W)["jpeg"]) if looks else ""
                            outcome = Outcome("done", said or args.get("say") or goal, sure=bool(said) or looks is None)
                            break
                except BridgeError as e:
                    history.append(f"drag{where}: {points} -> failed ({e})")
                continue
            if tool == "point":
                instruction = (args.get("instruction") or "").split(" -> ")[0].strip()   # not what the history said of it
                if not instruction:
                    history.append("point without an instruction -> nothing done")
                    continue
                if ECHO.match(instruction):
                    history.append(f"point: {instruction} -> not done: that is what a step said, not a target; name what to "
                                   "click by its words")
                    continue
                if len(instruction.split()) < 2:
                    history.append(f"point: {instruction} -> not done: too vague; say which one, by its text or look")
                    continue
                if DRAWS.match(instruction):
                    history.append(f"point: {instruction} -> not done: point drags one named thing onto another. To draw, use the "
                                   "tool drag: points, e.g. [[0.3, 0.4], [0.6, 0.7]], shares of the window from its top left corner")
                    continue
                runs, worked = tried.get(instruction.lower(), (0, False))
                if (runs >= 2 and not worked) or (runs >= 4 and not instruction.lower().startswith("scroll")):
                    refused += 1                     # the planner gets told, and twice more a chance to do something else
                    if refused > 2:
                        outcome = Outcome("stuck", instruction)
                        break
                    history.append(f"point: {instruction} -> not done: it did nothing {runs} times already. Already selected "
                                   "or on? Then go on with the next step. Else something else: another target, the keyboard "
                                   "(a field with the cursor: type), or finish or give_up")
                    continue
                if ORDER.search(instruction):
                    outcome = Outcome("gave_up", ORDER_STOP)      # a purchase: never by Do it
                    break
                say = " ".join(str(args.get("say") or "").split()) or instruction
                scrolling = SCROLLING.match(instruction)
                if scrolling or guard is None:            # else said once the place is known to be the right one
                    report(say)
                if scrolling and GROUND_CLICKS and hasattr(planner, "locate"):
                    at = None
                    inside = SCROLL_IN.search(scrolling.group(2) or "") or SCROLL_THE.match(scrolling.group(2) or "")
                    if inside:                             # a list or pane of its own: the wheel over it
                        try:
                            at = planner.locate(inside.group(1).strip().rstrip("."), frame)
                        except Exception:                  # noqa: BLE001 - then over the middle
                            at = None
                    fx, fy = at or (0.5, 0.55)
                    up = (scrolling.group(1) or "").lower() == "up"
                    try:
                        end = hand.call("wheel", fx=fx, fy=fy, ticks=SCROLL_TICKS if up else -SCROLL_TICKS)
                    except BridgeError as e:
                        history.append(f"point: {instruction} -> failed ({e})")
                        continue
                    if end.get("busy"):
                        history.append(f"point: {instruction} -> not done, the user was at the mouse")
                        continue
                    changed = settle(hand, quick)
                    if changed:                            # what was not there before may be now
                        for k in [k for k, (_, ok) in tried.items() if not ok and not k.startswith("scroll")]:
                            tried.pop(k)
                    tried[instruction.lower()] = (runs + 1, worked or bool(changed))
                    history.append(f"point: {instruction} -> scrolled {'up' if up else 'down'}"
                                   f"{changes(changed) if changed else '; nothing moved: the end, or the wrong place'}")
                    continue
                dragging = DRAGGING.match(instruction)
                if dragging and GROUND_CLICKS and hasattr(planner, "locate") and (runs == 0 or worked or not aimer):
                    ends, seen_there = [], []
                    what, onto = DRAG_FROM.sub("", dragging.group(1)).strip(), dragging.group(2).strip().rstrip(".")
                    try:
                        for target in (what, onto):
                            at = planner.locate(target, frame)
                            found = look(target, at) if at is not None else {}
                            if not found.get("on"):
                                break
                            ends.append(at)
                            seen_there.append(found)
                    except Exception:                      # noqa: BLE001 - then Dexter, as without
                        ends = []
                    if len(ends) == 2:
                        no = allowed("drag", target=what, onto=onto, at=ends[0], to=ends[1], risk=args.get("risk"),
                                     there=seen_there[0], onto_there=seen_there[1], say=args.get("say"))
                        if no:
                            history.append(f"point: {instruction} -> not done: {no}")
                            continue
                        if guard is not None:
                            report(say)
                        try:
                            texts = texts_held(hand, controls)
                            end = hand.call("drag", points=[list(ends[0]), list(ends[1])], drop=True)
                        except BridgeError as e:
                            tried[instruction.lower()] = (runs + 1, worked)
                            history.append(f"point: {instruction} -> failed ({e})")
                            continue
                        if end.get("busy"):
                            history.append(f"point: {instruction} -> not done, the user was at the mouse")
                            continue
                        changed = settle(hand, quick)
                        moved = carried_off(hand, texts, own_keys) if texts else ""
                        tried[instruction.lower()] = (runs + 1, not moved and (worked or bool(changed)))
                        if moved:
                            history.append(f"point: {instruction} -> {moved}")
                            if moved == SPOILT:
                                outcome = Outcome("gave_up", SPOILT)
                                break
                            continue
                        way = " to ".join(f"[{x:.2f}, {y:.2f}]" for x, y in ends)    # a slider that went too far: from there
                        history.append(f"point: {instruction} -> dragged from {way}{changes(changed)}")
                        continue
                hovering = HOVERING.match(instruction)
                if hovering and GROUND_CLICKS and hasattr(planner, "locate") and not aimer:
                    try:
                        at = planner.locate(hovering.group(1).strip().rstrip("."), frame)
                    except Exception:                      # noqa: BLE001 - told below
                        at = None
                    try:
                        end = hand.call("hover_share", fx=at[0], fy=at[1]) if at else {"how": "not found"}
                    except BridgeError as e:
                        tried[instruction.lower()] = (runs + 1, worked)
                        history.append(f"point: {instruction} -> failed ({e})")
                        continue
                    if end.get("busy"):
                        history.append(f"point: {instruction} -> not done, the user was at the mouse")
                        continue
                    changed = settle(hand, quick) if at else False
                    tried[instruction.lower()] = (runs + 1, worked or bool(changed))
                    history.append(f"point: {instruction} -> " + (f"moved there{changes(changed)}" if at else
                                   "not done: not found on the screen; name it by the words it shows"))
                    continue
                clicking = None if dragging or hovering else click_parts(instruction)
                if clicking and GROUND_CLICKS and hasattr(planner, "locate") \
                        and (runs == 0 or worked or not aimer):   # a click found once to do nothing: the second try by Dexter
                    how, target = clicking
                    try:
                        at = planner.locate(target, frame)
                        found = look(target, at) if at is not None else {}
                        seen = found.get("on") or at is not None and bool(EMPTY.search(target)) and not found.get("reads")      # nothing to read there: that is right
                    except Exception:                      # noqa: BLE001 - then Dexter aims, as without
                        at = seen = None
                    known = dead_there(at) if at and seen else None
                    if known and known[2] >= 2:
                        refused += 1
                        if refused > 1:
                            outcome = Outcome("stuck", say)
                            break
                        history.append(f"point: {instruction} -> not done: that place was clicked twice already and nothing changed. "
                                       "In a text or on a canvas the click worked all the same: go on with typing or drawing. Else another way, or give up")
                        continue
                    if at and not seen and (not unseen.get(instruction.lower()) or not aimer):
                        unseen[instruction.lower()] = True       # once: the planner hears it; a second time Dexter aims
                        if not aimer:                            # no Dexter: named again and again, it is stuck
                            tried[instruction.lower()] = (runs + 1, worked)
                        history.append(f"point: {instruction} -> not done: not seen where it was looked for. Off the "
                                       "screen: scroll to it. On the screen: name it by the words it shows")
                        continue
                    if at and seen:
                        no = allowed({"d": "double", "r": "right"}.get(how[0], "click"), target=target, at=at, there=found,
                                     risk=args.get("risk"), say=args.get("say"))
                        if no:
                            history.append(f"point: {instruction} -> not done: {no}")
                            continue
                        if guard is not None:
                            report(say)
                        try:
                            end = hand.call("click_share", fx=at[0], fy=at[1], button=3 if how.startswith("right") else 1,
                                            double=how.startswith("double"))
                        except BridgeError as e:
                            tried[instruction.lower()] = (runs + 1, worked)
                            history.append(f"point: {instruction} -> failed ({e})")
                            continue
                        if end.get("busy"):
                            history.append(f"point: {instruction} -> not done, the user was at the mouse")
                            continue
                        changed = settle(hand, quick)
                        tried[instruction.lower()] = (runs + 1, worked or bool(changed))
                        if changed is False:
                            if known:
                                known[2] += 1
                            else:
                                dead.append([at[0], at[1], 1])
                        history.append(f"point: {instruction} -> clicked{changes(changed)}"
                                       f"{twice(history, f'point: {instruction} -> ')}")
                        continue
                if not aimer:                              # no pointer model to hand it to
                    tried[instruction.lower()] = (runs + 1, worked)
                    history.append(f"point: {instruction} -> not done: " + (
                        "not found on the screen. Off the screen: scroll to it; on it: name it by the words it shows"
                        if clicking or dragging else
                        "point is one mouse action: click, drag, scroll or hover over a target named by its words"))
                    continue
                until = "status" if instruction.lower().startswith("scroll") else "release"
                if guard is not None:                      # Dexter aims, Brepper looks, asks and clicks
                    how, target = clicking or ("", "")
                    try:
                        if not clicking:                   # a drag or a scroll of its own: nobody would know what it does
                            at, no = None, "name the two ends by the words they show, or use drag"
                        else:
                            at, found, no = aimed(instruction, target, frame)
                        no = no or allowed({"d": "double", "r": "right"}.get(how[0], "click"), target=target, at=at, there=found,
                                           risk=args.get("risk"), say=args.get("say"))
                        if no:
                            tried[instruction.lower()] = (runs + 1, worked)
                            history.append(f"point: {instruction} -> not done: {no}")
                            continue
                        end = hand.call("click_share", fx=at[0], fy=at[1], button=3 if how.startswith("right") else 1,
                                        double=how.startswith("double"))
                    except BridgeError as e:
                        tried[instruction.lower()] = (runs + 1, worked)
                        history.append(f"point: {instruction} -> failed ({e})")
                        continue
                    if end.get("busy"):
                        history.append(f"point: {instruction} -> not done, the user was at the mouse")
                        continue
                    changed = settle(hand, quick)
                    tried[instruction.lower()] = (runs + 1, worked or bool(changed))
                    history.append(f"point: {instruction} -> clicked{changes(changed)}")
                    continue
                try:
                    end = hand.call("point", instruction=instruction, timeout=POINTER_TIMEOUT_S, until=until)
                    started += end.get("waited") or 0.0      # waiting for the other tasks costs this one nothing
                    if end.get("busy"):
                        history.append(f"point: {instruction} -> not done, the user was at the mouse")
                        continue
                    if end.get("taken"):
                        history.append(f"point: {instruction} -> stopped: the user moved the mouse")
                        continue
                    changed = settle(hand, quick) if end.get("how") != "timed out" else False
                    tried[instruction.lower()] = (runs + 1, worked or bool(changed))
                    history.append(f"point: {instruction} -> {end.get('how')}{changes(changed)}")
                except BridgeError as e:
                    tried[instruction.lower()] = (runs + 1, worked)
                    history.append(f"point: {instruction} -> failed ({e})")
            elif tool == "type_text":
                text = args.get("text") or ""
                if payment_data(text, told):
                    outcome = Outcome("gave_up", PAYMENT_STOP)
                    break
                into = " ".join(str(args.get("into") or "").split())[:120]
                said = f"type_text: {text!r}" + (f" into {into!r}" if into else "")
                if into:                                    # the field clicked first: one step instead of two
                    target = into if re.search(r"\b(field|box|input)\b", into, re.I) else f'the input field "{into}"'
                    try:
                        at = planner.locate(target, frame) if GROUND_CLICKS and hasattr(planner, "locate") else None
                        found = look(target, at) if at is not None else {}
                        seen = found.get("on")
                    except Exception:                      # noqa: BLE001 - told below, or Dexter aims
                        at, seen, found = None, None, {}
                    if guard is not None and aimer and not (at and seen):
                        try:
                            at, found, no = aimed(f"Click {target}", target, frame)
                        except BridgeError as e:
                            at, no = None, str(e)
                        if no:
                            history.append(f"{said} -> not done: {no}")
                            continue
                        seen = True
                    if at and seen or aimer:
                        no = allowed("type", target=into, at=at, there=found, text=text, risk=args.get("risk"),
                                     replace=bool(args.get("replace")))
                        if no:
                            history.append(f"{said} -> not done: {no}")
                            continue
                    try:
                        if at and seen:
                            end = hand.call("click_share", fx=at[0], fy=at[1])
                        elif aimer:
                            end = hand.call("point", instruction=f"Click {target}", timeout=POINTER_TIMEOUT_S,
                                            until="release")
                            started += end.get("waited") or 0.0
                        else:
                            history.append(f"{said} -> not done: that field was not seen. Off the screen: scroll to it; "
                                           "on it: its label as it shows")
                            continue
                    except BridgeError as e:
                        history.append(f"{said} -> failed ({e})")
                        continue
                    if end.get("busy") or end.get("taken"):
                        history.append(f"{said} -> not done, the user was at the mouse")
                        continue
                    settle(hand, quick)
                else:
                    no = allowed("type", text=text, risk=args.get("risk"), replace=bool(args.get("replace")))
                    if no:
                        history.append(f"{said} -> not done: {no}")
                        continue
                report(text)
                got = hand.call("grab")
                started += got.get("waited") or 0.0
                if got.get("busy"):
                    history.append(f"{said} -> not done, the user was at the mouse")
                    continue
                try:
                    with own_keys():
                        if args.get("replace"):
                            hand.call("keys", keys=["ctrl", "a"])      # what the field holds goes
                        type_text(text)
                except BridgeError as e:
                    history.append(f"{said} -> failed ({e})")
                    continue
                finally:
                    hand.call("let_go")
                history.append(f"{said}{changes(settle(hand, quick))}")
            elif tool == "press_keys":
                keys = [str(k) for k in (args.get("keys") or []) if str(k).strip()]
                if closes(keys):
                    history.append(f"press_keys: {keys} -> not done: that closes the tab or the window, never. A popup or "
                                   "dialog: its close button, or escape")
                    continue
                no = allowed("press", keys=keys, frame=frame, risk=args.get("risk"))
                if no:
                    history.append(f"press_keys: {keys} -> not done: {no}")
                    continue
                report(" + ".join(keys))
                try:
                    with own_keys():
                        busy = hand.call("keys", keys=keys).get("busy")
                    history.append(f"press_keys: {keys} -> not done, the user was at the mouse" if busy
                                   else f"press_keys: {keys}{changes(settle(hand, quick))}")
                except BridgeError as e:
                    history.append(f"press_keys: {keys} -> failed ({e})")
            elif tool == "ask_about_user":
                question = " ".join(str(args.get("question") or "").split())[:300]
                if ask is None or not question:
                    history.append(f"ask_about_user: {question!r} -> not done: " + (
                        "no assistant is set up to ask; give_up and say what is missing" if ask is None
                        else "say what to ask"))
                    continue
                again = next((h for h in history if h.startswith(f"ask_about_user: {question!r} -> ")), None)
                if again:                             # the same question gets the same answer: go on without it
                    history.append(f"ask_about_user: {question!r} -> not asked again: the answer is above. Unknown or of no "
                                   "use: leave those fields")
                    continue
                report(question)
                try:
                    answer = ask(question) or "unknown"
                except Exception as e:  # noqa: BLE001 - the assistant did not answer: told
                    history.append(f"ask_about_user: {question!r} -> failed ({str(e)[:120]})")
                    continue
                if payment_data(answer, goal):        # the assistant was told never to: such details stay with the user
                    history.append(f"ask_about_user: {question!r} -> withheld: payment details are never filled in")
                    continue
                told += " " + answer
                history.append(f"ask_about_user: {question!r} -> {answer!r}")
            elif tool == "read_page":
                report("Reading the page")
                try:
                    with own_keys():
                        got = hand.call("page_text").get("text") or ""
                    page_text = got[:PAGE_TEXT_MAX]
                    history.append(f"read_page: {len(got)} characters" if got else "read_page -> nothing could be copied")
                except BridgeError as e:
                    history.append(f"read_page -> failed ({e})")
            elif tool == "replan":
                steps = plan_steps(args.get("steps"))
                if steps and plan is not None and replans < REPLANS_MAX:
                    plan, replans = steps, replans + 1
                    traced.event({"plan": plan, "replan": replans})
                    log.info("do it: new plan: %s", " | ".join(plan))
                    history.append(f"replan: a new plan of {len(steps)} steps")
                else:
                    history.append("replan -> not taken: go on with the plan as it is")
            elif tool == "finish":
                summary = (args.get("summary") or "").strip()
                looks = CHECK_FINISH and hasattr(planner, "reached") and not did_for_good(history) \
                    and not any(h.startswith("read_page") for h in history)
                if looks and not agreed and (not finish_doubted or guard is not None):
                    agreed = planner.reached(goal, history, frame)
                if looks and not agreed and not finish_doubted:
                    finish_doubted = True             # once: a second finish is taken as it is
                    history.append(f"finish: {summary!r} -> not taken yet: a second look did not see the goal reached. Look "
                                   "at the screen: reached, finish again; something missing, do only that, never again "
                                   "what worked; cannot be reached, give_up")
                    continue
                outcome = Outcome("done", summary, answer=(args.get("answer") or "").strip(), sure=bool(agreed) or not looks)
                break
            elif tool == "hand_back" and leave is not None:
                outcome = Outcome("elsewhere", " ".join(str(args.get("done") or "").split())[:300])
                break
            elif tool == "give_up":
                outcome = Outcome("gave_up", (args.get("reason") or "").strip())
                break
            else:
                history.append(f"{tool}: {args} -> not a tool; call one of the tools")
    except Halt as halt:
        outcome = halt.outcome
    if outcome.status in ("stuck", "limit") and not stopped.is_set() and hasattr(planner, "reached"):
        try:                                      # often the goal was reached and the planner did not see it
            frame = hand.call("frame", max_w=FRAME_MAX_W)["jpeg"]
            said = planner.reached(goal, history, frame)
            if said:
                history.append("(the goal shows as reached)")
                outcome = Outcome("done", said, sure=True)
        except Exception:  # noqa: BLE001 - no check: it stays stuck
            pass
    outcome.steps = history
    outcome.seconds = round(time.monotonic() - begun, 1)
    traced.end(outcome)
    return outcome
