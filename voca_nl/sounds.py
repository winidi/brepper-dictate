"""Dutch: words to the sounds the voice knows.

    Speaker(lexicon).phrase(["goede", "dag"]) -> [[("ɣ", 0), ("u", 1), ("d", 0), ("ə", 0)], [("d", 0), ("ɑ", 1), ("x", 0)]]

A word of the lexicon is written "ɣ ˈu d ə": the stress mark stands at the vowel, ˌ is the second stress.
"""
import re

VOWEL = frozenset("ɑ aː ɛ eː ɪ i ɔ oː ɵ y u ə øː ɛɪ œy ʌʊ ɪː ɔː ɛː iː uː yː yʊ eʊ aɪ a ɒ o ɑ̃ aʊ ɔɪ eɪ oʊ æ ʌ ɜː ʊ".split())
HARD = dict(zip("b d ɣ v z ʒ ɡ".split(), "p t x f s ʃ k".split()))
LIGHT = frozenset("""de het een 't 'n en of in op te ten ter aan van voor met om bij tot uit naar als dan dat die er ik je jij we wij ze zij hij u me mij mijn zijn haar hun ons
 onze is was ben bent heb heeft had kan zal zou wil niet maar want dus door over per""".split())
SAID = {k: v.split() for k, v in (p.split("=") for p in """de=d ə;het=h ə t;een=ə n;'t=ə t;'n=ə n;s=s;'s=s;voor=v ˈɔː r;ik=ɪ k;je=j ə;ze=z ə;we=ʋ ə;me=m ə;te=t ə;er=ɛ r;euro=ˈøː r oː;e-mail=ˈi m eː l;email=ˈi m eː l;mail=m ˈeː l;wifi=ʋ ˈi f i;google=ɡ ˈu ɡ ə l;
youtube=j ˈu t j u b;facebook=f ˈeː s b u k;whatsapp=ʋ ˈɑ t s ɛ p;windows=ʋ ˈɪ n d oː s;microsoft=m ˈaɪ k r oː s ɔ f t;chrome=k r ˈoː m;firefox=f ˈaɪ r f ɔ k s;outlook=ˈʌʊ t l u k;netflix=n ˈɛ t f l ɪ k s;spotify=s p ˈɔ t i f aɪ;
bluetooth=b l ˈu t u θ;smartphone=s m ˈɑ r t f oː n;iphone=ˈaɪ f oː n;ipad=ˈaɪ p ɛ t;laptop=l ˈɛ p t ɔ p;download=d ˈʌʊ n l oː t;downloads=d ˈʌʊ n l oː t s;downloaden=d ˈʌʊ n l oː d ə n;online=ɔ n l ˈaɪ n;offline=ɔ f l ˈaɪ n;
website=ʋ ˈɛ p s aɪ t;web=ʋ ˈɛ p;browser=b r ˈʌʊ z ə r;screenshot=s k r ˈi n ʃ ɔ t;update=ˈɵ p d eː t;excel=ɛ k s ˈɛ l;word=ʋ ˈɵ r t;gigabyte=ɣ ˈi ɣ aː b aɪ t;megabyte=m ˈeː ɣ aː b aɪ t;terabyte=t ˈeː r aː b aɪ t;kilobyte=k ˈi l oː b aɪ t;
brepper=b r ˈɛ p ə r;thomas=t ˈoː m ɑ s;eiffeltoren=ˈɛɪ f ə l t ˌoː r ə n;utrecht=ˈy t r ɛ x t;berlijn=b ɛ r l ˈɛɪ n;app=ˈɛ p;apps=ˈɛ p s;team=t ˈi m;teams=t ˈi m s;oké=oː k ˈeː;ok=oː k ˈeː;hallo=h ɑ l ˈoː;alstublieft=ɑ l s t y b l ˈi f t;
login=l ɔ ɡ ˈɪ n;link=l ˈɪ ŋ k;links=l ˈɪ ŋ k s;typ=t ˈi p;twaalf=t ʋ ˈaː l f;januari=j ˌɑ n y ˈaː r i;één=ˈeː n;tweeën=t ʋ ˈeː ə n;drieën=d r ˈi ə n;en=ɛ n""".replace("\n", "").split(";"))}

_C = "[bcdfghjklmnpqrstvwxz]"
_OPEN = f"(?=(?:{_C}|ch|[bcdfgkptv][lr])[aeiouyéë])|(?=$)"      # the syllable ends behind the vowel
_RULES = [(re.compile(a), b.split()) for a, b in (
    ("aai", "aː j"), ("ooi", "oː j"), ("oei", "u j"), ("eeuw", "eʊ"), ("ieuw", "i w"), ("uw(?=[aeiou])", "y ʋ"), ("uw", "yʊ"), ("ouw|auw", "ʌʊ"), ("aa(?=r)|aa", "aː"), ("ee(?=r)", "ɪː"), ("ee|é", "eː"), ("oo(?=r)", "ɔː"), ("oo", "oː"), ("uu|uë", "y"),
    ("ieë|ië", "i ə"), ("ie", "i"), ("oe", "u"), ("eu", "øː"), ("ui", "œy"), ("ij|ei|ey", "ɛɪ"), ("ou|au", "ʌʊ"), ("ë", "ə"), ("ï", "i"), ("ö", "ɔ"), ("ü", "y"), ("è|ê", "ɛ"),
    (f"a(?:{_OPEN})", "aː"), ("a", "ɑ"), ("e(?=(?:r|n|l|m|rs|ls|ns|rd|nde?)?$)", "ə"), (f"e(?:{_OPEN})", "eː"), ("e", "ɛ"), (f"i(?:{_OPEN})", "i"), ("i", "ɪ"), (f"o(?:{_OPEN})", "oː"), ("o", "ɔ"), (f"u(?:{_OPEN})", "y"), ("u", "ɵ"), ("y(?=[aeou])", "j"), ("y", "i"),
    ("sch$", "s"), ("sch", "s x"), ("ch", "x"), ("ngs", "ŋ s"), ("ng", "ŋ"), ("n(?=k)", "ŋ"), ("nj", "ɲ"), ("sj|sh", "ʃ"), ("tj", "t j"), ("cc(?=[ei])", "k s"), ("c(?=[eiy])|ç", "s"), ("ck|cc|c", "k"), ("qu", "k ʋ"), ("q", "k"), ("x", "k s"), ("ph", "f"), ("th", "t"),
    ("bb|b", "b"), ("dd|dt$|d", "d"), ("ff|f", "f"), ("gg|g", "ɣ"), ("h", "h"), ("j", "j"), ("kk|k", "k"), ("ll|l", "l"), ("mm|m", "m"), ("nn|n", "n"), ("pp|p", "p"), ("rr|r", "r"), ("ss|s", "s"), ("tt|t", "t"), ("v", "v"), ("w", "ʋ"), ("zz|z", "z"))]
_ENDS = [("heid", "h ˌɛɪ t"), ("heden", "h ˌeː d ə n"), ("lijke", "l ə k ə"), ("lijk", "l ə k"), ("ingen", "ɪ ŋ ə n"), ("ing", "ɪ ŋ"), ("ige", "ə ɣ ə"), ("ig", "ə x"), ("atie", "ˈaː t s i"), ("tie", "s i"), ("isch", "i s"), ("ische", "i s ə"), ("teit", "t ˈɛɪ t")]


_NUMBER = "één|een|twee|drie|vier|vijf|zes|zeven|acht|negen|tien|elf|twaalf|dertien|veertien|vijftien|zestien|zeventien|achttien|negentien|twintig|dertig|veertig|vijftig|zestig|zeventig|tachtig|negentig|honderd|duizend"
_NUMBERS = re.compile(f"(?:(?:{_NUMBER})(?:en|ën)?)*(?:{_NUMBER})(?:ste|de)?")
_FIRST = re.compile("(op|aan|uit|af|in|mee|door|voor|over|toe|weg|terug|samen|tegen|na|bij|om)((?:ge|te|be|ver).{3,})")


def by_rule(w):
    """An unknown word without help."""
    head, tail = [], []
    m = re.match(r"(ge|be|ver|ont|her)(?=[^aeiou]*[aeiou].)", w)
    if m and len(w) > 5:
        head, w = {"ge": ["ɣ", "ə"], "be": ["b", "ə"], "ver": ["v", "ə", "r"], "ont": ["ɔ", "n", "t"], "her": ["h", "ɛ", "r"]}[m[1]], w[len(m[1]):]
    for end, s in _ENDS:
        if w.endswith(end) and len(w) > len(end) + 1:
            w, tail = w[:-len(end)], s.split()
            break
    out, i = [], 0
    while i < len(w):
        got, sounds = next(((m, s) for rule, s in _RULES if (m := rule.match(w, i)) and m.end() > i), (None, []))
        out += sounds
        i = got.end() if got else i + 1
    out = _hard(out) if not tail or tail[0] in ("h", "l") else out
    if not any("ˈ" in s for s in tail):
        v = next((i for i, s in enumerate(out) if s in VOWEL and s != "ə"), next((i for i, s in enumerate(out) if s in VOWEL), None))
        if v is not None:
            out[v] = "ˈ" + out[v]
    return head + out + tail


def _hard(s):
    """At the end of a word b d g v z lose their voice."""
    s = list(s)
    for i in range(len(s) - 1, -1, -1):
        if s[i] not in HARD:
            if s[i] in VOWEL or s[i].strip("ˈˌ") in VOWEL or s[i] in "lrmnŋ":
                break
            continue
        s[i] = HARD[s[i]]
    return s


class Speaker:
    def __init__(self, lexicon):
        self.lexicon = lexicon

    def known(self, w):
        if w in SAID:
            return SAID[w]
        s = self.lexicon.get(w)
        return s.split() if s else None

    def word(self, w):
        s = self.known(w) or self.known(w.strip("'"))
        if s:
            return s
        if _NUMBERS.fullmatch(w):
            parts = re.findall(f"{_NUMBER.replace('zeven|', 'zeventien|zeventig|zeven|').replace('negen|', 'negentien|negentig|negen|').replace('acht|', 'achttien|acht|').replace('vier|vijf|zes|', 'vijftien|vijftig|zestien|zestig|vier|vijf|zes|')}|en|ën|ste|de", w)
            if "".join(parts) == w:
                s = [["ə", "n"] if q in ("en", "ën") else ["s", "t", "ə"] if q == "ste" else ["d", "ə"] if q == "de" else self.known("één" if q == "een" else q) or by_rule(q) for q in parts]
                last = max(i for i, q in enumerate(parts) if q not in ("en", "ën", "ste", "de"))
                out = [x if i == last else x.replace("ˈ", "ˌ") for i, q in enumerate(s) for x in q]
                return [x for i, x in enumerate(out) if out[i:i + 2] != ["n", "n"]]
        m = _FIRST.fullmatch(w)
        if m and self.known(m[1]):
            return self.known(m[1]) + [x.replace("ˈ", "ˌ") for x in self.word(m[2])]
        return self._bent(w) or self._joined(w) or by_rule(w)

    def _bent(self, w):
        """A known word with an ending."""
        for end, more in (("en", ["ə", "n"]), ("e", ["ə"]), ("s", ["s"]), ("'s", ["s"]), ("t", ["t"]), ("je", ["j", "ə"]), ("jes", ["j", "ə", "s"]), ("er", ["ə", "r"]), ("n", ["n"])):
            if not w.endswith(end) or len(w) < len(end) + 3:
                continue
            stem = w[:-len(end)]
            if end in ("en", "e", "er"):
                soft = stem[-1:] in ("b", "d", "g", "v", "z")
                tries = [stem] + ([stem[:-1]] if stem[-1:] == stem[-2:-1] else [])
                if re.search(r"[^aeiou][aeou][^aeiouwxy]$", stem):
                    tries.insert(0, stem[:-1] + stem[-2] + stem[-1])        # lopen: loop
                tries += [t[:-1] + {"v": "f", "z": "s"}[t[-1]] for t in tries if t[-1:] in ("v", "z")]
                for t in tries:
                    s = self.known(t)
                    if s and not (t == stem and re.search(r"[^aeiou][aeou][^aeiouwxy]$", stem) and s[-1] not in ("r", "l", "n", "m")):
                        s = s[:-1] + [{"p": "b", "t": "d", "x": "ɣ", "f": "v", "s": "z"}.get(s[-1], s[-1])] if soft else s
                        return s + more
            elif end == "n":
                s = self.known(stem) if stem.endswith("e") else None
                if s:
                    return s + more
            else:
                s = self.known(stem)
                if s and not (end == "t" and s[-1] in ("t", "d")):
                    return s + more
        return None

    def _joined(self, w):
        """A compound: the first part long, the rest known. The first part carries the stress."""
        for k in range(len(w) - 3, 2, -1):
            first, rest = w[:k], w[k:]
            a = self.known(first)
            for glue in (("", "s", "en", "e") if a else ()):
                if not rest.startswith(glue) or len(rest) - len(glue) < 2:
                    continue
                b = self.known(rest[len(glue):]) or self._bent(rest[len(glue):]) or (self._joined(rest[len(glue):]) if len(rest) > 5 else None)
                if b:
                    return a + {"": [], "s": ["s"], "en": ["ə", "n"], "e": ["ə"]}[glue] + [s.replace("ˈ", "ˌ") for s in b]
        return None

    def phrase(self, words):
        out = []
        for w in words:
            w = w.lower().replace("’", "'")
            parts = [w] if self.known(w) else [p for p in w.split("-") if p]
            s = [x for p in parts for x in self.word(p)]
            marks = [(x.lstrip("ˈˌ"), 1 if x[0] == "ˈ" else 2 if x[0] == "ˌ" else 0) for x in s]
            if w in LIGHT:
                marks = [(x, 0) for x, _ in marks]
            elif marks and not any(n == 1 for _, n in marks):
                v = next((i for i, (x, _) in enumerate(marks) if x in VOWEL and x != "ə"), None)
                marks = [(x, 1 if i == v else n) for i, (x, n) in enumerate(marks)]
            if marks and out and len(out[-1]) > 1 and out[-1][-1][0] == "t" and marks[0][0] in ("t", "d"):
                out[-1].pop()                       # met de: me te
                marks[0] = ("t", 0)
            if marks:
                out.append(marks)
        return out
