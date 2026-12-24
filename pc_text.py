"""Words in a text that stands there already: changed or taken out, and
nothing else of it.

    parse(text)                    "the words that go => what comes instead"
    wanted(value, old, new)        the whole text as it has to be afterwards
    change(client, item, step, view)
    put_back(desk, ref, before, window)

A text in a window belongs to the person. Typing can only add to it or write
all of it anew, and a hand that tries both by turns leaves a mess behind. So
a change is one small move: the passage is marked and typed over, then the
text is read and compared with what it has to be, letter by letter. Is it
anything else, it is taken back (Ctrl+Z, looked at after each), and what the
document holds then is what it held before.

On a page the page does the same with its own means (page_ops.js, change).
"""
import re
import time

from i18n import tr

ARROW = re.compile(r"\s*(?:=>|⇒|→|->)\s*")
EVERY = re.compile(r"^\s*(?:all|every|alle?)\s*:\s*", re.I)
QUOTES = "\"'“”„«»‚‘’"
# What a person says about a text and not for it: "die Eier doch nicht" takes the eggs out.
ORDERED = re.compile(r"\b(?:(?:doch|lieber|jetzt|dann)\s+(?:nicht|kein\w*)|nicht\s+mehr|weg|raus|streich\w*|(?:ge)?l[öo]sch\w*|not\s+after\s+all|after\s+all|no\s+longer|remove\w*|delete\w*|cross\w*\s+out)\b", re.I)
WRITES = re.compile(r"\b(?:schreib\w*|notier\w*|ergänz\w*|f[üu]g\w*|dazu|hinzu|write|add|append|note)\b", re.I)
AND = "und|oder|sowie|and|or|&"
UNDO_MOST = 12              # as often is Ctrl+Z pressed to get a text back; every press is looked at


def parse(text):
    """(the words that go, what comes instead, all places?), None when it is not of that form."""
    every = EVERY.match(text or "")
    parts = ARROW.split(text[every.end():] if every else text or "", maxsplit=1)
    if len(parts) != 2:
        return None

    def bare(s):
        s = s.strip("\r\n")
        return s.strip()[1:-1] if len(s.strip()) >= 2 and s.strip()[0] in QUOTES and s.strip()[-1] in QUOTES else s.strip()
    old, new = bare(parts[0]), bare(parts[1])
    return (old, new, bool(every)) if old else None


def several(text):
    """More than one change told in one step ("42 => 24; Thursday => Tuesday",
    or one per line): each as a text of its own. [] when it is one, None when
    nobody can tell where one ends and the next begins."""
    parts = ARROW.split((text or "").strip())
    if len(parts) <= 2:
        return []
    out, old = [], parts[0]
    for between in parts[1:-1]:
        cut = list(re.finditer(r"[ \t]*\n\s*", between)) or list(re.finditer(r"\s*;\s*", between))
        if len(cut) != 1:
            return None
        out.append(f"{old} => {between[:cut[0].start()]}")
        old = between[cut[0].end():]
    out.append(f"{old} => {parts[-1].rstrip(' ;')}")
    return out if all(parse(x) for x in out) else None


def lines(value) -> str:
    """A text the way it is compared: one kind of line break, no invisible signs."""
    return re.sub(r"[\u200b\ufeff]", "", (value or "").replace("\r\n", "\n").replace("\r", "\n").replace("\v", "\n")).replace("\u00a0", " ").rstrip("\n")


def places(value, old) -> list:
    """Where the words stand: written the same way first, and whole words
    before parts of longer ones; gaps may be of any width."""
    pattern = r"\s+".join(map(re.escape, old.split()))
    for flags in (0, re.I):
        hits = [m.span() for m in re.finditer(pattern, value, flags)]
        whole = [(a, b) for a, b in hits if not (value[a].isalnum() and value[a - 1:a].isalnum()) and not (value[b - 1].isalnum() and value[b:b + 1].isalnum())]
        if whole or hits:
            return whole or hits
    return []


def _cut(value, a, b):
    """What goes when these words are taken out: the gap beside them too, the
    line they stood in alone, and the "and" that would be left at an end."""
    before, after = value[:a], value[b:]
    left, right = re.search(rf"(?:\s+(?:{AND})|\s*,)[ \t]*$", before, re.I), re.match(rf"[ \t]*(?:(?:{AND})[ \t]+|,[ \t]*)", after, re.I)
    if left and re.match(rf"[ \t]*(?:$|[\n.;:!?)]{'|(?:' + AND + r')[ \t]' if left[0].strip() == ',' else ''})", after, re.I):
        a = left.start()
    elif right and re.search(r"(?:^|[\n:(])[ \t]*$", before):
        b += right.end()
    before, after = value[:a], value[b:]
    if (not before or before[-1] == "\n") and (not after or after[0] == "\n"):
        return (a, b + 1) if after else (a - 1 if before else a, b)
    if before[-1:] in (" ", "\t") and (not after or after[0] in " \t\n,.;:!?)"):
        return a - 1, b
    if after[:1] in (" ", "\t") and (not before or before[-1] in "\n("):
        return a, b + 1
    return a, b


def wanted(value, old, new, every=False):
    """(the text afterwards, the passage to mark, what is typed over it).
    ValueError says, for the model, why it cannot be told."""
    hits = places(value, old)
    if not hits:
        raise ValueError(f'"{old[:60]}" does not stand there. Take the words exactly as the text has them')
    if len(hits) > 1 and not every:
        raise ValueError(f'"{old[:60]}" stands there {len(hits)} times. Give the words around it too, on both sides of the =>, or begin with "all:" to change every one')
    # "Der Termin passt uns gut. => ." takes the sentence out: its full stop goes with it, where another sentence ends before
    if new.strip() in tuple(".!?") and old.rstrip().endswith(new.strip()) and all(value[:a].rstrip()[-1:] in ("", ".", "!", "?", ":") or value[:a].rstrip(" \t")[-1:] == "\n" for a, _ in hits):
        new = ""
    # "und Eier => und" takes the eggs out, and what goes along with them: only the rest of the words is the passage
    had, has = old.split(), new.split()
    if has and len(has) < len(had) and has in (had[:len(has)], had[-len(has):]):
        front = had[:len(has)] == has
        cut = re.compile(rf"(?:\S+\s+){{{len(has)}}}" if front else rf"(?:\s+\S+){{{len(has)}}}$")
        spans = [(a, b, cut.search(value, a, b)) for a, b in hits]
        if all(m for *_, m in spans):
            hits, new = [(m.end(), b) if front else (a, m.start()) for a, b, m in spans], ""
    after = value
    for a, b in reversed(hits):
        a, b = (a, b) if new else _cut(after, a, b)
        after = after[:a] + new + after[b:]
    # What is marked: from the first letter that is another one to the last, whole words, and never only a gap.
    most = min(len(value), len(after))
    a = next((i for i in range(most) if value[i] != after[i]), most)
    tail = next((i for i in range(most - a) if value[-1 - i] != after[-1 - i]), most - a)
    while a > 0 and not value[a - 1].isspace():
        a -= 1
    while tail > 0 and not value[len(value) - tail].isspace():
        tail -= 1
    if not value[a:len(value) - tail].strip() or value[a].isspace():
        a = max((m.start() for m in re.finditer(r"\S+", value[:a])), default=a)
    if value[a:len(value) - tail][-1:].isspace() or not value[a:len(value) - tail].strip():
        m = re.compile(r"\s*\S+").match(value, len(value) - tail)
        tail = len(value) - m.end() if m else tail
    return after, value[a:len(value) - tail], after[a:len(after) - tail]


def put_back(desk, ref, before, window) -> bool:
    """The text is again what it was. True when it is."""
    for _ in range(UNDO_MOST):
        now = desk.holds(ref)
        if now is None:
            return False
        if lines(now) == lines(before):
            return True
        if not desk.press("ctrl+z", window):
            break
        time.sleep(0.08)
    if lines(desk.holds(ref)) != lines(before):
        desk.act(ref, "set", before)
        time.sleep(0.08)
    return lines(desk.holds(ref)) == lines(before)


def change(client, item, step, view) -> str:
    """Does it, one after the other when there are several, and says what the
    text reads there now."""
    each = several(step["text"])
    if not each:
        return _change(client, item, step["text"], view)
    did = []
    for one in each:
        how = _change(client, item, one, view)
        if how.startswith("failed"):
            if not did:
                return how
            return f"changed {len(did)} of {len(each)}: " + "; ".join(did) + f'. Not done: "{one}" ({how[8:]})'
        did.append(f'"{one}"')
    return f"changed all {len(each)}; " + how.split("; ", 1)[-1]


def _in_a_letter(client, old, new, every, view) -> str:
    """A letter of LibreOffice is no control that holds a text: its own search
    marks the words, they are typed over, and what stands there then is read."""
    desk, w = client.desk, view.window
    if every:
        return "failed: here one place at a time is changed. For all places use Find & Replace of the program"
    if "\n" in old:
        return "failed: the words that go have to stand in one paragraph"
    if lines(old) == lines(new):
        return "failed: that is what stands there already"
    flat = lambda s: " ".join((s or "").split())  # noqa: E731
    now = lambda: flat(desk.text_of(w))  # noqa: E731
    text = lines(desk.text_of(w))
    try:
        after, passage, piece = wanted(text, old, new)      # (two places: the search would take the first, and nobody said that one)
    except ValueError as e:
        return f"failed: {e}"
    before, after = flat(text), flat(after)
    if not re.search(r"\w", new) and "\n" not in passage and text.count(passage) == 1:
        old, new = passage, piece                           # the gap beside the words goes along with them
    client._go_on()
    try:
        with desk.turn():
            desk.mark(None, old, w)
            ok = True if new else desk.press("delete", w)
            for n, part in enumerate(new.split("\n") if new else []):
                ok = ok and (not n or desk.press("enter", w)) and (not part or desk.type_text(part, w))
    except RuntimeError as e:
        if type(e).__name__ == "_Stop":
            raise
        ok = False
    for wait in (0.05, 0.1, 0.2, 0.4):
        time.sleep(wait)
        if ok and now() == after:
            client._own_words(new)
            return f'changed; the text reads "{flat(new)[:160]}" there now' if new else "changed; the words are gone"
    for _ in range(UNDO_MOST):
        if now() == before:
            return "failed: the program took it in another way, so it was taken back; the text is what it was before"
        with desk.turn():
            desk.press("ctrl+z", w)
        time.sleep(0.1)
    if now() == before:
        return "failed: the program took it in another way, so it was taken back; the text is what it was before"
    client._spoilt = tr("The text is no longer what it was. Ctrl+Z in there brings it back.")
    return "failed: the text changed in another way and could not be put back. Stop now and tell the person: " + client._spoilt


def _change(client, item, text, view) -> str:
    old, new, every = parse(text)
    desk = client.desk
    if view.letter and (item is None or not getattr(item.ref, "value", "")):
        return _in_a_letter(client, old, new, every, view)
    if view.kind == "page":
        r = desk.bridge.call("change", timeout=8, number=item.number if item is not None else 0, name=item.ref if item is not None else "",
                             old=old, new=new, every=every)
        return str(r.get("how") or "failed: the page did not answer")
    if item is None:
        item = view.focus()
    ref = item.ref if item is not None else None
    before = desk.holds(ref) if ref is not None else None
    if before is None:
        return "failed: the text in there cannot be read"
    try:
        after, passage, piece = wanted(lines(before), old, new, every)
    except ValueError as e:
        return f"failed: {e}"
    if lines(after) == lines(before):
        return "failed: that is what stands there already"

    def right():
        for wait in (0.03, 0.08, 0.15, 0.3):
            time.sleep(wait)
            if lines(desk.holds(ref)) == lines(after):
                return True
        return False
    client._go_on()
    try:
        with desk.turn():                                   # what is marked is replaced at once, with nobody in between
            desk.mark(ref, passage, view.window)
            typed = desk.type_text(piece, view.window) if piece else desk.press("delete", view.window)
        done = bool(typed) and right()
    except RuntimeError as e:                               # (win_controls.ControlError: nothing can be marked in there)
        if type(e).__name__ == "_Stop":
            raise
        done = False
    if not done and put_back(desk, ref, before, view.window) and desk.act(ref, "set", after) == "value":
        done = right()                                      # all of it in one go, where it takes a value
    if done:
        at = lines(after).find(piece) if piece else 0
        client._own_words(after)
        return f'changed; the text reads "{" ".join(lines(after)[max(0, at - 60):at + len(piece) + 60].split())}" there now'
    if put_back(desk, ref, before, view.window):
        return "failed: the program took it in another way, so it was taken back; the text is what it was before"
    client._spoilt = tr("The text is no longer what it was. Ctrl+Z in there brings it back.")
    return "failed: the text changed in another way and could not be put back. Stop now and tell the person: " + client._spoilt


KEEPS = re.compile(r"(?:änderungen )?(?:speichern|übernehmen|sichern)(?: und schließen)?|save(?: changes| and close)?|apply", re.I)


def nothing_new(text) -> bool:
    """Is every change of a step one to what stands there already?"""
    each = [parse(one) for one in several(text) or [text]]
    return all(p is not None and p[0] == p[1] for p in each)


def keeper(view):
    """The button of a form that keeps what was filled in, or None."""
    return next((i for i in view.items if i.role == "button" and KEEPS.fullmatch(i.name.strip()) and "disabled" not in i.state), None)


def impossible(step, item, view, goal="") -> str:
    """Why such a step cannot be taken at all, for the model."""
    said = parse(step["text"])
    if said is None:
        return "Write it as: the words that go => what comes instead. Nothing after the => takes them out."
    if several(step["text"]) is None:
        return "Several changes in one step are written one per line, each of them as: the words that go => what comes instead."
    if nothing_new(step["text"]):
        keep = keeper(view)
        return "That changes nothing, it stands there like that already. " + (
            f'If the rest is right as well, keep it: click [{keep.number}] button "{keep.name.strip()}".' if keep else "Go on with what is still open, or say done.")
    order = ORDERED.search(said[1])
    if order and not ORDERED.search(said[0]) and ORDERED.search(goal) and not WRITES.search(goal):
        return f'"{order[0]}" is what the person says about the text and no part of it: they want words taken out. Leave what comes after the => empty for that.'
    if step["number"] > 0 and item is None:
        return f"There is no control {step['number']} on the screen."
    if item is None and view.letter:
        return ""
    if item is None and view.focus() is None:
        return "Give the number of the field or document."
    if item is not None and (item.password or "read only" in item.state):
        return "Nothing can be written there."
    return ""


def say(step) -> str:
    """The step in a sentence for the person."""
    import pc_agent
    each = several(step["text"]) or [step["text"]]
    if len(each) > 1:
        return "; ".join(say({**step, "text": one}) for one in each[:4]) + ("; …" if len(each) > 4 else "")
    old, new, _ = parse(step["text"]) or (step["text"], "", False)
    old, new = pc_agent._short(old, 60), pc_agent._short(new, 80)
    return tr("Changing “{old}” to “{new}”", old=old, new=new) if new else tr("Taking out “{old}”", old=old)
