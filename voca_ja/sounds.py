"""Katakana to the sounds of tiny-voca-ja. A phrase is a string of katakana; its first vowel carries the stress mark."""
_V = dict(zip("aiueo", ("æ", "i", "ɯᵝ", "eɪ", "oʊ")))
_ROWS = {"": "アイウエオ", "k": "カキクケコ", "ɡ": "ガギグゲゴ", "s": "サ-スセソ", "z": "ザ-ズゼゾ", "t": "タ--テト", "d": "ダ--デド", "n": "ナニヌネノ", "h": "ハヒ-ヘホ", "b": "バビブベボ", "p": "パピプペポ", "m": "マミムメモ",
         "j": "ヤ-ユ-ヨ", "ɽ": "ラリルレロ", "w": "ワ---ヲ"}
_KANA = {c: ((k,) if k else (), v) for k, row in _ROWS.items() for c, v in zip(row, "aiueo") if c != "-"}
_KANA |= {"シ": (("ɕ",), "i"), "ジ": (("dʑ",), "i"), "チ": (("tɕ",), "i"), "ツ": (("t", "s"), "u"), "ヂ": (("dʑ",), "i"), "ヅ": (("z",), "u"), "フ": (("ɸ",), "u"), "ヲ": ((), "o"), "ヴ": (("v",), "u"), "ヰ": ((), "i"), "ヱ": ((), "e")}
for _small, _big in zip("ァィゥェォャュョヮ", "アイウエオヤユヨワ"):
    _KANA[_small] = _KANA[_big]
_Y = {"キ": ("kʲ",), "ギ": ("ɡ", "j"), "ニ": ("n", "j"), "ヒ": ("h", "j"), "ビ": ("b", "j"), "ピ": ("p", "j"), "ミ": ("m", "j"), "リ": ("ɽ", "j"), "シ": ("ɕ",), "ジ": ("dʑ",), "チ": ("tɕ",), "ヂ": ("dʑ",), "デ": ("d", "j"), "テ": ("t", "j"), "フ": ("ɸ", "j"), "ヴ": ("b", "j")}
_TWO = {a + b: (s, v) for a, s in _Y.items() for b, v in zip("ャュョ", "auo")}
_TWO |= {a + "ェ": (s, "e") for a, s in _Y.items() if a not in "デテフヴ"}
_TWO |= {a + b: (s, v) for a, s in {"フ": ("ɸ",), "ヴ": ("v",), "ツ": ("t", "s"), "ク": ("k", "w"), "グ": ("ɡ", "w"), "ウ": ("w",)}.items() for b, v in zip("ァィェォ", "aieo")}
_TWO |= {"ティ": (("t",), "i"), "ディ": (("d",), "i"), "トゥ": (("t",), "u"), "ドゥ": (("d",), "u"), "スィ": (("s",), "i"), "ズィ": (("z",), "i"), "イェ": (("j",), "e"), "クヮ": (("k", "w"), "a"), "グヮ": (("ɡ", "w"), "a")}


def sounds(kana):
    """[(sound, stress), ...]"""
    out, vowel, stop, stressed, i = [], None, False, False, 0
    while i < len(kana):
        c = kana[i]
        found = _TWO.get(kana[i:i + 2])
        i += 2 if found else 1
        if c == "ッ":
            stop = True
            continue
        if c == "ン":
            out.append(("ɴ", 0))
            vowel = None
            continue
        if c == "ー":
            if vowel:
                out.append((_V[vowel], 0))
            continue
        if not found:
            found = _KANA.get(c)
            if not found:
                continue
        before, vowel = found
        if stop and before:
            out.append(({"tɕ": "t", "dʑ": "d", "kʲ": "kʲ"}.get(before[0], before[0]), 0))
        stop = False
        out += [(s, 0) for s in before] + [(_V[vowel], 0 if stressed else 1)]
        stressed = True
    return out
