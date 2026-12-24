"""Spanish numbers, prices, dates and times in words. The engine is voca_text.py."""
import re

from voca_text import Say

ONES = """cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete dieciocho
 diecinueve veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete veintiocho veintinueve""".split()
TENS = "- - - treinta cuarenta cincuenta sesenta setenta ochenta noventa".split()
HUNDREDS = "- ciento doscientos trescientos cuatrocientos quinientos seiscientos setecientos ochocientos novecientos".split()
ORDINALS = "- primero segundo tercero cuarto quinto sexto séptimo octavo noveno décimo".split()


def words(n, end="uno"):
    """end: how a final one is said: uno, un or una."""
    if n < 30:
        w = ONES[n]
    elif n < 100:
        w = TENS[n // 10] + (f" y {ONES[n % 10]}" if n % 10 else "")
    elif n < 1000:
        w = "cien" if n == 100 else HUNDREDS[n // 100] + (f" {words(n % 100)}" if n % 100 else "")
        if end == "una":
            w = re.sub("ientos\\b", "ientas", w).replace("quinientos", "quinientas")
    elif n < 10 ** 6:
        w = ("mil" if n < 2000 else words(n // 1000, "un" if end != "una" else end) + " mil") + (f" {words(n % 1000, end)}" if n % 1000 else "")
    else:
        w = ("un millón" if n < 2 * 10 ** 6 else words(n // 10 ** 6, "un") + " millones") + (f" {words(n % 10 ** 6, end)}" if n % 10 ** 6 else "")
    if end != "uno":
        w = re.sub("veintiuno$", "veintiún" if end == "un" else "veintiuna", w)
        w = re.sub("\\buno$", end, w)
    return w


class Spanish(Say):
    point, dot, minus, to, percent = "coma", "punto", "menos", "a", "por ciento"
    digits = ONES[:10]
    months = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
    money = {"€": (("euro", "euros"), "céntimos"), "EUR": (("euro", "euros"), "céntimos"), "$": (("dólar", "dólares"), "centavos"), "USD": (("dólar", "dólares"), "centavos"),
             "US$": (("dólar", "dólares"), "centavos"), "£": (("libra", "libras"), "peniques"), "¥": (("yen", "yenes"), ""), "CHF": (("franco", "francos"), "céntimos"), "euros": (("euro", "euros"), "céntimos"), "euro": (("euro", "euros"), "céntimos"),
             "dólares": (("dólar", "dólares"), "centavos"), "pesos": (("peso", "pesos"), "centavos")}
    units = {"km/h": ("kilómetro por hora", "kilómetros por hora"), "km²": ("kilómetro cuadrado", "kilómetros cuadrados"), "km": ("kilómetro", "kilómetros"),
             "m²": ("metro cuadrado", "metros cuadrados"), "m³": ("metro cúbico", "metros cúbicos"), "cm": ("centímetro", "centímetros"), "mm": ("milímetro", "milímetros"),
             "m": ("metro", "metros"), "kg": ("kilo", "kilos"), "mg": ("miligramo", "miligramos"), "g": ("gramo", "gramos"), "ml": ("mililitro", "mililitros"), "l": ("litro", "litros"),
             "GB": ("gigabyte", "gigabytes"), "MB": ("megabyte", "megabytes"), "TB": ("terabyte", "terabytes"), "KB": ("kilobyte", "kilobytes"), "kB": ("kilobyte", "kilobytes"),
             "°C": ("grado", "grados"), "ºC": ("grado", "grados"), "°F": ("grado fahrenheit", "grados fahrenheit"), "°": ("grado", "grados"), "kWh": ("kilovatio hora", "kilovatios hora"),
             "kW": ("kilovatio", "kilovatios"), "W": ("vatio", "vatios"), "h": ("hora", "horas"), "min": ("minuto", "minutos"), "s": ("segundo", "segundos"),
             "GHz": ("gigahercio", "gigahercios"), "Hz": ("hercio", "hercios"), "px": ("píxel", "píxeles")}
    short = {"Sr.": "señor", "Sra.": "señora", "Srta.": "señorita", "Dr.": "doctor", "Dra.": "doctora", "Ud.": "usted", "Uds.": "ustedes", "p. ej.": "por ejemplo", "p.ej.": "por ejemplo",
             "etc.": "etcétera", "aprox.": "aproximadamente", "pág.": "página", "núm.": "número", "n.º": "número", "nº": "número", "tel.": "teléfono", "av.": "avenida", "EE. UU.": "Estados Unidos",
             "EE.UU.": "Estados Unidos", "a. m.": "de la mañana", "p. m.": "de la tarde", "a.m.": "de la mañana", "p.m.": "de la tarde"}
    signs = {"&": "y", "+": "más", "=": "igual a", "@": "arroba", "€": "euros", "%": "por ciento", "°": "grados"}
    letters = dict(zip("abcdefghijklmnñopqrstuvwxyz", """a be ce de e efe ge hache i jota ca ele eme ene eñe o pe cu erre ese te u uve
 uve-doble equis i-griega zeta""".split()))
    spelled = frozenset("USA USB IA TI PC TV CV UE".split())

    def number(self, n, noun="", tail=""):
        name = noun[-1] if isinstance(noun, tuple) else noun
        if not name or n % 10 != 1 or n % 100 == 11:
            many = isinstance(name, str) and name.lower().endswith(("as", "libras")) and n >= 200
            return words(n, "una" if many else "uno")
        low = name.lower()
        if low in ("de", "y", "o", "a", "en", "por", "con", "es", "está", "no", "que", "al", "del"):
            return words(n)
        return words(n, "una" if low.split()[0].endswith(("a", "as", "ción", "dad")) and low not in ("día", "días", "problemas", "programas") else "un")

    def time(self, h, m, before=""):
        return words(h, "una") + (f" y {words(m)}" if 0 < m < 10 else f" {words(m)}" if m else "")

    def date(self, d, m, y):
        return f"{words(d)} de {self.months[m - 1]}" + (f" de {words(y)}" if y else "")

    def price(self, whole, cents, forms, parts):
        if not whole and cents:
            return f"{words(cents, 'un')} {parts}"
        out = f"{self.number(whole, forms)} {'de ' if whole and whole % 10 ** 6 == 0 else ''}{self.form(whole, forms)}"
        return out + (f" con {words(cents)}" if cents else "")

    def ordinal(self, n, sign, tail=""):
        if not 0 < n < 11:
            return words(n)
        w = ORDINALS[n]
        return w[:-1] + "a" if "ª" in sign else w[:-1] if n in (1, 3) and re.match(r"\s\w", tail) else w

    def own(self, t):
        t = re.sub(r"(?<![\d.,:])([01]?\d|2[0-3])[.:]?([0-5]\d)?\s?h(?:oras|s)?\b(?!\w)", lambda m: self.time(int(m[1]), int(m[2] or 0)) + ("" if m[2] else " horas"), t) if re.search(r"\d\s?h\b", t) else t
        t = re.sub(r"\b1\.?er\b", "primer", t)
        return re.sub(r"\b([Ss]iglo) ([XVI]+)\b", lambda m: f"{m[1]} {words(_roman(m[2]))}", t)


def _roman(s):
    v = [{"I": 1, "V": 5, "X": 10}[c] for c in s]
    return sum(-a if a < b else a for a, b in zip(v, v[1:] + [0]))
