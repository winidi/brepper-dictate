"""Kartoffel: a small German voice on the processor, without torch, without a
network, without eSpeak.

    from kartoffel_voice import Kartoffel
    voice = Kartoffel()                      # loads nothing yet
    samples, rate = voice.samples("Die Datei liegt in Downloads.", "kartoffel:f30")

The same interface as OneCore and Supertonic in speech_out.py: voices(),
speaks(lang), samples(text, voice, lang) -> (int16, 24000). Needs numpy,
onnxruntime, the package dizione_de next to this file and the folder
"kartoffel" with the files named in FILES (33 MB).

Weights: Kartoffel-TinyVoca-Small v0.6 by Sebastian Bodza, CC BY 4.0,
https://huggingface.co/SebastianBodza/Kartoffel-TinyVoca-Small (converted to
ONNX graphs by tools of our own). dizione_de: the German edition of dizione by
n4ze3m that comes with it, Apache 2.0. The dictionary in lexicon.npz was built
from Wiktionary (WikiPron), CC BY-SA.

German only. The text is never logged.
"""
import os
import re
import threading
import unicodedata
import zlib
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

RATE = 24000
HOP = 256                       # samples of one frame
LAP = 12                        # so many frames to each side reach into a frame's sound (measured: with 12 not one bit differs)
FILES = ("text.onnx", "sound.onnx", "vocoder.onnx", "voice.json", "lexicon.npz", "case_lexicon.tsv", "g2p.json", "g2p.npz")
MOST_TOKENS = 380               # of one breath; the model was made for up to 512
LOUD = 0.115                    # every sentence as loud as the others (RMS of what is speech), and no peak above PEAK
PEAK = 0.92
GAP_S = 0.18                    # between two sentences of one text
# The two women and two men a speech recogniser understood best (120 sentences each, eight voices; the lead is small). The
# first one is taken when no voice is named. The model knows 74; every one can be asked for by its name ("kartoffel:s01").
VOICES = (("f30", "Kartoffel, Frau 1"), ("m13", "Kartoffel, Mann 1"), ("f01", "Kartoffel, Frau 2"), ("m10", "Kartoffel, Mann 2"))


def folder_of_voice() -> Path:
    return Path(__file__).resolve().parent / "kartoffel"


def installed(folder=None) -> bool:
    return all((Path(folder or folder_of_voice()) / f).is_file() for f in FILES)


# ================================================================ how it is read
# What dizione does not read well, or not at all, is turned into words here. The rest (whole and decimal numbers,
# prices, percent, units, clock times, "z. B.") it reads itself.
_MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
_DAYS = {"Mo": "Montag", "Di": "Dienstag", "Mi": "Mittwoch", "Do": "Donnerstag", "Fr": "Freitag", "Sa": "Samstag", "So": "Sonntag"}
_PER = {"monat": "Monat", "mon": "Monat", "jahr": "Jahr", "tag": "Tag", "woche": "Woche", "stunde": "Stunde", "std": "Stunde", "h": "Stunde",
        "min": "Minute", "minute": "Minute", "s": "Sekunde", "sek": "Sekunde", "stück": "Stück", "stk": "Stück", "kg": "Kilo", "l": "Liter",
        "m²": "Quadratmeter", "km": "Kilometer", "nacht": "Nacht", "person": "Person"}
_UNITS = {"Mbit": "Megabit", "MBit": "Megabit", "Gbit": "Gigabit", "GBit": "Gigabit", "kbit": "Kilobit", "GHz": "Gigahertz", "MHz": "Megahertz",
          "W": "Watt", "Wh": "Wattstunden", "V": "Volt", "mAh": "Milliamperestunden", "dB": "Dezibel", "kcal": "Kilokalorien", "px": "Pixel",
          "fps": "Bilder pro Sekunde", "ct": "Cent", "Ct": "Cent", "Stk.": "Stück", "Std.": "Stunden", "Min.": "Minuten", "Sek.": "Sekunden",
          "MP": "Megapixel", "PS": "P S", "cl": "Zentiliter", "qm": "Quadratmeter"}
_SHORT = {"zzgl.": "zuzüglich", "MwSt.": "Mehrwertsteuer", "versch.": "verschiedene", "ggfs.": "gegebenenfalls", "gem.": "gemäß",
          "Std.": "Stunden", "bspw.": "beispielsweise", "Abs.": "Absatz", "Art.": "Artikel", "Tel.": "Telefon", "Bsp.": "Beispiel", "Strg": "Steuerung",
          "Mrd.": "Milliarden", "Mio.": "Millionen", "Tsd.": "Tausend", "o. g.": "oben genannte", "s. o.": "siehe oben", "s. u.": "siehe unten",
          "v. a.": "vor allem", "u. ä.": "und ähnliche", "o. ä.": "oder ähnliches", "a. m.": "a m", "St.": "Sankt", "Nr.": "Nummer", "usw.": "und so weiter",
          "bzw.": "beziehungsweise", "etc.": "et cetera", "evtl.": "eventuell", "inkl.": "inklusive", "exkl.": "exklusive", "ca.": "circa",
          "max.": "maximal", "min.": "minimal", "vgl.": "vergleiche", "sog.": "sogenannte"}
_FEMININE = re.compile(r"(?:ung|heit|keit|schaft|ion|tät|datei|mail|seite|nachricht|app|person|woche|stunde|minute|sekunde|zeile|karte|"
                       r"nummer|adresse|stimme|frage|antwort|bewertung|spalte|liste|tabelle|million|milliarde|gruppe|kopie|taste|farbe|figur|aufgabe|hilfe)$", re.I)
_END = r"(?=$|[\s,;:!?)…—-]|\.(?:\s|$))"


# letters the frontend does not have: it would leave them out ("Caf")
_LETTERS = {"é": "e", "è": "ä", "ñ": "nj", "ç": "ss", "ł": "l", "ı": "i", "ğ": "", "ş": "sch", "š": "sch", "č": "tsch", "ć": "tsch", "ś": "sch",
            "ž": "sch", "ż": "sch", "ź": "sch", "ř": "rsch", "ø": "ö", "å": "o", "æ": "ä", "œ": "ö", "đ": "d", "ð": "d", "þ": "t", "ő": "ö", "ű": "ü",
            "ń": "nj", "ę": "en", "ą": "on", "ț": "z", "ţ": "z", "ș": "sch", "û": "ü"}


def _letters(m):
    word = re.sub("é$", "eh", m[0]) if len(m[0]) > 3 else m[0]
    word = "".join(_LETTERS.get(c, _LETTERS.get(c.lower(), c).capitalize() if c.lower() in _LETTERS else c) for c in word)
    return "".join(c if c in "äöüÄÖÜß" else "".join(x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x)) for c in word)


def _number(text) -> str:
    from dizione_de.normalize import cardinal
    return cardinal(int(text))


def _digits(text) -> str:
    """Digit by digit, in groups of two or three to breathe."""
    from dizione_de.normalize import cardinal
    out = []
    for group in re.findall(r"\d+", text):
        parts = [group[i:i + 3] for i in range(0, len(group), 3)] if len(group) > 4 else [group]
        if len(parts) > 1 and len(parts[-1]) == 1:
            parts[-2:] = [parts[-2][:2], parts[-2][2:] + parts[-1]]
        out += [" ".join(cardinal(int(d)) for d in p) for p in parts]
    return ", ".join(out)


def _day(before, day, month, year="") -> str:
    from dizione_de.normalize import ordinal_stem, year_words
    if not (1 <= int(day) <= 31 and 1 <= int(month) <= 12):
        return ""
    before = before.strip().lower()
    end = "en" if before in ("am", "vom", "zum", "den", "dem", "des", "bis", "seit", "ab", "vor", "nach", "im", "beim", "und") else "e" if before in ("der", "die", "das", "dieser") else "er"
    text = f"{ordinal_stem(int(day))}{end} {_MONTHS[int(month) - 1]}"
    if year:
        year = int(year)
        text += " " + year_words(year + (2000 if year < 70 else 1900) if year < 100 else year)
    return text


def _dates(m):
    said = _day(m["pre"] or "", m["d"], m["m"], m["y"] or "")
    return (m["pre"] or "") + said + (m["end"] or "") if said else m[0]


def _points(m):
    """1.234.567 stays a number; 192.168.0.1 and 0.6.2 are read piece by piece."""
    if re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+", m[0]):
        return m[0]
    return " Punkt ".join(_number(p) if not (len(p) > 1 and p[0] == "0") else " ".join(map(_number, p)) for p in m[0].split("."))


def _one(m):
    """"1 neue Nachricht": eine; "1 Fehler": ein."""
    word, after = m[1], m[2] or ""
    noun = after if word[0].islower() and after else word
    if word[0].islower() and word.endswith("en"):
        said = "einen"
    elif word[0].islower() and word.endswith("e") or _FEMININE.search(noun):
        said = "eine"
    else:
        said = "ein"
    return said + m[0][1:]


def _file(m):
    name = re.sub(r"[_\-]+", " ", m[1])
    name = re.sub(r"(?<=\d)(?=[A-Za-zÄÖÜäöü])|(?<=[A-Za-zÄÖÜäöüß])(?=\d)", " ", name)
    kind = m[2].lower()
    return f"{name} Punkt {kind if kind in ('zip', 'json', 'app') else ' '.join(kind.upper())}"


def readable(text) -> str:
    """The text as somebody would say it, for everything the frontend stumbles over."""
    t = unicodedata.normalize("NFC", text or "").replace("\u00ad", "").replace("\u200b", "")
    t = re.sub(r"[\u00a0\u202f\u2009]", " ", t)
    t = re.sub(r"\b[^\W\d_]*[^\W\d_a-zA-ZäöüÄÖÜß][^\W\d_]*\b", _letters, t)
    t = re.sub(r"[\"“”„‟«»‹›]|(?<!\w)['‚‘’`´]|['‚‘’`´](?!\w)", "", t)         # quotes are not heard, and the model stumbles over them
    t = re.sub(r"[*_`~|#•→←↑↓⇒\[\]{}<>\\]+(?=\s|$)|(?<!\S)[*_`~|#•→←↑↓⇒\[\]{}<>\\]+", " ", t)
    t = re.sub(r"https?://(?:www\.)?([^\s/]+)\S*|\bwww\.([^\s/]+)\S*", lambda m: m[1] or m[2], t)
    # files
    t = re.sub(r"\b([\wÄÖÜäöüß\-]+)\.(pdf|docx?|xlsx?|pptx?|jpe?g|png|gif|webp|svg|mp[34]|wav|mov|mkv|zip|exe|msi|txt|csv|html?|json|odt|apk)\b", _file, t, flags=re.I)
    # abbreviations dizione does not know, or whose full stop would end the sentence
    for short, long in _SHORT.items():
        if short in t or short.replace(" ", "") in t:
            pattern = r"(?<!\w)" + re.escape(short).replace(r"\ ", r"\s?") + (r"(?!\w)" if short[-1] != "." else "")
            t = re.sub(pattern + r"(\s*$)?", lambda m, long=long: long + ("." if m[1] is not None and short[-1] == "." else ""), t)
    t = re.sub(r"\b([A-ZÄÖÜ][a-zäöü]+)str\.", r"\1straße", t)
    t = re.sub(r"\bS\. ?(?=\d)", "Seite ", t)
    # keys: Strg+C
    t = re.sub(r"\b(Steuerung|Alt|Umschalt|Shift|Windows|Win|Entf|Esc)\s?\+\s?(?=\w)", r"\1 ", t)
    # telephone numbers and other long rows of digits
    t = re.sub(r"(?<![\w.,])(\+\d{1,3}|0\d{2,5})((?:[\s/()-]{0,2}\d){5,12})(?![\w,])", lambda m: ("plus " if m[1][0] == "+" else "") + _digits(m[1]) + ", " + _digits(m[2]), t)
    t = re.sub(r"(?<![\w.,-])\d{7,}(?![\w,]|\.\d)", lambda m: _digits(m[0]), t)
    # dates
    t = re.sub(r"\b(\d{4})-(\d\d)-(\d\d)\b", lambda m: _day("", m[3], m[2], m[1]) or m[0], t)
    pre = r"(?P<pre>\b(?:am|vom|zum|den|dem|des|bis|seit|ab|vor|nach|im|beim|und|der|die|das|dieser)\s+)?"
    t = re.sub(pre + r"(?<![\d.,])(?P<d>[0-3]?\d)\.\s?(?P<m>[01]?\d)\.\s?(?P<y>\d{4}|\d\d(?![\d:.,]|\s*(?:Uhr|€|%)))(?P<end>)" + r"(?!\d)", _dates, t, flags=re.I)
    t = re.sub(pre + r"(?<![\d.,])(?P<d>[0-3]?\d)\.\s?(?P<m>[01]?\d)\.(?P<y>)(?P<end>)(?=\s*[a-zäöü,;:)–—-]|\s+[A-Z0-9])", _dates, t, flags=re.I)
    t = re.sub(pre + r"(?<![\d.,])(?P<d>[0-3]?\d)\.\s?(?P<m>[01]?\d)(?P<y>)(?P<end>\.)(?=\s*$|\s*[!?])", _dates, t, flags=re.I)
    # days of the week
    day = "|".join(_DAYS)
    t = re.sub(rf"\b({day})\.?\s?[-–—]\s?({day})\b\.?", lambda m: f"{_DAYS[m[1]]} bis {_DAYS[m[2]]}", t)
    t = re.sub(rf"\b({day})\.?,? (?=\d)", lambda m: _DAYS[m[1]] + ", ", t)
    # clock times
    t = re.sub(r"(\d{1,2}(?:[:.]\d\d)?)\s?[-–—]\s?(\d{1,2}(?:[:.]\d\d)?)(?= ?Uhr)", r"\1 Uhr bis \2", t)
    t = re.sub(r"(\d) Uhr bis (\d{1,2}) ?Uhr", r"\1 bis \2 Uhr", t) if not re.search(r"\d[:.]\d\d Uhr bis", t) else t
    t = re.sub(r"\b1 Uhr\b", "ein Uhr", t)
    t = re.sub(r"\b(\d{1,2}):(\d)\b(?!\d)", r"\1 zu \2", t)
    # money
    t = re.sub(r"\b(EUR|USD|CHF) ?(\d[\d.]*(?:,\d\d)?)", r"\2 \1", t)
    t = re.sub(r",[-–—]+(?= ?(?:€|EUR|Euro))", "", t)
    t = re.sub(r"(\d,\d\d) ?Euro\b", r"\1 €", t)
    t = re.sub(r"(?<![\d.,])0,(\d\d) ?(?:€|EUR\b|Euro\b)", lambda m: f"{'ein' if int(m[1]) == 1 else _number(m[1])} Cent", t)
    t = re.sub(r"(\d)\s?[-–—]\s?(\d[\d.,]*) ?(?=€|EUR\b|Euro\b|%|°)", r"\1 bis \2 ", t)
    t = re.sub(r"(€|EUR\b|Euro\b|Cent\b|\d ?[kMG]?[Bb](?:it|yte)?)\s?/\s?([A-Za-zäöü²]+)",
               lambda m: m[0] if m[2].lower() not in _PER else f"{m[1]} pro {_PER[m[2].lower()]}", t)
    # units
    t = re.sub(r"(?<=\d)( ?)(" + "|".join(sorted(map(re.escape, _UNITS), key=len, reverse=True)) + r")(?:/s\b| pro Sekunde)?(?![\wÄÖÜäöü/])",
               lambda m: " " + _UNITS[m[2]] + (" pro Sekunde" if m[0].endswith(("/s", " pro Sekunde")) and "pro" not in _UNITS[m[2]] else ""), t)
    t = re.sub(r"(?<=\d) ?[\"″](?=\s|$)", " Zoll", t)
    t = re.sub(r"(\d) ?[x×] ?(?=\d)", r"\1 mal ", t)
    t = re.sub(r"\b(\d+)x\b", r"\1 mal", t)
    # versions, addresses in a network, decimals with a point
    t = re.sub(r"(?<![\w.,])[vV](?=\d+\.\d)", "Version ", t)
    t = re.sub(r"(?<![\w.,])\d+(?:\.\d+){2,}(?![\w,])", _points, t)
    t = re.sub(r"(?<![\w.,])(\d+)\.(\d{1,2}|\d{4,})(?![\w,]|\.\d| ?Uhr)", lambda m: _points(m), t)
    t = re.sub(r"\b(Seite|Schritt|Folge|Teil|Kapitel|Bild|Punkt|Datei) (\d+) ?/ ?(\d+)", r"\1 \2 von \3", t)
    # one
    t = re.sub(r"(?<![\w.,+-])1 (?=[A-Za-zÄÖÜäöü])(\w+)(?: (\w+))?", lambda m: m[0] if m[1] in ("Uhr", "und", "bis", "von", "oder", "plus", "minus", "mal", "zu", "Euro", "Punkt", "Komma", "Prozent") or m[1] in _UNITS or len(m[1]) < 3 else _one(m), t)
    t = re.sub(r"(?<=[a-zäöüß])/(?=[A-ZÄÖÜa-zäöü]{3})", " ", t)
    # two words in one: OneDrive, MediaMarkt
    t = re.sub(r"\b\w*[a-zäöüß][A-ZÄÖÜ]\w*\b", lambda m: m[0] if m[0].lower() in _known_words() else re.sub(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])", " ", m[0]), t)
    t = " ".join(re.sub(r"\s+([.,;:!?…])", r"\1", t).split())
    return t if not t or t[-1] in ".!?…" else t.rstrip(",;:-–— ") + "."


@lru_cache(1)
def _normalizer():
    from dizione_de.normalize import Normalizer
    return Normalizer(lambda word: True)


def spoken(text) -> str:
    """The text with every number, unit and abbreviation in words. Needs no model; other voices that stumble over
    "39,99 €" can be given it as well."""
    return _normalizer().normalize(readable(text))


# Names and English words the frontend says wrong: word, two spaces, sounds (dizione's own notation).
WORDS = """
access  ˈɛ k s ɛ s
acer  ˈeː s ɐ
airbnb  ˈɛː ɐ b iː ɛ n b ˌiː
aldi  ˈa l d i
amazon  ˈɛ m ə ts ɔ n
and  ˈɛ n t
android  ˈɛ n d ʁ ɔɪ t
anthropic  ɛ n t ʁ ˈɔ p ɪ k
app-store  ˈɛ p s t ˌoː ɐ
assistant  ə s ˈɪ s t ə n t
best  b ˈɛ s t
black  b l ˈɛ k
booking  b ˈʊ k ɪ ŋ
brave  b ʁ ˈeː f
brülee  b ʁ y l ˈeː
brepper  b ʁ ˈɛ p ɐ
brother  b ʁ ˈa z ɐ
button  b ˈa t ə n
cafe  k a f ˈeː
cafeh  k a f ˈeː
cafes  k a f ˈeː s
channel  tʃ ˈɛ n ə l
chrome  k ʁ ˈoː m
claude  k l ˈoː t
copilot  k ˈoː p ˌaɪ l ə t
creme  k ʁ ˈɛː m
cräme  k ʁ ˈɛː m
deezer  d ˈiː z ɐ
dell  d ˈɛ l
discord  d ˈɪ s k ɔ ʁ t
disney  d ˈɪ s n i
ebay  ˈiː b eː
edeka  ˈeː d ə k a
epson  ˈɛ p s ɔ n
excel  ˈɛ k s ə l
explorer  ɛ k s p l ˈoː ʁ ɐ
firefox  f ˈaɪ ɐ f ɔ k s
follower  f ˈɔ l o v ɐ
for  f ˈɔ ʁ
fortnite  f ˈɔ ʁ t n aɪ t
free  f ʁ ˈiː
friday  f ʁ ˈaɪ d eː
game  ɡ ˈeː m
games  ɡ ˈeː m s
gemini  dʒ ˈɛ m i n aɪ
give  ɡ ˈɪ f
gmail  dʒ ˈiː m eː l
hermes  h ˈɛ ʁ m ɛ s
how  h ˈaʊ
huawei  h ˈuː a v eː
idealo  i d e ˈaː l o
ikea  i k ˈeː a
ios  ˈaɪ oː ɛ s
joybuy  dʒ ˈɔɪ b ˌaɪ
kindle  k ˈɪ n d ə l
laptop  l ˈɛ p t ɔ p
lenovo  l e n ˈoː v o
like  l ˈaɪ k
linkedin  l ɪ ŋ k t ˈɪ n
live  l ˈaɪ f
login  l ˈɔ k ɪ n
logitech  l ˈɔ dʒ i t ɛ k
logout  l ˈɔ k aʊ t
love  l ˈa f
mediamarkt  m ˈeː d i a m ˌa ʁ k t
microsoft  m ˈaɪ k ʁ o z ɔ f t
minecraft  m ˈaɪ n k ʁ aː f t
music  m j ˈuː z ɪ k
my  m ˈaɪ
mydealz  m ˈaɪ d ˌiː l s
netflix  n ˈɛ t f l ɪ k s
never  n ˈɛ v ɐ
night  n ˈaɪ t
nintendo  n ɪ n t ˈɛ n d o
notepad  n ˈoː t p ɛ t
of  ˈɔ f
official  o f ˈɪ ʃ ə l
one  w ˈa n
onedrive  w ˈa n d ʁ aɪ f
onenote  w ˈa n n oː t
paint  p ˈeː n t
paypal  p ˈeː p ɛ l
penny  p ˈɛ n i
photoshop  f ˈoː t o ʃ ɔ p
pinterest  p ˈɪ n t ə ʁ ɛ s t
play  p l ˈeː
playstation  p l ˈeː s t ˌeː ʃ ə n
popup  p ˈɔ p a p
premiere  p ʁ ə m j ˈeː ʁ ə
prime  p ʁ ˈaɪ m
reddit  ʁ ˈɛ d ɪ t
rewe  ʁ ˈeː v ə
ryanair  ʁ ˈaɪ ə n ɛː ɐ
sale  s ˈeː l
samsung  z ˈa m z ʊ ŋ
settings  s ˈɛ t ɪ ŋ s
setup  s ˈɛ t a p
signal  z ɪ ɡ n ˈaː l
skype  s k ˈaɪ p
sony  z ˈoː n i
steam  s t ˈiː m
strg  ʃ t ˈɔɪ ə ʁ ʊ ŋ
summer  s ˈa m ɐ
switch  s v ˈɪ tʃ
tabs  t ˈɛ p s
tab  t ˈɛ p
the  z ə
this  z ˈɪ s
three  s ʁ ˈiː
thunderbird  s ˈa n d ɐ b ˌøː ɐ t
tiktok  t ˈɪ k t ɔ k
time  t ˈaɪ m
twitch  t v ˈɪ tʃ
two  t ˈuː
ubuntu  u b ˈʊ n t u
ups  uː p eː ˈɛ s
vivaldi  v i v ˈa l d i
what  v ˈɔ t
with  v ˈɪ s
world  v ˈøː ɐ l t
xbox  ˈɪ k s b ɔ k s
xiaomi  ʃ ˈaʊ m i
xing  k s ˈɪ ŋ
you  j ˈuː
your  j ˈuː ɐ
yorik  j ˈɔ ʁ ɪ k
zoom  z ˈuː m
"""


@lru_cache(1)
def _known_words() -> frozenset:
    from dizione_de import tables
    return frozenset(line.split("  ")[0] for line in WORDS.strip().splitlines()) | frozenset(tables.pronunciations("exceptions.txt"))


# ================================================================ letters to sounds
class Lexicon:
    """700 000 words in 4 MB: sorted, in small packed blocks. Behaves like the dictionary dizione expects."""

    def __init__(self, path):
        with np.load(path, allow_pickle=False) as f:
            self._first = f["first"].tobytes().decode("utf-8").split("\n")
            self._ends = [0] + f["ends"].tolist()
            self._data = f["blocks"].tobytes()
            sounds = f["phones"].tobytes().decode("utf-8").split("\n")
        self._sound = {s[0]: s[1:] for s in sounds}
        self._block = lru_cache(256)(self._unpack)

    def _unpack(self, i):
        out, word = {}, ""
        for line in zlib.decompress(self._data[self._ends[i]:self._ends[i + 1]]).decode("utf-8").split("\n"):
            head, _, sounds = line.partition("\t")
            word = word[:ord(head[0]) - 65] + head[1:]
            out[word] = sounds
        return out

    def get(self, word, default=None):
        i = bisect_right(self._first, word) - 1
        packed = self._block(i).get(word) if i >= 0 else None
        return default if packed is None else " ".join(self._sound[c] for c in packed)

    def __contains__(self, word):
        return self.get(word) is not None


def _speller(folder):
    """dizione's Phonemizer with the packed dictionary. Its own way to load is not used: that one reads a folder named in
    the environment."""
    from dizione_de import engine, normalize, tables
    from dizione_de.convert import from_text
    from dizione_de.g2p import Model
    p = engine.Phonemizer.__new__(engine.Phonemizer)
    p.directory = Path(folder)
    p.lexicon = Lexicon(p.directory / "lexicon.npz")
    p.case_lexicon = dict(line.split("\t", 1) for line in (p.directory / "case_lexicon.tsv").read_text(encoding="utf-8").splitlines() if line)
    p.model = Model(p.directory)
    p.functions = tables.function_words()
    p.exceptions = tables.pronunciations("exceptions.txt")
    p.names = tables.names("exceptions.txt")
    p.letters = {k: from_text(v) for k, v in tables.mapping("letters.txt").items()}
    p.overrides, p._cache = {}, {}
    p.add_overrides(WORDS)
    p.normalizer = normalize.Normalizer(p.is_word)
    return p


# ================================================================ the voice
class Kartoffel:
    def __init__(self, folder=None, threads=4, speed=1.0):
        """Loads at the first sentence, or with warm()."""
        self._folder, self._threads, self.speed = Path(folder or folder_of_voice()), threads, speed
        self._lock = threading.Lock()
        self._ready = self._pool = None

    def voices(self) -> list:
        return [("kartoffel:" + v, name, "de") for v, name in VOICES]

    def speaks(self, lang) -> bool:
        return lang == "de"

    def warm(self):
        """Load now, so that the first sentence is as quick as the others. Any thread."""
        self.samples("Ja.")

    def _load(self):
        import json

        # Microsoft counts how onnxruntime is used, on by default: some builds send it over the network. The first switch works
        # only before the package is loaded for the first time.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        import onnxruntime as ort
        ort.disable_telemetry_events()

        def net(name, threads):
            o = ort.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = threads, 1, 3
            o.enable_cpu_mem_arena = False      # 200 MB less, 4 % slower
            o.add_session_config_entry("session.intra_op.allow_spinning", "0")  # no processor time between two sentences
            return ort.InferenceSession(str(self._folder / name), o, providers=["CPUExecutionProvider"])
        info = json.loads((self._folder / "voice.json").read_text(encoding="utf-8"))
        from dizione_de.symbols import PHONES, SYMBOL_TO_ID, UNK
        if info["symbols"] != len(SYMBOL_TO_ID):
            raise RuntimeError("voice and frontend do not belong together")
        info["sounds"] = np.isin(np.arange(len(SYMBOL_TO_ID)), [SYMBOL_TO_ID[p] for p in PHONES] + [SYMBOL_TO_ID[UNK]])
        self._pool = ThreadPoolExecutor(self._threads, "kartoffel") if self._threads > 1 else None
        return _speller(self._folder), net("text.onnx", 1), net("sound.onnx", self._threads), net("vocoder.onnx", 1), info

    def samples(self, text, voice="", lang=""):
        """(int16 samples, rate) of a sentence; of several, with a short pause between them."""
        with self._lock:
            if self._ready is None:
                self._ready = self._load()
            out = []
            for tokens in self._tokens(text):
                if out:
                    out.append(np.zeros(int(GAP_S * RATE), np.float32))
                out.append(self._say(tokens, voice.partition(":")[2]))
        x = np.concatenate(out) if out else np.zeros(int(0.05 * RATE), np.float32)
        return (x * 32767).astype(np.int16), RATE

    def _tokens(self, text):
        """The sounds of each sentence; a very long one is cut at a comma."""
        spell = self._ready[0]
        for sentence in re.split(r"(?<=[.!?…])(?<!\b\w\.)\s+(?=\S)", spoken(text)):
            pieces, part, size = spell.pieces(sentence), [], 0
            for piece in pieces:
                long = 1 if piece[0] else sum(len(w) + 1 for w in piece[1])
                if part and size + long > MOST_TOKENS:
                    yield from self._some(part)
                    part, size = [], 0
                while long > MOST_TOKENS:               # not one comma in it
                    n, words = 0, []
                    while piece[1] and n + len(piece[1][0]) + 1 <= MOST_TOKENS:
                        n += len(piece[1][0]) + 1
                        words.append(piece[1].pop(0))
                    if not words:                       # one endless word
                        words.append(piece[1].pop(0)[:MOST_TOKENS])
                    yield from self._some([(False, words)])
                    long = sum(len(w) + 1 for w in piece[1])
                part.append(piece)
                size += long
            yield from self._some(part)

    @staticmethod
    def _some(pieces):
        from dizione_de.symbols import tokenize
        if any(not mark and words for mark, words in pieces):
            yield tokenize(pieces)

    def _say(self, tokens, voice):
        _, text, sound, _, info = self._ready
        names = info["voices"]
        ids = np.array([tokens.ids], np.int64)
        hidden, frames, pause, style = text.run(None, {
            "tokens": ids, "stress": np.array([tokens.stress], np.int64),
            "voice": np.array([names.index(voice if voice in names else VOICES[0][0])], np.int64),
            "emotion": np.array([0], np.int64), "emotion_scale": np.array([0], np.float32)})
        # how many frames (10.7 ms) every sound lasts; a pause may be none at all
        long = np.maximum(np.rint(np.expm1(np.clip(frames[0], 0, 5.5)) / self.speed), 1)
        long = np.where(info["sounds"][ids[0]] | (pause[0] > 0), long, 0).astype(np.int64)
        some = long[long > 0]
        n, each = int(some.sum()), np.repeat(some, some).astype(np.float32)
        at = (np.arange(n, dtype=np.float32) - np.repeat(np.cumsum(some) - some, some)) / each
        place = np.stack([at, 1 - at, np.sin(np.pi * at), np.log1p(each) / 4], -1).astype(np.float32)[None]
        rng = np.random.default_rng(1234)                   # the same sentence sounds the same every time
        noise = rng.standard_normal((1, n, info["mels"]), np.float32)
        mel, f0, uv = sound.run(None, {"hidden": np.repeat(hidden, long, axis=1), "place": place, "style": style, "noise": noise})
        return _level(self._wave(mel, _drive(mel[0], f0[0], uv[0], info["drive"], rng)))

    def _wave(self, mel, drive):
        """The last net, in as many pieces side by side as there are threads: much quicker than one piece with many."""
        vocoder, n = self._ready[3], mel.shape[1]
        step = max(-(-n // self._threads), 4 * LAP)

        def piece(a):
            lo, hi, end = max(0, a - LAP), min(n, a + step + LAP), min(n, a + step)
            x = vocoder.run(None, {"mel": mel[:, lo:hi], "drive": drive[None, lo * HOP:hi * HOP]})[0][0]
            return x[(a - lo) * HOP:(end - lo) * HOP]
        return np.concatenate(list((self._pool.map if self._pool and step < n else map)(piece, range(0, n, step))))


def _drive(mel, f0, uv, info, rng):
    """What the vocoder shapes: nine harmonics of the pitch where there is voice, noise where there is none."""
    n = len(f0)
    frame, at = np.arange(n), (np.arange(n * HOP) + 0.5) / HOP - 0.5

    def fine(x):
        return np.interp(at, frame, x).astype(np.float32)
    pitch, voiced = np.interp(at, frame, np.clip(f0, 40, 800)), fine(np.clip(uv, 0, 1))
    turn = np.cumsum(pitch / RATE)
    turn = (2 * np.pi * (turn - np.floor(turn))).astype(np.float32)
    total = np.full(n * HOP, info["bias"], np.float32)
    # sin(h*x) from the two before it: a single sine and cosine for all nine
    double, before, now = 2 * np.cos(turn), np.zeros_like(turn), np.sin(turn)
    for h, weight in enumerate(info["merge"], 1):
        part = now if pitch.max() * h < 0.48 * RATE else now * (pitch * h < 0.48 * RATE)
        total += part * voiced * np.float32(weight * info["sine"])
        before, now = now, double * now - before
    total += rng.standard_normal(n * HOP, np.float32) * (voiced * np.float32(info["noise"]) + (1 - voiced) * np.float32(info["sine"] / 3))
    return np.tanh(total) * fine(1 / (1 + np.exp(-(mel.mean(1) + 9.5) * 1.5)))


def _level(x):
    """Equally loud, and without the silence before and after (a little of it stays)."""
    n = RATE // 100
    if len(x) < 4 * n:
        return x
    rms = np.sqrt(np.square(x[:len(x) // n * n].reshape(-1, n)).mean(1) + 1e-12)
    speech = np.flatnonzero(rms > max(rms.max() * 0.02, 1e-4))
    if not len(speech):
        return x
    x = x[max(0, speech[0] - 2) * n:(speech[-1] + 7) * n]
    loud = rms[rms > rms.max() * 0.1]
    x = x * min(LOUD / float(np.sqrt(np.square(loud).mean())), PEAK / max(float(np.abs(x).max()), 1e-6))
    fade = np.linspace(0, 1, n // 2, dtype=np.float32)
    x[:len(fade)] *= fade
    x[-len(fade):] *= fade[::-1]
    return x
