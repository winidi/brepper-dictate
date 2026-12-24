"""Commands that run at once, without a model: "Öffne den Rechner", "Tab
schließen", "Lautstärke auf 30 Prozent", "scroll down", "wie spät ist es".

    command = match("Kannst du mal bitte den Rechner öffnen?")    Command("open", …) or None
    result = run(command, Context(bridge=…, front=…))             Result(ok, text, …)

match() says yes only when everything that was said is one command, or a few
harmless ones in a row ("geh zurück und scroll runter"). Everything else is
None and goes to the model: a wrong "yes" does something nobody asked for, a
"no" only costs a second. So "öffne X" counts only when X is found on this
computer (pc_open.find), and "schreib X" only when X is clearly the text
itself and not a job ("schreib Peter eine Mail").

What was said comes from speech recognition: capitals, punctuation, polite
words and little fillers do not matter ("Ja, öffne mir doch mal eben bitte
den Editor."), German and English both work whatever the language of the
program is.

In a browser with Brepper's extension, tabs and scrolling go through the
bridge; everywhere else shortcuts and the wheel do it. A Result carries an
undo where taking it back is cheap, and a question (ask) where the person
should say yes first.

The idea to run common commands without asking a model is also Opensky's
(commands.js, MIT); the grammar here is our own.
"""
import datetime
import functools
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import a11y_url
import core
import pc_open
import pc_windows as pw
from i18n import language, tr
from pc_open import fold

MAX_WORDS = 14              # longer than this is no command (but text to type may be)
STRONG, WEAK = 0.80, 0.93   # how sure a name must be after "öffne" and after "zeig mir", "geh zu"
CLOSING = 0.88              # … and before a window goes


@dataclass(frozen=True)
class Command:
    """What to do. name is one of the names in _RUN; matches holds what was
    found for "open", "switch" and "close"."""
    name: str
    args: dict = field(default_factory=dict)
    matches: tuple = ()             # pc_open.Match, the best first
    steps: tuple = ()               # the commands of a chain


@dataclass
class Context:
    """What a command may use: the line to the browser extension
    (recall_server.Bridge or None), the window that was in front when the
    person spoke (None: look now), and who judges keys and text before they
    go into a window: check(window, "press" or "type", keys or text) -> a
    pc_guard.Verdict (None: nobody)."""
    bridge: object = None
    front: object = None
    check: Callable | None = None


@dataclass(frozen=True)
class Choice:
    """One of several things that fit; go() does it."""
    name: str
    detail: str
    go: Callable


@dataclass(frozen=True)
class Result:
    ok: bool
    text: str                                       # one short sentence for the person
    undo: Callable | None = None                    # takes it back: undo() -> Result
    choices: tuple = ()                             # several fit: Choice for each, for the person to pick
    ask: str = ""                                   # a question to answer first; then go() -> Result
    go: Callable | None = None
    window: object = None                           # the window it happened in or that was opened
    picture: object = None                          # a picture that was taken (pc_shot.Shot)
    tells: bool = False                             # the words are what they asked for (the time), not a note of what was done


# ======================================================= what was said, without the manners
_POLITE = [re.compile(p, re.I) for p in (
    r"^(?:(?:ja|ok|okay|so|also|gut|na|ähm?|öhm?|hm+|hey|hallo|hi|ach|komm|los|jo|ey|hoppla|hoppala|oops|ups|mensch|"
    r"hä|yo|ugh|yes|well|um+|uh+|alright|all right|du(?=,))[,.!]?\s+)+",
    # "Dann öffnen wir mal den Editor", not "Dann ging er nach Hause".
    r"^(?:dann|danach)\s+(?=(?:öffnen? wir|öffne|mach|starte|schließ|schliess|geh|zeig|such)e?\b)",
    r"^sag(?: mir)? mal,?\s+(?=(?:kannst|könntest|würdest|magst|öffne|mach)\b)", r"^(?:brepper|prepper|breper|bräpper|bräper|pepper)[,.!:]?\s+", r"^(?:computer|windows|pc),\s+",
    r"^(?:bitte|please|sei (?:doch |bitte |mal )*so (?:gut|nett|lieb|freundlich)(?: und|,)|kindly)[,]?\s+",
    r"^(?:wärst du|wären sie) (?:bitte |mal )*so (?:gut|nett|lieb|freundlich)(?:,? und|,)?\s+",
    r"^(?:(?:kannst|könntest|würdest|magst)(?: du)?|(?:können|könnten|würden) sie)\s+"
    r"(?:(?:mir|uns|bitte|mal|vielleicht|einmal|eben|kurz|schnell)\s+)*(?=\S)",
    # "Ich würde das Fenster schließen" is an opinion, "ich würde gern …" is a wish.
    r"^ich (?:möchte|will|(?:würde|hätte)(?: jetzt| mal| bitte| einmal)* gerne?)"
    r"(?: gerne?| jetzt| mal| bitte| einmal| eben| kurz)*\s+"
    r"(?:dass du\s+)?(?=\S)",
    r"^(?:(?:can|could|would|will) you|i(?: would|'d|’d)? (?:like|want)(?: you)? to|i wanna|let'?s|go ahead and)\s+",
    r"^(?:mal|doch|nun|jetzt|schnell|kurz|eben|einmal|vielleicht|just|now|quickly)\s+")]
_POLITE_END = re.compile(r"(?:[,\s]+(?:bitte(?: schön| sehr)?|danke(?: schön| dir)?|vielen dank|mal|jetzt|gleich|"
                         r"kurz|schnell|eben|sofort|"
                         r"für mich|please|thanks|thank you|now|for me|right now|quickly|real quick|okay|ok|ja|los|"
                         r"gerne?|"
                         r"könntest du|kannst du|würdest du|brepper))+[\s.!?,]*$", re.I)
_FILL = set("""mal doch bitte eben kurz schnell einfach jetzt mir uns please just now der die das den dem des the ein eine
    einen einem einer nen ne n a hier here dieses diesen diese dieser this that aktuelle aktuellen aktuelles aktueller current
    mein meine meinen my gerade grad sofort es ihn sie it for me ganze ganzen whole entire aeh aehm hm hey ey jo
    ja na oh ach ok okay ma plz pls yo ugh uh um bruder alter dude danke thanks gleich endlich already von vom of einmal
    vielleicht""".split())
# Two words that are one, and what recognition writes for words it hears in
# commands (measured with Parakeet), in the folded text.
_JOINED = [(re.compile(rf"\b{a}\b"), b) for a, b in (
    ("vollbild ?modus|full ?screen(?: mode)?|vollbild", "vollbild"), ("screen ?shots?|bildschirm ?fotos?|bild "
    "?schirm ?foto", "screenshot"),
    ("start ?menue?|start menu", "startmenue"), ("task view|aufgaben ?ansicht", "taskview"),
    ("neu ?laden", "neu laden"),
    (r"(herunter|hinunter|runter|hinauf|rauf|hoch|weiter|rein|raus|ran|heran|heraus) ?(?:ge)?(scroll|zoom)(?:en|e)?",
     r"\1 \2"),
    ("(?:brow?ser ?)?(?:t[aeo]b|tapp?|taeb|tepp?|tabb|taps?|reiter|registerkarte|registrierkarte|karteikarte)s?",
     "tab"),
    ("skroll?en?|skroll|sc?hroll?en?|scrol+(?:en|e|t|ing)?|scholl(?:en|e)?|skrol(?:len|le)?|scroll(?:en|e|t|ing)",
     "scroll"),
    ("ton ?st(?:u|ur)mm?", "ton stumm"), ("st(?:u|ur)mm? ?schalten", "stummschalten"),
    ("ton(?=(?:laut|leis)er?\\b)", "ton "),
    ("tun (aus|an|laute?r?|leiser?)$", r"ton \1"), ("voll (?:bild|wild)", "vollbild"),
    ("(computer|pc|bildschirm) ?sperren", r"\1 sperren"),
    ("(drueck|mach|schieb|verschieb|fueg|lad|stell|setz|dreh|spiel)e?t", r"\1"),
    ("(markier|kopier|minimier|maximier|speicher|aktualisier)(?:n|en?|t)", r"\1en"),
    ("w ?lan", "wlan"), ("wie ?viel", "wieviel"), ("wie ?vielten?", "wievielten"), ("what s|whats|what is", "whats"),
    ("un ?mute", "unmute"), ("zoome[nt]?", "zoom"))]


# "Tab" is written "Tag" half the time. Only with a verb that no day has.
_TAG = re.compile(r"^(?:schliesse?|oeffne|mach|hol)\b.*\btag\b(?: (?:zu|auf|zurueck|wieder|her))*$|"
                  r"^(?:geschlossenen|letzten|den) tag "
                  r"(?:schliessen|zumachen|wieder ?herstellen|wieder oeffnen)$")


def _clean(text):
    """The words without greeting, manners and marks at the end; as written."""
    text = " ".join((text or "").replace("\u00a0", " ").split())
    text = re.sub(r"^[\s\"„“”'‚‘’.,!?-]+|[\s\"„“”'.,!?;:…-]+$", "", text)
    while True:
        before = text
        text = _POLITE_END.sub("", text)
        for pattern in _POLITE:
            text = pattern.sub("", text, count=1)
        text = text.strip(" .,!?")
        if text == before:
            return text


def _plain(text):
    """The bare words for the rules: folded, no fillers, pairs joined."""
    text = fold(re.sub(r"(\d)\s*%", r"\1 prozent ", text))
    for pattern, new in _JOINED:
        text = pattern.sub(new, text)
    if _TAG.search(text):
        text = re.sub(r"\btag\b", "tab", text)
    said = text.split()
    # "füg das ein": the last "ein" is no article.
    return " ".join(w for i, w in enumerate(said) if w not in _FILL or w == "ein" and i == len(said) - 1 and i)


_ONES = ("null eins zwei drei vier fuenf sechs sieben acht neun zehn elf zwoelf dreizehn vierzehn fuenfzehn sechzehn "
         "siebzehn achtzehn neunzehn").split()
_TENS = "zwanzig dreissig vierzig fuenfzig sechzig siebzig achtzig neunzig".split()
_EN = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
       "seventeen "
       "eighteen nineteen").split()
_EN_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
NUMBERS = {**{w: i for i, w in enumerate(_ONES)}, **{w: i for i, w in enumerate(_EN)}, "ein": 1, "eine": 1, "einen": 1,
           "hundert": 100, "hundred": 100, "one hundred": 100, "a hundred": 100, "halb": 50, "haelfte": 50, "half": 50,
           **{t: 20 + 10 * i for i, t in enumerate(_TENS)}, **{t: 20 + 10 * i for i, t in enumerate(_EN_TENS)},
           **{("ein" if i == 1 else _ONES[i]) + "und" + t: 20 + 10 * n + i for n, t in enumerate(_TENS)
              for i in range(1, 10)},
           **{f"{t} {_EN[i]}": 20 + 10 * n + i for n, t in enumerate(_EN_TENS) for i in range(1, 10)}}


def number(words):
    """"30", "dreißig", "fünfundzwanzig", "twenty five" -> int, None for others."""
    words = fold(words).replace("-", " ")
    return int(words) if words.isdigit() else NUMBERS.get(words)


_NUM = r"(\d{1,3}|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + r")"

# ================================================== commands without a name in them
# A rule: the command, its arguments, groups of words of which each must be
# there, and words that may be there. In any order, but every word that was
# said has to be in the rule: one word more ("nicht", "ich", "morgen") and it
# is a sentence, not a command. The first rule that fits wins.
_CLOSE = "zu zumachen dicht schliessen schliess schliesse close closed kill shut"
_WIN = "fenster window programm program app anwendung"
_SHOW = "zeig zeige zeigen show anzeigen"
_GO = ("geh gehe gehen go wechsel wechsle wechsele wechseln spring springe springen jump switch zu zum zur to in "
       "ins an ans auf nach gib bring")
_MAKE = ("mach mache machen make tu do stell stelle stellen setz setze dreh drehe drehen schalt schalte schalten "
         "turn put lass")
_LITTLE = "etwas bisschen bissl bisserl wenig stueck stueckchen kleines klein little bit slightly tick"
_DOWN = "runter unten down tiefer abwaerts herunter hinunter lower"
_UP = "hoch oben up rauf aufwaerts herauf hinauf hoeher higher"
_SCROLLING = (f"scroll geh gehe gehen go bring mich blaetter blaettern rutsch move nach weiter weiterhin noch "
              f"nochmal mehr more further wieder again seite page zurueck {_LITTLE}")
_TONE = "ton sound lautstaerke audio lautsprecher volume"
_MEDIA = "musik video lied song wiedergabe music playback playing film podcast movie track titel serie hoerbuch"
_LOUD = f"{_TONE} {_MEDIA} pc computer"
_SONG = "lied song titel track stueck video folge episode"
_PC = "pc computer bildschirm rechner screen laptop windows system"
_PAGE = "seite webseite page website internetseite"
_ASK = ("sag sagen tell zeig zeige show check checken ist is haben habe hab hat denn eigentlich noch wir ich i do "
        "have you did s so alles was da uebrig")

_PLACE = ("schieb schiebe schieben leg lege legen pack packe packen setz setze setzen stell stelle stellen zieh "
          "ziehe ziehen mach machen verschieb verschiebe "
          "verschieben beweg bewege bewegen tu tun move put push place nach auf in an seite rand side to on into zu "
          "rueber screen bildschirm bildschirms anordnen half halb "
          "maximieren gross fest")

_RULES = [(name, args, [set(n.split()) for n in need], set(may.split())) for name, args, need, may in (
    # --- tabs, before windows: "Tab" is the smaller thing
    ("tab_reopen", {}, ["tab", "wieder wiederherstellen zurueckholen reopen restore geschlossenen geschlossene "
                        "closed undo"],
     f"{_MAKE} oeffne oeffnen oeffn open auf aufmachen letzten letzte zuletzt last hol holen her zurueck back bring "
     f"close geschlossen neu"),
    ("tab_reopen", {}, ["tab", "letzten letzte zuletzt last", "oeffne oeffnen oeffn open auf aufmachen hol holen "
                        "her bring"],
     f"{_MAKE} zurueck back neu nochmal"),
    ("tab_reopen", {}, ["tab", "bring", "back"], ""),
    ("tab_reopen", {}, ["tab", "hol holen bring", "zurueck wieder her"], ""),
    ("tab_new", {}, ["tab", "neuen neuer neues neue neu new noch weiteren leeren another extra"],
     f"{_MAKE} oeffne oeffnen oeffn open auf aufmachen create start starte up brauch brauche gib erstell erstelle "
     f"add leeren einen"),
    ("tab_new", {}, ["tab", "oeffne oeffnen oeffn aufmachen open add"], ""),
    ("tab_close", {}, ["tab", _CLOSE + " weg"], f"{_MAKE} seite"),
    ("tab_close", {}, [_PAGE, "schliessen schliesse schliess close zumachen"], ""),
    ("tab_next", {}, ["tab", "naechsten naechster naechste naechstes next weiter rechts anderen"],
     f"{_GO} einen eins one over"),
    ("tab_previous", {}, ["tab", "vorherigen vorheriger voriger vorigen vorherige letzten letzter previous last "
                          "prev zurueck back links davor"],
     f"{_GO} einen eins one"),
    ("tab_next", {}, ["tab", "wechsel wechsle wechsele wechseln switch"], ""),
    # --- windows
    ("show_desktop", {}, ["desktop schreibtisch", f"{_SHOW} geh go wechsel frei freimachen"], "zu zum to auf mach"),
    ("show_desktop", {}, ["desktop"], ""),
    ("show_desktop", {}, ["alles alle everything all", "minimieren minimiere minimier minimize verstecken verstecke "
                          "versteck hide"],
     "fenster windows programme apps"),
    ("task_view", {}, [_SHOW, "alle all offenen offene open", "fenster windows programme programs apps"], ""),
    ("task_view", {}, ["taskview"], f"{_SHOW} oeffne open"),
    ("start_menu", {}, ["startmenue"], f"{_SHOW} oeffne oeffnen oeffn open mach auf"),
    ("side_by_side", {}, ["nebeneinander", "fenster windows programme apps beide beiden"],
     f"{_PLACE} {_SHOW} beide beiden zwei zwo offenen letzten anordnen"),
    ("side_by_side", {}, ["side", "by", "windows apps both two"], "put place show snap move both two the last open"),
    ("switch_last", {}, [_WIN, "naechstes naechste anderes anderen letztes letzte letzten vorheriges vorherige "
                         "vorherigen voriges vorige vorigen next previous other last wechseln wechsel switch"],
     f"{_GO} zurueck back wieder"),
    ("close", {}, [_WIN, _CLOSE + " beenden beende exit quit"], "mach mache machen wieder down"),
    ("minimize", {}, ["minimieren minimiere minimier minimize"], _WIN),
    ("minimize", {}, [_WIN, "klein runter einklappen verstecken verstecke versteck hide ablegen shrink ausblenden"],
     "mach mache machen"),
    ("maximize", {}, ["maximieren maximiere maximier maximize maximise"], _WIN),
    ("snap", {"side": "left"}, ["links linke linken left", "fenster window haelfte half bildschirmhaelfte andocken "
                                "snap dock"], _PLACE),
    ("snap", {"side": "right"}, ["rechts rechte rechten right", "fenster window haelfte half bildschirmhaelfte "
                                 "andocken snap dock"], _PLACE),
    ("maximize", {}, ["gross big", "mach mache machen make"], ""),
    ("maximize", {}, [_WIN, "gross groesser vergroessern bildschirmfuellend maximal big bigger"],
     "mach mache machen make"),
    ("restore", {}, [_WIN, "kleiner normal normale wiederherstellen restore smaller verkleinern originalgroesse "
                     "zuruecksetzen fenstergroesse"],
     "mach mache machen make stell auf zurueck groesse size wieder"),
    ("restore", {}, ["unmaximize fenstergroesse"], "wiederherstellen zuruecksetzen normale normal"),
    ("fullscreen", {}, ["vollbild"], f"{_MAKE} {_SHOW} {_GO} aus ein im on off beenden verlassen exit leave enter "
     f"toggle aktivieren aktivier "
                                     "einschalten ausschalten anschalten anmachen rein wieder"),
    # --- the page
    ("reload", {}, ["neu nochmal", "laden lad lade laedt load"], f"{_PAGE} tab"),
    ("reload", {}, ["aktualisieren aktualisiere aktualisier reload refresh"], f"{_PAGE} tab browser"),
    ("reload", {}, ["update updaten erneuern erneuere", _PAGE], ""),
    ("back", {}, ["zurueck back zurueckgehen zurueckblaettern"], f"nochmal noch geh gehe gehen go {_PAGE} eins one "
     f"schritt step spring springe blaetter blaettern zu zur to vorherigen vorherige "
                                   "letzten letzte previous last navigier navigiere wieder"),
    ("back", {}, ["vorherige vorigen vorherigen vorige letzte letzten previous last", _PAGE],
     f"{_SHOW} geh gehe go zu zur to auf wieder zurueck back"),
    ("forward", {}, ["vorwaerts forward"], f"geh gehe gehen go {_PAGE} one eins spring"),
    ("forward", {}, ["vor weiter weiterblaettern", _PAGE], "geh gehe gehen go blaetter spring"),
    ("forward", {}, ["naechste next naechsten", _PAGE], f"{_SHOW} geh gehe go zu zur to auf"),
    # --- sound, before scrolling: "Ton runter"
    ("volume", {"level": 100}, [_LOUD, "ganz voll volle maximale maximum max maximal full",
                                "laut auf hoch lautstaerke volume maximum max maximal"], _MAKE),
    ("volume", {"step": 5}, ["lauter louder hoeher aufdrehen laut", _LITTLE], f"{_MAKE} {_LOUD} noch werden"),
    ("volume", {"step": 5}, [_LOUD, "hoch rauf up erhoehen erhoehe increase raise mehr", _LITTLE], f"{_MAKE} noch"),
    ("volume", {"step": 10}, ["lauter louder"], f"{_MAKE} {_LOUD} noch werden viel deutlich much"),
    ("volume", {"step": 10}, [_LOUD, "hoch rauf up erhoehen erhoehe erhoeh increase raise mehr hoeher oben "
                              "aufdrehen plus more crank"], f"{_MAKE} noch nach"),
    ("volume", {"step": 10}, [_LOUD, "laut loud"], f"{_MAKE} noch"),
    ("volume", {"step": 5}, ["dreh drehe turn", "auf up", _LITTLE], _LOUD),
    ("volume", {"step": 10}, ["dreh drehe turn", "auf up"], _LOUD),
    ("volume", {"step": -5}, ["leiser leise quieter softer niedriger", _LITTLE], f"{_MAKE} {_LOUD} noch werden"),
    ("volume", {"step": -5}, [_LOUD, "runter down senken senke lower decrease reduce", _LITTLE], f"{_MAKE} noch"),
    ("volume", {"step": -10}, ["leiser leise quieter softer"], f"{_MAKE} {_LOUD} noch werden viel deutlich much"),
    ("volume", {"step": -10}, [_LOUD, "runter down senken senke lower decrease reduce reduzieren reduziere "
                               "verringern verringere niedriger minus "
                                      "weniger herunter unten less"], f"{_MAKE} noch nach"),
    ("volume", {"step": -5}, ["turn", "down", _LITTLE], _LOUD),
    ("volume", {"step": -10}, ["turn", "down"], _LOUD),
    ("mute", {}, ["stumm mute stummschalten lautlos stummstellen"], f"{_MAKE} {_LOUD} auf"),
    ("mute", {}, [_TONE, "aus off weg ausschalten ausmachen abschalten abstellen ausstellen ab"], f"{_MAKE} ganz"),
    ("unmute", {}, ["unmute entstummen"], _LOUD),
    ("unmute", {}, [_TONE, "an ein on einschalten anschalten anmachen aktivieren anstellen wieder"],
     f"{_MAKE} back wieder"),
    ("unmute", {}, ["stummschaltung", "aus aufheben beenden deaktivieren off"], _MAKE),
    # --- playing
    ("next", {}, ["naechstes naechster naechsten naechste next", _SONG],
     "spiel spiele play spring springe skip zu zum to go abspielen spielen"),
    ("next", {}, ["spiel spiele play", "naechstes naechsten next"], ""),
    ("previous", {}, ["spiel spiele play", "vorheriges vorherigen previous"], ""),
    ("next", {}, ["ueberspringen ueberspring ueberspringe skip"], f"{_SONG} zum naechsten one"),
    ("previous", {}, ["vorheriges voriges vorheriger voriger vorherigen vorigen letztes letzter letzten previous "
                      "last prev", _SONG],
     "spiel spiele play spring springe zu zum to go back zurueck abspielen spielen wieder nochmal again"),
    ("previous", {}, [_SONG, "zurueck back"], "eins one go geh"),
    ("pause", {}, ["pause pausieren pausiere pausier"], f"{_MEDIA} mach mache drueck auf hit"),
    ("pause", {}, [_MEDIA, "anhalten halt halte stopp stoppe stoppen stop unterbrechen unterbrich aus ausmachen off "
                   "beenden ausschalten"],
     f"{_MAKE} an abspielen"),
    ("play", {}, ["play abspielen weiterspielen resume fortsetzen weiterlaufen"],
     f"{_MEDIA} weiter drueck auf lassen spiel spiele hit"),
    ("play", {}, [_MEDIA, "an spiel spiele spielen starte start starten weiter ab anmachen continue laufen fort "
                  "einschalten"], f"{_MAKE} wieder weiter"),
    ("play", {}, ["spiel spiele", "weiter ab"], ""),
    # --- scrolling
    ("scroll", {"to": "bottom"}, ["ende seitenende schluss bottom unterste end",
                                  "scroll geh gehe gehen go bring spring springe springen jump seite page nach zum "
                                  "ans to seitenende ganz"],
     f"{_DOWN} mich zu bis an auf webseite way all"),
    ("scroll", {"to": "bottom"}, [_DOWN, "ganz komplett way bis"],
     "scroll geh gehe gehen go bring mich spring springe springen jump nach zu to all seite page wieder"),
    ("scroll", {"to": "top"}, ["anfang seitenanfang top beginning oberste",
                               "scroll geh gehe gehen go bring spring springe springen jump seite page nach zum an "
                               "ans to seitenanfang back zurueck ganz"],
     f"{_UP} mich zu bis auf webseite way all wieder"),
    ("scroll", {"to": "top"}, [_UP, "ganz komplett way bis"], "scroll geh gehe gehen go bring mich spring springe "
     "springen jump nach zu to all seite page wieder zurueck back"),
    ("scroll", {"to": "down", "pages": 0.35}, [_DOWN, _LITTLE], _SCROLLING),
    ("scroll", {"to": "up", "pages": 0.35}, [_UP, _LITTLE], _SCROLLING),
    ("scroll", {"to": "down", "pages": 2}, [_DOWN, "viel weit far lot"], _SCROLLING),
    ("scroll", {"to": "up", "pages": 2}, [_UP, "viel weit far lot"], _SCROLLING),
    ("scroll", {"to": "down"}, [_DOWN], _SCROLLING + " eins"),
    ("scroll", {"to": "up"}, [_UP], _SCROLLING + " eins"),
    ("scroll", {"to": "down"}, ["scroll"], "weiter on noch further keep bisschen etwas"),
    # --- zoom
    ("zoom", {"to": "reset"}, ["zoom", "zuruecksetzen reset normal zurueck 100 hundert"], "auf prozent stell setz to"),
    ("zoom", {"to": "reset"}, ["originalgroesse normale normal actual", "groesse originalgroesse size zoom"], "auf"),
    ("zoom", {"to": "in"}, ["zoom", "in rein ran heran hinein naeher groesser hoch"],
     f"{_LITTLE} weiter noch mehr more"),
    ("zoom", {"to": "out"}, ["zoom", "out raus heraus hinaus weg kleiner runter"], f"{_LITTLE} weiter noch mehr more"),
    ("zoom", {"to": "in"}, ["groesser bigger larger", f"{_MAKE} alles everything groesser bigger larger"],
     f"{_LITTLE} noch"),
    ("zoom", {"to": "out"}, ["kleiner smaller", f"{_MAKE} alles everything kleiner smaller"], f"{_LITTLE} noch"),
    ("zoom", {"to": "in"}, ["groesser bigger larger vergroessern vergroessere enlarge",
                            "schrift text seite page font darstellung ansicht buchstaben schriftgroesse"],
     f"{_MAKE} {_LITTLE} noch"),
    ("zoom", {"to": "out"}, ["kleiner smaller verkleinern verkleinere",
                             "schrift text seite page font darstellung ansicht buchstaben schriftgroesse"],
     f"{_MAKE} {_LITTLE} noch"),
    # --- editing
    ("select_all", {}, ["alles all everything gesamten", "markieren markiere markier markiert select auswaehlen "
                        "waehle waehl mark highlight"], "text aus"),
    ("copy", {}, ["kopieren kopiere kopier copy"], "text markierten markierte markiertes markierung auswahl "
     "selection selected teil in zwischenablage clipboard to"),
    ("cut", {}, ["ausschneiden cut"], "text markierten markierte auswahl selection"),
    ("cut", {}, ["schneid schneide", "aus"], "text markierten auswahl"),
    ("paste", {}, ["einfuegen paste reinkopieren"], "text zwischenablage inhalt aus clipboard from in kopierten "
     "kopiertes"),
    ("paste", {}, ["fueg fuege", "ein"], "text zwischenablage inhalt aus kopierten"),
    ("undo", {}, ["rueckgaengig undo revert"], "mach mache machen letzte letzten letztes aenderung aktion schritt "
     "last change action eingabe"),
    ("redo", {}, ["wiederholen redo wiederherstellen"], "letzte letzten aktion aenderung schritt last action change"),
    ("save", {}, ["speichern speicher speichere save abspeichern"],
     "datei dokument file document ab changes aenderungen"),
    # --- the computer
    ("screenshot", {"what": "area"}, ["screenshot", "bereich ausschnitt teil area region selection part"],
     f"{_MAKE} erstell erstelle take aufnehmen eines"),
    ("screenshot", {"what": "window"}, ["screenshot", "fenster window"],
     f"{_MAKE} erstell erstelle take aufnehmen eines"),
    ("screenshot", {}, ["screenshot"], f"{_MAKE} erstell erstelle erstellen nimm aufnehmen take brauch brauche "
     f"bildschirm desktop auf screen schiess schiesse "
                                       "capture grab ganz ganzem ganzer need"),
    ("screenshot", {}, ["bildschirm screen", "fotografieren fotografier fotografiere abfotografieren"], ""),
    ("lock", {}, ["sperren sperre sperr lock", _PC], ""),
    ("lock", {}, ["bildschirmsperre"], "an aktivieren aktivier"),
    ("list", {}, ["was welche whats which what", "offen geoeffnet open auf an laufen running",
                  "fenster programme apps anwendungen windows programs"],
     f"{_ASK} sind are laufen currently alle"),
    ("list", {}, ["was whats", "offen geoeffnet open"], f"{_ASK} currently"),
    ("list", {}, ["welche which what", "programme programs apps", "laufen running"], f"{_ASK} are currently sind"),
    ("list", {}, ["liste list", "fenster programme windows programs apps"], "alle all open auf offenen"),
    ("time", {}, ["spaet", "wie"], _ASK),
    ("time", {}, ["uhrzeit"], _ASK + " aktuelle welche"),
    ("time", {}, ["uhr", "wieviel"], _ASK),
    ("time", {}, ["zeit time", "sag sagen tell nenn"], ""),
    ("time", {}, ["time", "whats what tell"], "is s do you have"),
    ("date", {}, ["tag wochentag datum date day weekday", "heute heut today todays heutige heutiges"],
     f"{_ASK} welcher welches welchen whats what fuer is"),
    ("date", {}, ["wochentag datum date day weekday", "welcher welches welchen whats what"], f"{_ASK} is"),
    ("date", {}, ["datum date", "sag sagen tell nenn zeig show check"], "heutige heute"),
    ("date", {}, ["wievielten wievielte"], f"{_ASK} heute heut"),
    ("battery", {}, ["akkustand batteriestand akkuladung"], _ASK + " wie mein"),
    ("battery", {}, ["akku batterie battery", "wie wieviel whats what how check level status"],
     f"{_ASK} voll leer stand level status prozent percent much left uebrig at bei"),
)]
_WORDS = {w for _, _, need, may in _RULES for group in (*need, may) for w in group}


@functools.lru_cache(2048)
def _near_word(word):
    """A long word that was misheard, as the word of a command it sounds like:
    "speichren", "minimiern"."""
    if len(word) < 6 or word in _WORDS or word in _NTH or number(word) is not None:
        return word
    if len(word) > 9 and word.startswith("un"):             # "ungespeichert" is the opposite
        return word
    best = max(((pc_open.alike(word, w), w) for w in _WORDS if len(w) > 5), default=(0, word))
    return best[1] if best[0] >= (0.9 if len(word) < 7 else 0.85) else word


# Not misheard, but said of something: "Das Programm schließt einfach". (At the start it is
# the misheard "schließ": _VERBS.)
_TOLD = {"schliesst", "beendet", "closes"}
# What loses something wants the very word, or one that sounds the same: "abschließen" and
# "Schlüssel" are near enough to "schließen" for a scroll, not for closing a window.
_LOSES = {"close", "tab_close", "paste"}
_LOSING = set(f"{_CLOSE} beenden beende exit quit weg einfuegen paste".split())


def _by_rule(plain):
    said = set(plain.split())
    if not said or len(said) > 9 or said & _TOLD:
        return None
    unsure = {near for w in said if (near := _near_word(w)) != w and near in _LOSING and pc_open.alike(w, near) < 0.93}
    for heard in (said, {_near_word(w) for w in said}):
        for name, args, need, may in _RULES:
            if all(heard & group for group in need) and heard <= may.union(*need):
                if name in _LOSES and heard is not said and unsure:
                    continue
                # "Zu dem Programm" is a way there, "das Programm zu" an order; "the window closed" has happened.
                if name in ("close", "tab_close") and (plain.startswith("zu ") or plain.endswith(" closed")):
                    continue
                return Command(name, dict(args))
        if said <= _WORDS:
            break
    return None


# --- with a number or a side in them
_LOUD_ANY = "(?:" + _LOUD.replace(" ", "|") + ")"
_WINDOW = "(?:" + _WIN.replace(" ", "|") + ")"
_LEVEL = re.compile(rf"(?:turn|crank|set|put|make)(?: {_LOUD_ANY})?(?: up| down)? to {_NUM}(?: percent)?|"
                    rf"(?:(?:stell|stelle|setz|setze|mach|dreh|set|turn|put|schalt|regel) )?{_LOUD_ANY}(?: level)? "
                    rf"(?:auf |zu |to |at |bei )?{_NUM}"
                    rf"(?: prozent| percent)?(?: (?:stellen|stell|setzen|setz|laut))?|(?:auf )?{_NUM} (?:prozent|"
                    rf"percent) (?:lautstaerke|volume|laut)|"
                    rf"(?:mach |stell |dreh )?(?:lauter|leiser|louder|quieter) auf {_NUM}(?: prozent| percent)?|"
                    rf"(?:stell |mach )?auf {_NUM} (?:prozent|percent)(?: stellen)? (?:lautstaerke|volume)")
_STEPS = re.compile(rf"(?:mach |mache |dreh |stell |turn )?(?:{_LOUD_ANY} )?(?:um )?{_NUM} (?:prozent|percent) "
                    rf"(?P<way>lauter|leiser|louder|quieter|hoeher|niedriger)|"
                    rf"(?P<way2>erhoehe|senke|increase|decrease|raise|lower) {_LOUD_ANY} (?:um|by) {_NUM}(?: "
                    rf"prozent| percent)?")
_TAB_NUMBER = re.compile(rf"(?:(?:geh|wechsel|spring|go|switch|jump) (?:zu |to |in |auf )?)?(?:tab(?: nummer| "
                         rf"number)? {_NUM}|(?P<nth>ersten|erster|zweiten|zweiter|dritten|"
                         r"dritter|vierten|fuenften|sechsten|siebten|achten|first|second|third|fourth|fifth|sixth|"
                         r"seventh|eighth) tab)")
_NTH = {w: i for i, line in enumerate(("ersten erster first", "zweiten zweiter second", "dritten dritter third",
                                       "vierten fourth",
                                       "fuenften fifth", "sechsten sixth", "siebten seventh", "achten eighth"),
                                       1) for w in line.split()}
_PAGES = re.compile(rf"(?:scroll|geh|blaetter) (?:um )?{_NUM} (?:seiten|pages|seite|page) (?:nach )?(?P<way>unten|"
                    rf"runter|weiter|down|oben|hoch|rauf|up)|"
                    rf"scroll (?P<way2>down|up|runter|hoch|nach unten|nach oben) (?:um )?{_NUM} (?:seiten|pages|"
                    rf"page|seite)")
_SIDE_WORDS = {"links": "left", "left": "left", "linke": "left", "linken": "left", "rechts": "right", "right": "right",
               "rechte": "right", "rechten": "right", "oben links": "top left", "oben rechts": "top right",
               "unten links": "bottom left", "unten rechts": "bottom right", "top left": "top left",
               "top right": "top right",
               "bottom left": "bottom left", "bottom right": "bottom right", "mitte": "center", "center": "center",
               "middle": "center"}
_SIDE = r"(?P<side>" + "|".join(sorted(_SIDE_WORDS, key=len, reverse=True)) + r")"
_SNAP = re.compile(rf"(?:(?:schieb|schiebe|leg|lege|pack|setz|stell|zieh|mach|dock|verschieb|verschiebe|bewege|"
                   rf"beweg|tu|snap|move|put|push|place|dock) )"
                   rf"(?P<what>.*?) ?(?:(?:nach|auf|in|an|zu|to|on|in to|into) )*{_SIDE}(?: (?:seite|haelfte|rand|"
                   rf"side|half|ecke|corner))?(?: (?:von |of |vom )?(?:bildschirm|screen))?(?: an| andocken| "
                   rf"schieben)?|"
                   rf"(?P<what2>{_WINDOW}) (?:nach |auf |in |an |zu )*(?P<side2>" + "|".join(_SIDE_WORDS) + r")(?: "
                   r"(?:seite|haelfte|andocken|schieben|anordnen))*")
_SCREEN = re.compile(rf"(?:schieb|schiebe|verschieb|verschiebe|beweg|bewege|move|send|zieh|pack|leg) (?P<what>.*?) "
                     rf"?(?:auf|zu|to|in|rueber auf) (?:anderen|zweiten|naechsten|other|second|next) (?:bildschirm|"
                     rf"monitor|screen|display)|"
                     rf"{_WINDOW} auf (?:anderen|zweiten|naechsten) (?:bildschirm|monitor)")

# =================================================================== commands with a name
_F = (r"(?:\s+(?:mal|doch|bitte|eben|kurz|schnell|gleich|einfach|jetzt|mir|uns|wieder|nochmal|noch mal|einmal|"
      r"vielleicht|please|just|quickly|up|me))*")
# (command, kinds of targets, how sure it has to be, pattern with the name in <x>)
_ANY = None
_START = ("program", "window", "site", "file")
_OPEN = [(kind, kinds, floor, re.compile(p, re.I)) for kind, kinds, floor, p in (
    ("open", _ANY, STRONG, rf"(?:öffne|öffnen|offne|öffnest|öffnet|öffn|öffner|open){_F}\s+(?P<x>.+)"),
    ("open", _ANY, STRONG, rf"(?:mach|mache){_F}\s+(?P<x>.+?)\s+auf"),
    ("open", _ANY, STRONG, r"(?P<x>.+?)\s+(?:(?:zu\s+)?(?:öffnen|aufmachen)|aufzumachen)"),
    ("open", _START, STRONG, rf"(?:starte|start|starten|launch|run|führe){_F}\s+(?P<x>.+?)(?:\s+aus)?"),
    ("open", _START, STRONG, r"(?P<x>.+?)\s+(?:zu\s+)?(?:starten|ausführen|hochfahren)"),
    ("open", _ANY, WEAK, rf"(?:ruf|rufe){_F}\s+(?P<x>.+?)\s+auf"),
    ("open", _ANY, WEAK, r"(?P<x>.+?)\s+(?:aufrufen|anzeigen)"),
    ("open", _ANY, WEAK, rf"(?:zeig|zeige|show|bring up|pull up){_F}\s+(?P<x>.+?)(?:\s+an)?"),
    ("open", _ANY, WEAK, rf"(?:geh|gehe|navigiere|surf|surfe|spring|springe){_F}\s+(?:auf|zu|zum|zur|in|ins|"
     rf"nach)\s+(?:die\s+seite\s+(?:von\s+)?)?(?P<x>.+)"),
    ("open", _ANY, WEAK, r"(?:go to|navigate to|visit|take me to|browse to|head to|besuche|bring mich (?:zu|zum|zur|"
     r"auf|in)|lade?(?: die)? (?:web)?seite)\s+(?P<x>.+)"),
    ("switch", ("window", "program"), STRONG,
     rf"(?:wechsel|wechsle|wechsele|schalte?|spring|springe){_F}(?:\s+(?:um|mich|rüber))*\s+(?:zu|zum|zur|auf|in|"
     rf"ins|nach)\s+(?P<x>.+)"),
    ("switch", ("window", "program"), STRONG, rf"(?:hol|hole|bring|bringe){_F}\s+(?P<x>.+?)\s+(?:nach vorne?|her|in "
     rf"den vordergrund|to the front|to front)"),
    ("switch", ("window", "program"), STRONG, r"(?:zu|zum|zur|auf)\s+(?P<x>.+?)\s+(?:rüber\s*)?(?:wechseln|"
     r"umschalten|springen)"),
    ("switch", ("window", "program"), STRONG, rf"(?:zeig|zeige|show){_F}\s+(?P<x>.+?)[- ](?:fenster|window)"),
    ("switch", ("window", "program"), STRONG, r"(?:switch|change|jump|take)\s+(?:me\s+)?(?:over\s+)?to\s+(?P<x>.+)"),
    ("switch", ("window", "program"), STRONG, r"(?P<x>.+?)\s+(?:nach vorne|in den vordergrund)(?:\s+(?:holen|"
     r"bringen))?"),
    ("close", ("window", "program"), CLOSING, rf"(?:schließe|schließ|schliesse|schliess|schließen|close|quit|exit|"
     rf"beende|beenden){_F}\s+(?P<x>.+)"),
    ("close", ("window", "program"), CLOSING, rf"(?:kill|shut down|shut){_F}\s+(?P<x>.+?)(?:\s+down)?"),
    ("close", ("window", "program"), CLOSING, rf"(?:mach|mache){_F}\s+(?P<x>.+?)\s+(?:zu|aus)"),
    ("close", ("window", "program"), 0.97, r"(?P<x>\S+(?: \S+)?)\s+(?:zu|aus|close|ausmachen)"),
    ("close", ("window", "program"), CLOSING, r"(?P<x>.+?)\s+(?:schließen|schliessen|zumachen|beenden)"),
    ("minimize", ("window", "program"), STRONG, rf"(?:minimiere|minimier|minimize|verstecke|versteck|"
     rf"hide){_F}\s+(?P<x>.+)"),
    ("minimize", ("window", "program"), STRONG, r"(?P<x>.+?)\s+minimieren"),
    ("maximize", ("window", "program"), STRONG, rf"(?:maximiere|maximier|maximize){_F}\s+(?P<x>.+)"),
    ("maximize", ("window", "program"), STRONG, r"(?P<x>.+?)\s+maximieren"),
    ("maximize", ("window", "program"), STRONG, rf"(?:mach|mache){_F}\s+(?P<x>.+?)\s+(?:groß|gross|größer)"))]
# Only where nothing but commands is expected (match(…, bare=True)): "Rechner bitte", "Word auf", "ich brauche Chrome".
_BARE = [re.compile(p, re.I) for p in (r"(?P<x>.+?)\s+(?:auf|an|offen)",
                                       r"(?:ich brauche?|ich will(?: in| auf| zu| zum| ins)?(?: die| den| das)?|gib|"
                                       r"i need|i want)\s+(?P<x>.+)", r"(?P<x>.+)")]
# "Mach den Rechner aus", "den PC neu starten" is about the computer, not about the calculator.
_MACHINE = re.compile(r"\b(?:neu ?start\w*|restart|reboot|herunter\w*|runter ?fahr\w*|hochfahren)\b|\bshut ?down(?: "
                      r"(?:the |my |this )?(?:computer|pc|windows|laptop|machine|system))?$|"
                      r"\b(?:mach|mache|schalte?)\b.*\b(?:rechner|computer|pc|laptop)\b.*\b(?:aus|zu|ab)$|"
                      r"^(?:(?:den |der |mein\w* )?(?:rechner|computer|pc|laptop) (?:aus|ausmachen)|"
                      r"(?:rechner|computer|pc|laptop) zu)$", re.I)
# After "it" the window in front is meant: "öffne den Editor und maximiere ihn".
_IT = {"es", "ihn", "sie", "das", "it", "this", "that", "das hier", "alles", "everything", "all", "beides", "dich",
       "mich",
       "sich", "uns", "euch", "etwas", "was", "something", "nichts", "nothing", "neu", "neues"}
_AND = re.compile(r"\s*(?:,\s*(?:und\s+|and\s+)?(?:dann|danach|then)?|"
                  r"\bund\s+(?:dann|danach|anschließend|auch|dazu|außerdem|zusätzlich)(?:\s+noch)?|"
                  r"\bund\s+noch|\band\s+(?:then|also)|"
                  r"\bund|\band|\bdann|\bthen|\bsowie|\bals auch|\bas well as)\s+", re.I)
_SENTENCE = re.compile(r"\b(?:weil|dass|damit|wenn|ob|aber|sondern|obwohl|because|so that|if|which|although|but|der "
                       r"dann|nachdem|bevor|"
                       r"while|wie man|how to|ich|wir|er|du|i|we|he|she|they|nicht|kein|keine|keinen|not|don't|"
                       r"never|nie)\b", re.I)


# "Öffnewetteronline.de", "Startesteam", "den Ordnerbilder", "die Webseitechefkoch.de"
_GLUED = re.compile(r"(?i)^(öffne|starte|schließe|drücke?)(?!(?:n|t|st|r|nd|nde|te|ten)\b)(?=\w{3})|\b(ordner|datei|"
                    r"dokument|webseite|programm|tabelle)(?!nkalk|n\b)(?=\w{4})")
_VERBS = [(re.compile(p, re.I), v) for p, v in ((r"^(?:öffnen? wir|öffnes|öffnet|öffnest|öffner|offne)\b", "öffne"),
                                                (r"^(?:startet|startest|start es)\b", "starte"),
                                                (r"^(?:macht|maach|machst(?: du)?)\b", "mach"),
                                                (r"^(?:schließt|schliesst)\b", "schließe"),
                                                (r"^(?:wechle|wechselt|wechsele)\b", "wechsle"),
                                                (r"^(?:schiebt|verschiebt)\b", "schieb"),
                                                (r"^(?:beendet|beendes|beendest)\b", "beende"),
                                                (r"^(?:druck|drucke|drückt|drücks|rück)\b", "drück"),
                                                (r"^be(?=such (?:auf|bei|im) )", ""))]
_AROUND = re.compile(r"(?i)^(?:(?:mal|doch|bitte|eben|kurz|schnell|jetzt|gleich|einmal|vielleicht|mir|uns|ihr|hey|"
                     r"ey|jo)\s+)+|(?:\s+(?:mal|doch|bitte|eben|kurz|schnell|jetzt|gleich|einmal|wieder|mir|uns|"
                     r"please|now|for me))+$")


def _with_name(text, bare=False):
    """Commands with the name of something in them: open, switch, close …"""
    words = len(text.split())
    if words > MAX_WORDS or _MACHINE.search(text):
        return None
    for name, kinds, floor, pattern in _OPEN:
        m = pattern.fullmatch(text)
        if not m:
            continue
        x = _AROUND.sub("", _AROUND.sub("", m["x"].strip(" ,.:\"„“”'")))
        said = " ".join(w for w in fold(x).split() if w not in _FILL)
        if not said or fold(x) in _IT or said in _IT:
            continue
        if name == "open":
            found = _to_open(x, kinds, floor)
        elif name == "close" and said == "internet":        # the line, not the browser with all its tabs
            continue
        else:
            found = _open_window(x, floor)
        if found:
            return Command(name, {"words": x}, tuple(found))
    split = _GLUED.sub(lambda m: m[0] + " ", text)
    if split != text:
        found = _with_name(split)
        if found:
            return found
    for pattern in _BARE if bare and words <= 5 else ():
        m = pattern.fullmatch(text)
        found = _to_open(_AROUND.sub("", m["x"]), ("program", "site", "settings", "folder", "web"), WEAK) if m else []
        if len(found) == 1:
            return Command("open", {"words": m["x"]}, tuple(found))
    return None


def _to_open(x, kinds, floor):
    """What "öffne X" opens: matches when X is known here, else []."""
    if re.search(r"(?i)\b(?:\w*ordner|datei|dokument|programm|app|webseite|seite|\w*einstellung(?:en)?|folder|file|"
                 r"document|website|settings?)\b", x):
        floor = STRONG                          # who says what kind of thing it is means a thing
    if len(x.split()) > (9 if not _SENTENCE.search(x) else 5):          # no name is that long
        return []
    matches = pc_open.find(x, kinds)
    best = pc_open.clear(matches)
    if best:
        # A long sentence of which some words sound like a name is a sentence.
        if best.score < floor or _SENTENCE.search(x) and best.score < 0.97:
            return []
        return [best]
    near = [m for m in matches if m.score >= max(floor, 0.86)]
    return near if len(near) > 1 and not _SENTENCE.search(x) else []


def _open_window(x, floor):
    """The open windows X names, or the program that is known but not open."""
    x = re.sub(r"(?i)[- ]?(?:fenster|window)$|^(?:das |the )?(?:fenster|window)(?: von| mit| of| with)? ", "",
               x).strip() or x
    matches = pc_open.find(x, ("program", "window"))
    if not matches or matches[0].score < floor or _SENTENCE.search(x):
        return []
    best = matches[0]
    w = best.target.window
    if not w:
        return [best] if best.score >= WEAK else []
    # All windows of that program: which of them is meant is for run() to tell.
    same = [m for m in matches if m.target.window and m.score >= best.score - 0.1
            and (m.target.window.exe, m.target.window.app_id) == (w.exe, w.app_id)]
    if best.target.kind == "program":
        known = {m.target.window.hwnd for m in same}
        for other in pw.windows():
            if other.hwnd not in known and (other.exe, other.app_id) == (w.exe, w.app_id):
                same.append(replace(best, target=replace(best.target, window=other)))
    return same


# --- typing ------------------------------------------------------------------------------
_TYPE = [re.compile(p, re.I | re.S) for p in (
    r"(?:tipp|tippe|type)(?:\s+(?:bitte|mal|doch|kurz|out))*\s*[:,]?\s+(?P<sure>.+?)(?:\s+ein)?",
    r"(?:gib|gebe)(?:\s+(?:bitte|mal|doch))*\s*[:,]?\s+(?P<x>.+?)\s+ein",
    r"(?:schreib|schreibe|write)(?:\s+(?:bitte|mal|doch|hier|hin|down))*\s*:\s*(?P<sure>.+)",
    r"(?:schreib|schreibe|write)(?:\s+(?:bitte|mal|doch|hier|hin|down))*\s+(?P<sure>[\"„“”»].+[\"“”«])",
    r"(?:schreib|schreibe|write)(?:\s+(?:bitte|mal|doch|hier))*,?\s+(?P<x>.+?)(?:\s+(?:hin|hinein|rein))?")]
# A job for the model, not the text itself: "schreib eine Mail", "write me a poem".
_JOB = re.compile(r"^(?:ein|eine|einen|einem|einer|mir|mich|dir|dich|ihm|ihn|ihr|ihnen|uns|euch|sich|dem|der|den|"
                  r"das|die|des|an|in|ins|im|auf|zu|zum|zur|über|"
                  r"was|wie|wer|wo|warum|dass|ob|es|etwas|alles|mein|meine|meinen|meinem|meiner|unser|unsere|kein|"
                  r"keine|nicht|noch|weiter|um|ab|auf|mit|"
                  r"a|an|the|me|him|her|them|us|to|about|some|my|our|your|this|that|it|down|up|back|code|text|and|"
                  r"und|for|for me)\b|"
                  r"\b(?:dass|e-?mail|mail|nachricht|brief|gedicht|zusammenfassung|antwort|programm|aufsatz|bericht|"
                  r"artikel|bewerbung|geschichte|einladung|notiz|"
                  r"kommentar|message|letter|poem|essay|summary|reply|story|script|report|whatsapp|sms|formular|"
                  r"feld|passwort|kennwort|password|pin)\b|"
                  r"\b(?:und|and)\s+(?:dann\s+|then\s+)?(?:drück\w*|press|hit|schick\w*|send\w*|speicher\w*|save|"
                  r"klick\w*|click|öffne|open|mach\w*)\b", re.I)


# "Schreib Peter ich komme später" is a message to Peter, "schreib Peter an", "schreib das auf" are jobs, and
# "schreib kürzer" is about how: none of it is the text. (Nouns have a capital, "kürzer" has none.)
_TO_SOMEBODY = re.compile(r"(?!(?i:hallo|hi|hey|ja|nein|danke|ok|okay|yes|no|thanks|hello)\b)\w+,? (?:ich|wir|er|sie|es|"
                          r"i|we|he|she|they|that|i'm|i'll|we're|we'll)\b", re.I)
_FOR_SOMEBODY = re.compile(r"[A-ZÄÖÜ][\w'’.-]*(?: [A-ZÄÖÜ][\w'’.-]*){0,3}: \S")       # "schreib Petra Klein: bis Samstag"
_ABOUT_WRITING = re.compile(r"(?:gar )?nichts|nothing|zurück|[a-zäöüß]{3,}er|gro(?:ß|ss)|klein|schnell|faster|"
                            r".+ (?:an|auf|ab|um|mit|vor|zurück)")

# "Schreib Brot auf die Einkaufsliste", "gib Hamburg in die Suche ein": the end says where it goes, and that is
# to be found first. (A sentence of the person's own, "ich freue mich auf die Ferien", is the text, and so is "Treffpunkt
# vor dem Kino": that says where something is.)
_PUT_THERE = re.compile(r"(?!(?i:ich|wir|du|er|sie|es|ihr|hallo|hi|hey|liebe\w*|danke|ja|nein|bin|i|we|you|he|she|they|it|hello|dear|thanks|yes|no)\b)\S.*?\s"
                        r"(?i:(?:auf|in|unter|neben|hinter|vor|über|on|onto|in|into|under|below|next to) (?:die|den|das|meine?n?|unsere?n?|the|my|our)|ins|zum|zur|to (?:the|my|our)) "
                        r"(?:[\w'’.-]+ ){0,2}[\w'’.-]+")


def _to_type(text):
    for pattern in _TYPE:
        m = pattern.fullmatch(text)
        if not m:
            continue
        groups = m.groupdict()
        words = (groups.get("sure") or groups.get("x") or "").strip()
        sure = bool(groups.get("sure"))
        if re.match(r"(?i)type (?:out (?:every|all|each|the|a)\b|one|two|three|[ab12]|of) \S",
                    text):      # "type two diabetes"
            return None
        if not words or _JOB.search(words) and not re.match(r"[\"„“”»]", words) and not (sure and ":" in text[:14]):
            return None
        if not sure and (len(words.split()) > 12 or _TO_SOMEBODY.match(words) or _FOR_SOMEBODY.match(words) or _ABOUT_WRITING.fullmatch(words)):
            return None
        if fold(_AROUND.sub("", words)) in _KEY_ALONE:                     # "gib Enter ein"
            return Command("press", {"keys": spoken_keys(_AROUND.sub("", words))})
        if not re.match(r"[\"„“”»«]", words) and ":" not in text[:14] and _PUT_THERE.fullmatch(words):
            return None
        # A mark that opens and never closes: _clean() took the other one off.
        return Command("type", {"text": words.strip("\"„“”»«") if sure else words.lstrip("\"„“”»«")})
    return None


# --- keys ----------------------------------------------------------------------------------
_PRESS = re.compile(r"(?:drück|drücke|press|hit|push|tippe?)(?:\s+(?:mal|bitte|doch|"
                    r"einmal))*(?:\s+auf)?(?:\s+(?:die|den|das|the))?(?:\s+(?:taste|tasten|tastenkombination|"
                    r"key))?\s+(?P<x>.+?)"
                    r"(?:[- ]?taste|\s+key)?|(?P<y>.+?)(?:[- ]?taste)?\s+drücken", re.I)
_KEY_PHRASES = {"bild auf": "pageup", "bild ab": "pagedown", "bild hoch": "pageup", "bild runter": "pagedown",
                "page up": "pageup",
                "page down": "pagedown", "pfeil nach oben": "up", "pfeil nach unten": "down",
                "pfeil nach links": "left",
                "pfeil nach rechts": "right", "pfeil oben": "up", "pfeil unten": "down", "pfeil links": "left",
                "pfeil rechts": "right",
                "pfeil hoch": "up", "pfeil runter": "down", "pfeiltaste oben": "up", "pfeiltaste unten": "down",
                "pfeiltaste links": "left", "pfeiltaste rechts": "right", "arrow up": "up", "arrow down": "down",
                "arrow left": "left",
                "arrow right": "right", "up arrow": "up", "down arrow": "down", "left arrow": "left",
                "right arrow": "right",
                "windows taste": "win", "windows": "win", "space bar": "space", "leer taste": "space",
                "pos 1": "home", "pos eins": "home",
                "alt gr": "alt+ctrl", "back space": "backspace", "caps lock": "capslock", "steuerung": "ctrl",
                "enter taste": "enter",
                "eingabe taste": "enter", "tab taste": "tab", "umschalt taste": "shift", "escape taste": "esc",
                "rueck taste": "backspace",
                "control": "ctrl", "strg": "ctrl", "druck": "printscreen", "print screen": "printscreen",
                "escape": "esc",
                "enter": "enter", "eingabe": "enter", "return": "enter", "delete": "delete", "entfernen": "delete",
                "entf": "delete",
                "loeschen": "delete", "umschalt": "shift", "tabulator": "tab", "rueck": "backspace", "shift": "shift"}
_KEY_ALONE = {"enter", "escape", "return", "esc", "leertaste", "enter taste", "escape taste", "eingabetaste"}


# Keys whose names stand on buttons as well: "drück auf Löschen", "press back" mean the button
# on the screen, and the key would delete what is marked. First: always, unless "Taste" or "key"
# was said; second: after "auf" ("drück Entf", "press delete" is the key).
_BUTTONS = {"loeschen", "back", "print"}
_BUTTONS_ON = {"entfernen", "delete", "einfuegen", "insert", "druck", "ende", "end", "pause", "menue", "plus", "minus",
               "hoch", "runter", "oben", "unten"}


def spoken_keys(words) -> str:
    """The shortcut somebody said: "Steuerung Umschalt T" -> "ctrl+shift+t",
    "" when it is none."""
    text = re.sub(r"[^a-z0-9+,.\- ]", " ", " ".join((words or "").lower().replace("ü", "ue").replace("ö",
        "oe").replace("ä", "ae").split()))
    text = re.sub(r"\b(?:und|plus|and|mit|with)\b|(?<=\S)\+(?=\S)|\s\+\s", " ", text)
    tokens, names = text.replace("-", " ").split(), []
    if not tokens or len(tokens) > 7:
        return ""
    i = 0
    while i < len(tokens):
        for size in (3, 2, 1):
            phrase = " ".join(tokens[i:i + size])
            if len(tokens[i:i + size]) < size:
                continue
            key = _KEY_PHRASES.get(phrase)
            if not key and size == 2 and tokens[i] == "f" and number(tokens[i + 1]):
                key = f"f{number(tokens[i + 1])}"
            if not key and size == 1:
                one = phrase.removesuffix("taste") if len(phrase) > 7 else phrase
                one = pw.KEY_WORDS.get(phrase) or pw.KEY_WORDS.get(one) or _KEY_PHRASES.get(one) or one
                key = one if one in pw.VK else ""
            if key:
                names += key.split("+")
                i += size
                break
        else:
            return ""
    try:
        return "+".join(pw.chord("+".join(dict.fromkeys(names))))
    except ValueError:
        return ""


def _to_press(text):
    if fold(text) in _KEY_ALONE:
        return Command("press", {"keys": spoken_keys(text)})
    m = _PRESS.fullmatch(text)
    if m and not re.search(r"(?i)taste\b|\bkey\b", text):
        name = fold(m["x"] or m["y"])
        if name in _BUTTONS or name in _BUTTONS_ON and re.search(r"(?i)\bauf\b", text):
            return None
    keys = spoken_keys(m["x"] or m["y"]) if m else ""
    if not keys and re.match(r"(?i)(?:strg|steuerung|control|ctrl|alt)\b", text) and len(text.split()) <= 4:
        keys = spoken_keys(text)
        keys = keys if "+" in keys else ""
    return Command("press", {"keys": keys}) if keys else None


# --- searching in the page -------------------------------------------------------------------
_FIND_HERE = re.compile(r"(?:such|suche|find|finde|search)(?:\s+(?:mal|bitte|doch))*\s+(?:(?:auf|in)\s+(?:der|"
                        r"dieser|this|the)\s+(?:seite|webseite|page)|(?:hier|here)(?:\s+(?:mal|bitte|doch))*|"
                        r"(?:on|in)\s+(?:this|the)\s+page)\s+"
                        r"(?:nach\s+|for\s+)?(?:(?:dem|das) wort\s+|(?:dem|den) begriff\s+|the word\s+)?(?P<x>.+)|"
                        r"(?:search|scan)\s+(?:this|the)\s+page\s+for\s+(?:the word\s+)?(?P<w>.+)|"
                        r"(?:search|find|look)\s+(?:for\s+)?(?:the word\s+)?(?P<y>.+?)\s+(?:on|in)\s+(?:this|the)\s+page|(?:such|"
                        r"suche)\s+(?:nach\s+)?(?P<z>.+?)\s+auf\s+(?:der|dieser)\s+seite", re.I)

_ASKS = re.compile(r"(?:,|\bund|\band)\s+(?:wer|was|wie|wo|wann|warum|wieso|welche[rsnm]?|wieviele?|who|what|how|where|"
                   r"when|why|which)\s+\S", re.I)


# ================================================================================ matching
def match(text, ctx=None, bare=False) -> Command | None:
    """The command somebody said, None when it is anything else. bare: also
    the mere name of something to open ("Rechner bitte"); only for a place
    where nothing but commands is spoken. (ctx is not needed to understand;
    it may be given all the same, as run() takes it.)"""
    words = _clean(text)
    for pattern, verb in _VERBS:
        words = pattern.sub(verb, words)
    words = re.sub(r"(?i)\b(webseite)(?=\w+\.\w)", r"\1 ", words)
    if not words or len(words) > 400:
        return None
    one = _one(words)
    if one and one.name == "open" and _AND.search(words):
        # "Romeo und Julia" is a file here; "Bilder und Dokumente" only sounds like one and is two folders.
        best = pc_open.clear(one.matches)
        if not best or best.score < 0.97:
            one = _chain(words) or one
    return one or _chain(words) or (_with_name(words, True) if bare else None)


def _numbers(m):
    """The number in a match, whatever group it is in."""
    return next((number(g) for g in m.groups() if g and number(g) is not None), None)


def _one(words):
    plain = _plain(words)
    if plain and len(plain.split()) <= 9:
        found = _by_rule(plain)
        if found:
            return found
        m = _LEVEL.fullmatch(plain)
        if m and (_numbers(m) or 0) <= 100 and _numbers(m) is not None:
            return Command("volume", {"level": _numbers(m)})
        m = _STEPS.fullmatch(plain)
        if m and _numbers(m):
            up = (m["way"] or m["way2"]) in ("lauter", "louder", "hoeher", "erhoehe", "increase", "raise")
            return Command("volume", {"step": min(100, _numbers(m)) * (1 if up else -1)})
        m = _TAB_NUMBER.fullmatch(plain)
        if m and 0 < (_NTH.get(m["nth"]) or _numbers(m) or 0) < 10:
            return Command("tab_number", {"number": _NTH.get(m["nth"]) or _numbers(m)})
        m = _PAGES.fullmatch(plain)
        if m and 0 < _numbers(m) <= 20:
            up = (m["way"] or m["way2"]).split()[-1] in ("oben", "hoch", "rauf", "up")
            return Command("scroll", {"to": "up" if up else "down", "pages": _numbers(m)})
        found = _to_pair(plain) or _to_place(plain)
        if found:
            return found
    typed = _to_type(words)
    if typed:
        return typed
    pressed = _to_press(words)
    if pressed:
        return pressed
    m = _FIND_HERE.fullmatch(words)
    if m and (pc_open.NEXT_TASK.search(words) or _ASKS.search(words)):
        return None
    if m and len(words.split()) <= MAX_WORDS:
        return Command("find_here", {"text": (m["x"] or m["w"] or m["y"] or m["z"]).strip("\"„“”' ")})
    target = pc_open.search(words) if len(words.split()) <= 20 and not pc_open.NEXT_TASK.search(words) else None
    if target:
        return Command("open", {"words": words}, (pc_open.Match(0.99, target),))
    return _with_name(words)


def _to_place(plain):
    """"schieb das Fenster nach links", "Chrome auf den anderen Bildschirm"."""
    m = _SCREEN.fullmatch(plain)
    side = "next screen" if m else ""
    if not m:
        m = _SNAP.fullmatch(plain)
        side = _SIDE_WORDS.get((m["side"] or m["side2"]) if m else "", "")
    if not m or not side:
        return None
    what = (m.groupdict().get("what") or "").strip()
    if not what or re.fullmatch(_WINDOW, what):
        # "stell es rechts hin" without a window in it says too little.
        return Command("snap", {"side": side}) if what or re.search(_WINDOW, plain) else None
    found = _open_window(what, WEAK)
    return Command("snap", {"side": side, "words": what}, tuple(found)) if found and found[0].target.window else None


# "Paint und den Editor nebeneinander", in the plain words.
_PAIR = re.compile(r"(?:(?:" + "|".join(f"{_PLACE} {_SHOW} oeffne oeffnen open".split()) + r") )?"
                   r"(?P<a>.+?) (?:und|neben|and) (?P<b>.+?) (?:nebeneinander|side by side)"
                   r"(?: (?:legen|stellen|setzen|anordnen|schieben|hin|an|auf))?")


def _to_pair(plain):
    """Two named programs side by side; one that is not open yet is opened."""
    m = _PAIR.fullmatch(plain)
    found = [_open_window(m[x], WEAK) for x in "ab"] if m else []
    if not found or not all(found) or any(f[0].target.ask for f in found):
        return None
    return Command("side_by_side", {"words": f"{m['a']}, {m['b']}"}, (found[0][0], found[1][0]))


# What may stand in a row without anybody looking in between. Closing only what was named: _chain().
_HARMLESS = {"open", "switch", "scroll", "tab_new", "tab_next", "tab_previous", "tab_number", "back", "forward",
             "reload",
             "zoom", "volume", "mute", "unmute", "pause", "play", "next", "previous", "minimize", "maximize", "restore",
             "snap", "show_desktop", "fullscreen", "side_by_side"}
# A verb at the beginning or at the end that counts for all parts: "Öffne X und Y", "X und Y schließen",
# "mach X und Y auf", "leg X nach links und Y nach rechts".
_VERB_FIRST = re.compile(r"(?i)(?:öffne|starte?|open|launch|run|schließe?|schliesse?|beende|close|quit|minimiere|"
                         r"maximiere|minimize|maximize|mache?|lege?|schiebe?|stelle?|packe?|ziehe?|setze?|put|move|"
                         r"snap|hole?|bringe?|zeige?|show)\b")
_VERB_LAST = re.compile(r"(?i)\s(?:öffnen|aufmachen|starten|schließen|schliessen|zumachen|beenden|minimieren|"
                        r"maximieren)$")
_MAKES = re.compile(r"(?i)(?P<verb>mache?)\s.+\s(?P<way>auf|zu|groß|gross)")
_ALL = re.compile(r"(?i)\b(?:sowohl|both)\s+(?=.*\b(?:als auch|and)\b)")


def _whole_steps(part, first, last):
    """The ways to read one part of "Öffne X und Y": with the verb the others
    have, and as it is."""
    if _VERB_FIRST.match(part) or _VERB_LAST.search(part):
        return [part]
    if first:
        return [f"{first} {part}", f"{first} {part} {last}".strip(), part]
    return [part + last, part] if last else [part]


def _chain(words):
    words = _ALL.sub("", words)
    parts = [p for p in (_clean(p) for p in _AND.split(re.sub(r"(?i) (?:auch|dazu|as well|too)$", "", words)) if p) if p]
    if not 2 <= len(parts) <= 4 or len(words.split()) > 24:
        return None
    first, last = _VERB_FIRST.match(parts[0]), _VERB_LAST.search(parts[-1])
    first, last = first[0] if first else "", last[0] if last and not first else ""
    makes = _MAKES.fullmatch(words)
    if makes and not _MAKES.fullmatch(parts[0]):             # "mach X und Y auf"
        parts[0], last = f"{parts[0]} {makes['way']}", makes["way"]
        parts[-1] = parts[-1][:-len(last)].strip()
    elif _MAKES.fullmatch(parts[0]):                         # "mach X zu und Y auch"
        last = _MAKES.fullmatch(parts[0])["way"]
    steps = []
    for part in parts:
        it = steps and (
            re.fullmatch(r"(?i)(minimiere|maximiere|maximize|minimize)\s+(?:es|ihn|sie|das|it|that)", part) or
            re.fullmatch(r"(?i)mach(?:e)?\s+(?:es|ihn|sie|das)\s+(groß)", part))
        if it:                                              # "öffne den Editor und maximiere ihn"
            step = Command("minimize" if it[1].lower().startswith("minimi") else "maximize")
        else:
            step = next((c for c in map(_one, _whole_steps(part, first, last)) if c), None)
        if step is None or step.name not in _HARMLESS and not (step.name == "close" and step.matches):
            return None
        if step.name == "open" and (not pc_open.clear(step.matches) or step.matches[0].target.ask):
            return None
        steps.append(step)
    once = [s for i, s in enumerate(steps) if s.name != "open" or s.matches[0].target not in
            [t.matches[0].target for t in steps[:i] if t.name == "open"]]           # "Farben und Dunkelmodus": one page
    return Command("chain", steps=tuple(once)) if len(once) > 1 else once[0]


# ================================================================================ running
def _front(ctx):
    w = ctx.front
    if w and pw.is_open(w):
        w = pw.window(w.hwnd) or w
        if pw.is_meant(w):              # the hotkey may have been pressed over the desktop or Brepper's own window
            return w
    return pw.front()


def _nothing_open():
    return Result(False, pw.why_not() or tr("There is no window in front."))


def _not_there(w):
    return Result(False, tr("That does not work in {name}.", name=w.program), window=w)


def _browser(ctx):
    """The browser window the person means: the one in front, else the first
    one behind it."""
    front = _front(ctx)
    if front and a11y_url.is_browser(front.exe):
        return front
    return next((w for w in pw.windows() if a11y_url.is_browser(w.exe) and not w.minimized), None)


def _on_bridge(ctx, w):
    """The bridge, when its browser is the one in window w."""
    bridge = ctx.bridge
    try:
        if bridge and w and a11y_url.is_browser(w.exe) and bridge.connected() and pc_open.runs_in(bridge, w):
            return bridge
    except Exception:  # noqa: BLE001 - a line that breaks just now is no line
        pass
    return None


def _press(w, keys, done, undo=None):
    if not w:
        return _nothing_open()
    if not pw.press(keys, w):
        return Result(False, pw.why_not(w) or tr("{name} took no keys.", name=w.program))
    return Result(True, done, undo=undo, window=w)


def _undo_with(keys, w, done):
    return lambda: _press(w, keys, done)


# --- opening, switching, closing
def _run_open(c, ctx):
    best = pc_open.clear(c.matches)
    if not best:
        if not c.matches:
            return Result(False, tr("I did not find “{words}”.", words=c.args.get("words", "")))
        return Result(False, tr("Several things fit: {names}. Which one?", names=_listed(m.target for m in c.matches)),
                      choices=tuple(Choice(m.target.name, m.target.detail,
                                           lambda m=m: open_match(m, ctx)) for m in c.matches))
    return open_match(best, ctx)


def _listed(targets):
    """The names of a few targets for a sentence; where they are when two have the same name."""
    targets = list(targets)[:4]
    names = [t.name for t in targets]
    return ", ".join(f"{t.name} ({t.detail})" if t.detail and names.count(t.name) > 1 else t.name for t in targets)


def open_match(match_, ctx=None, sure=False) -> Result:
    """Opens one match of pc_open. A risky one gives its question first
    (Result.ask); sure: it was answered with yes."""
    ctx = ctx or Context()
    target = match_.target
    if target.ask and not sure:
        return Result(False, target.ask, ask=target.ask, go=lambda: open_match(match_, ctx, sure=True))
    was = _front(ctx)
    before = {w.hwnd for w in pw.windows()}
    done = pc_open.launch(target, ctx.bridge)
    undo = None
    if done.ok and done.window:
        w = done.window
        if w.hwnd not in before:
            undo = lambda: Result(pw.close(w), tr("Closed again."))
        elif was and was.hwnd != w.hwnd:
            undo = lambda: Result(pw.activate(was), tr("Back at {name}.", name=was.program))
    return Result(done.ok, done.text, undo=undo, window=done.window)


def _run_switch(c, ctx):
    m = c.matches[0]
    if not m.target.window:
        if m.target.kind == "program":                      # known but not running: start it
            return open_match(m, ctx)
        return Result(False, tr("{name} is not open.", name=m.target.name))
    was = _front(ctx)
    options = [x.target.window for x in c.matches if x.target.window]
    # Already in front: the next window of the same program.
    w = next((x for x in options if not was or x.hwnd != was.hwnd), options[0])
    if not pw.activate(w):
        return Result(False, pw.why_not(w) or tr("{name} did not come to the front.", name=w.program), window=w)
    undo = (lambda: Result(pw.activate(was), tr("Back at {name}.",
                                                name=was.program))) if was and was.hwnd != w.hwnd else None
    return Result(True, tr("{name} is in front.", name=w.program), undo=undo, window=w)


def _run_close(c, ctx, sure=False):
    if c.matches:
        open_ones = list({m.target.window.hwnd: m for m in c.matches if m.target.window}.values())
        if not open_ones:
            return Result(False, tr("{name} is not open.", name=c.matches[0].target.name))
        if len(open_ones) > 1 and not sure:
            here = _front(ctx)
            mine = [m for m in open_ones if here and m.target.window.hwnd == here.hwnd]
            if not mine:
                name = open_ones[0].target.window.program
                return Result(False, tr("{name} has {n} windows open: {names}. Which one?", name=name, n=len(open_ones),
                                        names=", ".join(m.target.window.title for m in open_ones[:4])),
                              choices=tuple(Choice(m.target.window.title, name, lambda m=m: _close_match(m))
                                            for m in open_ones))
            open_ones = mine
        return _close_match(open_ones[0], sure)
    w = _front(ctx)
    if not w:
        return _nothing_open()
    return close_window(w, sure)


def _close_match(m, sure=False):
    """Closes what was named. A browser's title is the title of its tab in
    front: who names the page means that tab, not the thirty beside it."""
    w = m.target.window
    if m.target.kind == "window" and m.target.name != w.program and a11y_url.is_browser(w.exe):
        return _press(w, "ctrl+w", tr("Tab closed."), _undo_with("ctrl+shift+t", w, tr("Tab is back.")))
    return close_window(w, sure)


def close_window(w, sure=False) -> Result:
    """Closes one window as its X does. A terminal is asked about first: what
    runs in it ends with it, without a word."""
    if not sure and core.is_terminal(w.exe):
        question = tr("Something may still be running in “{name}”. Close it anyway?", name=w.title or w.program)
        return Result(False, question, ask=question, go=lambda: close_window(w, sure=True), window=w)
    if pw.close(w):
        return Result(True, tr("{name} closed.", name=w.program), window=w)
    if pw.has_dialog(w):
        pw.activate(w)
        return Result(False, tr("{name} asks something before it closes.", name=w.program), window=w)
    return Result(False, pw.why_not(w) or tr("{name} is still open.", name=w.program), window=w)


# --- windows
def _the_window(c, ctx):
    if c.matches:
        w = next((m.target.window for m in c.matches if m.target.window), None)
        return w, "" if w else tr("{name} is not open.", name=c.matches[0].target.name)
    w = _front(ctx)
    return w, "" if w else pw.why_not() or tr("There is no window in front.")


def _run_window(c, ctx):
    w, why = _the_window(c, ctx)
    if not w:
        return Result(False, why)
    was = pw.placement(w)
    back = (lambda: Result(pw.place(w, was) and pw.activate(w), tr("{name} is back.", name=w.program))) if was else None
    if c.name == "minimize":
        ok, text = pw.minimize(w), tr("{name} is out of the way.", name=w.program)
    elif c.name == "maximize":
        ok, text = pw.maximize(w), tr("{name} fills the screen.", name=w.program)
    elif c.name == "restore":
        ok, text = pw.restore(w), tr("{name} has its normal size.", name=w.program)
    else:
        side = c.args["side"]
        ok, text = pw.snap(w, side), tr("{name} moved.", name=w.program)
    if not ok:
        text = pw.why_not(w) or (tr("There is only one screen.") if c.args.get("side") == "next screen"
                                 else tr("That did not work."))
    if ok and c.matches and c.name != "minimize":
        pw.activate(w)
    return Result(ok, text, undo=back if ok else None, window=w)


def _run_side_by_side(c, ctx):
    """The two named, or the two on top."""
    if c.matches:
        pair = []
        for m in c.matches:
            w = m.target.window
            if not w or not pw.is_open(w):
                done = open_match(m, ctx)
                w = done.window
                if not done.ok or not w:
                    return done if not done.ok else Result(False, tr("{name} is not open.", name=m.target.name))
            pair.append(w)
    else:
        first = _front(ctx)
        pair = [first] if first else []
        pair += [w for w in pw.windows() if not w.minimized and (not first or w.hwnd != first.hwnd)]
    if len(pair) < 2 or pair[0].hwnd == pair[1].hwnd:
        return Result(False, pw.why_not() or tr("That needs two open windows."))
    pair = pair[:2]
    was = [(w, pw.placement(w)) for w in pair]

    def back():
        for w, place in was:
            if place:
                pw.place(w, place)
        return Result(pw.activate(pair[0]), tr("The windows are back."))
    for w, side in zip(pair, ("left", "right")):
        if not pw.snap(w, side):
            return Result(False, pw.why_not(w) or tr("That did not work."), undo=back, window=w)
    for w in pair[::-1]:
        pw.activate(w)
    return Result(True, tr("{a} and {b} are side by side.", a=pair[0].program, b=pair[1].program), undo=back,
                  window=pair[0])


def _run_desktop(c, ctx):
    ok = pw.show_desktop()
    return Result(ok, tr("The desktop is free.") if ok else pw.why_not(pw.front(own=True)) or tr("That did not work."),
                  undo=lambda: Result(pw.show_desktop(), tr("The windows are back.")))


# --- tabs and pages
_TAB_KEYS = {"tab_new": "ctrl+t", "tab_close": "ctrl+w", "tab_reopen": "ctrl+shift+t", "tab_next": "ctrl+tab",
             "tab_previous": "ctrl+shift+tab", "reload": "ctrl+r"}


def _run_tab(c, ctx):
    texts = {"tab_new": tr("New tab."), "tab_close": tr("Tab closed."), "tab_reopen": tr("Tab is back."),
             "tab_next": tr("Next tab."), "tab_previous": tr("Previous tab."),
             "tab_number": tr("Tab {n}.", n=c.args.get("number")),
             "reload": tr("Page reloaded.")}
    front = _front(ctx)
    # Explorer, the terminal and the editor of Windows 11 have tabs as well.
    keys = f"ctrl+{c.args['number']}" if c.name == "tab_number" else _TAB_KEYS[c.name]
    if front and c.name != "reload" and not a11y_url.is_browser(front.exe):
        if front.exe == "windowsterminal":
            if c.name == "tab_reopen":
                return _not_there(front)
            if c.name == "tab_close":                       # what runs in it ends with it
                question = tr("Something may still be running in “{name}”. Close it anyway?",
                              name=front.title or front.program)
                return Result(False, question, ask=question, window=front,
                              go=lambda: _press(front, "ctrl+shift+w", texts["tab_close"]))
            keys = {"tab_new": "ctrl+shift+t", "tab_number": f"ctrl+alt+{c.args.get('number')}"}.get(c.name, keys)
        elif front.exe == "notepad" and c.name == "tab_new":
            keys = "ctrl+n"
        if front.exe in ("explorer", "windowsterminal", "notepad"):
            return _press(front, keys, texts[c.name])
    w = _browser(ctx)
    if w and c.name == "tab_close" and front and not a11y_url.is_browser(front.exe):
        # Another program is in front, perhaps with tabs of its own: not a word about whose is meant.
        question = tr("Close the tab “{title}” in the browser?", title=w.title or w.program)
        return Result(False, question, ask=question, window=w, go=lambda: _press(w, keys, texts["tab_close"], _undo_with(
            "ctrl+shift+t", w, texts["tab_reopen"])))
    if not w:
        if c.name == "tab_new":
            found = pc_open.find("browser", ("program",))
            return open_match(found[0], ctx) if found else Result(False, tr("No browser is open."))
        return Result(False, pw.why_not() or tr("No browser is open."))
    if c.name == "reload":
        bridge = _on_bridge(ctx, w)
        if bridge:
            try:
                bridge.call("reload")
                return Result(True, texts["reload"], window=w)
            except Exception as e:  # noqa: BLE001 — then with the keys
                core.log.info("reload over the extension: %s", e)
    undo = {"tab_close": _undo_with("ctrl+shift+t", w, texts["tab_reopen"]),
            "tab_new": _undo_with("ctrl+w", w, texts["tab_close"]),
            "tab_next": _undo_with("ctrl+shift+tab", w, texts["tab_previous"]),
            "tab_previous": _undo_with("ctrl+tab", w, texts["tab_next"])}.get(c.name)
    return _press(w, keys, texts[c.name], undo)


def _run_history(c, ctx):
    w = _front(ctx)
    text = tr("One page back.") if c.name == "back" else tr("One page forward.")
    bridge = _on_bridge(ctx, w)
    if bridge:
        try:
            bridge.call(c.name)
            return Result(True, text, window=w)
        except Exception as e:  # noqa: BLE001
            nowhere = tr("There is no page before this one.") if c.name == "back" \
                else tr("There is no page after this one.")
            if str(e) == nowhere:           # the shortcut would do nothing and look like it had worked
                return Result(False, nowhere, window=w)
            core.log.info("%s over the extension: %s", c.name, e)
    keys = {"back": "alt+left", "forward": "alt+right"}
    return _press(w, keys[c.name], text, _undo_with(keys["forward" if c.name == "back" else "back"], w, tr("Undone.")))


def _run_scroll(c, ctx):
    w = _front(ctx)
    if not w:
        return _nothing_open()
    to, pages = c.args["to"], c.args.get("pages", 1)
    bridge = _on_bridge(ctx, w)
    if bridge:
        try:
            got = bridge.call("scroll", to=to, pages=pages)
            if to in ("down", "bottom") and got.get("below") == 0:
                return Result(True, tr("This is the end of the page."), window=w)
            if to in ("up", "top") and got.get("y") == 0:
                return Result(True, tr("This is the top of the page."), window=w)
            return Result(True, tr("Scrolled."), window=w)
        except Exception as e:  # noqa: BLE001
            core.log.info("scrolling over the extension: %s", e)
    if to in ("top", "bottom"):
        return _press(w, "ctrl+home" if to == "top" else "ctrl+end", tr("At the top.") if to == "top" else tr("At "
            "the end."))
    notches = max(1, round(0.85 * pages * w.h / 110))              # a notch is about 100 pixels in most programs
    ok = pw.scroll(notches if to == "down" else -notches, w)
    back = lambda: Result(pw.scroll(-notches if to == "down" else notches, w), tr("Scrolled back."))
    return Result(ok, tr("Scrolled.") if ok else pw.why_not(w) or tr("That did not work."), undo=back if ok else None,
                  window=w)


def _run_zoom(c, ctx):
    to = c.args["to"]
    w = _front(ctx)
    keys = {"in": "ctrl++", "out": "ctrl+-", "reset": "ctrl+0"}
    texts = {"in": tr("Larger."), "out": tr("Smaller."), "reset": tr("Normal size.")}
    back = {"in": "out", "out": "in"}.get(to)
    return _press(w, keys[to], texts[to], _undo_with(keys[back], w, texts[back]) if back else None)


# --- sound
def _run_volume(c, ctx):
    before = pw.volume()
    if before is None:
        return Result(False, tr("I cannot reach the volume here."))
    now = pw.volume(c.args["level"], absolute=True) if "level" in c.args else pw.volume(c.args["step"])
    if now is None:
        return Result(False, tr("I cannot reach the volume here."))

    def undo():
        pw.volume("mute" if before < 0 else before, absolute=before >= 0)
        return Result(True, tr("Volume as before."))
    return Result(True, tr("Volume {n} percent.", n=max(0, now)), undo=undo)


def _run_mute(c, ctx):
    was = pw.volume()
    if pw.volume("mute" if c.name == "mute" else "unmute") is None:
        return Result(False, tr("I cannot reach the volume here."))
    # Back to how it was, which may be the same: "Ton an" with the sound on changes nothing.
    other = Command("mute" if was is not None and was < 0 else "unmute")
    return Result(True, tr("Sound off.") if c.name == "mute" else tr("Sound on."), undo=lambda: _run_mute(other, ctx))


def _run_media(c, ctx):
    texts = {"play": tr("Playing."), "pause": tr("Paused."), "next": tr("Next one."), "previous": tr("Previous one.")}
    if pw.media(c.name):
        back = {"play": "pause", "pause": "play", "next": "previous", "previous": "next"}[c.name]
        return Result(True, texts[c.name], undo=lambda: _run_media(Command(back), ctx))
    return Result(False, tr("Nothing is playing.") if c.name == "pause" else tr("There is nothing to play."))


# --- keys and text
def _wait(test, seconds):
    end = time.monotonic() + seconds
    while not test():
        if time.monotonic() > end:
            return False
        time.sleep(0.03)
    return True


_KEYS_DE = {"ctrl": "Strg", "shift": "Umschalt", "delete": "Entf", "insert": "Einfg", "enter": "Enter", "esc": "Esc", "space": "Leertaste",
            "backspace": "Rücktaste", "pageup": "Bild auf", "pagedown": "Bild ab", "home": "Pos1", "end": "Ende", "up": "Pfeil hoch",
            "down": "Pfeil runter", "left": "Pfeil links", "right": "Pfeil rechts", "win": "Windows", "printscreen": "Druck"}


def _said_keys(keys) -> str:
    """A shortcut as it stands on the keyboard: "ctrl+s" is Ctrl+S, in German Strg+S."""
    german = language() == "de"
    return " ".join("+".join(german and _KEYS_DE.get(k) or k.capitalize() for k in chord.split("+")) for chord in keys.split())


def _run_press(c, ctx):
    keys = c.args["keys"]
    if keys == "alt+f4":                # with the questions that closing asks, and never into the desktop
        return _run_close(Command("close"), ctx)
    if keys == "win+l":                 # Windows takes this one from a real keyboard only …
        return _run_lock(c, ctx)
    if keys == "ctrl+alt+delete" and pw.IS_WINDOWS:     # … and this one has no other way
        return Result(False, tr("Windows takes {keys} only from the keyboard itself.", keys=_said_keys(keys)))
    if keys.startswith("win"):
        ok = pw.press(keys)
        return Result(ok, tr("{keys} pressed.", keys=_said_keys(keys)) if ok else pw.why_not(pw.front(own=True))
                      or tr("That did not work."))
    return _press(_front(ctx), keys, tr("{keys} pressed.", keys=_said_keys(keys)))


_EDIT_KEYS = {"copy": "ctrl+c", "cut": "ctrl+x", "paste": "ctrl+v", "select_all": "ctrl+a", "undo": "ctrl+z",
              "redo": "ctrl+y",
              "save": "ctrl+s", "fullscreen": "f11"}


def _run_edit(c, ctx):
    texts = {"copy": tr("Copied."), "cut": tr("Cut out."), "paste": tr("Pasted."),
             "select_all": tr("Everything is marked."),
             "undo": tr("Undone."), "redo": tr("Done again."), "save": tr("Saved."), "fullscreen": tr("Full screen.")}
    w = _front(ctx)
    if w and c.name in ("cut", "undo", "redo", "save") and core.is_terminal(w.exe):
        return _not_there(w)                    # there ctrl+z stops the program, ctrl+s freezes it, ctrl+x ends nano
    if w and c.name == "copy" and core.is_terminal(w.exe):
        return _press(w, "ctrl+shift+c", texts["copy"])                 # ctrl+c ends the program in a terminal
    if w and c.name == "paste" and core.is_terminal(w.exe):
        lines = pw.clipboard_lines()
        if lines > 1:                           # each line but the last runs at once
            question = tr("The clipboard holds {n} lines. Pasted here, they run as commands. Paste them?", n=lines)
            return Result(False, question, ask=question, window=w, go=lambda: _press(w, "ctrl+shift+v", texts["paste"]))
        return _press(w, "ctrl+shift+v", texts["paste"])
    if w and c.name in ("copy", "cut"):
        before = pw.clipboard_count()
        done = _press(w, _EDIT_KEYS[c.name], texts[c.name], _undo_with("ctrl+z", w,
            tr("Undone.")) if c.name == "cut" else None)
        if done.ok and before and not _wait(lambda: pw.clipboard_count() != before, 0.6):
            return Result(False, tr("Nothing is marked."), window=w)
        return done
    if w and c.name == "save":
        done = _press(w, "ctrl+s", texts["save"])
        if done.ok and _wait(lambda: pw.has_dialog(w), 0.5):
            return replace(done, text=tr("{name} asks where to save it.", name=w.program))
        return done
    back = {"paste": "ctrl+z", "undo": "ctrl+y", "redo": "ctrl+z", "fullscreen": "f11"}.get(c.name)
    return _press(w, _EDIT_KEYS[c.name], texts[c.name], _undo_with(back, w, tr("Undone.")) if back else None)


def _run_type(c, ctx):
    w = _front(ctx)
    if not w:
        return _nothing_open()
    text = c.args["text"]
    ok = pw.activate(w)
    if ok and pw.password_field():
        return Result(False, tr("Passwords, codes and card numbers you type yourself."), window=w)
    ok = ok and pw.type_text(text, w)
    return Result(ok, tr("Written.") if ok else pw.why_not(w) or tr("The text did not arrive."), window=w,
                  undo=_undo_with("ctrl+z", w, tr("Undone.")) if ok else None)


def _run_find_here(c, ctx):
    w = _front(ctx)
    if w and core.is_terminal(w.exe):
        return _not_there(w)                            # no search field: the words would stand on the command line
    if w and w.exe == "outlook":
        return _not_there(w)                            # there ctrl+f forwards the message
    with pw.HANDS:
        done = _press(w, "ctrl+f", tr("Searching for “{words}” here.", words=c.args["text"]))
        if done.ok:
            time.sleep(0.25)                            # the search field needs a moment to open
            # Without Enter: browsers search while the words come in (Enter would go on to the second place), and
            # where ctrl+f opened no search field the words may stand in a chat, which Enter sends.
            if not pw.type_text(c.args["text"], w):
                return Result(False, pw.why_not(w) or tr("The text did not arrive."), window=w)
    return done


# --- the computer
def _screenshots():
    """The names in the folder Screenshots; None where there is no way to know."""
    if not pc_open.IS_WINDOWS:
        return None
    try:
        return set(os.listdir(pc_open.known_folder("{B7BEDE81-DF94-4682-A7D8-57A52620B86F}")))
    except OSError:                                         # Windows makes the folder with the first one
        return set()


def _run_screenshot(c, ctx):
    what = c.args.get("what", "")
    keys = {"window": "alt+printscreen", "area": "win+shift+s"}.get(what, "win+printscreen")
    if what == "window":
        return _press(_front(ctx), keys, tr("The window is on the clipboard."))
    before = _screenshots()
    if not pw.press(keys):
        return Result(False, pw.why_not(pw.front(own=True)) or tr("That did not work."))
    if what == "area":
        return Result(True, tr("Mark the part you want."))
    if before is not None and not _wait(lambda: _screenshots() - before, 2.5):
        return Result(False, tr("No screenshot arrived in the folder Screenshots."))
    return Result(True, tr("Screenshot saved under Pictures, Screenshots."))


def _run_simple_keys(c, ctx):
    keys, text = {"switch_last": ("alt+tab", tr("Window switched.")), "task_view": ("win+tab",
        tr("These are all windows.")),
                  "start_menu": ("win", tr("Start menu."))}[c.name]
    ok = pw.press(keys)
    return Result(ok, text if ok else pw.why_not(pw.front(own=True)) or tr("That did not work."),
                  undo=(lambda: Result(pw.press("alt+tab"), tr("Undone."))) if c.name == "switch_last" else None)


def _run_lock(c, ctx):
    ok = pw.lock_screen()
    return Result(ok, tr("The computer is locked.") if ok else tr("That did not work."))


def _run_list(c, ctx):
    names = {}
    for w in pw.windows():
        names[w.program or w.title] = names.get(w.program or w.title, 0) + 1
    if not names:
        return Result(True, pw.why_not() or tr("No window is open."), tells=True)
    listed = [n if k == 1 else tr("{n} times {name}", n=k, name=n) for n, k in names.items()]
    return Result(True, tr("Open: {names}.", names=", ".join(listed)), tells=True)


_DAYS = {"de": "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag".split(),
         "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()}
_MONTHS = {"de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split(),
           "en": "January February March April May June July August September October November December".split()}


def _run_clock(c, ctx, now=None):
    now = now or datetime.datetime.now()
    lang = "de" if language() == "de" else "en"
    if c.name == "time":
        return Result(True, tr("It is {time}.", time=now.strftime("%H:%M")), tells=True)
    day, month = _DAYS[lang][now.weekday()], _MONTHS[lang][now.month - 1]
    return Result(True, f"Heute ist {day}, der {now.day}. {month} {now.year}." if lang == "de"
                  else f"Today is {day}, {month} {now.day}, {now.year}.", tells=True)


def _run_battery(c, ctx):
    got = pw.battery()
    if not got:
        return Result(True, tr("This computer has no battery."), tells=True)
    return Result(True, tr("The battery is at {n} percent and charging.", n=got[0]) if got[1]
                  else tr("The battery is at {n} percent.", n=got[0]), tells=True)


def _run_chain(c, ctx):
    """One after the other; stops at the first that fails. One that asks goes
    on with the rest once the person has answered."""
    texts, window = [], ctx.front
    for i, step in enumerate(c.steps):
        done = run(step, replace(ctx, front=window))
        rest = Command("chain", steps=c.steps[i + 1:])

        def then(go, rest=rest, window=window):
            said = go()
            if not said.ok or not rest.steps:
                return said
            more = _run_chain(rest, replace(ctx, front=said.window or window))
            return replace(more, text=f"{said.text} {more.text}")
        texts.append(done.text)
        if not done.ok:
            return replace(done, text=" ".join(texts), go=done.go and (lambda go=done.go: then(go)),
                           choices=tuple(replace(ch, go=lambda go=ch.go: then(go)) for ch in done.choices))
        window = done.window or window
    return Result(True, " ".join(texts), window=window)


_RUN = {"open": _run_open, "switch": _run_switch, "close": _run_close, "minimize": _run_window, "maximize": _run_window,
        "restore": _run_window, "snap": _run_window, "side_by_side": _run_side_by_side,
        "show_desktop": _run_desktop, "tab_new": _run_tab, "tab_close": _run_tab,
        "tab_reopen": _run_tab, "tab_next": _run_tab, "tab_previous": _run_tab, "tab_number": _run_tab,
        "reload": _run_tab,
        "back": _run_history, "forward": _run_history, "scroll": _run_scroll, "zoom": _run_zoom, "volume": _run_volume,
        "mute": _run_mute, "unmute": _run_mute, "play": _run_media, "pause": _run_media, "next": _run_media,
        "previous": _run_media, "press": _run_press, "copy": _run_edit, "cut": _run_edit, "paste": _run_edit,
        "select_all": _run_edit, "undo": _run_edit, "redo": _run_edit, "save": _run_edit, "fullscreen": _run_edit,
        "type": _run_type, "find_here": _run_find_here, "screenshot": _run_screenshot, "switch_last": _run_simple_keys,
        "task_view": _run_simple_keys, "start_menu": _run_simple_keys, "lock": _run_lock, "list": _run_list,
        "time": _run_clock,
        "date": _run_clock, "battery": _run_battery, "chain": _run_chain}


def _held_back(c, ctx) -> Result | None:
    """The guard's word on keys and text for a window: a refusal, a question
    to answer first, or None when they may go. "Press Enter" sends in a chat
    and "press Delete" deletes in a folder, however short the command is."""
    keys = c.args.get("keys", "") if c.name == "press" else "ctrl+f" if c.name == "find_here" else _EDIT_KEYS.get(c.name, "")
    if ctx.check is None or not keys and c.name != "type" or keys == "alt+f4" or keys.startswith("win"):
        return None                         # closing asks by itself, and the Windows key goes to no window
    w = _front(ctx)
    if not w:
        return None
    verdict = ctx.check(w, "press" if keys else "type", keys or c.args["text"])
    if verdict.level == "never":
        return Result(False, verdict.why, window=w)
    if verdict.level == "ask":
        question = f"{_said_keys(keys)}: {verdict.title}" if keys else verdict.title
        return Result(False, question, ask=question, window=w, go=lambda: _RUN[c.name](c, ctx))
    return None


def run(command, ctx=None) -> Result:
    """Does it. Never raises: what went wrong is a sentence in the Result."""
    ctx = ctx or Context()
    try:
        return _held_back(command, ctx) or _RUN[command.name](command, ctx)
    except Exception as e:  # noqa: BLE001
        core.log.exception("command %s failed", command.name)
        return Result(False, tr("That did not work: {err}", err=e))
