"""Brepper answers aloud: short, one sentence after the other, and quiet the
moment the person says so. Off until they switch it on.

    speaker = Speaker(cfg, on_quiet=session.spoke)
    speaker.say(answer)         # shortened: the first two sentences, no links, no tables
    speaker.stop()              # at once, from any thread

Four kinds of voices, all on this computer:
- Windows' own ("OneCore": Stefan, Katja, Hedda …), through the winrt-*
  packages. A sentence is ready in 14 to 22 ms. Only the languages Windows has
  a voice for: a German Windows has no English one.
- Supertonic 3 through the sherpa-onnx Brepper brings along, German and
  English, a download of 129 MB the person asks for; a sentence takes about
  0.3 s. Its licence (OpenRAIL-M) comes with conditions that have to be passed
  on: voice/LICENSE-supertonic-3.txt lies in the model's folder too.
- Kartoffel (kartoffel_voice.py), German only, the most natural of the three,
  33 MB: a sentence is ready in well under a second. CC BY 4.0: its maker is
  named beside the choice (credit()).
- Voca (voca_voice.py), one pack of 12 to 25 MB for each language (English,
  Spanish, French, Italian, Portuguese, Russian, Turkish, Japanese, Chinese, Arabic;
  Dutch and Polish 32 MB for a voice, Hindi 46 MB): a sentence is ready in 0.06 s and takes next to no processor time.

Nothing is spoken that was not on the screen first. The text of an answer is
never logged.
"""
import hashlib
import html
import queue
import re
import shutil
import sys
import tarfile
import threading
import time
from pathlib import Path

import numpy as np

import core
from i18n import language, tr

SENTENCES, CHARS = 2, 260       # of an answer that much is said
GAP_S = 0.7                     # between two sentences the microphone hears again: long enough to begin a "stop"
WAIT_S = 6.0                    # ... and as long as somebody speaks into it, the next sentence waits; at most so long
BLOCK_S = 0.02
LEVEL_S, LATE_S = 0.03, 0.06    # a mouth is told how loud it is in steps of so long; the loudspeaker is that far behind
SUPER = {"name": "sherpa-onnx-supertonic-3-tts-int8-2026-05-11", "bytes": 128_774_318,
         "sha256": "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427",
         "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
                "sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2",
         "files": ("duration_predictor.int8.onnx", "text_encoder.int8.onnx", "vector_estimator.int8.onnx", "vocoder.int8.onnx",
                   "tts.json", "unicode_indexer.bin", "voice.bin")}
SUPER_VOICES = 10
SUPER_STEPS, SUPER_SPEED = 5, 1.05          # fewer steps are twice as fast and too unclear


# ================================================================ what is said
_ABBREVIATION = re.compile(r"(?:\b(?:z\. ?B|d\. ?h|u\. ?a|bzw|ca|Nr|Dr|Prof|Hr|Fr|St|Str|Tel|inkl|evtl|ggf|usw|etc|vs|Mr|Mrs|Ms|e\.g|i\.e|No)|\b\w|\b\d{1,2})\.$")


def plain(text) -> str:
    """An answer (Markdown) as somebody would read it out."""
    text = re.sub(r"(?s)(```|~~~).*?(\1|$)", " ", text or "")
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|") or re.fullmatch(r"[-*_=\s]{3,}", line):
            continue                            # a table, a rule
        line = re.sub(r"^(?:#{1,6}|>|[-*+•]|\d+[.)])\s+", "", line)
        if line:
            lines.append(line if re.search(r"[.!?:;,…]$", line) else line + ".")
    text = " ".join(lines)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<?https?://(?:www\.)?([^\s/>)]+)[^\s>)]*>?", r"\1", text)
    text = re.sub(r"[*_`~#|]+", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2190-\u21FF\u2600-\u27BF\uFE0F]", " ", text)
    return " ".join(re.sub(r"\s+([.,;:!?])", r"\1", text).split())


def sentences(text) -> list:
    """Cut after ".", "!", "?" and "…", but not after an abbreviation or the number of a day."""
    out, start = [], 0
    for m in re.finditer(r"[.!?…]+[\"“”»)]*(?=\s|$)", text):
        piece = text[start:m.end()]
        if piece.endswith(".") and _ABBREVIATION.search(piece) and m.end() < len(text):
            continue
        out.append(piece.strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return [s for s in out if re.search(r"\w", s)]


def short(text, most=SENTENCES, chars=CHARS) -> list:
    """The first sentences of an answer; a sentence too long to listen to ends at a comma."""
    out, left = [], chars
    for s in sentences(plain(text))[:most]:
        if len(s) > left:
            if not out:
                cut = max(s.rfind(mark, 60, left) for mark in (", ", "; ", ": ", " – "))
                out.append((s[:cut] if cut > 0 else s[:left].rsplit(" ", 1)[0]).rstrip(" ,;:–") + ".")
            break
        out.append(s)
        left -= len(s)
    return out


# Small words that stand in nearly every sentence of a language, and letters only it has.
_SMALL = {k: set(v.split()) for k, v in {
    "de": "der die das und ist nicht ein eine einen einem einer du ich mit auf für von zu zum zur den dem des im am es sind wird hat haben kein keine dein deine was wo wie wer wann hier noch auch nur oder aber wenn dann als nach bei "
          "vor über unter aus um sich man mich mir dir dich er sie wir ihr sein kann können soll muss alle nichts etwas mehr schon so bis steht lässt in an war",
    "en": "the and is not a an you with on for of to it are will has have no your in at this that was what which should do i can would there here when how where who from but by be or as if so they them then than we he she his her my "
          "me its had were been just all about into more out up down also any does did only",
    "es": "el los las que en un una por para con del está están se su más como hay pero muy este esta son fue y es la de al lo ya también soy eres así cuando te tu me mi leo no sí qué cuesta nada otra otro",
    "fr": "le les des du est sont dans pour avec une vous nous pas sur au aux ce cette qui que et il elle ont été plus la de un en très je tu te ma mon quand suis voici mais ou où se son sa ne",
    "it": "il lo gli che è di per con una del della dei sono non nel nella alla al più questo questa anche ha la un in ma come si mia mio ti quando ciao le da o se su i e",
    "pt": "o os as que é em um uma por para com do da dos das não se mais como está são foi no na ao seu sua muito também de e eu você sou quando olá mas ou a",
    "nl": "het een van en is dat op te zijn niet met voor aan er maar ook door naar wordt heeft deze dit bij de om je uw ik ben als zo ze hij we wat nog kan",
    "pl": "i w nie na jest się że do z to o jak po ale za od przez są dla czy tylko było może już który która jestem tak kiedy ci mi co a",
    "tr": "ve bir bu için ile çok daha olarak var değil ne gibi kadar sonra en mi mı da de olan ise ama yok ben sana bana böyle",
}.items()}
_SIGNS = (("de", "ß", 2), ("de", "äöü", 1), ("es", "ñ¿¡", 2), ("pt", "ãõ", 2), ("tr", "ğışİ", 2), ("tr", "öüç", 1), ("pl", "ąęłśżźćń", 2), ("fr", "œêûëï", 2), ("fr", "çàèù", 1), ("it", "òìèù", 1), ("pt", "çâê", 1))
_SCRIPTS = (("ru", "\u0400-\u04ff"), ("ar", "\u0600-\u06ff"), ("hi", "\u0900-\u097f"), ("ja", "\u3040-\u30ff"), ("ko", "\uac00-\ud7af"), ("zh", "\u4e00-\u9fff"), ("el", "\u0370-\u03ff"))


def language_of(text) -> str:
    """The language a text is written in ("de", "en", "es" …), by its letters and its small words; as Brepper itself is set
    when they do not say. German and English need less to be believed than the others: nearly everything is one of the two."""
    text = re.sub(r"\S+(?:://|@)\S+|\b[\w-]+(?:\.[\w-]+)+\b\.?", " ", text)             # addresses, "e.g."
    letters = len(re.findall(r"[^\W\d_]", text)) or 1
    for lang, signs in _SCRIPTS:
        if len(re.findall(f"[{signs}]", text)) > (0.08 if lang == "ja" else 0.3) * letters:     # (Japanese: Chinese signs with a few of its own between them)
            return lang
    text = text.lower()
    words = re.findall(r"[^\W\d_]+", text)
    score = {k: sum(w in v for w in words) for k, v in _SMALL.items()}
    for lang, signs, worth in _SIGNS:
        score[lang] += worth * any(c in text for c in signs)
    own = "de" if language() == "de" else "en"
    near = max((own, "en" if own == "de" else "de"), key=lambda k: score[k])
    far = max((k for k in score if k not in ("de", "en")), key=lambda k: score[k])
    return far if score[far] >= 2 and score[far] > score[near] and score[far] >= 0.2 * len(words) else near


# what a sentence about something done is made of, besides the small words
_DONE_WORDS = {"de": set("jetzt heißt wurde wurden worden beträgt zeigt läuft gespeichert geöffnet geschlossen fertig erledigt gibt".split()),
               "en": set("now been called renamed shows opened closed saved done playing ready there's it's that's".split())}
_QUOTED = re.compile(r"“[^“”]{1,160}”|„[^„“”]{1,160}[“”]|»[^»«]{1,160}«|\"[^\"]{1,160}\"")


def in_the_other(text, lang) -> bool:
    """Is a sentence plainly German where English was to be spoken, or the other way round? The words in quotation marks (a title,
    a button) may be in any language, and so may a name: it takes several small words."""
    if lang not in ("de", "en"):
        return False
    words, both = re.findall(r"[^\W\d_]+", _QUOTED.sub(" ", str(text or "")).lower()), _SMALL["de"] & _SMALL["en"]
    mine, theirs = (sum(w in _SMALL[k] - both or w in _DONE_WORDS[k] for w in words) for k in (lang, "en" if lang == "de" else "de"))
    return theirs >= 2 and theirs > 1.5 * mine


# ================================================================ Windows' voices
class OneCore:
    """The voices Windows brings. Hands over samples, plays nothing itself."""

    def __init__(self):
        import winrt.windows.media.speechsynthesis as ss
        import winrt.windows.storage.streams as streams
        self._ss, self._streams = ss, streams
        self._made = ss.SpeechSynthesizer()
        self._made.options.appended_silence = ss.SpeechAppendedSilence.MIN

    def voices(self) -> list:
        """(id, name, language) of each."""
        return [("windows:" + v.display_name, v.display_name, v.language[:2].lower()) for v in self._ss.SpeechSynthesizer.all_voices]

    def speaks(self, lang) -> bool:
        return any(v[2] == lang for v in self.voices())

    def samples(self, text, voice="", lang=""):
        """(int16 samples, rate) of one sentence."""
        every = list(self._ss.SpeechSynthesizer.all_voices)
        named = next((v for v in every if "windows:" + v.display_name == voice), None)
        if named is None or (lang and not named.language.lower().startswith(lang)):
            default = self._ss.SpeechSynthesizer.default_voice
            named = next((v for v in ([default] if default else []) + every if not lang or v.language.lower().startswith(lang)), named or default)
        if named is not None:
            self._made.voice = named
        stream = _done(self._made.synthesize_text_to_stream_async(text))
        try:
            size = int(stream.size)
            reader = self._streams.DataReader(stream.get_input_stream_at(0))
            _done(reader.load_async(size))
            data = bytearray(size)
            reader.read_bytes(data)
            reader.close()
        finally:
            stream.close()
        return _wav(bytes(data))


def _done(operation, seconds=5.0):
    """The result of one of Windows' asynchronous calls. Looked for instead of waited for with .get(): that one refuses
    in a thread PortAudio has touched ("cannot block a single-threaded apartment")."""
    end = time.monotonic() + seconds
    while int(operation.status) == 0:               # AsyncStatus.STARTED
        if time.monotonic() > end:
            operation.cancel()
            raise TimeoutError("Windows' voice did not answer")
        time.sleep(0.002)
    return operation.get_results()                  # raises when it failed


def _wav(data):
    import io
    import wave
    with wave.open(io.BytesIO(data)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        return (x[::w.getnchannels()] if w.getnchannels() > 1 else x), w.getframerate()


# ================================================================ Supertonic, on demand
def super_dir() -> Path:
    return core.DATA_DIR / "models" / "supertonic-3"


def super_installed() -> bool:
    return all((super_dir() / f).is_file() for f in SUPER["files"])


def _licence() -> Path:
    here = Path(__file__).resolve().parent
    return next((p for p in (Path(b) / "voice" / "LICENSE-supertonic-3.txt" for b in (here, getattr(sys, "_MEIPASS", here))) if p.is_file()),
                here / "voice" / "LICENSE-supertonic-3.txt")


def download_super(progress_cb=None, fraction_cb=None, fetch=None):
    """Fetches the voice (129 MB) from sherpa-onnx' releases, checks it and
    unpacks the files it needs. Blocks; RuntimeError with a sentence."""
    _fetch(SUPER, super_dir(), SUPER["files"], 400, progress_cb, fraction_cb, fetch)
    shutil.copyfile(_licence(), super_dir() / "LICENSE-supertonic-3.txt")


def _fetch(what, folder, files, room, progress_cb, fraction_cb, fetch):
    """An archive of a voice: fetched, checked, and the files named are unpacked into the folder. room: MB it needs meanwhile."""
    import polish
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < room * 1e6:
        raise RuntimeError(tr("Not enough space on the disk for the voice (about {mb} MB).", mb=room))
    archive = folder / "voice.tar.bz2"
    try:
        (fetch or polish._download)(what["url"], archive, progress_cb, tr("Voice"), fraction_cb)
        digest = hashlib.sha256()
        with open(archive, "rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
        if digest.hexdigest() != what["sha256"]:
            raise RuntimeError(tr("The voice arrived damaged. Try the download again."))
        _unpack(archive, folder, files)
    except (OSError, tarfile.TarError) as e:            # requests' errors are OSErrors
        raise RuntimeError(tr("The voice could not be downloaded ({err}).", err=type(e).__name__)) from e
    finally:
        archive.unlink(missing_ok=True)


def _unpack(archive, folder, files):
    """Only the files named above, by their bare names: an archive cannot write anywhere else."""
    want = set(files) | {"LICENSE"}
    with tarfile.open(archive, "r:bz2") as tar:
        for member in tar:
            name = Path(member.name).name
            if member.isfile() and name in want:
                with tar.extractfile(member) as src, open(folder / (name + ".new"), "wb") as out:
                    shutil.copyfileobj(src, out)
                (folder / (name + ".new")).replace(folder / name)
                want.discard(name)
    if want - {"LICENSE"}:
        raise RuntimeError(tr("The voice arrived damaged. Try the download again."))


class Supertonic:
    def __init__(self, folder=None, threads=4):
        import sherpa_onnx as so
        d = Path(folder or super_dir())
        self._so = so
        part = so.OfflineTtsSupertonicModelConfig(
            duration_predictor=str(d / "duration_predictor.int8.onnx"), text_encoder=str(d / "text_encoder.int8.onnx"),
            vector_estimator=str(d / "vector_estimator.int8.onnx"), vocoder=str(d / "vocoder.int8.onnx"), tts_json=str(d / "tts.json"),
            unicode_indexer=str(d / "unicode_indexer.bin"), voice_style=str(d / "voice.bin"))
        self._tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(supertonic=part, num_threads=threads),
                                                      max_num_sentences=1))

    def voices(self) -> list:
        return [(f"supertonic:{i}", tr("Supertonic voice {n}", n=i + 1), "") for i in range(SUPER_VOICES)]

    def speaks(self, lang) -> bool:
        return lang in ("de", "en")

    def samples(self, text, voice="", lang=""):
        if (lang or language_of(text)) == "de":         # numbers, prices and "z. B." in words: it stumbles over them otherwise
            import kartoffel_voice
            text = kartoffel_voice.spoken(text)
        c = self._so.GenerationConfig()
        n = voice.partition(":")[2]
        c.sid, c.num_steps, c.speed = int(n) if n.isdigit() and int(n) < SUPER_VOICES else 0, SUPER_STEPS, SUPER_SPEED
        c.extra = {"lang": lang or language_of(text)}
        a = self._tts.generate(text, c)
        return np.clip(np.asarray(a.samples, np.float32) * 32767, -32768, 32767).astype(np.int16), a.sample_rate


# ================================================================ Kartoffel, on demand
KARTOFFEL = {"bytes": 33_600_000, "url": "", "sha256": "", "page": "https://huggingface.co/SebastianBodza/Kartoffel-TinyVoca-Small"}
#            url: a .tar.bz2 of the folder; empty as long as the converted files have no home of their own, and then nothing is offered


def kartoffel_dir() -> Path:
    return core.DATA_DIR / "models" / "kartoffel"


def kartoffel_installed() -> bool:
    import importlib.util

    import kartoffel_voice
    return kartoffel_voice.installed(kartoffel_dir()) and importlib.util.find_spec("onnxruntime") is not None


# ================================================================ Voca, on demand: one small pack for each language
VOCA = {lang: {"bytes": size, "url": "", "sha256": "", "files": ("voice.json", "LICENSE", *files.split())} for lang, size, files in (
    ("en", 15_109_137, "sound.onnx align.json g2p.json g2p.npz homographs.json lexicon.npz LICENSE.cmudict LICENSE.homograph-data"), ("es", 12_376_439, "sound.onnx"),
    ("fr", 13_047_292, "sound.onnx lexicon.npz LICENSE.lexique NOTICE"), ("it", 12_884_563, "sound.onnx words.json NOTICE"), ("pt", 12_618_964, "sound.onnx lexicon.npz LICENSE.mfa-dictionary.md NOTICE"),
    ("ru", 25_039_015, "sound.onnx accent.onnx omograph.onnx stress.npz LICENSE-ruaccent NOTICE"), ("tr", 12_365_044, "sound.onnx"),
    ("nl", 45_706_398, "sound.onnx nathalie.onnx lexicon.npz LICENSE.piper NOTICE"), ("pl", 63_677_948, "gosia.onnx darkman.onnx NOTICE"),
    ("ja", 18_797_271, "sound.onnx lexicon.npz links.npz LICENSE.dictionary NOTICE"), ("zh", 14_496_497, "sound.onnx lexicon.npz LICENSE.jieba LICENSE.pypinyin NOTICE"),
    ("hi", 45_966_866, "text.onnx flow.onnx sound.onnx MANIFEST.json caps_words.tsv hi.tsv.gz lexicon_tts_hi.tsv LICENSE.text NOTICE"),
    ("ar", 17_155_670, "sound.onnx marks.onnx LICENSE.libtashkeel NOTICE"))}
#       url: as for Kartoffel, nothing is offered as long as it is empty
HELD_BACK = {"ar": "its maker does not say from whose voices or with which system it was made"}       # never offered or fetched, whatever its url
NAMES = {"de": "German", "en": "English", "es": "Spanish", "fr": "French", "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "pl": "Polish", "tr": "Turkish",
         "ru": "Russian", "zh": "Chinese", "ja": "Japanese", "hi": "Hindi", "ar": "Arabic", "ko": "Korean", "el": "Greek"}


def voca_dir() -> Path:
    return core.DATA_DIR / "models" / "voca"


def voca_installed() -> tuple:
    """The languages whose pack is there. Asked often: only the folders are looked at."""
    import importlib.util
    if not voca_dir().is_dir() or importlib.util.find_spec("onnxruntime") is None:
        return ()
    import voca_voice
    return tuple(lang for lang in voca_voice.packs(voca_dir()) if lang in voca_voice.READERS)


def voca():
    import voca_voice
    return voca_voice.Voca(voca_dir())


def _pack_voices() -> list:
    """(id, name in the language of the window, language, "woman" or "man") of every pack that can be read here."""
    import voca_voice
    out = []
    for lang, info in voca_voice.packs(voca_dir()).items():
        count = {}
        for v in info["voices"] if lang in voca_voice.READERS else ():
            kind = v.get("kind", "")
            count[kind] = count.get(kind, 0) + 1
            name = {"woman": tr("woman"), "man": tr("man")}.get(kind, v["name"])
            out.append((f"voca:{lang}:{v['id']}", f"{tr(NAMES.get(lang, lang))}, {name} {count[kind] if kind else ''}".strip(), lang, kind))
    return out


def _is_a_man(chosen) -> bool:
    if chosen.startswith("voca:"):
        return any(id_ == chosen and kind == "man" for id_, _n, _l, kind in _pack_voices())
    return bool(re.match(r"kartoffel:m|windows:.*\b(?:Stefan|David|Mark|George|James|Paul|Pablo|Cosimo|Frank|Pavel|Tolga|Daniel)\b", chosen))


def _fitting(chosen, lang) -> str:
    """The voice of a pack for a language: the chosen one, or one like it. Who takes a man for German gets a man in English too."""
    if chosen.startswith(f"voca:{lang}:"):
        return chosen
    want = "man" if chosen and _is_a_man(chosen) else "woman"
    return next((id_ for id_, _n, spoken, kind in _pack_voices() if spoken == lang and kind == want), "")


def to_fetch() -> list:
    """The voices that could be fetched and are not here: (language, MB), the language of the window first."""
    out = [("de", KARTOFFEL)] if kartoffel_offered() and not kartoffel_installed() else []
    there = voca_installed()
    out += [(lang, p) for lang, p in VOCA.items() if p["url"] and lang not in there and lang not in HELD_BACK]
    return [(lang, round(p["bytes"] / 1e6)) for lang, p in sorted(out, key=lambda x: x[0] != language())]


def download(lang, progress_cb=None, fraction_cb=None, fetch=None):
    """The small voice of that language. Blocks; RuntimeError with a sentence."""
    if lang == "de":
        return download_kartoffel(progress_cb, fraction_cb, fetch)
    if lang in HELD_BACK:
        raise RuntimeError(tr("There is no voice to fetch for this language yet."))
    _fetch(VOCA[lang], voca_dir() / lang, VOCA[lang]["files"], 60, progress_cb, fraction_cb, fetch)


def kartoffel_offered() -> bool:
    return bool(KARTOFFEL["url"])


def kartoffel():
    """The small German voice (kartoffel_voice.py): 33 MB, on the processor."""
    import kartoffel_voice
    return kartoffel_voice.Kartoffel(kartoffel_dir())


def credit(chosen="") -> str:
    """Whose voice was chosen, or whose all of them are: a licence (CC BY 4.0) wants that said, and it is only fair for the others."""
    out = [_kartoffels()] if kartoffel_installed() and (not chosen or chosen.startswith("kartoffel:")) else []
    there = [lang for lang in voca_installed() if not chosen or chosen.startswith(f"voca:{lang}:")]
    if there:
        import voca_voice
        packs = voca_voice.packs(voca_dir())
        made = [f'{tr(NAMES.get(lang, lang))}: <a href="{html.escape(p.get("page", ""), True)}">{html.escape(p.get("by", "?"))}</a> ({html.escape(p.get("licence", "?"))})'
                for lang, p in ((lang, packs[lang]) for lang in there)]
        out.append(tr("Made by a machine: {voices}.", voices=", ".join(made)))
    return " ".join(out)


def _kartoffels() -> str:
    return tr("Voice: <a href=\"{page}\">Kartoffel-TinyVoca-Small</a> by Sebastian Bodza, CC BY 4.0, converted for Brepper. It is made by a machine.", page=KARTOFFEL["page"])


def download_kartoffel(progress_cb=None, fraction_cb=None, fetch=None):
    """Fetches the voice, checks it and unpacks the files it needs. Blocks; RuntimeError with a sentence."""
    import kartoffel_voice
    _fetch(KARTOFFEL, kartoffel_dir(), kartoffel_voice.FILES, 100, progress_cb, fraction_cb, fetch)


def onecore_ready() -> bool:
    """Are Windows' voices within reach (the winrt packages are there)?"""
    if not core.IS_WINDOWS:
        return False
    try:
        import winrt.windows.media.speechsynthesis  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def ready() -> bool:
    """Is there a voice at all? Asked often, so nothing is loaded for it."""
    return super_installed() or kartoffel_installed() or bool(voca_installed()) or onecore_ready()


def voices() -> list:
    """Every voice the person can choose: (id, name, language or "" for both)."""
    out = []
    if onecore_ready():
        try:
            out += OneCore().voices()
        except Exception:  # noqa: BLE001
            core.log.exception("voice: Windows' own")
    if voca_installed():
        out = [v[:3] for v in _pack_voices()] + out
    if kartoffel_installed():
        import kartoffel_voice
        out = [(f"kartoffel:{id_}", name, "de") for id_, name in kartoffel_voice.VOICES] + out
    out.sort(key=lambda v: v[2] != language())              # those of their own language first
    if super_installed():
        out += [(f"supertonic:{i}", tr("Supertonic voice {n}", n=i + 1), "") for i in range(SUPER_VOICES)]
    return out


# ================================================================ speaking
class Loudspeaker:
    """Plays samples until they end or `stop` is set; 20 ms after that it is quiet."""

    def __call__(self, samples, rate, stop) -> bool:
        import sounddevice as sd
        n = max(1, int(rate * BLOCK_S))
        with sd.OutputStream(samplerate=rate, channels=1, dtype="int16", blocksize=n, latency="low") as out:
            for i in range(0, len(samples), n):
                if stop.is_set():
                    out.abort()
                    return False
                block = samples[i:i + n]
                out.write(np.pad(block, (0, n - len(block))).reshape(-1, 1))
            stop.wait(out.latency if isinstance(out.latency, float) else 0.05)
        return not stop.is_set()


def loudness(samples, rate) -> np.ndarray:
    """How loud each LEVEL_S of the samples is, 0 to 1 against the loud parts of the sentence itself."""
    n = max(1, int(rate * LEVEL_S))
    x = np.asarray(samples, np.float32)
    if not len(x):
        return np.zeros(0, np.float32)
    x = np.pad(x, (0, -len(x) % n)).reshape(-1, n)
    rms = np.sqrt((x ** 2).mean(axis=1))
    top = float(np.percentile(rms, 92)) if rms.any() else 0.0
    return np.clip(rms / top, 0, 1) ** .8 if top > 1 else np.zeros(len(rms), np.float32)


class Speaker:
    """One voice for the session. on_begin and on_quiet: a sentence begins, and
    it is quiet again (also between two sentences). heard(): does somebody
    speak right now? play(samples, rate, stop) -> bool: the tests write files
    with it instead of using the loudspeaker."""

    def __init__(self, cfg, on_begin=None, on_quiet=None, heard=None, play=None, engines=None, wanted="live_speak", on_end=None, voice="live_voice"):
        self.cfg, self._wanted, self._voice = cfg, wanted, voice    # the settings that switch it on, and that say which voice
        self.on_begin, self.on_quiet, self.heard = on_begin or (lambda: None), on_quiet or (lambda: None), heard or (lambda: False)
        self.on_end = on_end or (lambda: None)  # everything is said, or it was stopped
        self._curve, self._since = (), 0.0      # how loud each piece of the sentence is that is being said, and since when it is
        self._play = play or Loudspeaker()
        self._engines = engines                 # {"windows": …, "supertonic": …}
        self._line = queue.SimpleQueue()
        self._stop = threading.Event()
        self._round = 0
        self._busy = 0                          # texts that are waiting or being said
        self._sounds = False
        self._lock = threading.Lock()
        self._thread = None
        self._told = False
        self.lately = "", 0.0                   # the words said last and when, in memory only: a microphone that hears them hears itself (live_desk.Desk.echo)

    @property
    def speaking(self) -> bool:
        """Is there a sound right now? Between two sentences there is none."""
        return self._sounds

    @property
    def busy(self) -> bool:
        return self._busy > 0

    def level(self) -> float:
        """How loud it is at this very moment, 0 to 1: a mouth follows it (face.py). Any thread."""
        if not self._sounds:
            return 0.0
        curve, at = self._curve, int((time.monotonic() - self._since) / LEVEL_S)
        return float(curve[at]) if 0 <= at < len(curve) else 0.0

    def say(self, text, whole=False, always=False) -> bool:
        """Says the short form of a text (whole: all of it; always: also with the setting off). False: there is nothing to say or no voice. Any thread."""
        if not always and not self.cfg.get(self._wanted):
            return False
        parts = sentences(plain(text)) if whole else short(text)
        if not parts:
            return False
        with self._lock:
            self._busy += 1
            self._line.put((self._round, parts, language_of(" ".join(parts))))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="live-voice", daemon=True)
                self._thread.start()
        return True

    def tone(self, up=True):
        """The sound at the start and the end of a session: two soft notes."""
        rate = 16000
        t = np.arange(int(rate * 0.09)) / rate
        fade = np.minimum(1, np.minimum(t, t[::-1]) / 0.02)
        notes = [np.sin(2 * np.pi * f * t) * fade * 0.12 for f in ((523, 784) if up else (784, 523))]
        samples = (np.concatenate(notes) * 32767).astype(np.int16)

        def work():
            try:
                self._play(samples, rate, threading.Event())
            except Exception as e:  # noqa: BLE001 — no loudspeaker: the sign on the screen says it as well
                core.log.info("voice: no tone (%s)", type(e).__name__)
        threading.Thread(target=work, name="live-tone", daemon=True).start()

    def stop(self):
        """Quiet, and what is waiting is dropped."""
        with self._lock:
            self._round += 1
            self._stop.set()

    def _engine(self, lang):
        """The voice chosen when it speaks that language, else one that does."""
        chosen = str(self.cfg.get(self._voice) or "")
        if self._engines is None:
            self._engines = {}
        # Without a choice: an answer is read by the most natural voice, a live session by the one that is there at once.
        order = ["kartoffel", "voca", "windows", "supertonic"] if self._voice == "assist_voice" else ["windows", "voca", "supertonic", "kartoffel"]
        order.sort(key=lambda name: not chosen.startswith(name))
        for name in order:
            if name not in self._engines:
                try:
                    make, there = {"windows": (OneCore, onecore_ready), "supertonic": (Supertonic, super_installed), "kartoffel": (kartoffel, kartoffel_installed),
                                   "voca": (voca, voca_installed)}[name]
                    self._engines[name] = make() if there() else None
                except Exception:  # noqa: BLE001 — then the other one
                    core.log.exception("voice: %s", name)
                    self._engines[name] = None
            engine = self._engines[name]
            if engine is not None and engine.speaks(lang):
                return engine
        return None

    def forget(self):
        """Another voice was chosen or downloaded."""
        with self._lock:
            self._engines = None

    def _work(self):
        while True:
            try:
                round_, parts, lang = self._line.get(timeout=30)
            except queue.Empty:
                with self._lock:
                    if self._line.empty():
                        self._thread = None
                        return
                continue
            try:
                self._say(round_, parts, lang)
            except Exception as e:  # noqa: BLE001 — the answer is on the screen all the same
                core.log.warning("voice: could not speak (%s: %s)", type(e).__name__, str(e)[:120])
            finally:
                with self._lock:
                    self._busy -= 1
                    over = self._busy <= 0
                if over:
                    self.on_end()

    def _say(self, round_, parts, lang):
        with self._lock:
            if round_ != self._round:
                return
            self._stop.clear()
        engine = self._engine(lang)
        if engine is None:
            if not self._told:
                self._told = True
                core.log.info("voice: none for %s", lang)
            return
        # Only a live session listens in between; an answer that is read out is stopped with a key.
        gap = 0.15 if self.cfg.get("live_headset") or self._voice == "assist_voice" else GAP_S
        voice = str(self.cfg.get(self._voice) or "")
        if engine is (self._engines or {}).get("voca"):
            voice = _fitting(voice, lang)
        for i, part in enumerate(parts):
            samples, rate = engine.samples(part, voice, lang)
            if i and not self._free(gap) or self._stop.is_set():
                return
            self._curve, self._since = loudness(samples, rate), time.monotonic() + LATE_S
            self._sounds, self.lately = True, (part, time.monotonic())
            self.on_begin()
            try:
                if not self._play(samples, rate, self._stop):
                    return
            finally:
                self._sounds = False
                self.on_quiet()

    def _free(self, gap) -> bool:
        """The pause before the next sentence. False: stopped."""
        if self._stop.wait(gap):
            return False
        end = time.monotonic() + WAIT_S
        while self.heard() and time.monotonic() < end:
            if self._stop.wait(0.05):
                return False
        return True


def wait_quiet(speaker, seconds=10.0) -> bool:
    """Until it has said everything (tests)."""
    end = time.monotonic() + seconds
    while speaker.busy and time.monotonic() < end:
        time.sleep(0.01)
    return not speaker.busy
