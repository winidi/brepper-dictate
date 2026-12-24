"""A live session: switch it on once and just talk. Off until the person starts it.

    session = LiveSession(cfg, host)
    session.start()                 # "Gespräch": everything said is meant for Brepper; ends by itself
    session.start(always=True)      # "always ready": only what holds the name "Brepper" counts
    session.start(True, itself=True)    # ... and what live_sense.py is certain was an order to the computer
    session.stop()

Two threads. The ear reads the microphone, holds the last second in
memory and cuts what it hears into sentences: a voice detector (Silero) says
when somebody speaks; 0.3 s after the last word the sentence is recognised,
0.6 s after it is taken, 1.6 s when it ends in a word no sentence ends in
("öffne bitte mal den"). So the words are there when the pause is over. The
other thread sorts the sentence (live_words.py, live_judge.py) and has it
carried out by the host, one after the other; "stop" does not wait in that line.

What must stay true:
- Sound is only in memory. A sentence is let go once it is recognised; nothing
  of a session is ever written to a file, whatever core.keep_failed_audio or
  DICTATE_KEEP_TAKES say. The words are never logged, only how many.
- "Always ready": what does not hold the name is dropped at once and shown
  nowhere. A long stretch of talk (a television) is looked through for the
  name every three seconds, and what was looked through is let go ten seconds
  later (KEEP_S) or when the talk ends.
- A voice in the background never stops, so it is told from the person by how
  loud it is: who begins to speak clearly louder begins a sentence of their own, and it
  ends when only the background is left (Ear).
- "Decides itself": the same holds for every sentence live_sense.py does not
  take for the computer's. It may ask a model on this computer or in the own
  network about a sentence that sounds like an order; nothing else leaves the
  session, and what others said is not kept to judge the next sentence by.
- While the microphone is open the host shows a sign (live_ui.Pill).
- The dictation with the hotkey goes first: as long as it records, the session
  lets everything it hears go by.

No Qt. The host's methods are called from the session's threads.
"""
import collections
import queue
import re
import sys
import threading
import time
import wave
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

import core
import live_name
import live_words
from i18n import language, tr
from live_words import Heard, Moment

RATE = 16000
BLOCK = 512                     # samples in a block: what the voice detector looks at, 32 ms
BEFORE_S = 1.0                  # sound kept from before the voice was noticed: 0.15 to 0.43 s late near by, a whole word from three metres
LATE_S = 0.5                    # ... and so long before it the sentence is taken to have begun
HANG_S = 0.1                    # so long the detector itself waits before it says "quiet"
DRAFT_S = 0.3                   # recognise after so much quiet, in case that was all
END_S = 0.6                     # ... and take it after so much
OPEN_S = 1.6                    # when the last word is one that something follows
LONGEST_S = 28.0                # a sentence without a pause is cut here, at its quietest place
LEAST_S = 0.2                   # less voice than this is a cough or a key
ORDER_S = 12.0                  # decides itself: without the name, nobody orders a computer about for longer than this in one breath
OFFER_S = 8.0                   # "Öffne den Rechner?" waits so long for a click or a yes
READ_S = 0.8                    # nobody has read it sooner: a "yes" that begins before was somebody else's answer (counted from a piece's start, a little before the voice)
PEEK_S = 3.0                    # always ready: talk that goes on is looked through for the name in pieces of so much
OVERLAP_S = 1.0                 # ... which overlap so far: the name is not cut in two, and what was said right before it is known
SMOOTH = 6                      # blocks (0.2 s) over which it is measured how loud somebody speaks
LOUDER_DB = 7.0                 # so much louder than the voice before: somebody nearer begins to speak
APART_DB = 5.0                  # so much quieter than the person: a voice in the background
RISES = 4                       # ... for so many blocks
LOUDER_WITHIN_S = 1.0           # ... within so long after their first word, which may have been quieter
BEFORE_RISE_S = 0.35            # what they begin with is quieter than that and belongs to it
BACK_S = 10.0                   # so long it is known how loud the voices in the background were
ABOVE_BACK_DB = 2.0, 4.0        # not louder than this above them: it is one of them that speaks. Then so much louder: the person goes on
FADE_S = 0.3                    # so much of them is still heard, softer and softer, after the last word of the person
KEEP_S = 10.0                   # ... and so much of it is kept for "show me the pictures from last summer, Brepper"
ADDRESSED_S = 8.0               # after the name, or after something Brepper did: so long the name may be missing (always
                                # ready: only when nothing but the name was said, and only for the next sentence)
JOIN_S = 6.0                    # half a sentence ("öffne bitte mal den") waits so long for its other half, undone
FIX_S = 25.0                    # so long "no, that was a note" means the sentence before
SHORT_S = 2.0                   # a sound this short is a word or two (with the quiet around it)
SECOND_S = 4.0                  # ... and up to here it is worth a second try when no words came
YES_S = 15.0                    # so long after a question of Brepper's a "yes" counts without the name
DICTATE_S = 60.0                # "dictation" ends by itself after so much silence
AFTER_VOICE_S = 0.25            # the room still sounds after Brepper's own voice
AFTER_DICTATION_S = 0.4
NO_SOUND_S = 3.0                # the microphone delivers no blocks at all: opened again
SILENT_S = 15.0                 # only zeros: it is switched off somewhere
NAME = "Brepper", 2.0           # what the recognition is told to expect, and how much that weighs
STATES = ("off", "listening", "hearing", "thinking", "doing", "speaking", "paused", "held")


@dataclass(frozen=True)
class Where:
    """The place the person was at when they began to speak."""
    field: bool | None = None       # a text field has the keyboard; None: nobody knows
    app: str = ""                   # the program, as core.is_terminal and the model know it
    title: str = ""                 # the title of its window
    window: object = None           # the window's handle
    url: str = ""                   # the page, when it is a browser
    secret: bool = False            # a password field has the keyboard: nothing is written there


@dataclass(frozen=True)
class Deed:
    """What became of a sentence."""
    ok: bool = True
    text: str = ""                  # one short sentence for the person ("Noted.")
    undo: object = None             # takes it back: undo() -> bool; None: it cannot be
    running: bool = False           # it goes on in a window of its own; session.finished() ends it
    asks: bool = False              # text is a question: "yes" does it, "no" does not
    offer: bool = False             # ... which nobody asked for: small, without a sound, and gone after OFFER_S


@dataclass(frozen=True)
class Entry:
    """One sentence with what was made of it: for the sign and for "no, that was a note"."""
    heard: Heard
    where: Where = Where()
    deed: Deed = None               # None: not done yet, or nothing was to do
    undone: bool = False
    serial: int = 0
    at: float = 0.0


@dataclass
class Offer:
    """"Öffne den Rechner?": what a yes does. A click always counts, and a yes with the name; a bare one only as the very
    next thing that is said, and not when people are talking: there "ja" is what the other one answers (open)."""
    heard: Heard
    where: Where
    shown: float
    open: bool = True


class Host:
    """What the session needs from the program around it. This one does
    nothing; the program and the tests fill it in."""

    def busy(self) -> bool:
        """Does the hotkey dictation record right now?"""
        return False

    def locked(self) -> bool:
        return False

    def front(self):
        """The window in front, at once (called when somebody begins to speak)."""
        return None

    def where(self, front=None) -> Where:
        """The place, looked at closely (may take half a second)."""
        return Where()

    def question(self) -> bool:
        """Does Brepper wait for a yes or no?"""
        return False

    def answer(self, yes, text) -> Deed:
        return Deed(False)

    def refuses(self, text) -> bool:
        """Is it a no to what "Do it" asks, with what to do instead ("no, to Tom")?"""
        return False

    def do(self, heard, where) -> Deed:
        """Carries out one of live_words.ACTS."""
        return Deed(False)

    def interrupt(self):
        """Stop: what is running and what is spoken ends."""

    def hush(self):
        """Only the voice ends: the person speaks."""

    def speaking(self) -> bool:
        return False

    def working(self) -> bool:
        return False

    def echo(self, words) -> bool:
        """Is this what Brepper itself said aloud a moment ago?"""
        return False

    def outside(self, heard) -> bool:
        """Would carrying this out send the words to a model outside the person's own network?"""
        return False

    def shows(self, words, front):
        """Is there something in the window in front that bears the name of what the words want clicked? None: nobody knows."""
        return None


# ================================================================ the microphone
def voice_file(name="silero_vad.onnx") -> Path:
    here = Path(__file__).resolve().parent
    return next((p for p in (Path(b) / "voice" / name for b in (here, getattr(sys, "_MEIPASS", here)))
                 if p.is_file()), here / "voice" / name)


class Voice:
    """Is somebody speaking? Silero VAD v6.3 through sherpa-onnx, 3 to 5 ms for a second of sound."""

    def __init__(self, path=None):
        import sherpa_onnx
        path = Path(path or voice_file())
        if not path.is_file():
            raise RuntimeError(tr("A file of the live session is missing ({name}). Install Brepper again.", name=path.name))
        c = sherpa_onnx.VadModelConfig()
        c.sample_rate, c.num_threads = RATE, 1
        s = c.silero_vad
        s.model, s.threshold, s.window_size = str(path), 0.5, BLOCK
        s.min_speech_duration, s.min_silence_duration, s.max_speech_duration = 0.1, HANG_S, 3600.0
        self._model = sherpa_onnx.VadModel.create(c)
        self._size = self._model.window_size()
        self._tail = np.zeros(self._size, np.float32)

    def __call__(self, block) -> bool:
        """One block of BLOCK samples (int16) after the other."""
        self._tail = np.concatenate([self._tail, block.astype(np.float32) / 32768.0])[-self._size:]
        return bool(self._model.is_speech(self._tail))

    def reset(self):
        self._model.reset()
        self._tail[:] = 0


class Microphone:
    """The session's own stream: the callback only puts the block into a
    queue. core.Recorder keeps every block until the end, which would make a
    recording out of an open session."""

    def __init__(self):
        self.blocks = queue.SimpleQueue()
        self._stream = self._closing = None

    def open(self):
        import sounddevice as sd
        if self._closing is not None:
            self._closing.join(3.0)             # one after the other: PortAudio does not like both at once
            self._closing = None
        blocks = self.blocks = queue.SimpleQueue()

        def heard(data, _n, _time, _status):
            if blocks.qsize() < LONGEST_S * RATE / BLOCK:       # nobody reads: more than that is not kept
                blocks.put(data[:, 0].copy())
        stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK, callback=heard)
        stream.start()
        self._stream = stream

    def read(self, timeout=0.5):
        """The next block, or None when none came."""
        try:
            return self.blocks.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        """At once for whoever calls; the device itself takes up to half a second."""
        stream, self._stream = self._stream, None
        self.blocks = queue.SimpleQueue()       # what was not looked at yet is gone
        if stream is None:
            return

        def shut():
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001 — a microphone that was pulled out
                core.log.exception("live: closing the microphone")
        self._closing = threading.Thread(target=shut, name="live-close", daemon=True)
        self._closing.start()


# ================================================================ cutting it into sentences
@dataclass
class Piece:
    """A stretch of speech, still growing or done."""
    start: float                    # seconds on the ear's clock (the sound itself)
    blocks: list = field(default_factory=list)
    voiced: int = 0                 # blocks with a voice in it
    quiet_at: float = 0.0           # when the voice ended; 0: it still speaks
    version: int = 0                # goes up whenever the voice comes back
    draft: tuple = ()               # (version, words, seconds of quiet that end it)
    asked: int = -1                 # the version whose words were asked for
    called: bool = False            # one of the times it was looked at, the name was in it for certain
    other: bool = False             # ... and without being told the name, the recognition hears another one ("Pepper")
    alone: str = ""                 # "Brepper." was all of it when it was looked at first
    lost: bool = False              # ... and all of it together holds no name: the two looks do not agree, so it is asked back
    named: bool = False             # heard to its end: the name is in it, or Brepper waits for just that
    looked: int = 0                 # blocks that were looked through for the name, and so many hold none (free)
    free: int = 0
    gone: int = 0                   # blocks let go at the beginning
    skip: bool = False              # nothing for Brepper: only its end is waited for
    most: float = 0.0               # longer than so many seconds it is not for Brepper either; 0: no limit
    loud: float = -99.0             # dB of its loud parts, once it is finished
    plays: str = ""                 # the program that was heard when it began (live_around.py)
    front: object = None
    where: object = None
    levels: list = field(default_factory=list)      # how loud it was, block by block, smoothed (dB)
    rises: int = 0                  # blocks in a row that are clearly louder than all of it before
    ends: int = 0                   # its voice ended with so many blocks, and since then only the background speaks

    def sound(self):
        blocks = self.blocks
        if self.ends:                   # what the background says after it fades out: a word cut off hard is misheard, and one quiet at its end is not lost
            n = min(round(FADE_S * RATE / BLOCK), len(blocks) - self.ends)
            blocks = blocks[:self.ends] + [(b * (1 - (i + 1) / (n + 1))).astype(np.int16) for i, b in enumerate(blocks[self.ends:self.ends + n])] + [np.zeros(BLOCK, np.int16)] * n
        return np.concatenate(blocks) if blocks else np.zeros(0, np.int16)

    def new(self) -> int:
        """The sample in sound() where that begins which was not looked through for the name yet."""
        return 0 if self.named else max(0, self.free - round(OVERLAP_S * RATE / BLOCK) - self.gone) * BLOCK

    @property
    def speaks(self) -> float:
        """How loud its voice is: nine in ten blocks of the last seconds are quieter."""
        return _loud(self.levels[-190:])


class Ear:
    """Blocks in, sentences out; the clock is the sound itself, so it does
    not matter how late a block is looked at. on_words(piece, version, sound, new)
    wants the words of a piece (what lies before the sample "new" was looked through and
    holds no name), on_piece(piece, words) hands over a finished one."""

    def __init__(self, voice, on_words, on_piece, on_begin=None, on_peek=None, on_talk=None):
        self.voice, self.on_words, self.on_piece = voice, on_words, on_piece
        self.on_begin, self.on_peek = on_begin, on_peek
        self.on_talk = on_talk          # somebody spoke, and it is not worth a word: on_talk(piece)
        self.before = collections.deque(maxlen=int(BEFORE_S * RATE / BLOCK) + 1)
        self.now = 0.0
        self.piece = None
        self.level = 0.0                # 0 to 1, for the sign
        self._powers = collections.deque(maxlen=SMOOTH)
        self._voices = collections.deque(maxlen=12)     # (when, dB) of the last pieces: how loud the voices in the background are

    def clear(self):
        """Forget what was heard so far (a pause, the dictation, Brepper's own voice)."""
        self.piece = None
        self.before.clear()
        self.voice.reset()
        self.level = 0.0

    def feed(self, block):
        self.now += len(block) / RATE
        voice = self.voice(block)
        peak = float(np.abs(block.astype(np.int32)).max()) / 32768.0 if len(block) else 0.0
        self.level = max(peak, self.level * 0.8)
        self._powers.append(float((block.astype(np.float32) ** 2).mean()) if len(block) else 0.0)
        db = 10 * float(np.log10(max(sum(self._powers) / len(self._powers), 1.0))) - 90.3
        p = self.piece
        if p is None:
            self.before.append(block)
            if voice:
                p = self.piece = Piece(self.now - min(LATE_S, len(self.before) * BLOCK / RATE), list(self.before), 1)
                self.before.clear()
                if self.on_begin:
                    self.on_begin(p)
            return
        if voice and self._nearer(p, db):
            return self._begins_anew(p, block)
        if voice and db < self._floor(p):
            voice, p.ends = False, p.ends or max(1, len(p.blocks) - SMOOTH + 2)     # only the background speaks
        elif voice:
            p.ends = 0
        p.levels.append(db)
        if len(p.levels) > 1000:
            del p.levels[:500]              # a television goes on for hours
        if not p.skip:
            p.blocks.append(block)
            more = p.new() // BLOCK - round(KEEP_S * RATE / BLOCK)
            if more > 0:
                del p.blocks[:more]
                p.ends = max(1, p.ends - more) if p.ends else 0
                p.start, p.gone = p.start + more * BLOCK / RATE, p.gone + more
        if voice:
            p.voiced += 1
            if p.quiet_at:
                p.quiet_at, p.version = 0.0, p.version + 1
            length = len(p.blocks) * BLOCK / RATE
            if self.on_peek and not p.named and p.gone + len(p.blocks) - p.looked >= PEEK_S * RATE / BLOCK:
                p.looked = p.gone + len(p.blocks)
                self.on_peek(p, p.sound()[p.new():])
            elif length >= LONGEST_S:
                self._cut(p)
            return
        if not p.quiet_at:
            p.quiet_at = self.now - HANG_S
        quiet = self.now - p.quiet_at
        if p.skip:
            if quiet >= END_S:
                self._end(None)
            return
        if p.voiced * BLOCK / RATE < LEAST_S:
            if quiet >= END_S:
                self._end(None)
        elif quiet >= DRAFT_S and p.asked != p.version:
            p.asked = p.version
            self.on_words(p, p.version, p.sound(), p.new())
        elif p.draft and p.draft[0] == p.version and quiet >= p.draft[2]:
            self._end(p.draft[1])
        elif quiet >= 12.0:
            self._end(None)                # its words never came

    # ------------------------------------------------------------------ one voice louder than the other
    def _nearer(self, p, db) -> bool:
        """Does somebody begin to speak who is clearly louder than all that this piece held so far?"""
        p.rises = p.rises + 1 if len(p.levels) * BLOCK / RATE >= 1.0 and db > self._was(p) + LOUDER_DB else 0
        return p.rises >= RISES

    @staticmethod
    def _was(p) -> float:
        """How loud the voice of this piece was until a second ago: whoever began since then does not count yet."""
        n = round(LOUDER_WITHIN_S * RATE / BLOCK)
        return _loud(p.levels[-190:-n] if len(p.levels) >= 2 * n else p.levels)

    def _floor(self, p) -> float:
        """Quieter than this it is not the voice of this piece but one in the background, if there was one lately."""
        speaks = p.speaks
        back = [v for at, v in self._voices if self.now - at < BACK_S and v < speaks - APART_DB]
        return min(max(back) + ABOVE_BACK_DB[p.ends > 0], (max(back) + speaks) / 2) if back and p.voiced >= RISES else -200.0

    def _begins_anew(self, p, block):
        """The louder voice gets a piece of its own; what the other one said ends there."""
        p.blocks.append(block)
        was, last = self._was(p), p.levels[-round(LOUDER_WITHIN_S * RATE / BLOCK):]
        began = next((len(last) - i for i, v in enumerate(last) if v > was + LOUDER_DB / 2 and i), RISES)     # they are louder since then
        n = min(len(p.blocks), max(RISES, began) + round(BEFORE_RISE_S * RATE / BLOCK))
        rest = p.blocks[-n:]
        self._voices.append((self.now, was))
        first, first.blocks = p, p.blocks[:-n]
        self.piece = Piece(self.now - n * BLOCK / RATE, rest, RISES)
        if self.on_begin:
            self.on_begin(self.piece)
        if first.skip or first.voiced * BLOCK / RATE < LEAST_S or first.free and not first.named:
            if self.on_talk:
                first.quiet_at, first.loud = self.now, loudness(first.blocks)
                self.on_talk(first)
            return
        first.asked, first.quiet_at, first.loud = -2, self.now, loudness(first.blocks)
        self.on_words(first, -1, first.sound(), first.new())

    def _end(self, words):
        p, self.piece = self.piece, None
        self.before.clear()
        quiet = round((self.now - p.quiet_at) * RATE / BLOCK) if p.quiet_at else 0
        self.before.extend(p.blocks[-min(quiet, self.before.maxlen):] if p.blocks and quiet else ())       # the next one may begin right away
        p.loud = loudness(p.blocks)
        if p.levels:
            self._voices.append((self.now, p.speaks))
        p.blocks = []
        if words is not None:
            self.on_piece(p, words)
        elif self.on_talk and p.voiced * BLOCK / RATE >= LEAST_S:
            self.on_talk(p)

    def _cut(self, p):
        """Nobody pauses: the piece ends at its quietest place in the last five seconds, the rest begins the next one."""
        n = int(5 * RATE / BLOCK)
        loud = [float(np.abs(b.astype(np.int32)).mean()) for b in p.blocks[-n:]]
        at = len(p.blocks) - n + min(range(len(loud)), key=lambda i: sum(loud[max(0, i - 2):i + 3]) / len(loud[max(0, i - 2):i + 3]))
        rest = p.blocks[at:]
        first = Piece(p.start, p.blocks[:at], p.voiced, version=p.version, front=p.front, where=p.where, gone=p.gone, free=p.free, named=p.named)
        first.asked, first.quiet_at = -2, self.now                                # handed over as soon as its words are there
        self.piece = Piece(self.now - len(rest) * BLOCK / RATE, rest, max(1, len(rest)), front=p.front, where=p.where, levels=p.levels[-len(rest):])
        self.on_words(first, -1, first.sound(), first.new())


def _loud(levels) -> float:
    return sorted(levels)[int(len(levels) * 0.9)] if levels else -99.0


def loudness(blocks) -> float:
    """dB of the loud parts of a piece (nine in ten blocks are quieter)."""
    if not blocks:
        return -99.0
    each = sorted(float(np.sqrt((b.astype(np.float32) ** 2).mean())) for b in blocks)
    return 20 * float(np.log10(max(each[int(len(each) * 0.9)], 1.0) / 32768))


# ================================================================ the session
class LiveSession:
    """on_state(state), on_entry(Entry): called from the session's threads.
    source: anything with open(), read() and close() (the tests give blocks of
    their own); recognise(int16) -> words; threads=False: everything happens
    in feed(), in order (tests)."""

    def __init__(self, cfg, host=None, on_state=None, on_entry=None, source=None, voice=None, recognise=None, judge=None,
                 clock=time.monotonic, threads=True, sense=None):
        self.cfg, self.host = cfg, host or Host()
        self.on_state, self.on_entry = on_state or (lambda s: None), on_entry or (lambda e: None)
        self._source, self._voice, self._recognise = source, voice, recognise
        self.judge, self.sense = judge, sense       # sense: live_sense.Sense, for "decides itself"
        self.clock, self._threads = clock, threads
        self.state, self.always, self.error, self.ended = "off", False, "", ""
        self.ear = None
        self.itself = False                 # always: live_sense.py may take a sentence for Brepper's without the name
        self.call = ""                      # a program uses the microphone: only the name counts
        self._offer = None                  # an Offer that waits for a yes
        self._talk_at = self._led_at = -1e9     # when somebody spoke last to somebody else, and to Brepper
        self.last = None                    # the Entry before, for corrections
        self.dictating = False              # "dictation" switched on by voice
        self.silent = False                 # the microphone is there, but gives no sound
        self._recent = collections.deque(maxlen=2)
        self._half = "", 0.0                # the first half of a sentence, and when it ended
        self._serial = 0
        self._addressed = self._heard_at = self._voice_end = self._no_sound = self._zeros = self._asked = 0.0
        self._dictating_in = None           # the window the dictation goes to
        self._open = threading.Event()      # the session runs
        self._pause = threading.Event()
        self._held = False
        self._words = queue.SimpleQueue()   # for the words thread
        self._deeds = queue.SimpleQueue()   # finished sentences, in order
        self._round = 0                     # "stop" raises it: sentences from before it are dropped
        self._running = 0                   # tasks that go on in a window of their own
        self._lock = threading.RLock()
        self._workers = []
        self.times = {}                     # the last sentence: when the voice ended, the words, the sorting and the deed were there

    # ------------------------------------------------------------------ on and off
    @property
    def on(self) -> bool:
        return self._open.is_set()

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    @property
    def level(self) -> float:
        return self.ear.level if self.ear is not None and self.state in ("listening", "hearing") else 0.0

    def start(self, always=False, itself=False) -> bool:
        """Opens the microphone. False: it could not, .error says why. Takes a second when the model is loaded for it."""
        with self._lock:
            itself = bool(always and itself and self.sense is not None)
            if self.on:
                self.always, self.itself = always, itself
                self.resume()
                return True
            self.error = self.ended = ""
            self.always, self.itself = always, itself
            try:
                self._voice = self._voice or Voice()
                self._recognise = self._recognise or recogniser(self.cfg)
                self._source = self._source or Microphone()
                self._source.open()
            except Exception as e:  # noqa: BLE001 — said to the person
                core.log.exception("live: could not start")
                self.error = str(e) if isinstance(e, RuntimeError) else tr("Microphone: {err}", err=e)
                return False
            self.ear = Ear(self._voice, self._want_words, self._piece, self._begin, self._peek, self._talked)
            self._voice.reset()
            self.last, self.dictating, self.silent, self._held = None, False, False, False
            self._recent.clear()
            self._half = "", 0.0
            self._running = 0
            self._offer, self.call, self._talk_at, self._led_at = None, "", -1e9, -1e9
            now = self.clock()
            self._addressed = self._voice_end = self._asked = 0.0
            self._heard_at = self._no_sound = self._zeros = now
            self._words, self._deeds = queue.SimpleQueue(), queue.SimpleQueue()
            self._pause.clear()
            self._open.set()
            core.log.info("live: on (%s)", "decides itself" if itself else "always ready" if always else "session")
            self._state("listening")
            if self._threads:
                self._workers = [threading.Thread(target=t, args=a, name=n, daemon=True) for t, a, n in (
                    (self._listen, (), "live-ear"), (self._serve, (self._words,), "live-words"), (self._serve, (self._deeds,), "live-deeds"))]
                for t in self._workers:
                    t.start()
            return True

    def stop(self, why=""):
        """Ends the session and closes the microphone. Any thread."""
        with self._lock:
            if not self.on:
                return
            self.ended = why
            self._open.clear()
            self._words.put(None)
            self._deeds.put(None)
        self._source.close()
        if self.ear is not None:
            self.ear.clear()
        self.last, self.dictating, self._half, self._offer = None, False, ("", 0.0), None
        self._recent.clear()
        core.log.info("live: off (%s)", why or "by hand")
        self._state("off")

    def pause(self):
        """The person's own pause: the microphone is closed until resume()."""
        with self._lock:
            if not self.on or self.paused:
                return
            self._pause.set()
            self.ear.clear()
            self._half, self._offer = ("", 0.0), None
        self._source.close()
        self._state("paused")

    def resume(self) -> bool:
        with self._lock:
            if not self.on or not self.paused:
                return self.on
            try:
                self._source.open()
            except Exception as e:  # noqa: BLE001
                core.log.exception("live: the microphone after a pause")
                self.error = tr("Microphone: {err}", err=e)
                self.stop("error")
                return False
            self._voice.reset()
            self._heard_at = self._no_sound = self._zeros = self.clock()
            self._pause.clear()
        self._state("listening")
        return True

    def interrupt(self):
        """Stop: whatever is waiting, running or spoken ends; the session goes on. Any thread."""
        with self._lock:
            self._round += 1
            self.dictating = False
            self._running = 0
        try:
            self.host.interrupt()
        except Exception:  # noqa: BLE001
            core.log.exception("live: interrupting")
        self._settle_state()

    def finished(self):
        """A task that ran in its own window is over (Deed.running)."""
        with self._lock:
            self._running = max(0, self._running - 1)
            if self._running == 0:
                self._address()                     # a word right after it is still meant for Brepper
        self._settle_state()

    def asked(self):
        """Brepper asks something: for a while a "yes" counts, also without the name."""
        self._asked = self.clock()
        self._address()
        self._settle_state()

    def spoke(self):
        """Brepper's own voice has ended (the live session's, or the one that reads answers aloud)."""
        self._voice_end = self.clock()
        self._settle_state()

    def _state(self, state):
        if not self.on and state != "off":
            return
        if state != self.state:
            self.state = state
            try:
                self.on_state(state)
            except Exception:  # noqa: BLE001
                core.log.exception("live: showing the state")

    def _settle_state(self):
        """What the sign says when nothing more important is going on."""
        if not self.on:
            return
        self._state("paused" if self.paused else "held" if self._held else "speaking" if self.host.speaking()
                    else "hearing" if self.ear.piece is not None and not (self.always and not self._near()) else
                    "doing" if self._running or self.host.working() else "listening")

    def _near(self) -> bool:
        """Was Brepper spoken to a moment ago?"""
        return bool(self._addressed) and self.clock() - self._addressed < ADDRESSED_S

    def _address(self, waits=False):
        """What comes next is meant for Brepper. Always ready, the room goes on
        talking after a command, so there only when the sentence was not all
        yet (waits): the name alone, or half of it."""
        self._addressed = self.clock() if waits or not self.always else 0.0

    def _dictates(self) -> bool:
        return self.dictating and self.clock() - self._heard_at <= DICTATE_S

    def _asks(self) -> bool:
        if not self.host.question() or self.clock() - self._asked > YES_S:
            return False
        guessed = self.itself and self.last is not None and self.last.heard.guessed
        return not guessed or self._talk_at < self._asked      # nobody may have wanted it: a "yes" in a talk is for somebody else

    def _expected(self, words) -> bool:
        """Does a sentence count without the name? In a session every one; always ready only when Brepper waits for just that."""
        if not self.always or self._near() or self._dictates():
            return True
        if self._asks() and (live_words.yes_or_no(words) is not None or self.host.refuses(words)):
            return True
        return self._only_us(words)

    def _who(self, words, heard=False, other=False) -> tuple:
        """Always ready, a sentence with the name in it: (live_name.Call, "to": it is for Brepper; "ask": perhaps, so a small
        question; "": it is not, or it is about Brepper). The rules first; the model is asked for what they leave open.
        heard: the first half of the sentence held the name for certain, so what only sounds like it now is the name.
        other: it is another name that sounds like it (_another)."""
        call = live_name.called(words)
        if other and call.name == "sure" or heard and not other and call.name == "near":
            call = replace(call, name="near" if other else "sure")
        if call.name and self.host.echo(words):
            return call, ""                         # its own voice, back through the microphone
        if call.name != "sure":
            return call, "ask" if call.name and call.how == "to" else ""
        if call.how != "open":
            return call, "to" if call.how in ("to", "alone") else ""
        said = self.judge.called(words) if self.judge is not None else ""
        if said == "about":
            return call, ""
        return call, ("ask" if said else "") if call.statement else ("to" if said else "ask")

    def _only_us(self, words) -> bool:
        """Decides itself: what nobody else could be told, so it needs no name: "Mikrofon aus", "das war nicht für dich"."""
        return self.itself and (live_words.ends_listening(words) or self.last is not None and self.clock() - self.last.at < FIX_S
                                and live_words.not_for_you(words))

    # ------------------------------------------------------------------ the ear's thread
    def _listen(self):
        looked = 0.0
        while self.on:
            if self.paused:
                time.sleep(0.05)
                self._no_sound = self.clock()
                continue
            block = self._source.read(0.5)
            now = self.clock()
            if now - looked > 2.0:
                looked = now
                self._look_around(now)
            if block is None:
                if now - self._no_sound > NO_SOUND_S and self.on and not self.paused and not self._again():
                    return
                continue
            self._no_sound = now
            try:
                self.feed(block)
            except Exception:  # noqa: BLE001 — one bad block must not end the session
                core.log.exception("live: listening")
                self.ear.clear()

    def _again(self) -> bool:
        """The microphone went away (pulled out, another one chosen): opened anew, or the session ends."""
        self._no_sound = self.clock()
        try:
            self._source.close()
            self._source.open()
            self.ear.clear()
            return True
        except Exception as e:  # noqa: BLE001
            core.log.warning("live: the microphone is gone (%s)", type(e).__name__)
            self.error = tr("The microphone is gone.")
            self.stop("error")
            return False

    def _look_around(self, now):
        """Every two seconds: is the computer locked, has nobody said anything for long?"""
        try:
            locked = self.host.locked()
        except Exception:  # noqa: BLE001
            locked = False
        if locked:
            self.stop("locked")
            return
        minutes = float(self.cfg.get("live_idle_min") or 0)
        if not self.always and minutes > 0 and now - self._heard_at > minutes * 60 and not self._running and not self.host.working():
            self.stop("idle")

    def feed(self, block):
        """One block from the microphone (the ear's thread; tests call it)."""
        if not self.on or self.paused:
            return
        now = self.clock()
        if self.host.busy():
            if not self._held:
                self._held = True               # the hotkey is down: the dictation has the microphone
                self.ear.clear()
                self._settle_state()
            self._voice_end = now - AFTER_VOICE_S + AFTER_DICTATION_S
            self._heard_at = now
            return
        if self._held:
            if now - self._voice_end < AFTER_VOICE_S:
                return
            self._held = False
            self._settle_state()
        if block.any():
            self._zeros, silent = now, False
        else:
            silent = now - self._zeros > SILENT_S
        if silent != self.silent:
            self.silent = silent
            self._tell_state()
        aloud = self.host.speaking()
        if aloud:
            self._voice_end = now               # whichever voice it is, the room still sounds after it
        if not self.cfg.get("live_headset") and (aloud or now - self._voice_end < AFTER_VOICE_S):
            if self.ear.piece is not None or self.ear.before:
                self.ear.clear()                # the loudspeaker is what the microphone hears now
            return
        self.ear.feed(block)

    def _tell_state(self):
        try:
            self.on_state(self.state)
        except Exception:  # noqa: BLE001
            core.log.exception("live: showing the state")

    def _begin(self, piece):
        try:
            piece.front = self.host.front()
        except Exception:  # noqa: BLE001
            core.log.exception("live: the window in front")
        if self.itself and self.sense is not None:
            around = self.sense.sounds()
            piece.plays = getattr(around, "plays", "")      # asked now: a sound that ends with the sentence was the loudspeaker
            self._on_call(getattr(around, "call", ""))
        if self.host.speaking() and not self.always:
            self.host.hush()                    # with a headset: they speak, so it is quiet
        if not self.always or self._near():
            self._put(self._words, lambda: self._where(piece))
            self._settle_state()

    def _talked(self, piece):
        """Somebody spoke to somebody else. A voice much farther away than the person at the computer (the television next
        door) does not count: nothing it says is ever done without a yes either."""
        if self.sense is not None and self.sense.is_far(piece.loud):
            return
        self._talk_at = self.clock() - max(0.0, self.ear.now - (piece.quiet_at or self.ear.now))

    def _want_words(self, piece, version, sound, new=0):
        self._put(self._words, lambda: self._decode(piece, version, sound, new))

    def _peek(self, piece, sound):
        if not self.always or self._near() or self._dictates() or self._asks():
            piece.named = True                      # heard to its end, whatever is in it
        else:
            upto = piece.looked
            self._put(self._words, lambda: self._look_for_name(piece, sound, upto))

    def _piece(self, piece, words):
        """A whole sentence. The ear's thread, or the words thread for one that was cut."""
        now, heard_end = self.clock(), piece.quiet_at
        self.times = {"end": self.ear.now - heard_end, "taken": now}
        round_ = self._round
        self._put(self._deeds, lambda: self._sentence(piece, words, round_))
        self._settle_state()

    # ------------------------------------------------------------------ the words thread
    def _put(self, line, job):
        if self._threads:
            line.put(job)
        else:
            job()

    def _serve(self, line):
        while True:
            job = line.get()
            if job is None or not self.on:
                return
            try:
                job()
            except Exception:  # noqa: BLE001 — the next sentence must still be heard
                core.log.exception("live: working on a sentence")

    def _where(self, piece):
        if piece.where is None:
            try:
                piece.where = self.host.where(piece.front)
            except Exception:  # noqa: BLE001
                core.log.exception("live: the place")
                piece.where = Where()
        return piece.where

    def _look_for_name(self, piece, sound, upto):
        """Somebody has been talking for some seconds. Without the name the next seconds are looked at, and the sound is let go bit by bit."""
        words = self._text(sound)
        if live_name.holds(words) or piece.alone:
            piece.named, piece.called = True, piece.called or live_name.called(words).name == "sure"
            return
        if self.itself and not self.call and not piece.free and not piece.most:
            import live_sense
            quiet = self.clock() - piece_seconds(piece, self.ear.now) - self._talk_at > live_sense.QUIET_S
            if quiet or live_sense.begins(words):
                piece.most = ORDER_S            # it may be an order ("I can't read that, make it bigger"): heard to its end, if that comes soon
                return
        if piece.most and len(piece.blocks) * BLOCK / RATE < piece.most:
            return
        piece.free = upto

    def _text(self, sound) -> str:
        words = self._recognise(sound) if len(sound) else ""
        return Spoken((words or "").strip(), getattr(words, "sure", 1.0))

    def _another(self, sound) -> bool:
        """The recognition is told to expect "Brepper", so from across the room a dog called Pepper can become one. Asked again
        without that, it hears "Pepper"; for the real name it hardly ever does (4 of 1900 sentences)."""
        plain = getattr(self._recognise, "plain", None)
        return plain is not None and live_name.another(plain(sound))

    def _all_text(self, piece, sound, new) -> str:
        """The words of a piece; of a long talk only what is new, unless the name is in it: what it is told may stand before the name."""
        words = self._text(sound[new:])
        call = live_name.called(words)
        piece.lost = False
        if call.name:
            piece.called = piece.called or call.name == "sure"
            if call.name == "sure" and call.how == "alone" and not call.words:
                piece.alone = words
        elif piece.alone and words:                 # "Brepper." a moment ago, and now that all of it is there the name is lost ("Jeppe, play something")
            piece.lost = True
            return Spoken(piece.alone.rstrip(" .,!?") + ", " + words, getattr(words, "sure", 1.0))
        if not new or not call.name:
            return words
        piece.named = True
        whole = self._text(sound)
        return whole if live_name.holds(whole) else words

    def _decode(self, piece, version, sound, new=0):
        if piece.skip or (version >= 0 and piece.version != version):
            return                              # they went on speaking: those words are no longer all of it
        try:
            words = self._all_text(piece, sound, new)
            piece.other = piece.called and self._another(sound)
        except Exception:  # noqa: BLE001
            core.log.exception("live: recognising")
            words = ""
        if version < 0:                         # a piece the ear cut because nobody paused
            piece.blocks = []
            self._piece(piece, words)
            return
        if live_words.is_stop(words) and piece.version == version and not self.host.question():
            piece.draft = (version, "", END_S)  # not a second time when the pause is over
            self._stop_word(words)
            return
        piece.draft = (version, words, OPEN_S if live_words.unfinished(words) and not live_words.whole(words) else END_S)

    def _stop_word(self, words):
        """Does not wait for anything: not for the pause, not for the sentences before it."""
        named = live_name.called(words).name == "sure"
        if self.always and not named and not self._near() and not self._busy_now():
            return
        core.log.info("live: stop")
        self._heard_at = self.clock()
        self.interrupt()
        self._show(Entry(Heard(words, "stop", words, why="stop"), at=self.clock()))

    def _busy_now(self) -> bool:
        return bool(self._running) or self.host.working() or self.host.speaking()

    # ------------------------------------------------------------------ the deeds thread
    def _moment(self, where) -> Moment:
        now, last = self.clock(), self.last
        recent = last is not None and now - last.at < FIX_S
        if self.dictating and (now - self._heard_at > DICTATE_S or where.window != self._dictating_in):
            self.dictating = False              # another window, or long forgotten
        return Moment(always=self.always, addressed=self._near(), question=self.host.question(), late=now - self._asked > YES_S,
                      field=False if where.secret else where.field, app=where.app, dictating=self.dictating,
                      last=(last.heard.kind if last.heard.sure else "unsure") if recent else "", last_text=last.heard.text if recent else "")

    def _sentence(self, piece, words, round_):
        """Sort one sentence and have it done."""
        if not words or round_ != self._round:
            self._settle_state()
            return
        half, self._half = self._half, ("", 0.0)
        clear = getattr(words, "sure", 1.0)
        more = live_words.half(words)
        if half[0] and self.clock() - piece_seconds(piece, self.ear.now) - half[1] < JOIN_S and live_name.called(words).name != "sure":
            words = half[0].rstrip(" .…:") + (": " if live_words.announces(half[0]) else " ") + words     # (with the name they begin anew)
        if self._offer is not None and self._answers_offer(piece, words):
            return
        expected = self._expected(words)
        if not expected:
            call, who = self._who(words, piece.called, piece.other or piece.lost)
            if who != "to":
                if who:
                    self._ask_back(piece, live_words.sort(call.words, Moment(always=True, addressed=True)), call.name == "sure" and not call.statement)
                elif self.itself and call.name != "sure" and (piece.named or not piece.free):
                    self._unnamed(piece, words, clear, more, round_)
                self._settle_state()            # not meant for Brepper: nothing is looked up, shown or kept
                return
            if call.how == "alone" and call.words:
                # "Open the browser. Brepper." It may be the sentence before; or the name comes first, and that was the television
                self._heard_at = self.clock()
                self._address(waits=True)
                self._ask_back(piece, live_words.sort(call.words, Moment(always=True, addressed=True)), True)
                self._settle_state()
                return
        if self.itself:
            self._led(piece)
        where = self._where(piece)
        self.times["place"] = self.clock()
        moment = self._moment(where)
        if self.always:
            moment = replace(moment, addressed=self._near() or self._asks() or moment.dictating or self._only_us(words), called=not expected)
            self._addressed = 0.0               # the next sentence needs the name again
        heard = live_words.sort(words, moment)
        if heard.why in ("no name", "nothing said"):
            self._settle_state()
            return
        self._state("thinking")
        if not heard.sure and self.judge is not None:
            heard = self.judge.settle(heard, moment, tuple(self._recent))
        self.times["sorted"] = self.clock()
        if round_ != self._round or not self.on:
            self._settle_state()
            return
        if moment.question and heard.kind in ("do", "command", "write") and heard.sure and self.host.refuses(words):
            heard = replace(heard, kind="no", words=words)          # the window that asks takes the rest as the next task
        heard = replace(heard, start=piece.start, end=piece.quiet_at)
        if heard.kind in ("command", "do", "ask", "past", "note") and more:
            self._half = words, self.clock()            # nothing is done with half a sentence; the rest may come
            heard = replace(heard, sure=False, why="half")
        core.log.info("live: %s%s (%s), %d words", heard.kind, "" if heard.sure else "?", heard.why, len(words.split()))
        self._heard_at = self.clock()
        if heard.name in ("sure", "weak") or (heard.sure and heard.kind != "other"):
            self._address(waits=heard.kind == "name" or heard.why == "half")
        self._recent.append((words, heard.kind))
        self.act(heard, where)
        self.times["done"] = self.clock()
        self._settle_state()

    def act(self, heard, where=None):
        """Carries out a sorted sentence. The deeds thread (or change())."""
        where = where or Where()
        kind = heard.kind
        if kind in ("yes", "no") and self._offer is not None and self._offer.shown > self._asked:
            offer, self._offer = self._offer, None
            if kind == "yes":
                self._led_at = self.clock()
                self._keep(replace(offer.heard, careful=False, guessed=False), offer.where)
            return
        if kind == "stop":
            self.interrupt()
            self._show(Entry(heard, where, at=self.clock()))
        elif kind == "end" and self.always:     # there is no session to end; but the microphone can be told to close
            if live_words.ends_listening(heard.words):
                self.pause()
        elif kind == "end":
            self._show(Entry(heard, where, at=self.clock()))
            self.stop("said")
        elif kind == "dictation":
            self.dictating, self._dictating_in = heard.words == "on", where.window
            text = tr("Dictation on. Everything goes into the field until you say \"Stop\".") if self.dictating else tr("Dictation off.")
            self._show(Entry(heard, where, Deed(True, text), at=self.clock()))
        elif kind == "fix":
            self._fix(heard)
        elif kind in ("yes", "no"):
            deed = self.host.answer(kind == "yes", heard.words)
            self._after(deed)
            self._show(Entry(heard, where, deed, at=self.clock()))
        elif kind == "name":
            self._show(Entry(heard, where, at=self.clock()))
        elif kind == "again" and self.last is not None:
            before = self.last.heard
            self._keep(replace(before, text=heard.text, start=heard.start, end=heard.end), where)
        elif kind in live_words.ACTS and heard.sure:
            self._keep(heard, where)
        else:                                   # not for Brepper, or nobody knows: shown, nothing done
            self._keep(heard, where, None)

    # ------------------------------------------------------------------ always listening, without the name
    def _led(self, piece):
        """This one was for Brepper: the next may be too, and so loud does the person speak."""
        self._led_at, self._talk_at = self.clock(), -1e9
        if self.sense is not None and piece.loud > -90:
            self.sense.known(piece.loud)

    def _answers_offer(self, piece, words) -> bool:
        """Is this the yes or no to the small question on the sign?"""
        offer, now = self._offer, self.clock()
        name, rest = live_words.name_in(words)
        answer = live_words.yes_or_no(rest)
        after = now - piece_seconds(piece, self.ear.now) - offer.shown
        counts = answer is not None and after <= OFFER_S and (name in ("sure", "weak") or offer.open and after >= READ_S)
        if not counts:
            offer.open = False
            return False
        if answer:
            self._led(piece)
        self.act(Heard(words, "yes" if answer else "no", words))
        self._settle_state()
        return True

    def _on_call(self, program):
        """Another program began or ended using the microphone: the sign says that only the name counts now."""
        if program != self.call:
            self.call = program
            self._tell_state()

    def _unnamed(self, piece, words, clear, more, round_):
        """A sentence without the name, always listening: for Brepper, perhaps, or not (live_sense.py)."""
        import live_sense
        now = self.clock()
        began = now - piece_seconds(piece, self.ear.now)
        around = self.sense.sounds()
        self._on_call(getattr(around, "call", ""))
        if self.host.echo(words):
            return                              # Brepper's own voice, in the microphone of a headset or from the loudspeaker
        signs = live_sense.Signs(quiet=began - self._talk_at, led=began - self._led_at, call=self.call, plays=getattr(around, "plays", "") or piece.plays,
                                 idle=getattr(around, "idle", 0.0), clear=clear, far=self.sense.far(piece.loud))
        guess = self.sense.weigh(words, signs, lambda w: self.host.shows(w, piece.front))
        if guess.level == live_sense.SURE and self.host.outside(guess.heard):
            guess = replace(guess, level=live_sense.MAYBE, why="goes to the cloud")     # what a room says leaves it only after a yes
        self.times["sorted"] = self.clock()
        if guess.level != live_sense.NO and more:       # half an order: the rest may come
            self._half = words, now
            return
        if round_ != self._round or not self.on:
            return
        if guess.level == live_sense.NO:
            self._talked(piece)
            return
        core.log.info("live: %s %s without the name (%s), %d words", guess.level, guess.heard.kind, guess.why, len(words.split()))
        self._heard_at = now
        heard = replace(guess.heard, guessed=True, start=piece.start, end=piece.quiet_at)
        where = self._where(piece) if heard.kind in ("write", "note") else Where(app=getattr(piece.front, "exe", ""), title=getattr(piece.front, "title", ""), window=piece.front)
        if guess.level == live_sense.SURE:
            self.act(heard, where)              # it stays a guess: the next sentence is weighed as if it were the first
        else:
            if guess.why == "talk":
                self._talked(piece)
            self._offer_it(heard, where, guess.why != "talk")
        self.times["done"] = self.clock()

    def _offer_it(self, heard, where, open_=True):
        """The small question on the sign, without a sound: a click or a yes does it."""
        self._offer = Offer(heard, where, self.clock(), open_)
        self._show(Entry(heard, where, Deed(True, question(heard.text), asks=True, offer=True), at=self.clock()))

    def _ask_back(self, piece, heard, open_):
        """It may have been Brepper that was called: something that sounds like the name, or a sentence that is just as well about it.
        Then somebody else may be the one who says "ja" (open_=False: a click, or a yes with the name)."""
        if heard.kind not in live_words.ACTS or live_words.half(heard.words):
            return
        core.log.info("live: perhaps %s, %d words", heard.kind, len(heard.words.split()))
        self._heard_at = self.clock()
        self._offer_it(replace(heard, sure=True, start=piece.start, end=piece.quiet_at), self._where(piece), open_)

    def _keep(self, heard, where, how=...):
        """Does it and remembers it for "no, that was a note"."""
        self._serial += 1
        entry = Entry(heard, where, None, serial=self._serial, at=self.clock())
        self.last = entry
        self._show(entry)
        if how is None:
            return entry
        self._state("doing")
        try:
            deed = self.host.do(heard, where) if how is ... else how()
        except RuntimeError as e:               # a sentence for the person: "Recall is switched off"
            core.log.info("live: %s was not possible", heard.kind)
            deed = Deed(False, str(e))
        except Exception:  # noqa: BLE001 — said on the sign
            core.log.exception("live: carrying out %s", heard.kind)
            deed = Deed(False, tr("That did not work."))
        entry = replace(entry, deed=deed or Deed(), at=self.clock())
        self._after(deed)
        if self.last is not None and self.last.serial == entry.serial:
            self.last = entry
        self._show(entry)
        return entry

    def _after(self, deed):
        """It goes on somewhere else, or waits for a yes."""
        if deed and deed.running:
            with self._lock:
                self._running += 1
        if deed and deed.asks:
            self._asked = self.clock()
            self._address()

    def _show(self, entry):
        try:
            self.on_entry(entry)
        except Exception:  # noqa: BLE001
            core.log.exception("live: showing a sentence")

    # ------------------------------------------------------------------ taking back, and "that was a note"
    def undo(self) -> bool:
        """Takes the last deed back. False: it cannot be."""
        entry = self.last
        if entry is None or entry.undone or entry.deed is None or entry.deed.undo is None:
            return False
        try:
            ok = entry.deed.undo() is not False
        except Exception:  # noqa: BLE001
            core.log.exception("live: taking back")
            ok = False
        if ok:
            self.last = replace(entry, undone=True, at=self.clock())
            self._show(self.last)
        return ok

    def _fix(self, heard):
        entry = self.last
        if entry is None:
            return
        if heard.to == "none" and entry.heard.guessed and self.sense is not None:
            self.sense.scold()
            self._led_at, self._talk_at = -1e9, self.clock()
        done = entry.deed is not None and entry.deed.ok and entry.heard.kind in live_words.ACTS and entry.heard.sure and not entry.undone
        taken = self.undo() if done else True
        if heard.to == "none":
            if not taken:
                if entry.deed.running:
                    self.interrupt()
                self._show(replace(entry, deed=Deed(False, tr("That cannot be taken back.")), at=self.clock()))
            elif not done:
                self.last = replace(entry, heard=replace(entry.heard, kind="other", sure=True), at=self.clock())
                self._show(self.last)
            return
        if done and not taken and entry.deed.running:
            self.interrupt()
        self._keep(self.as_kind(entry.heard, heard.to), entry.where)

    def change(self, to):
        """The sign's own buttons: the last sentence was a note, for the field, a task … ("none": not for Brepper). Any thread."""
        self._put(self._deeds, lambda: (self._fix(Heard("", "fix", to=to)), self._settle_state()))

    def reply(self, yes):
        """The sign's own yes and no. Any thread."""
        words = tr("Yes") if yes else tr("No")
        self._put(self._deeds, lambda: (self.act(Heard(words, "yes" if yes else "no", words)), self._settle_state()))

    def take_back(self):
        self._put(self._deeds, lambda: (self.undo(), self._settle_state()))

    @staticmethod
    def as_kind(heard, to) -> Heard:
        """The same words, taken for something else."""
        _name, rest = live_words.name_in(heard.text)
        words = rest or heard.text
        if to in ("note", "write"):
            sorted_ = live_words.sort(words, Moment(field=True))
            if sorted_.kind in ("note", "write") and sorted_.sure:
                words = sorted_.words or words              # without "Notiz:", "schreib:"
        if to == "do" and live_words.command(words) is not None:
            to = "command"
        return replace(heard, kind=to, words=words, sure=True, why="corrected", careful=False)


def question(words) -> str:
    """"Öffne mal den Rechner." -> "Öffne mal den Rechner?", for the sign."""
    words = " ".join((words or "").split()).rstrip(" .!?…,;:-–")
    return words[:1].upper() + words[1:] + "?"


class Spoken(str):
    """Words, and how sure the recognition was of them (0 to 1)."""

    def __new__(cls, words, sure=1.0):
        s = super().__new__(cls, words)
        s.sure = sure
        return s


def piece_seconds(piece, now) -> float:
    """How long ago this piece began."""
    return max(0.0, now - piece.start)


def recogniser(cfg):
    """recognise(int16) -> words, with the speech model of this computer. Never a server's: a room is not sent anywhere."""
    import local_stt
    p = core.PROVIDERS.get(cfg.get("provider", core.DEFAULT_PROVIDER), {})
    if p.get("is_local"):
        local_stt.select(cfg.get("model") or p["default_model"])
    if local_stt.MODELS[local_stt._known()].get("hints"):
        local_stt.take_hints(True)              # it is told the name: said from the other end of the room it is "Bretter" otherwise, four times in ten
    if not local_stt.model_installed():
        raise RuntimeError(tr("The live session needs the speech model on this computer (about {mb} MB). Download it under "
                              "Settings > Speech recognition.", mb=local_stt.download_mb()))
    rec = local_stt.get_recognizer(int(cfg.get("local_stt_num_threads", local_stt.DEFAULT_THREADS)))
    _, fixes = core.parse_vocabulary(cfg.get("vocabulary"))
    short = ShortWords(lambda sound: rec.transcribe(sound, hints=(NAME,)), language())

    def hear(sound):
        return Spoken(core.apply_replacements(short(sound), fixes), rec.sure)
    hear.plain = rec.transcribe             # ... without being told the name
    return hear


class ShortWords:
    """"Yes", "no", "stop" by themselves: the speech model (Parakeet) hears
    words among words, and of a single one it makes nothing at all more often
    than not. So a short sound is put behind a spoken sentence
    (voice/before_de.wav, never played), and that sentence's words are taken
    off again. transcribe(int16) -> words."""

    def __init__(self, transcribe, lang="de"):
        self._transcribe, self._lang = transcribe, "de" if lang == "de" else "en"
        self._before = self._its_words = None

    def _sound(self):
        with wave.open(str(voice_file(f"before_{self._lang}.wav")), "rb") as w:
            return np.frombuffer(w.readframes(w.getnframes()), np.int16)

    def _load(self):
        try:
            self._before = self._sound()
            self._its_words = _spoken(self._transcribe(self._before))
        except (OSError, EOFError, wave.Error):
            core.log.exception("live: the sentence before short words")
            self._its_words = []

    def behind(self, sound) -> str:
        """The words of a sound behind the sentence; "" when none came or the sentence was heard differently."""
        if self._its_words is None:
            self._load()
        if not self._its_words:
            return ""
        words = self._transcribe(np.concatenate([self._before, sound])).split()
        n = len(self._its_words)
        if _spoken(" ".join(words[:n])) != self._its_words:
            return ""
        rest = " ".join(words[n:]).lstrip(" ,.;:!?-–")
        return rest[:1].upper() + rest[1:]

    def __call__(self, sound) -> str:
        seconds = len(sound) / RATE
        if seconds < SHORT_S:
            return self.behind(sound) or self._transcribe(sound)
        return self._transcribe(sound) or (self.behind(sound) if seconds < SECOND_S else "")


def _spoken(words) -> list:
    return re.findall(r"\w+", (words or "").lower())
