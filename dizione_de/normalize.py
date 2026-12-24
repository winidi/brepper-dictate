"""German text normalizer: raw German text -> clauses of spoken tokens and punctuation.

Handles German numbers (cardinals, inverted tens, thousands dots, decimal commas),
ordinals with dative/accusative/nominative context, dates, clock times, currencies,
percentages, units, multi-part abbreviations (z.B., d.h., u.a.), domains, and initialisms.
"""

import re
import unicodedata

from . import tables
from .symbols import PUNCTUATION

_PUNCT_SET = frozenset(PUNCTUATION)

_QUOTES_TRANS = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "`": "'", "´": "'",
    "“": "\"", "”": "\"", "„": "\"", "‟": "\"", "«": "\"", "»": "\"",
    "–": "—", "―": "—", "[": "(", "{": "(", "]": ")", "}": ")",
    "\u00a0": " ", "\u202f": " ", "\u2009": " ", "\u00ad": "",
})

_MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)
_MONTH_MAP = {m.lower(): m for m in _MONTHS}
_MONTH_MAP.update({
    "jan": "Januar", "feb": "Februar", "mär": "März", "apr": "April",
    "jun": "Juni", "jul": "Juli", "aug": "August", "sep": "September",
    "sept": "September", "okt": "Oktober", "nov": "November", "dez": "Dezember",
})
_MONTH_RE = "|".join(sorted(_MONTH_MAP.keys(), key=len, reverse=True))

_ONES = ("null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun",
         "zehn", "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn")
_TENS = ("", "", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig")

_ORDINAL_IRREGULAR = {
    1: "erst", 2: "zweit", 3: "dritt", 4: "viert", 5: "fünft", 6: "sechst",
    7: "siebt", 8: "acht", 9: "neunt", 10: "zehnt", 11: "elft", 12: "zwölft",
    13: "dreizehnt", 14: "vierzehnt", 15: "fünfzehnt", 16: "sechzehnt",
    17: "siebzehnt", 18: "achtzehnt", 19: "neunzehnt",
}

_DATIVE_PREP = frozenset(("am", "zum", "vom", "im", "beim", "seit", "ab", "den", "dem", "des", "einem", "einen", "eines"))
_WEAK_ART = frozenset(("der", "die", "das", "eine", "dieser", "diese", "dieses", "jeder", "jede", "jedes", "mein", "meine", "sein", "seine", "ihr", "ihre"))

_MULTI_ABBR = (
    (re.compile(r"\bz\.\s*B\.", re.IGNORECASE), "zum Beispiel"),
    (re.compile(r"\bd\.\s*h\.", re.IGNORECASE), "das heißt"),
    (re.compile(r"\bu\.\s*a\.", re.IGNORECASE), "unter anderem"),
    (re.compile(r"\bu\.\s*U\.", re.IGNORECASE), "unter Umständen"),
    (re.compile(r"\bu\.\s*v\.\s*m\.", re.IGNORECASE), "und vieles mehr"),
    (re.compile(r"\bi\.\s*d\.\s*R\.", re.IGNORECASE), "in der Regel"),
    (re.compile(r"\bm\.\s*E\.", re.IGNORECASE), "meines Erachtens"),
    (re.compile(r"\bo\.\s*ä\.", re.IGNORECASE), "oder ähnlich"),
    (re.compile(r"\bv\.\s*Chr\.", re.IGNORECASE), "vor Christus"),
    (re.compile(r"\bn\.\s*Chr\.", re.IGNORECASE), "nach Christus"),
    (re.compile(r"\bChr\.", re.IGNORECASE), "Christus"),
    (re.compile(r"\bCo\.", re.IGNORECASE), "Co"),
)

_CURRENCY = {
    "€": ("Euro", "Euro", "Cent", "Cent"),
    "EUR": ("Euro", "Euro", "Cent", "Cent"),
    "$": ("Dollar", "Dollar", "Cent", "Cent"),
    "USD": ("Dollar", "Dollar", "Cent", "Cent"),
    "£": ("Pfund", "Pfund", "Pence", "Pence"),
    "GBP": ("Pfund", "Pfund", "Pence", "Pence"),
    "CHF": ("Schweizer Franken", "Schweizer Franken", "Rappen", "Rappen"),
    "¥": ("Yen", "Yen", "", ""),
    "JPY": ("Yen", "Yen", "", ""),
}

_INITIALISMS = frozenset((
    "ARD", "ZDF", "NDR", "WDR", "SWR", "MDR", "BR", "HR", "RBB", "SR", "ORF", "SRF",
    "SPD", "CDU", "CSU", "FDP", "AFD", "BSW", "EU", "USA", "UN", "UNO", "WHO", "EZB", "IWF",
    "BKA", "BND", "LKA", "BGH", "BGB", "STGB", "DSGVO", "GMBH", "AG", "KG", "OHG", "UG",
    "PKW", "LKW", "ICE", "DB", "ADAC", "TÜV", "DEKRA", "IHK", "DAX", "BIP", "MWST",
    "KI", "AI", "IT", "PC", "CPU", "GPU", "RAM", "SSD", "HDD", "USB", "HDMI", "PDF",
    "URL", "HTTP", "HTTPS", "HTML", "CSS", "API", "SDK", "CLI", "LLM", "NLP", "TTS", "ASR",
    "GPS", "SMS", "MMS", "PIN", "TAN", "IBAN", "BIC", "NFC", "QR", "LED", "LCD", "OLED",
    "TV", "HD", "UHD", "DVD", "CD", "LP", "DJ", "VIP", "FAQ", "DIY", "DNA", "RNA", "HIV",
    "CO2", "H2O", "SCP", "RPG", "FPS", "NPC", "PVP", "CEO", "CTO", "CFO", "COO", "PR", "HR",
    "NRW", "DDR", "BRD", "NS", "SS", "SA", "RAF", "CIA", "FBI", "NSA", "NASA", "ESA",
))

_SYMBOL_WORDS = {
    "&": "und",
    "+": "plus",
    "=": "gleich",
    "%": "Prozent",
    "×": "mal",
    "÷": "geteilt durch",
    "±": "plus minus",
    "©": "Copyright",
    "§": "Paragraph",
    "°": "Grad",
    "≥": "größer gleich",
    "≤": "kleiner gleich",
    "≠": "ungleich",
    "≈": "ungefähr",
    "∞": "unendlich",
    "€": "Euro",
    "$": "Dollar",
    "£": "Pfund",
    "@": "ät",
}

_DE_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+(?:['-][A-Za-zÄÖÜäöüß]+)*")


def cardinal(n, feminine=False, before_noun=False):
    """Integer -> German cardinal words."""
    if n < 0:
        return "minus " + cardinal(-n, feminine=feminine, before_noun=before_noun)
    if n == 0:
        return "null"
    if n == 1:
        if feminine:
            return "eine"
        if before_noun:
            return "ein"
        return "eins"
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        if ones == 0:
            return _TENS[tens]
        unit = "ein" if ones == 1 else _ONES[ones]
        return f"{unit}und{_TENS[tens]}"
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        head = "einhundert" if hundreds == 1 else f"{_ONES[hundreds]}hundert"
        if rem == 0:
            return head
        return head + cardinal(rem, feminine=feminine, before_noun=before_noun)
    if n < 1_000_000:
        thousands, rem = divmod(n, 1000)
        head = "eintausend" if thousands == 1 else f"{cardinal(thousands, before_noun=True)}tausend"
        if rem == 0:
            return head
        return head + cardinal(rem, feminine=feminine, before_noun=before_noun)
    if n < 1_000_000_000:
        millions, rem = divmod(n, 1_000_000)
        head = "eine Million" if millions == 1 else f"{cardinal(millions, before_noun=True)} Millionen"
        if rem == 0:
            return head
        return head + " " + cardinal(rem, feminine=feminine, before_noun=before_noun)
    if n < 1_000_000_000_000:
        billions, rem = divmod(n, 1_000_000_000)
        head = "eine Milliarde" if billions == 1 else f"{cardinal(billions, before_noun=True)} Milliarden"
        if rem == 0:
            return head
        return head + " " + cardinal(rem, feminine=feminine, before_noun=before_noun)
    return " ".join(_ONES[int(d)] for d in str(n))


def year_words(n):
    """German spoken year: 1984 -> neunzehnhundertvierundachtzig, 2024 -> zweitausendvierundzwanzig."""
    if 1100 <= n <= 1999:
        century, rem = divmod(n, 100)
        head = f"{cardinal(century)}hundert"
        return head if rem == 0 else head + cardinal(rem)
    return cardinal(n)


def ordinal_stem(n):
    """German ordinal stem (without case ending e/er/en/es)."""
    if n in _ORDINAL_IRREGULAR:
        return _ORDINAL_IRREGULAR[n]
    if 20 <= n < 100:
        return cardinal(n) + "st"
    if n >= 100:
        rem = n % 100
        if rem == 0:
            return cardinal(n) + "st"
        base = n - rem
        return cardinal(base) + ordinal_stem(rem)
    return cardinal(n) + "t"


def ordinal_word(n, ending="e"):
    return ordinal_stem(n) + ending


def decimal_words(int_part, frac_part, before_noun=False):
    lead = cardinal(int(int_part), before_noun=False)
    if len(frac_part) <= 2 and not frac_part.startswith("0"):
        tail = cardinal(int(frac_part))
    else:
        tail = " ".join(_ONES[int(d)] for d in frac_part)
    return f"{lead} Komma {tail}"


def _clean_int(text):
    return int(text.replace(".", ""))


class Normalizer:
    def __init__(self, is_word):
        self.is_word = is_word
        self.abbreviations = {}
        for _, cols in tables.rows("abbreviations.txt"):
            self.abbreviations[cols[0].lower()] = (cols[1], cols[2])
        self.units = {}
        self.exact_units = {}
        for _, cols in tables.rows("units.txt"):
            entry = (cols[1], cols[2])
            if len(cols) >= 4 and cols[3] == "exact":
                self.exact_units[cols[0]] = entry
            else:
                self.units[cols[0].lower()] = entry
        self.endings = tables.mapping("endings.txt")
        self.chat = tables.mapping("chat.txt")

    def normalize(self, text):
        text = unicodedata.normalize("NFC", text).translate(_QUOTES_TRANS)
        # Drop any bracketed stage/emotion tags like <haha> if present
        text = re.sub(r"<[^>]{1,40}>", " ", text)
        text = re.sub(r"\.{3,}", "…", text)
        text = re.sub(r"\s*[-—]{2,}\s*", " — ", text)
        text = re.sub(r"\s+-\s+", " — ", text)

        # Multi-part German abbreviations (z.B., d.h., u.a., ...)
        for pat, repl in _MULTI_ABBR:
            text = pat.sub(repl, text)

        # URLs and email addresses
        text = re.sub(r"https?://(?:www\.)?", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\bwww\.", "w w w punkt ", text, flags=re.IGNORECASE)
        text = re.sub(
            r"\b([A-Za-zÄÖÜäöüß0-9_-]+)\.(" + "|".join(re.escape(k) for k in sorted(self.endings, key=len, reverse=True)) + r")\b",
            self._replace_domain, text, flags=re.IGNORECASE,
        )

        # German dates: 15.03.2025 or 3.5.2024
        text = re.sub(
            r"(?P<pre>\b(?:am|zum|vom|im|seit|ab|den|dem)\s+)?(?P<day>[1-3]?\d)\.(?P<mon>[01]?\d)\.(?P<year>\d{4})\b",
            self._replace_numeric_date, text, flags=re.IGNORECASE,
        )
        # Dates with month name: (am) 3. Mai (2024)
        text = re.sub(
            r"(?P<pre>\b(?:am|zum|vom|im|seit|ab|den|dem|der|die|das)\s+)?(?P<day>[1-3]?\d)\.\s*(?P<mon>" + _MONTH_RE + r")\.?(?:\s+(?P<year>(?:1\d|20)\d{2}))?\b",
            self._replace_named_date, text, flags=re.IGNORECASE,
        )

        # Clock times: 18:30 Uhr, 18.30 Uhr, or 8:05 Uhr
        text = re.sub(r"\b(?P<h>[0-2]?\d)[:.](?P<m>[0-5]\d)\s*Uhr\b", self._replace_time, text)
        text = re.sub(r"\b(?P<h>[0-2]?\d):(?P<m>[0-5]\d)\b", self._replace_time, text)

        # Currencies: 12,50 € / 12,50 EUR / € 12,50 / $50
        text = re.sub(
            r"(?P<num>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<cents>\d{1,2}))?\s*(?P<cur>€|\$|£|¥|\b(?:EUR|USD|GBP|CHF|JPY)\b)",
            self._replace_currency, text,
        )
        text = re.sub(
            r"(?P<cur>€|\$|£|¥)\s*(?P<num>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<cents>\d{1,2}))?\b",
            self._replace_currency, text,
        )

        # Common German fractions
        text = re.sub(r"(?<!\d)1/2(?!\d)", "ein halb", text)
        text = re.sub(r"(?<!\d)1/3(?!\d)", "ein drittel", text)
        text = re.sub(r"(?<!\d)2/3(?!\d)", "zwei drittel", text)
        text = re.sub(r"(?<!\d)1/4(?!\d)", "ein viertel", text)
        text = re.sub(r"(?<!\d)3/4(?!\d)", "drei viertel", text)

        # Percentages: 12,5 % or 50%
        text = re.sub(
            r"(?P<neg>-)?(?P<num>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<frac>\d+))?\s*%",
            self._replace_percent, text,
        )

        # Number + Unit (e.g. 50 km/h, 20 °C, 3,5 kg, 100 m)
        all_units = sorted(set(self.units.keys()) | set(self.exact_units.keys()), key=len, reverse=True)
        unit_pat = "|".join(re.escape(u) for u in all_units)
        text = re.sub(
            r"(?P<neg>-)?(?P<num>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<frac>\d+))?\s*(?P<unit>" + unit_pat + r")(?![A-Za-zÄÖÜäöüß0-9/])",
            self._replace_unit, text, flags=re.IGNORECASE,
        )

        # Single-word abbreviations with dot (Dr., Prof., Nr., ca., bzw., usw., Mio., Mrd., ...)
        text = re.sub(r"\b([A-Za-zÄÖÜäöüß]{2,5})\.(?=\s+[A-Za-zÄÖÜäöüß0-9]|\s*[,;:!?\)]|$)", self._replace_abbr, text)

        # Number ranges: 10-20 or 10–20 or 10—20
        text = re.sub(
            r"\b(?P<a>\d{1,4})\s*[-—]\s*(?P<b>\d{1,4})\b",
            lambda m: f"{self._speak_number_or_year(int(m.group('a')))} bis {self._speak_number_or_year(int(m.group('b')))}",
            text,
        )

        # Ordinals: 1., 2., 3., ... (not at end of sentence unless preceded by ordinal trigger, or before a word)
        text = re.sub(
            r"(?P<pre>\b(?:am|zum|vom|im|seit|ab|den|dem|des|der|die|das|einem|einen|eine|ein)\s+)?(?P<num>\d{1,3})\.(?=\s+[A-Za-zÄÖÜäöüß])",
            self._replace_ordinal, text, flags=re.IGNORECASE,
        )

        # Years after prepositions ("im Jahr 1984", "seit 2020", "bis 1995", "ab 2025", "in 1999")
        text = re.sub(
            r"\b(?P<pre>Jahr|Jahre|Jahren|seit|bis|ab|um|zwischen|nach|vor|Ende|Anfang|Mitte)\s+(?P<year>(?:1[1-9]|20)\d{2})\b",
            lambda m: f"{m.group('pre')} {year_words(int(m.group('year')))}",
            text, flags=re.IGNORECASE,
        )

        # Thousands-formatted integers: 1.000, 250.000, 1.234.567
        text = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b", lambda m: cardinal(_clean_int(m.group(0))), text)

        # Decimal numbers with German comma: 3,14 or -0,5
        text = re.sub(
            r"(?P<neg>-)?(?P<int>\d+),(?P<frac>\d+)\b",
            lambda m: ("minus " if m.group("neg") else "") + decimal_words(m.group("int"), m.group("frac")),
            text,
        )

        # Remaining signed / unsigned integers
        text = re.sub(
            r"(?<!\w)(?P<neg>-)?(?P<num>\d+)\b",
            lambda m: ("minus " if m.group("neg") else "") + self._speak_standalone_int(int(m.group("num"))),
            text,
        )

        # Math/typographic symbols
        for sym, word in _SYMBOL_WORDS.items():
            if sym in text:
                text = text.replace(sym, f" {word} ")

        return re.sub(r"\s+", " ", text).strip()

    def _speak_number_or_year(self, n):
        if 1900 <= n <= 2099:
            return year_words(n)
        return cardinal(n)

    def _speak_standalone_int(self, n):
        if 1900 <= n <= 1999:
            return year_words(n)
        return cardinal(n)

    def _replace_domain(self, m):
        host, ext = m.group(1), m.group(2).lower()
        mode = self.endings.get(ext, "letters")
        ext_spoken = " ".join(ext.upper()) if mode == "letters" else ext
        return f"{host} punkt {ext_spoken}"

    def _replace_numeric_date(self, m):
        pre = m.group("pre") or ""
        day, mon, year = int(m.group("day")), int(m.group("mon")), int(m.group("year"))
        if not (1 <= day <= 31 and 1 <= mon <= 12):
            return m.group(0)
        ending = "en" if pre.strip().lower() in _DATIVE_PREP else "er"
        return f"{pre}{ordinal_word(day, ending)} {_MONTHS[mon - 1]} {year_words(year)}"

    def _replace_named_date(self, m):
        pre = m.group("pre") or ""
        day = int(m.group("day"))
        if not (1 <= day <= 31):
            return m.group(0)
        mon = _MONTH_MAP[m.group("mon").lower()]
        year = m.group("year")
        pre_low = pre.strip().lower()
        ending = "en" if pre_low in _DATIVE_PREP else ("e" if pre_low in _WEAK_ART else "er")
        tail = f" {year_words(int(year))}" if year else ""
        return f"{pre}{ordinal_word(day, ending)} {mon}{tail}"

    def _replace_time(self, m):
        h, mins = int(m.group("h")), int(m.group("m"))
        if h > 24 or mins > 59:
            return m.group(0)
        h_word = "ein" if h == 1 else cardinal(h)
        if mins == 0:
            return f"{h_word} Uhr"
        return f"{h_word} Uhr {cardinal(mins)}"

    def _replace_currency(self, m):
        cur = m.group("cur")
        info = _CURRENCY.get(cur) or _CURRENCY.get(cur.upper())
        if not info:
            return m.group(0)
        sg, pl, c_sg, c_pl = info
        num = _clean_int(m.group("num"))
        cents = m.group("cents")
        main = f"{cardinal(num, before_noun=True)} {sg if num == 1 else pl}"
        if cents is not None:
            c_val = int(cents.ljust(2, "0")) if len(cents) == 1 else int(cents)
            if c_val > 0:
                return f"{main} {cardinal(c_val)}"
        return main

    def _replace_percent(self, m):
        neg = "minus " if m.group("neg") else ""
        num_str = m.group("num")
        frac = m.group("frac")
        if frac is not None:
            return f"{neg}{decimal_words(num_str.replace('.', ''), frac)} Prozent"
        return f"{neg}{cardinal(_clean_int(num_str), before_noun=True)} Prozent"

    def _replace_unit(self, m):
        raw_unit = m.group("unit")
        if raw_unit in self.exact_units:
            sg, pl = self.exact_units[raw_unit]
        elif raw_unit.lower() in self.units:
            sg, pl = self.units[raw_unit.lower()]
        else:
            return m.group(0)
        neg = "minus " if m.group("neg") else ""
        num_str = m.group("num")
        frac = m.group("frac")
        if frac is not None:
            return f"{neg}{decimal_words(num_str.replace('.', ''), frac)} {pl}"
        val = _clean_int(num_str)
        fem = sg in ("Minute", "Stunde", "Sekunde", "Millisekunde", "Kilowattstunde")
        return f"{neg}{cardinal(val, feminine=fem, before_noun=True)} {sg if val == 1 else pl}"

    def _replace_abbr(self, m):
        raw = m.group(1)
        entry = self.abbreviations.get(raw.lower())
        if not entry:
            return m.group(0)
        when, expansion = entry
        if when == "always":
            return expansion
        # For title/number, expand when followed by space + capitalized word or digit
        return expansion

    def _replace_ordinal(self, m):
        pre = m.group("pre") or ""
        num = int(m.group("num"))
        if num == 0 or num > 999:
            return m.group(0)
        pre_low = pre.strip().lower()
        if pre_low in _DATIVE_PREP:
            ending = "en"
        elif pre_low in _WEAK_ART:
            ending = "e"
        else:
            ending = "er"
        return f"{pre}{ordinal_word(num, ending)}"

    def clauses(self, text):
        """Yield (is_punctuation, value) items ready for Phonemizer.

        Text pieces are lists of (kind, token) where kind is:
          "word"  - normal German word (lowercase)
          "spell" - initialism / letter sequence to spell with German letter names
          "raw"   - inline IPA pronunciation inside {...}
        """
        text = self.normalize(text)
        tokens = []
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if ch.isspace():
                i += 1
                continue
            if ch in _PUNCT_SET:
                # Keep apostrophe inside words like "geht's"
                if ch == "'" and i > 0 and i + 1 < n and text[i - 1].isalpha() and text[i + 1].isalpha():
                    pass
                else:
                    if tokens:
                        yield False, tokens
                        tokens = []
                    yield True, ch
                    i += 1
                    continue
            m = _DE_WORD.match(text, i)
            if m:
                raw_word = m.group(0)
                i = m.end()
                for part in self._classify(raw_word):
                    tokens.append(part)
                continue
            i += 1
        if tokens:
            yield False, tokens

    def _classify(self, raw_word):
        # Split hyphenated compounds only when parts are separate words or acronym-word (e.g. KI-Modell)
        if "-" in raw_word:
            low = raw_word.lower()
            if self.is_word(low):
                return [("word", low)]
            out = []
            for part in raw_word.split("-"):
                if part:
                    out.extend(self._classify(part))
            return out
        low = raw_word.lower()
        if low in self.chat:
            val = self.chat[low]
            if val.startswith("*"):
                return [("spell", val[1:].lower())]
            return [("word", w.lower()) for w in val.split()]
        if raw_word.isupper() and len(raw_word) >= 2:
            if raw_word in _INITIALISMS:
                return [("spell", low)]
            if len(raw_word) <= 5 and not self.is_word(low):
                return [("spell", low)]
        if len(raw_word) == 1 and raw_word.isalpha():
            return [("spell", low)]
        if 2 <= len(raw_word) <= 4 and not any(c in "aeiouyäöü" for c in low) and not self.is_word(low):
            return [("spell", low)]
        return [("word", raw_word)]
