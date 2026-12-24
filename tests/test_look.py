"""No word is cut off: every window is built in English and German, at its
smallest and its usual size, and each button, box and line of text is measured.

With BREPPER_LOOK=<folder> the windows are also saved there as pictures."""
import os
import re

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QFont, QFontInfo, QTextDocument
from PyQt6.QtWidgets import QAbstractButton, QCheckBox, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton, QTabBar, QToolButton, QWidget

import answer
import assist_ui
import bot
import fetch
import gui
import i18n
import live_ui
import loads
import local_stt
import theme
import this_pc
import welcome
from test_gui import app, window  # noqa: F401 — the fixtures

LOOK = os.environ.get("BREPPER_LOOK", "")


def words(w):
    text = w.text() if hasattr(w, "text") else ""
    if isinstance(w, QLabel) and Qt.mightBeRichText(text):
        doc = QTextDocument()
        doc.setHtml(text)
        return doc.toPlainText()
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def cut_off(top) -> list:
    """What a person cannot read whole in this window: (kind, text, has, needs)."""
    out = []
    for w in [top, *top.findChildren(QWidget)]:
        if not w.isVisibleTo(top) or w.width() < 2 or w.height() < 2:
            continue
        text, has, needs = words(w).strip(), w.contentsRect().width(), 0
        fm = w.fontMetrics()
        if isinstance(w, (QPushButton, QToolButton, QCheckBox, QRadioButton)) and text:
            needs = w.sizeHint().width() if not isinstance(w, (QCheckBox, QRadioButton)) or "\n" not in text else 0
            if w.height() < fm.height():
                out.append((type(w).__name__, "TOO LOW " + text, w.height(), fm.height()))
        elif isinstance(w, QLabel) and text and w.pixmap().isNull():
            if w.wordWrap():
                need_h = w.heightForWidth(w.width())
                if need_h > w.height() + 2:
                    out.append(("QLabel", "TOO LOW " + text[:60], w.height(), need_h))
                needs = max((fm.horizontalAdvance(x) for x in re.split(r"[\s\u200b]+", text)), default=0)
            else:
                needs = max(fm.horizontalAdvance(line) for line in text.split("\n"))
        elif isinstance(w, QComboBox):
            needs = fm.horizontalAdvance(w.currentText()) + 30
        elif isinstance(w, QTabBar):
            for i in range(w.count()):
                if w.tabRect(i).width() < fm.horizontalAdvance(w.tabText(i)):
                    out.append(("QTabBar", w.tabText(i), w.tabRect(i).width(), fm.horizontalAdvance(w.tabText(i))))
        elif isinstance(w, QPlainTextEdit) and w.placeholderText() and not w.toPlainText() and w.viewport().height() < 2.5 * fm.lineSpacing():       # a taller one wraps it
            text, has = w.placeholderText(), w.viewport().width() - 2 * int(w.document().documentMargin())
            needs = fm.horizontalAdvance(text)
        elif isinstance(w, QLineEdit) and not w.text() and w.placeholderText():
            needs, text = fm.horizontalAdvance(w.placeholderText()) + 8, w.placeholderText()
        if needs > has + 1 and not w.property("mayElide"):
            out.append((type(w).__name__, text[:80], has, needs))
        # reaches out of its window
        at = w.mapTo(top, QPoint(0, 0)) if w is not top else QPoint(0, 0)
        if w is not top and isinstance(w, QAbstractButton) and not _in_scroller(w, top) and (at.x() < 0 or at.x() + w.width() > top.width() + 1):
            out.append((type(w).__name__, "OUT OF THE WINDOW " + text, top.width(), at.x() + w.width()))
    return out


def _in_scroller(w, top):
    while w is not None and w is not top:
        if w.inherits("QAbstractScrollArea"):
            return True
        w = w.parentWidget()
    return False


def answers(state):
    win = answer.AnswerWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show_at(QPoint(10, 10), "Wie lange dauert die Kartoffelsuppe?")
    win.set_sign("Lokal", theme.TEXT_FAINT)
    win.can_read = True
    win.minimize_btn.show()
    if state == "speaks":
        win.append_text("Das Paket kommt am Freitag.")
        win.finish()
        win.show_voice(True, muted=True)
    elif state == "works":
        win.can_stop = True
        win._update_buttons()
        win.show_progress("Öffne die Seite")
        win.show_progress("Suche nach dem Preis")
    elif state in ("asks", "hermes"):
        win.streaming = win.can_stop = True
        asked = bot.Approval("Klick auf „Senden“ in Mail", "Danach lässt sie sich nicht zurückholen.", "run", "q1")
        if state == "asks":
            asked.title = "Soll ich die Nachricht an Anna senden?"
        win.add_cards([bot.approval_card(asked)])
    elif state == "error":
        win.show_error("Kein lokales Modell antwortet. Schau in den Einstellungen nach.")
    elif state == "long":
        win.resume = ["claude", "--resume", "x"]
        win.set_pin(True, "page")
        win.append_text("Das ist eine längere Antwort mit vielen Wörtern. " * 6)
        win.finish()
    elif state != "waits":
        win.append_text("Die Suppe dauert 45 Minuten.")
        win.append_text(bot.More())
        win.append_text("Davon kochst du 30 Minuten, 15 Minuten brauchst du zum Schälen und Schneiden.")
        win.finish()
    return win


def setup(window, page, card="weak"):  # noqa: F811
    """The set-up (welcome.py) at one page, in all it can say there. card: what this computer has."""
    out = []
    for state in range(4 if page == "try" else 2):
        cfg = dict(window.cfg, provider="parakeet_local", mode="ptt", do_key="ctrl_r", pc_enabled=bool(state) or page == "brain")
        speech, brain = loads.Load(None), loads.Load(None)
        dlg = welcome.WelcomeDialog(cfg, lambda code: False, cfg.update, None, speech, brain, lambda s=state: s == 1 and page == "browser", page)
        dlg._watch.stop()
        dlg._mic = this_pc.BLOCKED if state == 2 else this_pc.OK
        if page == "try":
            speech.state, speech.text, speech.share = [(loads.LOADING, "212 / 671 MB · 14.2 MB/s · 32 s", .3), (loads.WAITING, fetch.Trouble("offline").args[0], .3),
                                                       (loads.FAILED, str(fetch.Trouble("page")), None), (loads.READY, "", 1.0)][state]
            if state == 3:
                dlg.heard("Hallo, heute schreibe ich mit meiner Stimme.")
        if page == "do" and state:
            dlg.heard("Öffne den Rechner und schreib mir eine Einkaufsliste.")
        if page == "brain":
            dlg.way = "own" if card == "strong" else "cloud"
            brain.state, brain.text, brain.share = (loads.LOADING, "1200 / 6976 MB · 14.2 MB/s", .17) if state else (loads.IDLE, "", None)
        dlg._refresh()
        out.append(dlg)
    return out


def built(name, window):  # noqa: F811
    if name.startswith("answer "):
        return [answers(name.split()[1])]
    if name == "main":
        return [gui.MainWindow()]
    if name == "history":
        return [gui.HistoryWindow(window)]
    if name.startswith("settings"):
        dialog = gui.SettingsDialog(dict(window.cfg, recall_enabled=True, pc_enabled=True), window)
        tabs = next(t for t in dialog.findChildren(QTabBar))
        tabs.setCurrentIndex(int(name.split()[1]))
        return [dialog]
    if name.startswith("setup"):
        return setup(window, *name.split()[1:])
    if name == "pill":
        pill = live_ui.Pill()
        pill.show_state("listening")
        return [pill]
    if name == "flash":
        flash = assist_ui.Flash()
        return [flash]
    raise KeyError(name)


NAMES = ["setup hello", "setup try", "setup do", "setup brain", "setup brain strong", "setup browser", "setup all", "main", "history", "answer done", "answer asks", "answer hermes", "answer error", "answer waits", "answer works", "answer speaks", "answer long", "pill", *(f"settings {i}" for i in range(6))]


@pytest.mark.parametrize("lang", ["en", "de"])
@pytest.mark.parametrize("name", NAMES)
def test_no_word_is_cut_off(app, window, name, lang, monkeypatch):  # noqa: F811
    if QFontInfo(QFont("Segoe UI")).family() != "Segoe UI" and not LOOK:
        pytest.skip("without the fonts of the computer nothing can be measured")
    before = i18n.language() if hasattr(i18n, "language") else "en"
    i18n.set_language(lang)
    plain = app.styleSheet(), app.style().objectName(), app.palette(), app.font()
    theme.apply(app)
    bad = []
    if name.startswith("setup"):
        monkeypatch.setattr(this_pc, "graphics", lambda: ("NVIDIA GeForce RTX 4070", 12.9, "32.0.15.9636") if "strong" in name else ("Intel(R) UHD Graphics", .1, ""))
        monkeypatch.setattr(this_pc, "microphone", lambda: this_pc.OK)
        monkeypatch.setattr(local_stt, "model_installed", lambda model="": False)
    try:
        for n, top in enumerate(built(name, window)):
            top.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            top.show()
            sizes = [("usual", None), ("smallest", top.minimumSizeHint().expandedTo(top.minimumSize()))]
            for what, size in sizes[:1] if name == "pill" else sizes:
                if size is not None:
                    top.resize(size)
                for _ in range(20):
                    app.processEvents()
                if LOOK:
                    top.grab().save(os.path.join(LOOK, f"{name.replace(' ', '_')}{n or ''}_{lang}_{what}.png"))
                bad += [(what, *b) for b in cut_off(top)]
            top.hide()
    finally:
        app.setStyleSheet(plain[0])
        app.setStyle(plain[1])
        app.setPalette(plain[2])
        app.setFont(plain[3])
        i18n.set_language(before)
    assert not bad, "\n".join(map(str, bad))
