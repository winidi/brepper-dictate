"""Digits, times, dates, prices, units and Latin names in Arabic words with their vowel marks. Written for Brepper; the number words,
the names of the letters and the rough way to write a Latin word in Arabic letters come from numbers.py of tiny-voca-arabic-v2.1."""
import re

ONES = ["صِفْر", "وَاحِد", "اِثْنَانِ", "ثَلَاثَة", "أَرْبَعَة", "خَمْسَة", "سِتَّة", "سَبْعَة", "ثَمَانِيَة", "تِسْعَة", "عَشَرَة"]
SHE = ["صِفْر", "وَاحِدَة", "اِثْنَتَانِ", "ثَلَاث", "أَرْبَع", "خَمْس", "سِتّ", "سَبْع", "ثَمَانِي", "تِسْع", "عَشْر"]
TENS = ["", "", "عِشْر", "ثَلَاث", "أَرْبَع", "خَمْس", "سِتّ", "سَبْع", "ثَمَان", "تِسْع"]
HUNDREDS = ["", "مِئَة", "مِئَت", "ثَلَاثُمِئَة", "أَرْبَعُمِئَة", "خَمْسُمِئَة", "سِتُّمِئَة", "سَبْعُمِئَة", "ثَمَانِمِئَة", "تِسْعُمِئَة"]
SCALES = [(10 ** 9, "مِلْيَار", "مِلْيَارَات"), (10 ** 6, "مِلْيُون", "مَلَايِين"), (1000, "أَلْف", "آلَاف")]
HOURS = ["", "الوَاحِدَة", "الثَّانِيَة", "الثَّالِثَة", "الرَّابِعَة", "الخَامِسَة", "السَّادِسَة", "السَّابِعَة", "الثَّامِنَة", "التَّاسِعَة", "العَاشِرَة", "الحَادِيَةَ عَشْرَة", "الثَّانِيَةَ عَشْرَة"]
DAYS = ["", "الأَوَّلِ", "الثَّانِي", "الثَّالِثِ", "الرَّابِعِ", "الخَامِسِ", "السَّادِسِ", "السَّابِعِ", "الثَّامِنِ", "التَّاسِعِ", "العَاشِرِ"]
MONTHS = ["", "يَنَايِر", "فِبْرَايِر", "مَارِس", "أَبْرِيل", "مَايُو", "يُونْيُو", "يُولْيُو", "أَغُسْطُس", "سِبْتَمْبَر", "أُكْتُوبَر", "نُوفَمْبَر", "دِيسَمْبَر"]
PLAIN = "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()
MONEY = {"$": ("دُولَار", "سِنْتًا"), "€": ("يُورُو", "سِنْتًا"), "£": ("جُنَيْه", "بِنْسًا"), "دولار": ("دُولَار", "سِنْتًا"), "دولارا": ("دُولَارًا", "سِنْتًا"), "يورو": ("يُورُو", "سِنْتًا"), "جنيه": ("جُنَيْه", "قِرْشًا"), "ريال": ("رِيَال", "هَلَلَة"), "درهم": ("دِرْهَم", "فِلْسًا")}
UNITS = {"km/h": "كِيلُومِتْرًا فِي السَّاعَة", "km": "كِيلُومِتْر", "cm": "سَنْتِيمِتْر", "mm": "مِلِّيمِتْر", "m": "مِتْر", "kg": "كِيلُوغْرَام", "g": "غْرَام", "KB": "كِيلُوبَايْت", "MB": "مِيغَابَايْت", "GB": "غِيغَابَايْت", "TB": "تِيرَابَايْت",
         "°C": "دَرَجَة مِئَوِيَّة", "°F": "دَرَجَة فِهْرِنْهَايْت", "°": "دَرَجَة", "l": "لِتْر", "L": "لِتْر"}
# Plurals of feminine nouns after 3 to 10: ثلاث رسائل, but ثلاثة ملفات.
_SHE_MANY = frozenset("دقائق ساعات رسائل مرات صور صفحات سنوات درجات نقاط كلمات مكالمات ليرات مقالات نتائج علامات شركات مدن خطوات ثوان ثواني نسخ قوائم ليال ليالي نوافذ غرف سيارات محطات طائرات قطع أغان أغاني قنوات خدمات إضافات أسئلة".split()) - {"أسئلة"}
NAMES = {"google chrome": "جُوجِل كْرُوم", "google": "جُوجِل", "chrome": "كْرُوم", "firefox": "فَايَرْفُوكْس", "windows": "وِينْدُوز", "microsoft": "مَايْكْرُوسُوفْت", "word": "وُورْد", "excel": "إِكْسِل", "outlook": "آوْتْلُوك", "whatsapp": "وَاتْسَاب", "facebook": "فِيسْبُوك",
         "youtube": "يُوتْيُوب", "instagram": "إِنْسْتَغْرَام", "twitter": "تُوِيتَر", "telegram": "تِلِيغْرَام", "netflix": "نِتْفِلِيكْس", "amazon": "أَمَازُون", "apple": "آبِل", "iphone": "آيْفُون", "ipad": "آيْبَاد", "android": "أَنْدْرُويْد", "samsung": "سَامْسُونْغ", "gmail": "جِيمِيل",
         "wi-fi": "وَايْ فَايْ", "wifi": "وَايْ فَايْ", "bluetooth": "بُلُوتُوث", "email": "بَرِيدٌ إِلِكْتِرُونِيّ", "e-mail": "بَرِيدٌ إِلِكْتِرُونِيّ", "online": "أُونْلَايْن", "app": "تَطْبِيق", "ok": "مُوَافِق", "downloads": "التَّنْزِيلَات", "desktop": "سَطْحُ الْمَكْتَب", "settings": "الإِعْدَادَات"}
LETTERS = {"A": "إيه", "B": "بي", "C": "سي", "D": "دي", "E": "إي", "F": "إف", "G": "جي", "H": "إتش", "I": "آي", "J": "جاي", "K": "كي", "L": "إل", "M": "إم", "N": "إين", "O": "أُو", "P": "بي",
           "Q": "كيو", "R": "آر", "S": "إس", "T": "تي", "U": "يو", "V": "فِي", "W": "دبليو", "X": "إكس", "Y": "واي", "Z": "زد"}
_TWO = [("sh", "ش"), ("ch", "تش"), ("th", "ث"), ("ph", "ف"), ("gh", "غ"), ("kh", "خ"), ("oo", "و"), ("ee", "ي"), ("ou", "و"), ("ck", "ك"), ("qu", "كو")]
_ONE = {"a": "ا", "b": "ب", "c": "ك", "d": "د", "e": "ي", "f": "ف", "g": "غ", "h": "ه", "i": "ي", "j": "ج", "k": "ك", "l": "ل", "m": "م", "n": "ن", "o": "و", "p": "ب", "q": "ك", "r": "ر", "s": "س", "t": "ت", "u": "و", "v": "ف", "w": "و", "x": "كس", "y": "ي", "z": "ز"}
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬٪", "01234567890123456789.,%")
_N = r"\d{1,3}(?:,\d{3})+|\d+"
TANWEEN, U, I = "ٌ", "ُ", "ِ"


def _bare(text):
    return re.sub("[ً-ْٰ]", "", text)


def _small(n, she, of, end):
    """1 to 999. end: the case, ُ or ِ; of: a noun follows and is counted by the last word."""
    ones, un, parts = SHE if she else ONES, "ُونَ" if end == U else "ِينَ", []
    if n >= 100:
        h, n = divmod(n, 100)
        parts.append(HUNDREDS[2] + ("َا" if end == U else "َيْ") + ("" if of and not n else "نِ") if h == 2 else HUNDREDS[h] + (end if of and not n else {U: "ٌ", I: "ٍ"}[end]))
    if 0 < n <= 10:
        parts.append(ones[n] + ("" if ones[n][-1] in "ِي" else end if of and n > 2 else {U: "ٌ", I: "ٍ"}[end]))
    elif 10 < n < 20:
        first = {1: "إِحْدَى" if she else "أَحَدَ", 2: ("اِثْنَتَا" if she else "اِثْنَا") if end == U else ("اِثْنَتَيْ" if she else "اِثْنَيْ")}.get(n - 10) or ones[n - 10] + ("" if ones[n - 10][-1] == "ي" else "َ")
        parts.append(first + (" عَشْرَةَ" if she else " عَشَرَ"))
    elif n:
        t, o = divmod(n, 10)
        if o:
            parts.append({1: "إِحْدَى", 2: "اِثْنَتَانِ" if end == U else "اِثْنَتَيْنِ"}.get(o) if she and o < 3 else "ثَمَانٍ" if she and o == 8 else "اِثْنَيْنِ" if o == 2 and end == I else ones[o] + ("" if ones[o][-1] == "ِ" else {U: "ٌ", I: "ٍ"}[end]))
        parts.append(TENS[t] + un)
    return parts


def words(n, she=False, of=False, end=U):
    if n == 0:
        return ONES[0]
    if n >= 10 ** 12:
        return " ".join(ONES[int(d)] for d in str(n))
    parts = []
    for value, one, many in SCALES:
        k, n = divmod(n, value)
        if k == 1:
            parts.append([one + (end if of and not n else {U: "ٌ", I: "ٍ"}[end])])
        elif k == 2:
            parts.append([one + ("َا" if end == U else "َيْ") + ("" if of and not n else "نِ")])
        elif k:
            few = 3 <= k % 100 <= 10
            parts.append(_small(k, False, True, end))
            parts[-1][-1] += " " + (many + ("ٍ" if many == "آلَاف" else "َ" if many == "مَلَايِين" else "ٍ") if few else one + ("ٍ" if k % 100 == 0 else "ًا"))
    parts = [p for some in parts for p in some] + (_small(n, she, of, end) if n else [])
    return " وَ".join(parts)


_AFTER_I = re.compile(r"(?:(?:^|\s)[وف]?(?:من|إلى|في|على|عن|خلال|حوالي|نحو|قبل|بعد|منذ|لمدة|بنسبة|بسعر|كل|بين|لنحو|تقريبا)\s+|(?:^|\s)[وف]?[بلك])$")


def _number(raw, after="", before=""):
    """raw as it is written, after and before: the text around it."""
    whole, _, part = raw.replace(",", "").partition(".")
    if len(whole) > 6 and "," not in raw and not part or len(whole) > 1 and whole[0] == "0":
        return " ".join(ONES[int(d)] for d in whole)
    if part:
        return words(int(whole)) + " فَاصِلَة " + (words(int(part)) if part[0] != "0" else " ".join(ONES[int(d)] for d in part))
    n, noun = int(whole), (re.match(r"\s*([ء-ي]+)", _bare(after)) or [""])[1] if re.match(r"\s*([ء-ي]+)", _bare(after)) else ""
    if noun[:2] in ("في", "من", "با", "لل", "إل", "عل") or noun[:1] == "و":
        noun = ""
    she = noun in _SHE_MANY if 3 <= n % 100 <= 10 else noun.endswith("ة")
    return words(n, she, bool(noun), I if _AFTER_I.search(_bare(before)) else U)


def _time(m):
    before, hour, minute, after = m[1] or "", int(m[2]), int(m[3]), m[4] or ""
    if hour > 24 or minute > 59:
        return m[0]
    late, h = "" if after else " مَسَاءً" if 12 < hour < 24 else " لَيْلًا" if hour in (0, 24) else "", (hour - 1) % 12 + 1 if hour else 12
    if minute == 45:
        h, rest = h % 12 + 1, " إِلَّا رُبْعًا"
    else:
        rest = {0: "", 15: "ِ وَالرُّبْع", 30: "ِ وَالنِّصْف"}.get(minute, None)
        if rest is None:
            rest = "ِ وَ" + (words(minute, True, 3 <= minute <= 10, I) + (" دَقَائِق" if 3 <= minute <= 10 else " دَقِيقَة"))
    return f"{before or 'السَّاعَةِ '}{HOURS[h]}{rest}{late}{' ' + after if after else ''}"


def _day(n):
    if n <= 10:
        return DAYS[n]
    t, o = divmod(n, 10)
    if n < 20:
        return ("الحَادِيَ" if o == 1 else DAYS[o].rstrip("ِ") + ("َ" if o != 2 else "َ")) + " عَشَرَ"
    ten = "ال" + {2: "عِشْرِينَ", 3: "ثَّلَاثِينَ"}[t]
    return ("الحَادِي" if o == 1 else DAYS[o]) + " وَ" + ten if o else ten


def _date(day, month, year):
    if not 1 <= day <= 31 or not 1 <= month <= 12:
        return None
    return f"{_day(day)} مِنْ {MONTHS[month]}" + (f" {words(int(year), end=I)}" if year else "")


def _money(whole, part, unit, after=""):
    big, small = MONEY[unit]
    n = int(whole.replace(",", ""))
    text = words(n, of=True) + " " + big
    if part and int(part):
        cents = int(part.ljust(2, "0"))
        text += " وَ" + words(cents) + " " + small
    return text


def _latin(m):
    before, word = m[1], m[2]
    known = NAMES.get(word.lower())
    if known:
        said = known
    elif len(word) == 1 or re.fullmatch(r"[A-Z]{2,6}s?", word) or any(c.isdigit() for c in word):
        said = " ".join(LETTERS[c] if c in LETTERS else words(int(c)) for c in re.findall(r"[A-Z]|\d+", word.upper()))
    else:
        w, said, i = word.lower(), "", 0
        while i < len(w):
            two = next((b for a, b in _TWO if w.startswith(a, i)), "")
            if two:
                said, i = said + two, i + 2
                continue
            c, i = w[i], i + 1
            if c == "e" and i == len(w) and len(w) > 2:
                continue
            said += {"a": "ا", "e": "إ", "i": "إ", "o": "أو", "u": "أو"}[c] if i == 1 and c in "aeiou" else _ONE.get(c, "")
    return (f"{before} " if before else " ") + said + " "


_SEP = r"\s*(?:من\s+)?"
_RULES = [
    (re.compile(r"(?<![\w.])(\d{4})-(\d{1,2})-(\d{1,2})(?![\w.])"), lambda m: _date(int(m[3]), int(m[2]), m[1]) or m[0]),
    (re.compile(r"(?<![\w./])(\d{1,2})[./](\d{1,2})[./](\d{4})(?![\w/])"), lambda m: _date(int(m[1]), int(m[2]), m[3]) or m[0]),
    (re.compile(rf"(?<![\d.,:])(\d{{1,2}}){_SEP}({'|'.join(PLAIN)})(?:\s+(?:عام\s+|سنة\s+)?(\d{{4}})(?!\d))?(?![ء-ي])"), lambda m: _date(int(m[1]), PLAIN.index(m[2]) + 1, m[3]) or m[0]),
    (re.compile(r"(?<=عام )(\d{4})(?!\d)|(?<=سنة )(\d{4})(?!\d)"), lambda m: words(int(m[0]), end=I)),
    (re.compile(rf"(?<![ء-ي])({'|'.join(PLAIN)})\s+(\d{{4}})(?!\d)"), lambda m: f"{MONTHS[PLAIN.index(m[1]) + 1]} {words(int(m[2]), end=I)}"),
    (re.compile(r"(الساعة\s+)?(?<![\d.,:])(\d{1,2}):(\d{2})(?![\d:])(?:\s*(صباحا|صباحًا|مساء|مساءً|ظهرا|ليلا|بعد الظهر))?"), _time),
    (re.compile(r"(?<=الساعة )(\d{1,2})(?!\d|[.,:]\d)"), lambda m: HOURS[(int(m[1]) - 1) % 12 + 1] + (" مَسَاءً" if 12 < int(m[1]) < 24 else "") if 0 < int(m[1]) < 25 else m[0]),
    (re.compile(rf"([$€£])\s?({_N})(?:\.(\d{{1,2}}))?(?!\d)"), lambda m: _money(m[2], m[3], m[1])),
    (re.compile(rf"(?<![\d.,])({_N})(?:\.(\d{{1,2}}))?\s?([$€£])"), lambda m: _money(m[1], m[2], m[3])),
    (re.compile(rf"(?<![\d.,])({_N})\.(\d{{1,2}})\s(دولارا|دولار|يورو|جنيه|ريال|درهم)(?![ء-ي])"), lambda m: _money(m[1], m[2], m[3])),
    (re.compile(rf"(?<![\w.,])([-−]?)(\d+)\s?°C?(?![A-Za-z])"), lambda m: ("نَاقِصْ " if m[1] else "") + words(int(m[2]), True, True) + (" دَرَجَاتٍ" if 3 <= int(m[2]) % 100 <= 10 else " دَرَجَة") + (" مِئَوِيَّة" if m[0].endswith("C") else "")),
    (re.compile(rf"(?<=\d)\s?({'|'.join(map(re.escape, sorted(UNITS, key=len, reverse=True)))})(?![A-Za-z])"), lambda m: " " + UNITS[m[1]]),
    (re.compile(r"(?<=\d)\s?%"), lambda m: " بِالْمِئَة"),
    (re.compile(r"(?<=\d)\s?[-–]\s?(?=\d)"), lambda m: " إِلَى "),
    (re.compile(r"(?<![\w.,])[-−](?=\d)"), lambda m: "نَاقِصْ "),
    (re.compile(r"(?<=\d)\.(?=\d+\.\d)|(?<=\.\d)\.(?=\d)"), lambda m: " نُقْطَة "),
    (re.compile(rf"(?<![A-Za-z\d])({_N})(\.\d+)?(?![A-Za-z\d])"), lambda m: _number(m[0], m.string[m.end():m.end() + 40], m.string[max(0, m.start() - 20):m.start()])),
    (re.compile(r"(?i)(?<![a-z])(google chrome|wi-fi|e-mail)(?![a-z])"), lambda m: NAMES[m[0].lower()]),
    (re.compile(r"([ء-ي]{0,2})(?<![A-Za-z])([A-Za-z][A-Za-z0-9]*)"), _latin),
    (re.compile(r"\d+"), lambda m: " " + words(int(m[0])) + " "),
    (re.compile(r"&|\+"), lambda m: " وَ" if m[0] == "&" else " زَائِد "),
    (re.compile(r"(?<![ء-يً-ْ])و\s+(?=[ء-ي])"), lambda m: "وَ"),
]


def spoken(text):
    text = text.translate(_DIGITS).replace("ـ", "")
    for rule, say in _RULES:
        text = rule.sub(say, text)
    return re.sub(r"\s+", " ", text).strip()
