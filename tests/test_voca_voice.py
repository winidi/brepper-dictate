"""Tests for voca_voice.py. Those that need the packs (they are no part of the repository) run when BREPPER_VOCA names
their folder. Plays nothing, opens nothing, uses no network."""
import os
import socket
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

import speech_out
import voca_voice as vv

PACKS = os.environ.get("BREPPER_VOCA", "")
needs_packs = pytest.mark.skipif(not PACKS, reason="no packs: BREPPER_VOCA is not set")

ODD = {"empty": "", "none": None, "blank": "  \n ", "marks only": "... !? – ,", "emoji": "😀👍", "one letter": "A", "digit": "7", "control": "a\x00\x07 b\ud83d",
       "markdown": "**Note:** `Ctrl+C` – [here](https://example.com/a?b=1)\n\n- one\n- two", "long, commas": "and then another one came, " * 60,
       "long, no comma": "and then another one " * 90, "endless word": "Donau" * 400, "digits": "123456789012345678901234567890",
       "han": "你好，世界。", "cyrillic": "Привет, мир.", "arabic": "مرحبا بالعالم.", "hindi": "नमस्ते दुनिया।", "kana": "こんにちは。", "hangul": "안녕하세요."}


def _all():
    voice = vv.Voca(PACKS)
    return voice, sorted(vv.packs(PACKS))


@needs_packs
def test_every_pack_speaks():
    voice, langs = _all()
    assert langs
    for lang in langs:
        assert voice.speaks(lang)
        for ident, name, of in voice.voices():
            if of == lang:
                x, rate = voice.samples("2027", ident, lang)
                assert rate in (22050, 24000) and x.dtype == np.int16 and len(x) > 4800 and 5000 < np.abs(x.astype(int)).max() < 32000, (ident, len(x))


@needs_packs
def test_odd_text_breaks_nothing():
    voice, langs = _all()
    for lang in langs:
        for what, text in ODD.items():
            x, _ = voice.samples(text, "", lang)
            assert x.dtype == np.int16 and len(x) >= 1000, (lang, what)


@needs_packs
def test_unknown_voice_is_the_first_one():
    voice, langs = _all()
    for lang in langs:
        lengths = {len(voice.samples("2027", v, lang)[0]) for v in ("", "kartoffel:f30", f"voca:{lang}:nobody", "voca:xx:a000")}
        assert max(lengths) - min(lengths) < 4000, (lang, lengths)      # the model's own noise is not the same every time


@needs_packs
def test_many_threads():
    voice, langs = _all()
    wrong = []

    def go(i):
        try:
            for j in range(4):
                voice.samples(f"{i} {j}.", "", langs[(i + j) % min(2, len(langs))])
        except Exception as e:  # noqa: BLE001
            wrong.append(repr(e))
    crew = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    [t.start() for t in crew]
    [t.join() for t in crew]
    assert not wrong, wrong


@needs_packs
def test_nothing_forbidden_is_loaded():
    voice, langs = _all()
    real = socket.socket.connect

    def no(*_):
        raise AssertionError("network")
    socket.socket.connect = no
    try:
        for lang in langs:
            vv.Voca(PACKS).samples("1 2 3.", "", lang)
    finally:
        socket.socket.connect = real
    assert not {m.split(".")[0] for m in sys.modules} & {"torch", "phonemizer", "espeakng_loader", "espeakng", "misaki", "spacy"}


@needs_packs
def test_a_pack_has_what_the_download_would_bring():
    for lang, info in vv.packs(PACKS).items():
        if lang in speech_out.VOCA:
            assert set(os.listdir(os.path.join(PACKS, lang))) <= set(speech_out.VOCA[lang]["files"]), lang
            assert {v["kind"] for v in info["voices"]} == ({"man"} if lang == "zh" else {"woman", "man"}) and info["by"] and info["page"].startswith("https://") and info["licence"], lang


@pytest.mark.parametrize("lang, text, has", [("es", "Cuesta 89,99 € a las 15:30.", "ochenta y nueve euros"), ("fr", "Le colis coûte 12 €.", "douze euros"), ("nl", "Het kost 12 euro.", "twaalf"), ("pl", "Kosztuje 12 zł.", "dwanaście")])
def test_numbers_become_words_in_the_language(lang, text, has):
    import importlib
    say = getattr(importlib.import_module(f"voca_{lang}.numbers"), {"es": "Spanish", "fr": "French", "nl": "Dutch", "pl": "Polish"}[lang])()
    said = say(text)
    assert has in said and not any(c.isdigit() for c in said), said


def test_every_language_that_can_be_read_has_a_name_and_a_download():
    assert set(vv.READERS) == set(speech_out.VOCA) <= set(speech_out.NAMES)


def _said(lang, text):
    """What goes into the model, as one row of sounds."""
    import json
    folder = Path(PACKS) / lang
    info = json.loads((folder / "voice.json").read_text(encoding="utf-8"))
    rows = [sounds for sounds, _ in vv.READERS[lang](folder)(text)]
    assert all(s in info["symbols"] for row in rows for s in row), (lang, text, rows)
    return " ".join(s for row in rows for s in row if s not in ("<bos>", "<eos>", "<sp>"))


def _same(lang, *texts):
    said = [_said(lang, t) for t in texts]
    assert len(said[0]) > 5 and len(set(said)) == 1, said


@needs_packs
def test_japanese_numbers_and_readings():
    if "ja" in vv.packs(PACKS):
        _same("ja", "15時30分です。", "十五時三十分です。")
        _same("ja", "ペンが3本あります。", "ペンがさんぼんあります。")
        assert _said("ja", "今日は12月23日です。") and _said("ja", "GoogleのWi-Fiです。")


@needs_packs
def test_hindi_numbers_and_two_sentences():
    if "hi" in vv.packs(PACKS):
        _same("hi", "यह 12 है।", "यह बारह है।")
        assert len(list(vv.READERS["hi"](Path(PACKS) / "hi")("फ़ाइल मिल गई। क्या मैं उसे खोलूँ?"))) == 2


@needs_packs
def test_chinese_numbers_and_tones():
    if "zh" in vv.packs(PACKS):
        _same("zh", "我找到2个文件，2:15开会。", "我找到两个文件，两点十五分开会。")
        _same("zh", "面积是79平方米，外面-5°C。", "面积是七十九平方米，外面零下五度。")
        assert _said("zh", "您好") == "n in2 h ao3 ." and _said("zh", "一个") == "i2 g e4 ." and _said("zh", "第一") == "d i4 i1 ." and _said("zh", "不对") == "b u2 d ui4 ."
        assert _said("zh", "银行") == "in2 h ang2 ." and _said("zh", "您的密码是4829。").endswith("s i4 b a1 er4 j iu3 .")


@needs_packs
def test_arabic_numbers_times_and_marks():
    from voca_ar.numbers import spoken
    assert spoken("الساعة 3:30") == "الساعة الثَّالِثَةِ وَالنِّصْف" and spoken("3 رسائل") == "ثَلَاثُ رسائل" and spoken("3 ملفات") == "ثَلَاثَةُ ملفات"
    assert spoken("الساعة 9.") == "الساعة التَّاسِعَة."
    assert not any(c.isdigit() for c in spoken("15/1/2027, 24.50 €, 12.5%, -5°C, 0123456789, Windows 11, ٣ أيام"))
    if "ar" in vv.packs(PACKS):
        assert _said("ar", "الملف") == "ʔ a l m i l a f f ."             # المِلَفّ, not المَلَف
        assert _said("ar", "هل أنت هنا؟").endswith("?") and len(list(vv.READERS["ar"](Path(PACKS) / "ar")("نعم. هل أنت هنا؟ نعم."))) == 3
        assert _said("ar", "وَجَدَتْ") == _said("ar", "وَجَدَتْ.") != _said("ar", "وَجَدْتُ هنا")    # marks that are there stay


def test_a_voice_of_unknown_origin_is_never_offered(monkeypatch):
    monkeypatch.setitem(speech_out.VOCA, "ar", {**speech_out.VOCA["ar"], "url": "https://example.org/ar.tar.bz2"})
    assert "ar" not in [lang for lang, _ in speech_out.to_fetch()]
    with pytest.raises(RuntimeError):
        speech_out.download("ar", fetch=lambda *a: pytest.fail("fetched"))
    if PACKS:
        assert {lang for lang, p in vv.packs(PACKS).items() if p.get("open")} <= set(speech_out.HELD_BACK)
