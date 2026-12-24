"""The silence around a short sentence is cut away before the recognition hears it (local_stt.edges)."""
import threading
from types import SimpleNamespace as NS

import numpy as np
import pytest

import local_stt

SR = local_stt.TARGET_SR


def tone(seconds, level=0.2):
    return (np.sin(np.arange(int(seconds * SR)) * 0.2) * level).astype(np.float32)


def still(seconds, level=0.0):
    return np.random.default_rng(1).normal(0, level, int(seconds * SR)).astype(np.float32) if level else np.zeros(int(seconds * SR), np.float32)


@pytest.mark.parametrize("before, after, room", [(3, 1, 0), (0.5, 3, 0), (1.5, 1.5, 0.0005), (1.5, 1.5, 0.01)])
def test_only_the_words_and_a_little_silence_stay(before, after, room):
    audio = np.concatenate([still(before), tone(1.0), still(after)]) + still(before + 1 + after, room)
    begin, end = local_stt.edges(audio)
    assert abs(begin / SR - (before - 0.25)) < 0.05 and abs(end / SR - (before + 1.25)) < 0.05


def test_a_soft_first_sound_and_the_pause_inside_stay():
    audio = np.concatenate([still(2), tone(0.1, 0.006), tone(0.5), still(2.5), tone(0.5), still(2)])
    begin, end = local_stt.edges(audio)
    assert begin <= 1.76 * SR and end >= 5.6 * SR


def test_nothing_is_cut_from_silence_a_moment_or_a_take_full_of_words():
    for audio in (still(3), still(0.3), tone(0.4), tone(4), np.zeros(0, np.float32)):
        assert local_stt.edges(audio) == (0, len(audio))


def test_the_recognition_gets_a_short_take_without_the_silence_and_a_piece_of_a_long_one_as_it_is():
    rec = local_stt.LocalRecognizer.__new__(local_stt.LocalRecognizer)
    rec._ready, rec._recognizer, rec._decode_lock = NS(wait=lambda *a: True), object(), threading.Lock()
    got = []
    rec._result = lambda chunk, hints=(): got.append(len(chunk)) or NS(tokens=[" Öffne", " Google"], timestamps=[3.0, 3.5], text=" Öffne Google ")
    audio = np.concatenate([still(3), tone(1), still(2)])
    assert rec._decode(audio) == "Öffne Google" and got[0] < 1.6 * SR
    assert rec.transcribe_part(audio, int(2.9 * SR), int(3.4 * SR)) == ("", "Öffne") and got[1] == len(audio)
