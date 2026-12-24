"""What goes for all tasks, said once: "Merk dir, ich lese meine E-Mails im Browser".

    turn(client, said, messages, talk)   -> True when that was the turn
    instead(cfg, said)                   -> how they want a thing opened that has a name of its own kind ("my mails")

Kept in cfg["pc_wishes"], a sentence a line: the same text that stands in the settings under "For all tasks", where it can
be read and changed. The model sorts (is it for later tasks, or a note for Recall?) and turns the words into a sentence of its
own; that this sentence says nothing they did not say is checked here.
"""
import re
import time

import core
import pc_guard
from i18n import tr

MOST_LINES, LONGEST = 40, 300
UNDO_S = 600.0

_BEGIN = r"^\W*(?:(?:hey\s+)?brepper\W+)?(?:(?:bitte|please|ok|okay|ach|und|also|nein|nee|no|and)\W+)*(?:(?:k[aö]nn(?:te)?st du|can you|could you)\s+)?(?:(?:dir|bitte|mal|please)\s+)*"
_KEEP = re.compile(_BEGIN + r"(?:merk\w*\s+(?:(?:mal|bitte|doch|also)\s+)*dir|behalt\w*(?:\s+(?:mal|bitte))*(?=\s*[,:]|\s+dass)|(?:merken|behalten)(?=\s*[,:]|\s+dass)|vergiss (?:bitte |mal )?nicht|denk\w* (?:bitte |immer )*dran|"
                   r"remember(?! (?:when|what|where|how|who|the time)\b)|keep in mind|don'?t forget)(?:\s+(?:bitte|mal|für immer|für später|please|for good))*\s*[,:;.–-]*\s*(?:(?:dass|that)\s+)?(?P<text>.*)$", re.I | re.S)
_KEEP_THAT = re.compile(r"^(?P<text>.{8,}?)[.,;!]*\s+(?:(?:und|also|and|so)\s+)?(?:bitte\s+)?(?:merk\w*\s+(?:(?:mal|bitte)\s+)?dir|remember)\s+(?:das|es|that|this|it)(?:\s+(?:bitte|mal|für immer|für später|für die zukunft|please|for good|for next time))*\W*$", re.I | re.S)
_FROM_NOW = re.compile(r"\b(?:ab jetzt|ab sofort|ab heute|von nun an|von jetzt an|künftig|zukünftig|in zukunft|from now on|in (?:the )?future|every time from now)\b", re.I)
_THAT_ONLY = re.compile(r"(?:das|es|dies|that|this|it)(?:\s+(?:bitte|mal|für immer|please))*\W*", re.I)
_LASTING = re.compile(r"\b(?:immer|nie(?:mals)?|grundsätzlich|jedes mal|normalerweise|am liebsten|lieber|always|never|usually|every time|prefer)\b", re.I)
_LIST = re.compile(_BEGIN + r"(?:(?:sag|zeig|tell|show)\w*\s+(?:mir|me)?\W*(?:mal\s+)?)?(?:was|what)\s+(?:(?:hast|weißt|weisst) du\b.*\b(?:gemerkt|über mich|von mir)|(?:did|do|have) you\b.*\b(?:remember(?:ed)?|know about me)|(?:du dir|du alles|du)\b.*\b(?:gemerkt hast|über mich weißt|über mich weisst)|you (?:remember|know about me))\b\W*(?:so|alles|bisher|so far)?\W*$", re.I)
_DROP = re.compile(_BEGIN + r"(?:vergiss|vergessen|vergesse|forget)\b(?!\s+(?:nicht|not)\b)\s*[,:]?\s*(?P<text>.*)$", re.I | re.S)
_DROP_ALL = re.compile(r"\balles\b.*\b(?:gemerkt|über mich)\b|\b(?:everything|all)\b.*\b(?:remember\w*|about me)\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:seiten?|webseiten?|tabs?|artikel|stunden?|minuten?|tage?|heute|gestern|verlauf|notiz\w*|recall|gelesen\w*|pages?|sites?|articles?|hours?|minutes?|days?|today|yesterday|history|notes?|read)\b", re.I)
_CARD = re.compile(r"(?:\d[ -]?){13,19}")
_FILLER = {"dass", "that", "mein", "meine", "meinen", "meiner", "meinem", "meins", "dein", "deine", "deinen", "nicht", "kein", "keine", "mich", "mir", "dich", "immer", "wenn", "dann", "auch", "aber", "oder", "und",
           "sich", "sind", "habe", "haben", "wird", "werden", "soll", "sollst", "sollen", "bitte", "alles", "eine", "einen", "einer", "einem", "with", "from", "this", "these", "have", "always", "never", "your", "about",
           "diese", "dieser", "dieses", "über", "unter", "nach", "beim", "noch", "schon", "mehr", "sache", "sachen", "thing", "things", "jetzt", "künftig", "zukunft", "sofort", "gerne", "lieber", "want", "would", "should",
           "ich", "wir", "uns", "der", "die", "das", "den", "dem", "des", "ist", "bin", "hat", "bei", "auf", "aus", "von", "mit", "für", "vom", "zum", "zur", "ein", "was", "wie", "nur", "the", "and", "for", "are", "was", "you"}

SORT = """Someone told the assistant on their computer to remember something. You sort it and write it down.
kind: "wish": it will be of use when the assistant does later tasks for them: how or where they want things done, the program or site they use, what they always or never want, how they like to be answered, a fact about them, their people, their company or their things (a customer number, an address). \
"note": a thought, an idea, a reminder, something they have to do or buy, an appointment, something about what they are reading or watching. "task": nothing to remember, something is to be done right now.
sentence: one short main clause in their own words and language, as they would say it of themselves, with the verb where a main clause has it ("dass ich meine Mails auf web.de lese": "Ich lese meine Mails auf web.de."). Nothing added, nothing left out, no other names.
instead_of: the number of the kept sentence that it replaces, because both cannot be true; 0 when there is none."""
SCHEMA = {"type": "object", "properties": {"kind": {"type": "string", "enum": ["wish", "note", "task"]}, "sentence": {"type": "string"}, "instead_of": {"type": "integer"}},
          "required": ["kind", "sentence", "instead_of"], "additionalProperties": False}

_last = {}              # "at", "line", "was": what was kept last, so that "forget that" takes it back


def lines(cfg) -> list:
    return [ln for ln in (" ".join(x.split()) for x in str(cfg.get("pc_wishes") or "").splitlines()) if ln]


def _keep(cfg, new):
    cfg["pc_wishes"] = "\n".join(new)
    if set(core.DEFAULT_CONFIG) <= set(cfg):            # (a whole set of settings, not the few a test hands over: those never go over the person's own)
        core.save_config(cfg)


def _words(text) -> set:
    return {w for w in re.findall(r"[\wäöüß.@-]{3,}", str(text).lower().replace("e-mail", "email")) if w.strip(".-") not in _FILLER}


def _same(a, b) -> bool:
    """"Mails" and "E-Mail", "Rechnung" and "Rechnungen": the beginning is the same, or one is the end of the other."""
    a, b = a.strip(".-"), b.strip(".-")
    n = min(len(a), len(b))
    return a == b or n >= 4 and (a[:max(4, n - 2)] == b[:max(4, n - 2)] or a.rstrip("s").endswith(b.rstrip("s")) or b.rstrip("s").endswith(a.rstrip("s")))


def _in_common(a, b) -> int:
    return sum(any(_same(x, y) for y in _words(b)) for x in _words(a))


def plainly(text) -> str:
    """"dass ich meine E-Mails im Browser lese" as a sentence of its own, without a model: the verb goes to its place."""
    text = re.sub(r"^\W*(?:dass|that)\s+", "", " ".join(text.split()), flags=re.I).strip(" ,;:–-?!.")
    m = re.fullmatch(r"(ich|du|wir|man|er|sie|es)\s+(.+?)\s+(\w+)[.!]?", text)
    if m and m.group(3)[0].islower() and m.group(3) not in ("gerne", "heute", "lange", "alleine", "immer", "nicht", "selbst") and not re.match(r"(?:bin|bist|ist|sind|habe?|hast|hat|will|möchte|lese|nutze|benutze|schreibe|mag|heiße|arbeite|wohne|kann|muss|soll\w*|brauche)\b", m.group(2), re.I) and re.search(r"(?:e|st|t|en|will|mag|kann|muss|soll|bin)$", m.group(3)):
        text = f"{m.group(1)} {m.group(3)} {m.group(2)}"
    return (text[:1].upper() + text[1:]).rstrip(".!") + "." if text else ""


def _is_theirs(sentence, said) -> bool:
    """Every word that carries something, every figure and address was said by them."""
    words = _words(said)
    return bool(sentence) and "\n" not in sentence and re.findall(r"\d+", sentence) == re.findall(r"\d+", said) and all(any(_same(w, x) for x in words) for w in _words(sentence) if len(w) > 3)


def asked(said) -> str | None:
    """What is to be remembered; None when these are no such words."""
    if len(said) > 600 or re.search(r"\?\W*$", said) and not re.match(_BEGIN + r"merken\b", said, re.I):
        return None
    if m := _KEEP_THAT.match(said):
        return m.group("text").strip()
    if (m := _KEEP.match(said)) and not re.match(r"(?:nicht|nichts|not)\b", m.group("text"), re.I):
        return "" if _THAT_ONLY.fullmatch(m.group("text")) else m.group("text").strip()
    return said.strip() if _FROM_NOW.search(said) and not re.match(r"\W*(?:was|wann|wo|wie|wer|what|when|where|how|who)\b", said, re.I) else None


def turn(agent, said, messages, talk):
    """"Remember …", "what did you remember?", "forget that": a turn of pc_agent.PcClient."""
    kept = lines(agent.cfg)
    if _LIST.match(said):
        if not kept and agent.cfg.get("recall_enabled"):
            return False
        agent.outcome = "answered"
        yield tr("I keep this in mind for all tasks:") + "\n\n" + "\n".join(f"- {ln}" for ln in kept) if kept else tr("Nothing yet. Say “Remember that …”, and it goes for all tasks.")
        return True
    if (m := _DROP.match(said)) and kept:
        return (yield from _forget(agent, m.group("text"), kept))
    text = asked(said)
    if text is None:
        return False
    if not text:                                        # "remember that": what they said just before
        text = talk.turns[-1][0] if talk.turns else ""
        if not text:
            agent.outcome = "answered"
            yield tr("What should I remember?")
            talk.waiting, talk.asked = said, tr("What should I remember?")
            return True
    if pc_guard.SECRET_FIELD.search(pc_guard.plain(text)) or _CARD.search(text):
        agent.outcome = "answered"
        yield tr("I do not remember passwords, PINs or card numbers. A password manager is the place for those.")
        return True
    recall = bool(agent.cfg.get("recall_enabled"))
    agent._load_model()
    sure = _FROM_NOW.search(said) is not None
    r = {}
    if getattr(agent._model, "cloud", False):           # what may be a note goes to no model elsewhere: by the words alone
        if recall and not sure and not _LASTING.search(text):
            yield from agent._ask_recall(messages, talk)
            return True
    else:
        yield from agent._within_limit()
        listed = "\n".join(f"{i}. {ln}" for i, ln in enumerate(kept, 1)) or "(nothing yet)"
        r = agent._ask_model([{"role": "system", "content": SORT}, {"role": "user", "content": f"Kept so far:\n{listed}\n\nTo remember: {said if len(said) < len(text) + 60 else text}"}], SCHEMA, max_tokens=200) or {}
        agent._check()
        if r.get("kind") == "task" and not sure and _KEEP.match(said) is None:
            return False
        if r.get("kind") == "note" and recall and not sure:
            yield from agent._ask_recall(messages, talk)
            return True
    line = " ".join(str(r.get("sentence") or "").split())
    as_said = line.rstrip(".").lower() == text.rstrip(" .?!").lower()        # (a clause that was only copied is put in order here)
    line = (line if _is_theirs(line, text) and not as_said else plainly(text))[:LONGEST]
    old = r.get("instead_of") if isinstance(r.get("instead_of"), int) else 0
    old = kept[old - 1] if 0 < old <= len(kept) and _in_common(kept[old - 1], line) else next((k for k in kept if k.lower() == line.lower()), "")
    new = [ln for ln in kept if ln != old] + [line]
    _last.update(at=time.monotonic(), line=line, was=kept)
    _keep(agent.cfg, new[-MOST_LINES:])
    agent.outcome = "answered"
    core.log.info("pc: something to go for all tasks was kept, %d in all%s", len(new), ", one replaced" if old else "")
    yield tr("Remembered: {what}", what=line)
    if old and old.lower() != line.lower():
        yield " " + tr("It takes the place of: {what}", what=old)
    return True


def _forget(agent, text, kept):
    if re.fullmatch(r"(?:(?:das|es|that|it)\b)?(?:\s*(?:wieder|bitte|again|please))*\W*", text, re.I):
        if time.monotonic() - _last.get("at", -UNDO_S) > UNDO_S or _last["line"] not in kept:
            return False
        gone = _last["line"]
        _keep(agent.cfg, _last["was"])
        _last.clear()
    elif _DROP_ALL.search(text):
        from pc_agent import PcApproval
        question = PcApproval("\n".join(kept), tr("Forget everything I remembered for all tasks?"), "", agent.response_id)
        if not (yield from agent._permission(question)):
            agent.outcome = "refused"
            yield tr("All right, I leave that.")
            return True
        _keep(agent.cfg, [])
        agent.outcome = "answered"
        yield tr("Forgotten.")
        return True
    else:
        if _ELSEWHERE.search(text):                     # "forget the last hour": that is Recall's
            return False
        found = sorted(((_in_common(text, ln), ln) for ln in kept), reverse=True)
        if not found[0][0]:
            return False
        if len(found) > 1 and found[1][0] == found[0][0]:
            agent.outcome = "answered"
            yield tr("Which of these should I forget?") + "\n\n" + "\n".join(f"- {ln}" for n, ln in found if n == found[0][0])
            return True
        gone = found[0][1]
        _keep(agent.cfg, [ln for ln in kept if ln != gone])
    agent.outcome = "answered"
    yield tr("Forgotten: {what}", what=gone)
    return True


# ------------------------------------------------------------ "open my mails"
_KIND = re.compile(r"^(?:(?:e ?mails?|mails?|post(?:fach|eingang)?|inbox)|kalender|calendar|termine|musik|music|nachrichten|news|fotos?|photos?|bilder|notizen|notes|karten?|maps?|wetter|weather|aufgaben|tasks|dokumente|documents)$", re.I)
_MAIL = re.compile(r"\b(?:e-?)?mails?\b|\bpost(?:fach|eingang)\b|\binbox\b", re.I)
_THERE = re.compile(r"\b(?:auf|in|im|bei|mit|über|via|on|at|with|using|nutze ich|benutze ich|verwende ich|ich nutze|ich benutze|ich verwende|i use)\s+(?P<name>[^,;.!]+(?:\.\w[^,;.!\s]*)*)", re.I)


def instead(cfg, said) -> str:
    """Words that open a kind of thing ("my mails", "the music") when they once said where they have it: "" when nothing was
    said about it, "?" when the model has to read it, else what to open."""
    import pc_open
    m = re.match(_BEGIN + r"(?:öffne\w*|open|zeig\w*|show|starte?|mach\w*|ruf\w*)?\s*(?:(?:mir|mal|bitte|me|please)\s+)*(?:(?:mein\w*|die|das|den|my|the)\s+)?(?P<what>[\w-]+(?: mails?)?)\s*(?:auf|an|öffnen|aufmachen|anzeigen|aufrufen|bitte)?\W*$", said, re.I)
    what = m.group("what").replace("-", " ") if m else ""
    if not _KIND.match(what):
        return ""
    for ln in lines(cfg):
        if not (_MAIL.search(ln) if _MAIL.search(what) or re.match(r"post", what, re.I) else any(_same(what.lower(), w) for w in _words(ln))):
            continue
        yes = re.split(r"\b(?:nicht|nie|statt|not|never|instead of)\b", ln)[0]
        if site := re.search(r"(?<![\w@])(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?", yes, re.I):
            return site.group().rstrip(".,;")
        for t in _THERE.finditer(yes):
            name = t.group("name").strip()
            for words in (name, " ".join(name.split()[:2]), name.split()[0]):
                if re.fullmatch(r"(?:(?:dem|der|den|the|my|meinem)\s+)?(?:web)?browser|internet", words, re.I):
                    continue
                best = next(iter(pc_open.find(words, {"program", "site", "web"})), None)
                if best is not None and best.score >= 0.95:
                    return words
        return "?"
    return ""
