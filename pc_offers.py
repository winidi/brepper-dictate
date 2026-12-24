"""A page full of offers as a short list: "Vergleich mal, was davon gute Preise sind", "which of these is the cheapest per kilo?"

A page of a deal site or a shop has 30,000 letters, most of them about postage, coupons and who wrote what. A small model that
is shown parts of it misses half of the offers, clicks about to find them, and it is no good at dividing prices. So the
program itself makes one line for each offer (name, price, price before, price for a terabyte, a kilo, a litre, a piece,
whether it is over), and the model only has to judge.

    listing(text)         the list as text, "" when the page is not a list of offers
    compares(said)        does the sentence ask for a judgement on them, and for nothing to be done?
    judges(said)          does it ask for one at all ("take the best one and open it")?
"""
import collections
import re
from dataclasses import dataclass

LEAST, MOST, LONG = 4, 80, 110          # so many offers make a list; so many are listed; so long is a name

_SUM = r"(?:\d{1,3}(?:[.,\u00a0 ’']\d{3})+|\d+)(?:[.,](?:\d{1,2}|-{1,2}|–))?"
_COIN = r"(?:€|eur(?:o)?\b|chf\b|usd\b|£|\$)"
PRICE = re.compile(rf"(?:{_COIN}\s?(?P<a>{_SUM})|(?P<b>{_SUM})\s?{_COIN})", re.I)
# A line that is a price, or begins with one; not "5 € Rabatt ab 50 € Einkauf".
_PRICED = re.compile(rf"^\W{{0,3}}(?:(?:ab|nur|jetzt|je|für|statt|from|now|only|uvp|preis|price)\W{{1,3}}){{0,2}}(?:{_COIN}\s?{_SUM}|{_SUM}\s?{_COIN})", re.I)
_SIDE = re.compile(r"\b(?:versand\w*|lieferung|liefer\w*|shipping|postage|delivery|gutschein\w*|coupon\w*|mindest\w*|cashback|rabatt|sparen|gespart|save|filter|budget)\b", re.I)
_PER = re.compile(r"/\s?(?:\d+\s?)?(?:kg|g|l|ml|stk|stück|100)|\b(?:pro|je|per)\s", re.I)
_PERCENT = re.compile(r"^\W{0,2}\d{1,2}\s?%")
_BESIDE = re.compile(r"\b(?:statt|uvp|vorher|früher|bisher|ab|nur|jetzt|inkl\w*|exkl\w*|zzgl|mwst|ust|preis|vergleichspreis|was|now|from|only|incl\w*|vat|list price|rrp|price)\b|"
                     r"\b(?:guter |sehr guter |top)?preis im vergleich\b|\(.*?\)", re.I)
_OVER = re.compile(r"\b(?:abgelaufen|ausverkauft|vergriffen|nicht (?:mehr )?(?:verfügbar|lieferbar|auf lager)|expired|sold out|out of stock|ended|unavailable)\b", re.I)
_HEAT = re.compile(r"^-?\d{1,5}\s?°$")
_SHOP = re.compile(r"^(?:verfügbar bei|verkauft von|available (?:at|from)|sold by)\s+(.{2,40})$", re.I)
# What stands between a name and its price and is no name.
_NO_NAME = re.compile(r"^(?:gepostet|posted|vor \d|läuft ab|ends|abgelaufen|expired|gesponsert|sponsored|anzeige|bestseller|neu|new|tipp|angebot|deal|verfügbar bei|veröffentlicht|kostenlos|free|zum (?:shop|deal|angebot|produkt)|to the|(?:… ?)?mehr anzeigen|show more|\d+ tage|"
                      r"farben?\b|colou?rs?\b|größe)|\b(?:sternen?|stars|bewertung\w*|reviews?|ratings?|rezension\w*|verkauft im|bought in)\b|^\W*[\d.,\s()%°+-]+\W*$", re.I)
_UNITS = {"tb": ("TB", 1), "gb": ("TB", 1e-3), "kg": ("kg", 1), "g": ("kg", 1e-3), "l": ("l", 1), "liter": ("l", 1), "litre": ("l", 1), "cl": ("l", 1e-2), "ml": ("l", 1e-3)}
_PIECES = r"stück|stk\.?|st\.|rollen|tabs|kapseln|pads|waschladungen|wl|pieces|pcs|rolls|capsules|er[- ]pack"
SIZE = re.compile(r"(?<![\w.,])(?:(?P<n>\d{1,3})\s?[x×]\s?)?(?P<size>\d+(?:[.,]\d+)?)\s?(?P<unit>TB|tb|GB|kg|KG|g|l|L|Liter|liter|litre|cl|ml)(?![\w²³]|\s?/\s?s|\W{0,2}(?:DDR\w*|V?RAM|Arbeitsspeicher|memory|cache))"
                  rf"|(?<![\w.,])(?P<pieces>\d{{1,4}})\s?(?:{_PIECES})(?!\w)", re.I)

COMPARES = re.compile(r"\b(?:vergleich\w*|compar\w*|lohnt|lohnen|worth|empfiehl\w*|empfehl\w*|recommend\w*|schnäppchen|bargains?|"
                      r"(?:besten?|bester|bestes|günstigsten?|günstigster|günstigstes|billigsten?|billigster|billigstes|teuersten?|teuerster|teuerstes|best|cheapest)\b|"
                      r"(?:gute[rsn]?|bessere[rsn]?|schlechte[rsn]?|good|better|bad)\s+(?:preise?|angebote?|deals?|kauf|prices?|offers?|buy)|"
                      r"(?:gut|günstig|billig|teuer|interessant)\s+(?:ist|sind|aus\w*|wäre\w*)|"
                      r"(?:pro|je|per)\s+(?:terabyte|tb|kilo\w*|kg|liter|litre|stück|piece))", re.I)
# Something is to be done as well: then the judgement is only the first part of it.
_DOES = re.compile(r"\b(?:öffne\w*|aufmachen|mach\b.{0,60}\bauf|klick\w*|geh|gehe|kauf|kaufe|bestell\w*|leg|lege|pack\w*|speicher\w*|schreib\w*|schick\w*|send\w*|kopier\w*|merk\w*|markier\w*|filter\w*|sortier\w*|"
                   r"zeig\w*|scroll\w*|trag\w*|screenshot|vergleichsportal|idealo|google|"
                   r"open|click|go to|buy|order|put|add|save|write|copy|mark|show|sort|take me)\b", re.I)
_SEEKS = re.compile(r"\b(?:such|suche|search)\b.{0,40}\b(?:nach|for|bei|auf|on|at)\b", re.I)


@dataclass
class Offer:
    name: str
    price: float
    shown: str                  # as it stands there
    before: str = ""
    off: str = ""
    over: bool = False
    heat: str = ""
    shop: str = ""
    size: float = 0.0
    unit: str = ""

    @property
    def each(self) -> float:
        return self.price / self.size if self.size else 0.0


def compares(said) -> bool:
    return judges(said) and not _DOES.search(said) and not _SEEKS.search(said)


def seeks(said) -> bool:
    return bool(_SEEKS.search(said or ""))


def judges(said) -> bool:
    return bool(COMPARES.search(said or ""))


def value(shown) -> float:
    """"1.279,99€" and "$1,279.99" as a number; 0 when it is none."""
    m = PRICE.search(shown or "")
    if not m:
        return 0.0
    s = re.sub(r"[\u00a0 ’']", "", m["a"] or m["b"])
    s = re.sub(r"[.,](?:-+|–)$", "", s)
    m = re.fullmatch(r"([\d.,]*?)(?:[.,](\d{1,2}))?", s)
    return float((re.sub(r"[.,]", "", m[1]) or "0") + "." + (m[2] or "0"))


def size_of(name) -> tuple:
    """What a name says about how much one gets: (4.0, "TB"). Two different sizes ("16 GB RAM, 1 TB SSD") say nothing certain."""
    found = {}
    for m in SIZE.finditer(name or ""):
        if m["pieces"]:
            found.setdefault("piece", set()).add(float(m["pieces"]))
            continue
        unit, times = _UNITS[m["unit"].lower()]
        found.setdefault(unit, set()).add(round(float(m["size"].replace(",", ".")) * times * int(m["n"] or 1), 6))
    for unit in ("TB", "kg", "l", "piece"):
        if unit in found:
            return (next(iter(found[unit])), unit) if len(found[unit]) == 1 and next(iter(found[unit])) > 0 else (0.0, "")
    return 0.0, ""


def _is_price(line) -> bool:
    if len(line) > 90 or not _PRICED.match(line) or _SIDE.search(line) or _PER.search(line):
        return False
    return len(re.findall(r"[^\W\d_]", _BESIDE.sub("", PRICE.sub("", line)))) < 8           # ("193 € IronWolf 4 TB" is a name with a price in front)


def offers(text) -> list:
    """The offers of a page's text, in its order. A price has a line of its own there, and the name stands above it."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    out, i, last = [], 0, -1            # last: the last line that belongs to the offer before
    while i < len(lines):
        if not _is_price(lines[i]):
            i += 1
            continue
        first, prices, off = i, PRICE.findall(lines[i]) and [m[0] for m in PRICE.finditer(lines[i])], ""
        i += 1
        while i < len(lines) and i - first < 6 and (_is_price(lines[i]) or _PERCENT.match(lines[i])):
            if _PERCENT.match(lines[i]):
                off = off or lines[i][:6]
            else:
                prices += [m[0] for m in PRICE.finditer(lines[i])]
            i += 1
        at = next((k for k in range(first - 1, max(last, first - 7), -1) if len(re.findall(r"[^\W\d_]", lines[k])) >= 6 and not _NO_NAME.search(lines[k])
                   and not _is_price(lines[k])), None)
        if at is None:
            continue
        above, below = lines[max(last + 1, at - 5):at], lines[i:i + 5]
        next_one = next((k for k, ln in enumerate(below) if _HEAT.match(ln)), len(below))      # what follows can be the next offer's already
        below = below[:next_one]
        name = lines[at]
        if _PRICED.match(name) and (rest := PRICE.sub("", name, count=1).strip(" -–|:")):      # "193 € IronWolf 4 TB", and below it what a terabyte costs
            prices, name = [PRICE.search(name)[0]], rest
        now = value(prices[0])
        old = next((p for p in prices[1:] if now < value(p) <= 5 * now), "")
        size, unit = size_of(name)
        out.append(Offer(name, now, prices[0].strip(), old.strip(), off, any(len(ln) < 60 and _OVER.search(ln) for ln in above[-3:] + below[:4]),
                         next((ln for ln in reversed(above) if _HEAT.match(ln)), ""), next((m[1] for ln in below if (m := _SHOP.match(ln))), ""), size, unit))
        last = i - 1
    seen, once = set(), []
    for o in out:
        key = (o.name.lower(), o.price)
        if o.price > 0 and key not in seen:
            seen.add(key)
            once.append(o)
    return once


def _money(x, like) -> str:
    """In the way the page writes its prices."""
    s = f"{x:,.2f}"
    if re.search(r",\d\d?\b|€$|€\s*$", like) and not re.search(r"\.\d\d\b", like):
        s = s.replace(",", " ").replace(".", ",").replace(" ", ".")
    coin = re.search(_COIN, like, re.I)
    return f"{s} {coin[0]}" if coin else s


def listing(text) -> str:
    """The offers, one in a line, and who is the cheapest for what one gets. "" when there are too few for a list."""
    every = offers(text)
    if len(every) < LEAST:
        return ""
    unit, times = collections.Counter(o.unit for o in every if o.unit).most_common(1)[0] if any(o.unit for o in every) else ("", 0)
    unit = unit if times >= 3 else ""
    out, over = [], [o for o in every if o.over]
    short = lambda name, most: name if len(name) <= most else name[:most].rsplit(" ", 1)[0] + "…"
    for n, o in enumerate([o for o in every if not o.over][:MOST], 1):
        parts = [short(o.name, LONG), o.shown]
        parts += [f"before {o.before}"] if o.before else []
        parts += [o.off or f"-{round(100 * (1 - o.price / value(o.before)))}%"] if o.off or o.before else []
        parts += [f"{_money(o.each, o.shown)} per {o.unit}"] if unit and o.unit == unit else []
        parts += [x for x in (o.heat, o.shop) if x]
        out.append(f"{n}. " + " | ".join(parts))
    if not out:
        out = ["none: all offers of this page are over"]
    head = f"The offers of the page that are to be had now ({len(every) - len(over)}), gathered by the program:\n"
    if unit:
        rank = sorted((o for o in every if o.unit == unit and not o.over), key=lambda o: o.each)[:8]
        out += [f"Cheapest per {unit}: " + "; ".join(f"{_money(o.each, o.shown)}: {o.name[:50].strip()} ({o.shown})" for o in rank)] if rank else []
    if over:                        # apart from the others: small models recommend them otherwise
        out.append(f"\nOver, NOT to be had any more, never to be recommended ({len(over)}): " + "; ".join(f"{short(o.name, 60)} ({o.shown})" for o in over[:20]))
    return head + "\n".join(out)


HOW = ("They want a judgement on the offers that are to be had now. What is over does not count, and neither does what is not the kind of thing they mean (a case or a dock is no hard disk, one inside is none outside); if nothing of that kind is to be had, say so first. "
       "Things of different kinds are not held against each other: there it counts how much cheaper each one is than before, and how others rate it. "
       "Figures only from the list; a price per TB, kg, l or piece says more than a percentage. First one short sentence: which one is best, its price, and why. "
       "Then an empty line and at most four lines: the next good ones with their price, and in one line what is not worth it.")
