"""Numbers, prices, dates, times, units, signs and abbreviations written out as words, for the languages of voca_voice.py
that do not bring this with their own reading code. One class per language, see voca_es/numbers.py.

    say = voca_es.numbers.Spanish()
    say("Cuesta 89,99 € a las 15:30.") -> "Cuesta ochenta y nueve euros con noventa y nueve a las quince treinta."

Also useful in front of any other voice that misreads digits.
"""
import re

SPACE = "    "
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍​-‏‪-‮⁠-⁯﻿]")


def clean(text, dot=""):
    """Without pictures, asterisks and the front part of addresses; dot: how the point in example.com is said."""
    t = _EMOJI.sub(" ", text)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)              # [text](link)
    t = re.sub(r"https?://(www\.)?|\bwww\.", "", t)
    t = re.sub(r"(?<!\w)[*_`#]{1,3}(?=\S)|(?<=\S)[*_`]{1,3}(?!\w)", "", t)
    return re.sub(r"(?<=[^\W\d_]{2})\.(?=[a-z]{2,}\b)", f" {dot} ", t) if dot else t


class Say:
    """What the languages have in common. The words are in the subclass."""
    comma = True                    # 1.234,5 as in most of Europe; False: 1,234.5
    point, dot = "", ""             # how the decimal comma and a point between digits are said
    minus, to, percent, digits = "", "", "", ()     # digits: the ten of them, for telephone numbers
    months = ()
    money, units, short, signs, letters = {}, {}, {}, {}, {}
    # money: "€": (euro forms, cent forms); units: "km": forms; short: abbreviations; signs: "&": "y"; letters: their names
    words = frozenset()             # in capitals but read as a word (NASA)
    spelled = frozenset()           # read letter by letter although it looks like a word (USB)

    # ---- to be written for each language
    def number(self, n, noun="", tail="") -> str:
        """noun: the word that follows, or the forms of a unit; tail: the text after the number."""
        raise NotImplementedError

    def time(self, h, m, before=""):
        return f"{self.number(h)} {self.number(m)}"

    def date(self, d, m, y):
        return f"{self.number(d)} {self.months[m - 1]}" + (f" {self.year(y)}" if y else "")

    def year(self, y):
        return self.number(y)

    def price(self, whole, cents, forms, parts):
        out = f"{self.number(whole, forms)} {self.form(whole, forms)}"
        return out + (f" {self.number(cents)}" if cents else "")

    def ordinal(self, n, sign, tail=""):
        return self.number(n)

    def form(self, n, forms):
        """One of the written forms of a noun for this number."""
        return forms[0] if n == 1 else forms[-1]

    def own(self, text):
        """What only this language writes."""
        return text

    def group(self, digits):
        """A few digits of a telephone number."""
        return " ".join(self.digits[int(d)] for d in digits)

    # ---- the same for all
    def fraction(self, digits):
        """What is said after the decimal comma."""
        if digits[0] == "0" or len(digits) > 2:
            return " ".join(self.digits[int(d)] for d in digits)
        return self.number(int(digits))

    def value(self, text, noun="", tail=""):
        """A number as it stands in the text, without its unit."""
        text = re.sub(f"[{SPACE}'’]", "", text)
        sep, group = (",", ".") if self.comma else (".", ",")
        if re.fullmatch(rf"\d{{1,3}}(?:\{group}\d{{3}})+(?:\{sep}\d+)?", text):
            text = text.replace(group, "")
        elif text.count(group) > 1:
            return f" {self.dot} ".join(self.number(int(p)) for p in text.split(group))
        said = self.point
        if group in text:
            text, said = text.replace(group, sep), self.dot
        whole, _, part = text.partition(sep)
        if len(whole) > 12 or len(whole) > 1 and whole[0] == "0":
            return " ".join(self.digits[int(d)] for d in whole + part)
        return f"{self.number(int(whole))} {said} {self.fraction(part)}" if part else self.number(int(whole), noun, tail)

    def __call__(self, text):
        t = clean(text)
        t = t.translate(str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "−": "-", "‑": "-", "…": "...", "½": ",5" if self.comma else ".5"}))
        t = self.own(t)
        for a, b in self.short.items():
            t = re.sub(rf"(?<!\w){re.escape(a)}(?!\w)", b, t, flags=0 if a.isupper() else re.I)
        n = rf"\d{{1,3}}(?:[{SPACE}]\d{{3}})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)*"
        # dates
        t = re.sub(r"(?<![\d.,/-])(\d{4})-(\d\d)-(\d\d)(?![\d-])", lambda m: self._date(m, m[3], m[2], m[1]), t)
        t = re.sub(r"(?<![\d.,/-])(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d\d)(?![\d/-])", lambda m: self._date(m, m[1], m[3], m[4]), t)
        # times
        t = re.sub(r"(?<![\d.,:])([01]?\d|2[0-4]):([0-5]\d)(?::([0-5]\d))?(?![\d:])", lambda m: self.time(int(m[1]), int(m[2]), m.string[:m.start()]), t)
        # prices
        c = "|".join(re.escape(x) for x in sorted(self.money, key=len, reverse=True))
        if c:
            t = re.sub(rf"(?<!\w)({c})[{SPACE}]?({n})(?![\d%])", lambda m: self._price(m, m[2], m[1]), t)
            t = re.sub(rf"(?<![\w.,])({n})[{SPACE}]?({c})(?!\w)", lambda m: self._price(m, m[1], m[2]), t)
        # telephone numbers: a plus or a nought in front, at least seven digits
        t = re.sub(r"(?<![\w.,])(\+|0)(\d[\d /()-]{5,}\d)(?!\w)", lambda m: (self.signs.get("+", "") + " " if m[1] == "+" else self.digits[0] + " ")
                   + ", ".join(self.group(g) for g in re.findall(r"\d+", m[2])), t)
        # from - to
        t = re.sub(rf"(?<![\w.,-])(\d+(?:[.,]\d+)?)[{SPACE}]?[-–—][{SPACE}]?(?=\d+(?:[.,]\d+)?(?![\w-]))", lambda m: f"{m[1]} {self.to} ", t)
        # units
        u = "|".join(re.escape(x) for x in sorted(self.units, key=len, reverse=True))
        t = re.sub(rf"(?<![\w.,])(-?)({n})[{SPACE}]?({u})(?![\w²³/])", self._unit, t)
        t = re.sub(rf"(?<![\w.,])(-?)({n})[{SPACE}]?%", lambda m: self._minus(m[1]) + self.value(m[2]) + " " + self.percent, t)
        t = re.sub(r"(?<![\w.,])(\d+)(\.?[ºª]|(?<=\d)°(?=\s\w))", lambda m: self.ordinal(int(m[1]), m[2], m.string[m.end():]), t)
        # what is left
        t = re.sub(rf"(?<![\d.,])(-?)({n})(?:(?=[^\W\d_])|(?=[{SPACE}]+([^\W\d_]+))?)", self._plain, t)
        t = re.sub(r"(?<=[^\W\d_])\.(?=[^\W\d_]{2,})(?!\.)", f" {self.dot} ", t)
        for a, b in self.signs.items():
            t = t.replace(a, f" {b} ")
        t = re.sub(r"(?<!\w)[^\W\d_a-zß-ÿа-яёіїєґ]{2,6}(?!\w)", self._capitals, t)
        return re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\s+", " ", t)).strip()

    def _minus(self, sign):
        return self.minus + " " if sign else ""

    def _date(self, m, day, month, year):
        day, month, year = int(day), int(month), int(year) + (2000 if len(year) == 2 else 0)
        return self.date(day, month, year) if 1 <= day <= 31 and 1 <= month <= 12 else m[0]

    def _price(self, m, value, sign):
        plain = re.sub(f"[{SPACE}]", "", value)
        sep, group = (",", ".") if self.comma else (".", ",")
        if re.search(rf"\{group}\d\d?$", plain):
            plain = plain.replace(sep, "").replace(group, sep)
        whole, _, cents = plain.replace(group, "").partition(sep)
        if len(cents) > 2 or len(whole) > 12:
            return m[0]
        return self.price(int(whole), int((cents or "0").ljust(2, "0")), *self.money[sign])

    def _unit(self, m):
        forms = self.units[m[3]]
        whole = re.sub(f"[{SPACE}.]" if self.comma else f"[{SPACE},]", "", m[2])
        return self._minus(m[1]) + self.value(m[2], forms) + " " + self.form(int(whole) if whole.isdigit() else 0.5, forms)

    def _plain(self, m):
        end = m.string[m.end():m.end() + 1]
        text, stop = m[2], ""
        said = (self._minus(m[1]) if not m.string[:m.start()][-1:].isalnum() else " ") + self.value(text, m[3] or "", m.string[m.end():])
        return (" " if m.string[:m.start()][-1:].isalpha() else "") + said + stop + (" " if end.isalpha() else "")

    def _capitals(self, m):
        w = m[0]
        if w in self.words or not self.letters or not w.isupper():
            return w
        low = w.lower()
        if w not in self.spelled and re.fullmatch(r"(?:[^aeiou]?[aeiou])+[^aeiou]?", low) and len(w) > 2 or len(w) > 5:
            return low
        return " ".join(self.letters.get(c, c) for c in low)
