"""German IPA parsing, normalization, and text serialization."""

import re
import unicodedata

from .symbols import PHONE_SET, VOWEL_SET

STRESS_MARKS = {1: "ˈ", 2: "ˌ"}
_TIE = "\u0361"      # combining double inverted breve (affricates like t͡s)
_NONSYLL = "\u032f"  # combining inverted breve below (diphthong offglides like aɪ̯)
_SYLLABIC = "\u0329" # combining vertical line below (n̩, l̩, m̩)
_SYLLABIC_ABOVE = "\u030d"

# Multi-character tokens sorted longest-first for greedy IPA segmentation.
_MULTI_TOKENS = (
    # Tie-bar affricates
    ("p\u0361f", ("pf",)),
    ("t\u0361s", ("ts",)),
    ("t\u0361ʃ", ("tʃ",)),
    ("d\u0361ʒ", ("dʒ",)),
    ("t\u0361ɕ", ("tʃ",)),
    ("d\u0361ʑ", ("dʒ",)),
    # Diphthongs (with or without non-syllabic diacritic)
    ("aɪ\u032f", ("aɪ",)),
    ("aʊ\u032f", ("aʊ",)),
    ("ɔʏ\u032f", ("ɔɪ",)),
    ("ɔɪ\u032f", ("ɔɪ",)),
    ("ɛɪ\u032f", ("eː",)),
    ("eɪ\u032f", ("eː",)),
    ("oʊ\u032f", ("oː",)),
    ("ɔʊ\u032f", ("oː",)),
    ("aɪ", ("aɪ",)),
    ("aʊ", ("aʊ",)),
    ("ɔʏ", ("ɔɪ",)),
    ("ɔɪ", ("ɔɪ",)),
    ("ɛɪ", ("eː",)),
    ("eɪ", ("eː",)),
    ("oʊ", ("oː",)),
    ("ɔʊ", ("oː",)),
    ("uɪ\u032f", ("u", "i")),
    # Nasal vowels (long and short)
    ("ɑ\u0303ː", ("ɑ̃",)),
    ("a\u0303ː", ("ɑ̃",)),
    ("ɛ\u0303ː", ("ɛ̃",)),
    ("ɔ\u0303ː", ("ɔ̃",)),
    ("o\u0303ː", ("ɔ̃",)),
    ("œ\u0303ː", ("œ̃",)),
    ("ɑ\u0303", ("ɑ̃",)),
    ("a\u0303", ("ɑ̃",)),
    ("ɛ\u0303", ("ɛ̃",)),
    ("ɔ\u0303", ("ɔ̃",)),
    ("o\u0303", ("ɔ̃",)),
    ("œ\u0303", ("œ̃",)),
    ("ãː", ("ɑ̃",)),
    ("õː", ("ɔ̃",)),
    ("ã", ("ɑ̃",)),
    ("õ", ("ɔ̃",)),
    # Non-syllabic vocalized r
    ("ɐ\u032f", ("ɐ",)),
    # Syllabic consonants -> schwa + consonant
    ("n\u0329", ("ə", "n")),
    ("l\u0329", ("ə", "l")),
    ("m\u0329", ("ə", "m")),
    ("ŋ\u030d", ("ə", "ŋ")),
    ("ŋ\u0329", ("ə", "ŋ")),
    ("r\u0329", ("ɐ",)),
    # Long vowels
    ("aː", ("aː",)),
    ("ɑː", ("aː",)),
    ("eː", ("eː",)),
    ("ɛː", ("ɛː",)),
    ("iː", ("iː",)),
    ("oː", ("oː",)),
    ("uː", ("uː",)),
    ("yː", ("yː",)),
    ("øː", ("øː",)),
    ("œː", ("øː",)),
    ("ɔː", ("oː",)),
    ("ɪː", ("iː",)),
    ("ʊː", ("uː",)),
    ("ɜː", ("øː",)),
    ("æː", ("ɛː",)),
    # Plain affricates without tie bar
    ("pf", ("pf",)),
    ("ts", ("ts",)),
    ("tʃ", ("tʃ",)),
    ("dʒ", ("dʒ",)),
)

_SINGLE_MAP = {
    "p": ("p",), "b": ("b",), "t": ("t",), "d": ("d",), "k": ("k",), "ɡ": ("ɡ",), "g": ("ɡ",), 
    "f": ("f",), "v": ("v",), "s": ("s",), "z": ("z",), "ʃ": ("ʃ",), "ʒ": ("ʒ",), "ç": ("ç",), "x": ("x",), "χ": ("x",), "h": ("h",),
    "m": ("m",), "n": ("n",), "ŋ": ("ŋ",), "l": ("l",), "ɫ": ("l",), "ɬ": ("l",),
    "ʁ": ("ʁ",), "r": ("ʁ",), "ʀ": ("ʁ",), "ɹ": ("ʁ",), "ɾ": ("ʁ",), "ɽ": ("ʁ",),
    "j": ("j",), "w": ("w",), "ʋ": ("v",), "β": ("v",), "ɣ": ("ʁ",), "ɲ": ("n", "j"), "ʎ": ("l", "j"),
    "θ": ("s",), "ð": ("z",), "ɕ": ("ʃ",), "ʑ": ("ʒ",), "c": ("k",), "ɟ": ("ɡ",), "q": ("k",),
    "a": ("a",), "ɑ": ("a",), "æ": ("ɛ",), "ʌ": ("a",), "ɒ": ("ɔ",),
    "ɛ": ("ɛ",), "ɪ": ("ɪ",), "ɔ": ("ɔ",), "ʊ": ("ʊ",), "ʏ": ("ʏ",), "œ": ("œ",),
    "e": ("e",), "i": ("i",), "o": ("o",), "u": ("u",), "y": ("y",), "ø": ("ø",),
    "ə": ("ə",), "ɐ": ("ɐ",), "ɜ": ("ɐ",), "ɚ": ("ɐ",), "ɨ": ("ɪ",), "ʉ": ("ʊ",), "ᵻ": ("ɪ",),
}

_SKIP_CHARS = frozenset("ʔ /[]().|-‿ˌˈ\u0325\u032a\u031d\u031e\u031f\u0320\u032c\u033a\u033b\u031a\u030a\u0308\u031c\u02b0\u02b2\u02d1\u0361\u032f\u0329\u030d\u200b")


def to_text(phones):
    """[(phone, stress), ...] -> "ʃ t ʁ ˈaː s ə"."""
    return " ".join(STRESS_MARKS.get(stress, "") + phone for phone, stress in phones)


def from_text(text):
    """Parse space-separated German IPA phones with stress marks on vowels."""
    phones = []
    for unit in text.split():
        stress = 1 if unit[0] == "ˈ" else 2 if unit[0] == "ˌ" else 0
        phone = unit[1:] if stress else unit
        if phone not in PHONE_SET:
            raise ValueError(f"{phone!r} is not a phone of the German inventory")
        if stress and phone not in VOWEL_SET:
            raise ValueError(f"stress mark on the consonant {phone!r}")
        phones.append((phone, stress))
    return tuple(phones)


def parse_ipa_de(raw, add_monosyllable_stress=True):
    """Convert raw Wiktionary / WikiPron German IPA string to ((phone, stress), ...).

    Moves syllable-initial stress marks (ˈ, ˌ) onto the first vowel of the syllable.
    Returns None if any unmapped non-diacritic character remains or no phones are produced.
    """
    s = unicodedata.normalize("NFC", raw.strip())
    # Strip enclosing slashes/brackets and spaces
    s = s.strip("/[] ")
    # Normalize precomposed nasal vowels to base + combining tilde so table matches
    s = s.replace("ã", "a\u0303").replace("õ", "o\u0303").replace("ẽ", "e\u0303").replace("ĩ", "i\u0303").replace("ũ", "u\u0303")
    # Convert half-long ˑ to full length ː
    s = s.replace("ˑ", "ː")
    out = []
    pending_stress = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "ˈ":
            pending_stress = 1
            i += 1
            continue
        if ch == "ˌ":
            if pending_stress != 1:
                pending_stress = 2
            i += 1
            continue
        if ch in " .|‿-":
            i += 1
            continue
        matched = None
        for token, mapped in _MULTI_TOKENS:
            if s.startswith(token, i):
                matched = mapped
                i += len(token)
                break
        if matched is None:
            if ch in _SINGLE_MAP:
                matched = _SINGLE_MAP[ch]
                i += 1
            elif ch in _SKIP_CHARS or unicodedata.combining(ch):
                i += 1
                continue
            else:
                return None
        for ph in matched:
            if ph in VOWEL_SET and pending_stress:
                out.append((ph, pending_stress))
                pending_stress = 0
            else:
                out.append((ph, 0))
    if not out:
        return None
    # Collapse consecutive identical phones produced by rare spelling/assimilation artifacts
    collapsed = []
    for ph, st in out:
        if collapsed and collapsed[-1][0] == ph:
            collapsed[-1] = (ph, max(collapsed[-1][1], st))
        else:
            collapsed.append((ph, st))
    out = collapsed
    if add_monosyllable_stress and not any(st for _, st in out):
        vowel_indices = [idx for idx, (ph, _) in enumerate(out) if ph in VOWEL_SET and ph not in ("ə", "ɐ")]
        if not vowel_indices:
            vowel_indices = [idx for idx, (ph, _) in enumerate(out) if ph in VOWEL_SET]
        if len(vowel_indices) == 1:
            idx = vowel_indices[0]
            out[idx] = (out[idx][0], 1)
    return tuple(out)


def settle_stress(phones):
    """Ensure a word has valid stress only on vowels and at most one primary stress."""
    out = [(ph, st if ph in VOWEL_SET else 0) for ph, st in phones]
    primaries = [i for i, (_, st) in enumerate(out) if st == 1]
    if len(primaries) > 1:
        for idx in primaries[1:]:
            out[idx] = (out[idx][0], 2)
    return tuple(out)
