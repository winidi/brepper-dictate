"""A Chinese sentence to marks and words; a word is [(initial or final with tone, 0), ...]."""
import re
import unicodedata

from .numbers import normalize

INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r", "z", "c", "s")
FINALS = frozenset("a o e ai ei ao ou an en ang eng ong er i ia ie iao iu ian in iang ing iong u ua uo uai ui uan un uang ueng v ve van vn".split())
_ALONE = {"yi": "i", "ya": "ia", "ye": "ie", "yao": "iao", "you": "iu", "yan": "ian", "yin": "in", "yang": "iang", "ying": "ing", "yong": "iong", "yo": "o", "yu": "v", "yue": "ve", "yuan": "van", "yun": "vn",
          "wu": "u", "wa": "ua", "wo": "uo", "wai": "uai", "wei": "ui", "wan": "uan", "wen": "un", "wang": "uang", "weng": "ueng", "ng": "en", "n": "en", "m": "en", "hm": "en", "hng": "eng"}
_ALIKE = {"iou": "iu", "uei": "ui", "uen": "un", "ue": "ve", "ê": "ei"}
_MARKS = str.maketrans({**dict(zip("，。！？；：、．", ",.!?;:,.")), **dict.fromkeys("“”„«»", '"'), **dict.fromkeys("‘’‚`´", "'"), **dict.fromkeys("–―－〜～·", "—"), **dict.fromkeys("［｛【《「『〈{[", "("), **dict.fromkeys("］｝】》」』〉}]", ")")})
_HAN = "\u3007\u3400-\u4dbf\u4e00-\u9fff"
_PART = re.compile(f"[{_HAN}]+|" + r"[,.?!;:\"'()—…]")
LONGEST = 8
_ALL = 179.12                   # ten times the logarithm of all words counted in the lexicon

# What would otherwise be spelled letter by letter, as it is said in Chinese.
NAMES = {"google chrome": "谷歌浏览器", "google": "谷歌", "chrome": "谷歌浏览器", "firefox": "火狐浏览器", "microsoft": "微软", "windows": "视窗", "word": "文档软件", "excel": "表格软件", "outlook": "邮件软件", "onedrive": "微软云盘",
         "apple": "苹果", "iphone": "苹果手机", "ipad": "苹果平板", "macbook": "苹果电脑", "android": "安卓", "samsung": "三星", "huawei": "华为", "xiaomi": "小米", "amazon": "亚马逊", "facebook": "脸书", "twitter": "推特",
         "instagram": "照片墙", "youtube": "油管", "netflix": "网飞", "skype": "视频电话", "wechat": "微信", "taobao": "淘宝", "tesla": "特斯拉", "bluetooth": "蓝牙", "wi-fi": "歪发", "wifi": "歪发", "wlan": "无线网",
         "email": "电子邮件", "e-mail": "电子邮件", "gmail": "谷歌邮箱", "app": "应用", "apps": "应用", "ok": "好的", "download": "下载", "downloads": "下载", "desktop": "桌面", "settings": "设置", "browser": "浏览器", "link": "链接", "online": "在线",
         "offline": "离线", "login": "登录", "update": "更新", "file": "文件", "office": "办公软件", "berlin": "柏林", "paris": "巴黎", "london": "伦敦", "qq": "扣扣", "ctrl": "控制键"}
_NAME = re.compile("(?<![A-Za-z])(?:" + "|".join(sorted(map(re.escape, NAMES), key=len, reverse=True)) + ")(?![A-Za-z])", re.I)
# 2 before something that is counted is 两, not 二: 两个, 两点, 两小时, but 二月, 二楼, 二十.
_TWO = re.compile(r"(?<![\d.,:/第-])2(?=\s*(?:个|小时|点|天|周|年(?![级代])|次|位|只|条|张|件|台|本|元|块|种|倍|分钟|秒|封|家|页|公里|公斤|千克|厘米|米|克|升|度|份|杯|瓶|部|辆|架|座|间|场|篇|项|段|岁|人|名|颗|把|双|套|袋|盒|步|节|首|句|万|亿|千))")
_TWO_BIG = re.compile("(?<![一二三四五六七八九十百千万亿零点两第])二(?=[千万亿])")
_TWO_CLOCK = re.compile("(?<![一二三四五六七八九十百千万亿零点])二点(?=[零一二三四五六七八九十]+分|半|整|钟)")
_BELOW = re.compile(r"(?<![\dA-Za-z])[-−](\d+(?:\.\d+)?)\s*(?:°C|℃|摄氏度|度)")


def written(text):
    """Digits, units, foreign names in characters, marks as the voice knows them."""
    text = _NAME.sub(lambda m: NAMES[m[0].lower()], unicodedata.normalize("NFC", text))
    text = _BELOW.sub(r"零下\1度", text).replace("°C", "度").replace("℃", "度")
    text = _TWO_CLOCK.sub("两点", _TWO_BIG.sub("两", normalize(_TWO.sub("两", text))))
    text = unicodedata.normalize("NFKC", text.translate(_MARKS)).translate(_MARKS)
    return re.sub(r"\.{2,}|…+", "…", text)


def apart(syllable):
    """zhong1 -> (zh, ong, 1); None if there is no such syllable."""
    tone = int(syllable[-1]) if syllable[-1:].isdigit() else 5
    body = syllable.rstrip("012345").replace("ü", "v")
    first, rest = "", _ALONE.get(body)
    if rest is None:
        first = next((i for i in INITIALS if body.startswith(i)), "")
        rest = body[len(first):]
        if first in ("j", "q", "x") and rest.startswith("u"):
            rest = "v" + rest[1:]
        rest = _ALIKE.get(rest, rest)
    return (first, rest, tone or 5) if rest in FINALS else None


def _change(row):
    """The tones as they are spoken; row is [[character, initial, final, tone], ...] between two marks."""
    for i, one in enumerate(row):
        before, after = row[i - 1] if i else None, row[i + 1] if i + 1 < len(row) else None
        if one[0] == "不" and one[3] == 4 and after and after[3] == 4:
            one[3] = 2
        elif one[0] == "一" and one[3] in (1, 2, 4):
            if before and before[0] in "第零一二三四五六七八九十百千万亿点" or after and after[0] in "零一二三四五六七八九十月日号":
                one[3] = 1
            elif after and one[3] == 1 and after[3] != 5:
                one[3] = 2 if after[3] == 4 else 4
    for one, after in zip(row, row[1:]):
        if one[3] == after[3] == 3:
            one[3] = 2
    return row


class Reader:
    def __init__(self, lexicon):
        self._lexicon = lexicon

    def _look(self, word):
        """(ten times the logarithm of how often it is used, its reading or None)"""
        s = self._lexicon.get(word)
        if s is None:
            return None
        common, *reading = s.split(" ")
        return int(common[1:]), reading or None

    def words(self, text):
        """The most likely way to cut a row of characters into words (the method of jieba without its guessing of names)."""
        n = len(text)
        best = [(0.0, n)] * (n + 1)
        for i in range(n - 1, -1, -1):
            ways = []
            for j in range(i + 1, min(n, i + LONGEST) + 1):
                found = self._look(text[i:j])
                if j == i + 1 or found and found[0]:
                    ways.append(((found[0] if found else 0) - _ALL + best[j][0], j))
            best[i] = max(ways)
        out, i = [], 0
        while i < n:
            out.append(text[i:best[i][1]])
            i = best[i][1]
        return out

    def reading(self, word):
        found = self._look(word)
        if found and found[1] and len(found[1]) == len(word):
            return found[1]
        return [((self._look(c) or (0, None))[1] or [None])[0] for c in word]

    def pieces(self, sentence):
        out = []
        for part in _PART.findall(written(sentence)):
            if not re.match(f"[{_HAN}]", part):
                out.append((True, part))
                continue
            words = self.words(part)
            row = [[c, *(s and apart(s) or ("", "", 0))] for w in words for c, s in zip(w, self.reading(w))]
            _change([r for r in row if r[2]])
            spoken = []
            for w in words:
                now, row = row[:len(w)], row[len(w):]
                spoken.append([(s, 0) for _, first, rest, tone in now if rest for s in ((first,) if first else ()) + (rest + str(tone),)])
            if any(spoken):
                out.append((False, [w for w in spoken if w]))
        return out
