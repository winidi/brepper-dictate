"""Japanese numbers with their counters, prices, times, dates and phone numbers, as katakana. A number is a list of phrases."""
import re

_ONE = "ゼロ イチ ニ サン ヨン ゴ ロク ナナ ハチ キュー".split()
_DIGIT = "ゼロ イチ ニー サン ヨン ゴー ロク ナナ ハチ キュー".split()
_HUNDRED = {1: "ヒャク", 3: "サンビャク", 6: "ロッピャク", 8: "ハッピャク"}
_THOUSAND = {1: "セン", 3: "サンゼン", 8: "ハッセン"}


def phrases(n):
    """2027 -> ["ニセン", "ニジュー", "ナナ"]"""
    if n == 0:
        return ["ゼロ"]
    out = []
    for size, name in ((10 ** 12, "チョー"), (10 ** 8, "オク"), (10 ** 4, "マン")):
        many, n = divmod(n, size)
        if many:
            p = phrases(many)
            if name == "チョー":
                p[-1] = _hard(p[-1], "イハ十")
            if name == "マン" and many % 10 == 0 and many < 100:
                p[-1] += name
            else:
                p[-1] += name
            out += p
    thousand, hundred, ten, one = n // 1000, n // 100 % 10, n // 10 % 10, n % 10
    if thousand:
        out.append(("イッセン" if out else "") or _THOUSAND.get(thousand, _ONE[thousand] + "セン") if thousand == 1 else _THOUSAND.get(thousand, _ONE[thousand] + "セン"))
    if hundred:
        out.append(_HUNDRED.get(hundred, _ONE[hundred] + "ヒャク"))
    if ten:
        out.append(("" if ten == 1 else _ONE[ten]) + "ジュー")
    if one:
        if ten == 1:
            out[-1] += _ONE[one]
        else:
            out.append(_ONE[one])
    return out


def _hard(kana, which):
    """The last number word before a counter that shortens it: イチ+カイ -> イッカイ."""
    for end, new, sign in (("イチ", "イッ", "イ"), ("ロク", "ロッ", "ロ"), ("ハチ", "ハッ", "ハ"), ("ジュー", "ジュッ", "十"), ("ヒャク", "ヒャッ", "百"), ("ビャク", "ビャッ", "百"), ("ピャク", "ピャッ", "百")):
        if sign in which and kana.endswith(end):
            return kana[:-len(end)] + new
    return kana


def _last(p, old, new):
    return p[:-1] + [p[-1][:-len(old)] + new] if p[-1].endswith(old) else p


_VOICED = dict(zip("カキクケコサシスセソタチツテトハヒフヘホ", "ガギグゲゴザジズゼゾダヂヅデドバビブベボ"))
_POP = dict(zip("ハヒフヘホ", "パピプペポ"))
_DAYS = dict(enumerate("ツイタチ フツカ ミッカ ヨッカ イツカ ムイカ ナノカ ヨーカ ココノカ トーカ".split(), 1)) | {14: "ジューヨッカ", 20: "ハツカ", 24: "ニジューヨッカ"}
_THINGS = dict(enumerate("ヒトツ フタツ ミッツ ヨッツ イツツ ムッツ ナナツ ヤッツ ココノツ".split(), 1))

# counter: (reading, kind). Kinds: "" nothing changes; k, K, s, h: which numbers are shortened in front of it; v: 3 makes it voiced.
_COUNTERS = {
    "円": ("エン", "4"), "年間": ("ネンカン", "4"), "年": ("ネン", "4"), "年生": ("ネンセー", "4"), "時間": ("ジカン", "47"), "時": ("ジ", "479"), "月": ("ガツ", "m"), "か月": ("カゲツ", "k"), "ヶ月": ("カゲツ", "k"), "カ月": ("カゲツ", "k"), "ヵ月": ("カゲツ", "k"),
    "ヶ所": ("カショ", "k"), "か所": ("カショ", "k"), "カ所": ("カショ", "k"), "箇所": ("カショ", "k"), "か国": ("カコク", "k"), "カ国": ("カコク", "k"), "ヶ国": ("カコク", "k"),
    "週間": ("シューカン", "s"), "分間": ("フンカン", "h"), "分": ("フン", "h"), "秒間": ("ビョーカン", ""), "秒": ("ビョー", ""), "日間": ("ニチカン", "d"), "日": ("ニチ", "d"), "人": ("ニン", "p"), "名": ("メー", ""), "名様": ("メーサマ", ""),
    "回目": ("カイメ", "k"), "回": ("カイ", "k"), "個": ("コ", "k"), "件": ("ケン", "k"), "軒": ("ケン", "kv"), "階": ("カイ", "kv"), "曲": ("キョク", "k"), "機": ("キ", "k"), "口": ("クチ", ""), "行": ("ギョー", ""), "語": ("ゴ", ""), "号": ("ゴー", ""), "号室": ("ゴーシツ", ""), "号線": ("ゴーセン", ""),
    "歳": ("サイ", "s"), "才": ("サイ", "s"), "冊": ("サツ", "s"), "足": ("ソク", "sv"), "着": ("チャク", "s"), "通": ("ツー", "s"), "丁目": ("チョーメ", "s"), "点": ("テン", "s"), "頭": ("トー", "s"), "章": ("ショー", "s"), "種類": ("シュルイ", "s"), "社": ("シャ", "s"), "席": ("セキ", "s"), "隻": ("セキ", "s"), "世紀": ("セーキ", "s"),
    "本": ("ホン", "hv"), "匹": ("ヒキ", "hv"), "杯": ("ハイ", "hv"), "票": ("ヒョー", "h"), "泊": ("ハク", "h"), "発": ("ハツ", "h"), "百": ("ヒャク", ""),
    "枚": ("マイ", ""), "台": ("ダイ", ""), "番目": ("バンメ", ""), "番線": ("バンセン", ""), "番": ("バン", ""), "度": ("ド", ""), "倍": ("バイ", ""), "割": ("ワリ", ""), "位": ("イ", ""), "部": ("ブ", ""), "ページ": ("ページ", "十"), "文字": ("モジ", ""), "万円": ("マンエン", ""), "億円": ("オクエン", ""), "字": ("ジ", ""), "話": ("ワ", ""), "問": ("モン", ""), "両": ("リョー", ""), "列": ("レツ", ""),
    "つ": ("ツ", "t"), "パーセント": ("パーセント", "十"), "%": ("パーセント", "十"), "ドル": ("ドル", ""), "ユーロ": ("ユーロ", ""), "ポンド": ("ポンド", ""), "キロ": ("キロ", "K"), "メートル": ("メートル", ""), "センチ": ("センチ", "s"), "ミリ": ("ミリ", ""), "トン": ("トン", "s"), "リットル": ("リットル", ""), "グラム": ("グラム", ""), "ギガバイト": ("ギガバイト", ""), "メガバイト": ("メガバイト", ""),
    "kwh": ("キロワットジ", "K"), "kw": ("キロワット", "K"), "km/h": ("キロメートルマイジ", "K"), "km": ("キロメートル", "K"), "kg": ("キログラム", "K"), "kb": ("キロバイト", "K"), "cm": ("センチメートル", "s"), "mm": ("ミリメートル", ""), "ml": ("ミリリットル", ""), "mg": ("ミリグラム", ""), "m": ("メートル", ""), "g": ("グラム", ""), "l": ("リットル", ""),
    "gb": ("ギガバイト", ""), "mb": ("メガバイト", ""), "tb": ("テラバイト", "s"), "mbps": ("メガビーピーエス", ""), "ghz": ("ギガヘルツ", ""), "mhz": ("メガヘルツ", ""), "hz": ("ヘルツ", "h0"), "w": ("ワット", ""), "v": ("ボルト", ""), "°c": ("ド", ""), "℃": ("ド", ""), "°": ("ド", ""), "m²": ("ヘーホーメートル", ""), "㎡": ("ヘーホーメートル", ""), "x": ("バイ", ""), "px": ("ピクセル", "十")}
_SIGNS = {"¥": "円", "$": "ドル", "€": "ユーロ", "£": "ポンド"}


def count(n, counter):
    """The phrases of a whole number with its counter."""
    if not counter:
        return phrases(n)
    kana, kind = _COUNTERS[counter]
    p = phrases(n)
    if kind == "t":
        return [_THINGS[n]] if n in _THINGS else p
    if kind == "d":
        more = kana[2:]
        if n in _DAYS and not (n == 1 and more):
            return [_DAYS[n] + more]
        p = _last(_last(p, "ナナ", "シチ"), "キュー", "ク")
    elif kind == "p":
        if n in (1, 2):
            return [("ヒトリ", "フタリ")[n - 1]]
        p = _last(p, "ヨン", "ヨ")
    elif kind == "m":
        p = _last(_last(_last(p, "ヨン", "シ"), "ナナ", "シチ"), "キュー", "ク")
    elif kind[:1] == "4":
        p = _last(p, "ヨン", "ヨ")
        p = _last(p, "ナナ", "シチ") if "7" in kind and kana != "ネン" else p
        p = _last(p, "キュー", "ク") if "9" in kind or kana == "ジカン" else p
        p = ["レー"] if n == 0 and kana == "ジ" else p
    elif kind[:1] == "十":
        p[-1] = _hard(p[-1], "十")
    elif kind[:1] in ("k", "K", "s", "h") and "0" not in kind:
        end = p[-1]
        p[-1] = _hard(end, {"k": "イロハ十百", "K": "ロ十百", "s": "イハ十", "h": "イロハ十百"}[kind[0]])
        three = end.endswith("サン")
        if three and "v" in kind:
            kana = _VOICED.get(kana[0], kana[0]) + kana[1:]
        elif kind[0] == "h" and (p[-1] != end or three or end.endswith("ヨン") and kana[:2] in ("フン", "ハク")):
            kana = _POP[kana[0]] + kana[1:]
        if kind == "hv" and end.endswith("セン"):
            kana = _VOICED[kana[0]] + kana[1:]
    return p[:-1] + [p[-1] + kana]


def digits(text):
    """A row of digits, two in a breath: ["ゼロサン", "イチニー"]"""
    d = [_DIGIT[int(c)] for c in text]
    return ["".join(d[i:i + 2]) for i in range(0, len(d), 2)]


_UNIT = "|".join(sorted(map(re.escape, _COUNTERS), key=len, reverse=True))
_N = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_ANY = re.compile(rf"""
  (?P<day>(?<![\d.])(?P<y>\d{{4}})[/.-](?P<mo>\d{{1,2}})[/.-](?P<d>\d{{1,2}})(?![\d.]))
 |(?P<clock>(?<![\d.:])(?P<h>\d{{1,2}}):(?P<mi>\d\d)(?::\d\d)?(?![\d:]))
 |(?P<phone>(?<![\d.])(?:\+\d{{1,3}}[- ]?)?0?\d{{1,4}}(?:-\d{{2,4}}){{2,3}}(?!\d)|(?<![\d.,])0\d{{2,}}(?![\d.,]*\d))
 |(?P<part>(?<![\d/.])(?P<top>[1-9])/(?P<below>[2-9]|10)(?![\d/]))
 |(?P<money>(?P<sign>[¥$€£])\s?(?P<sum>{_N}))
 |(?P<minus>(?<![\w)])[-−])?(?P<n>{_N})(?P<big>[万億兆千])?(?:(?P<few>\d+)(?P<big2>[万千]))?\s?(?P<sign2>[$€£¥])?(?P<unit>(?:{_UNIT})(?![a-z]))?""", re.X)
_BIG = {"千": 1000, "万": 10 ** 4, "億": 10 ** 8, "兆": 10 ** 12}


def _amount(text, unit, before=""):
    whole, _, rest = text.replace(",", "").partition(".")
    if not rest:
        if len(whole) > 12 or len(whole) > 1 and whole[0] == "0":
            return digits(whole)
        n = int(whole)
        if unit == "日" and n == 1 and not before.endswith("月"):
            return ["イチニチ"]
        return count(n, unit)
    p = phrases(int(whole)) if int(whole) else ["レー"]
    p[-1] = (p[-1][:-1] + "ニー" if p[-1].endswith("ニ") else p[-1] + "ー" if p[-1].endswith("ゴ") else p[-1]) + "テン"
    return p + ["".join(_ONE[int(c)] for c in rest) + (_COUNTERS[unit][0] if unit else "")]


_KANJI = re.compile(r"(?:(?<![一-鿿])|(?<=[年月日時約第]))(?!十分|二十歳|千歳|一日)([一二三四五六七八九十百千]{1,7})(?=(?:[軒階本匹杯分時人回個件冊歳枚年足泊通円日]|[かヶカヵ]月)(?![市月木家り]))")


def figures(text):
    """三軒 -> 3軒: a number in kanji before one of the counters that change with it. 十分 (enough), 千歳 (a town), 六本木 stay."""
    def value(m):
        total, one = 0, 0
        for c in m[1]:
            if c in "十百千":
                total += (one or 1) * {"十": 10, "百": 100, "千": 1000}[c]
                one = 0
            else:
                if one:
                    return m[1]
                one = "一二三四五六七八九".index(c) + 1
        return str(total + one)
    return _KANJI.sub(value, re.sub(r"(?<![一二三四五六七八九十百千数])([一二])人(?!三脚|称)", lambda m: value(m) + "人", text))


def find(text):
    """[(start, end, phrases), ...] of everything with digits."""
    out = []
    for m in _ANY.finditer(text):
        end = m.end()
        if m["day"]:
            if not (1 <= int(m["mo"]) <= 12 and 1 <= int(m["d"]) <= 31):
                p = digits(m["day"].replace("-", "").replace("/", "").replace(".", ""))
            else:
                p = count(int(m["y"]), "年") + count(int(m["mo"]), "月") + count(int(m["d"]), "日")
        elif m["clock"]:
            p = count(int(m["h"]), "時") + (count(int(m["mi"]), "分") if int(m["mi"]) else [])
        elif m["phone"]:
            p = (["プラス"] if m["phone"][0] == "+" else []) + [x for part in re.findall(r"\d+", m["phone"]) for x in digits(part)]
        elif m["part"]:
            p = [_ONE[int(m["below"])] if int(m["below"]) < 10 else "ジュー", "ブンノ" + _ONE[int(m["top"])]]
            p = [p[0] + "ブンノ", _ONE[int(m["top"])]]
        elif m["money"]:
            whole, _, cents = m["sum"].partition(".")
            p = _amount(whole, _SIGNS[m["sign"]]) + (count(int((cents + "0")[:2]), "") if len(cents) in (1, 2) and int(cents) else [])
            p = p[:-1] + [p[-1] + "セント"] if len(cents) in (1, 2) and int(cents) else p
        else:
            unit = _SIGNS.get(m["sign2"]) or m["unit"] or ""
            if m["big"] and "." not in m["n"]:
                n = int(m["n"].replace(",", "")) * _BIG[m["big"]] + (int(m["few"]) * _BIG[m["big2"]] if m["few"] else 0)
                p = count(n, unit)
            elif m["big"]:
                p = _amount(m["n"], "")
                p[-1] += {"千": "セン", "万": "マン", "億": "オク", "兆": "チョー"}[m["big"]] + (_COUNTERS[unit][0] if unit else "")
            else:
                p = _amount(m["n"], unit, text[:m.start()])
            if m["minus"]:
                p = ["マイナス"] + p
        out.append((m.start(), end, p))
    return out
