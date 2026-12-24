"""Two moves of "Do it" that are neither a click nor typing: one thing dragged
onto another, and words marked in a text.

    onto(step, view)                    where a drag goes: a control by its number or name
    drag(client, item, step, view)      with the real mouse, and whether it lies there then
    mark(client, item, words, view)     as dragging over them would; the next step works on them

Both are steps like any other: pc_agent.py asks pc_guard about them first
(for a drag, what it is dropped on decides: a bin, a chat, a button). A drag
uses the hand of the picture way (screen_hand.py, or Dexter where that is set
up), so the same holds for it: nothing of another window may lie over either
end, a move of the person's own mouse ends it, and Esc takes it back half way.

The end of a drag is often no control: a column with a heading, a list, a
folder. It is found by its words then, on a page by the page itself
(page_ops.js, dropAt), in a window by what is named there.
"""
import re
import time

import pc_guard
from i18n import tr

LISTS = ("list", "tree", "table")
MOVED = 12                  # pixels from where it was: less is a twitch of the layout


def _fold(text) -> str:
    import pc_agent                     # it imports this module
    return pc_agent.fold(text)


def _short(text, n) -> str:
    import pc_agent
    return pc_agent._short(text, n)


def onto(step, view):
    """The control a drag goes to, None when it is only words."""
    text = step["text"].strip()
    number = re.fullmatch(r"\W*(\d{1,4})\W*", text)
    if number:
        return view.item(int(number[1]))
    want = _fold(text)
    for fits in (lambda n: n == want, lambda n: re.sub(r"\W*\d+$", "", n) == want):
        hits = [i for i in view.items if i.number != step["number"] and i.name and fits(_fold(i.name))]
        if len(hits) == 1:
            return hits[0]
    return None


def target_name(step, view) -> str:
    """The words for where it goes, for the guard, the question and the record."""
    there = onto(step, view)
    return (there.name or there.shows or there.role) if there is not None else step["text"].strip(" []\"'„“”")


def _middle(rect):
    return round(rect[0] + rect[2] / 2), round(rect[1] + rect[3] / 2)


def _named_place(words, item, view):
    """Where words stand in a window, as the end of a drag: the list called
    that, or the one right under a heading of these words, else the words."""
    want, places = _fold(words), getattr(view, "places", None) or []
    lists = [(r, name) for r, what, name in places if what in LISTS and r[2] > 20 and r[3] > 20]

    def low(r):                                             # its free end: under the entries, where new ones go
        inside = [q[1] + q[3] for q, what, _ in places if what not in LISTS and r[0] <= q[0] + q[2] / 2 <= r[0] + r[2] and r[1] <= q[1] + q[3] / 2 <= r[1] + r[3]]
        end = max(inside, default=r[1])
        return r[0] + r[2] // 2, min(end + 14, r[1] + r[3] - 8) if end + 8 < r[1] + r[3] else r[1] + r[3] // 2
    own = [r for r, name in lists if _fold(name) == want]
    if own:
        return low(own[0])
    spots = sorted((abs(len(_fold(name)) - len(want)), r) for r, what, name in places if what not in LISTS and want in _fold(name))
    if not spots:
        return None
    r = spots[0][1]
    under = [q for q, _ in lists if 0 <= q[1] - r[1] - r[3] + 4 <= 60 and min(q[0] + q[2], r[0] + r[2]) - max(q[0], r[0]) > 0.4 * min(q[2], r[2])]
    return low(min(under, key=lambda q: q[1])) if under else _middle(r)


def _lies(client, item, view):
    """Where the thing is now, on the screen; None when it cannot be told."""
    import pc_show
    if view.kind == "page":
        now = pc_show._boxes_of(client.desk.bridge)
        now.window, now.hwnd = view.window, view.hwnd
        same = [i for i in now.items if i.role == item.role and i.name == item.name]
        return pc_show.rect_of(same[0], now) if len(same) == 1 else None
    if item.ref is None or getattr(item.ref, "_ref", None) is None:
        return None
    import win_controls
    now = [c for c in win_controls.controls(view.hwnd, painted=False) if c.role == item.role and c.name == item.name]
    return tuple(now[0].rect) if len(now) == 1 else None


def drag(client, item, step, view) -> str:
    """Drags item to the place the step names; how it went, for the model."""
    import pc_picture
    import pc_show
    there, name = onto(step, view), target_name(step, view)
    start = pc_show.rect_of(item, view)
    if start is None:
        return "failed: it is not on the screen; scroll to it first"
    if there is not None and there is not item:
        rect = pc_show.rect_of(there, view)
        end = _middle(rect) if rect else None
    elif view.kind == "page":
        at = client.desk.bridge.call("drop", timeout=6, words=name, number=item.number)
        if at.get("there"):
            return f'it is in "{name}" already'
        x, y, k = pc_show.page_area(view)
        end = round(x + at["x"] * k), round(y + at["y"] * k)
        if rect_moved(client, item, view, start):           # the page scrolled to it
            start = _lies(client, item, view) or start
    else:
        end = _named_place(name, item, view)
    if end is None:
        return f'failed: "{name}" is not on the screen'
    task = pc_picture.task_for(client, view, client._goal, name)
    hand = pc_picture.bare_hand(task)
    try:
        hand.call("open", url="", window=view.hwnd)
        out = hand.call("drag", points=[list(_middle(start)), list(end)], absolute=True)
    finally:
        hand.close()
    if out.get("how") != "dragged":
        return f"failed: {out.get('busy') or out.get('how') or 'the mouse did not get there'}"
    for _ in range(4):
        time.sleep(0.2)
        now = _lies(client, item, view)
        if now is None or abs(now[0] - start[0]) + abs(now[1] - start[1]) > MOVED:
            break
    if now is None:
        return f'dragged onto "{name}"; it is no longer where it was'
    if abs(now[0] - start[0]) + abs(now[1] - start[1]) <= MOVED:
        return f'dragged onto "{name}", but it lies where it was: nothing there took it'
    near = abs(_middle(now)[0] - end[0]) <= max(now[2], 60) and abs(_middle(now)[1] - end[1]) <= max(400, 3 * now[3])
    return f'dragged onto "{name}", ' + ("it lies there now" if near else "it lies somewhere else now: look where")


def rect_moved(client, item, view, start) -> bool:
    now = _lies(client, item, view)
    return now is not None and abs(now[0] - start[0]) + abs(now[1] - start[1]) > 3


ROWS = ("list item", "row", "data item")            # not the tree beside it: "Bilder" stands there too


def listed(words, view):
    """(the entries of a list these words name, the names that stand in none). One name per line, or numbers."""
    rows, found, missing = [i for i in view.items if i.role in ROWS and i.ref is not None], [], []
    if view.kind == "page" or not rows:
        return [], []
    by_name = lambda p: next((i for i in rows if _fold(i.name) == _fold(p)), None) or next((i for i in rows if _fold(i.name) == _fold(re.sub(r"\.\w{2,4}$", "", p))), None)  # noqa: E731
    parts = [words] if by_name(words) else [p for p in re.split(r"\n|\s*[|;,]\s*", words) if p.strip()]
    for p in (p.strip(" \t\"„“”-•") for p in parts):
        at = by_name(p) or (next((i for i in rows if i.number == int(p.strip("[]"))), None) if re.fullmatch(r"\[?\d{1,4}\]?", p) else None)
        if at is None:
            missing.append(p)
        elif at not in found:
            found.append(at)
    return found, missing


def mark(client, item, words, view) -> str:
    """Marks words in a text; how it went, for the model."""
    if view.kind == "page":
        args = {"number": item.number, "name": item.ref} if item is not None else {"number": 0}
        return str(client.desk.bridge.call("mark", timeout=8, text=words, **args).get("how") or "failed: the page did not answer")
    entries, missing = listed(words, view)
    if entries and missing:
        return "failed: the list has no entry " + ", ".join(f'"{_short(m, 40)}"' for m in missing[:4]) + ". One name per line, as the list shows them"
    if entries:
        n = client.desk.pick([i.ref for i in entries])
        return f"marked {n} of {len(entries)} entries: " + ", ".join(f'"{_short(i.name, 40)}"' for i in entries[:12]) if n == len(entries) else f"failed: only {n} of {len(entries)} entries are marked"
    how = client.desk.mark(item.ref if item is not None else None, words, view.window)
    n = re.fullmatch(r"marked (\d+)/(\d+)", how)
    return f'marked "{words[:80]}"' + (f" (place {n[1]} of {n[2]}; mark it again for the next one)" if n else "")


def look_now(client, view) -> str:
    """How the marked words look after a step, "" when nothing says so."""
    try:
        return client.desk.look_of_mark(view)
    except Exception:  # noqa: BLE001 - an older extension, a program that is busy
        return ""


def say(step, item, view, long=False) -> str:
    """The step in a sentence for the person."""
    name = _short(item.name, 180 if long else 40) if item is not None else ""
    if step["action"] == "mark":
        return tr("Marking “{words}”", words=_short(step["text"], 60))
    to = _short(target_name(step, view), 120 if long else 40)
    if not long:
        return tr("Dragging “{what}” onto “{onto}”", what=name, onto=to)
    where = _short(view.program or view.title, 40)
    site = pc_guard.host_of(view.url)
    return tr("Drag “{what}” onto “{onto}” in {where}", what=name, onto=to, where=f"{where}, {site}" if site and where else site or where)


def impossible(step, item, view) -> str:
    """Why such a step cannot be taken at all, for the model."""
    if not step["text"].strip():
        return "The text is missing: " + ("where it goes, a number or words." if step["action"] == "drag" else "the words to mark.")
    if step["action"] == "drag":
        if item is None:
            return f"There is no control {step['number']} on the screen. Give the number of what is dragged."
        there = onto(step, view)
        if there is item:
            return "That is the thing itself. Give the number or the words of where it goes."
        if there is None and re.fullmatch(r"\W*\d{1,4}\W*", step["text"]) and view.item(int(re.sub(r"\D", "", step["text"]))) is None:
            return f"There is no control {step['text']} on the screen."
    elif step["number"] > 0 and item is None:
        return f"There is no control {step['number']} on the screen."
    return ""


# "Mach das Wort fett" is an order whatever the model takes it for: it is done, and not looked up
ORDER = re.compile(r"\s*(?:bitte\s+|please\s+)?(?:mach|stell|setz|zieh|schieb|verschieb|nimm|streich|änder|ersetz|lösch|dreh|make|set|drag|move|take|change|replace|delete|turn)e?\b(?!\s+(?:mir|dir|uns|me|us)\b)", re.I)
PULLS = re.compile(r"\b(?:zieh\w*|schieb\w*|verschieb\w*|drag\w*|pull\w*|move\w*)\b", re.I)
MARKS = re.compile(r"\b(?:markier\w*|auswähl\w*|select\w*|highlight\w*|mark)\b", re.I)
QUOTED = re.compile(r"[\"“”„«»‚‘’']([^\"“”„«»‚‘’']{2,80})[\"“”„«»‚‘’']")


def lies_there(client, goal, alone=False) -> bool:
    """Is the last thing done a drag of what the task names to where the task
    says, and was it seen there? Lists do not say in words which entry is whose.
    alone: only when that is the whole task."""
    if alone and re.search(r"[,;]|\b(?:und|dann|danach|sowie|and|then)\b", goal, re.I):
        return False
    last = next((s for s in reversed(client.steps) if s[0] not in ("done", "read", "wait", "scroll")), None)
    m = re.match(r'dragged \S.*? "(.+)" to "(.+)"$', last[1]) if last and last[0] == "drag" and "it lies there now" in last[2] else None
    said = set(_fold(goal).split())
    return bool(m) and all(set(_fold(w).split()) <= said for w in m.groups())


def surer(client, words, view):
    """(the control, what to do instead) when the mouse is wanted for a drag
    of a listed thing, or to mark words that stand in a listed text: the steps
    of this file know both ends, the picture has to guess them. Else None."""
    said = [_fold(w) for w in QUOTED.findall(words)]
    if MARKS.search(words):
        for i in view.items:
            if i.role not in ("field", "textbox", "textarea", "document") or i.password:
                continue
            try:
                text = client.desk.bridge.call("holds", timeout=3, number=i.number, name=i.ref).get("text") if view.kind == "page" else client.desk.holds(i.ref)
            except Exception:  # noqa: BLE001 - it does not say: then the picture
                continue
            hit = next((w for w in QUOTED.findall(words) if text and _fold(w) in _fold(text) and _fold(w) != _fold(i.name)), None)
            if hit:
                return i, f'Take the step mark: number {i.number}, text "{_short(hit, 60)}" (all the words that are meant). The mouse would carry them off.'
    if PULLS.search(words):
        what = [i for i in view.items if i.name and _fold(i.name) in said and i.role not in ("heading", "text")]
        if len(what) == 1:
            return what[0], f'Take the step drag: number {what[0].number}, and in text where it goes (a number or its words). It knows both places, the mouse alone guesses.'
    return None


def over_marked(step, item, steps):
    """Typing into the very text whose words were marked just now means these
    words, not all of the text: then it goes in with the keyboard, over them.
    (the step, the control) as they are meant."""
    if step["action"] != "type" or item is None or item.role not in (*pc_guard.FIELDS, "combobox") or not steps:
        return step, item
    last = steps[-1]
    if last[0] != "mark" or not last[2].startswith("marked"):
        return step, item
    return {**step, "number": 0}, None
