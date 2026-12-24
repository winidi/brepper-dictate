"""Turkish letters to phones.

Turkish is written almost as it is said, so this is a set of rules, not a
dictionary or a model:

* k, g, l follow the nearest vowel: next to a front vowel (e i ö ü) they are
  palatal [c ɟ] and light [l], next to a back vowel velar [k ɡ] and dark [ɫ].
  The vowel that counts is the next one when it follows directly, otherwise the
  previous one (the vowel of the same syllable), otherwise the next one.
* A circumflex after k, g or l marks a palatal or light consonant in a loanword
  (kâr, gâvur, lâle); elsewhere it marks a long vowel (hâlâ, millî).
* ğ lengthens the vowel before it at the end of a word or before a consonant
  (dağ, yağmur), merges two equal vowels into one long one (ağa), is [j] between
  front vowels (değil), and otherwise lengthens the vowel before it (doğum).
* n before k or g is [ŋ] (renk, mangal).

Loanwords that break these rules (kontrol, alkol, saat) are in the exception
list as respellings or as phones.
"""

from .turkish import lower

_VOWEL_PHONE = {"a": "a", "e": "e", "i": "i", "ı": "ɯ", "o": "o", "ö": "ø", "u": "u", "ü": "y",
                "â": "a", "î": "i", "û": "u"}
_FRONT_LETTERS = set("eiöüî")
_VOWEL_LETTERS = set(_VOWEL_PHONE)
_CONSONANT_PHONE = {"b": "b", "c": "dʒ", "ç": "tʃ", "d": "d", "f": "f", "h": "h", "j": "ʒ", "m": "m",
                    "n": "n", "p": "p", "r": "ɾ", "s": "s", "ş": "ʃ", "t": "t", "v": "v", "y": "j",
                    "z": "z"}
# Letters outside the Turkish alphabet, said the Turkish way.
_FOREIGN = {"w": "v", "x": "ks", "q": "k", "ä": "e", "é": "e", "è": "e", "ê": "e", "á": "a", "à": "a",
            "ó": "o", "ò": "o", "ô": "o", "í": "i", "ì": "i", "ú": "u", "ù": "u", "ñ": "n", "ß": "s"}
LETTERS = set(_VOWEL_PHONE) | set(_CONSONANT_PHONE) | set("kglğ")
# Respelling markers (exception list only): light l, palatal k and g, long vowel.
_MARKERS = {"L": "ł", "K": "ķ", "G": "ģ", ":": "ː"}
_MARKER_PHONE = {"ł": "l", "ķ": "c", "ģ": "ɟ"}


def clean(word, respelling=False):
    """Lower case, foreign letters replaced, everything but letters dropped.
    With ``respelling``, the exception-list markers L K G : are kept."""
    if respelling:
        word = "".join(_MARKERS.get(ch, ch) for ch in word)
    word = lower(word)
    out = []
    for ch in word:
        if ch in LETTERS or (respelling and (ch in _MARKER_PHONE or ch == "ː")):
            out.append(ch)
        elif ch in _FOREIGN:
            out.append(_FOREIGN[ch])
    return "".join(out)


def _context_vowel(word, i):
    """The vowel letter that decides palatal/velar for the consonant at i."""
    if i + 1 < len(word) and word[i + 1] in _VOWEL_LETTERS:
        return word[i + 1]
    # A stop before r or l and a vowel opens the next syllable (telgraf, program).
    if i + 2 < len(word) and word[i + 1] in "rl" and word[i + 2] in _VOWEL_LETTERS:
        return word[i + 2]
    for j in range(i - 1, -1, -1):
        if word[j] in _VOWEL_LETTERS:
            return word[j]
    for j in range(i + 1, len(word)):
        if word[j] in _VOWEL_LETTERS:
            return word[j]
    return "e"


def _lengthen(phones):
    """Lengthen the last vowel already emitted (for ğ)."""
    for k in range(len(phones) - 1, -1, -1):
        p = phones[k]
        if p in _VOWEL_PHONE.values():
            if p != "ɯ":  # no long ɯ in the inventory
                phones[k] = p + "ː"
            return True
        if p.endswith("ː"):
            return True
    return False


def letters_to_phones(word, respelling=False):
    """A Turkish word (or an exception-list respelling) -> list of phones."""
    word = clean(word, respelling)
    phones = []
    i = 0
    n = len(word)
    while i < n:
        ch = word[i]
        nxt = word[i + 1] if i + 1 < n else ""
        if ch in _MARKER_PHONE:
            phones.append(_MARKER_PHONE[ch])
        elif ch == "ː":
            _lengthen(phones)
        elif ch in _VOWEL_LETTERS:
            phone = _VOWEL_PHONE[ch]
            if ch in "âîû":
                after_kgl = i > 0 and word[i - 1] in "kgl"
                if not after_kgl or ch == "î":
                    phone += "ː"
            phones.append(phone)
        elif ch in "kg":
            v = _context_vowel(word, i)
            palatal = v in _FRONT_LETTERS or (nxt != "" and nxt in "âû")
            phones.append(("c" if ch == "k" else "ɟ") if palatal else ("k" if ch == "k" else "ɡ"))
        elif ch == "l":
            v = _context_vowel(word, i)
            phones.append("l" if (v in _FRONT_LETTERS or (nxt != "" and nxt in "âû")) else "ɫ")
        elif ch == "ğ":
            prev_v = next((word[j] for j in range(i - 1, -1, -1) if word[j] in _VOWEL_LETTERS), "")
            if nxt in _VOWEL_LETTERS:
                if prev_v in _FRONT_LETTERS and nxt in _FRONT_LETTERS:
                    phones.append("j")
                elif _VOWEL_PHONE.get(nxt) == _VOWEL_PHONE.get(prev_v) and phones and phones[-1] == _VOWEL_PHONE.get(prev_v):
                    if phones[-1] != "ɯ":  # no long ɯ in the inventory (çıktığında)
                        phones[-1] = phones[-1] + "ː"
                    i += 2  # the second vowel is merged into the long one
                    continue
                else:
                    _lengthen(phones)
            else:
                _lengthen(phones)
        elif ch == "n" and nxt != "" and nxt in "kgķģ":
            phones.append("ŋ")
        elif ch in _CONSONANT_PHONE:
            phones.append(_CONSONANT_PHONE[ch])
        i += 1
    return phones
