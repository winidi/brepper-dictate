"""Counting and reckoning are done here, by the program, never by a language model.

A model that reads "6 of 9" and says "67 %" is guessing: mostly right, sometimes not, and it sounds the same both times. So it only
says WHAT is to be reckoned, and these functions do it:

    filled("Das sind {{6/9*100}} %.", "de")         -> ("Das sind 66,7 %.", "")      the model writes the calculation, not its result
    checked(pieces, "de", known, box)               the answer as it comes, sentence by sentence: calculations filled in, and
                                                    no figure let through that stands nowhere and that nobody here worked out
    asked("Was sind 19 Prozent von 1249?")          -> "19 Prozent von 1.249 sind 237,31."    no model at all
    tally(ask, question, pages)                     -> a Tally: the model points at the lines that count, the program counts them
                                                    (or adds up the figures in them), once each, over several pages too

What a calculation is made of has to stand in the text or in the question as well: "{{6/12*100}}" with no 12 anywhere is refused.
Dates and times can be reckoned with: {{2027-01-08 - 2026-12-23}} is "16 Tage", {{15:30 - 14:10}} "1 Stunde und 20 Minuten".
"""
import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, DivisionByZero, InvalidOperation

COMMA = ("de", "es", "fr", "it", "pt", "ru", "tr", "nl", "pl")         # these write 0,5; the others 0.5
ALWAYS = {"1", "2", "7", "10", "12", "24", "30", "31", "52", "60", "100", "365", "1000", "3600"}       # hours in a day, percent …: may be in any calculation
MOST_LINES, AT_ONCE, MOST_ASKS = 1600, 160, 10


class Wrong(ValueError):
    """No calculation, or one with something in it that is not known."""


# ================================================================ a calculation

_TOKEN = re.compile(r"\s*(?:(?P<date>\d{4}-\d\d-\d\d)|(?P<time>\d{1,2}:\d\d)(?!\d)|(?P<num>\d(?:[\d.,\u202f\u00a0']*\d)?)|(?P<name>[a-z]+)|(?P<op>[-+*/()%;^×÷−–:·])|(?P<gap>,\s+)|(?P<unit>[€$£]))", re.I)
_NAMES = {"sum": "sum", "summe": "sum", "total": "sum", "avg": "avg", "average": "avg", "mean": "avg", "durchschnitt": "avg", "min": "min", "max": "max", "round": "round", "abs": "abs", "sqrt": "sqrt", "wurzel": "sqrt"}


@dataclass(frozen=True)
class Value:
    n: object                   # Decimal, a date, or minutes as a Decimal
    kind: str = "number"        # "number", "date", "time" (of day), "span" (of time, in minutes), "days"
    money: bool = False         # a figure with two places behind the comma was in it


def number(text, lang="de"):
    """"1.249,50", "1,249.50", "84,50", "1249" as a Decimal; how "1.249" and "1,249" are meant depends on the language."""
    t = re.sub(r"[\s\u202f\u00a0']", "", str(text)).strip(".,")
    comma, point = t.count(","), t.count(".")
    if comma and point:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif comma:
        thousands = comma > 1 or lang not in COMMA and re.fullmatch(r"[1-9]\d{0,2},\d{3}", t)
        t = t.replace(",", "" if thousands else ".")
    elif point:
        thousands = point > 1 or lang in COMMA and re.fullmatch(r"[1-9]\d{0,2}\.\d{3}", t)
        t = t.replace(".", "") if thousands else t
    try:
        return Decimal(t)
    except InvalidOperation:
        raise Wrong(f"no number: {text}") from None


class _Reader:
    def __init__(self, text, lang):
        self.lang, self.said, self.at = lang, [], 0
        i = 0
        while i < len(text.rstrip()):
            m = _TOKEN.match(text, i)
            if not m:
                raise Wrong(f"not a calculation: {text[i:i + 12]}")
            kind = m.lastgroup
            if kind != "unit":
                self.said.append((";" if kind == "gap" else kind, m[kind]))
            i = m.end()

    def look(self):
        return self.said[self.at] if self.at < len(self.said) else ("", "")

    def take(self, *ops):
        kind, word = self.look()
        if kind in ("op", ";") and (word if kind == "op" else ";") in ops:
            self.at += 1
            return word if kind == "op" else ";"
        return ""

    def whole(self):
        v = self.sums()
        if self.at < len(self.said):
            raise Wrong("something is left over")
        return v

    def sums(self):
        v = self.times()
        while op := self.take("+", "-", "−", "–"):
            v = _add(v, self.times(), 1 if op == "+" else -1)
        return v

    def power(self):
        v = self.one()
        if self.take("^"):
            w = self.power()
            if v.kind != "number" or w.kind != "number" or abs(w.n) > 64 or v.n < 0 and w.n % 1:
                raise Wrong("no such power")
            v = Value(v.n ** w.n)
        return v

    def times(self):
        v = self.power()
        while op := self.take("*", "×", "·", "/", "÷", ":"):
            w = self.power()
            if "date" in (v.kind, w.kind) or w.kind != "number" and op in "/÷:" and w.kind != v.kind:
                raise Wrong("a day cannot be multiplied")
            if op in "*×·":
                v = Value(v.n * w.n, v.kind if v.kind != "number" else w.kind, v.money or w.money)
            else:
                if not w.n:
                    raise Wrong("divided by nothing")
                v = Value(v.n / w.n, "number" if w.kind == v.kind else v.kind, v.money and w.kind == "number" and not w.money)
        return v

    def one(self):
        if self.take("-", "−", "–"):
            v = self.one()
            return Value(-v.n, v.kind, v.money)
        if self.take("("):
            v = self.sums()
            if not self.take(")"):
                raise Wrong("a bracket is open")
            return self._percent(v)
        kind, word = self.look()
        self.at += 1
        if kind == "num":
            n = number(word, self.lang)
            return self._percent(Value(n, money=bool(re.search(r"[.,]\d\d$", word))))
        if kind == "date":
            try:
                return Value(dt.date.fromisoformat(word), "date")
            except ValueError:
                raise Wrong(f"no day: {word}") from None
        if kind == "time":
            h, m = word.split(":")
            return Value(Decimal(int(h) * 60 + int(m)), "time")
        if kind == "name" and _NAMES.get(word.lower()) and self.take("("):
            of = [self.sums()]
            while self.take(";"):
                of.append(self.sums())
            if not self.take(")"):
                raise Wrong("a bracket is open")
            what = _NAMES[word.lower()]
            if what in ("min", "max"):
                return (min if what == "min" else max)(of, key=lambda v: v.n)
            if what == "round":
                return Value(of[0].n.quantize(Decimal(1).scaleb(-int(of[1].n) if len(of) > 1 else 0), ROUND_HALF_UP), of[0].kind)
            if what == "sqrt":
                if of[0].kind != "number" or of[0].n < 0:
                    raise Wrong("no such root")
                return Value(of[0].n.sqrt())
            if what == "abs":
                return Value(abs(of[0].n), of[0].kind, of[0].money)
            v = of[0]
            for w in of[1:]:
                v = _add(v, w, 1)
            return v if what == "sum" else Value(v.n / len(of), v.kind, v.money)
        raise Wrong(f"not a calculation: {word or 'it ends too early'}")

    def _percent(self, v):
        return Value(v.n / 100, v.kind) if self.take("%") else v


def _add(a, b, sign):
    if a.kind == "date" and b.kind == "date":
        if sign > 0:
            raise Wrong("two days cannot be added")
        return Value(Decimal((a.n - b.n).days), "days")
    if a.kind == "date" and b.kind in ("number", "days"):
        return Value(a.n + dt.timedelta(days=sign * int(b.n)), "date")
    if "date" in (a.kind, b.kind):
        raise Wrong("a day and something else")
    if a.kind == "time" and b.kind == "time":
        if sign > 0:
            return Value(a.n + b.n, "span")
        return Value(a.n - b.n + (1440 if a.n < b.n else 0), "span")       # 6:00 - 22:00 is over midnight
    if a.kind == "time":
        return Value((a.n + sign * b.n) % 1440, "time")         # "14:10 + 90" are minutes
    kind = a.kind if a.kind != "number" else b.kind
    return Value(a.n + sign * b.n, kind, a.money or b.money)


def shown(value, lang="de", percent=False) -> str:
    """A result the way people write it: at most two places behind the comma, one for percent."""
    de = lang == "de"
    if value.kind == "date":
        return f"{value.n.day}.{value.n.month}.{value.n.year}" if de else f"{value.n.day} {value.n:%B} {value.n.year}"
    if value.kind == "time":
        return f"{int(value.n) // 60}:{int(value.n) % 60:02d}"
    if value.kind == "days":
        n = _plain(value.n, lang)
        return n + ((" Tag" if n in ("1", "-1") else " Tage") if de else (" day" if n in ("1", "-1") else " days"))
    if value.kind == "span":
        h, m = divmod(int(value.n.to_integral_value(ROUND_HALF_UP)), 60)
        parts = [f"{h} " + (("Stunde" if h == 1 else "Stunden") if de else ("hour" if h == 1 else "hours"))] if h else []
        if m or not h:
            parts.append(f"{m} " + (("Minute" if m == 1 else "Minuten") if de else ("minute" if m == 1 else "minutes")))
        return (" und " if de else " and ").join(parts)
    return _plain(value.n, lang, 1 if percent else 2, value.money and not percent)


def _plain(n, lang, places=2, money=False) -> str:
    n = Decimal(n)
    if n and abs(n) < Decimal("0.01"):
        places = 4
    n = n.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    text = f"{n:,.{places}f}"
    if not (money and places == 2 and n % 1) and "." in text:
        text = text.rstrip("0").rstrip(".")
    if lang in COMMA:
        text = text.translate({ord(","): ".", ord("."): ","})
    return "0" if text in ("-0", "") else text


def worked_out(expr, lang="de", percent=False) -> str:
    """The result of one calculation, written for people. Raises Wrong."""
    try:
        v = _Reader(expr.replace("=", ""), lang).whole()
    except (DivisionByZero, InvalidOperation, OverflowError) as e:
        raise Wrong(str(e)) from None
    if percent and v.kind == "number" and abs(v.n) <= 1 and "/" in expr and not re.search(r"100|%", expr):
        v = Value(v.n * 100)                    # "{{6/9}} %"
    return shown(v, lang, percent)


# ================================================================ the figures of a text

_FIGURE = re.compile(r"\d+(?:[.,:\u202f\u00a0' /-]?\d+)*")
_WORDS = {w: str(n) for n, ws in enumerate((
    "drei three", "vier four", "fünf fuenf five", "sechs six", "sieben seven", "acht eight", "neun nine", "zehn ten", "elf eleven", "zwölf zwoelf twelve",
    "dreizehn thirteen", "vierzehn fourteen", "fünfzehn fifteen", "sechzehn sixteen", "siebzehn seventeen", "achtzehn eighteen", "neunzehn nineteen", "zwanzig twenty"), 3) for w in ws.split()}
_WORD = re.compile(r"\b(" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")\b", re.I)


_THOUSANDS = re.compile(r"[1-9]\d{0,2}(?:([.,'\u202f\u00a0])\d{3})(?:\1\d{3})*(?:[.,]\d{1,2})?")


def figures(text) -> set:
    """Every figure of a text in the ways it may be said again: 1.249,50 is 1249 as well, 24.12.2026 is 24, 12 and 2026."""
    out = set()
    for n in re.findall(r"\d+(?:[.,:\u202f\u00a0'/-]\d+)*", text or ""):
        flat = re.sub(r"\D", "", n)
        out |= {flat.lstrip("0") or "0", re.sub(r"\D", "", re.sub(r"[.,]\d{1,2}$", "", n)).lstrip("0") or "0"}
        if not _THOUSANDS.fullmatch(n):                         # (19.770,62 is no 19: "19 customers paid 19,770.62" was said, and there were 9)
            out |= {x.lstrip("0") or "0" for x in re.findall(r"\d+", n)}
        if m := re.fullmatch(r"(\d+)[.,](\d*?)0+", n):
            out.add((m[1] + m[2]).lstrip("0") or "0")           # 84,50 may be said as 84,5
    for n in re.findall(r"\d+(?: \d{3})+(?!\d)", text or ""):
        out.add(re.sub(r"\D", "", n))
    return out | {_WORDS[w.lower()] for w in _WORD.findall(text or "")}


def strange(said, known) -> str:
    """The first figure in a sentence that is not among the known ones; "" when all are. Small words count too ("fünf Artikel")."""
    for n in re.findall(r"\d+(?:[.,:\u202f\u00a0'/-]\d+)*", said):
        flat, whole = re.sub(r"\D", "", n).lstrip("0") or "0", re.fullmatch(r"(\d+)[.,]0+", n)
        a_day = re.search(r"[:/-]|\d\.\d{1,2}\.", n) and {x.lstrip("0") or "0" for x in re.findall(r"\d+", n)} <= known          # 24.12.2026, 15:30
        if flat not in known | {"0", "1"} and not a_day and not (whole and whole[1] in known):
            return n
    return next((w for w in _WORD.findall(said) if _WORDS[w.lower()] not in known), "")


_BRACES = re.compile(r"\{\{(.{1,400}?)\}\}", re.S)
_TWICE = re.compile(r"\b(Tage?|Stunden?|Minuten?|days?|hours?|minutes?)((?: und | and )?)\s+(?:Tagen?|Stunden?|Minuten?|days?|hours?|minutes?)\b", re.I)


def filled(text, lang="de", known=None) -> tuple:
    """(the text with every {{calculation}} worked out, what is wrong or ""). known: the figures it may be made of (None: any)."""
    fault = []

    def one(m):
        try:
            if known is not None:
                odd = [n for n in re.findall(r"\d[\d.,:'-]*", m[1]) if strange(n, known | ALWAYS)]
                if odd:
                    raise Wrong(f"{odd[0].strip('.,')} stands nowhere")
            return worked_out(m[1], lang, bool(re.match(r"\s*(?:%|Prozent|percent)", text[m.end():], re.I)))
        except Wrong as e:
            fault.append(f"{{{{{m[1]}}}}}: {e}")
            return ""
    # ("{{10.000.000/100.000}} = {{10.000.000/100.000}}" came out as "100 = 100")
    text = re.sub(r"\{\{([^{}]+)\}\}(\s*=\s*)\{\{\s*\1\s*\}\}", lambda m: m[1].strip().replace("*", " × ").replace("/", " ÷ ") + m[2] + "{{" + m[1] + "}}", text)
    out = _BRACES.sub(one, text)
    if "{{" in out or "}}" in out:
        fault.append("braces left open")
    return _TWICE.sub(lambda m: m[1], out) if out != text else out, fault[0] if fault else ""


# Said to a model wherever it answers something. "Never in your head" alone does not help: it needs the other way shown.
HOW = ("Never count or calculate in your head. Where a number has to be worked out, write the calculation in double braces with the figures as they stand there, and the program puts in the result: "
       "{{6/9*100}} %, {{84.50+39.90}} €, {{sqrt(144)}}, {{15:30-14:10}} (gives \"1 hour and 20 minutes\"), {{2027-01-08-2026-12-23}} (gives \"16 days\").")
def again(fault) -> str:
    """What the model is told when a figure of its answer is not borne out."""
    return (f"This does not hold: {fault}. A figure has to stand in the text, or be a calculation in double braces made of figures that stand there, like {{{{6/9*100}}}} %, so that the program works it out. "
            "Answer again so, in the same language. If the figures for it are not there, say what is there instead.")


def checked(pieces, lang="de", known=None, box=None, must=False):
    """The answer as it comes, a sentence at a time: calculations filled in, and a sentence with a figure that stands nowhere kept
    back (known: the figures that do; None: not checked). The first fault ends it when nothing was said yet, so that the model can be
    asked again; later such a sentence is only left out. box: gets "faults" and, as the model wrote it, "whole". must: what is asked for has to be
    worked out ("how much do I save"), so an answer with figures and no calculation is one done in the head."""
    held, said = "", False
    box = box if box is not None else {}
    faults = box.setdefault("faults", [])
    box["whole"] = ""
    if must:
        whole = "".join(pieces)
        if "{{" not in whole and re.search(r"\d", whole):
            box["whole"] = whole
            faults.append("what they ask for has to be worked out, and there is no calculation in the answer")
            return
        pieces = iter([whole])

    def sentence(s):
        if said and "{{" in s and not re.search(r"[^\W\d_]{4,}", _BRACES.sub("", s)):
            return ""                           # a calculation all by itself behind the answer: it is in there already
        out, fault = filled(s, lang, known)
        if not fault and known is not None:
            odd = strange(_BRACES.sub(" ", s), known)
            fault = f"number: {odd}" if odd else ""
        if fault:
            faults.append(fault)
        return "" if fault else out
    for piece in pieces:
        held += piece
        box["whole"] += piece
        while True:
            end = next((m.end() for m in re.finditer(r"(?<!\d)[.!?:][\"”“»)]?(?=\s)|\d[.!?](?=\s+[A-ZÄÖÜ][a-zäöü]+ [a-zäöü])|\n+", held) if held[:m.end()].count("{{") == held[:m.end()].count("}}")), 0)
            if not end:
                break
            out, held = sentence(held[:end]), held[end:]
            if out:
                yield out
                said = said or bool(out.strip())
            elif faults and not said:
                box["whole"] += "".join(pieces)         # (to its end, so that the model is free for the next question)
                return
    if held:
        out = sentence(held)
        if out:
            yield out


# ================================================================ a sum that was said

_SMALL = "null ein|eins|one|a zwei|two drei|three vier|four fünf|fuenf|five sechs|six sieben|seven acht|eight neun|nine zehn|ten elf|eleven zwölf|zwoelf|twelve".split()
_SAID = {w: i for i, ws in enumerate(_SMALL) for w in ws.split("|") if w != "a"}
_N = r"(?:\d[\d.,]*\d|\d|" + "|".join(sorted(_SAID, key=len, reverse=True)) + r")"
_OPS = (("*", r"mal|times|multipliziert mit|multiplied by|x|\*|×"), ("/", r"geteilt durch|durch|dividiert durch|divided by|over|/|÷|:"), ("+", r"plus|und|and|\+"), ("-", r"minus|weniger|less|-|−"), ("^", r"hoch|to the power of|\^"))
_ROOT = r"(?:(?:die |the )?(?:quadrat)?(?:wurzel|square root) (?:aus|von|of) )"
_T = rf"(?:{_ROOT}?{_N})"
_ASKS = (r"(?:(?:sag mal|hey|also|und|ja|bitte|kannst du mir (?:mal )?sagen|weißt du|can you tell me|please)[, ]+)*"
         r"(?:(?:was|wie ?viel|what|how much)\s*(?:ist|sind|ergibt|ergeben|macht|machen|gibt|wären|wäre|is|are|makes?|'s)(?:\s+(?:denn|eigentlich|noch ?mal|mal))?|what's|"
         r"(?:(?:be)?rechne|calculate|work out)(?:\s+(?:mir|mal|bitte|doch|me|aus))*(?:,?\s+(?:was|wie ?viel|what|how much))?)\s+")
_BEHIND = r"(?:\s+(?:aus|sind|ist|ergibt|ergeben|macht|machen|gibt|is|are|makes?))?"
_LARGE = {"tausend": 3, "thousand": 3, "million": 6, "millionen": 6, "millions": 6, "mio": 6, "milliarde": 9, "milliarden": 9, "mrd": 9, "billion": 9, "billions": 9}
_SHARE = re.compile(rf"{_ASKS}({_N})\s*(%|prozent|percent)\s+(?:von|of)\s+({_N})(?:\s*(€|euro|dollar|\$|kilo|kg|meter|liter|gramm))?{_BEHIND}", re.I)
_CHAIN = re.compile(rf"{_ASKS}({_T}(?:\s*(?:{'|'.join(p for _, p in _OPS)})\s*{_T})+|{_ROOT}{_N}){_BEHIND}", re.I)


def asked(said, lang="de") -> str:
    """The answer to a plain sum that was asked for in words, "" when it is something else. No model has to be asked for it."""
    t = " ".join((said or "").split()).strip(" .?!")
    num = lambda w: str(_SAID.get(w.lower(), w))
    of = "von" if lang == "de" else "of"
    try:
        # "10 Millionen", "10tausend", "2,5 Mio.": written out ("billion" is a thousand times more in German)
        t = re.sub(rf"\b(\d[\d.,]*|{'|'.join(sorted(_SAID, key=len, reverse=True))})\s*({'|'.join(sorted(_LARGE, key=len, reverse=True))})\b\.?",
                   lambda m: format((number(num(m[1]), lang) * 10 ** (_LARGE[m[2].lower()] + 3 * (lang == "de" and m[2].lower() == "billion"))).normalize(), "f").replace(".", "," if lang in COMMA else "."),
                   t, flags=re.I)
        if m := _SHARE.fullmatch(t):
            a, b, unit = num(m[1]), num(m[3]), f" {m[4]}" if m[4] else ""
            r = shown(_Reader(f"({b})*({a})/100", lang).whole(), lang)
            return f"{_plain(number(a, lang), lang)} {'Prozent' if lang == 'de' else 'percent'} {of} {_plain(number(b, lang), lang)}{unit} {'sind' if lang == 'de' else 'is'} {r}{unit}."
        if m := _CHAIN.fullmatch(t):
            expr = " " + re.sub(rf"\b({'|'.join(_SAID)})\b", lambda w: num(w[0]), m[1], flags=re.I) + " "
            expr = re.sub(rf"{_ROOT}(\d[\d.,]*)", r"sqrt(\1)", expr, flags=re.I)
            for sign, words in _OPS:
                expr = re.sub(rf"(?<=[\d\s)])\s*(?:{words})\s*(?=\d|sqrt)", f" {sign} ", expr, flags=re.I)
            v = _Reader(expr, lang).whole()
            show = re.sub(r"\d[\d.,]*", lambda n: _plain(number(n[0], lang), lang), expr.strip()).replace("*", "×").replace(" / ", " ÷ ").replace(" ^ ", " hoch " if lang == "de" else " to the power of ")
            show = re.sub(r"sqrt\(([\d.,]+)\)", r"√\1", show)
            return f"{show} = {shown(v, lang)}"
    except Wrong:
        pass
    return ""


# ================================================================ counting and adding up what stands on a page

COUNTS = re.compile(r"\b(?:wie ?viele?[nmrs]?|anzahl|zählt?|zähle?n?|zählst|(?:durch|ab|nach|zusammen)(?:zu)?zählen|wie ?oft|how many|how often|number of|count)\b", re.I)
ADDS = re.compile(r"\b(?:zusammen(?!fass)|insgesamt|gesamt\w*|summe|summiere?|addiere?|zusammenrechnen|durchschnitt\w*|im schnitt|together|total|sum|altogether|add up|average|mean)\b"
                  r"|\bwhat\b.{0,60}\b(?:comes?|amounts?) to\b(?=\W*$|\s+(?:in|and|altogether|for)\b)|\bwas\b.{0,60}\b(?:ergeben|ergibt|ausmachen)\b", re.I)


WORKED = re.compile(r"\bprozent\b|\bpercent\b|\bunterschied\b|\bdifferen[zc]e?\b|\bspar\w*|\bsave\b|\bwie ?viel (?:mehr|weniger|\w{3,}er)\b|\bhow much (?:more|less|\w{3,}er)\b|\bum wie ?viel\b|\bwie viele? (?:tage|wochen|stunden|minuten)\b.{0,30}\b(?:noch|bis)\b|"
                    r"\bhow many (?:days|weeks|hours|minutes)\b.{0,30}\b(?:left|until|till)\b", re.I)


def what_of(said) -> str:
    """What there are several of: "Ja, den zweiten Artikel vom Spiegel, bitte" -> "Artikel vom Spiegel"."""
    m = _NTH.search(said or "")
    rest = said[m.start("what"):] if m else ""
    rest = re.split(r"[,;.!?]\s|\s(?:und|and)\s(?:dann|then|lies|fass|sag|öffne|schreib|schick|read|sum|tell|open|write|send)\b", rest)[0]
    if re.match(r"(?:in|aus|von|on|of|in) (?:der|dieser|the|this|unserer) (?:liste|seite|reihe|list|page|row)\b|(?:bitte|please|von oben|von unten)?\W*$", rest, re.I):
        return "entries of the list"
    return re.sub(r"(?:\s+(?:bitte|mal|an|auf|öffnen|aufmachen|anklicken|nehmen|zeigen|vorlesen|lesen|please|haben|in der liste|von oben))+\W*$", "", rest.strip(" .!?,"), flags=re.I)


SHARE = re.compile(r"\bprozent\w*\b|\bpercent\w*\b|%|\banteil\w*\b|\bshare of\b", re.I)
_ORDINALS = {"erst": 1, "zweit": 2, "dritt": 3, "viert": 4, "fünft": 5, "sechst": 6, "siebt": 7, "siebent": 7, "acht": 8, "neunt": 9, "zehnt": 10, "elft": 11, "zwölft": 12,
             "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
_NTH = re.compile(r"\b(?:(?P<word>" + "|".join(sorted(_ORDINALS, key=len, reverse=True)) + r")(?:e[nmrs]?)?|(?P<n>\d{1,2})(?:\.|st|nd|rd|th))(?=\s+(?P<what>[\w-]+))(?!\s+(?:(?:januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember|jan|feb|"
                  r"january|february|march|may|june|july|october|december|mal|male|time|weihnachts\w*|feiertag|advent|hälfte|halbjahr|quartal|stock|etage|welt\w*|half|quarter|floor|halbzeit)\b|\d))", re.I)


def nth(said) -> int:
    """The second, the 3rd of something, as a number; 0 when they do not pick one that way. The first one a model sees by itself, a date is none."""
    m = _NTH.search(said or "")
    n = (_ORDINALS[m["word"].lower()] if m["word"] else int(m["n"])) if m else 0
    return n if n > 1 or m and m["word"] and re.search(r"\bvon\b|\bvom\b|\bfrom\b|\bby\b|\bof\b", said, re.I) else 0


@dataclass
class Tally:
    op: str
    n: object                                   # how many, or the sum
    lines: list = field(default_factory=list)   # (page title, the line)
    parts: dict = field(default_factory=dict)   # "Januar": 4, when the question names parts
    stands: str = ""                            # the page itself says it: no counting was needed
    missing: str = ""                           # what is on no page seen yet
    lang: str = "de"
    unit: str = ""                              # "€", when it is a sum of money
    how: str = ""                               # the calculation, or "9 of 34"
    off: int = 0                                # so many of those that were counted are cancelled
    left: int = 0                               # so many more would be meant, and were left out because they are cancelled
    more: str = ""                              # "page 1 of 13": only a part of the list is here
    many: int = 0                               # how many entries went into the sum, when that was asked for as well
    sure: bool = False                          # none at all, and that is certain: every name asked for is in the table

    @property
    def good(self) -> bool:
        """Can it be said? That there are none of them may also mean that they were not found."""
        return not self.stands and (bool(self.n) or self.sure)

    def figure(self) -> str:
        """The number as it is said, with what it is measured in."""
        n = _say(self.n, self.lang, self.unit == "%")
        if self.lang != "de" and self.unit in ("$", "€", "£") and re.fullmatch(r"-?[\d.,]+", n):
            return ("-" if n[0] == "-" else "") + self.unit + n.lstrip("-")
        return n + (f" {self.unit}" if self.unit and not re.search(r"[a-z]", n) else "")

    def told(self) -> str:
        """For the model that puts it into a sentence."""
        if self.stands:
            return ""
        what = {"count": "Counted", "sum": "Added up", "average": "The average, worked out", "share": f"Counted, {self.how}: that is", "most": "The highest, looked up", "least": "The lowest, looked up"}.get(self.op, f"Worked out, {self.how} =")
        by = "; ".join(f"{k}: {_say(v, self.lang)}" for k, v in self.parts.items()) if len(self.parts) > 1 else ""
        if self.op in ("most", "least"):
            by = "in: " + " / ".join(ln[:120] for _, ln in self.lines[:3])
        return ((f"Counted by the program: there are {self.many} of them. " if self.many else "")
                + f"{what} by the program, exact, to be said just so: {self.figure()}" + (". Say both numbers" if self.many else "") + (f" ({by})" if by else "")
                + (f". Of these {self.off} {'entry is' if self.off == 1 else 'entries are'} cancelled: say that too" if self.off else "") + (f". {self.left} more that are cancelled were left out: say that too" if self.left else "") + (f". This is only the part of the list on this page ({self.more}), and more pages follow: say that too" if self.more else "")
                + (". These: " + " | ".join(ln[:60] for _, ln in self.lines[:12]) if self.op == "count" and self.lines and not self.more else ""))

    def known(self) -> set:
        return figures(" ".join([_say(self.n, self.lang, self.unit == "%"), self.how, str(self.many or ""), str(self.off or ""), str(self.left or ""), self.more, *(ln for _, ln in self.lines if self.op in ("most", "least")), *(_say(v, self.lang) for v in self.parts.values())]))

    def holds(self, said) -> bool:
        """Does a sentence say this very number, and first of all numbers?"""
        n = _say(self.n, self.lang, self.unit == "%")
        if self.many and [x for x in re.findall(r"\d[\d.,]*\d|\d", said) if _even(x) != _even(n)] not in ([str(self.many)], []):
            return False                        # ("19 customers paid 19,770.62": seen, and there were 9)
        if self.op != "count":                  # the calculation may be told with it: "9 × 3 + 4 = 31"
            return any(_even(x) == _even(n) for x in re.findall(r"\d[\d.,]*\d|\d", said)) or n in said or _even(n) in {_WORDS.get(w.lower()) for w in re.findall(r"\w+", said)}
        first = re.search(r"\d[\d.,]*\d|\d|" + _WORD.pattern + r"|\b(?:kein\w*|no|none|null|zero|nichts|nothing|zwei|two" + ("|eine?[nmrs]?|one|a|an" if n == "1" else "") + r")\b", said, re.I)
        if first is None:
            return False
        first = first[0]
        small = {"0": r"kein\w*|no|none|null|zero|nichts|nothing|0", "1": r"ein\w*|one|1", "2": r"zwei|two|2"}.get(n)
        if small:
            return bool(re.fullmatch(small, first, re.I))
        return first.strip(".,") == n or _WORDS.get(first.lower()) == n or _even(first) == _even(n)

    def plainly(self) -> str:
        """The sentence when no model finds one."""
        n, de = self.figure(), self.lang == "de"
        one = n == "1"
        if self.op in ("most", "least"):
            text = f"{n}: {' / '.join(ln for _, ln in self.lines[:2])}"
        elif self.op == "share":
            text = f"Das sind {n}, nämlich {self.how.replace(' of ', ' von ')}." if de else f"That is {n}, {self.how}."
        elif de:
            text = {"count": f"Es {'ist' if one else 'sind'} {n}.", "sum": f"Zusammen sind es {n}.", "average": f"Im Durchschnitt sind es {n}."}.get(self.op, f"Das {'ist' if one else 'sind'} {n}.")
        else:
            text = {"count": f"There {'is' if one else 'are'} {n}.", "sum": f"That is {n} altogether.", "average": f"That is {n} on average."}.get(self.op, f"That is {n}.")
        return self.whole(text)

    def whole(self, said) -> str:
        """A sentence with the number, and what has to be known with it: how many are cancelled, that the list goes on. A model
        that was told to say it leaves it out now and then, and then a right sum is a wrong answer."""
        de, text, few = self.lang == "de", said.rstrip(), {"zwei": "2", "two": "2", "eine": "1", "einer": "1", "eines": "1", "ein": "1", "one": "1"}
        has = lambda n: re.search(OFF.pattern + r"|storno|cancel", said, re.I) and any(_even(x) == str(n) or {**_WORDS, **few}.get(x.lower()) == str(n) for x in re.findall(r"\w+", said))
        if self.many and str(self.many) not in {{**_WORDS, **few}.get(x.lower(), x) for x in re.findall(r"\d[\d.,]*\d|\w+", said)}:        # (the 2 of 2,042.17 is none)
            text += f" Es {'ist einer' if self.many == 1 else f'sind {self.many}'}." if de else f" There {'is one' if self.many == 1 else f'are {self.many}'}."
        if self.off and not has(self.off):
            of = self.op == "count"             # (of a sum of hours: the entries, not the hours)
            text += (f" Davon {'ist' if self.off == 1 else 'sind'} {self.off}{'' if of else ' Eintrag' if self.off == 1 else ' Einträge'} abgesagt oder storniert." if de else
                     f" {self.off} {'of them' if of else 'entry in it' if self.off == 1 else 'entries in it'} {'is' if self.off == 1 else 'are'} cancelled.")
        if self.left and not has(self.left):
            text += f" {self.left} weitere {'ist' if self.left == 1 else 'sind'} abgesagt oder storniert und nicht mitgerechnet." if de else f" {self.left} more {'is' if self.left == 1 else 'are'} cancelled and left out."
        if self.more and not re.search(r"\b(?:seiten?|pages?)\b", said, re.I):
            text += f" Das gilt nur für diese Seite der Liste ({self.more.replace(' of ', ' von ')})." if de else f" That is only this page of the list ({self.more})."
        rest = text[len(said.rstrip()):]
        return said.rstrip() + ("." if rest and said.rstrip()[-1:].isalnum() else "") + rest


def _even(n) -> str:
    return re.sub(r"[.,]00?$|(?<=[.,]\d)0$", "", str(n).strip(".,"))


def _say(n, lang, percent=False):
    return shown(n, lang, percent) if isinstance(n, Value) else str(n)


MAY = re.compile(r"\bwie ?viele?[nmrs]?\b|\bhow (?:many|much)\b|\b(?:am meisten|am wenigsten|höchste\w*|größte\w*|grösste\w*|niedrigste\w*|kleinste\w*|längste\w*|kürzeste\w*|most|least|highest|biggest|largest|lowest|smallest|longest|shortest)\b|\bwie lange\b|\bhow long\b", re.I)


HIGHEST = re.compile(r"\b(?:teuerste|höchste|größte|meiste|längste|schwerste|priciest|highest|biggest|largest|longest|heaviest|most expensive|the most)[nmrs]?\b", re.I)
LOWEST = re.compile(r"\b(?:billigste|günstigste|preiswerteste|niedrigste|geringste|kleinste|wenigste|kürzeste|leichteste|cheapest|lowest|smallest|fewest|shortest|lightest|least expensive|the least)[nmrs]?\b", re.I)


def extreme(ask, task, pages, lang="de"):
    """Which row of a table a task means with "the most expensive one": a Tally with that row, or None. The model only names the
    column (and which rows count at all); the figures are compared here."""
    import reckon_rows
    high = HIGHEST.search(task) is not None
    if high == (LOWEST.search(task) is not None) or not any(reckon_rows.tables(text, title) for title, text in pages):
        return None
    op = "most" if high else "least"
    plan = planned(ask, task, pages)
    return _from_tables({**plan, "missing": ""}, op, task, pages, " ".join(str(plan.get("unit") or "").split())[:12], lang) if plan else None


# "Sum up this page": told in short, nothing is added. "Sum up column C", "sum up the hours" is adding.
_IN_SHORT = re.compile(r"\bsum(?:s|med|ming)?\s+(?:\w+\s+){0,3}?up\b(?!.*\b(?:columns?|rows?|cells?|numbers?|figures?|amounts?|values?|prices?|costs?|hours?|minutes?|days?|points?|sales|revenues?|expenses|payments?|"
                       r"invoices?|bills?|offers?|orders?|totals?|euros?|dollars?|pounds?|[a-z]\d+)\b)|\bsummar\w*", re.I | re.S)


def may(question) -> bool:
    """May something have to be counted or worked out for it? What it is, the model says (PLAN)."""
    q = _IN_SHORT.sub(" ", question or "")
    return any(p.search(q) for p in (COUNTS, ADDS, WORKED, SHARE, MAY)) and not re.search(r"\bfass\w*\b", q, re.I)


PLAN = """Someone asks about a page. A program does all the counting and calculating; you only tell it what is to be done, never a result.
do:
"read": the page says the answer itself, or nothing has to be counted or worked out ("what does it cost?", "how long is the film?").
"count": how many entries, things, people or days there are.
"add": figures of several entries are added up: amounts, hours, points, sizes. "How many hours did I work?" over a list of hours is "add", "on how many days did I work?" is "count".
"average", "most", "least": the average, the highest or the lowest of such figures ("who owes the most?").
"share": which part of the entries it is, in percent ("what percentage of the orders is paid?").
"calculate": the answer follows from a few figures on the page or in the question: a difference ("how much cheaper …?", "how much do I save?"), a multiple, points from wins, a percentage of two figures, how long something takes, a sum of a few things they name.
calculation: only for "calculate": the whole calculation with the figures as they stand on the page, without words, units or a result: 681-198 or 9*3+4*1 or 8/(8+1+7)*100 or 14:31-08:44 or 3*8,99. Else empty.
column: for "add", "average", "most" and "least" the name of the column with the figures, when it is a table. Else empty.
where: which entries count, as conditions on the columns of a table (several values for one column: any of them), each value written as it stands in the table, whatever language they ask in. Empty when all count or when there is no table.
unit: what the result is measured in, as short as it is there: €, $, MB, Punkte, km, %. Empty when it only counts something.
missing: what they name themselves that is not on this page (another month, another person's list), in a few words. Else empty."""
_WHERE = {"type": "object", "properties": {"column": {"type": "string"}, "how": {"type": "string", "enum": ["is", "is not", "contains", "more than", "at least", "less than", "at most"]}, "value": {"type": "string"}},
          "required": ["column", "how", "value"], "additionalProperties": False}
PLAN_SCHEMA = {"type": "object", "properties": {"do": {"type": "string", "enum": ["read", "count", "add", "average", "most", "least", "share", "calculate"]}, "calculation": {"type": "string"}, "column": {"type": "string"},
                                                "where": {"type": "array", "items": _WHERE, "maxItems": 4}, "unit": {"type": "string"}, "missing": {"type": "string"}},
               "required": ["do", "calculation", "column", "where", "unit", "missing"], "additionalProperties": False}
_PAGED = re.compile(r"\b(?:seite|page)\s+(\d+)\s+(?:von|of|/)\s+(\d+)\b", re.I)


def planned(ask, question, pages) -> dict:
    """What the program is to do: the model's plan, {} when there is no usable one."""
    import reckon_rows
    said = []
    for title, text in pages[-3:]:
        said.append(f"=== {title}")
        said += [reckon_rows.described(t) for t in reckon_rows.tables(text)[:3]]
        said.append(_beginning(text, 9000 // min(3, len(pages))))
    r = ask(PLAN, "\n".join(said) + f"\n\nThey ask: {question}", PLAN_SCHEMA, 260)
    return r if isinstance(r, dict) and r.get("do") else {}


def _beginning(text, most) -> str:
    text = "\n".join(ln for ln in (" ".join(x.split()) for x in (text or "").splitlines()) if ln)
    return text if len(text) <= most else text[:most].rpartition("\n")[0] + "\n(and so on)"


# ---------------------------------------------------------------- which day a line of a month's page belongs to
_STEMS = {"jan": 1, "jän": 1, "feb": 2, "mär": 3, "mrz": 3, "mar": 3, "apr": 4, "mai": 5, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dez": 12, "dec": 12}
_MONTH = (r"(?:januar[y]?|jänner|jan|februar[y]?|feb|märz|mär|mrz|march|mar|april|apr|mai|may|june|juni|jun|july|juli|jul|august|aug|september|sept|sep|"
          r"oktober|october|okt|oct|november|nov|dezember|december|dez|dec)")
_OVER = re.compile(rf"^({_MONTH})\.?(?:\s+\d{{4}})?$", re.I)
_DAY = re.compile(rf"^(?:(?:mo|di|mi|do|fr|sa|so|mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?(?:(\d{{1,2}})\.?(?:\s*({_MONTH})\.?)?|({_MONTH})\.?\s+(\d{{1,2}}))(?:,?\s+\d{{4}})?$", re.I)
_ENGLISH = "January February March April May June July August September October November December".split()


def days_of(lines, whole=None) -> dict:
    """{line: (month, day)} for what stands under the days of a month's page: 28, 29, 30, 31, 1, 2 … one after the other,
    each with its entries below. The page of January also shows the first days of February, and the page of February has
    them again: with its day an entry is one entry, however often it is seen. {} where the days do not run like that.
    whole: a set that gets the months whose days all stand there."""
    out, start = {}, 0
    while start < len(lines):
        end = next((i for i in range(start, len(lines)) if lines[i][0] != lines[start][0]), len(lines))
        over = next((_STEMS[m[1][:3].lower()] for i in range(start, end) if (m := _OVER.match(lines[i][1]))), 0)
        heads = [(i, int(m[1] or m[4]), _STEMS[(m[2] or m[3])[:3].lower()] if m[2] or m[3] else 0) for i in range(start, end) if (m := _DAY.match(lines[i][1])) and 1 <= int(m[1] or m[4]) <= 31]
        while heads:
            run, k = [heads[0]], 1
            while k < len(heads):               # (a number between them that is no day: that of the week)
                at = next((j for j in range(k, min(k + 2, len(heads))) if heads[j][1] == run[-1][1] + 1 or heads[j][1] == 1 and run[-1][1] >= 28), None)
                if at is None:
                    break
                run.append(heads[at])
                k = at + 1
            heads = [h for h in heads if h[0] > run[-1][0]] if len(run) > 1 else heads[1:]
            if len(run) < 20:
                continue
            turns, n = [], 0                    # how many months after the first day's month
            for j, h in enumerate(run):
                n += j > 0 and h[1] == 1
                turns.append(n)
            first = {(h[2] - t - 1) % 12 for h, t in zip(run, turns) if h[2]} or ({(over - turns[next((j for j, h in enumerate(run) if h[1] == 1), 0)] - 1) % 12} if over else set())
            if len(first) != 1:
                continue
            first = first.pop()
            if whole is not None:
                there = {}
                for h, t in zip(run, turns):
                    there.setdefault((first + t) % 12 + 1, set()).add(h[1])
                whole |= {m for m, had in there.items() if len(had) >= 28}
            for j, (h, t) in enumerate(zip(run, turns)):
                for i in range(h[0] + 1, run[j + 1][0] if j + 1 < len(run) else min(end, h[0] + 7)):
                    out[i] = ((first + t) % 12 + 1, h[1])
        start = end
    return out


def _day(day) -> str:
    return f"{day[1]} {_ENGLISH[day[0] - 1]}"


def months_asked(question) -> dict:
    """{month: its name as they said it} when they ask for whole months ("im Januar und Februar", "from March to May")."""
    named = [(m.start(), m[0], _STEMS[m[0][:3].lower()]) for m in re.finditer(rf"\b{_MONTH}\b", question or "", re.I) if m[0].lower() not in ("may", "mar", "mai", "march", "jan", "sep", "dec") or m[0][0].isupper()]
    if not named or re.search(r"\b(?:außer|ohne|nicht|kein\w*|nach|vor|ab|seit|except|without|not|after|before|since)\b", question, re.I) \
            or any(re.search(r"\d\.?\s*$", question[:at]) or re.match(r"\s+\d{1,2}\b(?!\d)", question[at + len(name):]) for at, name, _ in named):         # "am 3. Januar": one day of it
        return {}
    out = {n: name for _, name, n in named}
    if len(named) == 2 and re.search(r"\b(?:bis|to|until|till|through)\b", question[named[0][0]:named[1][0]], re.I):
        n = named[0][2]
        while n != named[1][2]:
            n = n % 12 + 1
            out.setdefault(n, _ENGLISH[n - 1])
    return out


TALLY = """Someone wants to know how many there are of something on a page, or a sum. You point at the lines, a program does the counting and adding.
stands: the line that says the asked number itself already ("14 results", "Total 1,249 €"); empty when none does.
words: the words a line must have to count, exactly as they stand in the lines: the place, the state, the name they ask for (["Berlin", "paid"]). Empty when every entry counts.
{form}
missing: what they ask for that is on none of these pages (another month, the next page of the list), in a few words; empty when all is there.
Only entries count: no heading of the table, no line with its total. What was cancelled, crossed out or belongs to something else does not count, unless they ask for it."""
_LINES = "lines: the number of every line that counts, each thing once: the line with its name{value}. All of them, to the last one."
_VALUE = ", or, when it stands in a line of its own, the line with its amount"
_WITH = ("things: every thing that counts, one after the other: line = the number of its line{value}; when = its day or date, with the month, read from the lines before it (a month page also shows days of the "
         "month before and after); part = which part of the question it belongs to ({parts}), or empty.")


_MONEY = {"€": r"€|\beur(?:os?)?\b", "$": r"\$|\busd\b|\bdollars?\b", "£": r"£|\bgbp\b|\bpounds?\b"}


def _measured(plan, question, pages) -> str:
    """What a result is measured in, as the plan says; money only where the page or the question names it: over a column "Revenue"
    with bare numbers a model says "€" all the same."""
    unit = " ".join(str(plan.get("unit") or "").split())[:12]
    named = next((p for p in _MONEY.values() if re.search(p, unit, re.I)), None)
    return unit if named is None or any(re.search(named, t, re.I) for t in (question, *(x for page in pages for x in page if x))) else ""


def tally(ask, question, pages, lang="de", op=""):
    """Counts, adds up or works out what a question asks for. pages: [(title, text)]; ask(system, user, schema, max_tokens) -> dict.
    None when there is nothing to be done, or no model could tell what."""
    unit = ""
    if op == "entries":                         # which ones they are is asked for, and that is nothing to be calculated
        plan = {**planned(ask, question, pages), "do": "count"}
        found = _from_tables(plan, "count", question, pages, "", lang) if plan.get("where") else None
        if found is not None and found.n:
            return found
        op = "count"
    if not op:
        plan = planned(ask, question, pages)
        op, unit = {"add": "sum"}.get(plan.get("do"), plan.get("do") or ""), _measured(plan, question, pages)
        if op == "count" and _BOTH.search(question):            # of two questions the plan took the first one, and the second went without an answer
            second = planned(ask, question + _SUM_TOO, pages)
            if second.get("do") in ("add", "average"):
                plan, op, unit = {**second, "where": second.get("where") or plan.get("where") or []}, {"add": "sum"}.get(second["do"], second["do"]), _measured(second, question, pages)
        if op in ("", "read"):
            return None
        if op == "calculate":
            return _calculated(plan, question, pages, unit, lang)
        if op == "sum" and not plan.get("where") and 2 <= len(re.findall(r"[-+*/]", str(plan.get("calculation") or ""))) + 1 <= 12:
            few = _calculated(plan, question, pages, unit, lang)            # "bread, milk and cheese": it has named those few figures itself
            if few is not None:
                if _BOTH.search(question) and re.fullmatch(r"[^-*/()^:−×÷]+", few.how):
                    few.many = few.how.count("+") + 1
                return few
        found = _from_tables(plan, op, question, pages, unit, lang)
        if found is not None:
            return found
        if op in ("most", "least"):
            return None
        if op == "share":
            return share(ask, question, pages, lang)
    titles = [t for t, _ in pages]
    pages = [(t if titles.count(t) < 2 else f"{t} (page {i})", text) for i, (t, text) in enumerate(pages, 1)]      # a calendar has one name for all its months
    lines = [(title, " ".join(ln.split())) for title, text in pages for ln in (text or "").splitlines() if ln.strip()][:MOST_LINES]
    if not op or not lines:
        return None
    several = len(pages) > 1
    things, stands, words, missing = [], "", [], ""
    days, months = days_of(lines, whole := set()), months_asked(question)
    for at in range(0, min(len(lines), AT_ONCE * MOST_ASKS), AT_ONCE):
        r = _pointed(ask, question, op, lines, at, several, days)
        if r is None:
            return None
        if r["stands"] and not stands and not things and _bears(r["stands"], lines):
            stands = r["stands"]
        words, missing = words or r["words"], r["missing"]
        things += r["things"]
    if stands and (not things or op != "count" or _says(stands, len(things), lang)):
        return Tally(op, None, stands=stands, lang=lang, missing="")
    things = _looked_over(ask, question, lines, things, words, several, days)
    if days:                                    # the day is read by the program, not by the model
        things = [(n, _day(days[n]), months.get(days[n][0], part) if len(months) > 1 else part) if n in days else (n, when, part) for n, when, part in things
                  if n not in days or not months or days[n][0] in months]
        missing = ", ".join(name for n, name in months.items() if n not in whole) if months else missing
    done = _added(op, lines, _once(things, lines), missing, lang)
    if done is not None and len(things) > 1:
        done.left = len(set(_with_words(_in_all(question, lines, {t[0] for t in things}), lines)) & _off(question, lines))
    if done is not None and op != "count":
        done.unit = done.unit or unit
    if done is not None:
        done.more = _more(question, pages)
    if done is not None and op in ("sum", "average") and _BOTH.search(question):
        done.many = len(done.lines)
    return done


def paged(line) -> tuple:
    """"Page 2 of 7": (2, 7); () when the line says nothing of that."""
    m = _PAGED.search(line or "")
    return (int(m[1]), int(m[2])) if m else ()


def _more(question, pages) -> str:
    """"1 of 13", when a list goes on over pages and only this one was seen."""
    seen = {m[1]: m[2] for _, text in pages for m in _PAGED.finditer(text or "")}
    of = max((int(n) for n in seen.values()), default=0)
    return f"{'/'.join(seen)} of {of}" if of > len(seen) else ""


def _calculated(plan, question, pages, unit, lang):
    expr = str(plan.get("calculation") or "").strip().strip("{}= ")
    known = figures(question + "\n" + "\n".join(text for _, text in pages))
    try:
        out, fault = filled("{{" + expr + "}}" + (" %" if unit == "%" else ""), lang, known)
        if fault or not expr or not re.search(r"\d.*[-+*/:^(].*\d", expr):
            return None
        value = _Reader(expr.replace("=", ""), lang).whole()
        if unit == "%" and value.kind == "number" and abs(value.n) <= 1 and "/" in expr and "100" not in expr:
            value = Value(value.n * 100)
    except (Wrong, InvalidOperation, OverflowError):
        return None
    if value.kind == "number" and value.n < 0 and re.search(r"[-−–]", expr):
        value = Value(-value.n, value.kind, value.money)        # "how much dearer": which one it is, the sentence says
    return Tally("calculate", value, how=expr, lang=lang, unit="" if value.kind != "number" else unit, missing=str(plan.get("missing") or "").strip())


_BOTH = re.compile(r"\b(?:wie ?viele|how many)\b.+?\b(?:und|and)\s+(?:auch\s+|also\s+)?(?:was|wie|wieviel|what|how)\b|"                  # "How many are from Köln, and what did they pay?"
                   r"\b(?:was|wie ?viel|wie hoch|what|how much)\b.+?\b(?:und|and)\s+(?:auch\s+|also\s+)?(?:wie ?viele|how many)\s+(?:sind|waren|davon|are|were|of)\b", re.I)       # … and the other way round
_SUM_TOO = "\n(They ask for two things, how many there are and what these come to. The program tells how many by itself: say how the other one is worked out.)"


def _from_tables(plan, op, question, pages, unit, lang):
    import reckon_rows
    found = [t for title, text in pages for t in reckon_rows.tables(text, title)]
    if not found:
        return None
    done = reckon_rows.answer(found, {**plan, "do": {"sum": "add"}.get(op, op)}, lang)
    if done is None:
        return None
    rows = [("", " | ".join(r)) for r in done.rows]
    asked_for = " ".join(str(w.get("value")) for w in plan.get("where") or [])
    off = sum(bool(OFF.search(ln)) for _, ln in rows) if not _OFF_ASKED.search(question) and not OFF.search(asked_for) and op in ("count", "sum", "average") else 0
    more = dict(missing=str(plan.get("missing") or "").strip(), lang=lang, off=off if off < len(rows) else 0, more=_more(question, pages))
    if op in ("sum", "average") and _BOTH.search(question):
        more["many"] = len(rows)
    if op == "count" and not done.n:
        more["sure"] = all((one := reckon_rows.answer(found, {"do": "count", "where": [w]}, lang)) is not None and one.n for w in plan.get("where") or [])
    if op == "share":
        return Tally(op, Value(Decimal(done.n) / done.of * 100), rows, unit="%", how=f"{done.n} of {done.of}", **more)
    return Tally(op, done.n, rows, unit="" if op == "count" else done.unit or unit, **more)


def _pointed(ask, question, op, lines, at, several, days=()):
    value = _VALUE if op != "count" else ""
    text, title = [], None
    for i in range(at, min(len(lines), at + AT_ONCE)):
        if lines[i][0] != title:
            title = lines[i][0]
            text.append(f"=== {title}")
        text.append(f"{i + 1}: " + (f"[{_day(days[i])}] " if i in days else "") + lines[i][1][:160])
    form = _WITH.format(value=value, parts="the month, the person, the shop … they name") if several else _LINES.format(value=value)
    item = {"type": "object", "properties": {"line": {"type": "integer"}, "when": {"type": "string"}, "part": {"type": "string"}}, "required": ["line", "when", "part"], "additionalProperties": False}
    schema = {"type": "object", "properties": {"stands": {"type": "string"}, "words": {"type": "array", "items": {"type": "string"}},
                                               **({"things": {"type": "array", "items": item}} if several else {"lines": {"type": "array", "items": {"type": "integer"}}}), "missing": {"type": "string"}},
              "required": ["stands", "words", "things" if several else "lines", "missing"], "additionalProperties": False}
    r = ask(TALLY.format(form=form), "\n".join(text) + f"\n\nThey ask: {question}", schema, 200 + 40 * AT_ONCE if several else 200 + 6 * AT_ONCE)
    if not isinstance(r, dict):
        return None
    got = r.get("things") if several else [{"line": n} for n in r.get("lines") or []]
    out = []
    for t in got or []:
        n = t.get("line") if isinstance(t, dict) else None
        if isinstance(n, int) and at < n <= min(len(lines), at + AT_ONCE):
            out.append((n - 1, " ".join(str(t.get("when") or "").split()), " ".join(str(t.get("part") or "").split())))
    return {"stands": " ".join(str(r.get("stands") or "").split()), "words": [w for w in (" ".join(str(x).split()) for x in r.get("words") or []) if len(w) > 1 or w in _SIGNS][:4], "missing": " ".join(str(r.get("missing") or "").split()), "things": out}


def _bears(stands, lines) -> bool:
    flat = re.sub(r"\W", "", stands.lower())
    return bool(re.search(r"\d", stands)) and any(flat and (flat in re.sub(r"\W", "", ln.lower())) for _, ln in lines)


def _says(stands, n, lang) -> bool:
    return str(n) in figures(stands)


LOOK_OVER = """Which of these lines count for the question? Go through them one by one.
why: in at most eight words, what the line says about it. when: its day with the month, read from the lines before it, if it has one. counts: true or false."""
OFF = re.compile(r"\b(?:abgesagt\w*|storniert\w*|entfällt|entfallen|ausgefallen|fällt aus|abgebrochen|cancell?ed|called off)\b", re.I)
_OFF_ASKED = re.compile(r"absag|abgesagt|cancel|storn|ausfall|ausgefall|entfall|entfäll", re.I)


_SIGNS = set("?!€$£@★☆⭐✓✔✗❌📎")         # a sign that tells them by itself: "who has asked me something?" is the lines with "?"


def _with_words(words, lines) -> list:
    """The lines that have every one of these words in them, as whole words ("gelesen" is not in "ungelesen")."""
    every = [re.compile(re.escape(w) if w in _SIGNS else r"(?<!\w)" + re.escape(w) + r"(?!\w)", re.I) for w in words]
    return [i for i, (_, ln) in enumerate(lines) if all(p.search(ln) for p in every)] if every else []


def _asked_for(question) -> str:
    """The beginning of the word for what is counted: "Wie viele ungelesene Teambesprechungen" -> "teambesprechung"."""
    m = re.search(r"\b(?:wie ?viele?[nmrs]?|anzahl(?: der)?|how many|number of)\s+((?:\w+\s*){1,4})", question or "", re.I)
    words = m[1].split() if m else []
    noun = next((w for w in words if w[0].isupper() and len(w) > 4), "") or (words[0] if words and len(words[0]) > 4 and m[0][:3].lower() in ("how", "num") else "")
    return noun.lower()[:max(5, len(noun) - 2)]


def _off(question, lines) -> set:
    """The lines that say they are cancelled, unless it is those that they ask for."""
    return set() if _OFF_ASKED.search(question) else {i for i, (_, ln) in enumerate(lines) if OFF.search(ln) and not ln.startswith("|")}


def _in_all(question, lines, pointed) -> list:
    """The words of the question that every one of these lines has."""
    return [w for w in dict.fromkeys(re.findall(r"\w{3,}", question)) if all(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", lines[n][1], re.I) for n in pointed)] if pointed else []


def _heading(words, lines, things) -> set:
    """"Unread" over the unread mails: nothing but the word they are asked for by, so it is the heading and none of them, and neither is what stands above it."""
    asked = re.findall(r"[^\W\d_]+", " ".join(words).lower())
    heads = [i for i, (_, ln) in enumerate(lines) if asked and re.findall(r"[^\W\d_]+", ln.lower()) == asked]
    if len(heads) != 1 or not any(t[0] > heads[0] for t in things):
        return set()
    return set(heads) | {t[0] for t in things if t[0] < heads[0] and not _with_words(words, [lines[t[0]]])}


def _looked_over(ask, question, lines, things, words, several, days=()):
    """Two ways to the same lines: those the model pointed at, and those that have the words it named. Where they differ, the
    line is looked at by itself: nothing is overlooked more easily than the seventh of eight entries that look the same."""
    gone = _off(question, lines)
    things = [t for t in things if t[0] not in gone]
    called = {i for i, (_, ln) in enumerate(lines) if (stem := _asked_for(question)) and stem in ln.lower()}
    if called and 2 * sum(t[0] in called for t in things) >= len(things):          # "How many team meetings": the entries are called just that, so the ones that are not are none
        things = [t for t in things if t[0] in called]
    gone |= _heading(words, lines, things)
    things = [t for t in things if t[0] not in gone]
    pointed = {t[0] for t in things}
    words = [w for w in words if any(_with_words([w], [lines[n]]) for n in pointed)] or words       # ("January" may stand over the page, in none of its lines)
    named = set(_with_words(words, lines)) - gone
    if named and set(words) == {"?"}:               # a line has it or has not: nothing to be judged there
        return sorted([t for t in things if t[0] in named] + [(i, "", "") for i in named - pointed])
    if len(things) > 1:             # what they name themselves and every line it pointed at has ("Emma Stone"): another line that has it too was overlooked
        named |= set(_with_words(_in_all(question, lines, pointed), lines)) - gone
    if not named and 0 < len(lines) <= AT_ONCE:            # no words to go by: the model points once more, asked in another way
        again = _pointed(ask, question + "\n(Go through the lines from the last to the first, and leave none out.)", "count", lines, 0, several, days)
        gone |= _heading((again or {}).get("words") or [], lines, things)
        things = [t for t in things if t[0] not in gone]
        pointed = {t[0] for t in things}
        named = {t[0] for t in (again or {}).get("things") or []} - gone
    if not named:
        return things
    alike = {re.sub(r"\W+", " ", lines[n][1].lower()) for n in pointed | named}
    named |= {i for i, (_, ln) in enumerate(lines) if re.sub(r"\W+", " ", ln.lower()) in alike} - gone - pointed          # the same words cannot count once and not count the next time, unless what stands around them says so
    differ = sorted(pointed ^ named)
    if not differ or len(differ) > 40:
        return things
    listed = "\n".join(f"{i + 1}: {lines[i][1][:160]}" + (f"   ({_day(days[i])})" if i in days else f"   (before it: {' / '.join(ln for _, ln in lines[max(0, i - 3):i])[-140:]})" if i and len(lines[i][1]) < 60 else "") for i in differ)
    item = {"type": "object", "properties": {"line": {"type": "integer"}, "why": {"type": "string"}, "when": {"type": "string"}, "counts": {"type": "boolean"}},
            "required": ["line", "why", "when", "counts"], "additionalProperties": False}
    r = ask(LOOK_OVER, f"The question: {question}\n\nThe lines:\n{listed}", {"type": "object", "properties": {"lines": {"type": "array", "items": item}}, "required": ["lines"], "additionalProperties": False},
            100 + 60 * len(differ))
    judged = {x["line"] - 1: x for x in (r or {}).get("lines") or [] if isinstance(x, dict) and isinstance(x.get("line"), int)}
    out = [t for t in things if t[0] not in differ or judged.get(t[0], {}).get("counts", True)]
    return sorted(out + [(i, " ".join(str(judged[i].get("when") or "").split()), "") for i in differ if i not in pointed and judged.get(i, {}).get("counts") is True])


def share(ask, question, pages, lang="de"):
    """What part of them, in percent, where there is no table: those that fit are counted, and all there are."""
    some = tally(ask, re.sub(SHARE, " ", question) + " (Count those that fit; they want their share of all.)", pages, lang, op="count")
    if some is None or some.stands or some.missing and not some.n:
        return None
    every = tally(ask, "How many entries does this list have in all, of every kind and state, cancelled ones too, those just counted included?", pages, lang, op="count")
    if every is None or every.stands or not every.n or some.n > every.n:
        return None
    return Tally("share", Value(Decimal(some.n) / every.n * 100), some.lines, unit="%", how=f"{some.n} of {every.n}", lang=lang)


def _once(things, lines) -> list:
    """Each line once, and what two pages show both (the last days of January on February's page) once."""
    out, had, by_page = [], set(), {}
    for n, when, part in things:
        if n in had:
            continue
        had.add(n)
        key = (re.sub(r"\W", "", when.lower()), re.sub(r"\W", "", lines[n][1].lower()))
        if when:
            before = by_page.setdefault(key, {})
            page = lines[n][0]
            before[page] = before.get(page, 0) + 1
            if before[page] <= max((c for p, c in before.items() if p != page), default=0):
                continue
        out.append((n, when, part))
    return out


def _amount(lines, n, lang):
    """The amount in a line, or in the line after it when it has none: the one with a currency, else the last figure."""
    for ln in [lines[n][1]] + ([lines[n + 1][1]] if n + 1 < len(lines) else []):
        found = re.findall(r"(?:[€$£]\s?)?(-?\d[\d.,\u202f\u00a0']*\d|-?\d)(\s?(?:€|\$|£|EUR|USD|Euro))?", ln)
        money = [a for a, unit in found if unit] or re.findall(r"[€$£]\s?(\d[\d.,']*\d|\d)", ln)
        if money or found:
            word = money[-1] if money else found[-1][0]
            sign = -1 if word.startswith("-") else 1
            return Value(sign * number(word.lstrip("-"), lang), money=bool(re.search(r"[.,]\d\d$", word)))
    return None


_ONLY_MONEY = re.compile(r"\W*(?:[€$£]\s?)?\d[\d.,\u202f\u00a0']*(?:\s?(?:€|\$|£|EUR|USD|Euro))?\W*", re.I)


def _by_entry(things, lines) -> list:
    """An entry whose amount stands in a line of its own was pointed at twice, by its name and by its amount: it counts once."""
    names = {n for n, _, _ in things if not re.search(r"\d", lines[n][1])}
    return [t for t in things if not (t[0] - 1 in names and _ONLY_MONEY.fullmatch(lines[t[0]][1]) and lines[t[0]][0] == lines[t[0] - 1][0])]


def _added(op, lines, things, missing, lang):
    things = _by_entry(things, lines)
    picked, parts = [lines[n] for n, _, _ in things], {}
    if op == "count":
        for _, _, part in things:
            if part:
                parts[part] = parts.get(part, 0) + 1
        return Tally(op, len(things), picked, parts if sum(parts.values()) == len(things) else {}, missing=missing, lang=lang)
    got = [(_amount(lines, n, lang), part) for n, _, part in things]
    if not got or any(v is None for v, _ in got):
        return None
    total, unit = got[0][0], next((u for n, _, _ in things for ln in lines[n:n + 2] for u in "€$£" if u in ln[1]), "")
    for v, _ in got[1:]:
        total = _add(total, v, 1)
    for v, part in got:
        if part:
            parts[part] = _add(parts[part], v, 1) if part in parts else v
    if op == "average":
        return Tally(op, Value(total.n / len(got), money=total.money), picked, missing=missing, lang=lang, unit=unit)
    return Tally(op, total, picked, parts if all(p for _, p in got) else {}, missing=missing, lang=lang, unit=unit)
