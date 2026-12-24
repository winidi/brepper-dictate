"""The steps of a task in the answer window (step_trail.py)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import answer  # noqa: E402
import step_trail  # noqa: E402


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def win(app):
    w = answer.AnswerWindow()
    w.backend, w.quiet, w.can_stop = "pc", True, True
    w.show_at(QPoint(50, 50), "Search for a coffee machine")
    yield w
    w.close()


def shown(w):
    return [n for n in ("stop_btn", "close_btn", "copy_btn", "insert_btn", "input", "send_btn") if not getattr(w, n).isHidden()]


def test_while_it_works_the_steps_stand_there_and_stop_is_all_there_is(win):
    assert shown(win) == ["stop_btn", "close_btn"] and win.trail.isHidden()
    for s in ("Opening the shop", "Searching", "Searching", "Sorting"):
        win._on_step(s)
    assert win.trail.steps == ["Opening the shop", "Searching", "Sorting"] and not win.trail.isHidden()
    assert win.status.isHidden() and shown(win) == ["stop_btn", "close_btn"]


def test_afterwards_one_line_is_left_and_opens(win):
    for n in range(7):
        win._on_step(f"Step {n}")
    assert win.trail._lines() == ["Step 3", "Step 4", "Step 5", "Step 6"]
    win._on_chunk("Done.")
    win._on_done()
    assert win.trail._lines() == ["7 steps · 1 s"] and shown(win) == ["close_btn", "copy_btn", "input", "send_btn"]
    win.trail.open = True
    win.trail._again()
    assert len(win.trail._lines()) == 8 and win.trail.height() == 8 * step_trail.ROW
    win._on_step("too late")
    assert len(win.trail.steps) == 7
    win.start_follow_up("And now the cheapest")
    assert win.trail.steps == [] and win.trail.isHidden()


def test_an_answer_without_doing_anything_can_be_inserted(win):
    win._on_step("Reading the page")
    win._on_chunk("It is 2962 metres high.")
    win._on_done()
    assert "insert_btn" in shown(win)


def test_a_stopped_or_failed_task_says_so(win):
    win._on_step("Searching")
    win._on_failed("The local model stopped answering.")
    assert win.trail.summary().endswith("stopped")


def test_other_windows_stay_as_they_were(app):
    w = answer.AnswerWindow()
    w.backend = "bot"
    w.show_at(QPoint(50, 50), "What is this?")
    w._on_step("Searching the web")
    assert w.trail.isHidden() and w.status.text() == "Step 1 · Searching the web"
    assert "stop_btn" not in shown(w) and not {"copy_btn", "insert_btn"} & set(shown(w))       # nothing there to take yet
    w._on_chunk("Hello.")
    w._on_done()
    assert {"copy_btn", "insert_btn", "input", "send_btn"} <= set(shown(w))
    w.close()


@pytest.mark.parametrize("words, meant", [
    ("Ja.", True), ("Ja, bitte.", True), ("ja mach das", True), ("Okay.", True), ("Yes, go ahead", True), ("Schick es ab!", True),
    ("Nein.", False), ("Nein, nicht an Anna, an Tom", False), ("Stopp!", False), ("Lass das", False), ("Don't", False),
    ("Ja, aber ändere erst den Betreff", None), ("Jahreswagen", None), ("Öffne den Rechner", None), ("", None),
    ("Notiz", None), ("ja nein", None)])
def test_only_a_plain_yes_is_a_yes(words, meant):
    assert answer.yes_or_no(words) is meant


def ask(win):
    import bot
    import pc_agent
    asked = pc_agent.PcApproval("Clicking \u201cSend\u201d", "Send this?", "It goes to Anna.", "run")
    win._on_step("Writing the mail")
    win._on_cards([bot.approval_card(asked)])
    return asked


def test_a_question_has_two_real_buttons_and_no_link(win):
    got = []
    win.approval_answered.connect(lambda fields, choice: got.append((fields["request_id"], choice)))
    asked = ask(win)
    assert not win.yes_btn.isHidden() and not win.no_btn.isHidden() and not win.stop_btn.isHidden()
    assert "Allow once" not in win.view.toPlainText() and "Send this?" in win.view.toPlainText()
    assert win.trail.state == "waiting" and win.yes_btn.focusPolicy() == answer.Qt.FocusPolicy.NoFocus
    win.yes_btn.click()
    win.yes_btn.click()
    assert got == [(asked.request_id, "once")] and win.yes_btn.isHidden() and win.trail.state == "working"


def test_a_question_is_answered_by_voice(win):
    got = []
    win.approval_answered.connect(lambda fields, choice: got.append(choice))
    assert not win.said("Ja.")                          # nothing is asked
    ask(win)
    assert not win.said("Ja, aber erst der Betreff") and not win.yes_btn.isHidden()
    assert win.said("Nein, schick es lieber an Tom") and got == ["deny"]
    assert "Tom" in win.queued.text() and win.yes_btn.isHidden()
    ask(win)
    assert win.said("Ja, bitte.") and got == ["deny", "once"]
    ask(win)
    win._on_chunk("Done.")
    win._on_done()
    assert win.yes_btn.isHidden() and not win.said("Ja.")


def test_what_was_done_is_kept_with_the_conversation(win):
    for s in ("Opening the shop", "Clicking *Sort*"):
        win._on_step(s)
    assert win.done_steps() == ""                       # still at it
    win._on_chunk("Sorted.")
    win._on_done()
    assert "2 steps" in win.done_steps() and "Opening the shop \u2192 Clicking" in win.done_steps()
    win.start_follow_up("And now?")
    assert "Opening the shop" in win._prefix and win._prefix.count("---") == 1
    win.can_stop = False
    assert win.done_steps() == ""
