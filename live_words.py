"""What a sentence heard in a live session is for (live_session.py): nothing at
all, a stop, a "yes", words for the field, a note, a command, a question, a
task … Rules on the words; no sound, no Qt, no model.

    heard = sort("Merk dir, dass die Rechnung raus muss.", Moment(field=False))
    heard.kind, heard.words, heard.sure     "note", "die Rechnung raus muss.", True

The rules are quick and certain, so they come first. What they leave open has
sure=False and goes to a small local model (live_judge.py) or, without one, is
shown to the person and nothing is done: to act on something said to somebody
else in the room is worse than to do nothing.

What was said comes from speech recognition. It writes "Brepper" as Prepper,
Repper, Preppe, Trepper, Rapper …, "schreib" as "schreibt" and "merk dir" as
"merkt ihr"; the patterns know that. The pattern for the name was counted on
266 recognised utterances (265 found) and on 2.8 million ordinary sentences
(146 false, none of them "sure").
"""
import re
import unicodedata
from dataclasses import dataclass, replace

KINDS = ("stop", "end", "yes", "no", "write", "note", "command", "past", "do", "ask", "fix", "other")
ACTS = ("write", "note", "command", "past", "do", "ask")        # something happens in the world

_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "’": "'", "`": "'"})


@dataclass(frozen=True)
class Moment:
    """What is known when somebody speaks."""
    always: bool = False        # "always ready": only what holds the name counts
    addressed: bool = False     # Brepper was spoken to a few seconds ago, so the name may be missing
    question: bool = False      # Brepper has asked something and waits for yes or no
    late: bool = False          # ... but that was a while ago: only with the name
    field: bool | None = None   # does a text field have the keyboard? None: nobody knows
    app: str = ""               # the program in front, for the model
    dictating: bool = False     # "dictation" was switched on by voice: everything goes into the field
    last: str = ""              # what the sentence before was taken for, "" when it is too long ago
    last_text: str = ""         # ... and that sentence
    called: bool = False        # always ready: it is known already that Brepper was called in it (live_name.py)


@dataclass(frozen=True)
class Heard:
    text: str                   # as recognised
    kind: str = "other"
    words: str = ""             # what it is about, without the name and without "note:", "write:"
    sure: bool = True           # False: only a guess, nothing is done on it
    name: str = ""              # was the name in it: "sure", "weak", "maybe" or ""
    why: str = ""               # the rule, for the log (never the words)
    to: str = ""                # kind "fix": what the sentence before should have been; "none": it was not for Brepper
    careful: bool = False       # a command that is asked back first when it was said without the name
    start: float = 0.0          # when it began and ended, on the session's clock
    end: float = 0.0
    guessed: bool = False       # nobody said the name: live_sense.py took it for one of Brepper's


def fold(text) -> str:
    """Small letters without accents; the words stay where they are."""
    return unicodedata.normalize("NFKD", (text or "").lower().translate(_FOLD)).encode("ascii", "ignore").decode()


def _bare(text) -> str:
    """Folded, without marks: "nein nein stopp"."""
    return " ".join(re.findall(r"[a-z0-9']+", fold(text)))


def _whole(pattern):
    return re.compile(rf"(?:{pattern})", re.I)


# ================================================================ the name
_HEY = r"(?:(?:hey|hei|hi|hallo|ok|okay|ey|he|also|so|ja|und|aeh|aehm|du|well)[,.!]?\s+){0,2}"
# What recognition writes for "Brepper". Sure: no word anybody says. Weak: a real word (rapper, pepper, prepper …).
_SURE = r"(?:br|pr|gr|dr|bl|wr)(?:ae|e|a)(?:pp?|bb?)(?:er|ers|a|ar|ah|or|e|as|en)"
_WEAK = r"(?:tr|kr|kl|r|p|b)(?:ae|e)(?:pp?|bb)(?:er|ers|a|ar|ah|e|as)|rapper|wrapper"
_REAL = {"prepper", "preppers", "grab", "graben", "traber", "treppe", "treppen", "pepper", "peppers", "rapper", "rappers",
         "klepper", "krepp", "crepes", "beppe", "peppe", "graeber", "grabe", "draper", "wrapper", "drape", "grape", "bread",
         "graber", "prape", "brabben", "traba"}
_FIRST = re.compile(rf"^\W*{_HEY}({_SURE})(?=\W|$|(?:notiz|note|stop))", re.I)
_FIRST_WEAK = re.compile(rf"^\W*{_HEY}({_WEAK})(?=\W|$)", re.I)
_LAST = re.compile(rf"[,\s]({_SURE}|{_WEAK})\W*$", re.I)


def name_in(text) -> tuple:
    """("sure" | "weak" | "maybe" | "", the words without the name). maybe:
    a real word that may be the name; counts only when a command or a
    question follows."""
    f = fold(text)
    for pattern, kind in ((_FIRST, "sure"), (_FIRST_WEAK, "weak")):
        m = pattern.match(f)
        if m is None:
            continue
        kind = "weak" if m.group(1) in _REAL else kind
        rest = f[m.end():]
        words, n = (text or "").split(), len(rest.strip(" ,.!?:;-").split())
        kept = words[len(words) - n:] if n else []
        if kept and rest[:1].isalpha():              # "Breppernotiz, …": the name grew onto the word after it
            kept[0] = kept[0][-len(rest.split()[0]):]
        apart = re.match(r"\s*[,!:]", rest) or m.group(0).strip().startswith("he")
        return (kind if kind == "sure" or apart else "maybe"), " ".join(kept)
    m = _LAST.search(f)
    if m and len(f.split()) <= 6:
        sure = m.group(1) not in _REAL and re.fullmatch(_SURE, m.group(1))
        return ("sure" if sure else "maybe"), (text or "")[:len(text) - (len(f) - m.start())].strip(" ,")
    return "", text or ""


# ================================================================ has the sentence ended?
_EN = set("the a an my your his her our their is are was were i you he she we they it of for from with to at by about and or "
          "but because that this what where when who how why please open close write note do did does can could would will "
          "have has had not".split())
_DE = set("der die das den dem des ein eine einen einem einer ich du er sie wir ihr es und oder aber denn weil dass ist sind "
          "war waren bin hat habe haben mit von vom zum zur im am auf für nicht mal bitte wie was wo wann wer warum mach "
          "öffne schreib zeig geh".split())
# Words no sentence ends in. German leaves out what a verb puts at the end: "Mach den Tab zu", "fangt schon mal an".
_OPEN_DE = set("der die das den dem des eine einen einem einer eines mein meine meinen meinem meiner dein deine und oder aber "
               "denn weil dass ob wenn als wie für von vom zum zur im am beim ins ans über unter durch gegen ohne um bis sehr "
               "ganz kein keine keinen hiermit etwas diese dieser dieses diesen diesem bitte?".split())
_OPEN_EN = set("the a an my your his her our their and or but because that if when as for with from to of at by about into "
               "very is are".split())

# ... and of these the ones that are never the last, however long nobody goes on ("stell die Seite auf Deutsch um",
# "explain what inflation is", "mach das" are whole). Before a question mark only the first line of each counts.
_CUT = set("den dem des eine einen einem eines meinen meinem deinen deinem und oder "
           "the a an my your their and or".split())
_CUT_ALSO = set("der die einer mein meine meiner dein deine aber denn weil dass ob wenn als wie für von vom zum zur im am beim "
                "ins ans gegen ohne bis hiermit diesen diesem dieser "
                "his her our but because if when as for from to of at by about into with".split())


def english(text) -> bool:
    words = re.findall(r"[a-zäöüß']+", (text or "").lower())
    return sum(w in _EN for w in words) > sum(w in _DE for w in words)


def unfinished(text) -> bool:
    """Does it sound as if more were to come ("öffne bitte mal den")?"""
    text = (text or "").strip()
    words = re.findall(r"[\w']+", text.lower())
    if not words:
        return False
    return text.endswith((",", "-", "…")) or announces(text) or words[-1] in (_OPEN_EN if english(text) else _OPEN_DE)


def announces(text) -> bool:
    """"Schreib:", and what to write comes after a breath."""
    return _ANNOUNCED.fullmatch(_bare(text)) is not None


def half(text) -> bool:
    """Is this certainly not all of it, also after the long wait? Nothing is done with it."""
    text = (text or "").strip()
    words = re.findall(r"[\w']+", text.lower())
    if not words or whole(text) or not unfinished(text):
        return False
    return text.endswith((",", "-", "…")) or announces(text) or words[-1] in _CUT or words[-1] in _CUT_ALSO and not text.endswith("?")


# ================================================================ stop, the end, yes and no
_NAME = rf"(?:{_SURE}|{_WEAK})"
_STOP = (r"st[oa]pp?|halt(?: (?:mal )?an)?|halt (?:die klappe|den mund)|moment(?: (?:mal|bitte|kurz))+|nein nicht|sei(?:d)?(?: mal| bitte| doch)* (?:still|ruhig|leise)|(?:be )?quiet|shut up|"
         r"abbrech\w*|abrech(?:n?en|e|t)|brich(?: das)? ab|abbruch|aufhoer\w*|hoer(?: mal| bitte| sofort| doch| jetzt| endlich)* auf(?: damit| (?:mit dem |zu )?(?:vorzulesen|vorlesen|lesen|reden|sprechen))?|"
         r"stop (?:reading|talking|speaking)(?: (?:it |that )?(?:to me|out loud|aloud))?|"
         r"cancel(?: (?:that|the|it))?|lass(?: das| es| mal)*(?: sein| bleiben)?|schluss(?: jetzt| damit)?|ruhe|"
         r"wart(?:e|et)?(?: mal| kurz| bitte)*|hold on|wait|enough|don't(?: do (?:that|it))?")
_AROUND_STOP = (rf"(?:nein|nee|noe|no|okay|ok|hey|bitte|please|mal|jetzt|sofort|it|at|that|now|nicht(?: das| weiter| so)?|"
                rf"(?:das |es |mir )?(?:reicht|genuegt|langt)(?: mir)?|(?:das ist |jetzt ist )?genug|(?:that's |that is )?enough|"
                rf"kurz|danke|thanks|\d+|{_NAME})")         # (a quick "nein, nein, nein" is heard as "999")
_STOPPED = re.compile(rf"(?:{_AROUND_STOP} )*(?:{_STOP})(?: (?:{_STOP}|{_AROUND_STOP}))*")
_END_FILL = rf"(?:okay|ok|so|gut|danke(?: dir| schoen)?|vielen dank|thanks|thank you|bitte|please|and|und|alles klar|{_NAME})"
_ENDS = (r"das (?:war|waer|waere|ist)(?: ?'?s| es| dann| jetzt| auch)*(?: alles)?(?: fuer (?:heute|jetzt|erste|s erste)| erst ?mal)?|"
         r"(?:das )?reicht(?: mir)?(?: fuer (?:heute|jetzt)| erst ?mal| jetzt)|"
         r"(?:gespraech|sitzung|session|zuhoeren)(?: jetzt| bitte)? (?:beenden|ende|aus|fertig)|(?:beende|stopp)(?: jetzt| bitte)? "
         r"(?:das |die )?(?:gespraech|sitzung|session|zuhoeren)|(?:mikro|mikrofon|microphone)(?: jetzt| bitte)? (?:aus|ausschalten|zu)|"
         r"(?:mach|schalt)e?(?: bitte| mal| jetzt)* das (?:mikro|mikrofon) (?:aus|ab)|"
         r"(?:du kannst (?:jetzt )?)?(?:aufhoeren|hoer(?: bitte| jetzt)* auf) (?:mit dem )?(?:zuzuhoeren|zuhoeren|mitzuhoeren)|"
         r"hoer(?: jetzt| bitte)*(?: nicht)? (?:mehr )?(?:zu|weg|mit)|"
         r"(?:tschuess|bis (?:spaeter|dann|bald|morgen)|auf wiedersehen|good ?bye|bye(?: bye)?) " + _NAME + "|"
         r"(?:that's|that is|that'll be) (?:all|it)(?: for (?:now|today))?|stop listening|(?:we're|we are|i'm|i am) done(?: here)?(?: for today)?|"
         r"end (?:the |this )?(?:session|conversation)|(?:microphone|mic) off|turn off the (?:microphone|mic)|you can stop listening")
_ENDED = re.compile(rf"(?:{_END_FILL} )*(?:{_ENDS})(?: {_END_FILL})*")
_NO_END = {"das ist", "das war", "das waere", "das waer", "das ist es", "hoer zu", "hoer bitte zu", "hoer mit", "hoer weg"}


def is_stop(text) -> bool:
    return bool(_STOPPED.fullmatch(_bare(text)))


def is_end(text) -> bool:
    bare = _bare(text)
    return bool(_ENDED.fullmatch(bare)) and re.sub(rf"\b{_END_FILL}\b ?", "", bare).strip() not in _NO_END


_EAR = re.compile(r"\b(?:mikro\w*|mic|microphone|listening|\w*zuhoeren|mitzuhoeren|hoer\w*)\b")


def ends_listening(text) -> bool:
    """"Mikrofon aus", "hör nicht mehr zu": is_end(), and it can only mean the microphone."""
    return is_end(text) and bool(_EAR.search(_bare(text)))


# As answer.yes_or_no (the window that asks takes the words itself); here only to know that it was an answer.
_YES = re.compile(r"(?:ja|jo|jawohl|yes|yep|yeah|ok|okay|klar|genau|passt|sicher|einverstanden|confirm(?:ed)?)"
                  r"(?: (?:ja|so|bitte|gerne?|klar|genau|passt|ok|okay|please|sure|(?:mach|tu)(?: das| es)?|do(?: it| that)?|go ahead|"
                  r"(?:send|schick|sende|loesch|loesche|delete)(?: es| sie| ihn| das| it)?(?: ab| weg)?))*"
                  r"|(?:mach|tu)(?: das| es)?(?: bitte)?|do it|do that|go ahead|(?:schick|sende|send)(?: es| sie| das| it)?(?: ab)?")
_NO = re.compile(r"(?:nein|nee|noe|no|nope|lass(?: das| es)?(?: sein| mal)?|bloss nicht|don't|"
                 r"(?:bitte )?nicht(?: machen| senden| loeschen)?)(?: .*)?")


def yes_or_no(text):
    bare = _bare(text)
    if _YES.fullmatch(bare):
        return True
    return False if _NO.fullmatch(bare) and len(bare.split()) <= 9 else None


# ================================================================ "no, that was a note"
_NOT = r"(?:nein|nee|noe|no|ach|quatsch|falsch|halt|sorry|moment|doch)[,.! ]+"
_WAS_DE = r"(?:das (?:war|ist|sollte|soll|waere|wird|gehoert)(?: doch| eigentlich| als| in| zu| nur| ein| eine| 'ne| ne| zum| fuer)*)"
_WAS_EN = r"(?:(?:that|this|it) (?:was|is|should (?:be|have been)|'s)(?: just| actually| supposed to be| meant (?:as|to be)| a| an| for)*|that's(?: just| actually| a| an)*)"
_FIXES = [(to, re.compile(rf"(?:{_NOT})*(?:{pattern})(?:[ ,.!]*(?:bitte|please|gemeint|meant|{_NAME}))*[ .!]*")) for to, pattern in (
    ("note", rf"{_WAS_DE} (?:notizen|notiz)(?: sein| werden)?|(?:mach|behandel)\w*(?: da| das| daraus| es| bitte| mal| lieber)* (?:eine |ne |als )?notiz"
             rf"(?: draus| daraus)?|(?:lieber |besser |bitte )?als notiz|{_WAS_EN} note|make (?:that|it|this) a note|as a note"),
    ("write", r"(?:das|es) (?:sollte|soll|muss|gehoert|kommt|musste)(?: doch| eigentlich| hier| da| dort| in das feld| ins feld)* (?:rein|hinein|hin|eingefuegt werden|ins feld)|"
              rf"(?:schreib|fueg|tipp|setz)\w* (?:das|es)(?: bitte| mal| doch| da| hier| dort| einfach)* (?:rein|ein|hin|hinein)|einfuegen|da rein|"
              rf"{_WAS_DE} (?:einfuegen|diktat|text|diktieren|schreiben)|{_WAS_EN} (?:dictation|text)|(?:that|this|it) (?:should|must|has to|goes|belongs)"
              r"(?: go| be| have gone)*(?: in| into)(?: here| there| the field)?|(?:type|insert|write|put) (?:that|it|this)(?: in)?(?: here| there)?"),
    ("do", rf"{_WAS_DE} (?:befehl|auftrag|aufgabe|kommando)|das (?:sollst|solltest|kannst) du (?:machen|tun|erledigen)|{_WAS_EN} (?:command|task|order)|"
           r"(?:please )?(?:do|execute) (?:that|it|this)|(?:mach|tu|erledige?)(?: das| es)(?: bitte| mal)*"),
    ("ask", rf"{_WAS_DE} frage(?: an dich)?|{_WAS_EN} question(?: for you)?"),
    ("none", r"(?:das (?:war|ist|galt) )?(?:doch |gar |eigentlich )*nicht (?:fuer dich|an dich|dir)|du (?:warst|bist) nicht(?: gemeint)?|"
             r"ich (?:hab|habe|rede|meine|meinte|spreche)(?: gerade| doch)* nicht (?:dich|mit dir)|(?:vergiss|ignorier)\w* (?:das|es)(?: wieder| bitte| einfach)*|"
             r"(?:loesch|nimm|mach) (?:das|es)(?: bitte| mal| doch)* (?:wieder|weg|raus|zurueck|wieder weg|wieder raus)|falsch|das war falsch|"
             r"(?:that|this|it) (?:wasn't|was not|isn't|is not)(?: meant)? for you|not (?:you|for you)|i (?:wasn't|was not|am not|'m not) talking to you|"
             r"(?:forget|ignore) (?:that|it|about it)|never ?mind|(?:remove|delete) (?:that|it)(?: again)?|that was wrong"))]
_UNDO = re.compile(r"(?:mach\w* (?:das|es)(?: bitte| mal)* )?(?:wieder )?rueckgaengig(?: machen)?|undo(?: that| it)?|take that back")


_NOT_FOR_YOU = re.compile(r"\b(?:nicht (?:fuer dich|an dich|dir|dich|mit dir|du|gemeint)|du (?:warst|bist) nicht|not (?:meant )?(?:for )?you|(?:wasn't|isn't) (?:meant )?for you|talking to you)\b")


def not_for_you(text) -> bool:
    """"Nein, das war nicht für dich": a correction that needs no name, nobody else could be told that."""
    return correction(text) == "none" and bool(_NOT_FOR_YOU.search(_bare(text)))


def correction(text) -> str:
    """What the sentence before should have been ("note", "write", "do",
    "ask", "none"), or "" when this is no correction."""
    f = " ".join(re.sub(r"[^a-z0-9' ,.!]", " ", fold(text)).split()).rstrip(" .!?")
    for to, pattern in _FIXES:
        if pattern.fullmatch(f):
            return to
    # "Nee, das war nicht für dich, lösch das wieder": every part of it says the same.
    parts = [p.strip() for p in re.split(r"[,.!]", f) if p.strip() and not re.fullmatch(_NOT[:-7], p.strip())]
    said = {next((to for to, pattern in _FIXES if pattern.fullmatch(p)), "") for p in parts}
    return said.pop() if len(parts) > 1 and len(said) == 1 else ""


# ================================================================ words for the field, notes
_MANNERS = r"(?:mal|bitte|doch|jetzt|eben|kurz|hier|da|einfach|noch|please|just|now)"
_LEAD = rf"^\W*(?:(?:ja|ok|okay|so|also|gut|und|aeh|ähm?|bitte|please|kannst du|könntest du|can you|could you)[,.]?\s+)*"
_ANNOUNCED = re.compile(rf"(?:{_NAME} )?(?:(?:bitte|please|mal|und|and|jetzt|now) )*(?:schreibt?|schreibe|tippe?|diktiere?|notiere?|notiz|merk(?:e|t)? (?:dir|ihr)|schreibt? (?:dir|ihr|mir) auf|"
                        r"schreib auf|write|type|note|take a note|write down)(?: (?:bitte|please|mal|folgendes|hier|this|here))*")
_WRITE_MARK = re.compile(_LEAD + rf"(?:schreib(?:e|t|en)?|tipp(?:e|t|en)?|diktier(?:e|t|en)?|diktat|füg(?:e|t)?(?:\s+{_MANNERS})*\s+ein|einfügen|"
                         rf"write|type|dictate|dictation|insert|put\s+(?:(?:this|that|it)\s+)?in(?:\s+here)?)(?:\s+{_MANNERS})*\s*[:,.…]+\s*(?P<x>\S.*)$",
                         re.I | re.S)
_WRITE_THERE = re.compile(_LEAD + r"(?:das (?:soll|kommt|muss|gehört) (?:da |hier |dort )*(?:rein|hinein|hin)|(?:that|this) (?:goes|should go) in(?: here)?)"
                          r"\s*[:,]\s*(?P<x>\S.*)$", re.I | re.S)
_WRITE_PLAIN = re.compile(_LEAD + rf"(?:schreib(?:e|t)?|write|füg(?:e|t)?(?:\s+{_MANNERS})*\s+ein|insert)(?:\s+{_MANNERS})*\s+(?P<x>\S.*)$", re.I | re.S)
_BREAKS = {"neue zeile": "\n", "naechste zeile": "\n", "zeilenumbruch": "\n", "new line": "\n", "next line": "\n",
           "neuer absatz": "\n\n", "naechster absatz": "\n\n", "absatz": "\n\n", "new paragraph": "\n\n", "next paragraph": "\n\n"}
_DICTATE_ON = re.compile(r"(?:starte? |start |beginn\w* )?(?:das |ein |mit dem |a )?(?:diktat|diktieren|diktiermodus|dictation)(?: an| ein| anschalten| einschalten| starten| beginnen| on)?|"
                         r"(?:schalte?|mach\w*|turn|switch) (?:mal |bitte )?(?:das |den |on )?(?:diktat|diktiermodus|dictation)(?: an| ein| on)?|fang\w* an (?:zu diktieren|mit dem diktat)|"
                         r"schreib\w*(?: jetzt| ab jetzt| bitte| alles)* mit|take dictation|start dictating")
_DICTATE_OFF = re.compile(r"(?:diktat|diktieren|diktiermodus|dictation) (?:ende|beenden|aus|ausschalten|fertig|stopp?|off|over)|"
                          r"(?:schalte?|mach\w*|turn|switch) (?:mal |bitte )?(?:das |den |off )(?:diktat|diktiermodus|dictation)(?: aus)?|ende(?: des)? diktats?|(?:end|stop) (?:of )?dictat(?:ion|ing)|"
                          r"(?:nicht mehr|hoer auf) (?:mit)?(?:zu)?schreiben")

_SMALL = r"(?:mir|dir|mal|bitte|doch|das|kurz|eben|dazu|hier|dafür|noch|auch|schnell|gleich)"
_NOTES = [re.compile(_LEAD + p + r"$", re.I | re.S) for p in (
    r"(?:(?:kleine|kurze|neue|eine|ne|'ne|kurz)\s+)*notiz(?:\s+(?:an mich(?: selbst)?|für mich|dazu|zu dieser seite))?\b\s*[:,.\-–]*\s*(?P<x>.*)",
    rf"(?:mach|schreib|nimm|erstell|leg|füg)\w*(?:\s+{_SMALL})*\s+(?:(?:noch\s+)?(?:eine|'ne|ne)\s+)?(?:(?:kleine|kurze|neue)\s+)?notiz"
    r"(?:\s+(?:dazu|hinzu|an|für mich|auf|draus))*\b\s*[:,.]?\s*(?P<x>.*)",
    rf"(?:merk|merke|merkt)\s+(?:dir|ihr|mir)(?:\s+{_SMALL})*\s*[:,]?\s*(?P<x>.*)",
    rf"notier\w*(?:\s+{_SMALL})*\s*[:,]?\s*(?P<x>.*)",
    rf"(?:schreib\w*|write|jot|note)(?:\s+(?:{_SMALL}|this|that|it))*\s+(?:auf|down)\b\s*[:,]?\s*(?P<x>.*)",
    rf"schreibt\s+ihr(?:\s+{_SMALL})*\s+auf\s*[:,]\s*(?P<x>.*)",              # "schreib dir auf", as it is heard
    rf"halt\w*(?:\s+{_SMALL})*\s+fest\b\s*[:,]?\s*(?P<x>.*)",
    rf"speicher\w*(?:\s+{_SMALL})*\s+als notiz\b\s*[:,]?\s*(?P<x>.*)",
    r"(?P<whole>(?:idee|gedanke|einfall|idea|thought)(?:\s+(?:für später|dazu|am rande|for later))?\s*[:,]\s*\S.*)",
    r"(?:(?:a|quick|new|short)\s+)*note(?:\s+to\s+(?:self|myself|me))?\s*[:,]\s*(?P<x>.*)",
    r"note\s+to\s+(?:self|myself|me)\s+(?P<x>.*)",
    r"(?:take|make|add|create|leave|write|save)(?:\s+me)?(?:\s+(?:a|another|this as a|that as a))?(?:\s+(?:quick|short|new))*\s+note(?:\s+(?:here|down))?"
    r"\b\s*[:,]?\s*(?P<x>.*)",
    r"remember\s+(?P<x>(?:that|this|to|the)\b.*)")]
_REMIND = re.compile(_LEAD + r"(?:erinner\w*\s+mich\b.*\S.*|remind\s+me\s+.*)$", re.I | re.S)
_THIS_PAGE = re.compile(r"(?:mir |dir )?(?:die|diese|dieser|this|the)\s+(?:seite|webseite|artikel|page|site|article|one)\b\s*[:,]?\s*", re.I)
# Said to a person, whatever it begins with: "Merk dir das mal, wenn du noch einmal zu spät kommst".
_YOU = re.compile(r"\b(?:du|dich|dein\w*|euch|euer|eure\w*|you|your|yours)\b", re.I)


def _capital(words) -> str:
    words = words.strip()
    return words[:1].upper() + words[1:]


def _note(rest, moment):
    if _REMIND.match(rest):
        return "note", _capital(rest), True, "remind"
    for pattern in _NOTES:
        m = pattern.match(rest)
        if m is None:
            continue
        groups = m.groupdict()
        words = (groups.get("whole") or groups.get("x") or "").strip(" ,:-–")
        words = re.sub(r"^(?:dass|that)\s+", "", words, flags=re.I) if not _THIS_PAGE.match(words) else words
        if not re.search(r"\w", words):
            words = ""
        return "note", _capital(words), not _YOU.search(words), "note"
    return None


def _write(rest, moment):
    bare = _bare(rest)
    if bare in _BREAKS:
        return "write", _BREAKS[bare], True, "break"
    for pattern in (_WRITE_THERE, _WRITE_MARK):
        m = pattern.match(rest)
        if m and re.match(r"(?i)(?:dass|ob|that|whether|if)\b", m["x"]):
            return "do", rest, bool(moment.always), "write: a job"
        if m:
            return "write", _capital(m["x"]), True, "write:"
    m = _WRITE_PLAIN.match(rest)
    if m is None:
        return None
    import pc_commands
    x = m["x"].strip()
    if _YOU.search(x.split()[0]):                                   # "Schreib deiner Oma mal wieder"
        return "other", rest, False, "to somebody"
    if pc_commands._JOB.search(x) or pc_commands._TO_SOMEBODY.match(x) or pc_commands._ABOUT_WRITING.fullmatch(x):
        # "Schreib Peter eine Nachricht" is a task; "schreib ihm, dass …" may also be said to somebody in the room.
        return "do", rest, bool(re.search(r"(?i)\b(?:nachricht|e-?mail|mail|antwort|whatsapp|sms|message|reply|bericht|gedicht|report|letter)\b", x)
                                and not _YOU.search(x)), "write: a job"
    if not re.search(r"(?i)\b(?:ich|wir|i|we|ist|sind|bin|vielen|danke|thank|hallo|hello|dear|sehr|liebe\w*|guten)\b", x) and len(x.split()) < 3:
        return "write", _capital(x), moment.field is not False, "write, short"
    return "write", _capital(x), True, "write"


# ================================================================ was it something they read? a question? a task?
_SEEN = (r"(?:gelesen|gesehen|angeschaut|angesehen|angeguckt|geguckt|gefunden|besucht|aufgerufen|aufgehabt|offen|geoeffnet|notiert|"
         r"aufgeschrieben|gemerkt|recherchiert|gegoogelt)")
_PLACE = r"(?:artikel|seite|webseite|website|video|rezept|beitrag|text|anleitung|angebot|tabelle|bericht|tutorial|eintrag|forum|shop)"
_PAST = [re.compile(p) for p in (
    rf"\b(?:wo|wann|was|welche[rsnm]?|woher)\b.*\b(?:hab|habe|hatte|haben|hatten)\b.*\b(?:ich|wir)\b.*\b{_SEEN}\b",
    rf"\b(?:wo|auf welcher seite|welche seite) (?:war|stand|steht|gab es|waren|hiess)\b(?: \w+){{0,3}}? (?:{_PLACE}|das mit|das ueber|etwas ueber|was ueber)",
    rf"\b(?:such|find|zeig|hol|oeffne|gib)\w*\b.*\b(?:das|den|die|dem|der|wo|was) (?:ich|wir)\b.*\b{_SEEN}\b",
    rf"\bich (?:hab|habe|hatte)\b.*\b{_SEEN}\b.*\b(?:wo|wann|welche[rs]?)\b (?:war|hab|habe|stand)\b",
    r"\b(?:zeig|such|lies|oeffne|find|was steht in)\w*\b.*\bmeine[nr]? notiz(?:en)?\b|^meine notizen\b|\bwas (?:hab|habe|hatte) ich(?: mir)? .*notiert\b",
    rf"\bwas war das\b.*\b{_PLACE}\b.*\b(?:ich|wir)\b.*\b{_SEEN}\b",
    r"\b(?:where|when|what|which)\b.*\b(?:did|have|had|was|were) (?:i|we)\b.*\b(?:read|see|seen|saw|watch|watched|look|looked|find|found|visit|visited|open|note|noted|reading|looking)\b",
    r"\b(?:which|what)(?: was| is| were)?(?: that| the| those)? (?:page|site|website|article|video|recipe|tab|post)s?\b.*\b(?:i|we) (?:read|saw|looked|watched|visited|had|found|was|were)\b",
    r"\b(?:which|what) (?:page|site|website|article|video) (?:had|did|was|said|showed)\b",
    r"\b(?:find|show|open|get|bring)\b.*\b(?:i|we) (?:read|saw|looked|watched|visited|had open|was reading|found)\b",
    r"\b(?:find|show|open|read)\b(?: me)? (?:all )?my notes?\b")]
_LOST = re.compile(r"\b(?:hingelegt|hingetan|gelassen|gesteckt|verloren|schluessel|brille|portemonnaie|fernbedienung|handy|jacke)\b")

# Things that are on a screen, and verbs for them.
_ON_SCREEN = (r"(?:knopf|button|taste|schalter|link|seite|webseite|website|homepage|tab|fenster|datei|dateien|ordner|e ?mails?|mails?|nachricht|nachrichten|einstellung|"
              r"einstellungen|formular|liste|treffer|ergebnis|ergebnisse|suchergebnis\w*|warenkorb|ueberschrift|absatz|tabelle|spalte|zeile|zelle|desktop|"
              r"windows|browser|posteingang|papierkorb|anhang|dokument|feld|suchfeld|suche|internet|netz|google|youtube|amazon|ebay|wikipedia|chrome|firefox|edge|excel|word|"
              r"outlook|whatsapp|modus|bildschirm|menue|profil|konto|pdf|foto|screenshot|benachrichtigungen|lesezeichen|kalender|filter|"
              r"links|page|site|file|files|folder|folders|message|messages|settings|setting|form|list|result|results|cart|basket|heading|paragraph|table|column|row|cell|"
              r"inbox|attachment|document|field|screen|menu|mode|light|bookmarks?|notifications?|calendar|web|online)")
_DO_VERB = (r"(?:klick|drueck|tipp|waehl|markier|fuell|trag|such|googel|geh|ruf|lad|speicher|druck|haeng|antwort|beantwort|leit|verschieb|benenn|kopier|ersetz|formatier|"
            r"sortier|filter|schalt|stell|aktivier|deaktivier|loesch|entfern|schick|send|leg|erstell|oeffne|schliess|nimm|uebersetz|fass|lies|zeig|scroll|mach|vergleich|"
            r"zentrier|unterstreich|fueg|setz|log|meld|finde?)(?:e|t|en|st)?|"
            r"(?:click|press|select|choose|pick|fill|search|google|go|download|upload|save|print|attach|reply|answer|forward|move|rename|copy|replace|format|sort|filter|turn|switch|"
            r"enable|disable|delete|remove|send|create|make|open|close|translate|summari[sz]e|read|show|find|scroll|look|put|compare|set|change)")
_DO = re.compile(rf"(?:{_DO_VERB})\b.*\b{_ON_SCREEN}\b")
_DO_ALONE = re.compile(r"(?:klick|scroll|googel|markier|formatier|sortier|zentrier)(?:e|t)?\b.*|(?:leit|send|schick)(?:e|t)? .*\bweiter|benenn(?:e|t)? .*\bum|"
                       r"lad(?:e|t)? .*\b(?:runter|herunter|hoch)|trag(?:e|t)? .*\bein|antworte? (?!mir|uns|endlich|gefaelligst).*\bdass .*|ersetz(?:e|t)? .*\bdurch .*|(?:click|scroll|google|download|upload|rename|attach|unsubscribe|reply to|summari[sz]e)\b.*")
_ASK_FIRST = re.compile(r"(?:(?:und|also|sag(?: mir)?(?: mal)?|weisst du|tell me|do you know)[, ]+)?(?:was|wer|wen|wem|wie|wo|wann|warum|wieso|weshalb|worum|woher|wohin|wofuer|womit|wieviele?|welche[rsnm]?|"
                        r"what|who|whose|where|when|why|how|which|what's|who's|where's|how's)\b")
_ASK_SURE = re.compile(r"(?:was ist (?:der|die|das|ein|eine|besser)\b|was (?:heisst|bedeutet|kostet)\b|wie (?:schreibt|buchstabiert|nennt|macht|berechnet) man\b|"
                       r"wie ?viele? \w+ (?:sind|hat|gibt|braucht|passen|ist)\b|wer (?:hat|war|ist|schrieb) .*\b(?:erfunden|geschrieben|entdeckt|gegruendet|komponiert|gemalt|gebaut|praesident\w*|kanzler\w*)\b|"
                       r"wie (?:hoch|lang|gross|alt|weit|schwer|tief|schnell|warm) (?:ist|sind|war)\b|erklaer\w* (?:mir|uns)\b|(?:sag|nenn|gib)\w* (?:mir|uns)(?: mal| bitte)* .*\b(?:ideen?|tipps?|beispiele?|vorschlaege?|synonyme?)\b|"
                       r"what(?:'s| is| are) (?:the|a|an)\b|what does .* mean\b|who (?:wrote|invented|discovered|founded|painted|composed)\b|"
                       r"how (?:many|far|tall|high|long|old|deep) (?:is|are|does|do|did|was)\b|how do you spell\b|explain\b)")
_HOME = re.compile(r"\b(?:denn|unser\w*|mein\w*|dein\w*|du|ihr|euch|hier|heute abend|gerade|schatz|papa|mama|los|er|you|your|our|my|he|she|this|that|there|dinner|essen)\b")
_ABOUT_SCREEN = re.compile(r"\b(?:hier|da|diese[rsnm]? (?:seite|artikel|mail|text|dokument|tabelle|datei|fenster)|auf (?:dem|meinem) bildschirm|here|(?:this|the) (?:page|article|mail|email|text|document|"
                           r"table|file|window)|on (?:the|my) screen)\b")
# Said to somebody in the room or on the phone; only without the name, and without a field the words could be for.
_TO_PEOPLE = re.compile(r"^(?:hey |du |ach |ja |nein |sag mal |hoer mal )*(?:schatz|schatzi|liebling|papa|mama|mami|papi|oma|opa|kinder|leute|jungs|maedels|honey|darling|sweetheart|dad|mom|mum|guys|kids)\b|"
                        r"^(?:und |sag mal |na |ey |hey )*(?:hast|bist|warst|hattest|kommst|gehst|willst|moechtest|magst|musst|isst|denkst|glaubst|findest|schlaefst|hoerst|siehst) du\b|"
                        r"^(?:habt|seid|kommt|geht|wollt|moechtet) ihr\b|^(?:did|are|were|have|do) you\b(?! know)|\bich (?:telefoniere|bin am telefon)\b|\bauf wiederhoeren\b|"
                        r"^(?:ja )?hallo hier (?:ist|spricht)\b|\bon the phone\b")
_AGAIN = re.compile(r"(?:und |jetzt |bitte |and )*(?:noch(?: ?mal| einmal)|nochmals|weiter so|noch (?:ein (?:bisschen|stueck|stueckchen|wenig)|etwas)(?: (?:mehr|weiter))?|noch mehr|mehr|"
                    r"again|once more|(?:a (?:little|bit)|some|a little bit) more|more|keep going)(?: bitte| please)?")


def is_past(text) -> bool:
    bare = _bare(text)
    return any(p.search(bare) for p in _PAST) and not _LOST.search(bare)


def _question(bare, mark) -> bool:
    return bool(_ASK_FIRST.match(bare)) or mark


_SOFT = re.compile(r"\s*\b(?:erst ?mal|a little(?: bit)?|a bit|ein (?:bisschen|wenig|klein wenig|stückchen))\b", re.I)


def whole(text) -> bool:
    """Is this a wish of its own, whatever its last word? "Kopier das" and "mach das" need no long wait."""
    _name, rest = name_in(text)
    return is_stop(rest) or is_end(rest) or yes_or_no(rest) is not None or bool(correction(rest)) or command(rest) is not None


def has_word(text) -> bool:
    return bool(re.search(r"\w", text or ""))


def wants_reminding(text) -> bool:
    """"Erinner mich …" is kept as a note; nobody rings a bell."""
    return bool(re.match(r"(?:bitte )?(?:erinner\w* mich|remind me)\b", _bare(text)))


def wording(rest) -> str:
    """The words the way pc_commands understands them ("scroll ein bisschen runter" without "ein bisschen")."""
    import pc_commands
    softer = _SOFT.sub("", rest)
    try:
        return rest if softer == rest or pc_commands.match(rest) else softer
    except Exception:  # noqa: BLE001
        return rest


def command(rest):
    """pc_commands.Command or None. Never raises: a list of programs that cannot be read is no reason to stop listening."""
    import core
    import pc_commands
    try:
        return pc_commands.match(rest) or (pc_commands.match(_SOFT.sub("", rest)) if _SOFT.search(rest) else None)
    except Exception:  # noqa: BLE001
        core.log.exception("live: matching a command")
        return None


# What can be shut in a room as well: asked first when the name was not said.
_HOUSE = re.compile(r"\b(?:fenster|window|windows|alles|alle|everything|all)\b|^(?:mach|schliess|close)\w*(?: (?:das|mal|bitte|it|this|that))* ?(?:zu)?$")
_WEATHER = re.compile(r"\bes (?:zieht|regnet)\b|\bit's (?:cold|freezing)\b")


def sort(text, moment=Moment()) -> Heard:
    """What a finished sentence is for, by the rules alone."""
    text = " ".join((text or "").split())
    heard = Heard(text, words=text)
    if not re.search(r"\w", text):
        return replace(heard, why="nothing said")
    import live_name
    call = live_name.called(text)
    name, rest = name_in(text)
    if moment.always and not moment.addressed:
        if call.how == "about" or call.name != "sure" and not (call.name and moment.called):
            name, rest = "", text                    # "Pepper, komm her", "ich mach das alles mit Brepper"
        elif call.how == "alone" or call.how == "to" or moment.called:
            name, rest = "sure", call.words
        else:                                        # "Brepper hat gestern …": the rules do not know (live_session._who)
            name, rest = "maybe", call.words
    elif name and (call.how == "about" or call.statement):
        name, rest = "", text                        # in a session: a sentence like others, that has Brepper in it
    if moment.question and yes_or_no(rest) is not None and (name in ("sure", "weak") or not moment.late):
        return replace(heard, kind="yes" if yes_or_no(rest) else "no", name=name, words=rest, why="answer")
    if is_stop(text):
        return replace(heard, kind="stop", why="stop")
    heard = replace(heard, name=name, words=rest)
    named = name in ("sure", "weak")
    if moment.always and not named and not moment.addressed:
        return replace(heard, sure=False, why="called?") if name else replace(heard, why="no name")
    if not re.search(r"\w", rest):
        return replace(heard, kind="name", why="only the name")
    known = named or moment.addressed

    if is_stop(rest):
        return replace(heard, kind="stop", why="stop")
    if is_end(rest) or (named and is_end(text)):
        return replace(heard, kind="end", why="end")
    if moment.last:
        to = correction(rest)
        if to == "none" and moment.last == "command" and _UNDO.fullmatch(_bare(rest)):
            to = ""
        if to or (moment.last in ("write", "note") and _UNDO.fullmatch(_bare(rest))):
            return replace(heard, kind="fix", to=to or "none", why="correction")
    bare = _bare(rest)
    if _DICTATE_OFF.fullmatch(bare):
        return replace(heard, kind="dictation", words="off", why="dictation off")
    if _DICTATE_ON.fullmatch(bare):
        return replace(heard, kind="dictation", words="on", why="dictation on")
    if moment.dictating and not named:
        if bare in _BREAKS:
            return replace(heard, kind="write", words=_BREAKS[bare], why="break")
        return replace(heard, kind="write", words=rest, why="dictating")

    for rule in (_note, _write):
        found = rule(rest, moment)
        if found:
            kind, words, sure, why = found
            if kind == "note" and not words and moment.last in ("other", "unsure", "write") and not moment.always:
                return replace(heard, kind="fix", to="note", why="note that")          # "Merk dir das": the sentence before
            return replace(heard, kind=kind, words=words, sure=sure or (named and kind != "other"), why=why)

    if moment.last == "command" and _AGAIN.fullmatch(bare):
        return replace(heard, kind="again", why="again")
    if is_past(rest):
        return replace(heard, kind="past", why="past")
    found = command(rest)
    if found is not None:
        if found.name == "type":
            return replace(heard, kind="write", words=found.args.get("text", rest), why="write")
        steps = (found, *found.steps)
        return replace(heard, kind="command", why="command " + found.name, 
                       careful=not named and any(c.name == "lock" or c.name == "close" and _HOUSE.search(bare) for c in steps))

    question = _question(bare, rest.endswith("?"))
    talk = bool(_TO_PEOPLE.search(bare))
    lead = re.sub(r"^(?:(?:ja|ok|okay|so|also|gut|und|bitte|jetzt|dann|kannst du|koenntest du|can you|could you|please|mir|mal|bitte)\s+)+", "", bare)
    on_screen = bool(_DO_ALONE.fullmatch(lead) or _DO.match(lead)) and not _YOU.search(rest) and not _WEATHER.search(bare)
    if known and not talk:
        if question or re.match(r"(?:erklaer|explain|sag mir|nenn|tell me|was|define)\b", bare):
            return replace(heard, kind="do" if _ABOUT_SCREEN.search(bare) else "ask", sure=named or bool(_ASK_SURE.match(bare)), why="question, by name")
        return replace(heard, kind="do", sure=named or on_screen, why="by name" if named else "on the screen")
    if talk:
        return replace(heard, kind="other", sure=not moment.field, why="to somebody")
    if on_screen:
        return replace(heard, kind="do", why="on the screen")
    if _ASK_SURE.match(lead) and not _HOME.search(re.sub(r"^\w+ (?:mir|uns)\b", "", lead)) or re.match(r"(?:sag|nenn|gib)\w* mir\b.*\b(?:ideen|tipps|beispiele|vorschlaege|synonyme)\b", bare):
        return replace(heard, kind="do" if _ABOUT_SCREEN.search(bare) else "ask", why="question")
    if question:
        return replace(heard, kind="ask", sure=False, why="a question to somebody")
    return replace(heard, kind="write" if moment.field else "other", sure=False, why="open")
