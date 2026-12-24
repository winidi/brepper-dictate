"""What the person says while Brepper shows them something step by step
(pc_show.py), and what goes with that: "Ich finde es nicht" shows the place once
more and larger, "mach du das" does this one step, "mach du den Rest" all of it,
"hab ich" looks at once. "Stopp" ends it, as it ends every task (pc_place).

    remark(said) -> bool        for the lesson that is waiting: it takes these
                                words, nothing else has to happen with them
    written(said, client)       the same for the window the lesson runs in, which is
                                busy: other words end the lesson and come after it
    teaching() -> bool          a lesson runs now
    heard(said) -> str          "again", "step", "rest", "next", "nod" or ""
                                ("end" is what hear() gets for other words)

A lesson waits, so it holds: the person may press the key to speak, use the
mouse and take their time. Only its own words are for it. Any other sentence is
a task or a question like every other one.
"""
import re
import threading

from i18n import tr

_lock = threading.Lock()
_now = None                 # the lesson that waits: an object with hear(kind)

_FIRST = r"\W*(?:(?:hm+|ähm*|äh|oh|ach|nein|nee|no|ja|aber|du|also|sorry|entschuldigung|brepper|bitte|please|but|sorry|ok|okay|gut|so)\W+)*"
_IT = r"(?:es|das|den|die|ihn|sie|der|hier|da|dort|aber|immer|noch|auch|gar|einfach|jetzt|leider|überhaupt|so|knopf|taste|button|feld|menü|zeichen|symbol|pfeil|kreis|stelle|\w*(?:knopf|taste|feld|menü))"
_TAIL = r"(?:\W+(?:bitte|mal|jetzt|denn|genau|please|again|now|hier|da|schon|gerade))*\W*"
_SAID = [(kind, re.compile(_FIRST + r"(?:" + p + r")" + _TAIL, re.I)) for kind, p in (
    ("rest", r"mach\w*\s+(?:du\s+)?(?:(?:bitte|doch|lieber|mal|jetzt)\s+)*(?:alles|den\s+rest|das\s+(?:ganze|alles)|es\s+(?:zu\s+ende|fertig)|zu\s+ende)(?:\s+(?:für mich|fertig|selbst|selber|du|bitte|allein\w*|zu ende))*|"
             r"mach\w*\s+du\s+(?:(?:bitte|doch|mal|jetzt|das|es)\s+)*(?:weiter|fertig|zu\s+ende)|(?:you\s+)?(?:do|finish)\s+(?:the\s+rest|everything|all\s+of\s+it|the\s+whole\s+thing)(?:\s+for\s+me)?|(?:you\s+)?finish\s+it(?:\s+for\s+me)?"),
    ("step", r"(?:mach\w*|klick\w*|drück\w*)\s+(?:(?:das|es|den|die|da|drauf|ihn|sie)\s+)*(?:(?:bitte|doch|lieber|mal|jetzt|einfach)\s+)*(?:du|selbst|selber|für mich)(?:\s+(?:das|es|selbst|bitte|mal|da|drauf|für mich))*|"
             r"(?:kannst|könntest|würdest)\s+du\s+(?:(?:das|es|bitte|mal|da|drauf|für mich|selbst|diesen schritt|den schritt)\s+)*(?:machen|tun|klicken|drücken|übernehmen)|mach\s+(?:diesen|den)\s+schritt(?:\s+(?:du|für mich))*|"
             r"(?:you\s+)?(?:do|click|press)\s+(?:it|that|this|this\s+(?:one|step))(?:\s+(?:for\s+me|yourself))?|you\s+do\s+(?:it|that|this)(?:\s+for\s+me)?|(?:can|could)\s+you\s+(?:do|click|press)\s+(?:it|that|this)(?:\s+for\s+me)?"),
    ("again", rf"(?:(?:{_IT}|ich)\s+)*(?:finde?|sehe?|erkenne?|kapiere?|entdecke?)\s+(?:(?:ich|{_IT})\s+)*(?:nicht|nichts|nirgends|nirgendwo|kein\w*\s+\w+)(?:\s+(?:mehr|wirklich|finden|sehen))*|"
              rf"(?:{_IT}\s+)*kann\s+(?:ich\s+)?(?:{_IT}\s+)*(?:nicht|nirgends)\s+(?:finden|sehen|erkennen)|ich\s+kann\s+(?:{_IT}\s+)*(?:nicht|nirgends)\s+(?:finden|sehen|erkennen)|"
              r"wo(?:\s+(?:denn|genau|bitte|jetzt|noch\s*mal))*(?:\s+(?:ist|war|steht|sitzt|soll|finde ich|sehe ich|muss ich hin)(?:\s+(?:das|der|die|es|er|sie|ich|denn|genau|jetzt|sein|stehen|hin|klicken|drauf|noch\s*mal))*)?|"
              r"(?:zeig\w*|sag\w*)\s+(?:(?:es|das|mir|ihn|sie|doch|mal|bitte)\s+)*(?:noch\s*(?:ein)?\s*mal|nochmals|größer|deutlicher)(?:\s+(?:zeigen|sagen|größer))*|"
              r"(?:noch\s*(?:ein)?\s*mal|nochmals|größer|welche[rsn]?(?:\s+(?:denn|knopf|taste))*|wie\s+bitte|was\s+soll\s+ich\s+(?:machen|tun|drücken|klicken)|wohin(?:\s+(?:denn|soll ich))*)(?:\s+(?:zeigen|klicken))*|"
              r"(?:i\s+)?(?:still\s+)?(?:can(?:'|’)?t|cannot|can\s+not|don(?:'|’)?t|do\s+not|didn(?:'|’)?t)\s+(?:find|see|spot)\s+(?:it|that|this|anything|the\s+\w+)(?:\s+(?:anywhere|here|on\s+(?:the|my)\s+screen))?|"
              r"where(?:(?:'|’)?s|\s+is|\s+was|\s+do\s+i\s+click)?(?:\s+(?:it|that|this|exactly))*|show\s+(?:me\s+|it\s+|that\s+)*(?:again|once\s+more|bigger|larger)|once\s+more|one\s+more\s+time|again|bigger|larger|which(?:\s+(?:one|button))?|say\s+(?:it|that)\s+again|pardon"),
    ("next", r"(?:das\s+|es\s+)?hab(?:e|['’]s|s)?(?:\s+(?:ich|es|das|jetzt|schon))*(?:\s+(?:gemacht|geklickt|angeklickt|draufgeklickt|gedrückt|getippt|eingegeben|getan|erledigt))?|"
             r"(?:ist\s+)?(?:gemacht|erledigt|geklickt|gedrückt|fertig)|(?:und\s+)?(?:was\s+)?(?:jetzt|nun|dann)(?:\s+(?:weiter|kommt))?|(?:und\s+)?(?:wie\s+geht(?:'?s|\s+es)\s+|geht(?:'?s|\s+es)\s+)?weiter|"
             r"mach\s+weiter|nächster(?:\s+schritt)?|done|i(?:'ve)?\s+(?:did|done|clicked|pressed|typed)(?:\s+(?:it|that))?|did\s+it|(?:and\s+)?(?:what\s+)?now(?:\s+what)?|next(?:\s+step)?|go\s+on|continue|what(?:'s|\s+is)?\s+next"),
    ("nod", r"ja|ok|okay|gut|aha|ach\s+(?:so|da)|alles\s+klar|verstanden|da(?:\s+ist\s+(?:es|er|sie))?|moment(?:\s+mal)?|warte?(?:\s+(?:mal|kurz))*|(?:ich\s+)?(?:hab|sehe?|finde)(?:e|s|['’]s)?\s+(?:es|ihn|sie|das)|gefunden|"
            r"yes|i\s+see(?:\s+it)?|got\s+it|found\s+it|wait|one\s+moment|hold\s+on"),
)]


def heard(said) -> str:
    """What a short sentence means for a lesson, "" when it is none for it."""
    text = " ".join(str(said or "").split())
    if not text or len(text) > 80:
        return ""
    return next((kind for kind, p in _SAID if p.fullmatch(text)), "")


def begin(one):
    global _now
    with _lock:
        _now = one


def end(one):
    global _now
    with _lock:
        if _now is one:
            _now = None


def teaching() -> bool:
    return _now is not None


def remark(said) -> bool:
    """Is a lesson waiting, and are these words for it? Then it has them."""
    with _lock:
        one = _now
    kind = heard(said) if one is not None else ""
    return bool(kind) and bool(one.hear(kind))


def written(said, client) -> bool:
    """Words that went into the lesson's own window, where nothing is asked before the lesson is over. True: they were for the lesson."""
    with _lock:
        one = _now
    if one is None or client is None or getattr(one, "c", None) is not client:
        return False
    if remark(said):
        return True
    one.hear("end")
    return False


# ================================================================ where it is, in words

def place_words(rect, area) -> str:
    """"Oben links im Fenster": for somebody who looks for it. "" in a window too small to say so."""
    if not area or area[2] < 300 or area[3] < 200:
        return ""
    x, y = (rect[0] + rect[2] / 2 - area[0]) / area[2], (rect[1] + rect[3] / 2 - area[1]) / area[3]
    across, down = 0 if x < 0.36 else 2 if x > 0.64 else 1, 0 if y < 0.33 else 2 if y > 0.67 else 1
    return ((tr("At the top left"), tr("At the top, in the middle"), tr("At the top right")),
            (tr("On the left"), tr("In the middle of the window"), tr("On the right")),
            (tr("At the bottom left"), tr("At the bottom, in the middle"), tr("At the bottom right")))[down][across]


__all__ = ["begin", "end", "heard", "place_words", "remark", "teaching", "written"]
