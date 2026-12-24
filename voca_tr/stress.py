"""Where the main stress of a Turkish word falls.

Order of authority for one word:
  1. stress written in the exception list (loanwords, adverbs, brands)
  2. a known root (place name or exception) at the start of the word: the root
     keeps its stress whatever suffixes follow ("Ankara'da" -> AN-ka-ra-da)
  3. place names: Sezer's rule (antepenult if it is heavy and the penult light,
     otherwise the penult)
  4. an unstressable suffix (negative -mA-, -(I)yor, -(y)ken, -(y)lA, -DIr,
     -(y)IncA, -mAdAn, -(y)ArAk): stress on the syllable before it
  5. otherwise the last syllable
Clitics (de/da, mi, ki, ile, ve) carry no stress at all; the engine handles them.
"""

import re

from .symbols import VOWEL_SET

# Unstressable suffixes, as (pattern, group): the stress goes on the last vowel
# before the start of ``group``. Each needs at least two letters of stem.
_SUFFIXES = (
    (re.compile(r"^(?P<stem>.{2,}?)(?P<s>m[ıiuü]yor.*)$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?)(?P<s>m[ae](?:d[ıiuü]|y[ae]c[ae]k|m[ıiuü]ş|z).*)$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?)(?P<s>m[ae](?:d[ae]n|s[ıi]n(?:l[ae]r)?|y[ıi]n(?:[ıi]z)?))$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?[ıiuü])(?P<s>yor.*)$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?)(?P<s>y?ken)$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?)(?P<s>yl[ae])$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?[ıiuü])(?P<s>nc[ae])$"), "s"),
    (re.compile(r"^(?P<stem>.{2,}?[ae])(?P<s>r[ae]k)$"), "s"),
    (re.compile(r"^(?P<stem>.{3,}?)(?P<s>[dt][ıiuü]r(?:lar|ler)?)$"), "s"),
)
# Words the suffix patterns would get wrong.
_NOT_SUFFIXED = frozenset("""
namaz kemer gemi erken diken teken düşünce gece ekmek gerek yürek kürek direk birlikte
getir götür bitir yetir kadir hatır bakır tatır satır yatır batır mısır demir kadar
şimdi süre hayır yorum yorgan doymaz biraz beyaz niyaz ayaz pamuk
""".split())


def vowel_positions(phones):
    return [i for i, p in enumerate(phones) if p in VOWEL_SET]


def syllable_weights(phones):
    """Heavy (True) or light per syllable: a long vowel or a closed syllable is heavy.
    A syllable is closed when two or more consonants follow its vowel before the
    next vowel, or (last syllable) when any consonant follows it."""
    vowels = vowel_positions(phones)
    weights = []
    for k, v in enumerate(vowels):
        end = vowels[k + 1] if k + 1 < len(vowels) else len(phones)
        consonants = end - v - 1
        last = k + 1 == len(vowels)
        closed = consonants >= 1 if last else consonants >= 2
        weights.append(closed or phones[v].endswith("ː"))
    return weights


def sezer(phones):
    """Syllable index (0-based) of the stress of a place name."""
    weights = syllable_weights(phones)
    n = len(weights)
    if n <= 1:
        return 0
    if n >= 3 and weights[n - 3] and not weights[n - 2]:
        return n - 3
    return n - 2


def suffix_syllable(word, phones):
    """Stressed syllable when the word ends in an unstressable suffix, else None."""
    if word in _NOT_SUFFIXED:
        return None
    for pattern, group in _SUFFIXES:
        m = pattern.match(word)
        if not m:
            continue
        stem = word[:m.start(group)]
        n = sum(1 for ch in stem if ch in "aeıioöuüâîû")
        if n == 0:
            continue
        return n - 1
    return None


def place(phones, syllable):
    """Mark ``syllable`` (0-based; negative counts from the end) as stressed."""
    vowels = vowel_positions(phones)
    if not vowels:
        return [(p, 0) for p in phones]
    if syllable < 0:
        syllable += len(vowels)
    syllable = max(0, min(syllable, len(vowels) - 1))
    target = vowels[syllable]
    return [(p, 1 if i == target else 0) for i, p in enumerate(phones)]
