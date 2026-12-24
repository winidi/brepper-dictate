"""The Turkish phone inventory and the token sequence built from it.

24 consonants and 15 vowels (8 short, 7 long), the same 12 punctuation marks and 5
special tokens as tiny-voca. Lexical stress is a parallel feature (0 none,
1 primary, 2 secondary), not a symbol. The order is append-only: a model trained
on these ids depends on it.

Every phone is a label of the forced aligner tiny-voca uses
(facebook/wav2vec2-lv-60-espeak-cv-ft), so one aligned label is one token.

Allophones that change how a word sounds are separate phones: palatal [c ɟ]
(k, g next to a front vowel, or before â/û in loanwords), light [l] and dark
[ɫ], [ŋ] before a velar. Vowel length comes from ğ, from a circumflex, or from
the exception list.
"""

from dataclasses import dataclass

PAD, BOS, EOS, SP, UNK = "<pad>", "<bos>", "<eos>", "<sp>", "<unk>"
SPECIALS = (PAD, BOS, EOS, SP, UNK)
PUNCTUATION = (",", ".", "?", "!", ";", ":", '"', "'", "(", ")", "—", "…")
CONSONANTS = ("p", "b", "t", "d", "k", "ɡ", "c", "ɟ", "f", "v", "s", "z", "ʃ", "ʒ", "h",
              "m", "n", "ŋ", "l", "ɫ", "ɾ", "j", "tʃ", "dʒ")
SHORT_VOWELS = ("a", "e", "i", "ɯ", "o", "ø", "u", "y")
# No long ɯ: it is rare (sığ) and the forced aligner has no label for it.
LONG_VOWELS = tuple(v + "ː" for v in SHORT_VOWELS if v != "ɯ")
VOWELS = SHORT_VOWELS + LONG_VOWELS
PHONES = CONSONANTS + VOWELS
SYMBOLS = SPECIALS + PUNCTUATION + PHONES
SYMBOL_TO_ID = {symbol: index for index, symbol in enumerate(SYMBOLS)}
PHONE_SET = frozenset(PHONES)
VOWEL_SET = frozenset(VOWELS)
CONSONANT_SET = frozenset(CONSONANTS)
STRESS_MARKS = {1: "ˈ", 2: "ˌ"}


@dataclass(frozen=True)
class Phonemized:
    symbols: tuple
    ids: tuple
    stress: tuple
    unknown: tuple  # phones outside the inventory (never produced by the built-in rules)

    def __len__(self):
        return len(self.ids)

    def __str__(self):
        return " ".join(STRESS_MARKS.get(level, "") + symbol for symbol, level in zip(self.symbols, self.stress))


def tokenize(pieces):
    """Build the token sequence from ``(is_punctuation, value)`` pieces, where a
    text piece's value is a list of words and a word is a list of
    ``(phone, stress)``. Words are separated by ``<sp>``; repeated punctuation is
    collapsed. Same contract as tiny-voca's ``text.tokenize``."""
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
