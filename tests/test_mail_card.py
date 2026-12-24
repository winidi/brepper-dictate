"""The email as a sheet in the answer window (mail_card.py): what it shows, what typing into it does, and that nothing is cut off."""
import time

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLineEdit, QPushButton

import answer
import bot
import i18n
import mail_card
import mail_draft
import mail_ways
from test_gui import app, window, wait_for      # noqa: F401 — the fixtures
from test_look import cut_off

BODY = "Hallo Oliver,\n\ndie Besucher sind gestiegen. Den Graphen habe ich dir angehängt.\n\nViele Grüße\nMika"


def picture(w=900, h=460):
    from PyQt6.QtCore import QBuffer, QIODevice
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def draft(**kw):
    W = mail_ways.Way
    d = mail_draft.Draft(lang="de", subject="Mehr Besucher", body=BODY, state="ready", people=[mail_draft.Person("Oliver Falk", "oliver.falk@example.com")],
                         files=[mail_draft.File("C:/x/Graph.png", "Graph", picture())],
                         ways=[W("hermes", i18n.tr("Send with {name}", name="Hermes"), "Hermes", "send"), W("gmail", i18n.tr("Open in {name}", name="Gmail"), "Gmail", "open", False),
                               W("program", i18n.tr("Open in my mail program"), "Mail", "open", False)])
    for k, v in kw.items():
        setattr(d, k, v)
    return mail_draft.keep(d)


def shown(d, words="Die Mail ist fertig.", busy=False):
    win = answer.AnswerWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show_at(QPoint(10, 10), "Schreib eine Mail an Oliver Falk")
    win.can_stop = True
    win.add_cards([mail_draft.card(d)])
    if words:
        win.append_text(words)
    if not busy:
        win.finish()
    return win


def settle(app, seconds=0.15):      # noqa: F811
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def button(win, text):
    return next((b for b in win.findChildren(QPushButton) if b.text() == text and b.isVisibleTo(win)), None)


@pytest.fixture(autouse=True)
def clean():
    mail_draft.forget()
    before = i18n.language()
    yield
    i18n.set_language(before)


def test_the_sheet_fills_while_the_words_come(app):      # noqa: F811
    d = draft(state="writing", subject="", body="", ways=[])
    win = shown(d, words="", busy=True)
    settle(app)
    assert win.mail is not None and not win.mail.body.isEnabled() or win.mail.body.isReadOnly()
    d.changed(subject="Mehr Besucher", body="Hallo Oliver,")
    settle(app)
    assert win.mail.subject.text() == "Mehr Besucher" and win.mail.body.toPlainText() == "Hallo Oliver,"
    d.changed(body=BODY, state="ready")
    win.append_text("Fertig.")
    win.finish()
    settle(app)
    assert not win.mail.body.isReadOnly() and win.mail_open() and not win.over()
    win.close()
    assert d.listeners == []


def test_what_is_typed_is_what_goes(app):      # noqa: F811
    d = draft()
    win = shown(d)
    settle(app)
    win.mail.body.setPlainText("Hallo Oliver, ganz kurz.")
    win.mail.subject.setText("")
    QTest.keyClicks(win.mail.subject, "Neu")
    assert d.body == "Hallo Oliver, ganz kurz." and d.subject == "Neu"
    field = next(f for f in win.mail.findChildren(QLineEdit) if f is not win.mail.subject)
    field.setText("o.falk@example.org")
    field.editingFinished.emit()
    settle(app)
    assert (d.people[0].address, d.people[0].where) == ("o.falk@example.org", "typed")


def test_nobody_yet_the_field_takes_an_address(app):      # noqa: F811
    d = draft(people=[])
    win = shown(d)
    settle(app)
    field = next(f for f in win.mail.findChildren(QLineEdit) if f is not win.mail.subject)
    field.setText("anna.berger@example.com")
    field.editingFinished.emit()
    settle(app)
    assert [(p.name, p.address) for p in d.people] == [("Anna Berger", "anna.berger@example.com")]


def test_several_of_the_name_are_one_click_away(app):      # noqa: F811
    d = draft(people=[mail_draft.Person("Anna", "", "", [("Anna Berger", "anna.berger@example.com"), ("Anna Lindner", "a.lindner@example.org")])])
    win = shown(d)
    settle(app)
    i18n.set_language("en")
    send = next(b for b in win.findChildren(QPushButton) if b.isDefault() and b.isVisibleTo(win))
    assert not send.isEnabled()
    QTest.mouseClick(button(win, "Anna Lindner · a.lindner@example.org"), Qt.MouseButton.LeftButton)
    settle(app)
    assert (d.people[0].name, d.people[0].address) == ("Anna Lindner", "a.lindner@example.org")
    assert next(b for b in win.findChildren(QPushButton) if b.isDefault() and b.isVisibleTo(win)).isEnabled()


def test_the_buttons_say_their_words_and_the_way(app):      # noqa: F811
    i18n.set_language("de")
    d = draft()
    win = shown(d)
    settle(app)
    said = []
    win.follow_up_requested.connect(lambda words: said.append((words, d.next_way)))
    QTest.mouseClick(button(win, "Mit Hermes senden"), Qt.MouseButton.LeftButton)
    QTest.mouseClick(button(win, "Kürzer"), Qt.MouseButton.LeftButton)
    QTest.mouseClick(button(win, "Ohne Bild"), Qt.MouseButton.LeftButton)
    assert said == [("Mit Hermes senden", "hermes"), ("Mach sie kürzer", ""), ("Ohne das Bild bitte", "")]
    for words, way in said:
        assert way or mail_draft.about_the_open_one(words)
    assert not win.copy_btn.isVisibleTo(win) and not win.send_btn.isVisibleTo(win)


def test_while_the_question_is_open_only_yes_and_no_are_there(app):      # noqa: F811
    d = draft()
    win = shown(d, words="", busy=True)
    win.add_cards([bot.approval_card(mail_ways.question(d, d.ways[0], "run"))])
    settle(app)
    assert win.yes_btn.isVisibleTo(win) and not win.mail.actions.isVisibleTo(win) and not win.mail.small.isVisibleTo(win)
    assert "oliver.falk@example.com" in win.view.toPlainText() and "Graph" in win.view.toPlainText()


def test_sent_is_a_sheet_that_stays_as_it_is(app):      # noqa: F811
    d = draft()
    win = shown(d)
    d.changed(state="sent", done="Gesendet")
    settle(app)
    assert win.mail.body.isReadOnly() and not win.mail.actions.isVisibleTo(win) and win.mail.badge.done and win.over()


def test_the_email_is_in_what_the_history_keeps(app):      # noqa: F811
    d = draft()
    win = shown(d)
    settle(app)
    assert "die Besucher sind gestiegen" in win.mail_text() and "oliver.falk@example.com" in win.mail_text()
    assert "die Besucher sind gestiegen" not in win.view.toPlainText()          # the sheet shows it, not the words above it as well


def test_a_new_question_in_the_window_takes_the_email_away(app):      # noqa: F811
    win = shown(draft())
    settle(app)
    win.show_at(QPoint(10, 10), "Etwas anderes")
    assert win.mail is None


@pytest.mark.parametrize("lang", ["de", "en"])
@pytest.mark.parametrize("room", [980, 700, 640, 600])
@pytest.mark.parametrize("what", ["ready", "choose", "long", "file", "writing", "sent"])
def test_nothing_is_cut_off(app, monkeypatch, lang, room, what):      # noqa: F811
    i18n.set_language(lang)
    monkeypatch.setattr(answer.AnswerWindow, "_max_height", lambda self: room)
    kw = {"choose": {"people": [mail_draft.Person("Anna", "", "", [("Anna Berger", "anna.berger@example.com"), ("Anna Lindner", "a.lindner@example.org")])]},
          "long": {"body": "Ein ganzer Absatz mit vielen Wörtern, der sich über mehrere Zeilen zieht. " * 30, "check": ["25 %"]}, "file": {"files": [mail_draft.File("C:/x/Rechnung November.pdf", "Rechnung November.pdf")]},
          "writing": {"state": "writing", "body": "", "subject": ""}, "sent": {"state": "sent"}}.get(what, {})
    win = shown(draft(**kw))
    settle(app, 0.3)
    assert win.height() <= room and cut_off(win) == []
    m = win.mail
    parts = [win.view, m, win.input] if win.input.isVisibleTo(win) else [win.view, m]
    for a, b in zip(parts, parts[1:]):
        assert a.mapTo(win, QPoint(0, a.height())).y() <= b.mapTo(win, QPoint(0, 0)).y()
    parts = [m.subject, m.body, *(m.files.itemAt(i).widget() for i in range(m.files.count()))]
    for a, b in zip(parts, parts[1:]):                  # each below the other, nothing on top of anything
        assert a.mapTo(win, QPoint(0, a.height())).y() <= b.mapTo(win, QPoint(0, 0)).y()
    assert parts[-1].mapTo(win, QPoint(0, parts[-1].height())).y() <= m.sheet.mapTo(win, QPoint(0, m.sheet.height())).y()


def test_words_for_the_open_email_go_to_its_window(app, window):      # noqa: F811
    d = draft()
    win = shown(d)
    settle(app)
    win.backend, win.client = "pc", None
    window._answers.append(win)
    try:
        assert window._goes_on_in("schick sie ab") is win and window._goes_on_in("mach es kürzer") is win
        assert window._goes_on_in("öffne den Rechner") is None
        d.changed(state="sent")
        assert window._goes_on_in("schick sie ab") is None
    finally:
        window._answers.remove(win)
