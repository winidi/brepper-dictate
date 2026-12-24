"""live_words.py: what a sentence is for, by the rules alone, on the invented
computer of pc_utterances.py. The sentences are in live_sentences.py."""
import pytest

import live_sentences as said
import live_words as lw
import pc_utterances
from live_words import Moment

FIELD = {"-": None, "mail": True, "doc": True, "chat": True, "web": False, "?": None}
SAME = {("command", "do"), ("do", "command")}         # slower or quicker, but the same thing happens


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    pc_utterances.invent(monkeypatch)


def sort(words, where="-", **k):
    last = where[1:] if where.startswith("<") else ""
    return lw.sort(words, Moment(question=where == "?", field=FIELD.get(where, True if last == "write" else None), last=last, **k))


def kind(h):
    return "unsure" if not h.sure else "fix:" + h.to if h.kind == "fix" else h.kind


def wrong(rows, **k):
    out = []
    for want, where, words in rows:
        got = kind(sort(words, where, **k))
        if got != "unsure" and got not in want and (want[0], got) not in SAME:
            out.append((want, got, words))
    return out


def test_the_rules_do_nothing_wrong_and_decide_most():
    rows = said.rows(said.SENTENCES)
    assert wrong(rows) == []
    left = [w for want, where, w in rows if kind(sort(w, where)) == "unsure"]
    assert len(left) <= 25, left


def test_what_is_said_to_others_is_never_acted_on():
    assert wrong(said.rows(said.OTHERS)) == []
    for where in ("mail", "chat", "web"):
        assert wrong([(k, where, w) for k, _, w in said.rows(said.OTHERS)]) == []


def test_always_ready_drops_everything_without_the_name():
    for want, where, words in said.rows(said.SENTENCES) + said.rows(said.OTHERS):
        h = sort(words, "-", always=True)
        assert h.kind == "stop" or "repper" in words or h.why == "no name", words
        if want[0] not in ("fix:none", "other", "yes", "no") and h.kind != "stop":
            assert sort("Brepper, " + words, "-", always=True).why != "no name", words


@pytest.mark.parametrize("heard, name, rest", [
    ("Brepper, öffne den Rechner.", "sure", "öffne den Rechner."), ("Prepper öffne den Rechner.", "maybe", "öffne den Rechner."),
    ("Hey Prepper, wie spät ist es?", "weak", "wie spät ist es?"), ("Drepper, mach lauter", "sure", "mach lauter"),
    ("Stop it, Brepper.", "sure", "Stop it"), ("Brepper Notiz, Milch kaufen", "sure", "Notiz, Milch kaufen"),
    ("Breppernotiz, Milch kaufen", "sure", "notiz, Milch kaufen"), ("Der Pfeffer ist alle.", "", "Der Pfeffer ist alle."),
    ("Brepper", "sure", ""), ("", "", "")])
def test_the_name(heard, name, rest):
    assert lw.name_in(heard) == (name, rest)


def test_what_only_sounds_like_the_name_does_nothing():
    """The recognition is told the name beforehand, so it hardly writes "Prepper" any more when Brepper was called."""
    assert sort("Prepper öffne den Rechner.", always=True).why == "no name"
    assert sort("Pepper, hol den Ball!", always=True).why == "no name"
    assert sort("Rapper aus Berlin sind gerade überall zu hören.", always=True).why == "no name"
    assert sort("Prepper haben immer Konserven im Keller.", always=True).why == "no name"


@pytest.mark.parametrize("words, kind_, about", [
    ("Brepper merkt ihr, dass die Rechnung am Freitag raus muss.", "note", "Die Rechnung am Freitag raus muss."),
    ("Brepper, schreibt ihr auf, dass die Rechnung am Freitag raus muss.", "note", "Die Rechnung am Freitag raus muss."),
    ("Notiz: Milch, Eier und Batterien.", "note", "Milch, Eier und Batterien."),
    ("Merk dir mal diese Seite für den Urlaub.", "note", "Diese Seite für den Urlaub."),
    ("Merk dir das.", "note", ""), ("Mach eine Notiz.", "note", ""),
    ("Schreib auf: der Handwerker kommt am Dienstag.", "note", "Der Handwerker kommt am Dienstag."),
    ("Idee für später: ein Video über Tastenkürzel.", "note", "Idee für später: ein Video über Tastenkürzel."),
    ("Erinner mich dran, dass ich den Zahnarzt anrufe.", "note", "Erinner mich dran, dass ich den Zahnarzt anrufe."),
    ("Brepper schreibt, Sehr geehrte Frau Schneider, vielen Dank für Ihre Nachricht.", "write",
     "Sehr geehrte Frau Schneider, vielen Dank für Ihre Nachricht."),
    ("Schreib vielen Dank für alles.", "write", "Vielen Dank für alles."),
    ("Put this in: the parcel was sent on Monday.", "write", "The parcel was sent on Monday."),
    ("Neue Zeile.", "write", "\n"), ("New paragraph", "write", "\n\n")])
def test_the_words_that_are_kept(words, kind_, about):
    h = sort(words, "mail")
    assert (h.kind, h.words, h.sure) == (kind_, about, True)


def test_merk_dir_das_means_the_sentence_before():
    h = sort("Merk dir das.", "<other")
    assert (h.kind, h.to) == ("fix", "note")


def test_stop_is_only_the_whole_sentence():
    for words in ("Stopp", "Halt!", "Brepper, stopp.", "Abrechen.", "Hör auf damit", "Stop, stop, stop", "Sei bitte still"):
        assert lw.is_stop(words), words
    for words in ("Stopp mal den Mixer, ich versteh nichts.", "Halt das mal fest", "Hör auf, deine Schwester zu ärgern!", "Abrechnung",
                  "Halt die Klappe zu", "Der Bus hält an der Haltestelle", ""):
        assert not lw.is_stop(words), words


def test_a_stop_with_a_word_after_it_is_still_a_stop():
    """"Stopp, es reicht" went off as a new task instead of ending the one that ran."""
    for words in ("Stopp, es reicht!", "Halt, das genügt mir.", "Stopp, jetzt ist genug", "Hör jetzt auf zu reden.", "Hör endlich auf",
                  "Hör bitte auf mit dem Vorlesen", "Stop, that's enough.", "Stop reading", "Stop talking to me"):
        assert lw.is_stop(words) and sort("Brepper, " + words).kind == "stop", words
        assert lw.sort("Brepper, " + words, Moment(always=True)).kind == "stop", words
    for words in ("Das reicht.", "Stopp, das reicht nicht für alle.", "Hör auf zu reden, wenn ich telefoniere", "Stop reading my letters",
                  "Es reicht, wenn du um vier kommst", "Das ist genug Mehl"):
        assert not lw.is_stop(words), words


def test_yes_counts_for_a_while_and_only_alone():
    assert sort("Ja, mach das.", "?").kind == "yes" and sort("Nein.", "?").kind == "no"
    assert sort("Ja, ich komme gleich, Schatz.", "?").kind != "yes"
    assert lw.sort("Ja.", Moment(question=True, late=True)).kind != "yes"
    assert lw.sort("Brepper, ja.", Moment(question=True, late=True)).kind == "yes"
    assert sort("Ja.").kind != "yes"


def test_corrections_need_something_to_correct():
    assert sort("Das war eine Notiz.", "<write").to == "note"
    assert sort("Das war eine Notiz.").kind != "fix"
    assert sort("Mach das rückgängig.", "<write").to == "none"
    assert sort("Mach das rückgängig.", "<command").kind == "command"      # pc_commands takes that one back


def test_closing_is_asked_back_without_the_name():
    assert sort("Mach das Fenster zu.").careful and not sort("Brepper, mach das Fenster zu.").careful
    assert not sort("Mach lauter.").careful and not sort("Mach den Tab zu.").careful


def test_dictating_takes_everything_but_the_name():
    on = sort("Diktat")
    assert (on.kind, on.words) == ("dictation", "on")
    assert sort("Mach den Tab zu.", "doc", dictating=True).kind == "write"
    assert sort("Brepper, mach den Tab zu.", "doc", dictating=True).kind == "command"
    assert sort("Diktat Ende.", "doc", dictating=True).words == "off"
    assert sort("Stopp.", "doc", dictating=True).kind == "stop"


@pytest.mark.parametrize("words, more", [
    ("Brepper, öffne bitte mal den", True), ("Hiermit möchte ich Ihnen mitteilen, dass", True), ("Please open the", True),
    ("I would like to book a table for.", True), ("Mach den Tab zu.", False), ("Fangt schon mal an.", False),
    ("Close this tab.", False), ("Und dann,", True), ("", False)])
def test_unfinished(words, more):
    assert lw.unfinished(words) is more


@pytest.mark.parametrize("words, cut", [
    ("Brepper, öffne bitte mal den.", True), ("Please open the", True), ("Can you look up the opening hours of the?", True),
    ("Schreib bitte eine Mail an Peter und", True), ("Und dann,", True),
    ("Stell die Seite auf Deutsch um.", False), ("Explain what inflation is.", False), ("Mach das.", False), ("", False),
    ("Ich habe neulich ein Video über Holzöfen gesehen, wo war das?", False), ("What are you looking for?", False)])
def test_half(words, cut):
    assert lw.half(words) is cut


def test_a_quick_no_no_no_is_heard_as_a_number():
    assert lw.is_stop("999 Stop.") and not lw.is_stop("999.") and not lw.is_stop("Um 9 stoppen wir.")


def test_nothing_much():
    for words in ("", "   ", "...", "?", "ähm", "Hm.", "a" * 3000, "Brepper", "1 2 3"):
        assert kind(sort(words)) in ("other", "unsure", "name")


@pytest.mark.parametrize("german, english, kind", [("Moment mal", "Hold on", "stop"), ("Halt die Klappe", "Shut up", "stop"), ("Nein, nicht", "No, don't", "stop"), ("Sag mir, worum es hier geht", "Tell me what this is about", "ask"),
                                                   ("Was war das für eine Seite, die ich gestern angesehen habe?", "What was that website I looked at yesterday?", "past")])
def test_the_same_in_both_languages(german, english, kind):
    assert [lw.sort(s).kind for s in (german, english)] == [kind, kind]
