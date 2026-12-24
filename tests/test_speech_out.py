"""speech_out.py without a loudspeaker: what is said of an answer, and that it stops."""
import hashlib
import io
import tarfile
import threading
import time

import numpy as np
import pytest

import speech_out as so


class Tongue:
    """An engine whose samples are as long as the sentence."""

    def __init__(self, *langs):
        self.langs, self.said = langs or ("de", "en"), []

    def speaks(self, lang):
        return lang in self.langs

    def samples(self, text, voice="", lang=""):
        self.said.append((text, lang))
        return np.full(len(text) * 10, 7, np.int16), 16000


class Played:
    def __init__(self, wait=0.0):
        self.n, self.wait, self.began = 0, wait, threading.Event()

    def __call__(self, samples, rate, stop):
        self.n += 1
        self.began.set()
        return not stop.wait(self.wait)


def speaker(play=None, engine=None, **cfg):
    engine = engine or Tongue()
    s = so.Speaker({"live_speak": True, "live_headset": True, **cfg}, play=play or Played(), engines={"windows": engine, "supertonic": None})
    s.tongue = engine
    return s


@pytest.mark.parametrize("text, said", [
    ("**Berlin** ist die Hauptstadt.", "Berlin ist die Hauptstadt."),
    ("# Ergebnis\n- eins\n- zwei", "Ergebnis. eins. zwei."),
    ("Siehe [die Seite](https://a.de/x?y=1).", "Siehe die Seite."),
    ("Mehr: https://www.example.com/a/b?c=1", "Mehr: example.com"),
    ("Das ist der Code:\n```python\nprint(1)\n```\nFertig.", "Das ist der Code: Fertig."),
    ("| a | b |\n|---|---|\n| 1 | 2 |\nZwei Spalten.", "Zwei Spalten."),
    ("Erledigt ✅", "Erledigt."), ("", ""), ("```\nx\n```", "")])
def test_an_answer_as_somebody_would_read_it(text, said):
    assert so.plain(text) == said


def test_sentences_are_not_cut_in_abbreviations_and_dates():
    text = "Das kostet z. B. 3.50 Euro. Der Termin ist am 24. Dezember um 9.30 Uhr. Dr. Weber kommt auch!"
    assert so.sentences(text) == ["Das kostet z. B. 3.50 Euro.", "Der Termin ist am 24. Dezember um 9.30 Uhr.", "Dr. Weber kommt auch!"]


def test_only_the_first_two_sentences():
    assert so.short("Eins ist da. Zwei ist da. Drei ist da.") == ["Eins ist da.", "Zwei ist da."]
    long = "Der erste Teil ist schon recht lang und wird trotzdem vorgelesen, " + "danach kommt noch viel mehr " * 20 + "."
    assert len(so.short(long)) == 1 and len(so.short(long)[0]) <= so.CHARS + 1
    assert so.short("Kurz. " + "Sehr lang " * 60) == ["Kurz."]


@pytest.mark.parametrize("text, lang", [("Der Termin ist am Montag.", "de"), ("The meeting is on Monday.", "en"), ("Größe", "de")])
def test_the_language_is_the_answers(text, lang):
    assert so.language_of(text) == lang


@pytest.mark.parametrize("text, lang", [
    ("La lámpara cuesta 39 euros y llega el viernes.", "es"), ("Le colis arrive vendredi et il est gratuit pour vous.", "fr"), ("Il pacco arriva venerdì, non è in ritardo.", "it"),
    ("O pacote chega na sexta e não custa mais.", "pt"), ("Het pakket komt vrijdag aan en is niet duur.", "nl"), ("Paczka jest w drodze i dotrze w piątek.", "pl"),
    ("Paket cuma günü gelecek ve ücretsiz bir teslimat.", "tr"), ("Посылка придёт в пятницу.", "ru"), ("荷物は金曜日に届きます。", "ja"), ("包裹星期五到。", "zh"), ("पार्सल शुक्रवार को आएगा।", "hi"),
    ("Die Lampe von Mi kostet 39,99 € und ist auf mydealz am billigsten.", "de"), ("The lamp costs 39.99 euros, no other deal is better.", "en"),
    ("„La La Land“ ist ein Film mit Ryan Gosling.", "de"), ("„Las Vegas“ und „Los Angeles“ sind Städte in den USA.", "de")])
def test_other_languages_are_told_by_their_letters_and_small_words(text, lang):
    assert so.language_of(text) == lang


def test_nothing_is_said_while_it_is_off():
    s = speaker(live_speak=False)
    assert not s.say("Erledigt.") and s.tongue.said == [] and not s.busy


def test_it_says_sentence_by_sentence():
    p, quiet = Played(), []
    s = speaker(p)
    s.on_quiet = lambda: quiet.append(s.speaking)
    assert s.say("Eins ist da. Zwei ist da.")
    assert so.wait_quiet(s) and p.n == 2
    assert [t for t, _ in s.tongue.said] == ["Eins ist da.", "Zwei ist da."] and quiet == [False, False]


def test_stop_is_at_once_and_drops_what_waits():
    p = Played(wait=5)
    s = speaker(p)
    s.say("Eins ist da. Zwei ist da.")
    s.say("Und noch etwas.")
    assert p.began.wait(2) and s.speaking
    t = time.monotonic()
    s.stop()
    assert so.wait_quiet(s, 2) and time.monotonic() - t < 0.5 and p.n == 1
    p.wait = 0
    s.say("Danach geht es wieder.")
    assert so.wait_quiet(s) and p.n == 2


def test_the_next_sentence_waits_while_somebody_speaks():
    p, talks = Played(), [True]
    s = speaker(p)
    s.heard = lambda: talks[0]
    s.say("Eins ist da. Zwei ist da.")
    assert p.began.wait(2)
    time.sleep(0.4)
    assert p.n == 1 and not s.speaking
    talks[0] = False
    assert so.wait_quiet(s) and p.n == 2


def test_a_language_without_a_voice_is_silent_not_an_error():
    s = speaker(engine=Tongue("de"))
    s.say("The meeting is on Monday.")
    assert so.wait_quiet(s) and s.tongue.said == []


def test_an_engine_that_breaks_does_not_break_the_next_text():
    s = speaker()
    good = s.tongue.samples
    s.tongue.samples = lambda *a: (_ for _ in ()).throw(OSError("gone"))
    s.say("Eins ist da.")
    assert so.wait_quiet(s)
    s.tongue.samples = good
    s.say("Zwei ist da.")
    assert so.wait_quiet(s) and s.tongue.said


def _archive(names):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:bz2") as t:
        for n in names:
            info = tarfile.TarInfo(n)
            info.size = 3
            t.addfile(info, io.BytesIO(b"abc"))
    return data.getvalue()


def test_the_download_is_checked_and_unpacks_only_its_files(monkeypatch, tmp_path):
    monkeypatch.setattr(so, "super_dir", lambda: tmp_path / "voice")
    data = _archive(["x/" + n for n in so.SUPER["files"]] + ["x/../../evil.txt", "x/other.bin"])
    monkeypatch.setitem(so.SUPER, "sha256", hashlib.sha256(data).hexdigest())

    def fetch(url, dest, *_):
        dest.write_bytes(data)
    so.download_super(fetch=fetch)
    assert so.super_installed()
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == sorted((*so.SUPER["files"], "LICENSE-supertonic-3.txt"))


def test_a_damaged_download_leaves_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(so, "super_dir", lambda: tmp_path / "voice")
    with pytest.raises(RuntimeError, match="damaged"):
        so.download_super(fetch=lambda url, dest, *_: dest.write_bytes(b"something else"))
    assert not so.super_installed() and not list((tmp_path / "voice").iterdir())


# --- the mouth, the end, and the voice for answers ----------------------------------------
def test_the_mouth_follows_the_sound():
    rate = 16000
    loud, calm = np.full(rate // 2, 8000, np.int16), np.zeros(rate // 2, np.int16)
    curve = so.loudness(np.concatenate([loud, calm]), rate)
    assert len(curve) == 34 and curve[:16].min() > .9 and curve[17:].max() == 0
    assert so.loudness(np.zeros(0, np.int16), rate).size == 0 and so.loudness(calm, rate).max() == 0
    seen = []

    def play(samples, rate, stop):
        time.sleep(.1)
        seen.append(s.level())
        return True
    class Long(Tongue):
        def samples(self, text, voice="", lang=""):
            return np.full(16000, 9000, np.int16), 16000
    s = speaker(play=play, engine=Long())
    assert s.level() == 0
    s.say("Das Paket kommt am Freitag.")
    assert so.wait_quiet(s) and seen[0] > .9 and s.level() == 0


def test_it_tells_when_everything_is_said():
    ended = []
    s = so.Speaker({"assist_speak": True}, play=Played(), engines={"windows": Tongue(), "supertonic": None, "kartoffel": None}, wanted="assist_speak",
                   voice="assist_voice", on_end=lambda: ended.append(1))
    assert s.say("Eins ist da. Zwei auch.") and so.wait_quiet(s)
    time.sleep(.05)
    assert ended == [1]
    s.cfg["assist_speak"] = False
    assert s.say("Nein.") is False and s.say("Doch, der Knopf wurde gedrückt.", always=True)


def test_answers_are_read_by_the_most_natural_voice_unless_another_is_chosen():
    every = {"windows": Tongue(), "supertonic": Tongue(), "kartoffel": Tongue("de")}
    s = so.Speaker({}, engines=every, voice="assist_voice")
    assert s._engine("de") is every["kartoffel"] and s._engine("en") is every["windows"]
    every["voca"] = Tongue("en")                                    # the small English voice is there as well
    assert so.Speaker({}, engines=every, voice="assist_voice")._engine("en") is every["voca"]
    assert so.Speaker({"assist_voice": "kartoffel:f30"}, engines=every, voice="assist_voice")._engine("en") is every["voca"]      # his German voice reads no English
    s.cfg["assist_voice"] = "supertonic:3"
    assert s._engine("de") is every["supertonic"]
    live = so.Speaker({}, engines=every)
    assert live._engine("de") is every["windows"]


def test_the_german_voice_is_there_only_with_all_its_files(monkeypatch, tmp_path):
    import kartoffel_voice
    monkeypatch.setattr(so, "kartoffel_dir", lambda: tmp_path)
    assert not so.kartoffel_installed() and not so.kartoffel_offered()
    for name in kartoffel_voice.FILES:
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    assert so.kartoffel_installed() and "Sebastian Bodza" in so.credit()


def test_a_pack_of_another_language_is_found_named_and_offered(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(so, "voca_dir", lambda: tmp_path)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    monkeypatch.setattr(so, "kartoffel_offered", lambda: False)
    monkeypatch.setattr(so, "onecore_ready", lambda: False)
    assert so.voca_installed() == () and so.to_fetch() == []                     # nothing to offer without an address
    monkeypatch.setitem(so.VOCA, "en", {**so.VOCA["en"], "url": "https://example.org/en.tar.bz2"})
    assert so.to_fetch() == [("en", 15)]
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "voice.json").write_text(json.dumps({"files": ["sound.onnx"], "by": "n4ze3m <b>", "page": "https://example.org", "licence": "Apache-2.0", "voices": [
        {"id": "F2", "number": 0, "name": "x", "kind": "woman"}, {"id": "M2", "number": 1, "name": "y", "kind": "man"}]}), encoding="utf-8")
    assert so.voca_installed() == ()                                             # half a download is none
    (tmp_path / "en" / "sound.onnx").write_bytes(b"x")
    assert so.voca_installed() == ("en",) and so.to_fetch() == [] and "n4ze3m &lt;b&gt;" in so.credit() and so.ready()
    assert ("voca:en:F2", "English, woman 1", "en") in so.voices() and ("voca:en:M2", "English, man 1", "en") in so.voices()
    assert "n4ze3m" in so.credit("voca:en:F2") and so.credit("windows:Microsoft Katja") == ""
    # whoever chose a man for German gets a man in English
    assert so._fitting("kartoffel:m13", "en") == "voca:en:M2" and so._fitting("kartoffel:f30", "en") == so._fitting("", "en") == "voca:en:F2"
    assert so._fitting("windows:Microsoft Stefan", "en") == "voca:en:M2" and so._fitting("voca:en:F2", "en") == "voca:en:F2"


def test_numbers_are_put_into_words():
    import kartoffel_voice
    said = kartoffel_voice.spoken("Der Versand kostet 7,90 €, z. B. am 24.12. um 15:30 Uhr.")
    assert "sieben Euro neunzig" in said and "zum Beispiel" in said and not any(c.isdigit() for c in said)


def test_every_voice_introduces_itself_in_its_own_language():
    import assist_ui
    for lang, words in assist_ui.HELLO.items():
        assert so.language_of(words) == lang, words


@pytest.mark.parametrize("text, lang, other", [
    ("Die Datei ist jetzt gespeichert.", "en", True), ("The file is saved now.", "de", True), ("The file is saved now.", "en", False), ("Die Datei ist jetzt gespeichert.", "de", False),
    ("The video “Der Weg in die Zukunft und das Ende” is playing now.", "en", False), ("Das Video „How to fix it when you are out of time“ läuft.", "de", False), ("Deine ungelesenen Mails sind: Anna – Invoice und Tom – Lunch on Friday?", "en", True),
    ("Die Datei heißt jetzt „invoice“.", "en", True), ("The file is now called “Rechnung”.", "de", True), ("Bremen", "en", False), ("Die Welt", "en", False), ("", "en", False), ("Es sind 3.", "en", True), ("El archivo está guardado.", "es", False)])
def test_a_sentence_in_the_other_language_is_noticed(text, lang, other):
    assert so.in_the_other(text, lang) is other
