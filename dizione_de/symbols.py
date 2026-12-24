"""German phone inventory and token sequence builder for tiny-voca-de.

57 Standard German IPA phones (27 consonants, 30 vowels/diphthongs),
12 punctuation marks, and 5 special tokens (74 total).
Lexical stress is a parallel feature (0 none, 1 primary, 2 secondary).
The order is append-only: models trained on these ids depend on it.
"""

from dataclasses import dataclass

PAD, BOS, EOS, SP, UNK = "<pad>", "<bos>", "<eos>", "<sp>", "<unk>"
SPECIALS = (PAD, BOS, EOS, SP, UNK)
PUNCTUATION = (",", ".", "?", "!", ";", ":", "\"", "'", "(", ")", "—", "…")
CONSONANTS = (
    "p", "b", "t", "d", "k", "ɡ",
    "f", "v", "s", "z", "ʃ", "ʒ", "ç", "x", "h",
    "pf", "ts", "tʃ", "dʒ",
    "m", "n", "ŋ",
    "l", "ʁ", "j", "w",
)
VOWELS = (
    "a", "ɛ", "ɪ", "ɔ", "ʊ", "ʏ", "œ",
    "aː", "eː", "ɛː", "iː", "oː", "uː", "yː", "øː",
    "e", "i", "o", "u", "y", "ø",
    "ə", "ɐ",
    "aɪ", "aʊ", "ɔɪ",
    "ɑ̃", "ɛ̃", "ɔ̃", "œ̃",
)
PHONES = CONSONANTS + VOWELS
SYMBOLS = SPECIALS + PUNCTUATION + PHONES
SYMBOL_TO_ID = {symbol: index for index, symbol in enumerate(SYMBOLS)}
PHONE_SET = frozenset(PHONES)
VOWEL_SET = frozenset(VOWELS)
VOICELESS_SET = frozenset(("p", "t", "k", "f", "s", "ʃ", "ç", "x", "h", "pf", "ts", "tʃ"))
STRESS_MARKS = {1: "ˈ", 2: "ˌ"}


@dataclass(frozen=True)
class Phonemized:
    symbols: tuple
    ids: tuple
    stress: tuple
    unknown: tuple

    def __len__(self):
        return len(self.ids)

    def __str__(self):
        return " ".join(STRESS_MARKS.get(level, "") + symbol for symbol, level in zip(self.symbols, self.stress))


def tokenize(pieces):
    """Build the token sequence from (is_punctuation, value) pieces."""
    symbols, stress, unknown = [BOS], [0], []
    for punctuation, value in pieces:
        if punctuation:
            if symbols[-1] != value:
                symbols.append(value)
                stress.append(0)
            continue
        for word in value:
            if symbols[-1] in PHONE_SET or symbols[-1] == UNK:
                symbols.append(SP)
                stress.append(0)
            for phone, level in word:
                if phone in PHONE_SET:
                    symbols.append(phone)
                    stress.append(level)
                else:
                    unknown.append(phone)
                    symbols.append(UNK)
                    stress.append(0)
    symbols.append(EOS)
    stress.append(0)
    if not any(s in PHONE_SET or s == UNK for s in symbols):
        raise ValueError("the text has nothing to pronounce")
    return Phonemized(tuple(symbols), tuple(SYMBOL_TO_ID[s] for s in symbols), tuple(stress), tuple(unknown))
