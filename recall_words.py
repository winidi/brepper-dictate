"""The words of a question to Recall, and what else in a text may stand for
them. No model and no word list of a language: rules that are cheap enough to
run while someone waits.

A spoken question rarely holds the very words that stood on the page. The page
says "Akku-Bohrschrauber", the question "Akkuschrauber"; the page "Rezept", the
question "Rezepte"; the speech recognition writes "Callax" for "Kallax". So
every word of a question becomes a Group: the forms that count as this word,
each with a weight (1.0 = the word itself). recall_store looks them up in its
index and scores each text by the weights it finds.

Words are compared the way SQLite's tokenizer "unicode61 remove_diacritics 2"
keeps them: runs of letters and digits, lower case, accents and umlaut dots
gone (fold, tokens).
"""
import re
import unicodedata

# Words that say nothing about what was seen: articles, pronouns, question
# words, auxiliaries, prepositions of German and English. A question made of
# nothing else ("The Who") is searched with all of them.
STOP = frozenset("""
aber alle allem allen aller alles als also am an andere anderen auch auf aus bei beim bin bis bist da dabei dafur dahin damit
danach daran darauf darin daruber darum das dass dazu dein deine deinem deinen deiner dem den denn der deren des dessen
deshalb dich die dies diese diesem diesen dieser dieses dir doch dort du durch ein eine einem einen einer eines einige
einmal er es etwa etwas euch euer eure fur ganz gar gerade gerne gibt gewesen hab habe haben habt halt hast hat hatte
hatten hattest hatt hatte hier hin hinter ich ihm ihn ihnen ihr ihre ihrem ihren ihrer im in ins irgendwann irgendwas
irgendwelche irgendwie irgendwo ist ja jede jedem jeden jeder jedes jemand jene jenen jetzt kann kannst konnen konnte
konntest mal man manche mehr mein meine meinem meinen meiner mich mir mit muss musste nach nicht nichts noch nun nur ob
oben oder ohne schon sehr sein seine seinem seinen seiner seit selbst sich sie sind so solche soll sollen sollte sondern
sonst uber um und uns unser unsere unter viel vielleicht vom von vor wann war ware waren warst warum was weil welche
welchem welchen welcher welches wem wen wenn wer werde werden wie wieder will willst wir wird wirst wo wobei wodurch
wofur wohin womit woran worden worin worum wozu wurde wurden zu zum zur zwar zwischen bitte ma ne nem nen mochte
a about all am an and any are as at be because been before being but by can could did do does doing for from had has have
having he her here him his how i if in into is it its just me my no not of off on once only or other our out over own
please she should so some somebody someone something somewhere such than that the their them then there these they this
those to too under until up us was we were what when where which while who whom whose why will with would you your
s t d m ll re ve
""".split())

# Words that say that something was seen, not what: they count a little (the
# page may be about them), never much.
FRAME = frozenset("""
gesehen sah sehen angesehen angeschaut geschaut gelesen lesen las gehort gefunden finden finde fand such suche suchen
zeig zeige zeigen offne offnen stand steht stehen seite seiten webseite webseiten website internetseite internet netz
artikel beitrag beitrage post posting text stelle stellen sache sachen ding dings geschichte bericht thema neulich letztens
kurzlich vorhin gestern heute vorgestern woche wochen monat monate tag tage letzte letzten letzter letztes vergangene
vergangenen erinnere erinnerst erinnern weiss weisst wissen ging ungefahr ziemlich geschrieben schreiben schrieb getippt
eingegeben eingetragen hiess heisst genannt name namens
saw seen see read reading found find search show open page pages site article story thing things yesterday today
recently lately week weeks month months day days last ago remember called named wrote written typed said says
""".split())

# Before a name these say where: "auf Reddit", "bei heise", "on YouTube".
AT = frozenset(("auf", "bei", "beim", "von", "on", "at", "from"))

WORD = re.compile(r"(?:[^\W_]|[\ue000-\uf8ff])+")      # SQLite takes the signs of icon fonts for letters
MARK = "\u0300"
# Not to be seen in a text, but in the middle of words: German pages are full of soft hyphens.
INVISIBLE = ("\u00ad", "\u200b", "\u2060", "\ufeff")
_INVISIBLE = re.compile("[" + "".join(INVISIBLE) + "]")


class _Fold(dict):
    """Each character to one character, so places in the folded text are
    places in the text. As SQLite does it: only Latin letters lose their marks."""

    def __missing__(self, code):
        ch = chr(code)
        low = next((x for x in (ch.casefold(), ch.lower()) if len(x) == 1), ch)
        base = unicodedata.normalize("NFD", low)[0]
        out = MARK if unicodedata.category(ch) == "Mn" else base if "a" <= base <= "z" else low
        self[code] = ord(out)
        return ord(out)


_FOLD = _Fold()


def composed(text: str) -> str:
    """The text without what cannot be seen, letter and accent as one
    character (what fold works on)."""
    return text if text.isascii() else unicodedata.normalize("NFC", _INVISIBLE.sub("", text))


def fold(text: str) -> str:
    """Lower case, without accents and umlaut dots, character for character
    (call it on composed() text)."""
    return text.lower() if text.isascii() else text.translate(_FOLD)


def tokens(folded: str) -> list:
    return WORD.findall(folded)


# --- forms of a word -----------------------------------------------------------------

# Endings of German and English words. Not a grammar: a word and the page's
# form of it differ by one of these on either side ("Rezepte", "Rezept").
_ENDINGS = ("innen", "ern", "est", "sen", "nen", "ing", "ies", "en", "er", "es", "em", "et", "te", "se", "st", "ed", "in",
            "e", "n", "s", "t", "r")
_ADDED = ("", "e", "en", "er", "es", "s", "n", "em", "ern", "te", "t", "st", "ing", "ed", "in", "innen", "nen")
_SEPARABLE = ("herunter", "hinunter", "zurueck", "zuruck", "weiter", "zusammen", "herein", "heraus", "ab", "an", "auf",
              "aus", "ein", "her", "hin", "los", "mit", "nach", "vor", "weg", "zu", "um")


def spellings(word: str) -> set:
    """The folded forms one spelling of a word may have in an index: umlauts
    as such ("kase"), written out ("kaese"), "ß" and "ss"."""
    low = composed(word).lower()
    out = {fold(low), fold(low.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue"))}
    for w in list(out):
        plain = re.sub(r"([ao])e", r"\1", w)
        plain = re.sub(r"(?<![aeq])ue", "u", plain)     # "Kueche", but not "neue", "Queen"
        out.add(plain)
    for w in list(out):
        if "ß" in w:
            out.add(w.replace("ß", "ss"))
        elif "ss" in w:
            out.add(w.replace("ss", "ß"))
    return out


def stems(word: str) -> set:
    """What may be left of a word without its ending: enough letters to still
    be the word."""
    out = set()
    if len(word) >= 3 and not word.isdigit():
        out.add(word)
    for end in _ENDINGS:
        if word.endswith(end):
            rest = word[:-len(end)]
            if end == "ies" and len(rest) >= 3:
                out.add(rest + "y")
            if len(rest) == 3 and end in ("e", "er", "en", "s"):
                out.add(rest)                   # Räder -> Rad
            if len(rest) >= max(4, len(end) + 2):
                out.add(rest)
                if len(rest) >= 4 and rest[-1] == rest[-2] and end in ("ing", "ed", "er", "en"):
                    out.add(rest[:-1])          # running -> run
    return out


def participles(word: str) -> set:
    """"gekauft" -> kaufen and its forms; "aufgeladen" -> aufladen; and back."""
    out = set()
    m = re.fullmatch(r"(%s)?ge(\w{3,}?)(t|en)" % "|".join(_SEPARABLE), word)
    if m and len(word) >= 7:
        pre, stem = m.group(1) or "", m.group(2)
        out |= {pre + stem + e for e in ("en", "e", "t", "te", "st")}
    m = re.fullmatch(r"(%s)?(\w{3,}?)(en|t|te|st)" % "|".join(_SEPARABLE), word)
    if m and len(word) >= 5:
        pre, stem = m.group(1) or "", m.group(2)
        out |= {pre + "ge" + stem + "t", pre + "ge" + stem + "en"}
    return out - {word}


def distance(a: str, b: str, most: int) -> int:
    """How many letters differ (a swap of two neighbours counts once), at
    most `most` + 1."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    before, row = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        before2, before, row = before, row, [i] + [0] * len(b)
        low = i
        for j, cb in enumerate(b, 1):
            row[j] = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                row[j] = min(row[j], before2[j - 2] + 1)
            low = min(low, row[j])
        if low > most:
            return most + 1
    return row[-1]


_SOUNDS = [(re.compile(p), r) for p, r in (
    (r"ph", "f"), (r"th", "t"), (r"sch", "sh"), (r"dt\b", "t"), (r"ck", "k"), (r"tz", "z"), (r"[ae][iy]", "ei"), (r"aeu", "eu"), (r"y", "i"),
    (r"c(?!h)", "k"), (r"qu", "kw"), (r"x", "ks"), (r"v", "f"), (r"ie", "i"), (r"([aeou])h(?![aeiou])", r"\1"),
    (r"(.)\1", r"\1"))]


def sound(word: str) -> str:
    """A rough "written as heard": Maier, Meyer and Meier are one, Kallax and Callax."""
    for pattern, to in _SOUNDS:
        word = pattern.sub(to, word)
    return word


# --- the vocabulary ------------------------------------------------------------------

class Vocabulary:
    """All words of the index in one string, for the two questions an index
    cannot answer: which words hold this one ("Schrauber" in
    "Akkuschrauber"), and which are nearly this one. A search through some
    hundred thousand words takes a few milliseconds and nothing is stored on
    disk for it, so nothing is left there either when something is forgotten.
    Words that arrive later wait in a small set."""

    MOST = 40       # longest word kept

    def __init__(self, words=()):
        self.text = "\n" + "\n".join(words) + "\n"
        self.later = set()
        self._later_text = None

    @staticmethod
    def worth(word: str) -> bool:
        """Is it a word, not a number or an id out of an address?"""
        n = len(word)
        if not 3 <= n <= Vocabulary.MOST or word.isdigit():
            return False
        return n <= 12 or not any(c.isdigit() for c in word)

    def add(self, words):
        new = {w for w in words if self.worth(w)}
        if not new <= self.later:
            self.later |= new
            self._later_text = None

    def _texts(self):
        if self._later_text is None:
            self._later_text = "\n" + "\n".join(self.later) + "\n"
        return self.text, self._later_text

    def __len__(self):
        return self.text.count("\n") - 1 + len(self.later)

    def __contains__(self, word):
        return word in self.later or f"\n{word}\n" in self.text

    def like(self, pattern) -> set:
        """The words a regular expression describes as a whole."""
        whole = re.compile(r"\n(" + pattern + r")(?=\n)")
        return {m.group(1) for text in self._texts() for m in whole.finditer(text)}

    def holding(self, part: str, most=4000) -> set:
        """The words with `part` in them."""
        out = set()
        for text in self._texts():
            at = text.find(part)
            while at >= 0 and len(out) < most:
                start = text.rfind("\n", 0, at) + 1
                end = text.find("\n", at)
                out.add(text[start:end])
                at = text.find(part, end)
        return out

    def nearly(self, word: str, most=3) -> list:
        """[(letters that differ, word)] of the words one could have meant:
        one letter off from five letters on, two from eight on, or written as
        heard. One of the parts of a misspelt word is right, so only words
        that hold a part are compared."""
        n = len(word)
        if n < 4 or word.isdigit():
            return []
        allowed = 2 if n >= 8 else 1
        cuts = allowed + 1
        size = n // cuts
        parts = [word[i * size:(i + 1) * size if i < cuts - 1 else n] for i in range(cuts)]
        seen, out, heard, letters = {word}, [], sound(word), set(word)
        for part in parts:
            if len(part) < 2:
                continue
            for other in self.holding(part, 20000):
                if other in seen or abs(len(other) - n) > allowed + 1:
                    continue
                seen.add(other)
                if len(letters.symmetric_difference(other)) > 2 * allowed + 2:
                    continue
                d = distance(word, other, allowed)
                if d > allowed and len(heard) >= 4 and sound(other) == heard:
                    d = allowed
                if d <= allowed and (n >= 5 or sound(other) == heard):
                    out.append((d, other))
        out.sort(key=lambda x: (x[0], sound(x[1]) != heard, x[1][0] != word[0], abs(len(x[1]) - n), x[1]))
        return out[:most]


# --- a question ----------------------------------------------------------------------

STRONG = 0.8        # from this weight on a form is the word itself (another ending, another spelling)
HAS = 0.45          # from here on a word of the question counts as there; below, a part of it is


class Group:
    """One word of the question: terms {form: weight}, phrases {(form, form …): weight}."""

    def __init__(self, word, weight=1.0):
        self.word = word            # as it was asked
        self.weight = weight        # how much it counts (frame words little)
        self.terms = {}
        self.phrases = {}
        self.spelt = set()          # its spellings, folded
        self.place = False          # said as a place ("auf Reddit", "bei heise"): the site before the word

    def add(self, term, weight):
        if term and weight > self.terms.get(term, 0):
            self.terms[term] = weight

    def add_phrase(self, words, weight):
        words = tuple(words)
        if weight > self.phrases.get(words, 0):
            self.phrases[words] = weight

    def expression(self, least, below=2.0) -> str:
        """The forms with a weight from `least` on and below `below` as an FTS5 expression, "" without any."""
        def quoted(w):
            return '"' + w.replace('"', '""') + '"'
        out = [quoted(t) for t, w in self.terms.items() if least <= w < below]
        out += [quoted(" ".join(p)) for p, w in self.phrases.items() if least <= w < below]
        return " OR ".join(out)


_QUOTED = re.compile(r"[\"“”„«»]([^\"“”„«»]{2,200})[\"“”„«»]")
_HYPHENED = re.compile(r"[^\W_]+(?:-[^\W_]+)+")
_NUMBER = re.compile(r"\d{1,3}(?:[.,'’ ]\d{3})+(?!\d)")
_DECIMAL = re.compile(r"\d+[.,:]\d+")


def parse(question: str) -> list:
    """The groups of a question, not yet widened by the vocabulary: words in
    order, quoted parts and numbers as phrases."""
    text = composed(question or "")[:2000]
    groups = []

    def phrase(words, whole):
        g = Group(whole)
        g.add_phrase(words, 1.0)
        g.spelt = {"".join(words)}
        groups.append(g)

    def take(part):
        at = 0
        for m in re.finditer(f"{_NUMBER.pattern}|{_DECIMAL.pattern}", part):
            plain(part[at:m.start()])
            digits = tokens(m.group())
            if _NUMBER.fullmatch(m.group()):
                g = Group(m.group())
                g.add("".join(digits), 1.0)         # 2.000 and 2000
                g.add_phrase(digits, 1.0)
                g.spelt = {"".join(digits)}
                groups.append(g)
            else:
                phrase(digits, m.group())
            at = m.end()
        plain(part[at:])

    def plain(part):
        at = 0
        for m in _HYPHENED.finditer(part):          # E-Auto, USB-C, Wi-Fi: not the letter E and an Auto
            words = tokens(fold(m.group()))
            if min(map(len, words)) <= 2:
                single(part[at:m.start()])
                g = Group(m.group())
                g.add_phrase(words, 1.0)
                g.spelt = {w for w in spellings(m.group().replace("-", "")) if w}
                for w in words:
                    if len(w) >= 4:
                        g.add(w, 0.4)
                g.terms.update((w, 1.0) for w in g.spelt)
                groups.append(g)
                at = m.end()
        single(part[at:])

    def single(part):
        for m in WORD.finditer(part):
            g = Group(m.group())
            g.spelt = {w for w in spellings(m.group()) if w}
            groups.append(g)

    at = 0
    for m in _QUOTED.finditer(text):
        take(text[at:m.start()])
        words = tokens(fold(m.group(1)))
        if len(words) == 1:
            plain(m.group(1))
        elif words:
            phrase(words, m.group(1).strip())
        at = m.end()
    take(text[at:])

    for before, g in zip(groups, groups[1:]):
        g.place = bool(before.spelt & AT)

    def said(g, words):
        return bool(g.spelt & words) and not g.phrases
    content = [g for g in groups if not said(g, STOP)]
    if content:
        groups = content
        if any(not said(g, FRAME) for g in groups):
            for g in groups:
                if said(g, FRAME):
                    g.weight = 0.12
    out, seen = [], set()
    for g in groups:
        key = min(g.spelt) if g.spelt else g.word
        if key not in seen:
            seen.add(key)
            out.append(g)
    return out[:16]


def widen(groups, vocabulary=None, unfinished=False):
    """Fills in the forms of each group. vocabulary None: only what needs
    none. unfinished: the last word may still be typed (a search box)."""
    for i, g in enumerate(groups):
        for word in g.spelt:
            if g.phrases and not g.terms:
                continue
            g.add(word, 1.0 if word == fold(composed(g.word).lower()) or len(word) < 3 else 0.97)
            if word.isdigit():
                if len(word) >= 4:
                    head = len(word) % 3 or 3
                    g.add_phrase([word[:head], *(word[k:k + 3] for k in range(head, len(word), 3))], 1.0)
                continue
            n = len(word)
            if n <= 5 and g.word.isupper():         # WAL, ETF, USB: no "Wales", but ETFs
                g.add(word + "s", 0.93)
                continue
            for stem in stems(word):
                for end in _ADDED:
                    form = stem + end
                    if form != word and (len(form) >= 4 or form == stem):
                        changed = n - len(stem) + len(end)
                        g.add(form, 0.72 if len(stem) == 3 else 0.93 if changed <= 2 else 0.85)
            for form in participles(word):
                g.add(form, 0.82)
            if n >= 6:                              # Akku-Schrauber, Akku Schrauber
                for cut in range(3, n - 2):
                    g.add_phrase((word[:cut], word[cut:]), 0.95)
            if vocabulary is not None and n >= 4 and g.weight >= 1:
                _compounds(g, word, vocabulary, unfinished and i == len(groups) - 1)
                # "Suppen" asked, "Kürbissuppe" on the page
                least = 4 if g.word.isascii() is False else 5       # Häuser: Hochhaus; but not tests: latest
                for stem in sorted(stems(word) - {word}, key=len, reverse=True):
                    if len(stem) >= least and _compounds(g, stem, vocabulary, False, heads_only=True):
                        break
        # two words of the question are one on the page: "Akku Schrauber", "Stack Overflow"
        if i + 1 < len(groups) and not g.phrases.get(tuple(g.word.split())) and groups[i + 1].spelt:
            nxt = groups[i + 1]
            if g.weight >= 1 and nxt.weight >= 1:
                for a in g.spelt:
                    for b in nxt.spelt:
                        if len(a) + len(b) >= 5 and not (a + b).isdigit():
                            for end in ("", "s", "n", "en", "e"):
                                g.add(a + b + end, 0.96)
                                nxt.add(a + b + end, 0.96)
    return groups


def _compounds(g, word, vocabulary, unfinished, heads_only=False):
    """Words of the index the word is a part of, and the parts it is made of. heads_only: only those that end
    with it. True when there were any."""
    n = len(word)
    ends, starts, inside = [], [], []
    for other in vocabulary.holding(word):
        if other in g.terms or len(other) > n + 22:
            continue
        if other.endswith(word):
            ends.append(other)
        elif heads_only:
            continue
        elif other.startswith(word):
            starts.append(other)
        elif n >= 5:
            inside.append(other)
    # the head of a German compound says what it is: an "Akkuschrauber" is a "Schrauber"
    for found, weight, most in ((ends, 0.7, 60), (starts, 0.75 if unfinished else 0.55, 60), (inside, 0.45, 30)):
        found.sort(key=len)
        for other in found[:most]:
            g.add(other, weight)
    if n >= 8 and not heads_only:       # "Akkuschrauber" asked, "Schrauber" on the page: only if the index knows both parts
        for cut in range(4, n - 3):
            left, right = word[:cut], word[cut:]
            if ("\n" + right + "\n") in vocabulary.text and (
                    ("\n" + left + "\n") in vocabulary.text or left[-1] in "sn" and ("\n" + left[:-1] + "\n") in vocabulary.text):
                g.add(right, 0.4)
                g.add(left, 0.25)
                break
    return bool(ends or starts or inside)


def correct(groups, vocabulary):
    """The second try: words the question may have meant. Changes the groups
    that have near words; True when there were any."""
    changed = False
    for g in groups:
        if g.weight < 1:
            continue
        for word in g.spelt:
            for d, other in vocabulary.nearly(word):
                if other not in g.terms:
                    g.add(other, 0.7 if d <= 1 else 0.5)
                    changed = True
    return changed
