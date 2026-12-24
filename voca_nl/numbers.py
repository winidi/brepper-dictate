"""Dutch numbers, prices, dates and times in words. The engine is voca_text.py."""
import re

from voca_text import SPACE, Say

ONES = "nul één twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien vijftien zestien zeventien achttien negentien".split()
TENS = "- - twintig dertig veertig vijftig zestig zeventig tachtig negentig".split()
NTH = {1: "eerste", 3: "derde", 8: "achtste"}


def words(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        one = ONES[n % 10].replace("é", "e")
        return (one + ("ën" if one[-1:] == "e" else "en") if n % 10 else "") + TENS[n // 10]
    if n < 1000:
        return ("" if n < 200 else ONES[n // 100]) + "honderd" + (words(n % 100) if n % 100 else "")
    if 1000 < n < 10000 and n % 1000 // 100 and n < 2000:
        return words(n // 100) + "honderd" + (" " + words(n % 100) if n % 100 else "")
    if n < 10 ** 6:
        return ("" if n < 2000 else words(n // 1000)) + "duizend" + (" " + words(n % 1000) if n % 1000 else "")
    big, name = (10 ** 9, "miljard") if n >= 10 ** 9 else (10 ** 6, "miljoen")
    return f"{words(n // big)} {name}" + (" " + words(n % big) if n % big else "")


class Dutch(Say):
    point, dot, minus, to, percent = "komma", "punt", "min", "tot", "procent"
    digits = ONES[:10]
    months = "januari februari maart april mei juni juli augustus september oktober november december".split()
    money = {**dict.fromkeys(("€", "EUR", "euro"), (("euro", "euro"), "cent")), **dict.fromkeys(("$", "USD"), (("dollar", "dollar"), "cent")), "£": (("pond", "pond"), "pence")}
    units = {k: tuple((v + "/" + v).split("/")[:2]) for k, v in (p.split("=") for p in """km/h=kilometer per uur;km²=vierkante kilometer;km=kilometer;m²=vierkante meter;m³=kubieke meter;cm=centimeter;mm=millimeter;m=meter;kg=kilo;mg=milligram;g=gram;
ml=milliliter;l=liter;L=liter;GB=gigabyte;MB=megabyte;TB=terabyte;KB=kilobyte;kB=kilobyte;°C=graad/graden;°=graad/graden;kWh=kilowattuur;kW=kilowatt;W=watt;min=minuut/minuten;sec=seconde/seconden;GHz=gigahertz;Hz=hertz;px=pixel/pixels""".replace("\n", "").split(";"))}
    short = {"d.w.z.": "dat wil zeggen", "bijv.": "bijvoorbeeld", "bv.": "bijvoorbeeld", "o.a.": "onder andere", "m.a.w.": "met andere woorden", "a.u.b.": "alstublieft", "aub": "alstublieft", "enz.": "enzovoort", "etc.": "et cetera", "dhr.": "de heer", "mevr.": "mevrouw",
             "dr.": "dokter", "prof.": "professor", "nr.": "nummer", "tel.": "telefoon", "blz.": "bladzijde", "ca.": "circa", "i.p.v.": "in plaats van", "t/m": "tot en met", "incl.": "inclusief", "excl.": "exclusief", "min.": "minuten", "z.s.m.": "zo snel mogelijk"}
    signs = {"&": "en", "+": "plus", "=": "is", "@": "at", "€": "euro", "%": "procent", "°": "graden"}
    letters = dict(zip("abcdefghijklmnopqrstuvwxyz", "aa bee cee dee ee ef gee haa ie jee kaa el em en oo pee kuu er es tee uu vee wee iks ij zet".split()))
    spelled = frozenset("USB USA IT TV PC".split())
    words = frozenset("NAVO PIN".split())

    def number(self, n, noun="", tail=""):
        return words(n)

    def time(self, h, m, before=""):
        return f"{words(h)} uur" + (f" {words(m)}" if m else "")

    def date(self, d, m, y):
        return f"{words(d)} {self.months[m - 1]}" + (f" {words(y)}" if y else "")

    def price(self, whole, cents, forms, parts):
        if not whole and cents:
            return f"{words(cents)} {parts}"
        return f"{words(whole)} {self.form(whole, forms)}" + (f" {words(cents)}" if cents else "")

    def own(self, t):
        t = re.sub(rf"(?<![\d.,:])([01]?\d|2[0-4])[:.]([0-5]\d)[{SPACE}]?(?:uur|u)\b", lambda m: self.time(int(m[1]), int(m[2])), t)
        t = re.sub(r"\b(\d{1,3})(?:e|ste|de)\b", lambda m: _nth(int(m[1])), t)
        return re.sub(r"€\s?(\d+(?:\.\d{3})*),-", r"€ \1", t)


def _nth(n):
    if n in NTH:
        return NTH[n]
    if n > 100 and n % 100:
        return words(n - n % 100) + _nth(n % 100)
    return words(n) + ("de" if n < 20 else "ste")
