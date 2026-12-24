"""Words the speech recognition got wrong, put right with what is really there:
"Zeig mir die Grafen" is said in front of a page with "Graphen", "Öffne den
Kubanetis-Ordner" on a computer that knows Kubernetes.

    names = Names(screen=[…], title="…", programs=[…], files=[…], own=[…])
    repair("Zeig mir die Grafen.", names)    Repaired(text, changed, doubts)

    saw(hwnd, names, title, …)               the window in front, read while they speak
    put_right(cfg, said, front) -> str       the words to work with and to show
    doubts_of(said) -> str                   one line for the model, "" when nothing is open

A wrong correction is worse than none, so a word is changed only when all of
this holds; everything else stays as it was heard:

- It does not belong there: no word at all, or a rare one. An everyday word
  is never changed for itself, only inside a name of several words whose other
  words were heard right ("Björn Ostkam", "Hollow Night").
- One name fits, by its letters or by its sound, and fits clearly better than
  every other one. The rarer the mistake (a word that does exist), the closer
  it has to sound: "Grafen" and "Graphen" are the same to the ear.
- The name is no other form of the word ("Einstellung", "Einstellungen").

What is near but not sure is not changed, it is told to the model that works
on the task, which sees the sentence and the screen (doubts_of).

What counts as a word: words/de.txt and words/en.txt (counted in the CC0
sentences of Common Voice), and on Windows its own spell checker, which knows
compounds and endings and answers on this computer. Nothing here asks a model
or the network. It takes a few milliseconds.

The names of the window in front are kept in memory for that one take, and
nothing of a window Brepper keeps out of (pc_agent._wake_window reads them).
"""
import functools
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import core
import pc_open
from pc_open import alike

UNKNOWN, RARE, COMMON = 1, 2, 3
NEEDS = {UNKNOWN: 0.76, RARE: 0.95}     # how alike the name has to be, by what was heard
NEAR = 0.70                             # from here on it is worth a line to the model
AHEAD = 0.05                            # the next best has to be this much worse
IN_A_NAME = 0.74                        # a wrong word between words of the name that were heard right
LONGEST = 4                             # words of a name that are looked at together
TO_SOMEBODY = 0.90                      # where something goes to a person: the wrong one is worse than a question
FRESH_S = 120.0                         # so long the names of a window are taken for what is on the screen
MOST_NAMES = 900



def fold(word) -> str:
    """One word in small letters without signs: "geht's" and "gehts" are one."""
    return pc_open.fold(word).replace(" ", "")


_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_PLAIN = re.compile(r"[a-zäöüß'’]+", re.I)


# ================================================================ which words there are

def _folder() -> Path:
    return Path(getattr(sys, "_MEIPASS", "") or Path(__file__).resolve().parent) / "words"


@functools.lru_cache(4)
def _listed(lang) -> dict:
    """{word: COMMON or RARE} of a language."""
    out, kind = {}, RARE
    try:
        for line in (_folder() / f"{lang}.txt").read_text(encoding="utf-8").splitlines():
            if line.endswith(":"):
                kind = COMMON if line == "common:" else RARE
            else:
                out.update(dict.fromkeys(line.split(), kind))
    except OSError:
        core.log.warning("misheard: no list of words for %s", lang)
    return out


# Said to a computer all day, and hardly ever in a sentence of a book.
_TO_A_COMPUTER = frozenset("""
    app apps browser button chat chats cloud computer cursor datei dateien desktop display download downloads drucker editor email emails mail mails fenster foto fotos
    google home hotkey icon icons internet kalender klick klicke laptop link links login logo menü menu monitor news ok okay online ordner passwort pc pdf programm programme
    rechner reload scroll scrolle scrollen screenshot screenshots server shop software spam status tab tabs taste tastatur text tool tools update updates upload usb video videos
    website web webseite wlan youtube zoom zoome zoomen kopiere kopier markiere markier speicher speichere lösche lösch öffne öffnen schließe schließ minimiere maximiere
    vergrößere verkleinere formatiere formatier druck drucke tippe tipp unten oben links rechts spalte zeile tabelle seite seiten liste zeig zeige such suche guck gucken schau
    checken check checke checkst updaten downloaden uploaden posten poste liken googeln googel googlen skippen resetten switchen editieren chatten mailen streamen batchen starte spul spule pausier pausiere aktivier aktiviere deaktivier entfern entferne
    startet mega krass nee nö ähm äh hm mhm hey hi halt nochmal bisschen bissl danke dankeschön bitteschön ruckelt hakt hängt klickst scrollst gepostet gecheckt gegoogelt
    opacity saturation brightness contrast playback export import settings folder folders file files click tap swipe toggle dropdown checkbox sidebar toolbar popup unmute mute
    fullscreen minimize maximize minimise maximise bookmark bookmarks refresh paste undo redo wanna gonna gotta kinda nah yeah yep nope thingy uh um hmm""".split())


class _Speller:
    """Windows' own spell checker (Windows 8 and later) for the languages it has. Nothing leaves the computer. It belongs to
    the thread that made it."""
    FACTORY, IFACTORY = "{7AB36653-1796-484B-BDFA-E74F1DB7C1DC}", "{8E018A9D-2415-4677-BF08-794EA61F94BB}"
    TAGS = {"de": "de-DE", "en": "en-US"}

    def __init__(self):
        import ctypes

        import win_uia
        self._c, self._made = ctypes, {}
        ole = ctypes.windll.ole32
        ole.CoInitializeEx(None, 0)
        p = ctypes.c_void_p()
        hr = ole.CoCreateInstance(ctypes.byref(win_uia._guid(self.FACTORY)), None, 1, ctypes.byref(win_uia._guid(self.IFACTORY)), ctypes.byref(p))
        if hr != 0 or not p.value:
            raise OSError(f"spell checker {hr & 0xFFFFFFFF:#x}")
        self._factory = p

    def _call(self, ptr, index, *args) -> int:
        c = self._c
        table = c.cast(ptr, c.POINTER(c.POINTER(c.c_void_p)))[0]
        return c.WINFUNCTYPE(c.c_long, c.c_void_p, *(t for t, _ in args))(table[index])(ptr, *(v for _, v in args))

    def _for(self, lang):
        if lang not in self._made:
            c, out, there = self._c, self._c.c_void_p(), self._c.c_int()
            tag = self.TAGS.get(lang, "")
            if tag and self._call(self._factory, 4, (c.c_wchar_p, tag), (c.c_void_p, c.byref(there))) == 0 and there.value:
                self._call(self._factory, 5, (c.c_wchar_p, tag), (c.c_void_p, c.byref(out)))
            self._made[lang] = out if out.value else None
        return self._made[lang]

    def knows(self, word, lang) -> "bool | None":
        """Is it a word? None: this language is not there."""
        c, checker = self._c, self._for(lang)
        if checker is None:
            return None
        found, one = c.c_void_p(), c.c_void_p()
        if self._call(checker, 4, (c.c_wchar_p, word), (c.c_void_p, c.byref(found))) != 0 or not found.value:
            return None
        wrong = self._call(found, 3, (c.c_void_p, c.byref(one))) == 0
        if one.value:
            self._call(one, 2)
        self._call(found, 2)
        return not wrong


_mine = threading.local()


@functools.lru_cache(8192)
def _spelled_right(word, lang) -> "bool | None":
    if sys.platform != "win32":
        return None
    speller = getattr(_mine, "speller", None)
    if speller is None:
        try:
            speller = _Speller()
        except Exception as e:  # noqa: BLE001 — then the lists alone say it
            core.log.info("misheard: no spell checker (%s)", type(e).__name__)
            speller = False
        _mine.speller = speller
    try:
        return speller.knows(word, lang) if speller else None
    except OSError:
        return None


def kind_of(word, lang) -> int:
    """How ordinary a word is in a sentence of this language: COMMON, RARE or UNKNOWN."""
    low = word.lower().replace("’", "'")
    if any(ch.isdigit() for ch in low) or len(low) < 3 or low in _TO_A_COMPUTER:
        return COMMON
    if not _PLAIN.fullmatch(low):               # "é"
        return RARE
    here = _listed(lang).get(low) or lang == "de" and "ss" in low and _listed(lang).get(low.replace("ss", "ß"))     # the recognition writes "draussen"
    if here:
        return here
    if "'" in low and _listed(lang).get(low.split("'")[0]):       # "gibt's", "what's"
        return COMMON
    # A word of the other language is one too: "Family-Chat", "Dashboard".
    there = _listed("en" if lang == "de" else "de").get(low)
    if not there and lang == "en" and any(low.endswith(e) and any(_listed("en").get(low[:-len(e)] + x) for x in ("", "e")) for e in ("s", "es", "ed", "ing", "er", "ly", "less", "ness")):
        return RARE                             # "bevels": Windows has no English checker on every computer
    return there or (RARE if _spelled_right(word, lang) or "ss" in low and _spelled_right(word.replace("ss", "ß"), lang) else UNKNOWN)


def language_of(words) -> str:
    de, en = (sum(_listed(x).get(w.lower()) == COMMON for w in words) for x in ("de", "en"))
    return "en" if en > de else "de"


# ================================================================ what they can have meant

SCREEN, PC, OWN = "screen", "pc", "own"
_SMALL = frozenset("der die das den dem des ein eine und oder in im am an auf zu zum zur von vom mit für bei the a an and or of to in on at for by with new neu neue alle all mehr more last this".split())


@dataclass(frozen=True)
class Name:
    words: tuple                # as they are written there
    folded: tuple
    where: str = SCREEN


class Names:
    """What is there to be named: on the screen, on this computer, and what the person told Brepper of."""

    def __init__(self, screen=(), title="", programs=(), files=(), own=()):
        self.names, self.there, seen = [], set(), set()
        for where, some in ((SCREEN, [title, *screen]), (OWN, own), (PC, [*programs, *files])):
            for text in some:
                words = _WORD.findall(str(text or ""))[:12]
                if where == SCREEN:
                    self.there.update(fold(w) for w in words)
                for piece in ([words] if len(words) <= LONGEST else [words[i:i + 1] for i in range(len(words))]):
                    folded = tuple(fold(w) for w in piece)
                    if not piece or not all(folded) or (folded, where != SCREEN) in seen or len("".join(folded)) < 3 or "".join(folded).isdigit():
                        continue
                    seen.add((folded, where != SCREEN))
                    self.names.append(Name(tuple(piece), folded, where))
                    if len(self.names) >= 3 * MOST_NAMES:
                        break
        self.singles = {}                       # folded word -> (as written, where, is it all of the name): each word of a name for itself
        for n in self.names:
            for w, f in zip(n.words, n.folded):
                if len(f) >= 3 and not f.isdigit() and f not in _SMALL and (n.where != PC or len(n.words) == 1 or kind_of(w, "de") == UNKNOWN):
                    before = self.singles.get(f)
                    if before is None or len(n.words) == 1 and not before[2]:
                        self.singles[f] = w, n.where if before is None else before[1], len(n.words) == 1
        self.beginning = {}
        for f in self.singles:
            self.beginning.setdefault(f[:3], []).append(f)
        self.phrases = [n for n in self.names if len(n.words) > 1]
        self.joined = {}                        # names of several words in one piece: "Modellcard" is the "Model card"
        for n in self.phrases:
            if n.where != PC and 6 <= len("".join(n.folded)) <= 30:
                self.joined.setdefault("".join(n.folded), n)

    def __bool__(self):
        return bool(self.names)


@dataclass(frozen=True)
class Repaired:
    text: str
    changed: tuple = ()         # ((heard, meant), …)
    doubts: tuple = ()          # ((heard, meant or meant), …): not changed

    @property
    def note(self) -> str:
        """What the model that works on it is told, in one line."""
        if not self.doubts:
            return ""
        return "Speech recognition may have misheard: " + "; ".join(
            f'heard "{h}", on the screen stands {" or ".join(chr(34) + m + chr(34) for m in some)}' for h, some in self.doubts[:3]) + ". Take what makes sense in the task."


@dataclass(frozen=True)
class _Word:
    text: str
    start: int
    end: int
    folded: str
    kind: int


_OPENS = re.compile(r"\b(?:öffne\w*|starte?\w*|auf(?:machen|rufen)?|mach\w*|wechs\w+|schließ\w*|beende\w*|open|launch|start|switch|close|quit|run|bring)\b", re.I)     # a program is spoken of
# A sentence about something one sees there. Only in one of these a word that does exist gives way to the one on the screen.
_ABOUT_IT = re.compile(r"\b(?:zeig\w*|klick\w*|drück\w*|öffne\w*|geh\w*|wo|scroll\w*|markier\w*|wähl\w*|stell\w*|änder\w*|schalt\w*|sortier\w*|filter\w*|schieb\w*|zieh\w*|screenshots?|bildschirmfoto|hier|"
                       r"kn[oö]pfe?|button|menü|reiter|tabs?|seite|fenster|show|click|press|open|go to|where|select|highlight|sort|switch|drag|move|here|this page|window)\b", re.I)
_GOES_OUT = re.compile(r"\b(?:schreib\w*|schick\w*|send\w*|mail\w*|e-mail\w*|nachricht\w*|antworte\w*|ruf\w*|leite\w*|lad\w*|write|send|call|message|reply|text|forward|invite)\b", re.I)
_ENDINGS = ("s", "n", "e", "en", "er", "es", "em", "ern", "nen", "ing", "ed", "in", "innen", "r", "t", "te", "ly")


def _same_word(a, b) -> bool:
    """One word in two forms: "Einstellung" and "Einstellungen", "Funnel" and "Funnels"."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    if len(short) >= 3 and long.startswith(short) and long[len(short):] in _ENDINGS:
        return True
    n = 0
    while n < len(short) and short[n] == long[n]:
        n += 1
    return n >= 4 and a[n:] in _ENDINGS and b[n:] in _ENDINGS


def _as_heard(name, heard) -> str:
    """The name as it is written on the screen; only shouting is left out ("EINSTELLUNGEN")."""
    if name.isupper() and len(name) > 4:
        return name.capitalize() if heard[:1].isupper() else name.lower()
    return name


# What an order begins with. Heard without a doubt it is one of these: "Suck mal nach …".
_ORDERS = {"de": "such suche zeig zeige öffne mach mache schreib schreibe schick schicke lies klick klicke starte start schließ schließe spiel spiele stell stelle kopier kopiere speicher speichere druck "
                 "drucke lösch lösche nimm rechne markier markiere ordne merk hol geh scroll sag übersetz übersetze vergrößer verkleiner antworte".split(),
           "en": "open close search show play write send click scroll read find start stop copy save print delete mark move type tell".split()}
_AFTER_ORDER = {"de": re.compile(r"\s+(?:(?:mal|bitte|doch|mir|hier|jetzt|uns)\b)", re.I), "en": re.compile(r"\s+(?:(?:me|up|the|please)\b)", re.I)}
_NOT_ME = re.compile(r"^\W*Ich\s+(?=(?:öffne|suche|zeige|mache|schließe|starte|nehme|kopiere|speichere|lösche|schreibe|schicke)\s+(?:mir\s+)?(?:mal|bitte)\b)", re.I)


def repair(said, names) -> Repaired:
    """The sentence with the words put right that were misheard, and what stays open."""
    text = said or ""
    words = [m for m in _WORD.finditer(text)]
    if not words or len(text) > 1200:
        return Repaired(text)
    lang = language_of([m.group() for m in words])
    heard = [_Word(m.group(), m.start(), m.end(), fold(m.group()), kind_of(m.group(), lang)) for m in words]
    taken, changed, doubts = {}, [], []         # index of the first word -> (how many, what comes there)
    _first_word(text, heard, lang, taken, names)
    if names:
        out = _GOES_OUT.search(text) is not None
        for score, i, n, meant in sorted(_phrases(text, heard, names), key=lambda x: (-x[2], -x[0])):
            if out and score < TO_SOMEBODY:
                doubts.append((text[heard[i].start:heard[i + n - 1].end], (meant,)))
            elif not any(k in range(j, j + m) for j, (m, _) in taken.items() for k in range(i, i + n)):
                taken[i] = n, meant
        opens, about = _OPENS.search(text) is not None, _ABOUT_IT.search(text) is not None
        found = [f for i in range(len(heard)) for n in (1, 2, 3) for f in _single(text, heard, i, n, names, opens, about)]
        free = lambda i, n: not any(k in range(j, j + m) for j, (m, _) in taken.items() for k in range(i, i + n))   # noqa: E731
        for sure in (True, False):              # the best first; one word less where it fits as well without it
            for score, i, n, meant, _ in sorted((f for f in found if f[4] == sure), key=lambda f: -f[0]):
                if not free(i, n):
                    continue
                if sure and not (out and score < TO_SOMEBODY and heard[i].text[:1].isupper() and i):
                    taken[i] = n, meant[0]
                elif not any(text[heard[i].start:heard[i].end] in h for h, _ in doubts):
                    doubts.append((text[heard[i].start:heard[i + n - 1].end], tuple(meant)))
    done, at = [], 0
    for i, (n, meant) in sorted(taken.items()):
        a, b = heard[i].start, heard[i + n - 1].end
        was = text[a:b]
        if fold(was) != fold(meant):
            changed.append((was, meant))
        done += [text[at:a], meant if fold(was) != fold(meant) else was]
        at = b
    text = "".join(done) + text[at:]
    lead = _NOT_ME.match(text) if lang == "de" else None
    if lead:                                    # a breath before the order: "Ich öffne mal den Gerätemanager"
        rest = text[lead.end():]
        text = rest[:1].upper() + rest[1:]
        changed.append(("Ich", ""))
    return Repaired(text, tuple(changed), tuple(doubts[:3]))


def _first_word(text, heard, lang, taken, names):
    """An order whose verb was misheard. ("Suck" is no German word, "Nimmer" is one and stays.)"""
    w = heard[0]
    if w.kind == COMMON or len(w.folded) < 3 or names and w.folded in names.there or not _AFTER_ORDER[lang].match(text, w.end) or w.folded in map(fold, _ORDERS[lang]):
        return
    known_here = _spelled_right(w.text, lang) or _listed(lang).get(w.text.lower())
    if known_here:
        return
    best = sorted(((alike(w.folded, fold(o)), o) for o in _ORDERS[lang]), reverse=True)
    if best[0][0] >= 0.86:
        taken[0] = 1, best[0][1].capitalize() if w.text[:1].isupper() else best[0][1]


def _together(text, heard, i, n) -> bool:
    """Do n words from i on stand in one breath, with nothing but a gap or a hyphen between them?"""
    return i + n <= len(heard) and all(text[heard[k].end:heard[k + 1].start] in (" ", "-") for k in range(i, i + n - 1))


def _phrases(text, heard, names):
    """A name of several words, some of them heard right: what is between them is the rest of the name."""
    places = {}
    for i, w in enumerate(heard):
        places.setdefault(w.folded, []).append(i)
    for name in names.phrases:
        size = len(name.words)
        if size == 2:                           # "Unique W Visitors": half a word that was said twice
            for i in places.get(name.folded[0], ()):
                if _together(text, heard, i, 3) and len(heard[i + 1].text) == 1 and heard[i + 2].folded == name.folded[1]:
                    yield 1.0, i, 3, _written(text, [heard[i], heard[i + 2]], name)
        starts = {i - k for k, f in enumerate(name.folded) for i in places.get(f, ())}
        for i in starts:
            if i < 0 or not _together(text, heard, i, size):
                continue
            part = heard[i:i + size]
            right = [f for w, f in zip(part, name.folded) if w.folded == f]
            wrong = [(w, f) for w, f in zip(part, name.folded) if w.folded != f]
            if not wrong or not any(len(f) >= 4 and f not in _SMALL for f in right):
                continue
            how = [0.0 if _same_word(w.folded, f) or f.isdigit() or w.folded.isdigit() else _sound(w.folded, f) for w, f in wrong]
            if all(h >= _needed(w, f) for h, (w, f) in zip(how, wrong)):
                yield min(how), i, size, _written(text, part, name)


def _needed(w, f) -> float:
    """How alike a word inside a name has to be. Yvonne Drechsel is not Yvonne Drexler, for a Drechsel there is."""
    return IN_A_NAME if w.kind == UNKNOWN else 0.88


def _written(text, part, name) -> str:
    """The name in the place of what was heard: the words that were heard right keep how they were written."""
    out = ""
    for k, (w, new) in enumerate(zip(part, name.words)):
        out += ((text[part[k - 1].end:w.start] if w.start - part[k - 1].end < 2 else " ") if k else "") + (w.text if w.folded == fold(new) else _as_heard(new, w.text))
    return out


@functools.lru_cache(65536)
def _sound(heard, name) -> float:
    return alike(heard, name)


def _single(text, heard, i, n, names, opens, about):
    """One name on the screen, heard as one to three words: (how good, the first word, how many, what they may be, is it sure)."""
    if not _together(text, heard, i, n):
        return
    part = heard[i:i + n]
    there = [p.folded in names.there or _on_screen(p.folded, names) for p in part]
    joined, odd = "".join(p.folded for p in part), min(p.kind for p in part)
    if any(there):                              # "the Bencu screenbar": the rest of a name that was half understood
        if n > 1 and not all(there) and all(is_there or p.kind == UNKNOWN for is_there, p in zip(there, part)):
            found = [(_sound(joined, f), i, n, [" ".join(name.words)], True) for f, name in names.joined.items() if not _same_word(joined, f) and any(p.folded in name.folded for p in part)]
            yield from (f for f in found if f[0] >= 0.86)
        return
    if n == 1 and odd == COMMON:
        return
    every_day = n > 1 and (odd != UNKNOWN or any(p.kind == COMMON and len(p.folded) > 4 for p in part))     # "Pater born", "liebe Streams": only when it sounds just so
    if every_day and (len(joined) < 7 and part[-1].kind == COMMON or n > 2):
        return
    found = _nearest(joined, names, opens and not every_day)
    if not found:
        return
    score, _, where, whole = found[0]
    needed = 0.90 if every_day else (NEEDS[odd] + (0.05 if n > 1 else 0) + (0.09 if where == PC else 0) + (0.12 if len(joined) <= 4 else 0.08 if len(joined) == 5 else 0) + (0 if whole else 0.06))
    near = [m for s, m, _, _ in found if s > score - AHEAD][:2]
    good = score - 0.03 * sum(p.kind == COMMON for p in part)
    if score >= needed and len(near) == 1 and (odd != RARE or about or every_day):
        yield good, i, n, [_as_heard(near[0], part[0].text)], True
    elif where != PC and not every_day and n == 1 and score >= (0.84 if odd == RARE else max(NEAR, needed - 0.12)):
        yield good, i, n, near, False


def _on_screen(folded, names) -> bool:
    """Does the word stand there in another form?"""
    return any(_same_word(folded, f) for f in names.beginning.get(folded[:3], ()))


def _nearest(word, names, opens) -> list:
    """[(how alike, what is written there, where, is that all of the name)], the best first; two forms of one word count as one."""
    found = [(_sound(word, f), f, *of) for f, of in names.singles.items() if abs(len(f) - len(word)) <= 4 and (of[1] != PC or opens)]
    found += [(_sound(word, f), f, " ".join(n.words), n.where, True) for f, n in names.joined.items() if abs(len(f) - len(word)) <= 5]
    out = []
    for score, f, *of in sorted(found, key=lambda x: -x[0])[:12]:
        if score < NEAR:
            break
        if not any(_same_word(f, g) for _, g, *_ in out):
            out.append((score, f, *of))
    return [(score, *of) for score, _, *of in out]


# ================================================================ while Brepper runs

HISTORY_READ = 400_000                  # bytes of the history that are looked through
OFTEN = 3                               # a word of the history that no list knows counts from so many times on
HINTS_MOST = 120                        # names the speech recognition is told
_lock = threading.Lock()
_seen = {}                              # the window in front: hwnd, names, title, what kind of private it is, when
_told = []                              # [(heard, what it may be, when)]: what was near and not changed
_own_words = {"for": None, "words": ()}


def saw(hwnd, names, title="", private=""):
    """The names in the window that is in front, while the person speaks. Kept in memory until the next window, no longer
    than FRESH_S. private: why its words may go to nobody else (cloud_guard.cloud_kind), "" when they may."""
    some = [n for n in dict.fromkeys(" ".join(str(n or "").split()) for n in names) if 2 < len(n) <= 60][:MOST_NAMES]
    with _lock:
        _seen.clear()
        _seen.update(hwnd=int(hwnd or 0), names=some, title=str(title or ""), private=private, at=time.monotonic(), ready=None)


def names_of(view_lines) -> list:
    """The lines of a page or window short enough to be a heading or a label."""
    return [ln for ln in view_lines or () if len(ln) <= 48 and len(ln.split()) <= 5]


def _in_front(front) -> dict:
    with _lock:
        same = _seen and time.monotonic() - _seen["at"] < FRESH_S and (not front or not _seen["hwnd"] or _seen["hwnd"] == int(front))
        return dict(_seen) if same else {}


def get_ready(cfg):
    """What the person told Brepper of, looked up beforehand: a thread of its own, half a second with a long history."""
    wishes, terms = str(cfg.get("pc_wishes") or ""), core.vocabulary_terms(cfg)
    key = wishes, tuple(terms), _history_mark(cfg)
    if _own_words["for"] != key:
        _own_words.update(words=tuple(dict.fromkeys([*terms, *_named_in(wishes), *_said_often(cfg)])))
        _own_words["for"] = key


def _named_in(text) -> list:
    """The names in a text of their own: "Mein Steuerberater ist Kanzlei Kettlebach": words no list knows, with a capital before them."""
    out, words = [], list(_WORD.finditer(text))
    lang = language_of([m.group() for m in words])
    for i, m in enumerate(words):
        if len(m.group()) > 3 and m.group()[:1].isupper() and kind_of(m.group(), lang) == UNKNOWN:
            before = words[i - 1] if i else None
            if before and before.group()[:1].isupper() and text[before.end():m.start()] == " " and kind_of(before.group(), lang) != COMMON:
                out.append(f"{before.group()} {m.group()}")
            out.append(m.group())
    return out


def _history_mark(cfg):
    import history
    try:
        s = history.HISTORY_PATH.stat() if history.enabled(cfg) else None
        return (s.st_size // 20_000) if s else None         # not anew after each sentence
    except OSError:
        return None


def _said_often(cfg) -> list:
    """Words of their dictations that no list knows and that came again and again: the names they live with."""
    import collections
    import json

    import history
    if not history.enabled(cfg):
        return []
    try:
        with open(history.HISTORY_PATH, "rb") as f:
            f.seek(max(0, history.HISTORY_PATH.stat().st_size - HISTORY_READ))
            lines = f.read().decode("utf-8", "ignore").splitlines()[1:]
    except OSError:
        return []
    count = collections.Counter()
    for line in lines:
        try:
            said = str(json.loads(line).get("text") or "")
        except (ValueError, AttributeError):
            continue
        count.update({m.group() for m in _WORD.finditer(said) if len(m.group()) > 4 and m.group()[:1].isupper()})
    return [w for w, n in count.most_common(400) if n >= OFTEN and kind_of(w, "de") == UNKNOWN and kind_of(w, "en") == UNKNOWN][:150]


def _files_like(said) -> list:
    """Words of the names of files that sound like a word nobody knows; only from what is in memory already."""
    index = pc_open._index[1]
    if index is None:
        return []
    out = []
    for m in _WORD.finditer(said):
        f = fold(m.group())
        if len(f) < 5 or kind_of(m.group(), "de") != UNKNOWN or f in index.words:
            continue
        for frame in pc_open._frames(f):
            out += [w for w in index.sounding.get(frame, ())[:400] if len(w) > 4 and w.isalpha() and alike(f, w) >= NEEDS[UNKNOWN] + 0.09]
    return list(dict.fromkeys(w.capitalize() for w in out))[:40]


def names_now(cfg, said="", front=0) -> Names:
    """All that can be meant now, from what is in memory: nothing is read for it."""
    seen = _in_front(front)
    programs = [p.name for p in pc_open._programs or ()] if _OPENS.search(said) else []
    files = _files_like(said) if programs else []
    return Names(screen=seen.get("names", ()), title=seen.get("title", ""), programs=programs, files=files, own=_own_words["words"] or core.vocabulary_terms(cfg))


def put_right(cfg, said, front=0) -> str:
    """The words of a take for "Do it" or Recall, with the misheard ones put right. What stays open is kept for doubts_of.
    Never raises: then they stay as they were heard."""
    if not said or not cfg.get("do_put_right", True):
        return said
    began = time.perf_counter()
    try:
        r = repair(said, names_now(cfg, said, front))
    except Exception:  # noqa: BLE001 — a sentence with a mistake in it is better than none
        core.log.exception("misheard: left as it was heard")
        return said
    now = time.monotonic()
    with _lock:
        _told[:] = [t for t in _told if now - t[2] < FRESH_S][-8:] + [(h, some, now) for h, some in r.doubts]
    if r.changed or r.doubts:
        core.log.info("misheard: %d words put right, %d left open, %.0f ms", len(r.changed), len(r.doubts), 1000 * (time.perf_counter() - began))
    return r.text or said


def doubts_of(goal) -> str:
    """One line for the model that works on it: what may have been misheard in these words. "" when nothing is open."""
    now = time.monotonic()
    with _lock:
        some = tuple((h, m) for h, m, at in _told if now - at < 3 * FRESH_S and re.search(rf"(?<!\w){re.escape(h)}(?!\w)", goal or ""))
    return Repaired("", (), tuple(dict.fromkeys(some))).note


def hints(cfg, front=0, outside=False) -> list:
    """Names the speech recognition can be told before it listens, the ones it would not know. outside: it does not run on
    this computer or in the person's own network. Then nothing of the screen goes along, unless the person allowed it
    (stt_screen_names), and never of a private window."""
    if not cfg.get("do_put_right", True):
        return []
    seen = _in_front(front)
    if outside and (not cfg.get("stt_screen_names") or seen.get("private", "unknown")):
        seen = {}
    out = []
    for name in [*([] if outside else _own_words["words"]), *seen.get("names", ())]:
        words = _WORD.findall(name)
        if 0 < len(words) <= LONGEST and len(name) <= 40 and min(kind_of(w, "de") for w in words) < COMMON and min(kind_of(w, "en") for w in words) < COMMON:
            out.append(" ".join(words))
    return list(dict.fromkeys(out))[:HINTS_MOST]
