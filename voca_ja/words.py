"""Japanese: a sentence to accent phrases in katakana. Written for Brepper."""
import re
import unicodedata

import numpy as np

from .numbers import figures, find
from .sounds import sounds

LONGEST = 14
NOUN, FOREIGN, COUNTER, SIGN = 1345, 1345, 1360, 5              # classes of the dictionary (left-id.def)
_LATIN = dict(zip("abcdefghijklmnopqrstuvwxyz", "エー ビー シー ディー イー エフ ジー エイチ アイ ジェー ケー エル エム エヌ オー ピー キュー アール エス ティー ユー ブイ ダブリュー エックス ワイ ゼット".split()))
_SOFT = dict(zip("aiueo", "アイウエオ"))
_ROMAN = {"k": "カキクケコ", "g": "ガギグゲゴ", "s": "サシスセソ", "z": "ザジズゼゾ", "t": "タチツテト", "d": "ダディドゥデド", "n": "ナニヌネノ", "h": "ハヒフヘホ", "b": "バビブベボ", "p": "パピプペポ", "m": "マミムメモ", "r": "ラリルレロ", "l": "ラリルレロ", "c": "カシクセコ"}
_ROMAN = {k + v: x for k, row in _ROMAN.items() for v, x in zip("aiueo", re.findall("[ァ-ヴ][ァィゥェォャュョ]?", row))}
_ROMAN |= {"ya": "ヤ", "yu": "ユ", "yo": "ヨ", "wa": "ワ", "wi": "ウィ", "we": "ウェ", "wo": "ウォ", "sha": "シャ", "shi": "シ", "shu": "シュ", "sho": "ショ", "she": "シェ", "cha": "チャ", "chi": "チ", "chu": "チュ", "cho": "チョ", "che": "チェ", "tsu": "ツ", "ja": "ジャ", "ji": "ジ", "ju": "ジュ", "je": "ジェ", "jo": "ジョ",
           "fa": "ファ", "fi": "フィ", "fu": "フ", "fe": "フェ", "fo": "フォ", "va": "バ", "vi": "ビ", "vu": "ブ", "ve": "ベ", "vo": "ボ", "qu": "ク", "ee": "イー", "oo": "ウー", "ti": "ティ", "di": "ディ", "du": "ドゥ", "th": "ス", "ph": "フ", "ck": "ック", "sh": "シュ", "ch": "チ", "ng": "ング"}
_ALONE = {"t": "ト", "d": "ド", "n": "ン", "m": "ム", "c": "ク", "j": "ジ", "q": "ク", "x": "ックス", "y": "イ", "w": "ウ", "h": "", "l": "ル", "r": "ル", "f": "フ", "v": "ブ", "k": "ク", "g": "グ", "s": "ス", "z": "ズ", "b": "ブ", "p": "プ"} | _SOFT


def foreign(word):
    """A word in Latin letters the dictionary does not know: letter by letter if short or in capitals, otherwise roughly as it is written."""
    low = unicodedata.normalize("NFD", word.lower())
    low = "".join(c for c in low if c in _LATIN)
    if len(low) <= 3 or word.isupper() or not re.search("[aeiouy]", low):
        return "".join(_LATIN[c] for c in low)
    low = re.sub(r"(?<=[^aeiou])e$", "", low)
    out, i = "", 0
    while i < len(low):
        if i + 1 < len(low) and low[i] == low[i + 1] and low[i] not in "aeioun":
            out += "ッ" if out else ""
            i += 1
            continue
        for k in (3, 2, 1):
            found = _ROMAN.get(low[i:i + k]) or (_ALONE.get(low[i]) if k == 1 else None)
            if found is not None and len(low[i:i + k]) == k:
                break
        out += found or ""
        i += k
    return out


def _kana(text):
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text)


def _is_kana(c):
    return "ァ" <= c <= "ヺ" or c == "ー"


def _is_hiragana(c):
    return "ぁ" <= c <= "ゖ"


class Reader:
    def __init__(self, lexicon, links):
        with np.load(links, allow_pickle=False) as f:
            self._link = f["cost"].astype(np.float32) / 2           # in hundreds, like the words
            self._kinds = [k.split(",") for k in f["kinds"].tobytes().decode("utf-8").split("\n")]
        self._lexicon = lexicon

    def _entries(self, word):
        """[(class, cost, katakana), ...]"""
        s = self._lexicon.get(word)
        if not s:
            return []
        out = []
        for part in s.split(" "):
            if part[0] == "i":
                out.append([int(part[1:]), 0, None])
            elif part[0] == "c":
                out[-1][1] = int(part[1:])
            else:
                out[-1][2] = (out[-1][2] or "") + part
        return [(i, c, _kana(word) if k is None else "" if k == "-" else k) for i, c, k in out]

    def _nodes(self, text, i, numbers):
        c = text[i]
        if c in numbers:
            return [(i + 1, COUNTER, -50, numbers[c])]
        out = []
        for j in range(i + 1, min(len(text), i + LONGEST) + 1):
            if text[j - 1] in numbers:
                break
            out += [(j, k, cost, kana) for k, cost, kana in self._entries(text[i:j])]
        run = _is_kana if _is_kana(c) else (lambda x: x in _LATIN) if c in _LATIN else None
        if run and (i == 0 or not run(text[i - 1])):
            j = i + 1
            while j < len(text) and run(text[j]):
                j += 1
            if j > i + 1 or not out:
                word = text[i:j]
                if run is _is_kana:
                    out.append((j, FOREIGN, 84 if j - i > 1 else 120, word))
                elif not any(n[0] == j for n in out):
                    out.append((j, FOREIGN, 60, self._said(i, j)))
        if _is_hiragana(c):
            out.append((i + 1, NOUN, 170, _kana(c)))
        if not out:
            alone = self._entries(c)
            out.append((i + 1, NOUN if alone or run else SIGN, 110, alone[0][2] if alone else ""))
        return out

    def _said(self, i, j):
        return foreign(self._written[i:j])

    def words(self, text, numbers={}, written=None):
        """[(text, class, katakana), ...]: the cheapest way through the dictionary."""
        self._written = written or text
        n = len(text)
        ends = [{} for _ in range(n + 1)]          # at each place: class of the last word -> (cost, start, class before, kana)
        ends[0][0] = (0.0, None, None, "")
        for i in range(n):
            if not ends[i]:
                continue
            before = np.fromiter(ends[i], np.int64)
            cost = np.fromiter((e[0] for e in ends[i].values()), np.float32)
            seen = {}
            for j, k, c, kana in self._nodes(text, i, numbers):
                if k not in seen:
                    way = self._link[k, before] + cost
                    at = int(way.argmin())
                    seen[k] = float(way[at]), int(before[at])
                total = seen[k][0] + c
                if k not in ends[j] or total < ends[j][k][0]:
                    ends[j][k] = (total, i, seen[k][1], kana)
        if not ends[n]:
            return []
        last = min(ends[n], key=lambda k: ends[n][k][0] + self._link[0, k])
        out, j = [], n
        while j:
            _, i, k, kana = ends[j][last]
            out.append((text[i:j], last, kana))
            j, last = i, k
        return out[::-1]

    def _joined(self, a, b):
        """Does word b stand in one accent phrase with a, the word before it? The rules of Open JTalk as pyopenjtalk-plus has them
        (njd_set_accent_phrase.c, openjtalk.pyx); the later one wins, they are written here from the last to the first."""
        a0, a1, _, a3, _, form = self._kinds[a[1]][:6]
        b0, b1, _, b3 = self._kinds[b[1]][:4]
        small, joining = ("助詞", "助動詞"), form.startswith("連用")
        does = self._kinds[b[1]][4] == "サ変・スル"
        if does and (a1 in ("サ変接続", "格助詞", "接続助詞") or a0 == "名詞" and a1 == "一般" or a0 == "副詞") or a0 == "形容詞" and (does or b0 == "動詞" and b[2][:2] in ("ナラ", "ナリ", "ナル", "ナレ", "ナロ", "ナッ")):
            return True
        if b0 == "形容詞" and b[2] in ("ナイ", "ナク", "ナケレ") and b[0][0] in "な無" and a[0] in ("は", "じゃ", "ちゃ", "までも", "でも"):
            return True
        if "感動詞" in (a0, b0):
            return False
        if a0 == b0 == "名詞" and a1 in ("非自立", "代名詞") and b1 in ("一般", "サ変接続"):
            return False
        if b1 == "固有名詞":
            return False
        if b0 == "名詞" and b1 == "非自立" and a0 in (*small, "連体詞", "形容詞", "動詞"):
            return True
        if b1 == "接尾":
            return True
        if b3 == "名" and (a3 == "姓" or a0 == "名詞") or b0 == "接頭詞" or "記号" in (a0, b0):
            return False
        if b0 == "動詞" and b1 == "非自立" and (a0 == "動詞" and joining or a0 == "名詞" and a1 in ("サ変接続", "形容動詞語幹") or a0 == "助詞"):
            return True
        if a0 == "名詞" and (b0 in ("動詞", "形容詞") or b1 == "形容動詞語幹"):
            return False
        if b0 == "形容詞" and b1 == "非自立" and (a0 in ("動詞", "形容詞") and joining or a1 == "接続助詞" and a[0] in ("て", "で")):
            return True
        if a1 == "接尾" and b0 == "名詞" or a0 in small and b0 not in small:
            return False
        if b0 in small:
            return True
        if "副詞可能" in (a1, b1) or any(x in ("副詞", "接続詞", "連体詞") for x in (a0, b0)):
            return False
        return not (a0 == "形容詞" and b0 in ("名詞", "動詞", "形容詞") or a0 == "動詞" and b0 in ("形容詞", "名詞"))

    def phrases(self, text):
        """One part of a sentence without punctuation to ["キョーワ", "トーキョーエ", ...]"""
        numbers, written, at = {}, "", 0
        for start, end, said in find(text.lower() if len(text.lower()) == len(text) else text):
            sign = chr(0xE000 + len(numbers))
            written, numbers[sign], at = written + text[at:start] + sign, said, end
        written += text[at:]
        low = written.lower() if len(written.lower()) == len(written) else written
        out, before = [], None
        for word in self.words(low, numbers, written):
            kana = word[2]
            if not kana:
                before = None
                continue
            kana = list(kana) if isinstance(kana, list) else [kana]
            if before and before[0] == "何" and word[0][0] in _AFTER_WHAT and before[2] == "ナン":
                kana[0] = _AFTER_WHAT[word[0][0]] + kana[0][1:]
            kind = self._kinds[word[1]]
            if word[0] == "後" and kana == ["ノチ"]:
                kana = ["アト"]
            if word[0] == "不足" and before and self._kinds[before[1]][0] == "名詞":
                kana = ["ブソク"]
            if before and kind[0] == "助動詞" and kana == ["ウ"] and self._kinds[before[1]][0] in ("動詞", "助動詞"):
                kana = ["ー"]
            if before and out and word[0] not in numbers and self._joined(before, word):
                out[-1] += kana[0]
            else:
                out += kana
            before = word
        return out


_AFTER_WHAT = dict(zip("百千本匹杯泊分階軒足", "ビゼボビバパプガゲゾ"))          # 何本 is ナンボン, not ナンホン
_MARKS = {"。": ".", "、": ",", "？": "?", "！": "!", "，": ",", "．": ".", "?": "?", "!": "!", "…": ",", "：": ",", ":": ",", ";": ",", "；": ",", ",": ",", ".": "."}
_CUT = re.compile(r"([。、？！，．?!…：；;]|(?<!\d)[,.:]|[,.:](?!\d))")


def pieces(reader, sentence):
    t = unicodedata.normalize("NFKC", sentence).replace("−", "-")
    t = re.sub(r"(?<=[\d時分月日円])\s?[~〜～–](?=\s?\d)", "から", t)
    t = re.sub(r"(?i)(?<![a-z])wi-?fi(?![a-z])", "ワイファイ", t)
    t = figures(t)
    out = []
    # the marks are cut off before upper and lower case are made one, the dictionary knows only small letters
    for part in _CUT.split(t):
        if part in _MARKS:
            if out and not out[-1][0]:
                out.append((True, _MARKS[part]))
        elif part.strip():
            words = [w for w in (sounds(p) for p in reader.phrases(part)) if w]
            if words:
                out.append((False, words))
    return out
