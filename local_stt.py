"""Local STT via sherpa-onnx + Parakeet (CPU-only): parakeet-primeline
for German, NVIDIA's Parakeet TDT 0.6B v3 for 25 European languages
(English, Polish, French … found by itself), and two for English alone:
Parakeet TDT 0.6B v2 (fewer wrong words) and the small Parakeet TDT 110M
(about three times as fast). MODELS lists them, select() picks the one in
use (config "model").

Offline transducer. Loads once at first use, warmed up so subsequent decodes
have consistent latency. Not thread-safe over a single recognizer instance —
we serialize decode calls with a lock; for single-user dictation that's fine.
"""
import os
import re
import threading
import time
from typing import Callable, Optional

import numpy as np

import core
import fetch
from i18n import tr

# Each revision is pinned, so users always get the exact bits we tested against:
# every file with its size and its checksum as the hub states them.
MODELS = {
    "parakeet-primeline-int8": {
        "dir": "parakeet-primeline-onnx",
        "repo": "flozen1981/parakeet-primeline-onnx",
        "revision": "d548e25b9bfe559aa274f361892dc4ed5d64743a",
        "files": {"encoder.int8.onnx": (1548009, "d4232f86718da0330167fb10789d1a35cffe6a60cd58239957943a8d9bc24c63"),
                  # the 621 MB weight blob — MUST be next to encoder.int8.onnx
                  "encoder.int8.onnx.data": (650776320, "d3b0d27912043d38a3c2ce4f2c03124be30bc1ff57d976302908954b2e8fe7bb"),
                  "decoder.int8.onnx": (11845275, "fb4ddefe200706cabb27ee3fc1c81efa50555a4c8a8e00b663cc795216fb9369"),
                  "joiner.int8.onnx": (6355277, "8220c0d117d81bdd0d8c770881932ac340f1ce4b36932941d561d11ad1aaffce"),
                  "tokens.txt": (102132, "git:6fc5460dee56572d6b34a19e42a45aeddc245cde")},
        "hints": 1.5,             # it can be told names beforehand (take_hints); how much they weigh, tried with these two models only
    },
    "parakeet-tdt-0.6b-v3-int8": {
        "dir": "parakeet-tdt-0.6b-v3-int8",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        "revision": "ed5d745623472f97cfc2e6c2916ee248798fc5a8",
        "files": {"encoder.int8.onnx": (652282294, "1afbe69c1ffdabee94755f42e4daf1d93549131a3da11356bda84fcef0f2c479"),
                  "decoder.int8.onnx": (11845274, "0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5"),
                  "joiner.int8.onnx": (6355277, "cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98"),
                  "tokens.txt": (93939, "git:fc43e1c723e262df60b70e1919614417162d1fe2")},
        "hints": 1.5,             # without names it makes as many mistakes as the one-way reading: 100 of 1296 English words both ways
    },
    # English only. Measured 2026-12-08 on 73 LibriSpeech clips (8 min, Ryzen
    # 9950X, 4 threads): v3 3.9 % wrong words, 30 s of speech in 1.9 s; v2
    # 3.1 %, just as fast; 110M 4.1 %, 30 s in 0.8 s. The 110M comes in fp32
    # only (its int8 package is empty).
    "parakeet-tdt-0.6b-v2-int8": {
        "dir": "parakeet-tdt-0.6b-v2-int8",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
        "revision": "84b478d541cdbf0c296a7ab5f1e20a6f8f998114",
        "files": {"encoder.int8.onnx": (652282309, "92a10bd9c23936ea0566c29f963bc57c2a5df4261b6a8921c39abea66557ca8b"),
                  "decoder.int8.onnx": (7257753, "4d097bae3bac5c96018d5293ba39f1b657296102b142affda40378f38b020f41"),
                  "joiner.int8.onnx": (1739080, "77a29f3e5ac7d37074e0af465391b80f314015d5b97f0f90c6c7767f1d56f428"),
                  "tokens.txt": (9384, "git:f0742785f6073e80b911964c455b05f3609bf23b")},
    },
    "parakeet-tdt-110m-en": {
        "dir": "parakeet-tdt-110m-en",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet_tdt_transducer_110m-en-36000",
        "revision": "e9bea5a06247dc3f55319ff23d34b0328f2f5ddf",
        "files": {"encoder.onnx": (456050698, "db260f1073c654c37dd65006885d1ee98ff16c22463b1ef992bbcabc29780a3f"),
                  "decoder.onnx": (15753086, "3da156bde41a04c94ef783e0bd92928e9974e08645b976a22d0c3e1063510249"),
                  "joiner.onnx": (5596854, "b603765c0724a0768c378a23326dabbeb9cfea932d260e4fcc14384fa5fd5aff"),
                  "tokens.txt": (9953, "git:ca1e2d374bcf7035ff0b8f359f1aa51ad6dc995c")},
    },
}
DEFAULT_MODEL = "parakeet-primeline-int8"
MULTILINGUAL_MODEL = "parakeet-tdt-0.6b-v3-int8"


def model_dir(model: str = "") -> "core.Path":
    return core.DATA_DIR / "models" / MODELS[_known(model)]["dir"]


def _known(model: str = "") -> str:
    model = model or _current
    return model if model in MODELS else DEFAULT_MODEL


def select(model: str) -> str:
    """Use this model from now on (an unknown name: the German one)."""
    global _current, MODEL_DIR, MODEL_REPO, MODEL_REVISION, MODEL_FILES
    _current = model if model in MODELS else DEFAULT_MODEL
    m = MODELS[_current]
    MODEL_DIR = model_dir(_current)
    MODEL_REPO, MODEL_REVISION, MODEL_FILES = m["repo"], m["revision"], list(m["files"])
    return _current


_hinted = False


def take_hints(on: bool) -> None:
    """From now on a recognizer is made that can be told names for one take (transcribe, hints): "Do it" and Recall tell it
    what is on the screen. It follows four ways to read the sound instead of one, 7 to 10 % more time. Measured with 546
    sentences of local voices: 398 of 5307 words wrong before, 381 this way without names, 359 with them."""
    global _hinted
    _hinted = bool(on)


_current = DEFAULT_MODEL
MODEL_DIR = MODEL_REPO = MODEL_REVISION = MODEL_FILES = None
select(DEFAULT_MODEL)
TARGET_SR = 16000
DEFAULT_THREADS = 4
TARGET_PEAK = 0.5   # quiet pieces are raised to this peak before decoding
MAX_GAIN = 30.0     # but never amplified more than this, so room noise stays noise


def model_file(part: str, model: str = "") -> str:
    """The file name of the model's encoder, decoder or joiner."""
    return next(f for f in MODELS[_known(model)]["files"] if f.startswith(part + ".") and f.endswith(".onnx"))


def download_mb(model: str = "") -> int:
    """About how many MB the model's download is, for the button."""
    return int(round(model_size_bytes(model) / 1e6, -1))


def model_installed(model: str = "") -> bool:
    model = _known(model)
    return all((model_dir(model) / f).exists() for f in MODELS[model]["files"])


def begun(model: str = "") -> bool:
    """A part of it is here: the download was started once and did not get to its end."""
    model = _known(model)
    return not model_installed(model) and any((model_dir(model) / (f + ".part")).exists() or (model_dir(model) / f).exists() for f in MODELS[model]["files"])


def model_size_bytes(model: str = "") -> int:
    """Total size of the model's files."""
    return sum(size for size, _digest in MODELS[_known(model)]["files"].values())


def file_url(model: str, name: str) -> str:
    """Where a file of the model is fetched from; HF_ENDPOINT names another place, as with the hub's own tools."""
    m = MODELS[model]
    return f"{(os.environ.get('HF_ENDPOINT') or 'https://huggingface.co').rstrip('/')}/{m['repo']}/resolve/{m['revision']}/{name}"


_fetching = threading.Lock()        # the welcome window and the settings may both want it


def download_model(progress_cb: Optional[Callable[[str], None]] = None,
                   fraction_cb: Optional[Callable[[Optional[float]], None]] = None, model: str = "", stop=None) -> None:
    """Download the pinned revision of the model ("" the one in use) into its
    folder. What came already is kept: a download that broke off, or was
    stopped by the event `stop`, goes on where it was.

    Blocks. Raises fetch.Trouble (a RuntimeError with a sentence for the
    person). `progress_cb(msg)` gets status lines with bytes, speed and time
    left; `fraction_cb(0..1 or None)` feeds a progress bar.
    """
    model = _known(model)
    folder, files = model_dir(model), MODELS[model]["files"]
    if progress_cb:
        progress_cb(tr("Downloading model (~{mb} MB, one-time) ...", mb=download_mb(model)))
    with _fetching:
        _sweep(folder)
        meter, total, done = core.ProgressMeter(tr("Model"), progress_cb, fraction_cb), model_size_bytes(model), 0
        missing = {f: size for f, (size, _digest) in files.items() if not (folder / f).exists()}
        parts = sum(p.stat().st_size for f in missing if (p := folder / (f + ".part")).exists())
        if not fetch.room_for(folder, sum(missing.values()) - parts):
            raise fetch.no_room(sum(missing.values()) - parts)
        for name, (size, digest) in files.items():
            if name in missing:
                fetch.get(file_url(model, name), folder / name, size, digest, lambda n, _whole, so_far=done: meter.update(so_far + n, total), stop)
            done += size
            meter.update(done, total)
    if progress_cb:
        progress_cb(tr("Model downloaded."))


def _sweep(folder) -> None:
    """Up to 0.21 the hub's own tool did the download. What it did not finish it began anew the next time, and the pieces stayed on the disk."""
    for p in (folder / ".cache" / "huggingface").rglob("*.incomplete"):
        try:
            p.unlink()
        except OSError:
            pass


class LocalRecognizer:
    """Wraps sherpa_onnx.OfflineRecognizer with async load + warmup + decode lock."""

    def __init__(self, num_threads: int, model: str = "", hinted: bool = False):
        self.num_threads = num_threads
        self.model = _known(model)
        self.hinted = hinted and bool(MODELS[self.model].get("hints"))
        self._recognizer = None
        self._decode_lock = threading.Lock()
        self._ready = threading.Event()
        self._load_error: Optional[Exception] = None
        self.sure = 1.0                 # how sure the model was of the words it gave last, 0 to 1
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            import sherpa_onnx
            folder = model_dir(self.model)
            how = dict(decoding_method="greedy_search")
            if self.hinted:
                try:
                    how = dict(decoding_method="modified_beam_search", max_active_paths=4, modeling_unit="bpe",
                               bpe_vocab=str(_pieces(folder)), hotwords_score=MODELS[self.model]["hints"])
                except OSError:
                    self.hinted = False          # no place to write to: as ever, without names
            rec = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=str(folder / model_file("encoder", self.model)),
                decoder=str(folder / model_file("decoder", self.model)),
                joiner=str(folder / model_file("joiner", self.model)),
                tokens=str(folder / "tokens.txt"),
                model_type="nemo_transducer",
                num_threads=self.num_threads,
                **how,
            )
            # Warmup: two 1-second silences. First real decode is ~2x slower
            # without this, and the user is waiting on the first one.
            for _ in range(2):
                s = rec.create_stream()
                s.accept_waveform(TARGET_SR, np.zeros(TARGET_SR, dtype=np.float32))
                rec.decode_stream(s)
            self._recognizer = rec
        except Exception as e:
            self._load_error = e
        finally:
            self._ready.set()

    def is_ready(self) -> bool:
        return self._ready.is_set() and self._recognizer is not None

    def wait_ready(self, timeout: Optional[float] = None) -> bool:
        return self._ready.wait(timeout)

    def transcribe(self, audio: np.ndarray, hints=()) -> str:
        """Take int16 mono 16 kHz audio (shape (N,) or (N, 1)), return text.
        hints: names that may come up in it (take_hints), one that matters more as (name, weight)."""
        self._ready.wait()
        if self._recognizer is None:
            raise RuntimeError(f"local recognizer failed to load: {self._load_error}")
        if audio.ndim > 1:
            audio = audio.squeeze()
        # sherpa-onnx wants float32 in [-1, 1]
        if audio.dtype != np.float32:
            audio = audio.astype(np.float32) / 32768.0
        parts = []
        with self._decode_lock:
            for chunk in _split(audio):
                text = self._decode(chunk, hints)
                # The model now and then returns nothing for a long piece that
                # clearly holds speech; shorter pieces of the same audio decode.
                if not text and len(chunk) > RETRY_CHUNK_S * TARGET_SR:
                    text = " ".join(t for t in map(self._decode, _split(chunk, RETRY_CHUNK_S)) if t)
                parts.append(text)
        return " ".join(p for p in parts if p)

    def transcribe_part(self, audio: np.ndarray, keep_from: int, keep_to: int, said=()) -> tuple:
        """(the last word heard before sample keep_from, the words spoken
        between keep_from and keep_to) of audio (float32, one dimension).
        The audio around them is decoded with them: the model then knows the
        sentence goes on after keep_to (no full stop there) and began before
        keep_from (no capital letter). The word before is the model's second
        hearing of where the part before ended, now with what follows: a
        full stop heard there may turn out a comma (LiveTake._commit).
        said: the last words of the part before; where they are heard again
        near keep_from, the part begins right after them (part_start)."""
        self._ready.wait()
        if self._recognizer is None:
            raise RuntimeError(f"local recognizer failed to load: {self._load_error}")
        with self._decode_lock:
            r = self._result(audio)
        words = split_words(r.tokens, r.timestamps)
        lo, hi = keep_from / TARGET_SR, keep_to / TARGET_SR
        start = part_start(words, lo, said)
        kept = [w for t, w in words[start:] if t < hi]
        return (words[start - 1][1] if start else ""), " ".join(kept)

    def _decode(self, chunk: np.ndarray, hints=()) -> str:
        begin, end = edges(chunk)
        return self._result(chunk[begin:end], hints).text.strip()

    def _result(self, chunk: np.ndarray, hints=()):
        # Quiet input (speech around -45 dBFS, peak ~0.03) comes back empty
        # as a whole; the same audio raised to a peak of 0.5 decodes in full.
        peak = float(np.abs(chunk).max()) if len(chunk) else 0.0
        if 0.0 < peak < TARGET_PEAK:
            chunk = chunk * min(TARGET_PEAK / peak, MAX_GAIN)
        named = "/".join(filter(None, map(_hint, hints or ()))) if self.hinted else ""
        s = self._recognizer.create_stream(named) if named else self._recognizer.create_stream()
        s.accept_waveform(TARGET_SR, chunk)
        self._recognizer.decode_stream(s)
        r = s.result
        told = getattr(r, "ys_log_probs", None)
        self.sure = float(np.exp(np.mean(told))) if told else 1.0
        return r


def _hint(hint) -> str:
    """A name as the recogniser wants to be told it; (name, weight): with a weight of its own instead of the model's "hints"."""
    name, weight = hint if isinstance(hint, tuple) else (hint, 0)
    name = re.sub(r"[^\w .-]|_", " ", name).strip()
    return f"{name} :{weight:g}" if name and weight else name


def _pieces(folder):
    """The list of the model's word pieces as sherpa-onnx wants it to spell the names it is told: made once from tokens.txt."""
    out = folder / "pieces.vocab"
    if not out.exists():
        rows = [ln.rstrip("\n").rsplit(" ", 1) for ln in (folder / "tokens.txt").read_text(encoding="utf-8").split("\n") if ln.strip()]
        part = folder / f"pieces.{os.getpid()}.part"
        part.write_text("".join(f"{piece}\t{-float(i)}\n" for piece, i in rows), encoding="utf-8", newline="\n")
        part.replace(out)
    return out


def split_words(tokens, stamps) -> list:
    """(start in seconds, word) for each word of a decode. A token that
    begins with a space starts a word; the others (the rest of a word, a
    comma, a full stop) belong to the word before."""
    words = []
    for tok, t in zip(tokens, stamps):
        if tok.startswith(" ") or not words:
            words.append([t, tok])
        else:
            words[-1][1] += tok
    return [(t, w.strip()) for t, w in words if w.strip()]


def _bare(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def part_start(words: list, lo_s: float, said=(), reach: int = 3) -> int:
    """Where a part of a decode begins: the first word heard from lo_s on.
    Two decodes do not time a word right at a cut alike (within a frame or
    two), so a word there was now and then taken twice ("dann dann") or by
    neither part (a lost "Ich glaube"). When the last words of the part
    before (said) are heard again just before a word within reach of that
    one, the part begins right after them instead. words: (start, word)."""
    at = next((i for i, (t, _w) in enumerate(words) if t >= lo_s), len(words))
    tail = [_bare(w) for w in said if _bare(w)][-4:]
    if not tail:
        return at
    heard = [_bare(w) for _t, w in words]

    def match(j):          # how many of tail's last words end right before word j
        k = 0
        while k < min(len(tail), j) and heard[j - 1 - k] == tail[-1 - k]:
            k += 1
        return k

    need = min(2, len(tail))
    best, best_k = at, match(at)
    for j in sorted(range(max(0, at - reach), min(len(words), at + reach) + 1), key=lambda j: abs(j - at)):
        k = match(j)
        if k >= need and k > best_k:
            best, best_k = j, k
    return best


def words_between(tokens, stamps, lo_s: float, hi_s: float) -> str:
    """The words whose first piece starts in [lo_s, hi_s)."""
    return " ".join(w for t, w in split_words(tokens, stamps) if lo_s <= t < hi_s)


_END_MARK = re.compile(r"[.,;:!?…]+$")


def without_end_mark(text: str) -> str:
    return _END_MARK.sub("", text)


def with_end_of(text: str, heard_again: str) -> str:
    """text ending in the mark (full stop, comma, none ...) of heard_again,
    when heard_again is text's last word heard a second time; text as it
    is otherwise."""
    words = text.split()
    if not words or without_end_mark(words[-1]).lower() != without_end_mark(heard_again).lower():
        return text
    mark = _END_MARK.search(heard_again)
    return without_end_mark(text) + (mark.group(0) if mark else "")


# The encoder fails outright on more than 400 s of audio ("Attempting to
# broadcast an axis ...") and its memory grows quadratically before that
# (180 s ≈ 3.5 GB), so long dictations are decoded in pieces.
MAX_CHUNK_S = 90
RETRY_CHUNK_S = 20  # piece length for the second pass over a piece that came back empty
_SEARCH_S = 15      # look for a pause in the last part of each piece
_WIN_S = 0.4


def _split(audio: np.ndarray, max_s: float = MAX_CHUNK_S):
    """Yield pieces of at most max_s, cut at the quietest spot near the end."""
    search_s = min(_SEARCH_S, max_s / 2)
    max_n, search_n, win_n = (int(x * TARGET_SR) for x in (max_s, search_s, _WIN_S))
    while len(audio) > max_n:
        tail = audio[max_n - search_n:max_n]
        n_win = len(tail) // win_n
        energy = (tail[:n_win * win_n].reshape(n_win, win_n) ** 2).mean(axis=1)
        cut = max_n - search_n + int(energy.argmin()) * win_n + win_n // 2
        yield audio[:cut]
        audio = audio[cut:]
    yield audio


# Silence around a short sentence. The model hears each take against its own
# average, and a second and a half of nothing on both sides shifts that so far
# that "Öffne mal Google" came back empty, or as other words. Worst with a
# headset that mutes itself while nobody speaks, and with a very quiet room.
# Measured 24 Dec 2026 with 60 sentences of up to eight words, wrong words
# (and empty ones) before and after: zeros 26 % (6) -> 9 % (0), a quiet room
# 46 % (13) -> 8 % (0), a loud one 17 % -> 13 %; without any silence 9 %.
# A silence inside is left alone: made shorter, 11 % became 15 %. So are the
# pieces of a take decoded while it runs (transcribe_part): no better there.
_EDGE_S = 0.25          # so much stays before and behind the words
_EDGE_FRAME_S = 0.02
_EDGE_LEVEL = 0.015     # of the loudest 0.2 s: a soft first sound is louder than that


def edges(audio: np.ndarray) -> tuple:
    """(from, to): the samples of audio (float32, one dimension) that hold the words, with a little silence around them."""
    frame = int(_EDGE_FRAME_S * TARGET_SR)
    n = len(audio) // frame
    if n * _EDGE_FRAME_S <= 2 * _EDGE_S:
        return 0, len(audio)
    rms = np.sqrt((audio[:n * frame].reshape(n, frame).astype(np.float64) ** 2).mean(axis=1))
    loud = float(np.sort(rms)[-10:].mean())
    heard = np.flatnonzero(rms > max(_EDGE_LEVEL * loud, min(_FLOOR_RISE * float(np.percentile(rms, 10)), 0.2 * loud)))
    if loud <= 0 or not len(heard):
        return 0, len(audio)
    edge = int(_EDGE_S * TARGET_SR)
    return max(0, int(heard[0]) * frame - edge), min(len(audio), (int(heard[-1]) + 1) * frame + edge)


# Pauses: stretches that are quiet compared with the speech of the same
# recording. Measured with 35 s, 2 min and 5 min of dictation: pieces of about
# 15 s cut in such pauses decode with no more wrong words than one pass, and
# three recognizers side by side finish in under half the time.
_PAUSE_FRAME_S = 0.05
_PAUSE_MIN_S = 0.25
_PAUSE_LEVEL = 0.04     # of the 95th percentile of the frame levels
# With a steady noise in the room (a fan, a PC under load) the pauses are as
# loud as that noise: 20 dB below the voice, no frame at all fell under the
# share of the speech level above, and the live decoding (LiveTake) found no
# pause in two minutes. So there a frame counts as quiet up to _FLOOR_RISE
# times the room's own level (the 10th percentile), at most half the speech.
_FLOOR_RISE = 2.0


def _quiet(rms: np.ndarray, share: float, room: bool) -> np.ndarray:
    """Which frame levels are quiet: under share of the speech level, or with
    room, under the noise floor raised by _FLOOR_RISE."""
    speech = float(np.percentile(rms, 95))
    limit = share * speech
    if room:
        limit = max(limit, min(_FLOOR_RISE * float(np.percentile(rms, 10)), 0.5 * speech))
    return rms < limit


def pauses(audio: np.ndarray, room: bool = False) -> list:
    """Sample positions in the middle of every pause of at least _PAUSE_MIN_S.
    audio: float32 or int16, one dimension. room: measured against the
    noise of the room as well (_quiet)."""
    frame = int(_PAUSE_FRAME_S * TARGET_SR)
    n = len(audio) // frame
    if n < 2:
        return []
    frames = audio[:n * frame].astype(np.float32).reshape(n, frame)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    quiet = _quiet(rms, _PAUSE_LEVEL, room)
    need = int(round(_PAUSE_MIN_S / _PAUSE_FRAME_S))
    out, start = [], None
    for i in range(n + 1):
        q = i < n and bool(quiet[i])
        if q and start is None:
            start = i
        elif not q and start is not None:
            if i - start >= need:
                out.append((start + i) // 2 * frame)
            start = None
    return out


def split_at_pauses(audio: np.ndarray, target_s: float = 15.0, max_s: float = 45.0) -> list:
    """Pieces of about target_s, cut only where the speaker pauses. A piece
    grows up to max_s to reach a pause; where there is none it stays as long
    as it is (the caller cuts those by level)."""
    marks = pauses(audio)
    lo, want, hi, rest = (int(x * TARGET_SR) for x in (4.0, target_s, max_s, 3.0))
    pieces, last = [], 0
    while len(audio) - last > want * 1.4:
        near = [p for p in marks if last + lo < p <= last + hi and len(audio) - p > rest]
        if not near:
            later = [p for p in marks if p > last + hi and len(audio) - p > rest]
            if not later:
                break
            near = later[:1]
        cut = min(near, key=lambda p: abs(p - last - want))
        pieces.append(audio[last:cut])
        last = cut
    pieces.append(audio[last:])
    return pieces


_instance: Optional[LocalRecognizer] = None
_instance_lock = threading.Lock()


def get_recognizer(num_threads: int = DEFAULT_THREADS) -> LocalRecognizer:
    """Get or (re)create the process-wide singleton.

    sherpa-onnx does not let us change num_threads on an existing recognizer,
    so a thread-count change drops the old one and builds a fresh one, and so
    does a change of the model in use (select). The caller pays the ~0.8 s
    load cost only when the setting actually changes.
    """
    global _instance
    with _instance_lock:
        wants = _hinted and bool(MODELS[_current].get("hints"))
        if (_instance is None or _instance.num_threads != num_threads
                or getattr(_instance, "model", _current) != _current or wants and not getattr(_instance, "asked_hints", True)):
            _instance = LocalRecognizer(num_threads, hinted=wants)        # the model in use (select)
            _instance.asked_hints = wants
        return _instance


def preload(num_threads: int = DEFAULT_THREADS) -> LocalRecognizer:
    """Kick off the model load in the background so the first real decode is fast."""
    return get_recognizer(num_threads)


# ---------------------------------------------------------------------------
# Decoding while the person speaks (LiveTake). The take is decoded in
# pieces while it runs, keeping only each piece's own words
# (transcribe_part), each decoded with up to LIVE_CONTEXT_S of the audio
# before it and of what has been heard after it. The model hears a word by
# its sound and the words around it: measured against the real text of a
# 650 s voice-over cut into dictations of 90 s, decoded at once at the end
# 233 of 1407 words came out wrong; in pieces with 4 s around them 248,
# with 12 s 241, with 25 s 234. A piece ends in a pause: when the person
# stops for LIVE_PAUSE_S (from LIVE_SHOW_FROM_S on), all said up to there;
# when they go on without stopping, at the latest pause with LIVE_AHEAD_S
# heard after it once LIVE_PIECE_S wait; when no pause shows for
# LIVE_STALL_S, at the quietest spot. A piece is final once decoded: the
# text shown only ever grows, no word in it changes. Only its end mark (full
# stop, comma) waits for the next piece, which hears that word again with
# what follows it (with_end_of), and is left out of the text shown
# meanwhile. When the take ends only the rest is left.
LIVE_PIECE_S = 10.0
LIVE_CONTEXT_S = 25.0
LIVE_AHEAD_S = 4.0
LIVE_STALL_S = 20.0
LIVE_POLL_S = 0.4
LIVE_SHOW_FROM_S = 8.0
LIVE_PAUSE_S = 0.6
_QUIET_SHARE = 0.08    # a 50 ms frame below this share of the speech level is quiet


def next_cut(samples: np.ndarray) -> Optional[int]:
    """Where to end the next piece of a running take: the latest pause at
    least LIVE_PIECE_S in, with LIVE_AHEAD_S heard after it; with no pause
    for LIVE_STALL_S, the quietest spot there. None while there is neither.
    samples: float32, one dimension."""
    lo, edge = int(LIVE_PIECE_S * TARGET_SR), int(LIVE_AHEAD_S * TARGET_SR)
    if len(samples) < lo + edge:
        return None
    marks = [m for m in pauses(samples, room=True) if lo <= m <= len(samples) - edge]
    if marks:
        return marks[-1]
    if len(samples) < LIVE_STALL_S * TARGET_SR:
        return None
    win = int(_WIN_S * TARGET_SR)
    span = samples[lo:len(samples) - edge]
    n_win = len(span) // win
    energy = (span[:n_win * win].astype(np.float32).reshape(n_win, win) ** 2).mean(axis=1)
    return lo + int(energy.argmin()) * win + win // 2


def trailing_quiet_s(samples: np.ndarray) -> float:
    """How long the take has been quiet at its end, in seconds, measured
    against the speech and the room of its last 30 s. samples: float32,
    one dimension."""
    frame = int(_PAUSE_FRAME_S * TARGET_SR)
    recent = samples[-int(30 * TARGET_SR):]
    n = len(recent) // frame
    if n < 2:
        return 0.0
    frames = recent[len(recent) - n * frame:].astype(np.float32).reshape(n, frame)
    quiet = _quiet(np.sqrt((frames ** 2).mean(axis=1)), _QUIET_SHARE, room=True)
    k = 0
    while k < n and quiet[n - 1 - k]:
        k += 1
    return k * _PAUSE_FRAME_S


class LiveTake:
    """Decodes a running take piece by piece on rec, on a thread of its own.
    read() returns the take's audio so far (int16, growing at the end) or
    None; on_text(text) gets all decoded so far, from that thread, each time
    a piece is done; each text begins with the one before. finish() returns
    the text of the whole take, or None: then the caller decodes the take as
    ever (a short take, or decoding failed)."""

    def __init__(self, read: Callable[[], Optional[np.ndarray]], rec: LocalRecognizer,
                 on_text: Optional[Callable[[str], None]] = None):
        self._read, self._rec, self._on_text = read, rec, on_text
        self._stopped = False
        self._failed = False
        self._claimed = 0            # samples whose words are in _texts
        self._texts: list = []
        self._sent = ""
        self.cuts: list = []         # where each piece ended (samples)
        self._busy = threading.Lock()   # one decode at a time; finish() waits for a running one
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-take")
        self._thread.start()

    @property
    def pieces(self) -> int:
        return len(self._texts)

    def _run(self) -> None:
        heard = False
        started = time.monotonic()
        while not self._wake.wait(LIVE_POLL_S):
            audio = self._read()
            if audio is None or not len(audio):
                if heard or time.monotonic() - started > 3.0:
                    return                 # the take is over (or never began), though nobody said so
                continue
            heard = True
            if not self._rec.is_ready():
                continue
            samples = audio.reshape(-1).astype(np.float32) / 32768.0
            with self._busy:
                if self._stopped:
                    return
                try:
                    self._step(samples)
                except Exception:
                    core.log.exception("decoding during the take failed")
                    self._failed = True
                    return

    def _step(self, samples: np.ndarray) -> None:
        """Decode the next piece if one is due, and pass on all text so far."""
        cut = self._cut(samples)
        if cut is None:
            return
        self._commit(samples, cut)
        if self._on_text is None or not self._texts or self._stopped:
            return
        text = " ".join([*self._texts[:-1], without_end_mark(self._texts[-1])])
        if text != self._sent:            # a piece of silence or noise: nothing new to show
            self._sent = text
            self._on_text(text)

    def _cut(self, samples: np.ndarray) -> Optional[int]:
        """Where the next piece ends, or None: in the middle of a pause the
        person has made for LIVE_PAUSE_S (from LIVE_SHOW_FROM_S on), or at
        next_cut while they go on without one."""
        n = len(samples)
        if n >= LIVE_SHOW_FROM_S * TARGET_SR:
            quiet = int(trailing_quiet_s(samples) * TARGET_SR)
            if quiet >= LIVE_PAUSE_S * TARGET_SR:
                # Nothing said since the last piece ended: no piece.
                return n - quiet // 2 if n - quiet > self._claimed else None
        cut = next_cut(samples[self._claimed:])
        return None if cut is None else self._claimed + cut

    def _commit(self, samples: np.ndarray, end: int) -> None:
        """Decode the words from the end of the last piece to end, for good;
        the word before them, heard again, sets the last piece's end mark."""
        ctx = int(LIVE_CONTEXT_S * TARGET_SR)
        start = self._claimed
        lo, hi = max(0, start - ctx), min(len(samples), end + ctx)
        said = " ".join(self._texts).split()[-4:]
        before, text = self._rec.transcribe_part(samples[lo:hi], start - lo, end - lo, said)
        if before and self._texts:
            self._texts[-1] = with_end_of(self._texts[-1], before)
        if text:
            self._texts.append(text)
        self._claimed = end
        self.cuts.append(end)

    def cancel(self) -> None:
        """The take is over or thrown away: decode nothing more."""
        self._stopped = True
        self._wake.set()

    def finish(self, audio: np.ndarray) -> Optional[str]:
        """The text of the whole take (audio: all of it, int16): the pieces
        decoded while it ran, and the rest decoded now. None when nothing was
        decoded during the take, or decoding failed."""
        self.cancel()
        with self._busy:             # a piece still being decoded
            pass
        start = self._claimed
        if self._failed or not start:
            return None
        samples = audio.reshape(-1)
        if len(samples) - start + LIVE_CONTEXT_S * TARGET_SR > MAX_CHUNK_S * TARGET_SR:
            tail = self._rec.transcribe(samples[start:])     # too long with its context: in pieces
            return " ".join(t for t in [*self._texts, tail] if t)
        if len(samples) > start:
            self._commit(samples.astype(np.float32) / 32768.0, len(samples))
        return " ".join(self._texts)
