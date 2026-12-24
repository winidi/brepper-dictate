"""Polish: words to the sounds the voice knows. Spelling is almost a sound script; what is left is that consonants next to each other
agree in voice, the nose vowels ą and ę, and the stress on the last syllable but one.

    phrase(["dobry", "dzień"]) -> [[("d", 0), ("ɔ", 1), ("b", 0), ("r", 0), ("ɨ", 0)], [("dʑ", 0), ("ɛ", 1), ("ɲ", 0)]]
"""
import re

VOICED = dict(zip("b d ɡ v z ʒ ʑ dz dʒ dʑ bʲ ɡʲ vʲ ɣ".split(), "p t k f s ʃ ɕ ts tʃ tɕ pʲ kʲ fʲ x".split()))
VOICE = {b: a for a, b in VOICED.items()}
VOWEL = frozenset("a ɛ i ɔ u ɨ ɔ̃ ɛ̃".split())
SOFT = {"c": "tɕ", "s": "ɕ", "z": "ʑ", "n": "ɲʲ", "dz": "dʑ", "b": "bʲ", "p": "pʲ", "w": "vʲ", "f": "fʲ", "m": "mʲ", "k": "kʲ", "g": "ɡʲ"}
PLAIN = {"a": "a", "b": "b", "c": "ts", "ć": "tɕ", "d": "d", "e": "ɛ", "f": "f", "g": "ɡ", "h": "x", "i": "i", "j": "j", "k": "k", "l": "l", "ł": "w", "m": "m", "n": "n", "ń": "ɲ", "o": "ɔ", "ó": "u", "p": "p", "r": "r",
         "s": "s", "ś": "ɕ", "t": "t", "u": "u", "w": "v", "y": "ɨ", "z": "z", "ź": "ʑ", "ż": "ʒ", "ch": "x", "cz": "tʃ", "dz": "dz", "dź": "dʑ", "dż": "dʒ", "rz": "RZ", "sz": "ʃ", "q": "k", "v": "v", "x": "k s", "ä": "ɛ", "ö": "ɛ",
         "ü": "u", "ß": "s", "é": "ɛ", "è": "ɛ", "ê": "ɛ", "á": "a", "à": "a", "ç": "s", "ñ": "ɲ", "č": "tʃ", "š": "ʃ", "ž": "ʒ", "í": "i"}
_LETTERS = re.compile("ch|cz|dz(?=[^aeiouyąęó])?|dź|dż|rz|sz|[^\\W\\d_]")
# Words from elsewhere, written as a Pole would spell them; and those where r+z are two sounds.
FOREIGN = dict(p.split("=") for p in """weekend=łikend weekendu=łikendu google=gugl facebook=fejsbuk facebooku=fejsbuku windows=łindołs youtube=jutub wi-fi=łifi wifi=łifi online=onlajn offline=oflajn e-mail=imejl email=imejl e-maila=imejla
 e-maile=imejle maila=mejla mail=mejl maile=mejle mailem=mejlem spotify=spotifaj netflix=netfliks whatsapp=łotsap microsoft=majkrosoft office=ofis outlook=ałtluk excel=eksel word=łord chrome=chrom firefox=fajerfoks bluetooth=blutuf laptop=laptop
 smartfon=smartfon iphone=ajfon ipad=ajpad android=android apple=epl amazon=amazon login=login brepper=breper jazz=dżez marznąć=mar-znąć zamarzać=zamar-zać brexit=breksit gigabajt=gigabajt screenshot=skrinszot team=tim teams=tims zoom=zum
 software=softłer web=łeb browser=brałzer link=link download=dałnlołd ok=okej usa=usa eiffla=ajfla eiffel=ajfel""".split())
# Endings before which the stress stays one or two syllables further in front.
_EARLY = re.compile("(?:ł[aoy]?by(?:m|ś)?|liby)$|(?:li|ły)(?:śmy|ście)$|(?:liby|łyby)(?:śmy|ście)$|(?:matemat|fiz|gramat|amer|polit|techn|muz|klin|botan|logist|elektron|informat|statyst|mechan|chem)[yi](?:k[aioęą]?|c[ei])$|repub?lic?[kc][aięąe]$")
# They lean on the word behind them.
LIGHT = frozenset("a i o u w z we ze do na za od po ku bez dla pod nad przed przy przez się to że nie czy lub oraz jest są by mi ci go mu ją je tę te ten ta co jak".split())


def word(w, after=""):
    """The sounds of one word; after: the first sound of the next one, for w and z."""
    w = FOREIGN.get(w, w).replace("iętna", "ietna")
    letters = _LETTERS.findall(w) if "-" not in w else [x for part in w.split("-") for x in _LETTERS.findall(part) + ["-"]][:-1]
    out, i = [], 0
    while i < len(letters):
        a, b, c = letters[i], letters[i + 1] if i + 1 < len(letters) else "", letters[i + 2] if i + 2 < len(letters) else ""
        i += 1
        if a == "-":
            continue
        if a in "ąę":
            v = "ɔ" if a == "ą" else "ɛ"
            if not b:
                out.append("ɔ̃" if a == "ą" else "ɛ")
            elif b in ("b", "p"):
                out += [v, "m"]
            elif b in ("k", "g"):
                out += [v, "ŋ"]
            elif b in ("ć", "dź") or b in ("c", "dz") and c == "i":
                out += [v, "ɲ"]
            elif b in ("d", "t", "c", "dz", "cz", "dż"):
                out += [v, "n"]
            elif b in ("ś", "ź") or b in ("s", "z") and c == "i":
                out += [v, "ɲ"]
            elif b in ("l", "ł"):
                out.append(v)
            else:
                out.append(v + "̃")
        elif b == "i" and a in SOFT and c:
            i += 1
            if c not in "aeiouóąęy":
                out += [{**PLAIN, "n": "ɲ", "b": "bʲ", "g": "ɡʲ", "c": "tɕ", "s": "ɕ", "z": "ʑ", "dz": "dʑ"}[a], "i"]
            elif a in "bf" or a == "p" and i == len(letters) - 1:
                out += [PLAIN[a], "j"]
            else:
                out.append(SOFT[a])
        elif b == "i" and a in SOFT:
            out += [{**PLAIN, "n": "ɲ", "b": "bʲ", "g": "ɡʲ", "c": "tɕ", "s": "ɕ", "z": "ʑ", "dz": "dʑ"}[a], "i"]
            i += 1
        elif a == "ł" and out and b and out[-1] not in VOWEL and PLAIN.get(b, "a") not in VOWEL:
            continue                                # jabłko
        elif a == "u" and out and out[-1] in ("a", "ɛ") and b and not re.match("(?:na|za|nie|prze|po)u", w) and not w.endswith("eum"):
            out.append("w")                         # auto, Europa
        elif b == "i" and c and c in "aeouóąę" and a in ("d", "t", "r", "l", "ch", "h", "j"):
            out += [PLAIN[a], "j"]
            i += 1
        else:
            out += PLAIN.get(a, "").split()
    s = _agree([x for x in out if x], after)
    s = ["ɲ" if x == "ɲʲ" and i + 1 < len(s) and s[i + 1] not in VOWEL else "ŋ" if x == "n" and i + 1 < len(s) and s[i + 1] in ("k", "ɡ", "kʲ", "ɡʲ") else x for i, x in enumerate(s)]
    return [x for i, x in enumerate(s) if not (x == "s" and s[i - 1:i] == ["s"] and i == len(s) - 1)]


def _agree(s, after):
    """The last consonant of a group decides for all; at the end of a word they are voiceless. rz and w follow instead."""
    s = list(s)
    for i, x in enumerate(s):                       # przez, twarz, kwiat: rz and w follow the voiceless one before them
        if x == "RZ" or x in ("v", "vʲ"):
            s[i] = VOICED.get({"RZ": "ʒ"}.get(x, x)) if i and s[i - 1] in VOICE else {"RZ": "ʒ"}.get(x, x)
    voiced = after in VOICED
    for i in range(len(s) - 1, -1, -1):
        x = s[i]
        if x in VOICED or x in VOICE:
            last = i == len(s) - 1
            if last:
                s[i] = VOICE.get(x, x) if voiced else VOICED.get(x, x)
            elif s[i + 1] in VOICED and s[i + 1] not in ("v", "vʲ"):
                s[i] = VOICE.get(x, x) if x != "x" else x
            elif s[i + 1] in VOICE:
                s[i] = VOICED.get(x, x)
    return [x for i, x in enumerate(s) if i + 1 == len(s) or x != s[i + 1] or x not in ("dʑ", "tɕ")]


def stressed(w, sounds):
    v = [i for i, s in enumerate(sounds) if s in VOWEL]
    if not v:
        return -1
    back = 2
    if len(v) > 2 and _EARLY.search(w):
        back = 4 if re.search("(?:by)(?:śmy|ście)$", w) else 3
    return v[-min(back, len(v))]


def phrase(words):
    out, words = [], [w.lower() for w in words]
    first = ""                                      # of the word behind: jest wolny is said jezd wolny
    for w in reversed(words):
        s = _agree([PLAIN[w]], first) if w in ("w", "z") else word(w, first)
        at = -1 if w in LIGHT else stressed(w, s)
        out.append([(x, int(i == at)) for i, x in enumerate(s)])
        first = s[0] if s else first
    return [w for w in reversed(out) if w]
