"""Mandarin text normalization for TTS, applied before punctuation normalization."""

import re
import unicodedata

_DIGITS = "零一二三四五六七八九"
_GROUP_UNITS = ("", "万", "亿")
_MAX_CARDINAL = 999_999_999_999

_LETTER_NAMES = {
    "A": "诶", "B": "比", "C": "西", "D": "迪", "E": "伊", "F": "艾弗",
    "G": "吉", "H": "艾尺", "I": "艾", "J": "杰", "K": "开", "L": "艾勒",
    "M": "艾姆", "N": "恩", "O": "欧", "P": "皮", "Q": "丘", "R": "阿尔",
    "S": "艾斯", "T": "提", "U": "优", "V": "维", "W": "达布流", "X": "艾克斯",
    "Y": "歪", "Z": "贼",
}

_CURRENCY_UNITS = {"¥": "元", "$": "美元", "€": "欧元", "£": "英镑"}
_RESIDUAL_SYMBOL_NAMES = {
    "@": "艾特", "|": "竖线", "\\": "反斜线", "/": "斜线",
    "*": "星号", "^": "尖号", "<": "小于号", ">": "大于号",
    "~": "波浪号", "_": "下划线", "`": "反引号", "$": "美元",
    "%": "百分号", "=": "等于", "&": "和",
}
_RESIDUAL_SYMBOL_TABLE = str.maketrans(_RESIDUAL_SYMBOL_NAMES)
_FINAL_SYMBOL_NAMES = {
    "+": "加", "-": "减", "*": "乘", "/": "除", "#": "井号",
    "&": "和", "%": "百分号", "=": "等于", "$": "美元", "~": "波浪号",
    "`": "反引号", "|": "竖线", "\\": "反斜线", "_": "下划线",
    "<": "小于号", ">": "大于号", "@": "艾特", "^": "尖号",
}
_FINAL_SYMBOL_TABLE = str.maketrans(_FINAL_SYMBOL_NAMES)
_UNIT_WORDS = {
    "km/h": "公里每小时",
    "km2": "平方公里", "km²": "平方公里",
    "km": "公里",
    "cm": "厘米",
    "mm": "毫米",
    "kg": "千克",
    "mg": "毫克",
    "ml": "毫升", "mL": "毫升",
    "m3": "立方米", "m³": "立方米",
    "m2": "平方米", "m²": "平方米",
    "°C": "摄氏度", "℃": "摄氏度",
    "°F": "华氏度", "℉": "华氏度",
    "KB": "千字节", "MB": "兆字节", "GB": "吉字节", "TB": "太字节", "PB": "拍字节",
    "B": "字节",
    "kHz": "千赫兹", "MHz": "兆赫兹", "GHz": "吉赫兹", "Hz": "赫兹",
    "kW": "千瓦", "MW": "兆瓦", "GW": "吉瓦", "W": "瓦",
    "mV": "毫伏", "kV": "千伏", "V": "伏",
    "mA": "毫安", "A": "安",
    "Ω": "欧姆",
    "rpm": "转每分钟", "mph": "英里每小时", "dB": "分贝", "px": "像素",
    "t": "吨", "h": "小时", "min": "分钟", "s": "秒", "ms": "毫秒", "us": "微秒",
    "kPa": "千帕", "MPa": "兆帕", "Pa": "帕", "bar": "巴",
    "g": "克",
    "L": "升",
    "m": "米",
}
_UNIT_ALTERNATION = "|".join(re.escape(unit) for unit in sorted(_UNIT_WORDS, key=len, reverse=True))
_LOWER_LATIN_WORDS = frozenset((
    "ai", "api", "app", "ar", "atm", "cfa", "ceo", "cfo", "cto", "coo", "cpa",
    "cpu", "css", "diy", "emba", "etc", "gps", "gpu", "hdd", "hr", "html", "http",
    "https", "id", "iot", "ip", "js", "kpi", "mba", "mr", "nfc", "ocr", "ok",
    "paas", "pc", "pdf", "phd", "pos", "pr", "qa", "qc", "ram", "rom", "saas",
    "sdk", "sim", "ssd", "tv", "ui", "url", "uri", "usb", "ux", "vip", "vr",
    "wifi", "xr",
))
_LATIN_RUN = re.compile(r"[A-Za-z]+")
_NUMBER_KEYWORDS = (
    "验证码", "校验码", "动态码", "密码", "口令", "取件码", "单号", "订单", "编号", "卡号",
    "尾号", "账号", "帐号", "账户", "电话", "手机", "座机", "传真", "邮编", "身份证", "护照",
    "车牌", "房号", "房间", "座位", "车次", "航班", "工号", "学号", "序号", "券码", "条码",
    "QQ", "微信",
)

# Changed for Brepper: the word has to stand right before the number (not 房间的面积是79平方米).
_AFTER_KEYWORD = re.compile("(?:" + "|".join(_NUMBER_KEYWORDS) + r")(?:号码|号)?(?:是|为|[:：])?\s*$")

_NUMBER = r"(?:(?<![\d%])[+-])?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_UNSIGNED_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MATH_OPS = {"+": "加", "-": "减", "*": "乘", "×": "乘", "÷": "除以"}
_COMPARISONS = {
    "≈": "约等于", "≠": "不等于",
    "<=": "小于等于", "≤": "小于等于",
    ">=": "大于等于", "≥": "大于等于",
    "<": "小于", ">": "大于",
}

_ROMAN_CARDINALS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二")
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_ROMAN_RE = re.compile(r"^M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
_PRE_TRANSLATION = {
    **{chr(0x2160 + index): text for index, text in enumerate(_ROMAN_CARDINALS)},
    **{chr(0x2170 + index): text for index, text in enumerate(_ROMAN_CARDINALS)},
    **{chr(0x2460 + index): f"{index + 1} " for index in range(20)},
    **{chr(0x2474 + index): f"{index + 1} " for index in range(20)},
    **{chr(0x2488 + index): f"{index + 1} " for index in range(20)},
    **{chr(0x24B6 + index): f"{chr(ord('A') + index)} " for index in range(26)},
    **{chr(0x24D0 + index): f"{chr(ord('A') + index)} " for index in range(26)},
    "〜": "~",
}
_PRE_TRANSLATION_TABLE = str.maketrans(_PRE_TRANSLATION)

# Japanese kana are deliberately approximated with Mandarin characters that
# suggest each kana's reading; this is a pronunciation approximation, not a
# translation. The long-vowel mark ー is the only deliberate deletion because
# it marks length rather than a syllable, and geminate っ/ッ becomes a pause.
_KANA_READINGS = (
    ("あア", "啊"), ("いイ", "衣"), ("うウ", "乌"), ("えエ", "诶"), ("おオ", "哦"),
    ("かカ", "卡"), ("きキ", "基"), ("くク", "库"), ("けケ", "科"), ("こコ", "扣"),
    ("さサ", "撒"), ("しシ", "西"), ("すス", "苏"), ("せセ", "瑟"), ("そソ", "搜"),
    ("たタ", "他"), ("ちチ", "七"), ("つツ", "次"), ("てテ", "特"), ("とト", "拖"),
    ("なナ", "那"), ("にニ", "尼"), ("ぬヌ", "努"), ("ねネ", "呢"), ("のノ", "诺"),
    ("はハ", "哈"), ("ひヒ", "希"), ("ふフ", "夫"), ("へヘ", "黑"), ("ほホ", "火"),
    ("まマ", "妈"), ("みミ", "米"), ("むム", "木"), ("めメ", "妹"), ("もモ", "魔"),
    ("やヤ", "呀"), ("ゆユ", "优"), ("よヨ", "哟"),
    ("らラ", "拉"), ("りリ", "里"), ("るル", "路"), ("れレ", "勒"), ("ろロ", "罗"),
    ("わワ", "哇"), ("をヲ", "哦"), ("んン", "恩"),
    ("がガ", "嘎"), ("ぎギ", "基"), ("ぐグ", "古"), ("げゲ", "格"), ("ごゴ", "国"),
    ("ざザ", "杂"), ("じジ", "机"), ("ずズ", "祖"), ("ぜゼ", "则"), ("ぞゾ", "佐"),
    ("だダ", "达"), ("ぢヂ", "机"), ("づヅ", "祖"), ("でデ", "得"), ("どド", "多"),
    ("ばバ", "巴"), ("びビ", "比"), ("ぶブ", "布"), ("べベ", "贝"), ("ぼボ", "波"),
    ("ぱパ", "趴"), ("ぴピ", "皮"), ("ぷプ", "普"), ("ぺペ", "配"), ("ぽポ", "坡"),
    ("ゔヴ", "乌"),
)
_SMALL_VOWEL_READINGS = (
    ("ぁァ", "啊"), ("ぃィ", "衣"), ("ぅゥ", "乌"), ("ぇェ", "诶"), ("ぉォ", "哦"),
)
_SMALL_YA_READINGS = (
    ("ゃャ", "呀"), ("ゅュ", "优"), ("ょョ", "哟"),
)
_KANA_TABLE = {
    kana: reading
    for pair, reading in (*_KANA_READINGS, *_SMALL_VOWEL_READINGS, *_SMALL_YA_READINGS)
    for kana in pair
}
# Combining voiced/semi-voiced marks are stripped only as a last resort after
# NFC composition; NFC normally turns か+U+3099 into が before this table runs.
_KANA_TABLE.update({
    "ゎ": "哇", "ヮ": "哇", "っ": "、", "ッ": "、", "ー": "",
    "゙": "", "゚": "",
})
_KANA_TRANSLATION_TABLE = str.maketrans(_KANA_TABLE)

_I_ROW_KANA_PAIRS = (
    "きキ", "しシ", "ちチ", "にニ", "ひヒ", "みミ",
    "りリ", "ぎギ", "じジ", "ぢヂ", "びビ", "ぴピ",
)
_KANA_COMBINATIONS = {
    kana_pair[side] + small_pair[side]: _KANA_TABLE[kana_pair[side]] + suffix
    for kana_pair in _I_ROW_KANA_PAIRS
    for small_pair, suffix in _SMALL_YA_READINGS
    for side in (0, 1)
}
_KANA_COMBINATION_RE = re.compile(
    "|".join(re.escape(key) for key in sorted(_KANA_COMBINATIONS, key=len, reverse=True))
)
_MAGNITUDE_UNITS = {
    "十万": 100_000,
    "百万": 1_000_000,
    "千万": 10_000_000,
    "十亿": 1_000_000_000,
    "百亿": 10_000_000_000,
    "千亿": 100_000_000_000,
    "亿": 100_000_000,
    "万": 10_000,
    "千": 1_000,
    "百": 100,
}
_MAGNITUDE_ALTERNATION = "|".join(
    re.escape(unit) for unit in sorted(_MAGNITUDE_UNITS, key=len, reverse=True)
)

_KEPT_PUNCTUATION = "，？！；：…（）"
_PUNCT_TO_HOLD = {char: chr(0xE000 + index) for index, char in enumerate(_KEPT_PUNCTUATION)}
_HOLD_TO_PUNCT = {hold: char for char, hold in _PUNCT_TO_HOLD.items()}

_PATTERN = re.compile("|".join((
    r"(?P<date>(?<!\d)(?P<dy>\d{4})[-/.](?P<dm>\d{1,2})[-/.](?P<dd>\d{1,2})(?!\d))",
    r"(?P<time>(?<!\d)(?P<th>\d{1,2})[:：](?P<tm>\d{2})(?:[:：](?P<ts>\d{2}))?(?!\d))",
    r"(?<!\d)(?P<score>(?P<score_left>\d{1,3}):(?P<score_right>\d{1,3})(?!\d))",
    r"(?<!\d)(?P<ipv4>(?P<ip1>\d{1,3})\.(?P<ip2>\d{1,3})\.(?P<ip3>\d{1,3})\.(?P<ip4>\d{1,3}))(?![\d.])",
    r"(?P<money_symbol>(?P<currency>[¥$€£])(?P<mwhole>(?:\d{1,3}(?:,\d{3})+|\d+))(?:\.(?P<mfrac>\d{1,2}))?(?![\d.]))",
    r"(?P<money_suffix>(?<!\d)(?P<swhole>(?:\d{1,3}(?:,\d{3})+|\d+))\.(?P<sfrac>\d{1,2})\s*(?P<sunit>元|块)(?!\d))",
    rf"(?P<math>(?<!\d)(?P<math_left>{_NUMBER})\s*(?:"
    rf"(?P<math_op>[+*×÷])\s*(?P<math_right>{_NUMBER})"
    rf"|-\s*(?P<math_minus_right>{_NUMBER})(?=\s*[=≈]))"
    rf"(?:\s*(?P<math_rel>[=≈])\s*(?P<math_result>{_NUMBER}))?(?!\d))",
    rf"(?P<comparison>(?<!\d)(?P<cmp_left>{_NUMBER})\s*"
    rf"(?P<cmp_op>≈|≠|<=|≤|>=|≥|<|>)\s*(?P<cmp_right>{_NUMBER})(?!\d))",
    rf"(?P<power>(?<!\d)(?P<pow_base>{_NUMBER})\s*\^\s*(?P<pow_exp>{_NUMBER})(?!\d))",
    r"(?P<percent>(?P<pnum>(?:(?<![\d%])[+-])?\d+(?:\.\d+)?)\s*(?P<psym>[%‰]))",
    rf"(?P<unit>(?<!\d)(?P<unum>{_NUMBER})(?P<uunit>{_UNIT_ALTERNATION})(?![A-Za-z0-9]))",
    r"(?P<mobile>(?<!\d)1[3-9]\d{9}(?!\d))",
    r"(?P<code>(?<!\d)\d{3,4}(?:-\d{3,8}){1,3}(?!\d))",
    rf"(?P<magnitude>(?<!\d)(?P<magnum>{_NUMBER})(?P<magunit>{_MAGNITUDE_ALTERNATION}))",
    r"(?P<roman>(?<![A-Za-z])(?P<roman_run>[IVXLCDM]{2,})(?=[期型级代世类]))",
    r"(?P<leading_zero>(?<![\d.])0\d+(?![\d.]))",
    r"(?P<fraction>(?P<frac_num>\d+(?:\.\d+)?)\s*/\s*(?P<frac_den>\d+(?:\.\d+)?))",
    r"(?P<hash_after>#(?P<hash_after_num>\d+))",
    r"(?P<hash_before>(?P<hash_before_num>\d+)#)",
    r"(?P<plusminus>±)(?=\d)",
    r"(?P<degree>(?<=\d)°(?![CF]))",
    r"(?P<letter_plusplus>(?P<pp_letter>[A-Za-z])\+\+)",
    r"(?P<amp>&)",
    rf"(?P<range>(?<!\d)(?P<first>{_NUMBER})\s*[-~～]\s*(?P<second>{_NUMBER})(?!\d))",
    rf"(?P<number>(?<!\d)(?P<num>{_NUMBER}))",
)), re.UNICODE)

_UPPER_LATIN = re.compile(r"(?<![A-Za-z])[A-Z]+(?![A-Za-z])")
_LATIN_DOT = re.compile(r"(?:(?<=[A-Za-z])\.(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])\.(?=[A-Za-z]))")
_LATIN_DASH = re.compile(r"(?<=[A-Za-z])-(?=[A-Za-z])")
_ALNUM_DOT = re.compile(
    r"(?<=[A-Za-z0-9零一二三四五六七八九十百千万亿])\.(?=[A-Za-z0-9零一二三四五六七八九十百千万亿])"
)
_CJK_SLASH = re.compile(r"(?<=[\u4e00-\u9fff])/(?=[\u4e00-\u9fff])")
_CJK_DASH = re.compile(r"(?<=[\u4e00-\u9fff])[-~～](?=[\u4e00-\u9fff])")
_RATE_UNIT_CHARS = frozenset(
    "元角分块米里斤克吨升瓦伏安欧度秒时天周月年人次件台个张本份题页字步倍折成层楼号位名组批趟场小"
)


def _digits_zh(digits):
    """Read every digit on its own, e.g. for phone numbers and years."""
    return "".join(_DIGITS[int(digit)] for digit in digits)


def _group_zh(group, number_start=False):
    """Read a 1..9999 group without its 万/亿 suffix."""
    result = ""
    pending_zero = False
    for value, unit in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        digit = (group // value) % 10
        if digit == 0:
            if result:
                pending_zero = True
            continue
        if pending_zero:
            result += _DIGITS[0]
            pending_zero = False
        if number_start and not result and unit == "十" and digit == 1:
            result += "十"
        else:
            result += _DIGITS[digit] + unit
    return result


def _int_zh(digits):
    """Integer digits -> Mandarin cardinal, falling back to digit-by-digit out of range."""
    if not digits:
        return ""
    if len(digits) > 30:
        return _digits_zh(digits)
    value = int(digits)
    if value > _MAX_CARDINAL:
        return _digits_zh(digits)
    if value == 0:
        return _DIGITS[0]
    groups = []
    while value:
        groups.append(value % 10000)
        value //= 10000
    result = ""
    pending_zero = False
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if group == 0:
            if result:
                pending_zero = True
            continue
        if result and (pending_zero or group < 1000):
            result += _DIGITS[0]
        result += _group_zh(group, number_start=not result) + _GROUP_UNITS[index]
        pending_zero = False
    return result


def _cardinal_decimal_zh(raw):
    """Signed comma-grouped integer or decimal -> Mandarin cardinal text."""
    sign = ""
    if raw.startswith("-"):
        sign = "负"
        raw = raw[1:]
    elif raw.startswith("+"):
        sign = "正"
        raw = raw[1:]
    raw = raw.replace(",", "")
    if "." in raw:
        whole, fraction = raw.split(".", 1)
        text = _int_zh(whole) + "点" + _digits_zh(fraction)
    else:
        text = _int_zh(raw)
    return sign + text


def _currency_zh(whole_raw, fraction, unit):
    """Currency amount -> Mandarin with 元/角/分, omitting a zero whole part."""
    whole_text = whole_raw.replace(",", "")
    whole_is_zero = not whole_text.strip("0")
    if fraction is None:
        return _int_zh(whole_text) + unit
    first = int(fraction[0])
    second = int(fraction[1]) if len(fraction) > 1 else 0
    if whole_is_zero and (first or second):
        result = ""
    else:
        result = _int_zh(whole_text) + unit
    if first:
        result += _DIGITS[first] + "角"
    if second:
        if first == 0 and not whole_is_zero:
            result += _DIGITS[0]
        result += _DIGITS[second] + "分"
    return result


def _date_zh(year, month, day):
    month_value, day_value = int(month), int(day)
    if not 1 <= month_value <= 12 or not 1 <= day_value <= 31:
        return None
    return (_digits_zh(year) + "年" + _int_zh(str(month_value)) + "月"
            + _int_zh(str(day_value)) + "日")


def _time_zh(hour, minute, second):
    hour_value, minute_value = int(hour), int(minute)
    second_value = int(second) if second is not None else None
    if not 0 <= hour_value <= 23 or not 0 <= minute_value <= 59:
        return None
    if second_value is not None and not 0 <= second_value <= 59:
        return None
    result = _int_zh(str(hour_value)) + "点"
    if minute_value:
        if minute_value < 10:
            result += _DIGITS[0] + _int_zh(str(minute_value)) + "分"
        else:
            result += _int_zh(str(minute_value)) + "分"
    if second_value is not None:
        result += _int_zh(str(second_value)) + "秒"
    return result


def _number_zh(match):
    raw = match.group("num")
    sign = ""
    if raw.startswith("-"):
        sign = "负"
        raw = raw[1:]
    elif raw.startswith("+"):
        sign = "正"
        raw = raw[1:]
    raw = raw.replace(",", "")
    if "." in raw:
        whole, fraction = raw.split(".", 1)
        return sign + _int_zh(whole) + "点" + _digits_zh(fraction)
    if len(raw) > 1 and raw.startswith("0"):
        return sign + _digits_zh(raw)
    if len(raw) == 4 and match.string[match.end():match.end() + 1] == "年":
        return sign + _digits_zh(raw)
    if _AFTER_KEYWORD.search(match.string[max(0, match.start() - 10):match.start()]):
        return sign + _digits_zh(raw)
    if len(raw) == 8 or len(raw) > 12:
        return sign + _digits_zh(raw)
    return sign + _int_zh(raw)


def _roman_to_int(run):
    """Convert a valid uppercase Roman numeral run to an integer."""
    total = 0
    previous = 0
    for char in reversed(run):
        value = _ROMAN_VALUES[char]
        if value < previous:
            total -= value
        else:
            total += value
            previous = value
    return total


def _magnitude_zh(raw, unit):
    """Multiply a decimal digit string by a magnitude unit using exact integers."""
    sign = ""
    if raw.startswith("-"):
        sign = "负"
        raw = raw[1:]
    elif raw.startswith("+"):
        sign = "正"
        raw = raw[1:]
    raw = raw.replace(",", "")
    whole, _, fraction = raw.partition(".")
    if len(whole) + len(fraction) > 30:
        result = _digits_zh(whole)
        if fraction:
            result += "点" + _digits_zh(fraction)
        return sign + result + unit
    scale = 10 ** len(fraction)
    product = int(whole + fraction) * _MAGNITUDE_UNITS[unit]
    product_whole, remainder = divmod(product, scale)
    result = _int_zh(str(product_whole))
    if remainder:
        digits = str(remainder).rjust(len(fraction), "0").rstrip("0")
        result += "点" + _digits_zh(digits)
    return sign + result


def _prepass(text):
    """Expand list markers, Roman numerals, and Japanese kana before NFKC."""
    text = _KANA_COMBINATION_RE.sub(
        lambda match: _KANA_COMBINATIONS[match.group(0)], text
    )
    text = text.translate(_KANA_TRANSLATION_TABLE)
    return text.translate(_PRE_TRANSLATION_TABLE)


def _lower_latin_zh(match):
    """Convert any latin run to letter names; the whitelist now produces the same result."""
    run = match.group(0)
    if len(run) == 1 or run in _LOWER_LATIN_WORDS:
        return "".join(_LETTER_NAMES[char.upper()] for char in run)
    return "".join(_LETTER_NAMES[char.upper()] for char in run)


def _finalize_symbols(text):
    """Resolve any printable ASCII symbols that survived earlier rules."""
    text = _LATIN_DASH.sub("到", text)
    text = _ALNUM_DOT.sub("点", text)
    return text.translate(_FINAL_SYMBOL_TABLE)


def _cjk_slash_zh(match):
    """Read a slash between CJK characters as 每 only in a per-unit/rate context."""
    left = match.string[match.start() - 1]
    right = match.string[match.end()]
    if left in _RATE_UNIT_CHARS or right in _RATE_UNIT_CHARS:
        return "每"
    return "斜线"


def _replace(match):
    if match.group("date"):
        text = _date_zh(match.group("dy"), match.group("dm"), match.group("dd"))
        return match.group(0) if text is None else text
    if match.group("time"):
        text = _time_zh(match.group("th"), match.group("tm"), match.group("ts"))
        return match.group(0) if text is None else text
    if match.group("score"):
        return (_cardinal_decimal_zh(match.group("score_left")) + "比"
                + _cardinal_decimal_zh(match.group("score_right")))
    if match.group("ipv4"):
        return "点".join(
            _int_zh(match.group(f"ip{index}")) for index in range(1, 5)
        )
    if match.group("money_symbol"):
        return _currency_zh(match.group("mwhole"), match.group("mfrac"),
                            _CURRENCY_UNITS[match.group("currency")])
    if match.group("money_suffix"):
        return _currency_zh(match.group("swhole"), match.group("sfrac"), match.group("sunit"))
    if match.group("math"):
        op = match.group("math_op")
        right = match.group("math_right") if op is not None else match.group("math_minus_right")
        if op is None:
            op = "-"
        result = (_cardinal_decimal_zh(match.group("math_left")) + _MATH_OPS[op]
                  + _cardinal_decimal_zh(right))
        relation = match.group("math_rel")
        if relation:
            result += ("等于" if relation == "=" else "约等于")
            result += _cardinal_decimal_zh(match.group("math_result"))
        return result
    if match.group("comparison"):
        return (_cardinal_decimal_zh(match.group("cmp_left"))
                + _COMPARISONS[match.group("cmp_op")]
                + _cardinal_decimal_zh(match.group("cmp_right")))
    if match.group("power"):
        return (_cardinal_decimal_zh(match.group("pow_base")) + "的"
                + _cardinal_decimal_zh(match.group("pow_exp")) + "次方")
    if match.group("percent"):
        pnum = match.group("pnum")
        sign = ""
        if pnum.startswith("-"):
            sign = "负"
            pnum = pnum[1:]
        elif pnum.startswith("+"):
            sign = "正"
            pnum = pnum[1:]
        prefix = "百分之" if match.group("psym") == "%" else "千分之"
        return sign + prefix + _cardinal_decimal_zh(pnum)
    if match.group("unit"):
        return _cardinal_decimal_zh(match.group("unum")) + _UNIT_WORDS[match.group("uunit")]
    if match.group("mobile"):
        return _digits_zh(match.group("mobile"))
    if match.group("code"):
        return _digits_zh(match.group("code").replace("-", ""))
    if match.group("magnitude"):
        return _magnitude_zh(match.group("magnum"), match.group("magunit"))
    if match.group("roman"):
        run = match.group("roman_run")
        if _ROMAN_RE.fullmatch(run) is None:
            return match.group(0)
        return _int_zh(str(_roman_to_int(run)))
    if match.group("leading_zero"):
        return _digits_zh(match.group("leading_zero"))
    if match.group("fraction"):
        return (_cardinal_decimal_zh(match.group("frac_den")) + "分之"
                + _cardinal_decimal_zh(match.group("frac_num")))
    if match.group("hash_after"):
        return _cardinal_decimal_zh(match.group("hash_after_num")) + "号"
    if match.group("hash_before"):
        return _cardinal_decimal_zh(match.group("hash_before_num")) + "号"
    if match.group("plusminus"):
        return "正负"
    if match.group("degree"):
        return "度"
    if match.group("letter_plusplus"):
        return _LETTER_NAMES[match.group("pp_letter").upper()] + "加加"
    if match.group("amp"):
        return "和"
    if match.group("range"):
        return _cardinal_decimal_zh(match.group("first")) + "到" + _cardinal_decimal_zh(match.group("second"))
    return _number_zh(match)


def normalize(text):
    """Normalize Mandarin text for TTS while leaving uncovered content untouched."""
    text = unicodedata.normalize("NFC", text)
    text = _prepass(text)
    text = unicodedata.normalize("NFKC", text.translate(str.maketrans(_PUNCT_TO_HOLD)))
    text = text.translate(str.maketrans(_HOLD_TO_PUNCT)).replace("·", " ")
    text = _LATIN_DOT.sub("点", text)
    text = _PATTERN.sub(_replace, text)
    text = _CJK_SLASH.sub(_cjk_slash_zh, text)
    text = _CJK_DASH.sub("到", text)
    text = text.translate(_RESIDUAL_SYMBOL_TABLE)
    text = _LATIN_DASH.sub("到", text)
    text = _UPPER_LATIN.sub(lambda match: "".join(_LETTER_NAMES[char] for char in match.group(0)), text)
    text = _LATIN_RUN.sub(_lower_latin_zh, text)
    text = _finalize_symbols(text)
    return text.strip()
