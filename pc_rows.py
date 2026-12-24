"""Windows of programs side by side, for "Do it".

"Ich habe vier Taschenrechner auf, die liegen alle übereinander, leg sie
nebeneinander", "Öffne zwei Editoren nebeneinander", "Alle Fenster
nebeneinander". With the mouse that is a dozen steps that go wrong; here one
question to the model says which windows are meant, and they are put there.
How many of them is read from the words, never left to the model. "Die beiden",
"the right one" after that mean the windows that were laid there.

    turn(client, said, talk)  -> True when that was the turn

A generator like the turns of pc_agent.PcClient. The two that are in front, and
two named programs, need no model: pc_commands.py ("side_by_side").
"""
import re
import time
from dataclasses import replace

import core
import pc_open
import pc_windows as pw
from i18n import tr

MOST = 9
LASTS_S = 180           # so long "put them back" means these windows
THOSE_S = 600           # so long "those", "the two", "the right one" do
MAYBE = re.compile(r"nebeneinander|neben einander|nebenander|untereinander|übereinander|über einander|gekachelt|kachel|\banordne|\bordne\b.*fenster|fenster.*\b(?:ordne|aufteil|verteil)|"
                   r"side[ -]by[ -]side|next to each other|on top of each other|\btile\b|\barrange\b.*windows?", re.I)
MANY = re.compile(r"\b(?:öffne|starte?|mach|open|start|launch)\b.{0,20}\b(?:zwei|drei|vier|fünf|sechs|two|three|four|five|six|[2-6])\b", re.I)
BACK = re.compile(r"\W*(?:(?:bitte|nein|doch|ok|okay|please|no)\W+)*(?:mach|leg|stell|schieb|put|undo)\w*\W*(?:(?:sie|die|das|alles?|es|them|it|that|bitte|fenster|windows|wieder|mal|alle|all)\W+)*"
                  r"(?:rückgängig|zurück|wie vorher|wie (?:sie|es) war(?:en)?|back)?(?:\W+bitte)?\W*", re.I)
COUNTS = {2: r"zwei|beiden?|two|both|2", 3: "drei|three|3", 4: "vier|four|4", 5: "fünf|five|5", 6: "sechs|six|6", 7: "sieben|seven|7", 8: "acht|eight|8", 9: "neun|nine|9"}
# "zwei Reihen", "3 Minuten" say nothing of how many windows
COUNT = re.compile(r"\b(?:" + "|".join(f"(?P<n{n}>{words})" for n, words in COUNTS.items()) + r")\b(?!\W+(?:reihen|spalten|zeilen|bildschirm\w*|monitor\w*|minuten|sekunden|rows|columns|lines|screens|minutes|seconds)\b)", re.I)
KNOWN = re.compile(r"\b(?:beiden?|both)\b|\b(?:die|diese|the|those|these)\s+(?:" + "|".join(COUNTS.values()) + r")\b", re.I)      # "the three": a group both know
ONLY = re.compile(r"\b(?:nur|bloß|only|just)\b", re.I)
REST = re.compile(r"\b(?:ander(?:e|en)|übrigen?|restlichen?|rest|others?|remaining)\b.{0,40}\b(?:minimier\w*|minimi[sz]e\w*|ausblend\w*|hide)\b|\b(?:minimier\w*|minimi[sz]e|hide)\b.{0,20}\b(?:ander(?:e|en)|übrigen?|restlichen?|rest|others?|remaining)\b", re.I)
EVERY = re.compile(r"\b(?:alle[snrm]?|jede[snrm]?|sämtliche\w*|fenster|desktop|bildschirm|all|every\w*|each|windows?|screen)\b", re.I)
BESIDE = re.compile(r"\b(?:daneben|nebendran|nebenan|nebenher|nebenbei|nebeneinander|neben (?:den|das|die|dem)|beside|alongside|next to (?:it|that|the|each)|side[ -]by[ -]side)\b", re.I)
JOINS = re.compile(r"\b(?:noch|auch|dazu|hinzu|daneben|too|also|as well|add)\b", re.I)
ASK = """Someone talks to an assistant on their computer about the windows of their programs. You get the programs that have windows open, each with the number of its windows, and what they said.
what:
 "arrange": windows are to lie side by side, below each other, tiled, so that all are seen; also when programs are to be opened for that ("open Word and Paint side by side"), and when fewer of them are to stay ("only three of them, minimize the rest").
 "open": several windows of one program are to be opened, and nothing is said of how they lie ("open three editors").
 "no": anything else: it is about pictures, texts, columns, photos, tabs of the browser or things inside a document; or several things of different kinds are to be opened or done.
all: true if they mean every open window, whatever the program.
same: true if they name no program and only point at the windows that were put side by side just now ("those", "them", "the two", "die", "sie", "daraus", "davon"). With a program named ("the two browsers", "die beiden Editoren") false, and the program in programs.
programs: the numbers of the programs listed that they mean. Speech recognition may have written a name slightly wrong.
missing: names of programs they want there that are not in the list, as one would find them in the start menu.
fresh: how many NEW windows they want opened of the program they name ("open four calculators": 4). 0 when they mean those that are open already ("the calculators I have", "I have four calculators open")."""
SCHEMA = {"type": "object", "properties": {"what": {"type": "string", "enum": ["arrange", "open", "no"]}, "all": {"type": "boolean"}, "same": {"type": "boolean"}, "programs": {"type": "array", "items": {"type": "integer"}, "maxItems": 9},
                                           "missing": {"type": "array", "items": {"type": "string"}, "maxItems": 4}, "fresh": {"type": "integer"}},
          "required": ["what", "all", "same", "programs", "missing", "fresh"], "additionalProperties": False}
_last = {}              # "was": [(window, placement)], "at": when, to put them back
_laid = []              # (when, [(hwnd, part)]) of the last few times, the newest at the end


def maybe(said) -> bool:
    return len(said) < 300 and (MAYBE.search(said) or MANY.search(said) or REST.search(said) and count(said)) not in (None, 0)


def count(said) -> int:
    """How many windows the words speak of, 0 when they do not say. "Von den vier nur zwei": the two."""
    only = ONLY.search(said)
    found = [m for m in COUNT.finditer(said) if only is None or m.start() > only.start()] or list(COUNT.finditer(said))
    return int((found[0] if only else found[-1]).lastgroup[1:]) if found else 0


def remember(windows, parts):
    _laid.append((time.monotonic(), [(w.hwnd, part) for w, part in zip(windows, parts)]))
    del _laid[:-6]


def laid() -> list:
    """The handles of the windows that were put side by side last, in their order; [] when that is long ago."""
    return [h for h, _ in _laid[-1][1]] if _laid and time.monotonic() - _laid[-1][0] < THOSE_S else []


def side(w) -> str:
    """Where a window lies among those side by side ("left", "right", "top left" …); "" when it is none of them, or is there no more."""
    if w is None or getattr(w, "hwnd", 0) not in laid() or w.minimized or getattr(w, "maximized", False):
        return ""
    left, top, width, height = next(part for h, part in _laid[-1][1] if h == w.hwnd)
    columns, rows = round(1 / width), round(1 / height)
    at = round(left / width)
    across = "" if columns == 1 else "left" if at == 0 else "right" if at == columns - 1 else "middle" if columns == 3 else f"number {at + 1} from the left"
    down = "" if rows == 1 else "top" if top < .01 else "bottom" if top + height > .99 else "middle"
    return f"{down} {across}".strip()


def grid(n, width, height, unit=1.0) -> list:
    """Parts of the screen for n windows, as pc_windows.SIDES has them: columns
    while each stays wide enough to be used, then rows of them."""
    columns = n
    while columns > 1 and width / columns < 420 * unit:
        columns -= 1
    rows = -(-n // columns)
    while rows > 1 and columns * (rows - 1) >= n:
        rows -= 1
    out = []
    for i in range(n):
        row = i // columns
        here = columns if row < rows - 1 else n - columns * (rows - 1)      # the last row fills the width
        out.append((i % columns / here, row / rows, 1 / here, 1 / rows))
    return out


def _back(said) -> bool:
    return bool(_last) and time.monotonic() - _last["at"] < LASTS_S and re.search(r"rückgängig|zurück|vorher|war|undo|back", said, re.I) is not None and BACK.fullmatch(said) is not None


def _some(windows, n, again) -> list:
    """n of these windows: those that lay side by side as so many before (again), else the ones used last."""
    here = {w.hwnd: w for w in windows}
    for at, row in reversed(_laid if again else []):
        those = [here[h] for h, _ in row if h in here]
        if len(those) == n and time.monotonic() - at < THOSE_S:
            return those
    return windows[:n]


def turn(client, said, talk):
    if _back(said):
        for w, place in _last["was"]:
            if place and pw.is_open(w):
                pw.place(w, place)
        _last.clear()
        client.outcome = "answered"
        yield tr("The windows are back.")
        return True
    if not maybe(said):
        return False
    client._load_model()
    yield from client._within_limit()
    groups = {}
    for w in pw.windows():
        groups.setdefault((w.exe, w.app_id if w.exe.lower() == "applicationframehost" else ""), []).append(w)
    groups = list(groups.values())
    listed = "\n".join(f"{i}. {ws[0].program}: {len(ws)}" for i, ws in enumerate(groups, 1))
    open_now = {w.hwnd: w for ws in groups for w in ws}
    those, n, fewer = [open_now[h] for h in laid() if h in open_now], count(said), REST.search(said) is not None
    before = f"\n\nPut side by side just now: {', '.join(w.program for w in those)}" if those else ""
    try:
        found = client._ask_model([{"role": "system", "content": ASK}, {"role": "user", "content": f"Programs with open windows:\n{listed or 'none'}{before}\n\nThey say: {said}"}], SCHEMA, max_tokens=120)
    except RuntimeError:
        return False
    what, fresh = found.get("what"), found.get("fresh")
    fresh = min(fresh, MOST) if isinstance(fresh, int) and fresh > 0 else 0
    named = [groups[n - 1] for n in dict.fromkeys(found.get("programs") or []) if isinstance(n, int) and 0 < n <= len(groups)]
    missing = [str(x) for x in found.get("missing") or [] if str(x).strip()]
    if what not in ("arrange", "open") or what == "open" and (fresh < 2 or len(named) + len(missing) != 1):
        return False
    points = found.get("same") is True or found.get("all") is True and not EVERY.search(said) or fewer and not named
    if points and len(those) > 1 and what == "arrange" and not missing and not fresh:
        chosen = _some(those, n, KNOWN.search(said) is not None) if n else those
    elif (found.get("all") is True or fewer and not named) and what == "arrange" and not missing:
        chosen = [w for w in pw.windows() if not w.minimized]
        chosen = chosen[:n] if n else chosen
    elif fresh > 1 and len(named) + len(missing) == 1:      # "four calculators": of the one program they named
        chosen = yield from _opened(client, missing[0] if missing else named[0][0].program, fresh)
    else:
        chosen = [w for ws in named for w in (ws if len(named) + len(missing) == 1 else ws[:1])]
        if n and len(named) == 1 and not missing:
            chosen = _some(chosen, n, True)
        if len(chosen) == 1 and len(those) > 1 and JOINS.search(said) and chosen[0] not in those:       # "put Spotify beside them as well"
            chosen = [*those, *chosen]
        elif len(chosen) == 1 and len(named) == 1 and n > 1 and not missing and not fewer:              # "two browsers side by side", and one is open
            more = yield from _opened(client, chosen[0].program, n - 1)
            chosen = None if more is None else chosen + [w for w in more if w.hwnd != chosen[0].hwnd]
        for name in missing:
            chosen += yield from _opened(client, name, 1)
    if chosen is None:
        return True                             # said already why not
    core.log.info("pc: %d windows side by side (%s, %d opened)", len(chosen), what, fresh)
    if len(chosen) < 2:
        if missing or fresh or fewer:
            return False
        client.outcome = "gave up"
        yield tr("Only one window of it is open.") if chosen else tr("That needs two open windows.")
        return True
    if len(chosen) > MOST:
        chosen = chosen[:MOST]
    rest = [w for w in pw.windows() if fewer and not w.minimized and w.hwnd not in {c.hwnd for c in chosen}]
    ok = client._wait(_lay, chosen, rest)
    client.outcome = "answered" if ok else "gave up"
    names = {w.program for w in chosen}
    yield (tr("{n} windows are side by side.", n=len(chosen)) if len(names) > 1 or found.get("all") else
           tr("{n} windows of {name} are side by side.", n=len(chosen), name=chosen[0].program)) if ok else pw.why_not() or tr("That did not work.")
    return True


def _opened(client, name, n):
    """n new windows of the program. None when that is told already."""
    match = next((m for m in pc_open.find(name, ("program",), new=True) if m.score >= .6), None)
    if match is None or match.target.ask:
        return []
    have, out = {w.hwnd for w in pw.windows()}, []
    for _ in range(n):
        client._check()
        done = client._wait(pc_open.launch, replace(match.target, new=True, window=None))
        if not done.ok or done.window is None:
            break
        if done.window.hwnd in have:            # a program that has one window only
            if n > 1:
                client.outcome = "gave up"
                yield tr("{name} opens only one window.", name=match.target.name)
                return None
            return [done.window]
        have.add(done.window.hwnd)
        out.append(done.window)
    return out


def beside(old, new) -> bool:
    """The window that was just opened next to the one it belongs to; the new one stays in front."""
    again = next((w for w in pw.windows() if w.hwnd != new.hwnd and w.exe == new.exe and w.app_id == new.app_id and not w.minimized), None) or old
    if again is None or again.hwnd == new.hwnd or getattr(again, "own", False):
        return False
    return _lay([again, new], front=new)


def _lay(windows, rest=(), front=None) -> bool:
    """rest: those that go down into the taskbar. front: the one on top in the end, else the first."""
    was = [(w, pw.placement(w)) for w in [*windows, *rest]]
    width, height, unit = pw.screen_size(windows[0])
    ok, parts = True, grid(len(windows), width, height, unit)
    for w in rest:
        pw.minimize(w)
    for w, part in zip(windows, parts):
        ok = pw.snap(w, part, beside=windows[0]) and ok
    for w in sorted(windows[::-1], key=lambda w: front is not None and w.hwnd == front.hwnd):
        pw.activate(w)
    remember(windows, parts)
    _last.update(was=was, at=time.monotonic())
    return ok
