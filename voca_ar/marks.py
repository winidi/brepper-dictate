"""Sets the vowel marks that Arabic leaves out, with the small network of libtashkeel (model.onnx, https://github.com/mush42/libtashkeel,
MIT). Marks that are there already stay (the number words bring theirs), and frequent words have theirs from a list, because the
network often misses them. Written for Brepper after crates/core/src/lib.rs."""
import re

import numpy as np

SHADDA, SUKUN = "ّ", "ْ"
MARKS = "ًٌٍَُِّْٰ"
_IDS = {c: i for i, c in enumerate('_ #!"()-./:[]«»،؛؟ءآأؤإئابةتثجحخدذرزسشصضطظعغفقكلمنهوىي')}
_SETS = ["", "", "ً", "ٌ", "ٍ", "َ", "ُ", "ِ", "ًّ", "ٌّ", "ٍّ", "َّ", "ُّ", "ِّ", "ْ", "ّ"]
_HINTS = {frozenset(s): i for i, s in enumerate(_SETS) if i}

def _key(word):
    return "".join(c for c in word if c not in MARKS)


# As they are spoken; the end of the word is left to the network where nothing, or only the doubling, stands on the last letter.
_NOUNS = """مِلَفّ مِلَفَّات مِلَفَّيْنِ مِلَفَّك مُجَلَّد مُجَلَّدَات زِرّ أَزْرَار مُرَبَّع بَطَّارِيَّة مِظَلَّة مِكْنَسَة تَذْكِرَة تَذَاكِر تَذْكِرَتُكَ بَرْنَامَج مُثَبَّت مُتَصَفِّح إِلِكْتِرُونِيّ إِلِكْتِرُونِيَّة رَقْم رَقْمُكَ
حِسَابُكَ مُوَقَّت مُؤَقَّت مُحَدَّد مُحَدَّث مُفَعَّل مُعَطَّل مُسَجَّل مَجَّانِيّ مَجَّانِيَّة مَجَّانًا مُهِمّ خَاصّ كُلّ خَطّ نَصّ رَدّ مَحَلّ حَلّ شَكّ أَقَلّ مُتَّصِل مُتَاح مُتَاحَة مُطْفَأ مُطْفَأَة تِلْقَائِيًّا يَدَوِيًّا حَالِيًّا
مَتْجَر مُسْتَنَد مُسْتَنَدَات أَحْرُف غِيغَابَايْت مِيغَابَايْت جِيجَابَايْت كُمْبِيُوتَر حَاسُوب بِرْلِين يُورُو دُولَار""".split()
# What Brepper says of itself is meant in the first person: فتحت is "I opened".
_OTHERS = """يَعْرِض تَعْرِض يَشْرَح تَشْرَح يُمْطِر تُمْطِر يَطْلُب تَطْلُب يَطْلُبُونَ يَنْجَح تَنْجَح يَعْمَل تَعْمَل يَفْتَح تَفْتَح يُغْلَق تُغْلَق يُرِيد تُرِيد نَفِدَ يُمْكِن يُمْكِنُنِي يُمْكِنُكَ يَسْتَغْرِق يُوجَد تُوجَد يَبْدَأ يَنْتَهِي تَنْتَهِي يَبْلُغ يُكَلِّف تُكَلِّف يَحْذِف تَحْذِف
فَتَحْتُ وَجَدْتُ أَغْلَقْتُ نَسَخْتُ تَرْجَمْتُ خَفَضْتُ رَفَعْتُ كَتَبْتُ تَوَقَّفْتُ اِنْتَهَيْتُ حَذَفْتُ أَرْسَلْتُ حَفِظْتُ أَضَفْتُ شَغَّلْتُ بَحَثْتُ حَجَزْتُ غَيَّرْتُ نَقَلْتُ أَكْمَلْتُ قَرَأْتُ ضَبَطْتُ أَنْشَأْتُ أَلْغَيْتُ حَاوَلْتُ أَدْخَلْتُ أَوْقَفْتُ ضَغَطْتُ لَخَّصْتُ
أُرْسِلُهُ أُرْسِلُهَا أُدْخِلُ أُدْخِلَهُ أُغْلِقُ أُشَغِّلُ أُوقِفُ أَحْذِفُ أَحْفَظُ أَحْجِزُ سَأُرْسِلُ سَأَفْتَحُ سَأُغْلِقُ سَأَبْحَثُ سَأَكْتُبُ أَسْتَطِيعُ
اُكْتُبْ أَضِفْ اِشْحَنْ اِضْغَطْ اِخْتَرْ اُنْقُرْ اِنْتَظِرْ تَأَكَّدْ أَخْبِرْنِي حَدِّدْ أَعِدْ
لَدَيْكَ لَدَيْهِ لَدَيْهَا لَدَيَّ إِلَيْكَ عَلَيْكَ فِي إِلَى عَلَى هَلْ ثُمَّ أَيْضًا مُحَمَّد أَحْمَد""".split()
NOUNS = {_key(w): w for w in _NOUNS}
WORDS = {**{_key(w): w for w in _OTHERS}, **NOUNS}
_SPOKEN = {"من فضلك": "مِنْ فَضْلِكَ", "رقم هاتف": "رَقْمُ هَاتِفٍ", "رقم الهاتف": "رَقْمُ الْهَاتِفِ", "هل أرسل": "هَلْ أُرْسِلُ", "أن أرسل": "أَنْ أُرْسِلَ", "كيف تحول": "كَيْفَ تُحَوِّلُ", "إلى اللقاء": "إِلَى اللِّقَاء", "السلام عليكم": "السَّلَامُ عَلَيْكُمْ", "بريد إلكتروني": "بَرِيدٍ إِلِكْتِرُونِيٍّ"}
_GROUP = re.compile(r"(?<![ء-يً-ْ])(" + "|".join(_SPOKEN) + r")(?![ء-يً-ْ])")
_BEFORE = {"و": "وَ", "ف": "فَ", "ب": "بِ", "ل": "لِ", "ك": "كَ", "": ""}
_SUN = "تثدذرزسشصضطظلن"


def _known(word):
    """A word of the list, also with و, ب, ل, ال ... in front of it."""
    m = re.fullmatch(r"([^ء-ي]*)([ء-ي]+)([^ء-يً-ْٰ]*)", word)
    if not m:
        return word
    left, bare, right = m.groups()
    if bare in WORDS:
        return left + WORDS[bare] + right
    for m in (re.fullmatch(r"([وف]?)([بلك]?)(ال|)(..+)", bare), re.fullmatch(r"([وف]?)(ل)(ل)(..+)", bare), re.fullmatch(r"([وف]?)()(ال|)(..+)", bare)):
        said = m and (NOUNS if m[2] or m[3] else WORDS).get(m[4])
        if said:
            if m[3]:
                said = m[3] + said[0] + SHADDA + said[1:] if said[0] in _SUN else m[3] + SUKUN + said
            return left + _BEFORE[m[1]] + _BEFORE[m[2]] + said + right
    return word


def _phrases(text):
    return _GROUP.sub(lambda m: _SPOKEN[m[1]], text)


def _split(word):
    out = []
    for c in word:
        if c in MARKS and out:
            out[-1][1] += c
        else:
            out.append([c, ""])
    return out


class Marks:
    def __init__(self, run):
        """run(letters, hints, length) -> one number per letter"""
        self._run = run

    def __call__(self, text):
        text = " ".join(_known(w) for w in _phrases(text).split(" "))
        rows = _split(text)
        there = [i for i, (c, _) in enumerate(rows) if c in _IDS or c.isdigit()]
        if not there:
            return text
        letters = np.array([[_IDS.get(rows[i][0], 2) for i in there]], np.int64)
        hints = np.array([[_HINTS.get(frozenset(rows[i][1]), 1) for i in there]], np.int64)
        for i, n in zip(there, self._run(letters, hints, np.array([len(there)], np.int64)).ravel()):
            if "ء" <= rows[i][0] <= "ي":
                mine, its = rows[i][1], _SETS[int(n)] if n < len(_SETS) else ""
                rows[i][1] = mine if set(mine) - {SHADDA} else mine + its.replace(SHADDA, "").replace(SUKUN, "") if mine else its
        return "".join(c + m for c, m in rows)
