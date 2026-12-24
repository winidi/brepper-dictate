"""The phonemizer: text -> words of (phone, stress), clause by clause.

Order of authority for one word:
  1. the user's override list
  2. the built-in exception list (respelling and stress)
  3. a written root ("Ankara'da", "WhatsApp'tan") or a known root at the start
     of the word: the root's pronunciation and stress, the suffix after it
  4. clitics (de/da, mi, ki, ile, ve): no stress
  5. letter rules (g2p.py) and stress rules (stress.py)
Letters read one by one (from the text rules) carry a secondary stress each and
the main stress on the last one, like an English initialism in dizione.
"""

import re

from . import g2p, stress, tables
from .rules import LETTER, ROOT, SPELL_CLOSE, SPELL_OPEN, normalize
from .symbols import PUNCTUATION
from .turkish import lower

_TOKEN = re.compile(
    SPELL_OPEN + r"[^" + SPELL_CLOSE + r"]*" + SPELL_CLOSE
    + r"|[" + LETTER + ROOT + r"]+"
    + r"|[" + re.escape("".join(PUNCTUATION)) + r"]")
_SUFFIX_START = re.compile(r"^(?:[yns]?[aeıioöuü]|[dtlmcçk][aeıioöuü]|ğ[ıiuü])")


class Phonemizer:
    def __init__(self, overrides=None):
        self.exceptions = tables.pronunciations("exceptions.txt")
        self.places = tables.places()
        self.functions = tables.function_words()
        self.overrides = {}
        if overrides:
            self.add_overrides(overrides)
        self._cache = {}

    def add_overrides(self, source):
        """``{word: "respelling<TAB>stressed syllable"}`` (or a table's text): wins over everything."""
        self.overrides.update(tables.pronunciations(source))
        self._cache = {}

    # ---- one word ----------------------------------------------------------

    def _listed(self, word):
        if word in self.overrides:
            return self.overrides[word]
        return self.exceptions.get(word)

    def _root_of(self, word):
        """The longest known root at the start of ``word`` followed by a suffix."""
        for k in range(len(word) - 1, 2, -1):
            root, rest = word[:k], word[k:]
            if (self._listed(root) or root in self.places) and len(rest) <= 9 and _SUFFIX_START.match(rest):
                return root, rest
        return None

    def _with_root(self, root, rest):
        listed = self._listed(root)
        if listed:
            respelling, syllable = listed
            spoken_root = respelling or root
            phones = g2p.letters_to_phones(spoken_root + rest, respelling=bool(respelling))
            root_phones = g2p.letters_to_phones(spoken_root, respelling=bool(respelling))
            n = len(stress.vowel_positions(root_phones))
            if syllable is None:
                index = n - 1
            else:
                index = syllable - 1 if syllable > 0 else n + syllable
            return stress.place(phones, index)
        phones = g2p.letters_to_phones(root + rest)
        return stress.place(phones, stress.sezer(g2p.letters_to_phones(root)))

    def word(self, text):
        """One written word (lower or upper case, may hold a ROOT mark) -> ((phone, stress), ...)."""
        key = text
        if key in self._cache:
            return self._cache[key]
        root, _, rest = text.partition(ROOT)
        root, rest = lower(root), lower(rest)
        full = root + rest
        listed = self._listed(full)
        if listed:
            respelling, syllable = listed
            phones = g2p.letters_to_phones(respelling or full, respelling=bool(respelling))
            result = stress.place(phones, -1 if syllable is None else (syllable - 1 if syllable > 0 else syllable))
        elif rest and (self._listed(root) or root in self.places):
            result = self._with_root(root, rest)
        elif full in self.places:
            phones = g2p.letters_to_phones(full)
            result = stress.place(phones, stress.sezer(phones))
        elif full in self.functions:
            result = [(p, 0) for p in g2p.letters_to_phones(full)]
        else:
            found = self._root_of(full)
            if found:
                result = self._with_root(*found)
            else:
                phones = g2p.letters_to_phones(full)
                syllable = stress.suffix_syllable(full, phones)
                result = stress.place(phones, -1 if syllable is None else syllable)
        result = tuple(result)
        self._cache[key] = result
        return result

    def spelled(self, names):
        """Letter names of one spelling: secondary stress on each, main on the last."""
        words = []
        for k, name in enumerate(names):
            level = 1 if k == len(names) - 1 else 2
            words.append(tuple((p, level if s else 0) for p, s in self.word(name)))
        return words

    # ---- text --------------------------------------------------------------

    def normalize(self, text):
        return normalize(text)

    def pieces(self, text):
        """``(True, mark)`` for punctuation and ``(False, words)`` for text, in order."""
        spoken = normalize(text)
        out = []
        words = []
        for m in _TOKEN.finditer(spoken):
            token = m.group(0)
            if token[0] == SPELL_OPEN:
                names = token[1:-1].split()
                # "yumuşak ge" and "çift ve" are two words but one letter
                words.extend(self.spelled(names))
            elif token in PUNCTUATION:
                if words:
                    out.append((False, words))
                    words = []
                out.append((True, token))
            else:
                w = self.word(token)
                if w:
                    words.append(w)
        if words:
            out.append((False, words))
        return out

    def said(self, text):
        """The words the text rules produce, as a plain string (for tests and debugging)."""
        spoken = normalize(text)
        spoken = spoken.replace(SPELL_OPEN, "[").replace(SPELL_CLOSE, "]").replace(ROOT, "+")
        return spoken
