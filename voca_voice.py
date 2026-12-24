"""Voca: small voices for many languages on the processor, one pack of 12 to
25 MB per language (Hindi: 46 MB, Polish: 32 MB per voice), without torch, without a network, without eSpeak.

    from voca_voice import Voca
    voice = Voca("…/voca")                  # the folder with one folder per language; loads nothing yet
    samples, rate = voice.samples("The file is in Downloads.", "voca:en:F2", "en")

The same interface as Kartoffel in kartoffel_voice.py and the engines in
speech_out.py: voices(), speaks(lang), samples(text, voice, lang) ->
(int16, 24000 or what voice.json says under "rate"). A pack is a folder: voice.json (names, sounds, who made it,
licence), sound.onnx, and what the language needs to turn letters into sounds.

The packs are offshoots of tiny-voca by n4ze3m, https://github.com/n4ze3m/tiny-voca,
Apache 2.0, but Polish has voices of the Piper project and Hindi those of Indic Tiny TTS; who trained which one is in its
voice.json. The text is never logged.
"""
import json
import os
import re
import threading
import unicodedata
from bisect import bisect_right
from pathlib import Path

import numpy as np

from kartoffel_voice import GAP_S, Lexicon, _level
from voca_text import clean

RATE = 24000
MOST_TOKENS = 480               # of one breath; the models take 512


def folder_of_packs() -> Path:
    return Path(__file__).resolve().parent / "voca"


def packs(folder=None) -> dict:
    """What is installed: language -> voice.json."""
    out = {}
    for f in sorted(Path(folder or folder_of_packs()).glob("*/voice.json")):
        info = json.loads(f.read_text(encoding="utf-8"))
        if all((f.parent / name).is_file() for name in info["files"]):
            out[f.parent.name] = info
    return out


# ================================================================ letters to sounds, one reader per language
# A reader is made from the folder of its pack and gives for a text, sentence by sentence, (sounds, stress): two lists of
# the same length, the sounds as the model's names for them. The rules of each language are in a package of their own next
# to this file (dizione_en, voca_es, voca_fr ...), who wrote them is in its __init__.py; what is large lies in the pack.
class _Reader:
    """What they have in common: pieces(sentence) gives [(True, mark) or (False, [word, ...])], a word is [(sound, stress), ...]."""

    def __init__(self, folder):
        pass

    dot = ""                        # how the point in example.com is said, where the reading code does not know it

    def __call__(self, text):
        for sentence in _sentences(clean(text or "", self.dot)):
            for part in _breaths(self.pieces(sentence)):
                if any(not mark and any(words) for mark, words in part):
                    yield self.tokens(part)

    def tokens(self, pieces):
        """As tiny-voca wants it: the edges, one sound after the other, <sp> between two words, no mark twice."""
        sounds, stress = ["<bos>"], [0]
        for mark, words in pieces:
            for word in [[(words, 0)]] if mark else words:
                if mark and sounds[-1] == words or not word:
                    continue
                if not mark and sounds[-1] not in ("<bos>", "<sp>") and self._sound:
                    sounds.append("<sp>")
                    stress.append(0)
                sounds += [s for s, _ in word]
                stress += [n for _, n in word]
                self._sound = not mark
        self._sound = False
        return sounds + ["<eos>"], stress + [0]

    _sound = False


class English(_Reader):
    def __init__(self, folder):
        from dizione_en import engine, normalize, tables
        from dizione_en.align import Aligner
        from dizione_en.g2p import Model
        from dizione_en.homographs import Homographs
        p = engine.Phonemizer.__new__(engine.Phonemizer)    # its own way to load reads a folder named in the environment
        p.directory, p.lexicon = folder, Lexicon(folder / "lexicon.npz")
        p.aligner = Aligner(json.loads((folder / "align.json").read_text(encoding="utf-8")))
        p.model, p.homographs = Model(folder), Homographs(folder / "homographs.json")
        p.functions, p.phrases = tables.function_words(), tables.phrases()
        p.phrase_length = max((len(k) for k in p.phrases), default=1)
        p.exceptions, p.names = tables.pronunciations("exceptions.txt"), tables.names("exceptions.txt")
        p.name_starts, p.name_length = {k[0] for k in p.names}, max((len(k) for k in p.names), default=1)
        p.user_names, p.overrides, p._cache = set(), {}, {}
        p.normalizer = normalize.Normalizer(p.is_word)
        self.pieces = p.pieces


class _ByRule(_Reader):
    """A language of its own package: Numbers writes a text in words, phrase() turns the words between two marks into sounds."""

    def __init__(self, numbers, phrase, letters=r"[^\W\d_]+(?:['-][^\W\d_]+)*"):
        self._say, self._phrase, self._token = numbers, phrase, re.compile(letters + r"|[^\w\s]")

    def pieces(self, sentence):
        out, words = [], []
        for t in self._token.findall(self._say(sentence)) + [""]:
            if t and t.strip("'")[:1].isalpha():
                words.append(t)
                continue
            if words:
                out.append((False, self._phrase(words)))
                words = []
            if t:
                out.append((True, {"-": "—", "–": "—", "[": "(", "]": ")"}.get(t, t)))
        return out


class Arabic(_Reader):
    dot = "نقطة"

    def __init__(self, folder):
        import onnxruntime as ort
        from voca_ar.marks import Marks
        from voca_ar.numbers import spoken
        from voca_ar.sounds import pieces
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level, o.enable_cpu_mem_arena = 1, 1, 3, False
        net = ort.InferenceSession(str(folder / "marks.onnx"), o, providers=["CPUExecutionProvider"])
        marks = Marks(lambda letters, hints, length: net.run(["predictions"], {"char_inputs": letters, "diac_inputs": hints, "input_lengths": length})[0])

        def read(sentence):
            parts = re.split(r"([،,.؟?!:;؛…]+)", re.sub(r"[^\w\s،,.؟?!:;؛…ً-ْٰ]", " ", marks(spoken(sentence))))
            said = {"،": ",", "؟": "?", "؛": ";"}
            return pieces([(words.split(), said.get(mark[:1], mark[:1])) for words, mark in zip(parts[::2], parts[1::2] + [""])])
        self.pieces = read


class Spanish(_ByRule):
    def __init__(self, folder):
        from voca_es.numbers import Spanish as Numbers
        from voca_es.sounds import phrase
        super().__init__(Numbers(), phrase, r"[^\W\d_]+")


class French(_ByRule):
    def __init__(self, folder):
        from voca_fr.numbers import French as Numbers
        from voca_fr.sounds import Speaker
        super().__init__(Numbers(), Speaker(Lexicon(folder / "lexicon.npz")).phrase, r"[^\W\d_]+(?:['-][^\W\d_]+)*'?")


class Dutch(_ByRule):
    def __init__(self, folder):
        from voca_nl.numbers import Dutch as Numbers
        from voca_nl.sounds import Speaker
        super().__init__(Numbers(), Speaker(Lexicon(folder / "lexicon.npz")).phrase, r"'?[^\W\d_]+(?:['-][^\W\d_]+)*")


class Polish(_ByRule):
    def __init__(self, folder):
        from voca_pl.numbers import Polish as Numbers
        from voca_pl.sounds import phrase
        super().__init__(Numbers(), phrase)


class Hindi(_Reader):
    """The model reads letters, not sounds: a blank before, between and after them."""
    dot = "डॉट"

    def __init__(self, folder):
        import voca_hi
        voca_hi.FOLDER = str(folder)
        self._read = voca_hi.read

    def __call__(self, text):
        for sentence in _sentences(clean(text or "", self.dot)):
            letters = " ".join(self._read(sentence).split())
            while any(c.isalpha() for c in letters):
                end = len(letters) if len(letters) <= 250 else max(letters.rfind(",", 0, 250) + 1, 0) or letters.rfind(" ", 0, 250) + 1 or 250
                yield list(letters[:end].strip()), [0] * len(letters[:end].strip())
                letters = letters[end:].strip()


class Italian(_Reader):
    dot = "punto"

    def __init__(self, folder):
        from voca_it import g2p_it
        g2p_it.WIKIZIONARIO = json.loads((folder / "words.json").read_text(encoding="utf-8"))["voci"]
        self.pieces = g2p_it.pezzi


class Portuguese(_Reader):
    """Brazilian."""
    dot = "ponto"

    def __init__(self, folder):
        from voca_pt import engine

        class Words:
            words = Lexicon(folder / "lexicon.npz")

            def __contains__(self, word):
                return word in self.words

            def __getitem__(self, word):
                return [(s.lstrip("ˈ"), int(s[0] == "ˈ")) for s in self.words.get(word).split()]
        engine._LEXICON = Words()
        from voca_pt.extra import units
        self.pieces = lambda sentence: engine.pieces(units(sentence))


class Japanese(_Reader):
    dot = "ドット"

    def __init__(self, folder):
        from voca_ja import words
        reader = words.Reader(Lexicon(folder / "lexicon.npz"), folder / "links.npz")
        self.pieces = lambda sentence: words.pieces(reader, sentence)


class Chinese(_Reader):
    dot = "点"

    def __init__(self, folder):
        from voca_zh.words import Reader
        self.pieces = Reader(Lexicon(folder / "lexicon.npz")).pieces

    def tokens(self, pieces):
        """Written without blanks, learned without them."""
        sounds, stress = super().tokens(pieces)
        sounds = [s for s in sounds if s != "<sp>"]
        return sounds, stress[:len(sounds)]


class Turkish(_Reader):
    dot = "nokta"

    def __init__(self, folder):
        from voca_tr.engine import Phonemizer
        self.pieces = Phonemizer().pieces


class Russian(_Reader):
    dot = "точка"

    def __init__(self, folder):
        import onnxruntime as ort
        from voca_ru import stress
        from voca_ru.tokenize import pieces, tokenize
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level, o.enable_cpu_mem_arena = 1, 1, 3, False
        accent, sense = (ort.InferenceSession(str(folder / f), o, providers=["CPUExecutionProvider"]) for f in ("accent.onnx", "omograph.onnx"))

        def where(word):
            """The stress of a word that is not in the list."""
            if len(word) > stress._ACCENT_MAX or not any(c in stress.VOWELS for c in word):
                return None
            x = np.array([stress.accent_input_ids(word)], np.int64)
            return stress.stress_from_logits(word, accent.run(["logits"], {"input_ids": x, "attention_mask": np.ones_like(x), "token_type_ids": np.zeros_like(x)})[0][0])

        def which(rows):
            """Of two words that are written alike, the one that fits into the sentence."""
            rows = [np.array([r], np.int64) for r in rows]
            return [sense.run(["logits"], {"input_ids": x, "attention_mask": np.ones_like(x)})[0][0].tolist() for x in rows]

        class Words(Lexicon):
            def get(self, word, default=()):
                i = bisect_right(self._first, word) - 1
                packed = self._block(i).get(word) if i >= 0 else None
                return default if packed is None else tuple(self._read(word, r) for r in packed.split(" "))

            @staticmethod
            def _read(word, places):
                marks = {ord(c) for c in places if c != "-"}
                return "".join(("+" if 65 + i in marks else "") + ("ё" if 0x100 + i in marks else c) for i, c in enumerate(word))

        class Stress(stress.FullStress):
            lexicon = Words(folder / "stress.npz")
        how = Stress(predict=where, score=which)
        self.pieces = lambda sentence: pieces(sentence, stress=how)
        self._tokens = tokenize

    def tokens(self, pieces):
        t = self._tokens(pieces)
        return t.symbols, t.stress


READERS = {"ar": Arabic, "en": English, "es": Spanish, "fr": French, "hi": Hindi, "it": Italian, "ja": Japanese, "nl": Dutch, "pl": Polish, "pt": Portuguese, "ru": Russian, "tr": Turkish, "zh": Chinese}


def _sentences(text):
    text = " ".join((text or "").split())
    text = text if not text or text[-1] in ".!?…؟।。！？" else text.rstrip(",;:-–— ") + "."
    return [s for s in re.split(r"(?<=[.!?…؟।])(?<!\b\w\.)(?<!\b[A-Z][a-z]\.)\s+(?=\S)|(?<=[。！？])(?=[^\s。！？”’」』）])", text) if s]


def _breaths(pieces):
    """The pieces of a sentence in portions that the model can take."""
    part, size = [], 0
    for mark, words in pieces:
        for some in [words] if mark else [words[i:i + 40] for i in range(0, len(words), 40)]:
            long = 1 if mark else sum(len(w) + 1 for w in some)
            if part and size + long > MOST_TOKENS:
                yield part
                part, size = [], 0
            part.append((mark, some if mark else [w[:MOST_TOKENS] for w in some]))
            size += long
    yield part


# ================================================================ sounds to speech
class _TinyVoca:
    def __init__(self, info, open_file):
        self.info, self._net, self._ids = info, open_file("sound.onnx"), {s: i for i, s in enumerate(info["symbols"])}

    def __call__(self, sounds, stress, voice, speed):
        sounds, stress = zip(*((self._ids[s], n) for s, n in zip(sounds, stress) if s in self._ids))
        feed = {"tokens": np.array([sounds], np.int64), "stress": np.array([stress], np.int64), "voice": np.array([voice["number"]], np.int64),
                "speed": np.array([speed * self.info.get("speed", 1)], np.float32), "pitch_shift": np.zeros(1, np.float32), "pitch_range": np.ones(1, np.float32)}
        return self._net.run(["audio"], feed)[0]


class _Piper:
    """A voice of the Piper project (VITS, https://github.com/OHF-Voice/piper1-gpl trained it; none of its code is used here). Every
    voice is a file of its own; the sounds go in letter by letter, the stress as a mark in front of the vowel."""

    def __init__(self, info, open_file):
        self.info, self._open, self._nets, self._ids = info, open_file, {}, info["symbols"]

    def __call__(self, sounds, stress, voice, speed):
        text = "".join({"<bos>": "", "<eos>": "", "<sp>": " "}.get(s, ("", "ˈ", "ˌ")[n] + unicodedata.normalize("NFD", s) + (" " if s in ",.;:!?" else "")) for s, n in zip(sounds, stress)).strip()
        ids = [self._ids["^"], 0]
        for c in text:
            if c in self._ids:
                ids += [self._ids[c], 0]
        file = voice.get("file", "sound.onnx")
        if file not in self._nets:
            self._nets = {file: self._open(file)}           # one voice at a time stays in memory
        feed = {"input": np.array([ids + [self._ids["$"]]], np.int64), "input_lengths": np.array([len(ids) + 1], np.int64),
                "scales": np.array([self.info["noise"][0], voice.get("slow", 1) / speed, self.info["noise"][1]], np.float32)}
        if "number" in voice:
            feed["sid"] = np.array([voice["number"]], np.int64)
        return self._nets[file].run(["output"], feed)[0]


class _Matcha:
    """Indic Tiny TTS (Matcha-TTS and Vocos, both MIT, https://huggingface.co/sulabhkatiyar/indic-tiny-tts-hindi): one model says how
    long every letter lasts and roughly how it sounds, the second one draws the spectrum from noise in a few steps, the third
    one makes the sound from it. Written for Brepper after its runtime for ONNX."""

    def __init__(self, info, open_file):
        self.info, self._ids = info, {s: i for i, s in enumerate(info["symbols"])}
        self._text, self._flow, self._sound = (open_file(f) for f in ("text.onnx", "flow.onnx", "sound.onnx"))

    def __call__(self, letters, _, voice, speed):
        info, ids = self.info, [self._ids[c] for c in letters if c in self._ids]
        tokens = np.zeros((1, 2 * len(ids) + 1), np.int64)
        tokens[0, 1::2] = ids
        one = lambda n: np.array([n], np.int64)
        mean, long, how = self._text.run(["mu_x", "logw", "cond"], {"tokens": tokens, "token_lengths": one(tokens.shape[1]), "language": one(info["language"]),
                                                                    "speaker": one(voice["number"]), "style": one(0)})
        ends = np.cumsum(np.ceil(np.exp(long[0, 0])) / speed)
        frames = max(int(ends[-1]), 2)
        at = np.arange(frames + frames % 2)
        there = (at < frames).astype(np.float32)
        mean = mean[:, :, np.minimum(np.searchsorted(ends, at, side="right"), len(ends) - 1)] * there
        x = np.random.default_rng(0).standard_normal(mean.shape, np.float32) * np.float32(info["noise"])
        for step in range(info["steps"]):
            x += self._flow.run(["v"], {"x": x, "mask": there.reshape(1, 1, -1), "mu": mean, "t": np.array([step / info["steps"]], np.float32), "cond": how})[0] / info["steps"]
        real, imaginary = self._sound.run(["real", "imag"], {"mel": x[:, :, :frames] * np.float32(info["spread"]) + np.float32(info["mean"])})
        return self._wave(real[0] + 1j * imaginary[0])

    @staticmethod
    def _wave(spectrum, size=1024, hop=256):
        """Back from the spectrum to the wave: every piece under a window, added up where they overlap."""
        window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(size) / size)
        parts = np.fft.irfft(spectrum, size, axis=0).T * window
        n, r = len(parts), size // hop
        wave, weight = np.zeros((n + r - 1, hop)), np.zeros((n + r - 1, hop))
        for k in range(r):
            wave[k:k + n] += parts[:, k * hop:(k + 1) * hop]
            weight[k:k + n] += window[k * hop:(k + 1) * hop] ** 2
        edge = size // 2
        return (wave.reshape(-1)[edge:-edge] / weight.reshape(-1)[edge:-edge]).astype(np.float32)


class _Models:
    """The model of a voice. What voice.json says of the pack holds for all its voices, unless the voice says something else itself:
    in the Dutch pack the man is an offshoot of tiny-voca and the woman a voice of Piper."""

    def __init__(self, info, open_file):
        self._info, self._open, self._ready = info, open_file, {}

    def of(self, voice):
        info = {**self._info, **voice}
        kind = info.get("model", "")
        if kind not in self._ready:
            self._ready = {kind: {"matcha": _Matcha, "piper": _Piper, "": _TinyVoca}[kind](info, self._open)}      # one at a time stays in memory
        return self._ready[kind]


# ================================================================ the voice
class Voca:
    def __init__(self, folder=None, threads=4, speed=1.0):
        """Loads a language at its first sentence, or with warm(lang)."""
        self._folder, self._threads, self.speed = Path(folder or folder_of_packs()), threads, speed
        self._lock, self._ready = threading.Lock(), {}

    def voices(self) -> list:
        return [(f"voca:{lang}:{v['id']}", v["name"], lang) for lang, info in packs(self._folder).items() for v in info["voices"]]

    def speaks(self, lang) -> bool:
        return lang in READERS and lang in packs(self._folder)

    def warm(self, lang):
        """Load now, so that the first sentence is as quick as the others. Any thread."""
        self.samples("1.", "", lang)

    def _load(self, lang):
        # Microsoft counts how onnxruntime is used, on by default: some builds send it over the network. The first switch works
        # only before the package is loaded for the first time.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        import onnxruntime as ort
        ort.disable_telemetry_events()
        folder = self._folder / lang
        info = json.loads((folder / "voice.json").read_text(encoding="utf-8"))
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = self._threads, 1, 3
        o.enable_cpu_mem_arena = False
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")  # no processor time between two sentences
        open_file = lambda name: ort.InferenceSession(str(folder / name), o, providers=["CPUExecutionProvider"])
        return READERS[lang](folder), info, _Models(info, open_file)

    def samples(self, text, voice="", lang=""):
        """(int16 samples, rate) of a sentence; of several, with a short pause between them. A voice of another language is
        replaced by the first one of this language."""
        of, name = (voice.split(":") + ["", "", ""])[1:3]
        lang = lang or of
        with self._lock:
            if lang not in self._ready:
                self._ready = {lang: self._load(lang)}      # one language at a time stays in memory
            read, info, models = self._ready[lang]
            v = next((v for v in info["voices"] if v["id"] == name and of == lang), info["voices"][0])
            net = models.of(v)
            rate = net.info.get("rate", RATE)
            out = []
            for sounds, stress in read(text):
                if out:
                    out.append(np.zeros(int(GAP_S * rate), np.float32))
                out.append(_level(net(sounds, stress, v, self.speed).reshape(-1)))
        x = np.concatenate(out) if out else np.zeros(int(0.05 * rate), np.float32)
        return (x * 32767).astype(np.int16), rate
