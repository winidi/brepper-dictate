"""Was Brepper called, or talked about? (live_session.py, "always ready")

    call = called("Das ist mir zu laut. Brepper, mach mal leiser.")
    call.how, call.words            "to", "mach mal leiser."
    called("Brepper hat gestern die ganze Mail geschrieben.").how       "open"

The name alone is no order. People tell each other about Brepper, and those
sentences hold the name, too. So whatever holds it is one of these, by rules
on the words:

    to      it is called, and what it is told begins the way an order or a question does. The recognition hears who calls
            somebody: "Brepper, ist …?" with a comma. It put one after none of 38 sentences like "Brepper ist praktisch"
    about   it is talked about: "mit Brepper", "der Brepper", "with Brepper"
    open    it may be either. A small model on this computer or in the own network is asked (live_judge.Judge.called);
            without one there is a question on the sign, or nothing when it reads like a sentence about it (statement)
    alone   nothing but the name: what comes next is for it. words: an order somebody gave right before

The name may stand anywhere: in front, at the end, in the middle, after a
sentence to somebody else, which is then left out.

near: what was recognised only sounds like the name ("Pepper", "Bretter").
Nothing is done on that without a yes, so dogs, pigs on television and rappers
have no say here. The recognition is told the name beforehand
(live_session.recogniser), so the name itself is rarely written like that.

No Qt, no model, no sound.
"""
import re
from dataclasses import dataclass

import live_sense
import live_words
import reckon

# Right before the name: it is spoken of, not to.
_OF = set("""der die das den dem des ein einen einem mein meinen meinem dein deinen deinem unser unseren unserem dieser diesen diesem mit von vom fuer ohne durch ueber an bei zu zum gegen
    auf in nach wie als heisst nennt namens genannt statt trotz ausser dank
    the a my your our this that with from of for without about by on in after like as called named to than using via""".split())
# What people say before they call somebody; it is no part of what they want.
_FILL = re.compile(r"(?:(?:so|und|jetzt|ja|jo|gut|okay|ok|ach|oh|aeh|aehm|hm+|na|also|hey|hei|hi|hallo|he|ey|du|dann|nun|sag|mal|warte|moment|kurz|bitte|genau|eben|naja|noch|hier|doch|"
                   r"and|now|well|right|yeah|yes|um|uh|hello|please|then|alright|wait|hang|on|a|second|sec|one|moment)\b *)*")
_KNOWN = re.compile(live_words._SURE)
_NEAR = re.compile(rf"{live_words._WEAK}|(?:br|gr|pr|dr|tr)(?:ae|e|a)(?:tt|ck|mb|mp|mn|nn|v|b|p|pf|ff)(?:er|a|el)|br(?:ae|ea|e|a|u)(?:k|m|mm|ch|bb|pp)(?:er|a|el)")
_OTHER = re.compile(r"(?:p|b|kl|k|d|t|s|sch)(?:ae|e|a)(?:pp|bb)(?:er|ers|a|as|e|i)")        # no "r" behind the first letter: that is heard
_NEAR_EN = re.compile(r"brother|rubber")             # what the English model makes of it from the other end of the room
_GROWN = re.compile(r"(?:brepper|brapper|braepper)")                        # grew onto the word beside it: "Sommerbrepper", "Breppernotiz"
# He, she, it does: "öffnet", "opens", "wrote". So a sentence about it goes on, and never an order. ("schreibt" for "schreib" is
# misheard now and then: then the model says what it is.)
_DOES_DE = re.compile(r"(?!(?:halt|(?:be)?antwort|wart|jetzt|nicht|echt|recht|vielleicht|weit|laut|breit|next)$)\w*[a-z]t|"
                      r"hatte|haette|wird|sind|war|waere|kann|konnte|koennte|wurde|wuerde|will|wollte|soll|sollte|muss|musste|darf|mag|weiss|schrieb|fand|ging|kam|sagte|machte")
_DOES_EN = re.compile(r"(?!(?:press|this|let's|what's|who's|where's|how's|yes|was)$)\w{2,}s|is|\w{2,}ed|was|isn't|wasn't|can't|won't|doesn't|didn't|had|were|can|will|would|should|must|did|might|may|"
                      r"never|always|just|also|wrote|sent|found|made|got|went|told|said|kept|lost|thought|did|took|gave|knew|ran")
_ASKS = re.compile(rf"{live_sense._LEAD}(?:was|wer|wen|wem|wie|wo|worum|woran|womit|wann|warum|wieso|weshalb|woher|wohin|wieviele?|welche[rsnm]?|what|who|whose|where|when|why|how|which|what's|who's|where's|how's)\b")
_TO_YOU = re.compile(rf"{live_sense._LEAD}(?:\w+st du|(?:do|did|are|have|will) you)\b")
_SAYS = re.compile(r"\b(?:sag\w*|gesagt|frag\w*|gefragt|ruf\w*|gerufen|say|says|said|tell|told|ask|asked|call|called)\b")        # "ich sag dann immer, Brepper, mach mal lauter"
_IHR = re.compile(rf"{live_sense._LEAD}\w+t ihr\b")                         # "merkt ihr": how "merk dir" is heard


@dataclass(frozen=True)
class Call:
    name: str = ""              # "sure", "near" (it sounds like it) or ""
    how: str = ""               # "to", "about", "open", "alone", or "" without the name
    words: str = ""             # what it is told, without the name
    statement: bool = False     # open, and it reads like a sentence about it: nothing is done without a yes, whatever the model says


def _bare(word) -> str:
    return re.sub(r"[^a-z0-9']", "", live_words.fold(word))


def _apart(words) -> list:
    """The words; one the name grew onto is taken apart."""
    out = []
    for w in words:
        b, m = _bare(w), _GROWN.search(live_words.fold(w))
        if m and not _KNOWN.fullmatch(b) and len(live_words.fold(w)) == len(w):
            a, e = m.span()
            out += [x for x in (w[:a], w[a:e] + re.match(r"\W*", w[e:]).group(0), w[e:].lstrip(" ,.!?-")) if x]
        else:
            out.append(w)
    return out


def _at(words) -> tuple:
    """(where the name stands, "sure" or "near"), or (-1, "")."""
    bare = [_bare(w) for w in words]
    sure = [i for i, b in enumerate(bare) if _KNOWN.fullmatch(b) and b not in live_words._REAL]
    if sure:
        return sure[0], "sure"
    near = [i for i, b in enumerate(bare) if _NEAR.fullmatch(b) or b in live_words._REAL or _NEAR_EN.fullmatch(b) and live_words.english(" ".join(words))]
    return (near[0], "near") if near else (-1, "")


def wishes(words, called=False) -> bool:
    """Certainly an order or a question, by its words alone: "mach mal leiser", "wie spät ist es?", but not "macht das schon".
    called: a comma stood between it and the name."""
    if not re.search(r"\w", words):
        return False
    bare = live_sense._plain(words)
    mark = live_words._WRITE_MARK.match(words)               # "schreibt, sehr geehrte …": "schreib:", as it is heard
    if _IHR.match(bare) or _TO_YOU.match(bare) or mark and not re.match(r"(?i)(?:dass|ob|that|whether|if|wenn|when)\b", mark["x"]):
        return True
    if live_words._DICTATE_ON.fullmatch(bare) or live_words._DICTATE_OFF.fullmatch(bare) or live_words.announces(words):
        return True
    if _does(words):
        return False
    if live_sense._ORDER.match(bare) or live_words.whole(words):
        return True
    if _ASKS.match(bare):
        return called or words.rstrip().endswith("?")
    if live_words._note(words, live_words.Moment()) is not None:
        return True
    return called and len(bare.split()) <= 9 and any(live_sense._ORDER_LAST.fullmatch(p) for p in live_sense._parts(words)[:1])


def holds(text) -> bool:
    """For the first seconds of a long piece in "always ready": is it worth hearing the rest?"""
    return _at(_apart((text or "").split()))[0] >= 0


def another(text) -> bool:
    """Is it a name of its own that only sounds like it ("Pepper, come here"), and Brepper's is not in it?"""
    bare = [_bare(w) for w in _apart((text or "").split())]
    return any(_OTHER.fullmatch(b) for b in bare) and not any(_KNOWN.fullmatch(b) and b not in live_words._REAL for b in bare)


def _does(words, first=False) -> bool:
    """Does it begin as a sentence about it goes on? first: it is the beginning of the sentence, so a capital letter tells nothing."""
    bare = live_sense._plain(words)
    if not first and re.match(r"\W*[A-ZÄÖÜ]", words) and not live_words.english(words):
        return False                            # a noun: "Brepper, Licht an"
    first = (bare[re.match(live_sense._LEAD, bare + " ").end():].split() or bare.split() or [""])[0]
    return bool((_DOES_EN if live_words.english(words) else _DOES_DE).fullmatch(first))


def _filler(words) -> bool:
    bare = live_sense._plain(" ".join(words))
    return _FILL.fullmatch(bare + " ") is not None if bare else True


def called(text) -> Call:
    """Who is it said to?"""
    words = _apart((text or "").split())
    at, name = _at(words)
    if at < 0:
        return Call(words=text or "")
    ends = [i for i, w in enumerate(words) if re.search(r"[.!?…]\W*$", w)]
    begin = max((i + 1 for i in ends if i < at), default=0)
    before, after = words[begin:at], words[at + 1:]
    told, rest = " ".join(before).rstrip(" ,"), " ".join(after)
    comma = bool(re.search(r"[,.!?:;…-]\W*$", words[at]))
    joined = before and not re.search(r"[,:;-]$", before[-1])               # nobody paused before the name
    if joined and _bare(before[-1]) in _OF:
        return Call(name, "about", " ".join(words))
    if _filler(before):
        if not re.search(r"\w", rest):
            last = " ".join(words[max((i + 1 for i in ends if i < begin - 1), default=0):begin])
            return Call(name, "alone", last if not before and wishes(last, True) else "")      # "Mach das Fenster zu. Brepper."
        if wishes(rest, comma) or comma and rest.rstrip().endswith("?"):
            return Call(name, "to", rest)
        return Call(name, "open", rest, not comma and _does(rest))
    asked_of_it = joined and _does(before[-1], len(before) == 1)       # "Kann Brepper …", "Gestern hat Brepper …"
    quoted = _SAYS.search(live_sense._plain(told)) is not None
    if not re.search(r"\w", rest):
        clear = wishes(told, True)
        return Call(name, "to" if clear and (not joined or live_words.whole(told) or reckon.asked(told)) and not quoted else "open", told, asked_of_it or quoted or joined and not clear)
    both = told + " " + rest
    begun = any(p.match(live_sense._plain(told)) for p in (live_sense._ORDER, _TO_YOU, live_sense._FOR_YOU))
    if not begun and wishes(rest, comma):
        return Call(name, "open", rest, asked_of_it or quoted)
    if begun and comma and not joined and not quoted and wishes(both, True):       # "Kannst du, Brepper, mal den Rechner öffnen?"
        return Call(name, "to", both)
    return Call(name, "open", both, asked_of_it or quoted or not begun and not wishes(both, True))
