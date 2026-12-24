"""Polish numbers, prices, dates and times in words. The engine is voca_text.py."""
import re

from voca_text import SPACE, Say

ONES = """zero jeden dwa trzy cztery pięć sześć siedem osiem dziewięć dziesięć jedenaście dwanaście trzynaście czternaście piętnaście szesnaście siedemnaście osiemnaście dziewiętnaście""".split()
TENS = "- - dwadzieścia trzydzieści czterdzieści pięćdziesiąt sześćdziesiąt siedemdziesiąt osiemdziesiąt dziewięćdziesiąt".split()
HUNDREDS = "- sto dwieście trzysta czterysta pięćset sześćset siedemset osiemset dziewięćset".split()
# the same after do, od, około ... (genitive)
ONES_G = """zera jednego dwóch trzech czterech pięciu sześciu siedmiu ośmiu dziewięciu dziesięciu jedenastu dwunastu trzynastu czternastu piętnastu szesnastu siedemnastu osiemnastu dziewiętnastu""".split()
TENS_G = "- - dwudziestu trzydziestu czterdziestu pięćdziesięciu sześćdziesięciu siedemdziesięciu osiemdziesięciu dziewięćdziesięciu".split()
HUNDREDS_G = "- stu dwustu trzystu czterystu pięciuset sześciuset siedmiuset ośmiuset dziewięciuset".split()
# ordinals without their ending
NTH = """zerow pierwsz drug trzec czwart piąt szóst siódm ósm dziewiąt dziesiąt jedenast dwunast trzynast czternast piętnast szesnast siedemnast osiemnast dziewiętnast""".split()
NTH_TEN = "- - dwudziest trzydziest czterdziest pięćdziesiąt sześćdziesiąt siedemdziesiąt osiemdziesiąt dziewięćdziesiąt".split()
SCALES = [(10 ** 9, ("miliard", "miliardy", "miliardów")), (10 ** 6, ("milion", "miliony", "milionów")), (1000, ("tysiąc", "tysiące", "tysięcy"))]
GENITIVE = "do|od|około|bez|powyżej|poniżej|koło|spośród|oprócz|wśród"


def form(n, forms):
    """1 plik, 2 pliki, 5 plików, 22 pliki; forms may have a fourth one for 2,5 pliku."""
    if n != int(n):
        return forms[3] if len(forms) > 3 else forms[1]
    return forms[0] if n == 1 else forms[1] if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else forms[2]


def words(n, gen=False, she=False):
    ones, tens, hundreds = (ONES_G, TENS_G, HUNDREDS_G) if gen else (ONES, TENS, HUNDREDS)
    out = []
    for size, names in SCALES:
        if n >= size:
            k, n = divmod(n, size)
            out += [] if k == 1 else [words(k, gen)]
            out.append({"tysiąc": "tysiąca", "milion": "miliona", "miliard": "miliarda"}[names[0]] if gen and k == 1 else names[2] if gen else form(k, names))
            if not n:
                return " ".join(out)
    if n >= 100:
        out.append(hundreds[n // 100])
    if n % 100 >= 20:
        out.append(tens[n % 100 // 10])
    rest = n % 100 if n % 100 < 20 else n % 10
    if rest or not out:
        out.append({1: "jedna", 2: "dwie"}.get(rest, ones[rest]) if she and not gen and (rest == 2 or n == 1) else ones[rest])
    return " ".join(out)


def nth(n, end):
    """end: y (piąty), ego, a, ej, ym."""
    def bend(stem):
        soft = stem in ("drug", "trzec")
        return stem + ({"y": "i", "a": "a" if stem == "drug" else "ia"}.get(end, "i" + end.replace("ym", "m")) if soft else end)
    if n >= 1000 and n % 1000:
        return f"{words(n // 1000 * 1000)} {nth(n % 1000, end)}"
    if n >= 1000:
        return bend({1: "tysięczn", 2: "dwutysięczn"}.get(n // 1000, "tysięczn"))
    if n >= 100:
        return f"{HUNDREDS[n // 100]} {nth(n % 100, end)}" if n % 100 else bend({1: "setn", 2: "dwusetn"}.get(n // 100, "setn"))
    return bend(NTH[n]) if n < 20 else bend(NTH_TEN[n // 10]) + (" " + bend(NTH[n % 10]) if n % 10 else "")


class Polish(Say):
    point, dot, minus, to, percent = "przecinek", "kropka", "minus", "do", "procent"
    digits = ONES[:10]
    months = "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia".split()
    money = {**dict.fromkeys(("zł", "PLN", "złotych", "złote"), (("złoty", "złote", "złotych", "złotego"), ("grosz", "grosze", "groszy"))), **dict.fromkeys(("€", "EUR", "euro"), (("euro",) * 4, ("cent", "centy", "centów"))),
             **dict.fromkeys(("$", "USD"), (("dolar", "dolary", "dolarów", "dolara"), ("cent", "centy", "centów"))), "£": (("funt", "funty", "funtów", "funta"), ("pens", "pensy", "pensów")), "CHF": (("frank", "franki", "franków", "franka"), ("centym", "centymy", "centymów"))}
    units = {k: tuple(v.split("/")) for k, v in (p.split("=") for p in """km/h=kilometr na godzinę/kilometry na godzinę/kilometrów na godzinę/kilometra na godzinę;km²=kilometr kwadratowy/kilometry kwadratowe/kilometrów kwadratowych/kilometra kwadratowego;
km=kilometr/kilometry/kilometrów/kilometra;m²=metr kwadratowy/metry kwadratowe/metrów kwadratowych/metra kwadratowego;m³=metr sześcienny/metry sześcienne/metrów sześciennych/metra sześciennego;cm=centymetr/centymetry/centymetrów/centymetra;
mm=milimetr/milimetry/milimetrów/milimetra;m=metr/metry/metrów/metra;kg=kilogram/kilogramy/kilogramów/kilograma;mg=miligram/miligramy/miligramów/miligrama;g=gram/gramy/gramów/grama;ml=mililitr/mililitry/mililitrów/mililitra;l=litr/litry/litrów/litra;
GB=gigabajt/gigabajty/gigabajtów/gigabajta;MB=megabajt/megabajty/megabajtów/megabajta;TB=terabajt/terabajty/terabajtów/terabajta;KB=kilobajt/kilobajty/kilobajtów/kilobajta;kB=kilobajt/kilobajty/kilobajtów/kilobajta;
°C=stopień/stopnie/stopni/stopnia;°=stopień/stopnie/stopni/stopnia;kWh=kilowatogodzina/kilowatogodziny/kilowatogodzin/kilowatogodziny;kW=kilowat/kilowaty/kilowatów/kilowata;W=wat/waty/watów/wata;godz.=godzina/godziny/godzin/godziny;h=godzina/godziny/godzin/godziny;
min=minuta/minuty/minut/minuty;GHz=gigaherc/gigaherce/gigaherców/gigaherca;Hz=herc/herce/herców/herca;px=piksel/piksele/pikseli/piksela;tys.=tysiąc/tysiące/tysięcy/tysiąca;mln=milion/miliony/milionów/miliona;mld=miliard/miliardy/miliardów/miliarda""".replace("\n", "").split(";"))}
    short = {"np.": "na przykład", "itd.": "i tak dalej", "itp.": "i tym podobne", "m.in.": "między innymi", "tj.": "to jest", "tzn.": "to znaczy", "tzw.": "tak zwany", "ok.": "około", "nr": "numer", "ul.": "ulica", "al.": "aleja", "dr": "doktor",
             "prof.": "profesor", "mgr": "magister", "tel.": "telefon", "str.": "strona", "wg": "według", "św.": "święty", "r.": "roku", "pkt": "punkt", "ww.": "wyżej wymieniony"}
    signs = {"&": "i", "+": "plus", "=": "równa się", "@": "małpa", "€": "euro", "%": "procent", "°": "stopni"}
    letters = dict(zip("abcdefghijklmnopqrstuvwxyząćęłńóśźż", "a be ce de e ef gie ha i jot ka el em en o pe ku er es te u fał wu iks igrek zet ą cie ę eł eń u eś ziet żet".split()))
    spelled = frozenset("USB USA PDF SMS IT UE PIN".split()) - {"PIN"}
    words = frozenset("PIN NATO UNESCO PESEL NIP".split())

    def number(self, n, noun="", tail=""):
        name = noun[1] if isinstance(noun, tuple) else noun
        she = bool(name) and (n == 1 and name.lower().endswith("a") or name.lower() in SHE or isinstance(noun, tuple) and noun[0].endswith("a"))
        return words(n, she=she)

    def form(self, n, forms):
        return form(n, forms)

    def year(self, y):
        return nth(y, "ego")

    def time(self, h, m, before=""):
        end = "ej" if re.search(rf"\b(?:{GENITIVE}|o|po|na|między|a|i|godzinie|godziny)\s*$", before, re.I) else "a"
        return nth(h, end) + (f" zero {words(m)}" if 0 < m < 10 else f" {words(m)}" if m else "")

    def date(self, d, m, y):
        return f"{nth(d, 'ego')} {self.months[m - 1]}" + (f" {nth(y, 'ego')}" if y else "")

    def price(self, whole, cents, forms, parts):
        if not whole and cents:
            return f"{words(cents)} {form(cents, parts)}"
        return f"{words(whole)} {form(whole, forms)}" + (f" {words(cents)} {form(cents, parts)}" if cents else "")

    def ordinal(self, n, sign, tail=""):
        return words(n)

    def own(self, t):
        month = "|".join(self.months)
        t = re.sub(rf"\b(\d{{1,2}})\.?[{SPACE}]({month})\b", lambda m: f"{nth(int(m[1]), 'ego')} {m[2]}" if int(m[1]) < 32 else m[0], t, flags=re.I)
        t = re.sub(rf"\b([Ww])[{SPACE}](1\d{{3}}|20\d\d)(?=[{SPACE}](?:roku|r\.))", lambda m: f"{m[1]} {nth(int(m[2]), 'ym')}", t)
        t = re.sub(rf"\b(1\d{{3}}|20\d\d)(?=[{SPACE}](?:roku|r\.))", lambda m: nth(int(m[1]), "ego"), t)
        t = re.sub(rf"\b(1\d{{3}}|20\d\d)(?=[{SPACE}]rok\b)", lambda m: nth(int(m[1]), "y"), t)
        t = re.sub(rf"(?<=(?:{'|'.join(m[-3:] for m in self.months)})[{SPACE}])(1\d{{3}}|20\d\d)\b(?![,.]\d)", lambda m: nth(int(m[1]), "ego"), t)
        t = re.sub(r"\b[Gg]odz\.\s?(?=\d)", "godzina ", t)
        u = "|".join(re.escape(x) for x in sorted(self.units, key=len, reverse=True))
        # do 12 stopni, od 5 km
        t = re.sub(rf"\b({GENITIVE})[{SPACE}](\d{{1,9}})(?![\d.,:]?\d)(?:[{SPACE}]?({u})(?!\w))?(?![{SPACE}]?(?:zł|€|%|PLN))", lambda m: f"{m[1]} {words(int(m[2]), gen=True)}" + (f" {self.units[m[3]][2]}" if m[3] else ""), t, flags=re.I)
        return re.sub(rf"\b(\d{{1,2}})\.(?=[{SPACE}][a-ząćęłńóśźż])", lambda m: nth(int(m[1]), "y"), t)


SHE = frozenset("""godziny minuty sekundy strony osoby wiadomości wersje karty kobiety sprawy rzeczy opcje próby aplikacje fotografie książki gry kopie zakładki grupy części noce doby zmiany usługi oferty płyty drogi linie litery cyfry kategorie
 odpowiedzi możliwości recenzje reklamy rundy godzina minuta""".split())
