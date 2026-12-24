"""Castilian Spanish: letters to the sounds the voice knows, by rule, with the stress.

    phrase(["la", "casa", "verde"]) -> [[("l", 0), ("a", 0)], [("k", 0), ("a", 1), ...], ...]

Spanish is written nearly as it is spoken, so no dictionary is needed. The words of a phrase are read together, because b, d
and g are soft inside a phrase and hard at its start and after n, and because n takes the place of the consonant after it.
"""
import re

VOWELS = "aeiouáéíóúü"
STRONG, WEAK = "aeoáéó", "iuü"
PLAIN = str.maketrans("áéíóúü", "aeiouu")
# Words that lean on the next one: no stress, or only a light one (2).
LIGHT = {w: 0 for w in """i el la los las lo le les un de del al a ante en con por sin y e o u ni que se me te nos os mi mis tu tus su sus
 si tras quien""".split()} | {w: 2 for w in """para como cuando donde desde hasta entre sobre pero porque aunque sino mientras bajo cuanto
 cuantos hacia  nuestro nuestra nuestros nuestras vuestro vuestra vuestros vuestras""".split()}
for w in "un ni".split():
    LIGHT.pop(w)
# Common foreign words, written as a Spaniard would write what is said.
FOREIGN = {w: s for w, s in (p.split("=") for p in """wifi=wifi web=web whatsapp=guatsáp google=gúguel youtube=yutúb facebook=féisbuc
 windows=wíndous chrome=crom firefox=fáirfox microsoft=máicrosoft outlook=áutluc email=ímeil emails=ímeils mail=meil gmail=yímeil
 online=onláin offline=ofláin software=sófwer hardware=járwer download=dáunloud spotify=espótifai netflix=nétflis amazon=ámason
 skype=escáip zoom=sum streaming=estrímin link=linc links=lincs router=rúter bluetooth=blutúz smartphone=esmárfon iphone=áifon
 ipad=áipad apple=ápel android=ándroid laptop=láptop login=loguín password=páswor ok=oquéi show=chou marketing=márquetin
 eiffel=éifel berlín=berlín thomas=tomas excel=éxel word=word powerpoint=pawerpóin new=niu york=yorc john=yon""".split())}


def _syllables(w):
    """Where the vowels of each syllable are: [(start, end)]."""
    out, i = [], 0
    while i < len(w):
        if w[i] not in VOWELS or (w[i] == "u" and i and (w[i - 1] == "q" or w[i - 1] == "g" and w[i + 1:i + 2] and w[i + 1] in "eiéí")):
            i += 1
            continue
        j = i + 1
        while j < len(w):
            a, b = w[j - 1], w[j]
            if b == "h" and j + 1 < len(w) and w[j + 1] in VOWELS:
                break
            if b not in VOWELS and not (b == "y" and (j + 1 == len(w))):
                break
            if a in STRONG and b in STRONG or b in "íú" and a in STRONG or a in "íú" and b in STRONG or a == b:
                break
            if j - 1 == i and (a == "i" and re.search(r"(rr|[^aeiouáéíóú][lr])$", w[:i]) or a == "u" and re.search(r"[lr]$", w[:i]) or a == "ü"):
                break                       # ba-rri-o, bi-bli-o-te-ca, lu-e-go, ru-i-do
            j += 1
        out.append((i, j))
        i = j
    return out


def _stressed(w, syl):
    for n, (a, b) in enumerate(syl):
        if any(c in "áéíóú" for c in w[a:b]):
            return n
    if len(syl) == 1:
        return 0
    if w[-1] not in "aeiouns":
        return len(syl) - 1
    split = len(syl) > 2 and syl[-1][0] == syl[-2][1] and w[syl[-2][0]:syl[-2][1]] in ("i", "u")      # BA-rri-o, in-DUS-tri-a
    return len(syl) - 3 if split else len(syl) - 2


def word(w):
    """One word by itself: [(sound, stress)]."""
    w = FOREIGN.get(w, w)
    w = re.sub(r"(m[eé])x(ic)", r"\1j\2", w).replace("ph", "f").replace("sh", "s").replace("ck", "k")
    w = re.sub(r"([bcdfgkmpstvz])\1(?![ei])", r"\1", w)       # rock, pizza
    w = re.sub(r"(?<=[^aeiouáéíóú])y$", "i", w)
    if w.endswith("mente") and len(w) > 7:
        return word(w[:-5]) + [("m", 0), ("e", 1), ("n", 0), ("t", 0), ("e", 0)]
    w = re.sub(r"[^a-záéíóúüñ]", "", w.replace("ç", "z"))
    syl = _syllables(w)
    out = []
    if not syl:
        for c in w:
            out += word(LETTERS[c])
        return out
    main = _stressed(w, syl)
    level = {main: 1}
    for n in range(0, main - 1, 2):
        level[n] = 2
    peak = {}                                   # the letter in each syllable that carries it
    for n, (a, b) in enumerate(syl):
        part = w[a:b]
        k = next((i for i, c in enumerate(part) if c in "áéíóú"), None)
        if k is None:
            k = next((i for i, c in enumerate(part) if c in STRONG), None)
        if k is None:
            k = len(part) - 1 if part[-1] != "y" and len(part) > 1 else 0
        peak[a + k] = level.get(n, 0)
    i, n = 0, len(w)
    while i < n:
        c, d, e = w[i], w[i + 1:i + 2], w[i + 2:i + 3]
        two = c + d
        if i in peak:
            v, s = c.translate(PLAIN), peak[i]
            if d and d in "iuy" and i + 1 not in peak and not (d == "y" and i + 2 < n) and v + d in ("ai", "au", "ei", "eu", "oi", "ay", "ey", "oy"):
                out.append((v + ("ʊ" if d == "u" else "ɪ"), s))
                i += 2
                continue
            if v == "e" and s == 1 and c == "e" and OPEN.match(w[i + 1:]):
                v = "ɛ"
            out.append((v, s))
        elif c in VOWELS or c == "y" and i == n - 1:
            if c == "u" and i and w[i - 1] in "qg" and d and d in "eiéí":
                pass
            else:
                out.append(("w" if c in "uü" else "j", 0))
        elif two == "ch":
            out.append(("tʃ", 0))
            i += 1
        elif two == "ll":
            out.append(("ʎ", 0))
            i += 1
        elif two == "rr":
            out.append(("r", 0))
            i += 1
        elif c == "r":
            out.append(("r" if i == 0 or w[i - 1] in "nls" else "ɾ", 0))
        elif c == "h":
            pass
        elif two == "qu":
            out.append(("k", 0))
            i += 1
        elif c == "c":
            out.append(("θ" if d and d in "eiéí" else "k", 0))
        elif c == "g":
            out.append(("x" if d and d in "eiéí" else "ɡ", 0))
        elif c == "x":
            out += [("s", 0)] if i == 0 else [("k", 0), ("s", 0)]
        elif c == "y":
            out.append(("ʝ", 0))
        else:
            out.append(({"b": "b", "v": "b", "w": "w", "z": "θ", "j": "x", "ñ": "ɲ", "q": "k"}.get(c, c), 0))
        i += 1
    return out


OPEN = re.compile(r"n[^aeiouáéíóúfh]")
LETTERS = dict(zip("abcdefghijklmnñopqrstuvwxyz", """a be ce de e efe ge hache i jota ca ele eme ene eñe o pe cu erre ese te u uve
 uvedoble equis igriega zeta""".split()))
HARD = {"b": "β", "d": "ð", "ɡ": "ɣ"}
NASAL = {"m": "m", "n": "n", "ɲ": "n", "ŋ": "n"}


def phrase(words):
    out, before = [], None
    words = ["i" if w.lower() == "y" else w for w in words]
    for w in words:
        w = w.lower()
        sounds = [("r", 0) if w == "ser" and s == "ɾ" else (s if w not in LIGHT or s != "ɛ" else "e", LIGHT[w] if w in LIGHT and n == 1 else 0 if w in LIGHT else n) for s, n in word(w)]
        done = []
        for k, (s, n) in enumerate(sounds):
            after = sounds[k + 1][0] if k + 1 < len(sounds) else ""
            if s in HARD and before is not None and before not in ("m", "n", "ŋ") and not (s == "d" and before == "l" and k):
                if not (after == "" or s == "b" and after == "t" or s == "ɡ" and after in ("n", "d", "m") or s == "d" and after in ("m", "k", "w", "x")):
                    s = HARD[s]
            if s == "p" and after == "t" and k:
                s = "pː"
            if s == "ʝ" and before in (None, "n", "m", "ŋ"):
                s = "dʒ" if before else s
            if s in ("b", "p", "f") and before == "n":
                last = done if done else out[-1]
                last[-1] = ("m", last[-1][1])
            if s == "ɡ" and before == "n":
                last = done if done else out[-1]
                last[-1] = ("ŋ", last[-1][1])
            done.append((s, n))
            before = s
        if done:
            out.append(done)
    return out
