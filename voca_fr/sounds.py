"""French: words to the sounds the voice knows, with the stress on the last vowel, and liaison between the words.

    Speaker(lexicon).phrase(["les", "enfants"]) -> [[("l", 0), ("e", 0), ("z", 0)], [("ɑ̃", 0), ("f", 0), ("ɑ̃", 1)]]
"""
import re

VOWEL = frozenset("i e ɛ a ɔ o u y ø œ ə ɑ̃ ɔ̃ ɛ̃ œ̃".split())
# Words without stress of their own.
LIGHT = frozenset("""le la les l un une des du de d au aux à a et ou où en y ne n pas je j tu il elle on nous vous ils elles me m te t se s ce c cet cette ces
 mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs lui que qu qui dont si mais car ni par pour sur sous dans sans avec chez vers près est es ai as
 sont suis ont été être plus très comme quand""".split())
# After these a mute last consonant is heard before a vowel (liaison).
LINK = {w: s for s, words in {"z": """les des ces mes tes ses nos vos aux nous vous ils elles deux trois six dix quelques plusieurs certains certaines dans sans sous chez très plus
 moins quels quelles autres petits petites grands grandes bons bonnes beaux belles nouveaux nouvelles premiers derniers dernières vieux gros différents vingts cents leurs
 ces""", "n": "un aucun mon ton son on en bien rien", "t": "est sont petit grand tout quand cent vingt second était doit peut", "ʁ": "premier dernier", "p": "trop beaucoup"}.items() for w in words.split()}
# These keep the words apart: no liaison before them.
APART = re.compile("(?:haut|hasard|héros|hont|huit|onz|hall|hambour|hambur|haricot|hach|hain|haïr|halt|handicap|hareng|harcel|hauss|hibou|hockey|homard|hongr|hors|houss|hurl|hublot|holland|hacker|hub|"
                   "heurt|hiérarch|hériss|harp|hangar|hanche|héron|hop$|hamac|hamster|hardi|hât|hip|hit|hobby|hold|hot|hutte|oui$|ouistiti|un$|web|w)")
# What the dictionary has not, or not as it is said today.
SAID = {k: v.split() for k, v in (p.split("=") for p in """plus=p l y;tous=t u;est=ɛ;fils=f i s;six=s i s;dix=d i s;huit=y i t;cinq=s ɛ̃ k;vingt=v ɛ̃;vingts=v ɛ̃;monsieur=m ə s j ø;messieurs=m e s j ø;euro=ø ʁ o;euros=ø ʁ o;
email=i m ɛ l;mail=m ɛ l;web=w ɛ b;wifi=w i f i;google=ɡ u ɡ œ l;youtube=j u t y b;facebook=f ɛ s b u k;whatsapp=w a t s a p;windows=w i n d o z;microsoft=m i k ʁ o s ɔ f t;chrome=k ʁ o m;firefox=f a j œ ʁ f ɔ k s;
outlook=a w t l u k;gmail=ʒ e m ɛ l;netflix=n ɛ t f l i k s;spotify=s p ɔ t i f a j;amazon=a m a z ɔ n;bluetooth=b l u t u s;smartphone=s m a ʁ t f ɔ n;iphone=a j f ɔ n;ipad=a j p a d;android=ɑ̃ d ʁ ɔ i d;apple=a p œ l;
gigaoctet=ʒ i ɡ a ɔ k t ɛ;mégaoctet=m e ɡ a ɔ k t ɛ;eiffel=ɛ f ɛ l;berlin=b ɛ ʁ l ɛ̃;thomas=t ɔ m a;excel=ɛ k s ɛ l;word=w œ ʁ d;login=l ɔ ɡ i n;streaming=s t ʁ i m i ŋ;ok=o k e;online=ɔ n l a j n;brepper=b ʁ ɛ p œ ʁ;
août=u t;os=ɔ s;second=s ə ɡ ɔ̃;seconde=s ə ɡ ɔ̃ d;femme=f a m;c=s;d=d;j=ʒ;l=l;m=m;n=n;s=s;t=t;qu=k;jusqu=ʒ y s k;lorsqu=l ɔ ʁ s k;puisqu=p y i s k;quelqu=k ɛ l k;quoiqu=k w a k;presqu=p ʁ ɛ s k;y=i;à=a;ce=s ə;cet=s ɛ t;ai=e;votre=v o t ʁ;notre=n o t ʁ;premier=p ʁ ə m j e;première=p ʁ ə m j ɛ ʁ;premiers=p ʁ ə m j e;premières=p ʁ ə m j ɛ ʁ;œufs=ø;bœufs=b ø;comment=k ɔ m ɑ̃;commande=k ɔ m ɑ̃ d;
message=m ɛ s a ʒ;jeune=ʒ œ n;dossier=d ɔ s j e;haha=a a""".replace("\n", "").split(";"))}

_N = "(?![aeiouyéèêâàônmh])"
_RULES = [(re.compile(a), b.split()) for a, b in (
    ("eaux?|aux?|ô", "o"), ("œu|eu(?=[rflv])", "œ"), ("eu", "ø"), ("oy(?=[aeiouéèê])", "w a j"), ("oi|oî", "w a"), ("ou(?=[aeiéè])", "w"), ("ou|où|oû", "u"),
    ("(?:ain|ein|yn|in)" + _N + "|(?:aim|ym|im)(?=[pb])", "ɛ̃"), ("ien" + _N, "j ɛ̃"), ("(?:an|en)" + _N + "|(?:am|em)(?=[pb])", "ɑ̃"), ("on" + _N + "|om(?=[pb])", "ɔ̃"), ("un" + _N + "|um(?=[pb])", "œ̃"),
    ("aill|ail$", "a j"), ("eill|eil$", "ɛ j"), ("euill|ueill", "œ j"), ("ill", "i j"), ("ai|aî|ei|ey|ay|è|ê|ë", "ɛ"), ("(?:er|ez)$|é", "e"), ("ex(?=[aeiouéh])", "ɛ ɡ z"),
    ("e(?=ll|tt|ss|nn|rr|x|[bcdfglmnprstvz][bcdfgkmnpqstvz]|[bcdfglmnprstvzk]$)", "ɛ"), ("e$", ""), ("e", "ə"), ("[âàaä]", "a"), ("i(?=[aeouéè])", "j"), ("[iîï]", "i"), ("y(?=[aeouéè])", "j"), ("y", "i"),
    ("o(?=[^aeiouy]{2}|[^aeiouysz]$)", "ɔ"), ("o$", "o"), ("[oö]", "ɔ"), ("qu|q|ck|cc(?![ei])", "k"), ("gu(?=[eiéèê])", "ɡ"), ("[uûü]", "y"), ("sch|sh|ch", "ʃ"), ("ph|ff|f", "f"), ("gn", "ɲ"),
    ("ge(?=[aou])|g(?=[eiéèêy])", "ʒ"), ("gg|g", "ɡ"), ("sc(?=[eiéèêy])|c(?=[eiéèêy])|ç|ss", "s"), ("c|k", "k"), ("ti(?=on|el)", "s j"), ("th|tt|t", "t"), ("(?<=[aeiouyéèê])s(?=[aeiouyéèê])", "z"), ("s", "s"), ("x", "k s"),
    ("j", "ʒ"), ("ll|l", "l"), ("nn|n", "n"), ("mm|m", "m"), ("rr|r", "ʁ"), ("pp|p", "p"), ("bb|b", "b"), ("dd|d", "d"), ("w", "w"), ("v", "v"), ("zz|z", "z"))]


def by_rule(w):
    """An unknown word (mostly a name), letter by letter."""
    w = re.sub(r"(?<=[^aeiouyéèêàâ])es?$|(?<=[éiu])es?$", "", w) or w
    w = re.sub(r"(?<=[aeiouyéèêëàâîïôûùnr])[tdpsxz]+$", "", w) if len(w) > 3 else w
    out, i = [], 0
    while i < len(w):
        m, sounds = next(((m, s) for rule, s in _RULES if (m := rule.match(w, i)) and m.end() > i), (None, []))
        out += sounds
        i = m.end() if m else i + 1
    return out


def _short(s):
    """The mute e inside a word is not said when only one consonant stands before it: maint(e)nant, but appartement."""
    return [x for i, x in enumerate(s) if not (x == "ə" and 1 < i < len(s) - 1 and s[i - 1] not in VOWEL and s[i - 2] in VOWEL and s[i + 1] not in ("j", "w"))]


class Speaker:
    def __init__(self, lexicon):
        self.lexicon = lexicon                      # a dictionary: word -> "l a p ɛ̃"

    def word(self, w):
        """The sounds of one word by itself."""
        for x in (w, w.replace("œ", "oe"), w[:-1] if w[-1:] in ("s", "x") else w):
            if x in SAID:
                return SAID[x]
            found = self.lexicon.get(x)
            if found:
                return _short(found.split())
        return by_rule(w)

    def phrase(self, words):
        flat = []                                   # (letters, how it hangs on the one before: "'" or "-" or "")
        for w in words:
            w = w.lower().replace("’", "'")
            if w not in SAID and re.search("['-]", w) and self.lexicon.get(w) is None:
                parts = re.split(r"(['-])", w)
                flat += [(p, parts[i - 1] if i else "") for i, p in enumerate(parts) if i % 2 == 0 and p]
            else:
                flat.append((w, ""))
        out = []
        for k, (w, join) in enumerate(flat):
            follows, how = flat[k + 1] if k + 1 < len(flat) else ("", "")
            sounds = self.link(w, list(self.word(w)), follows, join, how)
            stress = [0] * len(sounds)
            v = [i for i, s in enumerate(sounds) if s in VOWEL]
            if v and w not in LIGHT and how != "'":
                stress[v[-2] if sounds[v[-1]] == "ə" and len(v) > 1 else v[-1]] = 1
            if join and out:
                out[-1] += zip(sounds, stress)      # l'eau, avez-vous: one word
            else:
                out.append(list(zip(sounds, stress)))
        return [w for w in out if w]

    def opens(self, w):
        """Does the word begin with a vowel that takes a liaison?"""
        return bool(re.match("[aeiouyhàâéèêëîïôûùœæ]", w)) and not APART.match(w) and self.word(w)[:1] != [] and (self.word(w)[0] in VOWEL or w[0] != "y" and self.word(w)[0] in ("w", "j"))

    def link(self, w, sounds, follows, join, how):
        if not follows:
            return sounds
        opens = self.opens(follows)
        if w in ("six", "dix"):                     # six, dix-sept: s; six euros, dix-huit: z; six jours: nothing
            return sounds[:-1] + ["z"] if opens or follows in ("neuf", "huit") else sounds if how == "-" else sounds[:-1]
        if re.search(r"\bhuit$", w) and not opens:
            return sounds[:-1]
        if w == "neuf" and follows in ("heure", "heures", "ans"):
            return sounds[:-1] + ["v"]
        if w == "vingt" and join != "-" and how == "-":
            return sounds + ["t"]                   # vingt-deux, but quatre-vingt-deux
        if opens and w in LINK and not (join == "-" and w in ("vous", "nous", "ils", "elles", "on", "vingt")):
            return sounds[:-1] + ["ɛ", "ʁ"] if LINK[w] == "ʁ" else sounds if sounds[-1] == LINK[w] else sounds + [LINK[w]]
        return sounds
