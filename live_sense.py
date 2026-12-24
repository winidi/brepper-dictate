"""Always listening, without the name: was this sentence for the computer?
(live_session.py, start(always=True, itself=True); off until the person chose it)

    sense = Sense(judge, around)
    guess = sense.weigh("Öffne mal den Rechner.", Signs(quiet=60.0))
    guess.level, guess.heard, guess.why     "sure", Heard(kind="command" …), "plain"

Nearly everything a room says is not for the computer, and to act on that is
worse than to do nothing. So there are three outcomes:

    sure    it is done
    maybe   a small question on the sign ("Öffne mal den Rechner?"), nothing else; a click or a "yes" does it
    no      forgotten at once: not shown, not logged, not kept

What decides, the cheap things first:

1. The words, by rules (wish()): does the sentence begin the way an order or a
   question to a computer does? Most of what is said ends here, and no model
   hears of it.
2. The moment (Signs), told by code: how long was it quiet before? Who talks to
   somebody goes on talking, so an order in the middle of a talk is at most a
   "maybe". Was something said to Brepper just before? Does another program use
   the microphone (a call) or play sound? Has anybody touched the computer
   lately? Is the voice as near as when Brepper was spoken to by name?
3. A small model on this computer or in the own network (MARKS), about the words
   alone. Without one, only the name counts.
4. What would happen (mild()): opening, scrolling, louder, searching and
   answering can be taken back or hurt nobody. Everything that changes,
   writes, closes or sends is at most a "maybe", unless Brepper was spoken to
   just before.

"No, that was not for you" (scold()) makes it stricter for a while.

The sentences around are never kept to judge the next one: only when somebody
spoke last, not what. No sound, no Qt.
"""
import re
import time
from dataclasses import dataclass, replace

import core
import live_words
from live_words import Heard, Moment

QUIET_S = 20.0                  # nobody spoke for so long: what comes now does not belong to a talk
LED_S = 15.0                    # so long after something for Brepper the next sentence is likely for it too
HERE_S = 60.0                   # ... for so long: somebody else may be sitting in the room and asking somebody else
AWAY_S = 600.0                  # nobody touched the computer for so long: nobody sits there
CLEAR = 0.85                    # how sure the recognition has to be of the words, 0 to 1
FAR_DB = 9.0                    # so much quieter than the person at the computer usually is: somebody else, or the television
KNOWN = 3                       # ... once so many sentences said how loud that is
STRICT_S = (600.0, 3600.0)      # after "that was not for you": the first time, and again within the hour
MOST_WORDS = 26                 # longer than this nobody orders a computer about in one breath


@dataclass(frozen=True)
class Signs:
    """What is known of the moment besides the words."""
    quiet: float = 3600.0       # seconds without a word before this sentence, of talk that was not for Brepper
    led: float = 3600.0         # seconds since something that was certainly for Brepper (the name, a yes), with no other talk in between
    call: str = ""              # a program that uses the microphone (live_around.Sounds)
    plays: str = ""             # a program that is heard
    idle: float = 0.0           # seconds since the mouse or a key was used
    clear: float = 1.0          # how sure the recognition was
    far: float = 0.0            # dB quieter than the person usually is


@dataclass(frozen=True)
class Guess:
    level: str                  # "sure", "maybe", "no"
    heard: Heard
    why: str = ""               # for the log and the tests, never the words
    asked: bool = False         # the model was asked


# ================================================================ the words
_LEAD = (r"(?:(?:ja|ok|okay|so|also|gut|und|dann|jetzt|na|aeh|aehm|hm|oh|ach|bitte|mal|doch|nochmal|please|now|then|and|so|well|uh|um|er|right|"
         r"hey|kannst du|koenntest du|wuerdest du|kann ich|magst du|can you|could you|would you|can i|let me|mir|uns|just|quickly)[ ,.!]+)*")
_ORDER_DE = (r"oeffnen?|schliesse?n?|mach|zeige?n?|suche?n?|finde?n?|google|geh|gehe|scroll\w*|klick\w*|drueck\w*|lies|spiele?|starte?n?|stopp\w*|"
             r"pausier\w*|halt\w*|dreh|stell|schalte?|wechs\w*|spring|hol|lade?|speicher\w*|loesche?|markier\w*|kopier\w*|fueg|setz|sortier\w*|filter\w*|"
             r"fass?|uebersetz\w*|erklaer\w*|sag|nenn|rechne?|schau|guck|schreib|antwort\w*|leite?|sende?|schick|trag|erstell\w*|leg|merk|notier\w*|erinner\w*|"
             r"aender\w*|formulier\w*|aktualisier\w*|spule?|ueberspring\w*|pack|leere?|streich|unterstreich\w*|teile?|tausch|fuelle?|trenn|verbind\w*|aktivier\w*|"
             r"deaktivier\w*|installier\w*|exportier\w*|reservier\w*|bestell|buche?|kauf|pruef|check|zaehle?|korrigier\w*|verbesser\w*|kuerze?|haenge?|hefte?|"
             r"archivier\w*|beend\w*|beantwort\w*|entfern\w*|waehle?|tippe?|fahre?|rufe?|schieb|lass|"
             r"verschieb\w*|benenn?|ersetz\w*|minimier\w*|maximier\w*|sperr?|druck\w*|vergleich\w*|gib|bring|wieder\w*|vergroesser\w*|verkleiner\w*|"
             r"ich (?:moechte|will|brauche?|braeuchte|suche?|wuerde gerne?|haette gerne?)")
_ORDER_EN = (r"open|close|show|search|find|google|go|scroll|click|press|read|play|start|stop|pause|turn|switch|bring|load|reload|refresh|save|delete|"
             r"select|copy|paste|insert|put|set|sort|filter|summari[sz]e|translate|explain|tell|look|write|type|reply|answer|forward|send|add|create|make|"
             r"take|remember|remind|move|rename|replace|minimi[sz]e|maximi[sz]e|lock|print|compare|give|zoom|mute|unmute|undo|launch|"
             r"skip|rewind|jump|change|text|message|email|grab|pull|empty|shut|restart|reboot|bookmark|share|export|cancel|book|order|buy|install|enable|disable|connect|"
             r"disconnect|check|count|highlight|mark|crop|rotate|attach|archive|enter|fill|underline|draft|rewrite|correct|fix|spell|convert|calculate|download|call|"
             r"i (?:want|need|would like|d like)")
_ORDER = re.compile(rf"{_LEAD}(?:(?:{_ORDER_DE}|{_ORDER_EN})(?:t|e|en|n)?)\b")
_INFINITIVE = (r"(?:oeffnen|aufmachen|zumachen|schliessen|starten|zeigen|suchen|anhalten|abspielen|weiterspielen|speichern|loeschen|scrollen|googeln|uebersetzen|zusammenfassen|"
               r"vorlesen|sortieren|ausdrucken|raussuchen|nachschauen|nachsehen|zeigen kannst|herunterfahren|runterfahren|ausschalten|einschalten|ausblenden|einblenden|aktualisieren|"
               r"vergroessern|verkleinern|hochladen|runterladen|herunterladen|kopieren|schreiben|schicken|antworten|eintragen|aufrufen|verschieben|umbenennen)")
_ORDER_LAST = re.compile(rf".*\b(?:{_INFINITIVE}|bitte|please)")
_ASK = re.compile(rf"{_LEAD}(?:was|wer|wen|wem|wie|wo|worum|woran|womit|wann|warum|wieso|weshalb|woher|wohin|wieviele?|welche[rsnm]?|gibt es|gibt|ist|sind|hat|habe? ich|steht|laeuft|wird|"
                  r"what|who|whose|where|when|why|how|which|whats|is|are|does|do|did|have i|will it)\b")
# Said to people: the polite and the plural form, what is theirs, and what no computer has or does.
_THEM = re.compile(r"\b(?:Sie|Ihnen|Ihre?[nmrs]?)\b")
_YOU = re.compile(r"\b(?:du|dich|deine?[nmrs]?|ihr|euch|eure?[nmrs]?|you|your|yours|yourself|he|she|er|wir|we|us|they|them|ihm|ihn|him|her)\b")
_YOURS = re.compile(r"\b(?:deine?[nmrs]?|eue?re?[nmrs]?|your|yours)\b")
_TO_ONE = re.compile(rf"{_LEAD}(?:schreib|antwort|schick|send|leite?|write|reply|answer|tell|send|forward)\w*\b")        # "antworte ihm": the one the mail is from
_ONE = re.compile(r"\b(?:ihm|ihr|ihnen|him|her|them)\b")
_SOON = re.compile(r"\b(?:kannst|koenntest|can|could)\b")                  # "Die Fotos vom Sommer, kannst du mir die …"
_VERB = re.compile(r"\b(?:ist|sind|war|waren|hat|habe?n?|wird|werden|geht|kommt|is|are|was|were|has|have|had|will|goes|comes)\b")
_WAY = re.compile(r"\b(?:bitte|please|runter|rauf|hoch|auf|zu|aus|an|weg|down|up|off|on|to)\b")
_DOING = re.compile(rf"\b{_INFINITIVE}\b")
_TELL_LAST = re.compile(r".*\b(?:schreiben|schicken|antworten|write|send|reply|tell)\b")
_THEN_IT = re.compile(r"\b(?:und|and|dann|then) \w+ (?:ihn|ihr|him|her|them)\b")         # "mach ein Bild und leg ihn dorthin": a thing
_CURIOUS = re.compile(r"\b(?:denn|eigentlich|anyway|actually)\b")         # "Was ist denn das?": so one asks people
_FOR_YOU = re.compile(r"^(?:.* )?(?:kannst|koenntest|wuerdest|magst|can|could|would|will) (?:du|you)\b")


def _plain(text) -> str:
    bare = " ".join(re.findall(r"[a-z0-9']+", live_words.fold(text))).replace("'", " ")
    return bare


def _parts(words) -> list:
    """The clauses of a sentence, plain: "Das ist zu laut, mach mal leiser" -> two."""
    return [p for p in map(_plain, re.split(r"[,.!?;:]+(?=\s|$)", words)) if p]


@dataclass(frozen=True)
class Wish:
    """A sentence that may be for the computer."""
    heard: Heard
    command: object = None      # pc_commands.Command, when it is one that runs at once
    mild: bool = True           # what would happen hurts nobody and can be taken back
    doubt: bool = False         # said the way one talks to people, too: "denn", "ich will", or the order comes after something else
    told: bool = False          # the rules of a session were certain what it is for (live_words.sort)


def wish(words):
    """A Wish, or None: this is not how anybody talks to a computer. Rules only."""
    words = re.sub(r"^(\W*)Er setzt?\b", r"\1Ersetze", words)         # how "ersetz" is heard
    n = len(words.split())
    if not n or n > MOST_WORDS or _THEM.search(re.sub(r"^\W*\w+", "", words)):
        return None
    bare = _plain(words)
    heard = live_words.sort(words, Moment())
    if heard.kind == "other" and heard.sure or heard.kind in ("stop", "end", "yes", "no", "name", "dictation", "fix"):
        return None
    command = live_words.command(words) if heard.kind == "command" else None
    if command is not None and _YOURS.search(bare):
        return None                             # "Such mal deine Jacke": Brepper has none
    if command is not None:
        return Wish(heard, command, mild_command(command))
    rest = _FOR_YOU.sub("", bare)
    if _TO_ONE.match(bare) or _FOR_YOU.match(bare) and _TELL_LAST.match(bare):
        rest = _ONE.sub("", _FOR_YOU.sub("", re.split(r"\b(?:dass|that)\b", (_parts(words) or [""])[0])[0]))       # what the message says is about people
    mine = not _YOU.search(_THEN_IT.sub("", rest))          # nobody is addressed or talked about in it
    if heard.kind == "past":
        return Wish(heard, told=True)
    if heard.kind in ("note", "write") and heard.sure:
        return Wish(heard, mild=False, told=heard.kind == "note")
    if _ORDER.match(bare) or any(_ORDER_LAST.fullmatch(p) for p in _parts(words)[:1]):
        return Wish(replace(heard, kind="do" if heard.kind in ("other", "write", "do") else heard.kind, words=words), mild=mild(bare),
                    doubt=bool(_WANT.match(bare)), told=heard.kind == "do" and heard.sure) if mine else None
    if _ASK.match(bare) and mine:
        return Wish(replace(heard, kind="do" if heard.kind == "do" else "ask", words=words), doubt=bool(_CURIOUS.search(bare)), told=heard.kind == "do" and heard.sure)
    later = next((p for p in _parts(words)[1:] if _ORDER.match(p)), "")
    if mine and (later or n <= 9 and (_THING.search(bare) or _SCREEN_WORD.search(bare)) and (_WAY.search(bare) or _DOING.search(bare)) and not _VERB.search(bare)):
        return Wish(replace(heard, kind="do", words=words), mild=mild(later or bare), doubt=True)
    return None


_WANT = re.compile(rf"{_LEAD}(?:ich (?:moechte|will|brauche?|braeuchte|wuerde|haette)|i (?:want|need|would|d))\b")
CLICK = re.compile(rf"{_LEAD}(?:klick\w*|drueck\w*|click|press|select|waehl\w*)\b")
_THING = re.compile(rf"\b{live_words._ON_SCREEN}\b")
_SCREEN_WORD = re.compile(r"\b(?:scroll\w*|zoom\w*|\w*scrollen|vollbild|full ?screen|bildschirm|musik|music|video|rueckgaengig|undo|screenshot|bildschirmfoto|google|online|lautstaerke|volume|percent|prozent)\b")
_LITTLE = set("""der die das den dem des ein eine einen einem einer und oder auf in im ins an am zu zum zur von vom mit fuer nach bei aus ueber ich es mir mich mal bitte doch noch
    dann ist sind war was wer wie wo wann warum welche welcher welches hier da so jetzt nochmal wieder weiter etwas bisschen stueck nur sag sagen kann kannst koennte
    the a an and or on in into to of for with at by is are was me my please it that this then there now more bit just can could what who how when where why which
    es heraus los alles gibt gibts geht bedeutet heisst passiert hat hab habe hast sein haben machen sagen sehen
    ahead on out off again everything all did do does say said mean means going happened happening s have has be go see okay ok yes no ja nein""".split())
_WEAK_VERB = re.compile(rf"{_LEAD}(?:geh\w*|go|zeig\w*|show|bring\w*|hol\w*|take|nimm|sag\w*|wechs\w*|switch|jump|spring\w*)\b")


def names_something(w) -> bool:
    """Does the sentence say by itself what it is about? "Zeig mal", "when?", "weiter" do not: they belong to something said before."""
    if w.command is not None:
        steps = w.command.steps or (w.command,)
        return any(c.matches for c in steps) or bool(_THING.search(_plain(w.heard.words)) or _SCREEN_WORD.search(_plain(w.heard.words))) or w.command.name in ("screenshot", "side_by_side", "tab_new")
    bare = _plain(w.heard.words)
    verb = _ORDER.match(bare)
    return any(x not in _LITTLE for x in (bare[verb.end():] if verb else bare).split())


def begins(words) -> bool:
    """For the first seconds of a long piece: may it become a wish?"""
    parts = _parts(words)
    return any(_ORDER.match(p) or _SOON.search(p) for p in parts) or bool(parts and _ASK.match(parts[0]) and not _YOU.search(_plain(words)))


# ================================================================ what would happen
MILD = {"open", "switch", "scroll", "tab_new", "tab_next", "tab_previous", "tab_number", "tab_reopen", "back", "forward", "reload", "zoom", "volume",
        "mute", "unmute", "pause", "play", "next", "previous", "minimize", "maximize", "restore", "snap", "show_desktop", "fullscreen", "side_by_side",
        "find_here", "screenshot", "switch_last", "task_view", "start_menu", "list", "time", "date", "battery"}
TELLS = {"time", "date", "battery"}      # to do it is a word on the screen, no more than the small question would be
SOUND = {"volume", "mute", "unmute", "pause", "play", "next", "previous"}
# Tasks that only look for something, show it or tell about it. Whatever else is wanted counts as a change.
_LOOKS = re.compile(rf"{_LEAD}(?:(?:oeffne|zeig|such|find|google|geh|wechs|spring|scroll|lies|spiel|starte?|hol|bring|lade?|sortier|filter|fass?|uebersetz|erklaer|sag|nenn|rechne?|"
                    r"schau|guck|vergleich|vergroesser|verkleiner|minimier|maximier|"
                    r"open|show|search|find|google|go|scroll|read|play|start|pause|switch|load|reload|refresh|sort|filter|summari[sz]e|translate|explain|tell|look|compare|zoom|launch)"
                    r"(?:e|t|en|n|le|ln)?|ich (?:brauche?|suche|moechte|will)|i (?:need|want))\b")
_CHANGES = re.compile(r"\b(?:schreib\w*|schick\w*|send\w*|antwort\w*|loesch\w*|entfern\w*|speicher\w*|erstell\w*|verschieb\w*|umbenenn\w*|ersetz\w*|kopier\w*|notier\w*|"
                      r"bestell\w*|kauf\w*|buch(?:en|e|t)|ueberweis\w*|druck(?:e|en|t)|installier\w*|deinstallier\w*|anmeld\w*|abmeld\w*|anruf\w*|schliess\w*|beende\w*|sperr\w*|"
                      r"write|send|reply|answer|forward|delete|remove|save|create|rename|replace|copy|paste|insert|add|order|buy|book it|pay|print|install|uninstall|"
                      r"post|call|close|quit|exit|lock|shut|restart|unsubscribe)\b")
_SAY = re.compile(rf"{_LEAD}(?:sag\w*|tell|bedank\w*)\b(?! (?:(?:mal|doch|bitte|please|noch|nochmal|kurz) )*(?:mir|uns|me|us|was|wie|wo|wann|wer|ob|welche\w*|an)\b)")      # "sag dem Handwerker per Mail"
_ANEW = re.compile(r"\b(?:start|boot)\w*\b.*\bneu\b|\bneu ?(?:start|boot)\w*")          # the computer, a program: what is not saved is gone


def mild_command(command) -> bool:
    steps = command.steps or (command,)
    return all(c.name in MILD and not any(m.target.ask for m in c.matches) for c in steps)


def mild(bare) -> bool:
    """Of a task for the model: nothing in it changes, writes, closes or sends."""
    steps = [s.strip() for s in re.split(r"\b(?:und|and|then|danach|anschliessend)\b", bare)]
    if _ANEW.search(bare) or _SAY.match(bare) or any(_ORDER.match(s) and not _LOOKS.match(s) for s in steps[1:]):
        return False
    return bool(_LOOKS.match(bare)) and not _CHANGES.search(re.sub(rf"^{_LEAD}(?:ich \w+|i \w+|\w+)", "", bare))


# ================================================================ the model
FORM = {"type": "object", "additionalProperties": False, "required": ["for"],
        "properties": {"for": {"type": "string", "enum": ["computer", "either", "person"]}}}
MARKS = """A microphone is open all day in a home with a computer. Almost everything it hears is said to people: at the table, on the phone, by children, by somebody talking to themselves or reading aloud, on television and radio. Now and then somebody at the computer tells the computer something, without calling it by name. The computer can: open programs, pages, files, folders, tabs and windows and close them, scroll, click, zoom, search the web and the mails, play and pause music and video, make it louder or softer, tell time and weather, answer questions of knowledge, do sums, translate, sum up the page, find again what was read, keep notes and reminders, enter appointments, write and answer mails and messages, change the text, file or picture that is open.
You get one sentence as speech recognition wrote it, with words misheard now and then ("Mehl" for "Mail", "schreibt" for "schreib"). Who is it for?
computer: it is a complete wish the computer can do, said the way one talks to a computer. Hardly anybody would say it to a person beside them.
either: the computer can do it, and one says just the same to a person: "make it louder", "what time is it?", "show me the picture", "write him that I am late"
person: everything else. Things in the house and the street, family, body, feelings, stories, news, advertising. Also what somebody is told to do at another computer: "... and send it to me", "now click on the left", "go to our website"."""


# ================================================================ weighing
NO, MAYBE, SURE = "no", "maybe", "sure"


class Sense:
    """judge: live_judge.Judge, whose model is asked. around: live_around.Around or
    None. clock: seconds. weigh() may take as long as the model does (at most four seconds)."""

    def __init__(self, judge=None, around=None, clock=time.monotonic):
        self.judge, self.around, self.clock = judge, around, clock
        self._strict_until = self._scolded = 0.0
        self._loud = []                     # how loud the last sentences were that were certainly for Brepper, in dB

    # ------------------------------------------------------------------ what is known
    @property
    def able(self) -> bool:
        """Is there a model to ask? Without one only the name counts. At once: what was found out last."""
        return self.judge is not None and self.judge.there()

    @property
    def strict(self) -> bool:
        return self.clock() < self._strict_until

    def sounds(self):
        """live_around.Sounds, or one that knows nothing."""
        if self.around is None:
            return None
        try:
            return self.around.now()
        except Exception:  # noqa: BLE001
            core.log.exception("live: the sounds around")
            return None

    def scold(self):
        """"That was not for you": stricter for ten minutes, the second time within an hour for an hour."""
        now = self.clock()
        again = self._scolded and now - self._scolded < STRICT_S[1]
        self._scolded, self._strict_until = now, max(self._strict_until, now + STRICT_S[1 if again else 0])

    def known(self, loud):
        """So loud (dB) was a sentence that was certainly for Brepper."""
        self._loud = [*self._loud[-7:], loud]

    def far(self, loud) -> float:
        """How much quieter this is than the person usually is; 0 as long as nobody knows."""
        return max(0.0, sorted(self._loud)[len(self._loud) // 2] - loud) if len(self._loud) >= KNOWN else 0.0

    def is_far(self, loud) -> bool:
        return self.far(loud) > FAR_DB

    # ------------------------------------------------------------------ the decision
    def weigh(self, words, signs=Signs(), shown=None) -> Guess:
        """shown(words) -> does something in the window in front bear the name of what is to be clicked? None: nobody knows."""
        nothing = Heard(words, words=words)
        if signs.call:
            return Guess(NO, nothing, "a call")
        w = wish(words)
        if w is None:
            return Guess(NO, nothing, "no order")
        if self.judge is None or self.judge.ready() is None:
            return Guess(NO, nothing, "no model")
        led = signs.led < LED_S
        talk = signs.quiet < QUIET_S and not led
        name = w.command.name if w.command else ""
        sound = name in SOUND
        if sound:                                       # louder, pause: there has to be something to hear
            if talk and not signs.plays:
                return Guess(NO, nothing, "nothing plays")
            top = SURE if signs.plays or led else MAYBE
            asked, said = False, "computer"
        else:
            says = names_something(w)
            if talk and not says and name not in TELLS:
                return Guess(NO, nothing, "too little in a talk")
            top = MAYBE if talk or not (w.mild or led) or not (led or name in TELLS or says) or w.doubt and not led else SURE
            asked = not (w.command and says and not talk and not _WEAK_VERB.match(_plain(words)))
            said = self._who(words) if asked else "computer"
            if said == "person" and not talk and (w.told or w.command and says):
                said = "either"                         # after a quiet time, and the words are the ones people use for it: shown at least
            if said != "person" or w.command is None and CLICK.match(_plain(words)):
                there = shown(words) if shown is not None and CLICK.match(_plain(words)) else None
                said = "computer" if there else "either" if there is False and said == "computer" else said
            if said == "person":
                return Guess(NO, nothing, "for a person", asked)
            if said == "either" and not (led and w.mild) and name not in TELLS:
                top = MAYBE
        if asked and signs.clear < CLEAR or signs.far > FAR_DB or (w.heard.kind == "ask" or name in TELLS) and signs.idle > HERE_S and not led or signs.idle > AWAY_S and not sound or self.strict:
            top = MAYBE
        return Guess(top, replace(w.heard, sure=True, careful=w.heard.careful and top == SURE, why="for me: " + (name or w.heard.kind)),
                     "talk" if talk else "changes something" if not w.mild else "open" if top == MAYBE else "plain", asked)

    def _who(self, words) -> str:
        said = self.judge.ask([{"role": "system", "content": MARKS}, {"role": "user", "content": "Sentence: " + words}], FORM) if self.judge else None
        return (said or {}).get("for") or "person"
