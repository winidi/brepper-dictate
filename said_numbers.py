"""The figures somebody says as words, German and English: "neunundachtzig" is 89, "sechs euro zwanzig" is 6.20.

A small model that writes them as figures itself gets one wrong now and then (89 became 99 once, and the task was called
done). So the program does it: the model is told the figures with the task, and what it writes is compared with them.
Nothing here guesses: a word that is no number is left alone, and small words that mean much else ("ein", "acht geben")
only count beside a unit or as part of an amount."""
import re

_ONES = {"null": 0, "zero": 0, "ein": 1, "eins": 1, "eine": 1, "einen": 1, "einem": 1, "einer": 1, "one": 1, "zwei": 2, "zwo": 2, "two": 2, "drei": 3, "three": 3, "vier": 4, "four": 4,
         "fünf": 5, "five": 5, "sechs": 6, "six": 6, "sieben": 7, "seven": 7, "acht": 8, "eight": 8, "neun": 9, "nine": 9}
_TEENS = {"zehn": 10, "ten": 10, "elf": 11, "eleven": 11, "zwölf": 12, "twelve": 12, "dreizehn": 13, "thirteen": 13, "vierzehn": 14, "fourteen": 14, "fünfzehn": 15, "fifteen": 15,
          "sechzehn": 16, "sixteen": 16, "siebzehn": 17, "seventeen": 17, "achtzehn": 18, "eighteen": 18, "neunzehn": 19, "nineteen": 19}
_TENS = {"zwanzig": 20, "twenty": 20, "dreißig": 30, "dreissig": 30, "thirty": 30, "vierzig": 40, "forty": 40, "fünfzig": 50, "fifty": 50, "sechzig": 60, "sixty": 60,
         "siebzig": 70, "seventy": 70, "achtzig": 80, "eighty": 80, "neunzig": 90, "ninety": 90}
_ORDINALS = {"erste": 1, "first": 1, "zweite": 2, "second": 2, "dritte": 3, "third": 3, "vierte": 4, "fourth": 4, "fünfte": 5, "fifth": 5, "sechste": 6, "sixth": 6, "siebte": 7, "siebente": 7,
             "seventh": 7, "achte": 8, "eighth": 8, "neunte": 9, "ninth": 9, "zehnte": 10, "tenth": 10, "elfte": 11, "eleventh": 11, "zwölfte": 12, "twelfth": 12}
_GERMAN_ONE = "|".join(sorted((w for w, n in _ONES.items() if n and w not in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "eins", "eine", "einen", "einem", "einer")), key=len, reverse=True))
_GERMAN_TENS = "|".join(w for w in _TENS if w.endswith(("zig", "ßig", "ssig")))
_EURO = re.compile(r"euro|eur|€|dollars?|pounds?|pfund|franken", re.I)
_CENT = re.compile(r"cents?|pence|rappen", re.I)
_UNIT = re.compile(r"uhr|prozent|percent|grad|degrees|euro|eur|€|dollars?|pounds?|pfund|franken|cents?|kilo\w*|gramm|liter|meter|zentimeter|stück|personen|leute|tage?n?|wochen?|monate?n?|stunden?|minuten?|"
                   r"days?|weeks?|months?|hours?|minutes?|people|pieces|o.?clock", re.I)
_MONTH = re.compile(r"januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember|january|february|march|may|june|july|october|december", re.I)


def _under_hundred(w):
    """The number of one German word below a hundred, None when it is none."""
    if w in _ONES or w in _TEENS or w in _TENS:
        return {**_ONES, **_TEENS, **_TENS}[w]
    m = re.fullmatch(rf"({_GERMAN_ONE})und({_GERMAN_TENS})", w)
    return _TENS[m[2]] + _ONES[m[1]] if m else None


def _under_thousand(w):
    head, found, rest = w.partition("hundert")
    if not found:
        return _under_hundred(w)
    n = (_ONES.get(head) or (lambda t: t if t and t > 10 else None)(_TEENS.get(head))) if head else 1          # "zwölfhundert" too
    rest = rest[3:] if rest.startswith("und") and rest != "und" else rest
    more = _under_hundred(rest) if rest else 0
    return None if not n or more is None else n * 100 + more


def of_word(word):
    """One word: "neunundachtzig", "zweitausendsechsundzwanzig", "sechzehnten"; None when it is no number."""
    w = str(word).lower().replace("ue", "ü") if re.match(r"(?i)fuenf|.*fuenf", str(word)) else str(word).lower()
    w = w.replace("zwoelf", "zwölf")
    head, found, rest = w.partition("tausend")
    if found:
        n = _under_thousand(head) if head else 1
        rest = rest[3:] if rest.startswith("und") and rest != "und" else rest
        more = _under_thousand(rest) if rest else 0
        return None if not n or more is None else n * 1000 + more
    return _under_thousand(w)


def _ordinal(word):
    """"sechzehnten" is 16, "einundzwanzigsten" 21; None when it is none."""
    w = str(word).lower()
    stem = re.sub(r"(?<=te)[nrsm]$", "", w)
    if stem in _ORDINALS:
        return _ORDINALS[stem]
    for end in ("ste", "te"):
        if stem.endswith(end):
            n = of_word(stem[:-len(end)])
            if n and n >= 13:
                return n
    m = re.fullmatch(r"(\w+?)(?:ieth|th)", w)
    if m:
        n = {**_TEENS, **_TENS}.get(m[1]) or _TENS.get(m[1] + "y")
        return n if n and n >= 13 else None
    return None


def _english(words, i):
    """(number, how many words) of an English number that begins at i ("eighty-nine", "two hundred and five"), or None."""
    total = part = 0
    j, any_ = i, False
    while j < len(words):
        w = words[j]
        if w in _TENS and w.endswith("y") and part % 100 == 0:
            part += _TENS[w]
        elif w in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine") and part % 10 == 0 and part % 100 != 10:
            part += _ONES[w]
        elif w in ("ten", "eleven", "twelve") or w.endswith("teen") and w in _TEENS:
            if part % 100:
                break
            part += _TEENS[w]
        elif w == "hundred" and 0 < part < 10:
            part *= 100
        elif w == "thousand" and 0 < part < 1000:
            total, part = part * 1000, 0
        elif w == "and" and any_ and words[j - 1] in ("hundred", "thousand") and j + 1 < len(words) and words[j + 1] in {**_ONES, **_TEENS, **_TENS}:
            j += 1
            continue
        else:
            break
        any_ = True
        j += 1
    return (total + part, j - i) if any_ else None


def found(text) -> list:
    """[(the words, the figure as it is written, clear)] in their order. clear: a number for certain; a lone small word
    ("zwei", "acht", "der erste") is not, for it may mean much else."""
    raw = re.findall(r"\d+(?:[.,]\d+)*|[^\W\d_]+|€|[,;.!?:]", str(text))
    words = [w.lower() for w in raw]
    out, i = [], 0

    def number(k):
        """(value, words used) at k, written as words."""
        if k >= len(words):
            return None
        if words[k] in {**_ONES, **_TEENS, **_TENS} and re.fullmatch(r"[a-z]+", words[k]) and (e := _english(words, k)):
            return e
        n = of_word(words[k])
        return None if n is None else (n, 1)

    while i < len(words):
        n = number(i)
        if n is None:
            o = _ordinal(words[i])
            if o:
                clear = o > 12 or i + 1 < len(words) and bool(_MONTH.fullmatch(words[i + 1]) or _ordinal(words[i + 1]))
                out.append((raw[i], str(o), clear))
            i += 1
            continue
        value, used = n
        j = i + used
        if value >= 20 and value % 10 == 0 and value < 100 and j < len(words) and words[i] in _TENS and words[i].endswith("ty") and (o := _ORDINALS.get(words[j])) and o < 10 and words[j].isascii():
            out.append((" ".join(raw[i:j + 1]), str(value + o), True))         # "twenty first"
            i = j + 1
            continue
        after = words[j] if j < len(words) else ""
        # "zwei komma fünf", "three point five": the digits one by one, or "komma fünfundsiebzig"
        if after in ("komma", "point") and (m := number(j + 1)):
            digits, k = "", j + 1
            while (m := number(k)) and len(digits) < 6:
                digits += str(m[0])
                k += m[1]
            out.append((" ".join(raw[i:k]), f"{value}.{digits}", True))
            i = k
            continue
        if _EURO.fullmatch(after):
            k = j + 1 + (j + 1 < len(words) and words[j + 1] in ("und", "and"))
            m = number(k)
            if m and 1 <= m[0] <= 99 and (k + m[1] >= len(words) or not _EURO.fullmatch(words[k + m[1]])) and (m[0] >= 10 or k + m[1] < len(words) and _CENT.fullmatch(words[k + m[1]])):
                k += m[1] + (k + m[1] < len(words) and bool(_CENT.fullmatch(words[k + m[1]])))
                out.append((" ".join(raw[i:k]), f"{value}.{m[0]:02d}", True))
                i = k
                continue
        if after in ("uhr",) and (m := number(j + 1)) and 1 <= m[0] <= 59 and value <= 24:
            out.append((" ".join(raw[i:j + 1 + m[1]]), f"{value}:{m[0]:02d}", True))
            i = j + 1 + m[1]
            continue
        m = number(j)
        if m and 10 <= m[0] <= 99 and value <= 999 and words[i] not in ("ein", "eine", "einen", "einem", "einer") and not (j + m[1] < len(words) and _UNIT.fullmatch(words[j + m[1]])):
            at = ":" if value <= 24 and m[0] <= 59 and i and words[i - 1] in ("um", "gegen", "ab", "bis", "at", "until", "till", "around") else "."
            out.append((" ".join(raw[i:j + m[1]]), f"{value}{at}{m[0]:02d}", True))      # "zwölf fünfzig" is a price, "um zwölf fünfzig" a time
            i = j + m[1]
            continue
        clear = value > 12 or bool(_UNIT.fullmatch(after)) and words[i] not in ("ein", "eine", "einen", "einem", "einer")
        out.append((" ".join(raw[i:j]), str(value), clear))
        i = j
    return out


def digits(text) -> list:
    """The runs of digits of all of them, as they turn up in a field: "sechs euro zwanzig" gives 6 and 20."""
    return [d for _, figure, _ in found(text) for d in re.findall(r"\d+", figure)]


def line(text) -> str:
    """For the model, beside the task: what the said numbers are in figures; "" when there is nothing to be mistaken about."""
    clear = list(dict.fromkeys((w, f) for w, f, ok in found(text) if ok and (len(f) > 1)))
    if not clear:
        return ""
    return "The numbers of the task in figures, worked out by the program (where a figure is wanted, exactly these): " + "; ".join(f"“{w}” = {f}" for w, f in clear[:20])
