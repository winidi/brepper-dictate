"""polish.greeting_apart: an email's greeting stands on a line of its own, whatever the model did."""
import pytest

import core
import i18n
import pie
import polish

EMAIL = next(m["instructions"] for m in pie.DEFAULT_MODES if m["name"] == "Email")


@pytest.mark.parametrize("line", [
    "Hallo Herr Brandt, ", "Hallo Herr Dr. Brandt, ", "Hallo, ", "Hi Anna,  ", "Guten Tag Frau Prof. Dr. Lindner, ", "Hello Mr. J. Smith, ",
    "Sehr geehrte Damen und Herren, ", "Sehr geehrte Frau Berger, sehr geehrter Herr Wolf, ", "Liebe Kolleginnen und Kollegen, ", "Lieber Jonas, ",
    "Liebe alle, ", "Dear [Name], ", "Dear all, ", "hallo Peter, "])
@pytest.mark.parametrize("subject", ["", "Betreff: Heizung, dritter Stock\n\n", "Subject: Heating\n"])
def test_the_text_begins_after_a_blank_line(line, subject):
    out = polish.greeting_apart(f"{subject}{line}die Heizung ist kaputt, seit gestern.\nHallo Peter, das bleibt.", EMAIL)
    assert out == f"{subject}{line.rstrip()}\n\ndie Heizung ist kaputt, seit gestern.\nHallo Peter, das bleibt."
    assert polish.greeting_apart(out, EMAIL) == out


@pytest.mark.parametrize("out", [
    "Hallo Herr Brandt,\n\ndie Heizung ist kaputt.", "Hallo Herr Brandt,\ndie Heizung ist kaputt.", "Hallo Herr Brandt,", "Hallo Herr Brandt, ",
    "Hallo Herr Brandt. Die Heizung ist kaputt, seit gestern.", "Hallo Herr Brandt! Die Heizung ist kaputt, seit gestern.",
    "Hallo Anna, Peter und Jonas, die Heizung ist kaputt.", "Hi Anna, Peter, the heating is broken.",
    "Betreff: Hallo Welt, Teil 2\n\nDie Heizung ist kaputt, seit gestern.", "Liebe geht durch den Magen, sagt man.",
    "Die Heizung ist kaputt, sagt Hallo Peter, er kommt.", "Hinweis zur Heizung, sie ist kaputt.", ""])
def test_what_is_right_already_or_not_certain_stays(out):
    assert polish.greeting_apart(out, EMAIL) == out


def test_english_goes_on_with_a_capital():
    assert polish.greeting_apart("Hi Anna, I am late.", EMAIL) == "Hi Anna,\n\nI am late."
    assert polish.greeting_apart("Hi Anna, Peter is late, sorry.", EMAIL) == "Hi Anna,\n\nPeter is late, sorry."


def test_only_an_email_is_touched():
    text = "Hallo Peter, ich komme morgen."
    german = i18n.DE[EMAIL]
    assert polish.greeting_apart(text, german) != text
    for mode in ["", "Translate the text into natural English.", "Answer in the style of a short e-mail.",
                 *(m["instructions"] for m in pie.DEFAULT_MODES if m["name"] != "Email")]:
        assert polish.greeting_apart(text, mode) == text
    own = "Mach daraus eine E-Mail an meinen Chef."
    assert polish.greeting_apart(text, own) == text                         # nothing shows that it is one
    assert polish.greeting_apart("Betreff: Morgen\n\n" + text, own) == "Betreff: Morgen\n\nHallo Peter,\n\nich komme morgen."


def test_the_circle_writes_it_that_way(monkeypatch):
    class Model:
        def wait_ready(self, timeout=None):
            return True

        def error(self):
            return ""

        def chat(self, messages, max_tokens, timeout):
            return "Betreff: Heizung\n\nHallo Herr Brandt, die Heizung ist kaputt."
    monkeypatch.setattr(polish, "get_server", lambda cfg: Model())
    cfg = dict(core.DEFAULT_CONFIG, polish_enabled=True)
    assert polish.polish(cfg, "schreib herrn brandt die heizung ist kaputt", mode=EMAIL, signature="Grüße\nBen") == \
        "Betreff: Heizung\n\nHallo Herr Brandt,\n\ndie Heizung ist kaputt.\n\nGrüße\nBen"
    assert polish.polish(cfg, "x", mode="", signature="").endswith("Hallo Herr Brandt, die Heizung ist kaputt.")
