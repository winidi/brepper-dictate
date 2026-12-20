"""Learning from corrections: words the user changed in the text card
before sending (gui.MainWindow._edit_sent) that the recognizer got wrong
by their sound go into "Names and terms" as "heard -> meant", so the next
dictation is written the meant way (core.apply_replacements).

Only what looks like a misheard name or term is learnt: one to three words
swapped for one to three words that sound alike, the meant words with a
capital letter or a digit (a name, a noun, a product), the heard ones at
least MIN_LETTERS long. A rewrite, a grammar fix (das -> dass) or a changed
fact (morgen -> übermorgen) is left alone."""
import difflib
import re

MIN_LETTERS = 4        # shorter heard words are too often real words (die, das, Sie)
ALIKE = 0.7            # how alike, letters and sound together (difflib ratios)
MAX_WORDS = 3

_WORD = re.compile(r"[\w][\w'’.-]*[\w]|[\w]", re.UNICODE)


def _words(text):
    return _WORD.findall(text or "")


def _letters(text):
    return re.sub(r"[^\w]|_|\d", "", text.lower())


def phonetic(word: str) -> str:
    """The Kölner Phonetik code of a word: German letters by their sound,
    so "Rapper" (717) and "Brepper" (1717) are near, "Montag" and
    "Dienstag" are not."""
    w = re.sub(r"[^a-zäöüß]", "", word.lower())
    codes = []
    for i, ch in enumerate(w):
        before, after = (w[i - 1] if i else ""), (w[i + 1] if i + 1 < len(w) else "")
        if ch in "aeijouyäöü":
            c = "0"
        elif ch == "h":
            c = ""
        elif ch == "b" or (ch == "p" and after != "h"):
            c = "1"
        elif ch in "dt":
            c = "8" if after in ("c", "s", "z", "ß") and after else "2"
        elif ch in "fvw" or ch == "p":
            c = "3"
        elif ch in "gkq":
            c = "4"
        elif ch == "c":
            if not before:
                c = "4" if after in "ahkloqrux" and after else "8"
            else:
                c = "8" if before in "sz" or after not in "ahkoqux" or not after else "4"
        elif ch == "x":
            c = "8" if before in ("c", "k", "q") and before else "48"
        elif ch == "l":
            c = "5"
        elif ch in "mn":
            c = "6"
        elif ch == "r":
            c = "7"
        else:                          # s, z, ß
            c = "8"
        codes.append(c)
    out = ""
    for c in "".join(codes):
        if not out or c != out[-1]:
            out += c
    return out[:1] + out[1:].replace("0", "")


def sounds_alike(heard: str, meant: str) -> bool:
    a, b = _letters(heard), _letters(meant)
    if not a or not b:
        return False
    if a == b:                         # the same letters: only the spaces differ (Post Gres -> Postgres)
        return heard.count(" ") != meant.count(" ")
    if a in b or b in a:               # a word added or cut (morgen -> übermorgen): a change of meaning
        return False
    letters = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    sound = difflib.SequenceMatcher(None, phonetic(a), phonetic(b), autojunk=False).ratio()
    return (letters + sound) / 2 >= ALIKE


def learnable(heard: str, edited: str) -> list:
    """The (heard, meant) pairs worth learning from heard -> edited."""
    a, b = _words(heard), _words(edited)
    match = difflib.SequenceMatcher(None, [w.lower() for w in a], [w.lower() for w in b], autojunk=False)
    pairs = []
    for tag, i1, i2, j1, j2 in match.get_opcodes():
        if tag != "replace" or not (1 <= i2 - i1 <= MAX_WORDS and 1 <= j2 - j1 <= MAX_WORDS):
            continue
        wrong, right = " ".join(a[i1:i2]), " ".join(b[j1:j2])
        if len(_letters(wrong)) < MIN_LETTERS or not re.search(r"[A-ZÄÖÜ\d]", right):
            continue
        if sounds_alike(wrong, right) and (wrong, right) not in pairs:
            pairs.append((wrong, right))
    return pairs


def add_to_vocabulary(text: str, pairs) -> str:
    """The vocabulary text (core.parse_vocabulary) with each pair as a line
    "heard -> meant"; a line for the same heard words is replaced."""
    lines = (text or "").splitlines()
    for wrong, right in pairs:
        line = f"{wrong} -> {right}"
        for i, old in enumerate(lines):
            rule = old.split("#", 1)[0]
            if "->" in rule and rule.split("->", 1)[0].strip().lower() == wrong.lower():
                lines[i] = line
                break
        else:
            lines.append(line)
    return "\n".join(lines)
