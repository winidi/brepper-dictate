"""live_name.py: called, or talked about? The sentences are as speech recognition wrote them, with its commas."""
import pytest

import live_name
import pc_utterances
from live_name import called


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    pc_utterances.invent(monkeypatch)


@pytest.mark.parametrize("heard, words", [
    ("Brepper, öffne den Rechner.", "öffne den Rechner."), ("Brepper öffne den Rechner.", "öffne den Rechner."),
    ("Öffne den Rechner, Brepper.", "Öffne den Rechner"), ("Zeig mir bitte noch mal die Bilder vom letzten Sommer, Brepper.", "Zeig mir bitte noch mal die Bilder vom letzten Sommer"),
    ("Das ist mir viel zu laut. Brepper, mach mal leiser.", "mach mal leiser."), ("Sag mal, Brepper, wie wird das Wetter morgen?", "wie wird das Wetter morgen?"),
    ("Kannst du, Brepper, mal den Rechner öffnen?", "Kannst du mal den Rechner öffnen?"), ("So, und jetzt, Brepper, öffne bitte die Tabelle.", "öffne bitte die Tabelle."),
    ("Brepper merkt ihr, dass die Rechnung raus muss.", "merkt ihr, dass die Rechnung raus muss."), ("Brepper, ist heute Müllabfuhr?", "ist heute Müllabfuhr?"),
    ("Brepper, Licht an.", None), ("Brepper, Diktat ein.", "Diktat ein."), ("Brepper schreibt, Vielen Dank für Ihre Antwort.", "schreibt, Vielen Dank für Ihre Antwort."),
    ("Mach mal lauter Brepper.", "Mach mal lauter"), ("Wie viel sind 12 mal 34 Brepper?", "Wie viel sind 12 mal 34"),
    ("Yeah, one moment. Brepper, what's the weather tomorrow?", "what's the weather tomorrow?"), ("Find me a recipe for pancakes, Brepper.", "Find me a recipe for pancakes"),
    ("Zeig mir die Bilder vom letzten Sommerbrepper.", None), ("Breppernotiz, Milch kaufen.", "notiz, Milch kaufen.")])
def test_it_is_called(heard, words):
    call = called(heard)
    assert call.name == "sure" and (call.how, call.words) == ("to", words) if words else call.name == "sure" and call.how != "about"


@pytest.mark.parametrize("heard", [
    "Brepper hat gestern die ganze Mail für mich geschrieben.", "Brepper öffnet dann die Datei und sucht die Zahl raus.", "Brepper schließt manchmal das falsche Fenster, das nervt.",
    "Brepper kostet übrigens nichts.", "Das macht bei mir alles Brepper.", "Gestern hat Brepper mir den Rechner zugemacht.", "Brepper wird von einem kleinen Team gebaut.",
    "Ich sag dann immer, Brepper, mach mal lauter, und dann macht er das.", "Kann Brepper eigentlich auch Musik abspielen?", "Mit Brepper geht das viel schneller.",
    "Such mal im Internet nach Brepper.", "Der Brepper macht das schon.", "Hast du Brepper schon installiert?", "Installier dir doch mal Brepper.",
    "Brepper opens the file and finds the number.", "Brepper wrote that whole email for me.", "My dad talks to Brepper all day long."])
def test_a_sentence_about_it_is_never_certain(heard):
    """The model is asked at least, and where it reads like a sentence about it nothing happens without a yes."""
    call = called(heard)
    assert call.name == "sure" and call.how in ("about", "open")


@pytest.mark.parametrize("heard", ["Brepper hat gestern die ganze Mail geschrieben.", "Brepper kostet übrigens nichts.", "Kann Brepper eigentlich auch Musik abspielen?",
                                   "Ich sag dann immer, Brepper, mach mal lauter, und dann macht er das.", "Brepper opens the file and finds the number."])
def test_it_reads_like_a_sentence_about_it(heard):
    assert called(heard).statement


@pytest.mark.parametrize("heard", ["Pepper, hol den Ball!", "Peppa, mach bitte das Licht aus.", "Prepper, öffne den Rechner.", "Bretter, mach mal lauter.", "Bremer, mach mal lauter.", "Brother, turn it down."])
def test_what_sounds_like_it_is_only_near(heard):
    assert called(heard).name == "near"


@pytest.mark.parametrize("heard", ["Mach mal bitte die Tür zu.", "Frau Neumann, können Sie mir das bitte schicken?", "Papa, mach mal lauter!", "Bruder, mach mal lauter!", "Mein Brother kommt morgen.", "Der Brei ist fertig.", "", "..."])
def test_no_name_at_all(heard):
    call = called(heard)
    assert (call.name, call.how, call.words) == ("", "", heard)


def test_the_name_alone():
    assert called("Brepper?").how == called("Hey Brepper.").how == called("Ja gut, Brepper.").how == called("Das war gestern. Brepper.").how == "alone"


def test_an_order_right_before_the_name_is_known():
    assert (called("Öffne den Rechner. Brepper.").how, called("Öffne den Rechner. Brepper.").words) == ("alone", "Öffne den Rechner.")
    assert called("Das war gestern. Brepper.").words == ""


def test_another_name():
    assert live_name.another("Pepper, hol den Ball!") and live_name.another("Peppa, komm her.")
    assert not any(map(live_name.another, ("Brepper, hol den Ball!", "Bretter, hol den Ball!", "Trepper, hol den Ball!", "Hol den Ball!", "")))


def test_a_long_piece_is_looked_through_for_it():
    assert live_name.holds("und dann sagt er Brepper mach") and not live_name.holds("und dann sagt er bitte noch mal")
