"""What the person decides (pause, forget, what is kept), where a note belongs, what the extension asks for, and the words of
a PDF."""
import base64
import json
import time
from types import SimpleNamespace as Win

import pytest

import assist_service as sv
import core
import pc_windows
import recall_controls as rc
import recall_pdf
import recall_show
import recall_store as rs
from recall_server import BridgeError
from test_assist_service import cfg, folders, page, secret  # noqa: F401 — the fixture
from test_recall_server import Ws, until

NOW = int(time.time() * 1000)
PUMP = "https://www.energie-fachberater.de/heizung/waermepumpe-im-altbau.php"
HERE = {"front": True, "tab": 3, "url": PUMP, "title": "Wärmepumpe im Altbau", "quote": "Die Vorlauftemperatur liegt unter 55 Grad.", "marked": False,
        "lines": ["davor", "danach"], "heading": "Heizkörper", "second": None, "pdfPage": None}


class Line:
    """The bridge, with the answers of a browser."""

    def __init__(self, **answers):
        self.answers, self.asked, self.pushed = answers, [], 0

    def connected(self):
        return bool(self.answers)

    def clients(self):
        return []

    def stranger(self):
        return False

    def call(self, op, timeout=10, **args):
        self.asked.append((op, args))
        a = self.answers[op]
        if isinstance(a, Exception):
            raise a
        return a

    def push_settings(self, wait=0.0):
        self.pushed += 1


@pytest.fixture
def service(tmp_path, monkeypatch):
    s = sv.AssistService({**core.DEFAULT_CONFIG, "recall_enabled": True})
    s.bridge = Line(place=HERE)
    s.store = rs.RecallStore(tmp_path / "recall.sqlite")
    s.store.on_notes = s._told_extension
    monkeypatch.setattr(pc_windows, "front", lambda own=False: None)
    yield s
    s.store.close()


def win(title, exe="chrome", program="Google Chrome", own=False):
    return Win(title=title, exe=exe, program=program, own=own, hwnd=5)


# ------------------------------------------------------------------ where a note belongs
def test_a_note_goes_to_the_page_in_front(service):
    n = service.add_note("Heizkörper im Flur zuerst", win("Wärmepumpe im Altbau - Google Chrome"))
    assert (n["url"], n["quote"], n["heading"], n["app"]) == (PUMP, HERE["quote"], "Heizkörper", "Google Chrome")
    assert n["lines"] == ["davor", "danach"] and not n["marked"] and n["window"] == ""
    assert service.bridge.pushed == 1, "the extension hears of the sign"


@pytest.mark.parametrize("window, place", [
    (win("Etwas ganz anderes - Google Chrome"), HERE),                              # a private window beside the one with the extension
    (win("Wärmepumpe im Altbau — Mozilla Firefox", "firefox", "Firefox"), {"closed": True, "front": False, "title": ""}),
    (win("Meine Bank - Google Chrome"), {"closed": True, "front": True, "title": ""}),
    (win("Neuer Tab - Google Chrome"), BridgeError("no", "timeout"))])
def test_a_browser_window_nobody_vouches_for_leaves_no_title(service, window, place):
    service.bridge.answers["place"] = place
    n = service.add_note("Daran denken", window)
    assert (n["url"], n["title"], n["window"], n["quote"]) == ("", "", "", "") and n["app"] == window.program


def test_a_page_whose_count_of_news_changed_or_without_a_title(service):
    service.bridge.answers["place"] = {**HERE, "title": ""}
    assert service.note_place(win("www.energie-fachberater.de/heizung - Google Chrome"))["url"] == PUMP
    service.bridge.answers["place"] = {**HERE, "front": False}
    assert service.note_place(win("Wärmepumpe im Altbau - Google Chrome"))["url"] == PUMP       # Brepper's answer lies in front
    assert service.note_place(None) == {"app": ""}, "without a window only what is really in front counts"
    service.bridge.answers["place"] = HERE
    assert service.note_place(None)["url"] == PUMP


def test_another_program_gives_its_window(service):
    n = service.add_note("Zeile 4 prüfen", win("Angebot.docx - Word", "winword", "Word"))
    assert (n["app"], n["window"], n["url"]) == ("Word", "Angebot.docx - Word", "")
    assert service.bridge.asked == [], "the browser is not asked for a note in Word"
    assert service.note_place(win("Brepper", "brepper", "Brepper", own=True)) == {"app": ""}


def test_a_password_manager_gives_nothing(service, monkeypatch):
    import pc_guard
    monkeypatch.setattr(pc_guard, "kept_out", lambda app="", program="", url="", own=(): app == "keepassxc", raising=False)
    assert service.note_place(win("Tresor.kdbx - KeePassXC", "keepassxc", "KeePassXC")) == {"app": ""}


def test_a_note_with_a_place_taken_before(service):
    place = service.note_place(win("Wärmepumpe im Altbau - Google Chrome"))
    service.bridge.answers["place"] = {**HERE, "url": "https://anderswo.de/"}
    assert service.add_note("Erst nachrechnen", place=place, source="live")["url"] == PUMP
    with pytest.raises(rc.NoteError):
        service.add_note("  …", place=place)


def test_notes_need_recall(service):
    store, service.store = service.store, None
    with pytest.raises(rs.StoreError):
        service.add_note("x")
    service.store = store


def test_showing_a_note_opens_its_place(service, monkeypatch):
    seen = []
    monkeypatch.setattr(recall_show, "show", lambda hit, bridge=None: seen.append(hit) or recall_show.Shown("exact"))
    n = service.add_note("x1", win("Wärmepumpe im Altbau - Google Chrome"))
    assert service.show_note(n["id"]).how == "exact" and seen[0]["url"] == PUMP and seen[0]["quote"] == HERE["quote"]


def test_a_note_in_a_video_or_pdf_opens_there():
    opened = []
    bridge = Win(connected=lambda: True, call=lambda op, timeout=0, **a: opened.append((op, a["url"])) or {"url": a["url"]})
    recall_show.show(recall_show.of_note({"url": "https://www.youtube.com/watch?v=abcdefghijk", "second": 754, "quote": "Kapitel"}), bridge)
    recall_show.show(recall_show.of_note({"url": "https://a.de/datei?id=7", "pdf_page": 12}), bridge)
    assert [(op, u) for op, u in opened] == [("open", "https://www.youtube.com/watch?v=abcdefghijk&t=754s"), ("open", "https://a.de/datei?id=7#page=12")]


# ------------------------------------------------------------------ what the extension asks
def test_the_notes_of_a_page_for_its_sign(service):
    service.add_note("Eins", place={"url": PUMP + "?utm_source=x"})
    service.add_note("Anderswo", place={"url": "https://a.de/"})
    got = service.on_want({"want": "notes", "url": PUMP})["notes"]
    assert [n["text"] for n in got] == ["Eins"] and got[0]["when"]
    assert service.on_want({"want": "notes", "url": "about:blank"}) == {"notes": []}
    assert service._extension_settings()["notes"] == {PUMP: 1, "https://a.de/": 1}
    service._cfg["recall_note_signs"] = False
    assert service._extension_settings()["notes"] is False


def test_a_note_typed_in_the_browser(service):
    assert service.on_want({"want": "add", "text": "Getippt", "place": {**HERE, "second": "7", "lines": "x"}}) == {"ok": True}
    assert service.on_want({"want": "add", "text": "Von einer Bank", "place": {"closed": True, "url": PUMP, "title": "Konto"}}) == {"ok": True}
    a, b = service.notes()
    assert (a["text"], a["url"], a["title"]) == ("Von einer Bank", "", "") and (b["url"], b["source"], b["lines"]) == (PUMP, "browser", [])
    assert "error" in service.on_want({"want": "add", "text": " ", "place": {}})
    assert "error" in service.on_want({"want": "something"})
    service._cfg["recall_enabled"] = False
    assert service.on_want({"want": "notes", "url": PUMP}) == {"error": "off"}


def test_the_line_carries_questions_both_ways(folders):  # noqa: F811
    service = sv.AssistService()
    try:
        c = cfg(recall_enabled=True)
        assert service.apply(c, wait=10)
        ws = Ws(c["assist_port"], hello={}, secret=secret())
        assert ws.json()["notes"] == {}
        ws.send(json.dumps({"want": "add", "ask": 1, "text": "Über die Leitung", "place": HERE}))
        got = [ws.json(), ws.json()]
        assert {m["op"]: m for m in got}["answer"]["ok"] is True and {m["op"]: m for m in got}["settings"]["notes"] == {PUMP: 1}
        ws.send(json.dumps({"want": "notes", "ask": 2, "url": PUMP}))
        m = ws.json()
        assert m["ask"] == 2 and m["notes"][0]["text"] == "Über die Leitung"
        ws.send(json.dumps({"want": "notes", "ask": True}))          # no number: no answer, and the line lives on
        ws.send(json.dumps({"want": "nothing", "ask": 3}))
        assert ws.json() | {"id": 0} == {"id": 0, "op": "answer", "ask": 3, "error": "unknown"}
    finally:
        service.stop()


# ------------------------------------------------------------------ PDF files
def pdf_of(*pages):
    """A small PDF: for each page its lines."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for i, lines in enumerate(pages):
        draw = b"BT /F1 11 Tf 50 780 Td 14 TL " + b" ".join(b"(" + x.encode("cp1252") + b") Tj T*" for x in lines) + b" ET"
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objects.append(b"<< /Length " + str(len(draw)).encode() + b" >>\nstream\n" + draw + b"\nendstream")
    out, at = b"%PDF-1.4\n", []
    for n, o in enumerate(objects, 1):
        at.append(len(out))
        out += f"{n} 0 obj\n".encode() + o + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()


RULES = pdf_of(["Hausordnung der Wohnanlage", "Die Ruhezeit beginnt um 22 Uhr und endet morgens um sechs, an Sonn- und Feier-",
                "tagen erst um acht. Musik ist dann nur in Zimmerlautstärke erlaubt.", "", "1. Treppenhaus"],
               ["2. Waschküche", "Die Waschmaschine kostet 1,50 Euro je Waschgang, bezahlt wird mit Marken vom", "Hausmeister Kröger."])


def test_a_pdf_that_was_read_is_found_with_its_page(service):
    url = "https://hausverwaltung.example/dateien?id=77"
    service.bridge.answers["pdf"] = {"url": url + "#page=1", "pdf": base64.b64encode(RULES).decode()}
    want = {"want": "pdf", "url": url, "sid": "t1", "title": "dateien", "startedAt": NOW}
    assert service.on_want(want) == {"ok": True}
    hit = service.store.search("was kostet die Waschmaschine")["hits"][0]
    assert "1,50 Euro je Waschgang, bezahlt wird mit Marken vom Hausmeister Kröger." in json.dumps(hit, ensure_ascii=False)
    assert hit["link"] == url + "#page=2" and hit["title"] == "Hausordnung der Wohnanlage"
    assert recall_show.pdf_page(hit) == 2 and recall_show._pdf(hit["page_url"], hit)
    assert "Feiertagen erst um acht" in service.store.page_text(hit["page"])
    n = service.store.counts()["blocks"]
    assert service.on_want(want) == {"ok": True} and service.store.counts()["blocks"] == n, "the same file again is the same texts"


def test_a_pdf_is_asked_for_again_or_left(service):
    url = "https://a.example/a.pdf"
    want = {"want": "pdf", "url": url, "sid": "t1", "title": "", "startedAt": NOW}
    for answer, said in ((BridgeError("x", "timeout"), {"again": True}), (BridgeError("The file is too large.", "refused"), {"ok": False}),
                         ({"url": "https://b.example/", "pdf": ""}, {"again": True}), ({"url": url, "pdf": base64.b64encode(b"%PDF broken").decode()}, {"ok": False})):
        service.bridge.answers["pdf"] = answer
        assert service.on_want(want) == said
    service.pause_for(5)
    service.bridge.asked.clear()
    assert service.on_want(want) == {"again": True} and service.bridge.asked == []


def test_the_lines_of_a_pdf_become_paragraphs():
    text = ("[Page 1]\nWärmebrücken im Altbau\nWer eine Fassade dämmt, muss an die Anschlüsse denken, sonst sammelt sich dort\n"
            "Feuchtigkeit, und nach zwei Wintern steht der Schimmel in der Ecke hinter dem Schrank.\n• Fensterlaibungen mit zwei Zentimetern dämmen, sonst bleibt die Kante kalt\n"
            "• Rollladenkästen abdichten\n\n[Page 2]\nEnde")
    got = recall_pdf.passages(text)
    assert got[0] == (1, "Wärmebrücken im Altbau") and got[1][1].endswith("hinter dem Schrank.") and got[1][1].startswith("Wer eine")
    assert [p for _, p in got[2:4]] == ["• Fensterlaibungen mit zwei Zentimetern dämmen, sonst bleibt die Kante kalt", "• Rollladenkästen abdichten"]
    assert got[-1] == (2, "Ende")
    assert max(len(p) for _, p in recall_pdf.passages("[Page 1]\n" + "Ein Satz mit sieben Wörtern steht hier. " * 200)) <= recall_pdf.PASSAGE


# ------------------------------------------------------------------ pause
def test_a_pause_for_an_hour(service):
    batch = json.loads(page("eins", "Etwas über Pinguine in der Antarktis"))
    until_ = service.pause_for(60)
    assert 59.9 < (until_ / 1000 - time.time()) / 60 <= 60.01
    assert service.paused() and service.status()["paused"] and service.status()["paused_until"] == until_
    assert service._extension_settings()["paused"] is True and service.take(batch) is False
    service.go_on()
    assert not service.paused() and service.take(batch) is True and service.bridge.pushed == 2


def test_the_pause_ends_by_itself_and_outlives_a_restart(folders):  # noqa: F811
    c = cfg(recall_enabled=True)
    service = sv.AssistService()
    try:
        assert service.apply(c, wait=10)
        service.pause_for(60)
        service.stop()
        service = sv.AssistService()
        assert service.apply(c, wait=10) and service.paused()
        changes = []
        service.on_change = lambda: changes.append(service.paused())
        service._set_pause(time.time() * 1000 + 300)
        assert service.paused()
        assert until(lambda: changes and changes[-1] is False) and not service.paused()
    finally:
        service.stop()


# ------------------------------------------------------------------ forget, what is kept
def test_forgetting(service):
    for sid, text, ago in (("alt", "Ein alter Text", 30 * 86400000), ("neu", "Ein neuer Text", 60000)):
        service.take(json.loads(page(sid, text, NOW - ago)))
    service.add_note("Bleibt", place={"url": "https://a.de/neu"})
    assert service.forget("hour") == {"texts": 1, "notes": 0}
    assert service.store.counts()["blocks"] == 1 and len(service.notes()) == 1
    assert service.forget("hour", notes=True) == {"texts": 0, "notes": 1}
    service.add_note("Bleibt", place={"url": "https://a.de/neu"})
    assert service.forget("site", host="a.de") == {"texts": 1, "notes": 0}
    assert service.forget("everything") == {"texts": 0, "notes": 1} and service.notes() == []
    for wrong in (("site", {}), ("period", {}), ("page", {}), ("", {})):
        with pytest.raises(ValueError):
            service.forget(wrong[0], **wrong[1])


def test_what_is_kept(service, folders):  # noqa: F811
    (folders / "blocklist.json").write_text(json.dumps({"categories": {
        "banking": {"label": {"de": "Online-Banking", "en": "Online banking"}, "read": False}, "mail": {"label": {"en": "E-mail"}, "read": True}}}), encoding="utf-8")
    service.take(json.loads(page("a", "Text", NOW - 86400000)))
    service.add_note("Eins")
    service._cfg["recall_blocklist"] = ["arzt.example"]
    k = service.what_is_kept()
    assert (k["pages"], k["texts"], k["notes"], k["sites"], k["typed"]) == (1, 1, 1, 1, 0) and abs(k["since"] - (NOW - 86400000)) < 5000
    assert [x["key"] for x in k["never"]] == ["banking"] and [x["key"] for x in k["read"]] == ["mail"]
    assert k["own_sites"] == ["arzt.example"] and k["private_windows"] is False and k["disk"] in ("", "encrypted", "open")
    service._cfg["recall_categories"] = {"mail": False}
    assert len(service.what_is_kept()["never"]) == 2


# ------------------------------------------------------------------ how long, crossed out
def test_reading_time_and_crossed_out(service):
    store = service.store
    b = json.loads(page("lang", "Preis 129,00 € 89,00 €", NOW - 3600000))
    b["blocks"][0]["struck"] = ["129,00 €"]
    store.ingest(b)
    v = store.places()[0]
    assert store.read_time(v["page"], v["url"]) == (5000, False), "not measured: said as a guess"
    for ms in (15000, 20000, -5, "x"):
        store.ingest({"session": b["session"], "blocks": [], "read": [{"at": "https://a.de/lang", "ms": ms}]})
    assert store.read_time(v["page"], v["url"]) == (35000, True) and store.places()[0]["read_ms"] == 35000
    store.ingest({"session": {"sid": "fremd", "url": "https://a.de/x"}, "blocks": [], "read": [{"at": "https://a.de/x", "ms": 9000}]})
    assert store.counts()["pages"] == 1, "a page without a text is no page"
    hit = store.search("Preis")["hits"][0]
    assert store.around(hit["block"]) == ["Preis 129,00 € 89,00 €"] and store.around(hit["block"], marks=True) == ["Preis ~~129,00 €~~ 89,00 €"]
    assert store.page_text(hit["page"], marks=True) == "Preis ~~129,00 €~~ 89,00 €" and "~~" not in store.page_text(hit["page"])
    assert rs.struck("a b a", '{"struck": ["a", 7, ""]}') == "~~a~~ b a" and rs.struck("a", "{broken") == "a"


def test_a_note_above_the_title_of_a_pdf_is_not_its_name():
    import recall_pdf
    licence = "Provided proper attribution is provided, Google hereby grants permission to reproduce the tables and figures in this paper solely for use in journalistic works."
    assert recall_pdf.name_of("", "https://a.example/pdf/1706", f"[Page 1]\n\n{licence}\n\nAttention Is All You Need\n\nAshish Vaswani") == "Attention Is All You Need"
    assert recall_pdf.name_of("", "https://a.example/fw9.pdf", "[Page 1]\n\nForm W-9\n\nRequest for Taxpayer\n\nIdentification Number") == "Request for Taxpayer"
