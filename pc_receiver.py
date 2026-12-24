"""Whom a message would reach: read off the window right before it is sent,
named in the question to the person, and compared with the one in the task.

    whom = pc_receiver.check(client, step, item, view, goal, verdict)
    whom.wrong      why it is not sent: the window shows another receiver
    whom.line       for the question: "It goes to: Petra Klein"

A message to the wrong person is the worst that "Do it" could do, and the
steps before cannot rule it out: a list may show a mark on one chat while
another one is open, a small model may take the row above. So nobody's word is
taken for it, neither the model's nor that of the list. What counts is what
the window itself says of the receiver, the surest first:

- the field "To" of a mail, with the names or addresses in it
- the message field, when it is called after them ("Message to Petra")
- the heading over the messages, in the same part of the window as the field
  the message stands in
- the title of the window

A heading may also be just "Messages". It is taken for a receiver when an
entry of the list or the title has the same name; else the person is told
what the window shows and what they said, and decides. The entry marked in
the list alone proves nothing and is called what it is.

Whom the task names is asked of the model, in the words of the task, and only
a name that stands there counts. When the window surely shows another one,
nothing is written or sent; the model is told to open the right chat first,
and when that does not work the person hears what stands in the way.
"""
import difflib
import json
import re
from dataclasses import dataclass, field

import core
import pc_guard
from i18n import tr

ROWS = ("list item", "row", "tree item", "treeitem", "option", "listitem", "gridcell")
ALSO_ROWS = ("link", "clickable", "card", "button")         # on many pages; a link may just as well be a part of the menu
BESIDE = ("text", "button", "text on the picture", "link", "switch")     # what a heading can be made of
AFTER = r"(?:an|to|empfänger\w*|recipients?|à|para|a|aan|do|komu|til|till|destinat\w+)"
TO_FIELD = re.compile(rf"^\W*{AFTER}\s*(?:[:(*–-].*|(?:recipients?|empfänger|field|feld)\b.*)?$", re.I | re.S)
TO_LINE = re.compile(r"^\W*(?:an|to|empfänger|recipients?)\s*:\s*(\S.*)$", re.I)
FIELD_FOR = re.compile(r"\b(?:nachricht\w*|messages?|antwort\w*|reply|schreib\w*|write|type|text\w*|chat\w*|direktnachricht)\b.*?(?:\s(?:an|to|mit|with|für|for)\s+|\s*[@#]\s*)"
                       r"(.{2,60}?)(?:\s+(?:schreiben|senden|eingeben|verfassen|tippen|here|now))?\W*$", re.I)
GENERAL = re.compile(r"(?:(?:alle|all|neue?|new|meine|my|direkt|direct|ungelesene?|unread) )?(?:chats?|nachricht\w*|messages?|postein\w*|inbox|gesendet\w*|sent|entwürfe|entwurfe|drafts?|"
                     r"kontakte?|contacts?|alle|all|neu|new|anrufe?|calls?|gruppen?|groups?|kanale|channels?|status|archiv\w*|spam|papierkorb|trash|aktivitat\w*|activity|"
                     r"benachrichtigung\w*|notifications?|start\w*|home|suche\w*|search|mail|e mail|posteingang|unterhaltung\w*|conversations?|text|antwort\w*|reply)(?: \d+)?")
NOT_A_NAME = set("herr herrn frau dr prof mr mrs ms der die das dem den des an in im am aus vom zu the to a at from my mein meine meiner meinem unsere unserer gruppe group chat kanal channel and und of von".split())
BY_FORM = re.compile(r"\b(?i:schreibe?|antworte?|schicke?|sende?|sage?|frage?|melde|texte?|write|text|tell|send|message|ask|reply|answer|mail|e-?mail)\b\s+"
                     r"(?i:(?:mal|bitte|doch|schnell|kurz|please)\s+)*(?:(?:eine?n?|the|a|an)\s+\w+\s+)?(?:(?:an|to|in)\s+)?(?:(?:der|dem|den|die|das|the|meine[rmn]?|my)\s+)?"
                     r"((?:[A-ZÄÖÜ][\w'’-]+\s?){1,3})")

STOPPED = ("_Stop", "Stopped")         # the person's stop goes on its way (pc_agent, local_model)

WHOM = """Someone gives an order to an assistant on their computer. To whom shall something be written, sent or answered in it? Answer with the name exactly as it stands in the order: a person, a group, a company or an address, without "to". People who are only spoken of in the message itself are not it.
Empty when the order names nobody, or only says "him", "her", "them", "here", "back"."""
WHOM_SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False}


@dataclass
class Shown:
    """One thing the window says of the receiver."""
    how: str            # "to", "field", "head", "title", "row"
    words: str
    sure: bool = False  # it is a name for certain, not just a heading


@dataclass
class Check:
    wrong: str = ""     # for the model: why nothing is done
    says: str = ""      # the same for the person, when it ends there
    line: str = ""      # for the question
    who: str = ""       # the receiver as the window shows it
    again: str = ""     # the very message that was sent to them already
    press: tuple = ()   # this button with all that the fields hold now: pressed twice it would send twice
    shown: list = field(default_factory=list)


def _fold(text) -> str:
    import pc_agent
    return pc_agent.fold(text).replace("_", " ")


def _words(text) -> list:
    return [w for w in _fold(text).split() if w not in NOT_A_NAME]


def same(name, words) -> str:
    """Do the words shown there mean this name? "yes", "near" (spelled a
    little differently, half of the name, the letter before an address), "no"."""
    want, there = _words(name), _words(words)
    if not want or not there:
        return "near"

    def fits(w):
        """2: it stands there, 1: nearly."""
        best = 0
        for t in there:
            if w == t or w == t + "s" or t == w + "s" or min(len(w), len(t)) >= 5 and (w.startswith(t) or t.startswith(w)):
                return 2
            sounds = [x.replace("ph", "f").replace("th", "t").replace("ck", "k") for x in (w, t)]
            if sounds[0] == sounds[1] or min(len(w), len(t)) >= 4 and w[0] == t[0] and difflib.SequenceMatcher(None, w, t).ratio() >= 0.8:
                best = 1
        return best
    hits = [fits(w) for w in want]
    if all(h == 2 for h in hits):
        return "yes"
    if "@" in str(words) and sum(h == 2 for h in hits) and all(h or any(t == w[0] for t in there) for h, w in zip(hits, want)):
        return "yes"                                        # Jonas Weber is j.weber@…
    if all(hits):
        return "near"
    if "@" in str(words):
        return "near" if any(hits) or any(t in (w[0], "".join(x[0] for x in want)) for w in want for t in there) or not re.search(r"[a-z]{3}", str(words).split("@")[0], re.I) else "no"
    # "Anna Berger" was said and the entry is just "Anna"; but not "Anna Schulz"
    return "near" if any(hits) and len(there) < len(want) else "no"


def named(client, goal, entries=()) -> str:
    """Whom the task names as receiver, in its own words; "" for nobody."""
    known = getattr(client, "_named", None)
    if known is not None and known[0] == goal:
        return known[1]
    name = None
    try:
        said = client._wait(client._model.chat, [{"role": "system", "content": WHOM}, {"role": "user", "content": goal}],
                            max_tokens=40, temperature=0, schema=WHOM_SCHEMA, limit=12)
        name = str(json.loads(said).get("name") or "").strip(" .,:;\"'„“”")
    except ValueError:
        pass                                                # no JSON: a model without that
    except Exception as e:  # noqa: BLE001 — then by the form of the sentence
        if type(e).__name__ in STOPPED:
            raise
        core.log.info("pc: whom the task names is not known: %s", type(e).__name__)
    if name:
        words = set(_fold(goal).split())
        if not all(w in words or any(len(w) >= 4 and (x.startswith(w) or w.startswith(x) and len(x) >= 4) for x in words) for w in _words(name)):
            name = None                                     # made up
    if name is None:                                        # by the form of the sentence, when somebody there is called that
        hit = BY_FORM.search(goal)
        name = hit[1].strip() if hit and any(same(hit[1], first or " ".join(whole.split()[:3])) == "yes" for first, whole in entries) else ""
    client._named = goal, name
    return name


# ================================================================ what the window shows

def _first(words) -> str:
    """The name an entry of a list begins with."""
    return re.split(r" · |\n|, (?=\d)", str(words))[0].strip()


def entries_of(view) -> list:
    """The names the entries of lists there begin with, each with all of its
    words. Of a link only one that says more than a name: "Messages" in the
    menu is no person, "Petra Klein See you! 08:40" is."""
    out = []
    for i in view.items:
        first, whole = _first(i.name), _fold(f"{i.name} {i.group}")
        if len(first) > 1 and not GENERAL.fullmatch(_fold(first)) and (i.role in ROWS or i.role in ALSO_ROWS and len(whole) > len(_fold(first))):
            out.append((first, whole))
        elif len(first) > 1 and i.role in ALSO_ROWS and len(whole.split()) >= 3:
            out.append(("", whole))
    return out


def _is_entry(words, entries) -> bool:
    w = _fold(words)
    return len(w) >= 2 and not GENERAL.fullmatch(w) and any(w == _fold(first) or whole.startswith(w + " ") for first, whole in entries)


def _held(item) -> str:
    """What a field holds, whole where that is known."""
    value = str(getattr(item.ref, "value", "") or "")
    if value:
        return value
    held = next((s for s in item.state if s.startswith("holds")), "")
    return held.removeprefix("holds").strip().strip('"')


def _by_name(view) -> list:
    """The fields that say it themselves, in windows and on pages."""
    out = []
    for i in view.items:
        if i.role in ("field", "combobox", "textbox", "searchbox", "dropdown") and TO_FIELD.match(i.name or i.hint or "") and _held(i):
            out.append(Shown("to", _held(i), True))
    return out


def _of_field(name) -> list:
    hit = FIELD_FOR.search(name or "")
    words = hit[1].strip(" .…:") if hit else ""
    return [Shown("field", words, True)] if words and not re.fullmatch(r"(?:alle|all|everyone|dir|you|mir|me|uns|us|hier|here|ihn|sie|him|her)", words, re.I) else []


def _message_field(view, item):
    """The field the message stands in: the step's own, the one with the
    cursor, else the one with words in it nearest to the button."""
    fields = [i for i in view.items if i.role in ("field", "textbox", "textarea", "combobox") and getattr(i.ref, "rect", None)
              and not i.search and not TO_FIELD.match(i.name or "") and not pc_guard.searches(pc_guard.plain(i.name))]
    if item is not None and item in fields:
        return item
    focus = view.focus()
    if focus is not None and focus in fields and (item is None or item.role in ROWS):
        return focus
    at = getattr(getattr(item, "ref", None), "rect", None)
    full = [i for i in fields if _held(i) and "read only" not in i.state] or [i for i in fields if "read only" not in i.state]
    if not full or not at:
        return focus if focus in fields else full[0] if full else None
    return min(full, key=lambda i: abs(i.ref.rect[1] + i.ref.rect[3] / 2 - at[1] - at[3] / 2) + max(0, abs(i.ref.rect[0] + i.ref.rect[2] / 2 - at[0]) - i.ref.rect[2] / 2))


def _head(places, box) -> str:
    """The words of the first line over the messages: in the same part of the
    window as the field, whatever is at the top there."""
    left, top, w, _ = box
    over = [(r, what, words) for r, what, words in places if what in BESIDE and words and r[1] + r[3] <= top + 4 and r[2] > 2
            and (left - 30 <= r[0] <= left + w + 40)]
    over.sort(key=lambda p: (p[0][1], p[0][0]))
    while over:
        first = over[0][0]
        band = [p for p in over if abs(p[0][1] + p[0][3] / 2 - first[1] - first[3] / 2) <= max(first[3] * 0.7, 12)]
        if any(what != "button" for _, what, _ in band):
            return re.sub(r"^\W*(?:von|from|an|to|mit|with)\s*:\s*", "", " · ".join(words for _, what, words in sorted(band, key=lambda p: p[0][0]) if what != "button"), flags=re.I)
        named_ = [words for _, _, words in band if len(words.split()) >= 2 and not pc_guard.named(words)]
        if named_:                                          # the heading is a button in some: "Petra Klein, online"
            return named_[0]
        over = [p for p in over if p not in band]
    return ""


def _of_window(view, item, entries) -> list:
    out = []
    places = getattr(view, "places", None) or [(i.ref.rect, i.role, i.name) for i in view.items if getattr(i.ref, "rect", None)]
    f = _message_field(view, item)
    for i in view.items:                                    # a "To": what it holds, and the names in small boxes beside it
        r = getattr(i.ref, "rect", None)
        if i.role in ("field", "combobox", "dropdown") and TO_FIELD.match(i.name or i.hint or ""):
            near = [words for q, what, words in places if what in (*BESIDE, "list item") and words and not TO_FIELD.match(words) and not pc_guard.named(words)
                    and abs(q[1] + q[3] / 2 - r[1] - r[3] / 2) < max(r[3], q[3]) / 2 and r[0] - 400 < q[0] < r[0] + r[2]] if r else []
            names = list(dict.fromkeys(filter(None, (_held(i), *near))))
            out += [Shown("to", ", ".join(names), True)] if names else []
    out = out or [Shown("to", m[1], True) for _, what, words in places if what in BESIDE and (m := TO_LINE.match(words))]
    if f is not None:
        out += _of_field(f.name)
    box = getattr(f.ref if f is not None else getattr(item, "ref", None), "rect", None)
    if box:
        head = _head(places, box)
        if head:
            parts = [p for p in head.split(" · ") if _is_entry(p, entries)]
            out.append(Shown("head", parts[0] if parts else head, bool(parts)))
    return out


def _of_page(client, item) -> list:
    r = client.desk.bridge.call("whom", timeout=4, number=item.number if item is not None else 0)
    to = [str(w).strip() for w in r.get("to") or [] if str(w).strip()]
    out = [Shown("to", ", ".join(dict.fromkeys(to)), True)] if to else []        # all of them: the question names everybody it reaches
    out += _of_field(str(r.get("field") or ""))
    out += [Shown("head", str(w)) for w in (r.get("head") or [])[:1] if str(w).strip()]
    return out + [Shown("row", str(w)) for w in (r.get("rows") or [])[:1] if str(w).strip()]


def read(client, view, item=None) -> list:
    """What the window or page in front says of the receiver, the surest first."""
    entries = entries_of(view)
    if view.kind == "page":
        try:
            out = _of_page(client, item)            # (with the names in small boxes beside a field "To", which a list of controls has not)
            out = out if any(s.how == "to" for s in out) else _by_name(view) + out
        except Exception as e:  # noqa: BLE001 — an extension that does not know the question yet
            core.log.info("pc: the page does not say who gets it: %s", type(e).__name__)
            out = _by_name(view)
        for s in out:
            if s.how == "head":
                parts = [p for p in s.words.split(" · ") if _is_entry(p, entries)]
                s.words, s.sure = (parts[0], True) if parts else (s.words, False)
    else:
        out = _of_window(view, item, entries)
    title = [e for e in dict.fromkeys(first for first, _ in entries) if len(_fold(e)) >= 3 and f" {_fold(e)} " in f" {_fold(view.title)} "]
    if len(title) == 1:
        out.append(Shown("title", title[0], True))
    if not any(s.how == "row" for s in out):
        marked = [i for i in view.items if "selected" in i.state and i.role in ROWS]
        out += [Shown("row", _first(marked[0].name))] if len(marked) == 1 else []
    order = ("to", "field", "head", "title", "row")
    return sorted(out, key=lambda s: (not s.sure, order.index(s.how)))


# ================================================================ the check

def concerns(step, item, view, verdict) -> str:
    """"send" for a step that sends something to somebody, "write" for one
    that writes into a message field, "" for any other."""
    if verdict.level == pc_guard.ASK and verdict.kind in ("send", "share"):
        return "send"
    if step["action"] == "type" and verdict.level != pc_guard.NEVER and not (item is not None and (item.search or TO_FIELD.match(item.name or ""))):
        on = item or view.focus()
        app = view.app in pc_guard.MESSENGERS or view.app in pc_guard.MAIL or bool(pc_guard.TALK_HOST.search(pc_guard.host_of(view.url)))
        if on is not None and on.role in pc_guard.FIELDS + ("combobox",) and (pc_guard.MESSAGE_FIELD.search(pc_guard.plain(on.name)) or app):
            return "write"
    return ""


def check(client, step, item, view, goal, verdict) -> Check:
    """Looks before something is sent, or written into a chat."""
    what = concerns(step, item, view, verdict)
    if not what:
        return Check()
    try:
        shown = client._wait(read, client, view, item, limit=8)
    except TimeoutError:
        shown = []
    if what == "write" and not any(s.sure for s in shown):
        return Check(shown=shown)
    entries = entries_of(view)
    text = written(client) if what == "send" else str(step.get("text") or "")
    before = next((t for w, t in getattr(client, "_sent", ()) if text and _alike(t, _cut(text, 80)) and any(w == s.words for s in shown)), "") if shown else ""
    if before:                                              # nothing on the screen may say that it is sent; it is not sent twice
        return Check(wrong=f'"{before}" was sent to {shown[0].words} already, in a step before. Never send it twice. If nothing else is left of the task, say done.',
                     says=tr("“{words}” was sent to {name}.", words=before, name=shown[0].words), who=shown[0].words, again=before, shown=shown)
    press = _press(step, item, view) if what == "send" else ()
    if press and press in getattr(client, "_pressed", ()):
        button = _cut(item.name if item is not None else step.get("text") or "", 40)
        return Check(wrong=f'"{button}" was pressed already, with the very same message in there. It may be sent and the window does not show it. Never press it again: '
                           "look whether it shows somewhere, or say done.", again=button, who=shown[0].words if shown else "", shown=shown,
                     says=tr("I pressed “{name}” once. The window does not show whether it was sent, so please have a look.", name=button))
    name = named(client, goal, entries)
    best = shown[0] if shown else None
    out = Check(who=best.words if best is not None and best.how != "row" else "", shown=shown, press=press)
    if best is None:
        out.line = tr("The window does not show who gets it. You said “{name}”.", name=name) if name else ""
        return out
    words = _cut(best.words)
    fits = [same(name, s.words) for s in shown if s.how != "row" and s.sure == best.sure] if name else []
    if best.how == "row":
        out.line = tr("Marked in the list: “{name}”. Whether it goes there, the window does not say.", name=words)
        if name and same(name, best.words) == "no":
            out.line += " " + tr("You said “{name}”.", name=name)
        return out
    first = same(name, best.words) if name else "yes"
    if first == "no" and best.sure:
        out.wrong = (f'Not {"sent" if what == "send" else "written"}: the window shows "{words}" as the one who gets it, and the task is for "{name}". '
                     f'Open "{name}" first (click that very entry, or search for the name), and go on only when the window shows it.')
        out.says = tr("The window shows “{shown}” as the one who gets it, and you said “{name}”. I sent nothing.", shown=words, name=name)
        return out
    other = next((e for e, _ in entries if e and same(name, e) == "yes"), "") if first == "near" and best.sure and "yes" not in fits else ""
    if other:                                               # "Petra" was said, Peter's chat is open, and there is a Petra
        out.wrong = (f'Not {"sent" if what == "send" else "written"}: the window shows "{words}" as the one who gets it, and the task is for "{name}". '
                     f'In the list there is "{_cut(other, 60)}": open that first, and go on only when the window shows it.')
        out.says = tr("The window shows “{shown}” as the one who gets it, and you said “{name}”. I sent nothing.", shown=words, name=name)
        return out
    others = [p for p in re.split(r"\s*[,;\n]\s*", best.words) if len(_words(p)) and same(name, p) == "no" and not re.fullmatch(r"\(?\d+\)?|b?cc|bcc", p.strip(), re.I)] \
        if name and best.how == "to" and first == "yes" and not re.search(r"\b(?:und|and|sowie|&)\b|,", name) else []
    if others:                                              # who wants both says both: a yes is quickly given
        out.wrong = (f'Not {"sent" if what == "send" else "written"}: it would go to "{_cut(", ".join(others), 80)}" as well, and the task names only "{name}". '
                     "Take the others out first if that is what the task means.")
        out.says = tr("It would go to {others} as well, and you named only “{name}”. I sent nothing.", others=_cut(", ".join(others), 80), name=name)
        return out
    out.line = tr("It goes to: {name}", name=words) if best.sure or "yes" in fits else tr("The window shows: {name}", name=words)
    if name and (others or first != "yes" and "yes" not in fits):
        out.line += " " + tr("You said “{name}”.", name=name)
    return out


def _cut(words, n=120) -> str:
    words = " ".join(re.sub(r"\s*[✕✖✗⨯×🗙]+(?=\s*(?:$|[,;]))", "", str(words)).split())      # the cross of a chip is no part of the name
    return words if len(words) <= n else words[:n - 1] + "…"


def _alike(a, b) -> bool:
    """The same message, also with other line breaks or a word put in another way."""
    a, b = set(_fold(a).split()), set(_fold(b).split())
    return bool(a) and len(a & b) >= 0.75 * len(a | b)


def _press(step, item, view) -> tuple:
    """What would be sent: all that the fields hold, by whatever button or
    key. Without a text in them, the button itself."""
    fields = tuple((i.role, i.name, _fold(_held(i))) for i in view.items if i.role in (*pc_guard.FIELDS, "combobox", "dropdown", "textarea"))
    return view.hwnd, view.url, fields if any(held for *_, held in fields) else (step["action"], item.key if item is not None else step.get("text") or "")


def written(client) -> str:
    """The words typed since something was sent last (cut as the record cuts them)."""
    for action, step, told in reversed(client.steps):
        if "as the one who gets it" in told or "; sent: " in told:
            return ""
        hit = re.match(r'typed "(.+)" into ', step) if action == "type" and not told.startswith(("failed", "not done", "never", "denied")) else None
        if hit:
            return hit[1]
    return ""


def went(client, whom, verdict, view) -> str:
    """After a step that sends: was it sent? The words are out of the field
    then. Kept, so that the same is not sent twice, and told as a proof."""
    if verdict.level != pc_guard.ASK or verdict.kind not in ("send", "share"):
        return ""
    if whom.press:
        client._pressed.add(whom.press)
    text = written(client)
    # Still in the field it was typed into? (What was said before is often a field too, and there it stands behind the rest.)
    if not text or any(_fold(_held(i)).startswith(_fold(text)[:30]) for i in view.items if i.role in (*pc_guard.FIELDS, "combobox") and "read only" not in i.state):
        return ""
    client._sent.append((whom.who, text))
    return f'; sent: "{text}", it is out of the field now'


def sent_off(client, goal) -> bool:
    """Was a message sent whose words stand in the task? No screen has to say so."""
    said = set(_fold(goal).split())
    return any(text and set(_fold(text).split()) <= said for _, text in client._sent)


def changed(client, whom, view, item) -> bool:
    """Does the window name another receiver than in the question? Minutes may
    lie between it and the yes, and a chat can be opened meanwhile."""
    try:
        now = [s.words for s in client._wait(read, client, view, item, limit=8) if s.how != "row"]
    except TimeoutError:
        return True
    return bool(now) and whom.who not in now
