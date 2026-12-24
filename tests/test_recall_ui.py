"""The person's notes in the window "Recall": listed, beside their page, written, changed, deleted, saved."""
import json
import time
import types

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QMessageBox  # noqa: E402

import core  # noqa: E402
import i18n  # noqa: E402
import recall_store  # noqa: E402
import recall_ui  # noqa: E402
import theme  # noqa: E402
from test_gui import app  # noqa: E402,F401
from test_recall_agent import put  # noqa: E402

PAGE = "https://www.energie.example/pumpe"


def until(app, what, seconds=5):  # noqa: F811
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if what():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def page(app, tmp_path):  # noqa: F811
    was = i18n.language()
    i18n.set_language("de")
    store = recall_store.RecallStore(tmp_path / "recall.sqlite")
    put(store, PAGE, "Wärmepumpe im Altbau", ["Eine Wärmepumpe lohnt sich auch im Altbau.", "Unter 55 Grad arbeitet sie gut."], "2026-12-21T20:00")
    put(store, "https://b.example/x", "Andere Seite", ["Nichts davon."], "2026-12-20T10:00")
    now = int(time.time() * 1000)
    store.add_note("Heizungsbauer nach der Vorlauftemperatur fragen", PAGE + "/", "Wärmepumpe im Altbau", now - 60000, quote="Unter 55 Grad arbeitet sie gut.")
    store.add_note("Newsletter als Hörfassung", at=now - 90000000, app="WINWORD", window="Plan.docx - Word")
    shown = []
    assist = types.SimpleNamespace(store=store, cfg=dict(core.DEFAULT_CONFIG, recall_enabled=True), status=lambda: {"running": True, "connected": True, "browser": "Brave", "pages": 2, "blocks": 3,
                                   "bytes": 5e6, "last_batch_at": now}, show_place=lambda _w, hit: shown.append(hit), read_here=shown.append, shown=shown)
    p = recall_ui.RecallPage(assist)
    p.resize(1000, 700)
    p.load()
    assert until(app, lambda: p.rows)
    yield p
    p.close()
    store.close()
    i18n.set_language(was)


def choose(p, words):
    for i, r in enumerate(p.model.items):
        if words in r.get("line", "") + r.get("title", ""):
            p.list.setCurrentIndex(p.model.index(i))
            return r


def test_a_page_has_its_notes_beside_it(app, page):  # noqa: F811
    assert [r["notes"] for r in page.rows] == [1, 0]
    choose(page, "Altbau")
    assert until(app, lambda: "Vorlauftemperatur" in page.reader.mine.text()) and not page.reader.mine.isHidden()
    assert "Deine Notiz" in page.reader.mine.text() and "Vorlauftemperatur" not in page.view.toPlainText()
    choose(page, "Andere")
    assert until(app, lambda: "Nichts davon" in page.view.toPlainText()) and page.reader.mine.isHidden()
    page.grab()


def test_only_the_notes_and_their_place(app, page):  # noqa: F811
    page.notes_chip.click()
    assert until(app, lambda: len(page.rows) == 2 and page.rows[0].get("note")) and page.note.text() == "2 Notizen"
    page.grab()
    assert not page.read_btn.isVisibleTo(page) and "55 Grad" in page.view.toPlainText() and page.place_btn.isEnabled()
    page._place()
    assert page.assist.shown[0]["quote"] == "Unter 55 Grad arbeitet sie gut." and page.assist.shown[0]["url"].startswith(PAGE)
    choose(page, "Hörfassung")
    assert not page.place_btn.isEnabled() and "Plan.docx" in page.reader.title.text()
    page.search.setText("heizung vorlauf")
    page.load()
    assert until(app, lambda: len(page.rows) == 1) and "Heizungsbauer" in page.rows[0]["line"]


def test_written_changed_deleted_and_saved(app, page, tmp_path, monkeypatch):  # noqa: F811
    store, said = page.assist.store, []
    monkeypatch.setattr(theme, "ask_text", lambda _p, _t, _l, text="": (text + " und Preis", True))
    monkeypatch.setattr(theme, "ask", lambda _p, _t, text, *a: said.append(text) or QMessageBox.StandardButton.Yes)
    choose(page, "Andere")
    page.note_btn.click()
    assert store.notes(url="https://b.example/x")[0]["text"] == "und Preis" and store.notes(url="https://b.example/x")[0]["source"] == "typed"
    page.notes_chip.click()
    assert until(app, lambda: len(page.rows) == 3 and page.rows[0].get("note"))
    choose(page, "Hörfassung")
    page.note_btn.click()
    assert store.notes("Hörfassung")[0]["text"] == "Newsletter als Hörfassung und Preis"
    assert until(app, lambda: any("Hörfassung und Preis" in r["line"] for r in page.rows))
    file = tmp_path / "notes.json"
    monkeypatch.setattr(recall_ui.QFileDialog, "getSaveFileName", lambda *a: (str(file), ""))
    assert page.save_btn.isVisibleTo(page)
    page.save_btn.click()
    assert "Hörfassung" in json.dumps(json.loads(file.read_text("utf-8")), ensure_ascii=False)
    choose(page, "Hörfassung")
    page._forget("page")
    assert "Notiz" in said[-1] and store.count_notes() == 2 and until(app, lambda: len(page.rows) == 2)
    page._forget("everything")
    assert "Notizen" in said[-1] and until(app, lambda: store.count_notes() == 0 and not page.rows)
    assert "Notiz:" in page.empty.text.text()


class Kept:
    """The service's side of the window of what is kept."""

    def __init__(self):
        self.did, self.until, self.cloud = [], 0, False

    def what_is_kept(self):
        return {"pages": 367, "sites": 230, "notes": 7, "bytes": 40252048, "typed": 7, "since": 1792825078758, "days": 90, "paused": bool(self.until), "paused_until": self.until,
                "never": [{"key": "banking", "label": "Banken"}], "read": [], "own_sites": ["x.example"], "disk": "open", "cloud": self.cloud}

    def pause_for(self, minutes):
        self.until = int(time.time() * 1000) + minutes * 60000
        return self.until

    def go_on(self):
        self.until = 0

    def forget(self, what, host="", notes=False):
        self.did.append((what, host, notes))
        return {"texts": 1234, "notes": 2 if notes else 0}


def test_the_window_of_what_is_kept(app, monkeypatch):  # noqa: F811
    import conversations
    import recall_memory_ui
    was = i18n.language()
    i18n.set_language("de")
    dropped, asked, service = [], [], Kept()
    monkeypatch.setattr(conversations, "drop_backend", lambda b, **kw: dropped.append((b, sorted(kw))))
    monkeypatch.setattr(theme, "ask", lambda _p, _t, text, *a: asked.append(text) or QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(theme, "ask_text", lambda *a: ("https://www.Heise.de/x", True))
    w = recall_memory_ui.MemoryWindow(service)
    try:
        assert until(app, lambda: w.kept) and w.state.text() == "Recall liest mit" and "Nichts davon" in w.state_note.text()
        assert [x.text() for x in w.numbers.values()] == ["367", "230", "7", "40 MB"] and "nach 90 Tagen" in w.kept_note.text()
        assert w.never.text().startswith("Private Fenster, Passwörter und Kartennummern, Banken.") and "x.example" in w.never.text() and "Geräteverschlüsselung" in w.disk.text()
        w.pause_btn.click()
        assert until(app, lambda: w.state.text() == "Recall macht Pause") and w.pause_btn.text() == "Weiter mitlesen"
        w.pause_btn.click()
        assert until(app, lambda: w.state.text() == "Recall liest mit")
        w.forget_btns["site"].click()
        assert until(app, lambda: "1.234 Textstellen" in w.said.text()) and service.did == [("site", "heise.de", False)] and "heise.de" in asked[-1]
        w.forget_btns["everything"].click()
        assert until(app, lambda: len(service.did) == 2 and w.forget_btns["hour"].isEnabled()) and "7 Notizen" in asked[-1]
        assert dropped == [("recall", ["host"]), ("recall", [])]
        service.cloud = True
        w.load()
        assert until(app, lambda: "Cloud-Modell" in w.state_note.text())
        w.grab()
    finally:
        w.close()
        i18n.set_language(was)
