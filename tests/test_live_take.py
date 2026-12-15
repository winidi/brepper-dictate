"""Decoding while the hotkey is held (local_stt.LiveTake), on a recognizer
that only notes what it was asked: pieces end in a pause the person makes
or, while they go on, in the latest pause with context behind it; the text
passed on only ever grows; a piece's end mark waits for the next piece; the
take is handed back when it is short or decoding failed."""
import time

import numpy as np
import pytest

import local_stt

SR = local_stt.TARGET_SR


def speech(seconds, pauses_at=(), pause_s=0.5):
    """int16 audio: a tone (speech) with silent stretches starting at the
    given seconds."""
    t = np.arange(int(seconds * SR)) / SR
    x = (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype(np.int16)
    for at in pauses_at:
        x[int(at * SR):int((at + pause_s) * SR)] = 0
    return x


def heard(audio, seconds):
    return audio[:int(seconds * SR)].astype(np.float32) / 32768


class FakeRec:
    """Piece k comes back as "<k>." and hears the last word before it again
    unchanged, unless a script says what each call returns."""

    def __init__(self, script=()):
        self.parts, self.fail, self.script = [], False, list(script)

    def is_ready(self):
        return True

    def transcribe_part(self, audio, keep_from, keep_to, said=()):
        if self.fail:
            raise RuntimeError("the model broke")
        self.parts.append((len(audio), keep_from, keep_to))
        if self.script:
            return self.script.pop(0)
        k = len(self.parts)
        return (f"<{k - 1}>." if keep_from else ""), f"<{k}>."

    def transcribe(self, audio):
        return "<whole>"


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(local_stt, "LIVE_POLL_S", 0.01)


def growing(audio):
    upto = {"n": 0}
    return upto, (lambda: audio[:upto["n"]] if upto["n"] else None)


def test_next_cut_waits_for_a_pause_after_ten_seconds_with_context_behind_it():
    x = speech(13, pauses_at=(5, 11)).astype(np.float32) / 32768
    assert local_stt.next_cut(x) is None                    # the pause at 11 s has only 2 s behind it
    x = speech(16, pauses_at=(5, 11)).astype(np.float32) / 32768
    cut = local_stt.next_cut(x)
    assert cut is not None and abs(cut / SR - 11.25) < 0.1


def test_trailing_quiet_measures_the_silence_at_the_end():
    x = speech(6, pauses_at=(5,), pause_s=1.0).astype(np.float32) / 32768
    assert abs(local_stt.trailing_quiet_s(x) - 1.0) < 0.1
    assert local_stt.trailing_quiet_s(speech(6).astype(np.float32) / 32768) == 0.0


def test_with_end_of_takes_the_mark_the_word_was_heard_with_again():
    assert local_stt.with_end_of("Wir brauchen die Zahlen.", "Zahlen,") == "Wir brauchen die Zahlen,"
    assert local_stt.with_end_of("Wir brauchen die Zahlen.", "zahlen") == "Wir brauchen die Zahlen"
    assert local_stt.with_end_of("Wir brauchen die Zahlen", "Zahlen?") == "Wir brauchen die Zahlen?"
    assert local_stt.with_end_of("Wir brauchen die Zahlen.", "Daten,") == "Wir brauchen die Zahlen."  # another word


def test_a_long_take_without_stopping_is_decoded_in_pieces_while_it_runs():
    audio = speech(30, pauses_at=(6, 11, 17, 23))         # pauses too short to stop for
    rec = FakeRec()
    upto, read = growing(audio)
    live = local_stt.LiveTake(read, rec)
    upto["n"] = 22 * SR
    assert wait_for(lambda: live.pieces == 1)
    # Heard 22 s: the piece ends in the pause at 17 s (the latest with 4 s
    # behind it and at least 10 s in), decoded with all heard after it.
    n, keep_from, keep_to = rec.parts[0]
    assert keep_from == 0 and abs(keep_to / SR - 17.25) < 0.1 and n == 22 * SR
    upto["n"] = len(audio)
    time.sleep(0.1)
    assert live.pieces == 1                               # from 17 s on no pause 10 s in yet
    assert live.finish(audio) == "<1>. <2>."
    n, keep_from, keep_to = rec.parts[-1]                 # the rest, with all before it (under 25 s)
    assert n == len(audio) and abs(keep_from / SR - 17.25) < 0.1 and keep_to == n


def test_the_context_reaches_25_s_back():
    audio = speech(60, pauses_at=(12, 24, 36, 48))
    rec = FakeRec()
    live = local_stt.LiveTake(lambda: None, rec)
    for at in np.arange(0.4, 56, 0.4):
        live._step(heard(audio, at))
    n, keep_from, keep_to = rec.parts[-1]                 # the piece from 36 s to the pause at 48 s
    assert len(rec.parts) == 4 and keep_from == 25 * SR and abs((keep_to - keep_from) / SR - 12) < 0.3


def test_with_a_fan_behind_the_voice_the_pauses_are_still_found():
    audio = speech(24, pauses_at=(9, 15), pause_s=1.2).astype(np.float32) / 32768
    hum = np.random.default_rng(0).standard_normal(len(audio)).astype(np.float32)
    noisy = audio + 0.03 * hum                            # about 17 dB below the voice
    assert len(local_stt.pauses(noisy)) == 0              # measured against the voice alone: none
    assert len(local_stt.pauses(noisy, room=True)) == 2
    assert local_stt.trailing_quiet_s(noisy[:int(10 * SR)]) > 0.9


def test_without_any_pause_the_piece_ends_at_the_quietest_spot():
    t = np.arange(40 * SR) / SR
    level = 1.0 - 0.9 * np.exp(-((t - 16.0) ** 2) / 0.02)  # never silent, softest at 16 s
    audio = (0.3 * np.sin(2 * np.pi * 220 * t) * level).astype(np.float32)
    assert local_stt.next_cut(audio[:int(19 * SR)]) is None  # not stuck long enough yet
    cut = local_stt.next_cut(audio[:int(24 * SR)])
    assert cut is not None and abs(cut / SR - 16.0) < 0.3


def test_a_pause_ends_a_piece_and_passes_on_all_said_so_far():
    audio = speech(14, pauses_at=(4, 9), pause_s=1.5)
    shown, rec = [], FakeRec()
    live = local_stt.LiveTake(lambda: None, rec, shown.append)
    live._step(heard(audio, 4.8))                         # a pause, but the take is too short yet
    live._step(heard(audio, 7.0))
    assert shown == [] and rec.parts == []
    live._step(heard(audio, 10.2))                        # 1.2 s into the pause at 9 s
    assert shown == ["<1>"]                               # its full stop waits for the next piece
    n, keep_from, keep_to = rec.parts[0]
    assert keep_from == 0 and abs(keep_to / SR - 9.6) < 0.06   # cut in the middle of the pause
    live._step(heard(audio, 10.4))                        # the same pause: nothing new
    assert len(rec.parts) == 1 and shown == ["<1>"]
    assert live.finish(audio) == "<1>. <2>."


def test_the_text_passed_on_only_grows_and_an_end_mark_is_heard_again():
    audio = speech(16, pauses_at=(9, 13), pause_s=1.5)
    rec = FakeRec([("", "Wir brauchen."), ("brauchen,", "die Zahlen."), ("Zahlen.", "Danke.")])
    shown = []
    live = local_stt.LiveTake(lambda: None, rec, shown.append)
    live._step(heard(audio, 10.2))
    live._step(heard(audio, 14.2))
    assert shown == ["Wir brauchen", "Wir brauchen, die Zahlen"]
    assert live.finish(audio) == "Wir brauchen, die Zahlen. Danke."


def test_a_short_take_is_left_to_the_caller():
    audio = speech(7, pauses_at=(3,))
    upto, read = growing(audio)
    live = local_stt.LiveTake(read, FakeRec())
    upto["n"] = len(audio)
    time.sleep(0.1)
    assert live.finish(audio) is None                     # decoded at the release as ever


def test_a_failing_decode_hands_the_whole_take_back():
    audio = speech(30, pauses_at=(6, 11, 17, 23))
    rec = FakeRec()
    rec.fail = True
    upto, read = growing(audio)
    live = local_stt.LiveTake(read, rec)
    upto["n"] = len(audio)
    assert wait_for(lambda: not live._thread.is_alive())
    assert live.finish(audio) is None


def test_the_reader_ends_by_itself_when_the_take_is_gone():
    audio = speech(5)
    upto, read = growing(audio)
    live = local_stt.LiveTake(read, FakeRec())
    upto["n"] = len(audio)
    time.sleep(0.05)
    upto["n"] = 0                                         # detached: nothing to read any more
    assert wait_for(lambda: not live._thread.is_alive())


def test_at_a_cut_no_word_is_taken_twice_and_none_is_lost():
    words = [(0.0, "Ich"), (0.3, "glaube,"), (0.6, "dass"), (1.0, "dann"), (1.4, "kommt")]
    # By time the part begins at "dann"; the part before already ended in it.
    assert local_stt.part_start(words, 0.95, said=["glaube,", "dass", "dann"]) == 4
    # The part before ended in "glaube": "dass" was taken by neither, so it begins there.
    assert local_stt.part_start(words, 0.95, said=["Ich", "glaube."]) == 2
    # The words before were heard otherwise, or there are none: by time.
    assert local_stt.part_start(words, 0.95, said=["etwas", "anderes"]) == 3
    assert local_stt.part_start(words, 0.95) == 3
    # A word really said twice stays twice.
    twice = [(0.0, "bin,"), (0.4, "dann"), (1.0, "dann"), (1.4, "kommt")]
    assert local_stt.part_start(twice, 0.95, said=["bin,", "dann"]) == 2
