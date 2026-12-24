"""German word formation: inflections, derivational suffixes, and compound splitting.

German forms productive compounds (Krankenhausverwaltung, Sicherheitsmaßnahme)
often joined by linking elements (Fugenlaute: -s-, -es-, -n-, -en-, -er-, -e-).
In German compounds, primary stress stays on the first component while the
second component demotes its primary stress to secondary stress.
"""

from .symbols import VOWEL_SET

P = lambda *phones: tuple((phone, 0) for phone in phones)

# Common productive German suffixes (longest first) that attach cleanly to a known stem.
_SUFFIXES = (
    ("schaften", P("ʃ", "a", "f", "t", "ə", "n")),
    ("schaft", P("ʃ", "a", "f", "t")),
    ("keiten", P("k", "aɪ", "t", "ə", "n")),
    ("heiten", P("h", "aɪ", "t", "ə", "n")),
    ("ungen", P("ʊ", "ŋ", "ə", "n")),
    ("innen", P("ɪ", "n", "ə", "n")),
    ("liche", P("l", "ɪ", "ç", "ə")),
    ("lichen", P("l", "ɪ", "ç", "ə", "n")),
    ("licher", P("l", "ɪ", "ç", "ɐ")),
    ("liches", P("l", "ɪ", "ç", "ə", "s")),
    ("lichem", P("l", "ɪ", "ç", "ə", "m")),
    ("ische", P("ɪ", "ʃ", "ə")),
    ("ischen", P("ɪ", "ʃ", "ə", "n")),
    ("ischer", P("ɪ", "ʃ", "ɐ")),
    ("isches", P("ɪ", "ʃ", "ə", "s")),
    ("keit", P("k", "aɪ", "t")),
    ("heit", P("h", "aɪ", "t")),
    ("lich", P("l", "ɪ", "ç")),
    ("isch", P("ɪ", "ʃ")),
    ("chen", P("ç", "ə", "n")),
    ("lein", P("l", "aɪ", "n")),
    ("bare", P("b", "aː", "ʁ", "ə")),
    ("baren", P("b", "aː", "ʁ", "ə", "n")),
    ("bar", P("b", "aː", "ɐ")),
    ("ung", P("ʊ", "ŋ")),
    ("ige", P("ɪ", "ɡ", "ə")),
    ("igen", P("ɪ", "ɡ", "ə", "n")),
    ("iger", P("ɪ", "ɡ", "ɐ")),
    ("iges", P("ɪ", "ɡ", "ə", "s")),
    ("ig", P("ɪ", "ç")),
    ("in", P("ɪ", "n")),
    ("ern", P("ɐ", "n")),
    ("en", P("ə", "n")),
    ("er", P("ɐ",)),
    ("es", P("ə", "s")),
    ("em", P("ə", "m")),
    ("te", P("t", "ə")),
    ("ten", P("t", "ə", "n")),
    ("st", P("s", "t")),
    ("e", P("ə",)),
    ("n", P("n",)),
    ("s", P("s",)),
    ("t", P("t",)),
)

_VOICELESS = frozenset(("p", "t", "k", "f", "s", "ʃ", "ç", "x", "pf", "ts", "tʃ"))
_FINAL_DEVOICE = {"b": "p", "d": "t", "ɡ": "k", "v": "f", "z": "s", "ʒ": "ʃ"}

# Linking elements (Fugenlaute): spelling -> phones added between head and tail.
_FUGEN = (
    ("", ()),
    ("s", P("s")),
    ("es", P("ə", "s")),
    ("n", P("n")),
    ("en", P("ə", "n")),
    ("er", P("ɐ")),
    ("e", P("ə")),
)


def _demote(phones):
    """Demote primary stress (1) to secondary stress (2) for the second half of a compound."""
    return tuple((ph, 2 if st == 1 else st) for ph, st in phones)


def _ensure_primary(phones):
    if any(st == 1 for _, st in phones):
        return tuple(phones)
    out = list(phones)
    for i, (ph, st) in enumerate(out):
        if ph in VOWEL_SET and ph not in ("ə", "ɐ"):
            out[i] = (ph, 1)
            return tuple(out)
    return tuple(out)


def _join_seam(left, right):
    """Join two German phone sequences cleanly, avoiding duplicate adjacent consonants."""
    if not left or not right:
        return tuple(left) + tuple(right)
    left = list(left)
    right = list(right)
    # Strip word-initial glottal stop when a consonant-final stem takes a vowel-initial suffix?
    # Keep glottal stop for compounds (beachten, Haupt-eingang), collapse doubled identical consonants.
    if left[-1][0] == right[0][0] and left[-1][0] not in VOWEL_SET:
        left.pop()
    return tuple(left) + tuple(right)


def derive(word, lookup, compound_lookup=None):
    """Build a German pronunciation from known stems via suffixation or compound splitting."""
    if len(word) < 4:
        return None
    # 1. Try productive compound splitting first for longer German words (>= 7 chars)
    # because German compounds are very common and much cleaner than aggressive suffix stripping.
    if compound_lookup is not None and len(word) >= 7:
        res = _split_compound(word, compound_lookup, depth=0)
        if res is not None:
            return res

    # 2. Try productive suffixation on known stem.
    for suffix, phones in _SUFFIXES:
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            stem = word[:-len(suffix)]
            base = lookup(stem)
            if base is None and suffix in ("s", "n", "t", "st"):
                continue
            if base is None and not stem.endswith("e"):
                base = lookup(stem + "e")
                if base is not None and base[-1][0] == "ə":
                    base = base[:-1]
            if base is not None:
                # Re-voice final obstruent if suffix starts with a vowel (e.g. Tag -> Tage)
                if phones and phones[0][0] in VOWEL_SET and len(base) >= 1:
                    last_ph = base[-1][0]
                    if last_ph == "p" and stem.endswith("b"):
                        base = base[:-1] + (("b", 0),)
                    elif last_ph == "t" and stem.endswith("d"):
                        base = base[:-1] + (("d", 0),)
                    elif last_ph == "k" and stem.endswith("g"):
                        base = base[:-1] + (("ɡ", 0),)
                    elif last_ph == "s" and stem.endswith("s") and not stem.endswith("ss"):
                        base = base[:-1] + (("z", 0),)
                return _join_seam(base, phones)

    # 3. Try shorter compounds (>= 6 chars) if suffixation failed.
    if compound_lookup is not None and len(word) >= 6:
        res = _split_compound(word, compound_lookup, depth=0)
        if res is not None:
            return res

    return None


def _split_compound(word, lookup, depth=0):
    """Split a German compound word into two (or three) known parts with optional Fugenlaut."""
    if depth > 2 or len(word) < 6:
        return None
    best = None
    # Try longest right-hand head first (German heads are on the right).
    for cut in range(3, len(word) - 2):
        left_raw = word[:cut]
        right_raw = word[cut:]
        for fuge, fuge_phones in _FUGEN:
            if fuge and not right_raw.startswith(fuge):
                continue
            head_str = right_raw[len(fuge):]
            if len(head_str) < 3:
                continue
            left_p = lookup(left_raw)
            if left_p is None:
                continue
            right_p = lookup(head_str)
            if right_p is None and depth < 1 and len(head_str) >= 7:
                right_p = _split_compound(head_str, lookup, depth + 1)
            if right_p is None:
                continue
            # Prefer fewer fuge chars and balanced/longer components
            score = (len(fuge) == 0, min(len(left_raw), len(head_str)), len(head_str))
            if best is None or score > best[0]:
                left_stressed = _ensure_primary(left_p)
                right_demoted = _demote(right_p)
                if fuge_phones:
                    combined = _join_seam(_join_seam(left_stressed, fuge_phones), right_demoted)
                else:
                    combined = _join_seam(left_stressed, right_demoted)
                best = (score, combined)
    return best[1] if best is not None else None
