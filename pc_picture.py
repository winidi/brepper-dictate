"""The picture hand: what "Do it" does where a window cannot be read.

    view = yield from pc_picture.work(client, what, view, goal, history)

pc_agent.py works by structure: the controls a window or page tells of. That
is quick and exact, and it ends where nothing is told: a program that draws
itself, a game, a remote desktop, a picture; a thing that has to be dragged
or drawn; and every window on Linux. There the model picks the action "hand",
and the loop of doer.py works on the window's picture instead: it looks,
finds the place, looks once more with a ring on it, and moves the real mouse.
What is known of the window all the same (its controls, the page's through
the browser extension) goes along with the picture, so a button that can be
named is still pressed by its name.

It is the same task for the person and for the rules: the same window with
its steps, the same card that asks, the same stop. This file is the bridge:

- Every step that acts passes pc_guard.judge first (_Task.judge), with the
  words of the instruction and the words the model reads at that very place;
  what the model fears of a step only ever makes it stricter, and where
  nobody can tell what a step does the person is asked. A hand that was not
  let through does nothing (_Judged), whoever calls it.
- The person's own mouse or key ends it: asked before every press and within
  a drag (screen_hand.py), and by the watch of pc_agent.
- Keys and clicks go to the task's window only: one that lies over it, or
  came to the front, gets none.
- Of a program or site Brepper keeps out of, of a bank and of a window with
  administrator rights not even a picture is taken (barred), also when the
  window turns into one on the way.

What can be read on the way and needs a picture less often (text recognition
on the window's picture, win_ocr.py) comes in as controls, before this.
"""
import collections
import contextlib
import dataclasses
import json
import os
import queue
import re
import sys
import threading
import time
from urllib.parse import urlsplit

import bot
import core
import doer
import i18n
import pc_guard
import pc_receiver
import pc_text
from i18n import tr

WINDOWS = sys.platform == "win32"
FEW_CONTROLS, FEW_WORDS = 4, 80     # fewer controls and letters than this: the window tells nothing of itself
IN_THE_WINDOW = {"click", "double", "type", "choose", "press", "scroll", "read", "stop"}
SAME_TASK = 2                       # the same thing asked of the hand on the same screen: this often, then not again
DEXTER_IDLE_S = 600.0               # Dexter's server, when it was started here, stops after this long without a task
KEYED_MOST = 400                    # letters typed one by one where pasting may mean nothing (a program that draws itself)
PERSON_PX = 40                      # Linux: the pointer this far from where it was put is the person's

DEXTER = doer.DexterServer()

FIELD = re.compile(r"\b(?:field|input|text ?box|search ?box|text ?area|feld|\w+feld|eingabe)\b", re.I)
ROLES = ((re.compile(r"\b(?:check ?box|kästchen|häkchen)\b", re.I), "checkbox"),
         (re.compile(r"\b(?:menu item|menu entry|menüpunkt|menüeintrag)\b", re.I), "menu item"),
         (re.compile(r"\blink\b", re.I), "link"), (re.compile(r"\btab\b", re.I), "tab"),
         (re.compile(r"\b(?:row|entry|list item|file|folder|card|zeile|eintrag|datei|ordner|karte)\b", re.I), "list item"),
         (re.compile(r"\b(?:button|knopf|schaltfläche|taste|key|icon|symbol)\b", re.I), "button"))
QUOTED = re.compile(r"[\"“„”«»]([^\"“”„«»]{1,80})[\"”“«»]")
AROUND = re.compile(r"^(?:the|a|an|der|die|das|den|dem)\s+"
                    r"|\s+(?:button|icon|key|link|tab|entry|item|field|box|knopf|taste)$", re.I)
LINE = re.compile(r'\[(\d+)\] (.+?) "(.*?)"(?: in "(.*?)")?(?: \((.*)\))?$')
WORRIES = {"sign in": "signin", "close": "unsaved", "unsure": "unknown"}      # doer.RISKY -> a kind of the guard's own
PRESSES = {"enter", "space", "delete", "backspace"}     # keys that do something to whatever has the cursor


# ---------------------------------------------------------------- when

def blind(view) -> bool:
    """Does this window tell (nearly) nothing of itself? A dialog with its
    buttons and a page to write on do, however little that is."""
    return view.kind == "window" and len(view.items) < FEW_CONTROLS and len(" ".join(view.lines)) < FEW_WORDS \
        and not (view.dialog and view.items) and not any(i.role in ("field", "textbox", "document") for i in view.items)


def takes(client, view, action) -> bool:
    """Is this step of the agent's for the hand, though it did not say so? In
    a window that names no control at all, whatever it wants to do there: it
    would type and click without seeing what comes of it, or give up."""
    return action in IN_THE_WINDOW and blind(view) and not view.items and not why_not(client, view) \
        and client.__dict__.get("_by_hand", {}).get(("", view.signature(cursor=False)), 0) < SAME_TASK


def barred(client, view) -> str:
    """Why nothing of this window may be looked at, or ""."""
    context = {"app": view.app, "title": view.title, "url": view.url}
    if view.kept_out or view.window is not None and client._kept_out(view.window, view.url):
        return tr("Brepper keeps out of {name}.", name=view.program or view.title)
    if pc_guard.is_bank(context):
        return tr(pc_guard.NEVER_WHY["bank"])
    return tr(pc_guard.NEVER_WHY["admin"]) if pc_guard.is_admin(context) else ""


def why_not(client, view) -> str:
    """Why the hand cannot be used, in a sentence for the person, or ""."""
    if view.window is None:
        return tr("There is no window in front.")
    if barred(client, view):
        return barred(client, view)
    if not client.cfg.get("pc_pictures", True):
        return tr("For this I would have to look at a picture of the window. Settings > Recall & Do it lets me.")
    if getattr(client._model, "sees", None) is False:
        return tr("For this the model has to look at pictures, and this one cannot.")
    if sys.platform == "darwin":
        return tr("Moving the mouse there works on Windows and on Linux with X11 for now.")
    return ""


# ---------------------------------------------------------------- the parts of doer.py, made of what is here

class _Line:
    """doer.Planner's way to the model: the one of the task, with what
    local_model.py makes sure of (it stays in the person's own network,
    a stop ends the call)."""

    def __init__(self, model):
        self.model = model

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002 - the shape of requests.post
        return self.model._post(json, timeout, stream=False)


def planner_for(client):
    model = client._model
    planner = doer.Planner(model.url, model.model, model.key, session=_Line(model))
    return planner


class PageLine:
    """The page's controls for doer.TreeHand, over the one line to the
    browser extension (recall_server.Bridge)."""

    def __init__(self, bridge):
        self.bridge = bridge

    def request(self, op, timeout=6.0, **args) -> dict:
        try:
            return self.bridge.call(op, timeout=timeout, **args) or {}
        except Exception as e:  # noqa: BLE001 - the picture alone then
            return {"error": type(e).__name__}


class WindowHand:
    """A hand that also knows the controls the window tells of, as
    doer.TreeHand does for a page: listed ones are pressed as pc_agent
    presses them, by themselves and not by a place on a picture."""

    def __init__(self, hand, task):
        self.hand, self.task = hand, task
        self.pointer_model = getattr(hand, "pointer_model", True)

    def call(self, op, wait=doer.BRIDGE_REPLY_S, **args):
        task, desk = self.task, self.task.client.desk
        if op == "controls":
            view = task.look()
            return {"lines": [i.line() for i in view.items], "below": 0, "without": ("find",)} if view.items else {}
        number = doer.listed_number(args.get("number"))
        item = task.view.item(number) if number is not None else None
        if op in ("click_control", "choose", "move"):
            if item is None:
                return {"how": "no such control"}
            try:
                if op == "click_control":
                    desk.act(item.ref, "click")
                    return {"how": "clicked"}
                if op == "choose":
                    chose = desk.choose(item.ref, str(args.get("option") or ""), task.same_verdict(item))
                    return {"how": f"chose {chose}"}
            except Exception as e:  # noqa: BLE001 - the planner hears it and takes another way
                return {"how": f"failed ({str(e)[:120]})"}
            onto = task.listed(str(args.get("onto") or ""))
            if onto is None:
                return {"how": "that place is not in the list"}
            return self.hand.call("drag", wait, points=[list(item.ref.middle), list(onto.ref.middle)], absolute=True)
        if op == "holds":
            return {"text": desk.holds(item.ref)} if item is not None else {}
        if op == "put":
            return {"how": desk.act(item.ref, "set", args.get("text") or "")} if item is not None else {"how": "no such control"}
        if op == "drag" and item is not None:
            args.pop("number")
            return self.hand.call("drag", wait, box=tuple(item.ref.rect), **args)
        return self.hand.call(op, wait, **args)

    def close(self):
        self.hand.close()


class _Judged:
    """The hand behind a door: it acts only after the guard let this very
    step through, and never once the task is over."""
    ACTS = {"click_at", "click_share", "click_control", "drag", "keys", "move", "choose", "point", "page_text", "put"}

    def __init__(self, hand, task):
        self.hand, self.task = hand, task
        self.pointer_model = getattr(hand, "pointer_model", True)

    def __getattr__(self, name):
        return getattr(self.hand, name)

    def call(self, op, wait=doer.BRIDGE_REPLY_S, **args):
        task = self.task
        if op == "frame":
            task.allowed = task.told = False            # a new step
            task.still_open()
        shows = op == "point" and args.get("aim")       # Dexter shows a place and presses nothing
        if op in self.ACTS and not shows and (op == "point" or not task.allowed):
            raise doer.BridgeError("this step was not judged")      # where Dexter presses by itself nobody knows before
        if op not in ("let_go", "ring", "controls"):
            task.person_moved(self.hand)
            if op != "open" and not task.going():
                return {"how": "not done", "busy": "stopped"}
        if op == "wheel":
            task.tell(tr("Scrolling"))
        return self.hand.call(op, wait, **args)


# ---------------------------------------------------------------- one task of the hand

class _Task:
    """What work() hands to doer.run: the stop, the guard, the words. Its
    methods run on the worker's thread; what the person has to see goes
    through out to the thread of the turn."""

    def __init__(self, client, view, goal, what):
        self.client, self.view, self.window = client, view, view.window
        self.goal, self.what = goal, what
        self.out, self.answers, self.left = queue.Queue(), queue.Queue(), threading.Event()
        self.hand = None
        self.allowed = self.told = False
        self.focus = ""                 # the field that was clicked last, by its words
        self.granted = None             # allowed by the person, but the screen changed meanwhile: holds for the next step
        self.yes = ""                   # what kind of step they allowed just before this one, in a window that asked nothing
        self.blind = blind(view)

    # -- the stop
    def going(self) -> bool:
        return self.client._still(self.left)

    def is_set(self) -> bool:           # doer.run asks its "stopped" like a threading.Event
        return not self.going()

    def person_moved(self, hand):
        """On Windows the watch of pc_agent sees the person's mouse and keys. Elsewhere: the pointer."""
        if WINDOWS or not self.client._watching:
            return
        try:
            at = hand.call("pointer")
        except Exception:  # noqa: BLE001 - not known
            return
        put = at.get("commanded")
        if put and self.client.stops_on_touch and abs(at["x"] - put[0]) + abs(at["y"] - put[1]) > PERSON_PX:
            self.client.desk.watch.taken = True

    def elsewhere(self) -> str:
        """doer's leave: another window has the front now (a dialog that
        opened, a program). What can be read there is done by structure."""
        front = self.client.desk.front()
        if front is None or front.hwnd == self.window.hwnd or getattr(front, "own", False):
            return "" if self.client.desk.window(self.window.hwnd) else "the window is gone"
        return "another window is in front now"

    # -- looking
    def look(self):
        """The window as it is now, for the list and for the guard."""
        if WINDOWS or self.view.kind == "page":
            try:
                now = self.client._see()
                if now.hwnd == self.window.hwnd:
                    self.view = now
            except Exception as e:  # noqa: BLE001 - busy: as it was
                core.log.info("pc: hand: could not read the window: %s", type(e).__name__)
        return self.view

    def still_open(self):
        """Before each picture: a window may have become one that is none of
        our business (the page of a bank)."""
        now = self.client.desk.window(self.window.hwnd)
        if now is not None and self.view.kind == "page":
            self.look()
        elif now is not None:
            self.view.title = now.title
        why = barred(self.client, self.view)
        if why:
            raise doer.Halt(doer.Outcome("refused", tr("I got this far and stop here.") + " " + why))

    def listed(self, words):
        """The one control of these words, or None."""
        want = " ".join(_plain_name(words).lower().split())
        for fits in (lambda n: n == want, lambda n: want and want in n):
            hits = [i for i in self.view.items if i.ref is not None and fits(" ".join(i.name.lower().split()))]
            if len(hits) == 1:
                return hits[0]
        return None

    def free(self, x, y, to_x=None, to_y=None) -> str:
        """Why a press at x, y would not reach the window, or "". Our own
        answer window goes aside first."""
        if not WINDOWS:
            return ""
        import win_controls
        hwnd, cover = self.window.hwnd, self.client.desk.on_cover

        def over(px, py):
            top = win_controls.covered_by(hwnd, px, py)
            return 0 if top in win_controls._popups(hwnd) else top
        ends = [(x, y)] + ([(to_x, to_y)] if to_x is not None else [])
        ours = [p for p in ends if (top := over(*p)) and win_controls._window(top)[0] == os.getpid()]
        if ours and cover is not None:
            left, top = min(p[0] for p in ends) - 30, min(p[1] for p in ends) - 30
            cover((left, top, max(p[0] for p in ends) + 30 - left, max(p[1] for p in ends) + 30 - top))
            end = time.monotonic() + 0.5
            while time.monotonic() < end and any(over(*p) for p in ends):
                time.sleep(0.03)
        return "another window lies over that place" if any(over(*p) for p in ends) else ""

    # -- the words for the person
    def tell(self, words):
        """One step, said once."""
        if words and not self.told:
            self.told = True
            self.out.put(("say", words))

    # -- the guard
    def judge(self, step) -> str:
        """doer's guard: "" lets the step through, a reason tells the
        planner why not, doer.Halt ends the task."""
        self.allowed = False
        client, action = self.client, step["action"]
        if not self.going():
            return "stopped"
        if self.elsewhere():                        # it came up while the model thought
            return self.elsewhere()
        if action == "press":
            why = client._impossible({"action": "press", "number": 0, "text": _chord(step["keys"])}, None, self.view, self.goal)
            if why:
                return why
        item = self._item(step)
        if action == "type" and step.get("replace") and self._persons(item):
            return ("there is text of the person in it, and this would replace all of it. Nothing is typed there by the mouse: "
                    "use hand_back, words in a text are changed another way")
        verdict = self._verdict(step, item)
        words = self._words(step, item, long=False)
        whom = pc_receiver.check(client, {"action": action, "number": step.get("number") or 0, "text": str(step.get("text") or "")}, item, self.view, self.goal, verdict)
        if whom.wrong:                              # the chat of another one than was named
            client._wrong_one += 1
            client.steps.append(("hand", words, "not done: " + whom.wrong))
            if client._wrong_one >= 3:
                raise doer.Halt(doer.Outcome("refused", whom.says))
            return whom.wrong
        if verdict.level == "never":
            client.steps.append(("hand", words, "never"))
            raise doer.Halt(doer.Outcome("refused", client._handed_over(verdict, item)))
        mark, asks = (verdict.kind, words), (step.get("there") or {}).get("asks")
        # "Really delete?" right after a deletion they allowed is the same question again.
        again = bool(asks) and action == "click" and verdict.level == "ask" and self.yes == verdict.kind
        self.yes = ""                   # it holds for the very next step only
        if verdict.level == "ask" and self.granted != mark and not again:
            if not self._ask(verdict, self._words(step, item, long=True) + client._about(item, self.view) + (whom.line and "\n" + whom.line)):
                client.steps.append(("hand", words, "denied"))
                if verdict.kind in ("terms", "allow", "subscribe", "install", "account"):       # these can be gone around
                    return "the person said no to this step. Do not do it or anything with the same effect"
                raise doer.Halt(doer.Outcome("refused", tr("All right, I leave that.")))
            client._serious = client._serious or verdict.kind not in ("terms", "allow")
            client.desk.activate(self.window)
            if not self._as_before(step):
                self.granted = mark
                return "the window changed while the person was asked. Look at it as it is now, then take the step again"
        if verdict.level == "ask" and not again and not asks:
            self.yes = verdict.kind
        self.granted = None
        if not self.going():
            return "stopped"
        if action == "type":
            self.focus = item.name if item is not None else self.focus
        elif action in ("click", "double", "right"):
            self.focus = item.name if item is not None and item.role in pc_guard.FIELDS else ""
        self.allowed = True
        self.tell(self._told(step, words))
        return ""

    def _persons(self, item) -> bool:
        """Is this a document with text we did not write?"""
        value = self.client.desk.holds(item.ref) if item is not None and item.ref is not None and item.role == "field" and self.view.kind == "window" else ""
        return bool(value and value.strip()) and ("\n" in value.strip() or self.view.document == value[:400]) \
            and not any(ours and ours in value for ours in self.client._ours)

    @staticmethod
    def _told(step, words) -> str:
        """The step for the person to follow. The planner names a sign
        without words in its own way ("the red swatch in the toolbar"): then
        its sentence for the person, or only that there is a click."""
        target, there = str(step.get("target") or ""), step.get("there") or {}
        if not target or QUOTED.search(target) or there.get("reads"):
            return words
        return " ".join(str(step.get("say") or "").split())[:80] or tr("Clicking there")

    def _as_before(self, step) -> bool:
        try:
            return self.hand.call("same", at=step.get("at")).get("same") is True
        except doer.BridgeError:                    # a hand that cannot tell
            return False

    def _item(self, step):
        """What the step is about, as pc_agent's guard reads controls: a
        listed control as it is, else one made of the words of the
        instruction and of what the model reads at the place."""
        import pc_agent
        number, there = step.get("number"), step.get("there") or {}
        if number is not None:
            known = self.view.item(number) if self.view.kind != "page" else None
            if known is not None:
                return known
            m = LINE.match(step.get("line") or "")
            if m:
                return pc_agent.Item(int(m[1]), m[2], m[3], [s for s in (m[5] or "").split(", ") if s], m[4] or "")
        target, reads = step.get("target") or "", there.get("reads") or ""
        if not target and not reads:
            return pc_agent.Item(0, "field", self.focus) if step["action"] == "type" and self.focus else None
        quoted = QUOTED.findall(target)
        words = " ".join(quoted) or _plain_name(target)
        role = "field" if step["action"] == "type" or FIELD.search(target) else \
            next((role for look, role in ROLES if look.search(target)), "button" if reads or quoted else "clickable")
        name = words if quoted and reads.lower() in words.lower() else reads or words     # read in part only: the whole name
        return pc_agent.Item(0, role, name, shows=words if words.lower() != name.lower() else "", password=False)

    def _verdict(self, step, item):
        """pc_guard on this step. What the model fears only raises it."""
        client, view, there = self.client, self.view, step.get("there") or {}
        action = step["action"]
        if view.kind == "page":
            view = self.look()                      # what stands on the page now, for the guard
        text = _chord(step["keys"]) if action == "press" else str(step.get("text") or "")
        plain = {"action": action, "number": step.get("number") or 0, "text": text, "enter": False, "risk": "none"}
        context = client._context(view, plain)
        if not context.get("focus") and self.focus:
            context["focus"] = {"role": "field", "name": self.focus, "password": False}
        does = [there.get("does") or "none", str(step.get("risk") or "none")]
        asks = there.get("asks") or ""
        if action == "press" and PRESSES & set(_chord(step["keys"]).split("+")) and not context.get("focus") and step.get("frame"):
            now = client_look(self, step)           # nobody told what has the cursor: the picture does
            does.append(now["does"])
            asks = asks or now["asks"]
            if now["reads"]:
                context["focus"] = {"role": "button", "name": now["reads"], "password": False}
        if asks:
            context.update(dialog=True, near=(context.get("near") or "") + " " + asks)
        context["replaces"] = bool(step.get("replace")) and len(there.get("reads") or "") >= 45
        if action in ("drag", "draw"):
            onto = step.get("onto_there") or {}
            does.append(onto.get("does") or "none") if onto.get("does") not in ("none", "unsure") else None
            names = " / ".join(filter(None, (_plain_name(str(step.get("onto") or "")), onto.get("reads"))))
            judged = {"action": action, "control": {"role": "place", "name": names} if names else None,
                      "text": item.name if item is not None else "", "enter": False}
        else:
            judged = client._for_guard(plain, item, view)
        verdict = pc_guard.judge(judged, context)
        if verdict.level == "ok" and action == "type" and item is not None and client._tells(plain, item, view, self.goal):
            verdict = pc_guard.ask("share")
        if verdict.level == "ok" and action != "type":
            for worry in does:
                kind = WORRIES.get(worry) or pc_guard.RISKS.get(worry) or ("call" if worry == "call" else "")
                if kind and not (worry == "unsure" and action in ("drag", "draw")):
                    verdict = pc_guard.ask(kind)
                    if worry != "unsure":
                        break
        if verdict.level == "ok" and client.cfg.get("pc_ask") == "always" and action != "right":
            verdict = pc_guard.ask("risk")
        return verdict

    def same_verdict(self, item):
        """For a list: the entry that fits may be another one than was judged."""
        def check(entry):
            step = {"action": "choose", "number": item.number, "text": entry, "enter": False, "risk": "none"}
            if self.client._judge(step, item, self.view).level != "ok":
                raise RuntimeError("that entry has to be chosen by its full name")
        return check

    def _ask(self, verdict, command) -> bool:
        import pc_agent
        self.out.put(("ask", pc_agent.PcApproval(command, verdict.title, verdict.why, self.client.response_id)))
        while not self.left.is_set():
            with contextlib.suppress(queue.Empty):
                return self.answers.get(timeout=0.1)
        return False

    def _words(self, step, item, long):
        """The step in a sentence for the person."""
        import pc_agent
        client, view, action = self.client, self.view, step["action"]
        where = pc_agent._short(view.program or view.title, 40)
        if action == "drag":
            what = item.name if item is not None else ""
            onto = _plain_name(str(step.get("onto") or "")) or (step.get("onto_there") or {}).get("reads") or ""
            return tr("Drag “{what}” onto “{onto}” in {where}", what=what, onto=onto, where=where) if long else \
                tr("Dragging “{what}” onto “{onto}”", what=pc_agent._short(what, 40), onto=pc_agent._short(onto, 40))
        if action == "draw":
            say = " ".join(str(step.get("say") or "").split())[:120]
            return tr("Hold the mouse button and move it in {where}", where=where) + (f": {say}" if say else "") if long else \
                say or tr("Drawing with the mouse")
        text = _chord(step["keys"]) if action == "press" else str(step.get("text") or "")
        plain = {"action": "click" if action == "right" else action, "number": 0, "text": text, "enter": False}
        if item is not None and item.shows and not long:
            item = dataclasses.replace(item, shows="")        # what stands there is enough to follow it
        return client._say(plain, item, view, long=long)

    # -- typing
    def type(self, text):
        """Into the task's window, as pc_agent types."""
        if not self.allowed:
            raise doer.BridgeError("this step was not judged")
        import pc_windows
        client = self.client
        size = pc_windows.PASTE_FROM - 1 if self.blind and len(text) <= KEYED_MOST else len(text) or 1
        for at in range(0, len(text), size):
            try:
                taken = client._keys(text[at:at + size], self.window)
            except RuntimeError as e:               # the cursor is in a password field
                raise doer.Halt(doer.Outcome("refused", str(e))) from None
            if not taken:
                raise doer.BridgeError("the window did not take the text")


def client_look(task, step) -> dict:
    """What the keys of a step do, read off the picture."""
    try:
        return task.planner.keys_do(_chord(step["keys"]), step["frame"])
    except Exception as e:  # noqa: BLE001 - then nobody knows
        core.log.info("pc: hand: no word on the keys: %s", type(e).__name__)
        return {"reads": "", "does": "unsure", "asks": ""}


def _plain_name(target) -> str:
    """The words of a target without what is around them: 'the "Save" button' is Save."""
    quoted = QUOTED.findall(target or "")
    if quoted:
        return " ".join(quoted)
    out = " ".join(str(target or "").split()).rstrip(".")
    for _ in range(2):
        out = AROUND.sub("", out)
    return out


def _chord(keys) -> str:
    return "+".join(doer.KEY_NAMES.get(str(k).strip().lower(), str(k).strip().lower()) for k in keys).replace("super", "win")


# ---------------------------------------------------------------- the work

def task_for(client, view, goal, what):
    """What a hand asks for one move that was judged already (pc_moves.py)."""
    task = _Task(client, view, goal, what)
    task.left = getattr(client._here, "left", None) or task.left
    return task


def bare_hand(task):
    """The mouse alone, for this window: it stops with the person and goes
    only where nothing of another window lies."""
    client, cfg = task.client, task.client.cfg
    if doer.uses_dexter(cfg):
        DEXTER.ensure(cfg, log=core.STATE_DIR / "dexter-server.log")
        return doer.Bridge(cfg["do_dexter_python"].strip())
    import pc_place
    import screen_hand
    hand = screen_hand.for_this_desktop(still=task.going, own=client.desk.watch.own, free=task.free)
    return pc_place.Turns(hand, client.desk, task.window) if isinstance(client.desk, pc_place.Place) else hand


def _hand(task):
    """The hand for this window, as doer.run uses it."""
    client = task.client
    hand = bare_hand(task)
    bridge = client.desk.bridge
    if task.view.kind == "page" and bridge is not None:
        hand = doer.TreeHand(hand, PageLine(bridge))
    elif WINDOWS:
        hand = WindowHand(hand, task)
    return _Judged(hand, task)


def _run(task, whole):
    """The worker: the task by doer.run; ("end", Outcome) or ("failed", exception) at the end."""
    import pc_agent
    client, cfg = task.client, task.client.cfg
    client._here.left = task.left
    try:
        task.hand = _hand(task)
        try:
            task.hand.call("open", url=(cfg.get("do_dexter_url") or "").strip(), window=task.window.hwnd)
            task.planner = planner_for(client)
            goal = task.goal if whole else f"{task.what}\n(This is one part of: {task.goal}\nDo this part only.)"
            spoken = {"de": "German", "en": "English"}.get(pc_agent.tongue(task.goal) or i18n.language())
            goal += f"\n(say, summary, answer and reason: in {spoken}.)" if spoken else ""
            named = f"{time.strftime('%Y-%m-%d-%H%M%S')}-{task.window.hwnd}"
            trace = core.STATE_DIR / "do-runs" / named if cfg.get("do_trace") else None
            left = max(5.0, client._end - time.monotonic()) if client._end else doer.BUDGET_S
            out = doer.run(goal, task.planner, task.hand, task.type, task, budget_s=left, trace=trace, ask=_asking(cfg),
                           guard=task.judge, leave=task.elsewhere, planned=False, reading=False)
        finally:
            task.hand.close()
        task.out.put(("end", out))
    except pc_agent._Stop:
        task.out.put(("end", doer.Outcome("stopped")))
    except Exception as e:  # noqa: BLE001 - told on the thread of the turn
        task.out.put(("failed", e))


def _asking(cfg):
    """The person's own bot, for facts about them, when they allowed it."""
    if not cfg.get("do_ask_bot") or not bot.configured(cfg):
        return None
    cfg = dict(cfg)
    return lambda question: bot.look_up(cfg, question)


_ABOUT = r"(?:(?:ca\.?|circa|etwa|ungefähr|rund|about|approximately|approx\.?|around|roughly)\s*)?"
_SPOT = rf"(?:\(\s*{_ABOUT}\d{{2,4}}\s*(?:px)?\s*[,;/|]\s*{_ABOUT}\d{{2,4}}\s*(?:px)?\s*\)|\(?\s*{_ABOUT}x\s*[=:≈]\s*\d{{2,4}}\s*(?:px)?\s*,?\s*(?:und\s+|and\s+)?y\s*[=:≈]\s*\d{{2,4}}\s*(?:px)?\s*\)?|\d{{3,4}},\s?\d{{3,4}}\b)"
_AT = r"(?:(?:der|den|dem|die|the)\s+)?(?:(?:position|punkt|point|stelle|koordinaten?|coordinates?)\s+)?"
MEASURED = [re.compile(p, re.I) for p in (
    rf"\s*\b(?:von|ab|bei|from|at)\s+{_ABOUT}{_AT}{_ABOUT}{_SPOT}(?:[^().,;:]{{0,40}}?)\b(?:nach|bis|zur?|to)\s+(?:zur?\s+|to\s+)?{_ABOUT}{_AT}{_ABOUT}{_SPOT}",
    rf"\s*\((?:[^()]*?\b)?(?:von|bei|from|at|position|positions?)?\s*{_ABOUT}{_AT}{_ABOUT}{_SPOT}[^()]*\)",
    rf"\s*\((?:[^()]*?)\d{{2,4}}\s*,\s*\d{{2,4}}\s*(?:bis|nach|to|-|–)\s*{_ABOUT}\d{{2,4}}\s*,\s*\d{{2,4}}\s*\)",
    rf"\s*\b(?:bei|ab|von|nach|bis|zur?|at|from|to)\s+{_ABOUT}{_AT}{_ABOUT}{_SPOT}",
    rf"\s*{_ABOUT}{_SPOT}")]


def unmeasured(what, goal) -> str:
    """What the hand is told, without places in pixels. The model that asks for the hand has a list of controls and no
    picture: "drag from (200, 150) to (350, 250)" is made up, and the line begins beside the drawing board. Where that
    is, the hand sees. Numbers the person said themselves stay."""
    said = set(re.findall(r"\d+", goal))
    out = what
    for rx in MEASURED:
        out = rx.sub(lambda m: m[0] if said & set(re.findall(r"\d+", m[0])) else "", out)
    out = re.sub(r"\s*\(\s*(?:(?:ca|circa|etwa|z\. ?b|e\. ?g|about|approx|bei|von|bis|nach|at|from|to)\b\.?\s*)*[.,;:]?\s*(?:\)|(?=[,;:]))", "", out, flags=re.I)       # what is left of "(ca. 200, 150)"
    while out.count(")") > out.count("("):              # "(ca. von (150, 150) bis (300, 250))"
        out = re.sub(r"\s*\)(?=[^)]*$)", "", out, count=1)
    out = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", out)).strip(" ,;:")
    return out if len(re.findall(r"\w{2,}", out)) >= 2 else what


def work(client, what, view, goal, history):
    """what is to be done with the mouse in view's window; a part of the task
    (a window that tells of itself), or all of it (one that does not). Yields
    what a turn of pc_agent yields; the view afterwards. client.outcome is
    set when the whole task is over with it."""
    tried = client.__dict__.setdefault("_by_hand", collections.Counter())
    whole = blind(view)
    what = what if whole else unmeasured(what, goal)
    key = "" if whole else what.casefold(), view.signature(cursor=False)
    why = why_not(client, view)
    here = "stuck", view.hwnd, urlsplit(view.url).hostname or ""
    if not why and (tried[key] >= SAME_TASK or tried[here] > SAME_TASK or tried["said", what.casefold()] > SAME_TASK):        # (in other words, on a screen a little different: it is the same place)
        why = tr("The mouse did not get any further there.")
    if why:
        tried["no"] += 1
        history.append(f"wanted to use the mouse: not possible ({why})")
        if whole or tried["no"] >= 2:
            client.outcome = "gave up"
            yield client._gave_up(why)
        return view
    tried[key] += 1
    tried["said", what.casefold()] += not whole
    texts = _texts(client, view)
    task = _Task(client, view, goal, what)
    done = threading.Thread(target=_run, args=(task, whole), name="pc-hand", daemon=True)
    done.start()
    out, told = None, ""
    try:
        while out is None:
            client._check()
            if client.desk.word != told:            # it waits for a pause of the person
                told = client.desk.word
                if told:
                    yield bot.Progress(told)
            try:
                kind, value = task.out.get(timeout=0.03)
            except queue.Empty:
                continue
            if kind == "say":
                yield bot.Progress(value)
            elif kind == "ask":
                task.answers.put((yield from client._permission(value)))
            elif kind == "failed":
                if _no_eyes(client, value):
                    return (yield from work(client, what, view, goal, history))
                raise value
            else:
                out = value
    finally:
        task.left.set()
        _dexter_rests(client.cfg)
    core.log.info("pc: hand: %s after %.1fs, %d steps", out.status, out.seconds, len(out.steps))
    client.steps.append(("hand", what, f"{out.status}: {out.summary}"))
    for step in out.steps:
        client.steps.append(("hand step", step.split(" -> ")[0][:200], step.partition(" -> ")[2][:200]))
    if out.status not in ("done", "stopped", "elsewhere"):       # half done: a text of the person is what it was before
        spoilt = client._wait(_put_back, client, view, texts, limit=12)
        if spoilt:
            client.outcome = "gave up"
            yield client._gave_up(spoilt)
            return view
    if out.status == "stopped":
        client._check()
        import pc_agent
        raise pc_agent._Stop("cancel")
    if out.status == "refused":
        client.outcome = "refused"
        yield out.summary
        return view
    said = pc_words(out.summary)
    if whole and out.status == "done":
        client.outcome = "done" if out.sure else "unsure"
        yield (out.answer or said or tr("Done.")) if out.sure else \
            tr("I did the steps, but I cannot see for sure that it worked. Please have a look.")
        return view
    if out.status == "stuck":                       # the same screen again would only take the same time again
        tried[key] = tried["", view.signature(cursor=False)] = SAME_TASK
        tried[here] += 1
        said = tr("I tried “{what}” several times, and nothing on the screen changed.", what=pc_words(out.summary)[:80]) if out.summary else \
            tr("Nothing I did there changed anything on the screen.")
    if whole and out.status in ("gave_up", "stuck", "limit"):
        client.outcome = "gave up"
        yield client._gave_up(tr(out.summary) if out.status == "gave_up" else said if out.status == "stuck" else tr("I found no way to do it."))
        return view
    did = "; ".join(s.split(" -> ")[0][:80] for s in out.steps[-4:])
    if out.status == "done":
        tried[here] = 0                             # it gets on there after all
        client._shown.append(said)
        history.append(f"with the mouse: {what}: done{'' if out.sure else ', it seems'}. {said}")
    elif out.status == "elsewhere":
        history.append(f"with the mouse: {said or did or 'nothing yet'}; the task goes on in another window now")
    else:
        history.append(f"with the mouse: {what}: did not work out. {said}")
    return client._look_at()


def _texts(client, view) -> list:
    """The texts that stand in the window's documents before the hand works there."""
    if view.kind != "window":
        return []
    out = []
    for i in view.items:
        if i.role == "field" and not i.password and i.ref is not None:
            value = client.desk.holds(i.ref)
            if value and value.strip():
                out.append((i.ref, value))
    return out[:12]


def _put_back(client, view, texts) -> str:
    """After a task of the hand that failed: every text is what it was. Else a sentence for the person."""
    for ref, before in texts:
        now = client.desk.holds(ref)
        if now is not None and pc_text.lines(now) != pc_text.lines(before):
            client.desk.activate(view.window)
            if not pc_text.put_back(client.desk, ref, before, view.window):
                return tr("The text is no longer what it was. Ctrl+Z in there brings it back.")
            core.log.info("pc: hand: a text was put back")
    return ""


def pc_words(text) -> str:
    import pc_agent
    return pc_agent.defuse(" ".join(str(text or "").split()))[:400]


def _no_eyes(client, error) -> bool:
    """Did the model refuse the picture? Then it is not asked with one again."""
    model = client._model
    if isinstance(error, RuntimeError) and re.search(r"\b4\d\d\b|\bimage input\b|\bmmproj\b|\bmultimodal\b", str(error), re.I) and getattr(model, "sees", None) is None:
        core.log.info("pc: hand: the model took no picture")
        model.sees = False
        return True
    return False


def fact(client, question, notes, history) -> bool:
    """A question of the model that the person's own bot can answer (their
    address, a birthday), when they allowed it: asked there before the person
    is. True: the answer is in the notes. Generator."""
    ask = _asking(client.cfg)
    question = " ".join(str(question or "").split())[:300]
    asked = client.__dict__.setdefault("_facts", set())
    if ask is None or not question or question.casefold() in asked:
        return False
    asked.add(question.casefold())
    yield bot.Progress(tr("Asking your bot"))
    try:
        said = client._wait(ask, question, limit=65)
    except Exception as e:  # noqa: BLE001 - then the person is asked
        if type(e).__name__ in ("_Stop", "Stopped"):
            raise
        core.log.info("pc: the bot gave no fact: %s", type(e).__name__)
        return False
    if not said or said.strip(" .").casefold() == "unknown" or doer.payment_data(said, "") or pc_guard.secret_text(said):
        return False
    notes.append(f"The person's own assistant says to “{question}”: {said}")
    history.append(f"asked the person's assistant: {question}: it is under Found out")
    return True


# ---------------------------------------------------------------- Dexter's server, and what is kept of a task

def _dexter_rests(cfg):
    if doer.uses_dexter(cfg):
        t = threading.Timer(DEXTER_IDLE_S + 1, DEXTER.stop_if_idle, (DEXTER_IDLE_S, False))
        t.daemon = True
        t.start()


def pressing(client) -> bool:
    """Is a key that goes down now one this task presses itself, or its echo?"""
    watch = getattr(getattr(client, "desk", None), "watch", None)
    return watch is not None and (watch._own > 0 or time.monotonic() < watch._quiet_until)


def close():
    """Brepper ends: the server of Dexter that was started here too."""
    DEXTER.stop()


def keep(client, said):
    """The setting "keep each task's steps": those of a whole turn, for
    finding faults, beside the pictures of the hand (doer.Trace)."""
    if not client.cfg.get("do_trace") or not client.steps:
        return
    try:
        folder = core.STATE_DIR / "do-runs" / f"{time.strftime('%Y-%m-%d-%H%M%S')}-turn"
        doer.Trace(folder, said)                    # makes the folder, and clears the oldest
        (folder / "run.json").write_text(json.dumps(
            {"goal": said, "status": client.outcome, "steps": [list(s) for s in client.steps]}, ensure_ascii=False, indent=1,
            default=str), encoding="utf-8")
    except OSError as e:
        core.log.info("pc: the steps were not kept: %s", type(e).__name__)
