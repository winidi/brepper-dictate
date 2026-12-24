"""French numbers, prices, dates and times in words. The engine is voca_text.py."""
import re

from voca_text import Say

ONES = """zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept dix-huit dix-neuf""".split()
TENS = "- - vingt trente quarante cinquante soixante soixante quatre-vingt quatre-vingt".split()
ORDINALS = {1: "premier", 5: "cinquième", 9: "neuvième"}


def words(n, end="un"):
    """end: un or une."""
    if n < 20:
        return end if n == 1 else ONES[n]
    if n < 100:
        ten, one = divmod(n, 10)
        if ten in (7, 9):
            one += 10
        if not one:
            return "quatre-vingts" if ten == 8 else TENS[ten]
        return TENS[ten] + (" et " if one in (1, 11) and ten < 8 else "-") + words(one, end)
    if n < 1000:
        return ("cent" if n < 200 else ONES[n // 100] + " cent") + (" " + words(n % 100, end) if n % 100 else "s" if n >= 200 else "")
    if n < 10 ** 6:
        return ("mille" if n < 2000 else re.sub(r"(?<=cent)s$|(?<=vingt)s$", "", words(n // 1000)) + " mille") + (" " + words(n % 1000, end) if n % 1000 else "")
    big, name = (10 ** 9, "milliard") if n >= 10 ** 9 else (10 ** 6, "million")
    return f"{words(n // big)} {name}{'s' if n >= 2 * big else ''}" + (" " + words(n % big, end) if n % big else "")


class French(Say):
    point, dot, minus, to, percent = "virgule", "point", "moins", "à", "pour cent"
    digits = ONES[:10]
    months = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
    money = {"€": (("euro", "euros"), "centimes"), "EUR": (("euro", "euros"), "centimes"), "euros": (("euro", "euros"), "centimes"), "euro": (("euro", "euros"), "centimes"),
             "$": (("dollar", "dollars"), "cents"), "USD": (("dollar", "dollars"), "cents"), "£": (("livre", "livres"), "pence"), "¥": (("yen", "yens"), ""), "CHF": (("franc", "francs"), "centimes")}
    units = {"km/h": ("kilomètre heure", "kilomètres heure"), "km²": ("kilomètre carré", "kilomètres carrés"), "km": ("kilomètre", "kilomètres"), "m²": ("mètre carré", "mètres carrés"), "m³": ("mètre cube", "mètres cubes"),
             "cm": ("centimètre", "centimètres"), "mm": ("millimètre", "millimètres"), "m": ("mètre", "mètres"), "kg": ("kilo", "kilos"), "mg": ("milligramme", "milligrammes"), "g": ("gramme", "grammes"),
             "ml": ("millilitre", "millilitres"), "l": ("litre", "litres"), "L": ("litre", "litres"), "Go": ("gigaoctet", "gigaoctets"), "Mo": ("mégaoctet", "mégaoctets"), "To": ("téraoctet", "téraoctets"), "Ko": ("kilooctet", "kilooctets"),
             "ko": ("kilooctet", "kilooctets"), "GB": ("gigaoctet", "gigaoctets"), "MB": ("mégaoctet", "mégaoctets"), "TB": ("téraoctet", "téraoctets"), "°C": ("degré", "degrés"), "°": ("degré", "degrés"),
             "kWh": ("kilowattheure", "kilowattheures"), "kW": ("kilowatt", "kilowatts"), "W": ("watt", "watts"), "min": ("minute", "minutes"), "s": ("seconde", "secondes"), "GHz": ("gigahertz", "gigahertz"),
             "Hz": ("hertz", "hertz"), "px": ("pixel", "pixels")}
    short = {"MM.": "messieurs", "M.": "monsieur", "Mmes": "mesdames", "Mme": "madame", "Mlles": "mesdemoiselles", "Mlle": "mademoiselle", "Dr": "docteur", "Pr": "professeur", "p. ex.": "par exemple", "ex.": "exemple", "etc.": "et cétéra",
             "env.": "environ", "tél.": "téléphone", "av.": "avenue", "bd": "boulevard", "n°": "numéro", "nº": "numéro", "c.-à-d.": "c'est-à-dire", "St": "saint", "Ste": "sainte", "svp": "s'il vous plaît", "s.v.p.": "s'il vous plaît", "rdv": "rendez-vous"}
    signs = {"&": "et", "+": "plus", "=": "égale", "@": "arobase", "€": "euros", "%": "pour cent", "°": "degrés"}
    letters = dict(zip("abcdefghijklmnopqrstuvwxyz", "a bé cé dé euh effe gé ache i ji ka elle emme enne o pé ku erre esse té u vé double-vé ixe i-grec zède".split()))
    spelled = frozenset("USA USB IA PC TV CV UE URL SMS".split())
    words = frozenset("NASA OTAN UNESCO SIDA".split())

    def number(self, n, noun="", tail=""):
        name = noun[-1] if isinstance(noun, tuple) else noun
        une = n % 10 == 1 and n % 100 not in (11, 71, 91) and name and re.match(r"(?:heures?|minutes?|secondes?|livres?|pages?|personnes?|fois|semaines?|journées?|photos?|images?|voitures?|réponses?|\w+(?:tion|sion|té|ette|elle|ance|ence|ure)s?)$", name.lower())
        return words(n, "une" if une else "un")

    def time(self, h, m, before=""):
        return f"{words(h, 'une')} heure{'s' if h > 1 else ''}" + (f" {words(m, 'une')}" if m else "")

    def date(self, d, m, y):
        return f"{'premier' if d == 1 else words(d)} {self.months[m - 1]}" + (f" {words(y)}" if y else "")

    def price(self, whole, cents, forms, parts):
        if not whole and cents:
            return f"{words(cents)} {parts}"
        return f"{self.number(whole, forms)} {'d’' if whole and whole % 10 ** 6 == 0 else ''}{self.form(whole, forms)}".replace("d’", "d'") + (f" {words(cents)}" if cents else "")

    def group(self, digits):
        return self.number(int(digits)) if len(digits) == 2 and digits[0] != "0" else super().group(digits)

    def form(self, n, forms):
        return forms[0] if n < 2 else forms[-1]

    def own(self, t):
        t = re.sub(r"(?<![\d.,:])([01]?\d|2[0-4])[ \u00a0\u202f]?(?:h|heures?)[ \u00a0\u202f]?([0-5]\d)(?![\w:])", lambda m: self.time(int(m[1]), int(m[2])), t)
        t = re.sub(r"(?<![\d.,:])([01]?\d|2[0-4])[ \u00a0\u202f]?h(?!\w)", lambda m: self.time(int(m[1]), 0), t)
        t = re.sub(r"\b1er\b", "premier", t)
        t = re.sub(r"\b1[eè]?re\b", "première", t)
        t = re.sub(r"\b(\d{1,4})(?:e|è|ème|eme)(s?)\b", lambda m: _nth(int(m[1])) + m[2], t)
        return re.sub(r"\b([XVI]+)(?:e|ème)(?= siècle)", lambda m: _nth(_roman(m[1])), t)


def _nth(n):
    w = words(n)
    if n == 1:
        return "premier"
    return re.sub("s$", "", w) + "ième" if w[-1] != "e" and w[-1] not in "qf" else re.sub("cinq$", "cinqu", re.sub("neuf$", "neuv", re.sub("e$", "", w))) + "ième"


def _roman(s):
    v = [{"I": 1, "V": 5, "X": 10}[c] for c in s]
    return sum(-a if a < b else a for a, b in zip(v, v[1:] + [0]))
