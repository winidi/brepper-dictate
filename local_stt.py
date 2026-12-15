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
from i18n import tr

# huggingface_hub warns on Windows that its cache cannot use symlinks; we
# download straight into MODEL_DIR, so the cache layout does not matter.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
# Its progress bars go nowhere useful: the GUI watches the folder instead,
# and under pythonw.exe there is no console to draw them on (issue #20).
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
# The hub gives up after 10 s without data by default, which a slow link exceeds.
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")

# Each revision is pinned, so users always get the exact bits we tested against.
MODELS = {
    "parakeet-primeline-int8": {
        "dir": "parakeet-primeline-onnx",
        "repo": "flozen1981/parakeet-primeline-onnx",
        "revision": "d548e25b9bfe559aa274f361892dc4ed5d64743a",
        "files": ["encoder.int8.onnx",
                  "encoder.int8.onnx.data",   # the 621 MB weight blob — MUST be next to encoder.int8.onnx
                  "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"],
        "bytes": 650_000_000,     # for the progress bar when the hub cannot be asked for the sizes
    },
    "parakeet-tdt-0.6b-v3-int8": {
        "dir": "parakeet-tdt-0.6b-v3-int8",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        "revision": "ed5d745623472f97cfc2e6c2916ee248798fc5a8",
        "files": ["encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"],
        "bytes": 671_000_000,
    },
    # English only. Measured 2026-12-08 on 73 LibriSpeech clips (8 min, Ryzen
    # 9950X, 4 threads): v3 3.9 % wrong words, 30 s of speech in 1.9 s; v2
    # 3.1 %, just as fast; 110M 4.1 %, 30 s in 0.8 s. The 110M comes in fp32
    # only (its int8 package is empty).
    "parakeet-tdt-0.6b-v2-int8": {
        "dir": "parakeet-tdt-0.6b-v2-int8",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
        "revision": "84b478d541cdbf0c296a7ab5f1e20a6f8f998114",
        "files": ["encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"],
        "bytes": 661_300_000,
    },
    "parakeet-tdt-110m-en": {
        "dir": "parakeet-tdt-110m-en",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet_tdt_transducer_110m-en-36000",
        "revision": "e9bea5a06247dc3f55319ff23d34b0328f2f5ddf",
        "files": ["encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt"],
        "bytes": 477_400_000,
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
    global _current, MODEL_DIR, MODEL_REPO, MODEL_REVISION, MODEL_FILES, MODEL_BYTES
    _current = model if model in MODELS else DEFAULT_MODEL
    m = MODELS[_current]
    MODEL_DIR = model_dir(_current)
    MODEL_REPO, MODEL_REVISION, MODEL_FILES, MODEL_BYTES = m["repo"], m["revision"], m["files"], m["bytes"]
    return _current


_current = DEFAULT_MODEL
MODEL_DIR = MODEL_REPO = MODEL_REVISION = MODEL_FILES = MODEL_BYTES = None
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
    return int(round(MODELS[_known(model)]["bytes"] / 1e6, -1))


def model_installed(model: str = "") -> bool:
    model = _known(model)
    return all((model_dir(model) / f).exists() for f in MODELS[model]["files"])


def model_size_bytes(model: str = "") -> int:
    """Total size of the model files, from the hub; its "bytes" when offline."""
    m = MODELS[_known(model)]
    try:
        from huggingface_hub import HfApi
        infos = HfApi().get_paths_info(m["repo"], m["files"], revision=m["revision"])
        total = sum(getattr(i, "size", 0) or 0 for i in infos)
        return total or m["bytes"]
    except Exception:
        return m["bytes"]


def download_model(progress_cb: Optional[Callable[[str], None]] = None,
                   fraction_cb: Optional[Callable[[Optional[float]], None]] = None, model: str = "") -> None:
    """Download the pinned revision of the model ("" the one in use) from
    HuggingFace into its folder.

    Blocks. Raises RuntimeError on failure. `progress_cb(msg)` gets status
    lines with bytes, speed and time left; `fraction_cb(0..1 or None)` feeds a
    progress bar.
    """
    try:
        from huggingface_hub import snapshot_download
    except ImportError as e:
        raise RuntimeError(
            "huggingface_hub is not installed — run: pip install huggingface_hub"
        ) from e
    model = _known(model)
    m, folder = MODELS[model], model_dir(model)
    folder.mkdir(parents=True, exist_ok=True)
    if progress_cb:
        progress_cb(tr("Downloading model (~{mb} MB, one-time) ...", mb=download_mb(model)))
    meter = core.ProgressMeter(tr("Model"), progress_cb, fraction_cb)
    core.run_watching_folder(
        lambda: snapshot_download(
            repo_id=m["repo"],
            revision=m["revision"],
            local_dir=str(folder),
            allow_patterns=m["files"],
            etag_timeout=60,
        ),
        folder, model_size_bytes(model), meter,
    )
    if progress_cb:
        progress_cb(tr("Model downloaded."))


class LocalRecognizer:
    """Wraps sherpa_onnx.OfflineRecognizer with async load + warmup + decode lock."""

    def __init__(self, num_threads: int, model: str = ""):
        self.num_threads = num_threads
        self.model = _known(model)
        self._recognizer = None
        self._decode_lock = threading.Lock()
        self._ready = threading.Event()
        self._load_error: Optional[Exception] = None
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            import sherpa_onnx
            folder = model_dir(self.model)
            rec = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=str(folder / model_file("encoder", self.model)),
                decoder=str(folder / model_file("decoder", self.model)),
                joiner=str(folder / model_file("joiner", self.model)),
                tokens=str(folder / "tokens.txt"),
                model_type="nemo_transducer",
                num_threads=self.num_threads,
                decoding_method="greedy_search",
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

    def transcribe(self, audio: np.ndarray) -> str:
        """Take int16 mono 16 kHz audio (shape (N,) or (N, 1)), return text."""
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
                text = self._decode(chunk)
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

    def _decode(self, chunk: np.ndarray) -> str:
        return self._result(chunk).text.strip()

    def _result(self, chunk: np.ndarray):
        # Quiet input (speech around -45 dBFS, peak ~0.03) comes back empty
        # as a whole; the same audio raised to a peak of 0.5 decodes in full.
        peak = float(np.abs(chunk).max()) if len(chunk) else 0.0
        if 0.0 < peak < TARGET_PEAK:
            chunk = chunk * min(TARGET_PEAK / peak, MAX_GAIN)
        s = self._recognizer.create_stream()
        s.accept_waveform(TARGET_SR, chunk)
        self._recognizer.decode_stream(s)
        return s.result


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
        if (_instance is None or _instance.num_threads != num_threads
                or getattr(_instance, "model", _current) != _current):
            _instance = LocalRecognizer(num_threads)        # the model in use (select)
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
