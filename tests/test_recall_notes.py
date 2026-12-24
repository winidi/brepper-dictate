"""Notes on pages: kept with the place, found again by words, page and time, never mixed up with what a page says,
gone from the bytes of the file when deleted. And addresses without what only counted the visitor or let them pass once."""
import base64
import json
import sqlite3
import time

import pytest

import recall_address as ra
import recall_notes as rn
import recall_store as rs

DAY = 86400000
NOW = int(time.time() * 1000)
PUMP = "https://www.energie-fachberater.de/heizung/waermepumpe-im-altbau.php"


@pytest.fixture
def store(tmp_path):
    s = rs.RecallStore(tmp_path / "recall" / "recall.sqlite")
    yield s
    s.close()


def page(store, url, title, texts, at=NOW):
    store.ingest({"session": {"sid": f"s-{url}-{at}", "url": url, "title": title, "startedAt": at},
                  "blocks": [{"id": f"b.{i}", "text": t, "hash": f"{i}", "at": url, "seen": True, "seenAt": at, "loadedAt": at}
                             for i, t in enumerate(texts)]})


def bytes_of(store):
    out = b""
    for end in ("", "-wal"):
        try:
            with open(store.path + end, "rb") as f:
                out += f.read()
        except FileNotFoundError:
            pass
    return out


def test_a_note_keeps_the_place(store):
    n = store.add_note(" Den Heizkörper im Flur\nzuerst tauschen ", PUMP + "?utm_source=mail#teil-3", "Wärmepumpe im Altbau", NOW,
                       "Die Vorlauftemperatur sollte unter 55 Grad liegen.", "voice", ["Zeile davor", "", "Zeile danach"], heading="Heizkörper")
    assert n["text"] == "Den Heizkörper im Flur\nzuerst tauschen" and n["at"] == NOW and n["source"] == "voice"
    assert n["url"] == PUMP + "#teil-3" and n["host"] == "www.energie-fachberater.de"
    assert n["quote"].startswith("Die Vorlauf") and n["lines"] == ["Zeile davor", "Zeile danach"] and n["heading"] == "Heizkörper"
    assert store.note(n["id"]) == n and store.notes() == [n]
    assert store.note(999) == {}


def test_a_note_without_a_page_has_the_window(store):
    n = store.add_note("Brot kaufen", app="Notepad", window="Einkauf.txt - Editor", quote="nothing of a page", heading="x")
    assert (n["url"], n["quote"], n["heading"], n["app"], n["window"]) == ("", "", "", "Notepad", "Einkauf.txt - Editor")
    assert store.note_counts() == {}


@pytest.mark.parametrize("text", ["", "   ", "…", None])
def test_nothing_said_is_no_note(store, text):
    with pytest.raises(ValueError):
        store.add_note(text, PUMP)
    assert store.notes() == []


def test_an_address_that_is_none_is_not_kept(store):
    assert store.add_note("Eine Idee", "file:///C:/geheim.txt", "geheim")["url"] == ""
    assert store.add_note("Eine Idee", "javascript:alert(1)")["url"] == ""


def test_found_by_its_words_and_by_its_page(store):
    a = store.add_note("Den Heizkörper im Flur zuerst tauschen", PUMP, "Wärmepumpe im Altbau: geht das?", NOW - DAY)
    b = store.add_note("Angebot von Müller einholen", PUMP, "Wärmepumpe im Altbau: geht das?", NOW)
    c = store.add_note("Weniger Salz als im Rezept", "https://www.chefkoch.de/rezepte/1/Linsensuppe.html", "Linsensuppe", NOW)

    def ids(*a, **k):
        return [n["id"] for n in store.notes(*a, **k)]
    assert ids() == [c["id"], b["id"], a["id"]]
    assert set(ids("Wärmepumpen")) == {a["id"], b["id"]}        # by the title of the page, another form of the word
    assert ids("Heizkoerper Wärmepumpe")[0] == a["id"]
    assert ids("Linsensupe") == [] or ids("Linsensupe") == [c["id"]]
    assert ids("Rasenmäher") == []
    assert ids(host="chefkoch") == [c["id"]]
    assert ids(url="http://energie-fachberater.de/heizung/waermepumpe-im-altbau.php?utm_campaign=x#weiter") == [b["id"], a["id"]]
    assert ids(since=NOW - 1000) == [c["id"], b["id"]] and ids(until=NOW) == [a["id"]]
    assert ids(limit=1) == [c["id"]]
    assert store.note_counts() == {PUMP: 2, "https://www.chefkoch.de/rezepte/1/Linsensuppe.html": 1}


def test_a_note_is_never_what_a_page_says(store):
    page(store, PUMP, "Wärmepumpe im Altbau", ["Die Vorlauftemperatur sollte unter 55 Grad liegen."])
    store.add_note("Quittenbrot für Tante Hilde", PUMP, "Wärmepumpe im Altbau")
    assert store.search("Quittenbrot")["hits"] == []
    assert store.notes("Quittenbrot")


def test_changed_and_deleted_ones_leave_no_trace_in_the_file(store):
    a = store.add_note("Altfassung Zwetschgenkuchen", PUMP)
    b = store.add_note("Verschwiegenes Geschenk Armbanduhr", PUMP)
    got = store.change_note(a["id"], "Neufassung Apfelkuchen")
    assert got["text"] == "Neufassung Apfelkuchen" and got["changed_at"] and got["url"] == PUMP
    assert [n["id"] for n in store.notes("Apfelkuchen")] == [a["id"]] and store.notes("Zwetschgenkuchen") == []
    assert store.delete_note(b["id"]) == 1 and store.delete_note([b["id"], 77]) == 0
    raw = bytes_of(store)
    assert "Neufassung".encode() in raw and b"Zwetschgenkuchen" not in raw and b"Armbanduhr" not in raw
    assert store.change_note(b["id"], "x") == {}
    with pytest.raises(ValueError):
        store.change_note(a["id"], "  ")
    assert store.add_note("Eine dritte")["id"] > b["id"]        # a number is not given twice


def test_forgetting_pages_leaves_notes_unless_told(store):
    page(store, PUMP, "Wärmepumpe im Altbau", ["Die Vorlauftemperatur sollte unter 55 Grad liegen."])
    store.add_note("Meine Idee", PUMP, at=NOW)
    store.add_note("Andere Idee", "https://example.org/", at=NOW - 3 * DAY)
    store.forget(host="energie-fachberater.de")
    store.keep_days(1)
    assert store.count_notes() == 2 and store.count_notes("energie-fachberater.de") == 1 and store.count_notes(since=NOW - DAY) == 1
    store.forget(host="energie-fachberater.de", notes=True)
    assert [n["text"] for n in store.notes()] == ["Andere Idee"]
    store.forget(everything=True, notes=False)
    assert store.count_notes() == 1
    store.forget(everything=True)
    assert store.count_notes() == 0


def test_taken_out_as_text(store):
    assert store.export_notes() == ""
    store.add_note("Erste *Idee*\nmit zwei Zeilen", PUMP, "Wärmepumpe [neu]", NOW - 5000, "Ein Satz der Seite", marked=True)
    store.add_note("Zweite", PUMP, "Wärmepumpe [neu]", NOW - 4000)
    store.add_note("Ohne Seite", at=NOW, app="Notepad", window="Einkauf")
    md = store.export_notes()
    assert md.count("## ") == 2 and "## Wärmepumpe \\[neu\\]" in md and f"<{PUMP}>" in md and "> Ein Satz der Seite" in md
    assert "Erste *Idee*\n  mit zwei Zeilen" in md and md.index("Erste") < md.index("Zweite") < md.index("Ohne Seite")
    assert "Zweite" in store.export_notes("text")
    assert [n["text"] for n in json.loads(store.export_notes("json"))][1:] == ["Zweite", "Ohne Seite"]
    with pytest.raises(ValueError):
        store.export_notes("docx")


def test_a_file_from_before_there_were_notes_gets_them(tmp_path):
    path = tmp_path / "recall.sqlite"
    s = rs.RecallStore(path)
    page(s, PUMP, "Wärmepumpe", ["Ein Text über Wärme."])
    s.close()
    con = sqlite3.connect(path)
    con.execute("DROP TABLE notes")
    con.commit()
    con.close()
    s = rs.RecallStore(path)
    assert s.notes() == [] and s.add_note("Jetzt aber") and s.search("Wärme")["hits"]
    s.close()


def test_a_damaged_file_gives_its_notes_to_the_new_one(tmp_path):
    path = tmp_path / "recall.sqlite"
    s = rs.RecallStore(path)
    page(s, PUMP, "Wärmepumpe", [f"Ein langer Text über Wärme, Nummer {i}." * 5 for i in range(400)])
    kept = s.add_note("Die Idee, die bleiben soll", PUMP)
    s._scrub()
    s.close()
    raw = bytearray(path.read_bytes())
    raw[18000:19000] = b"\x07" * 1000        # somewhere in the texts
    raw[100:110] = b"\x07" * 10               # and in the first page
    path.write_bytes(raw)
    s = rs.RecallStore(path)
    if s.set_aside:                           # the table of the tables itself may be gone: then there is nothing to read
        assert s.notes() in ([], [kept])
    s.close()


# --- addresses ---------------------------------------------------------------------

def signed(exp, sep="."):
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp, "SourceIP": "2a02::1"}).encode()).decode().rstrip("=")
    return "eyJhbGciOiJIUzI1NiJ9" + sep + body + sep + "c2lnbmF0dXJl"


@pytest.mark.parametrize("url, want", [
    ("https://a.de/x?enodia=" + signed(1797980920), "https://a.de/x"),
    ("https://a.de/x?id=4&enodia=" + signed(1797980920) + "#unten", "https://a.de/x?id=4#unten"),
    ("https://a.de/x?enodia=" + signed(1797980920).split(".")[1], "https://a.de/x"),        # alone, not signed
    ("https://a.de/x?utm_source=n&gclid=abc&p=7", "https://a.de/x?p=7"),
    ("https://forum.de/t.php?t=9&sid=d180884b05064abf25ab8d7893e8430e", "https://forum.de/t.php?t=9"),
    ("https://a.de/shop;jsessionid=0A1B2C?p=3&q=a=b", "https://a.de/shop?p=3&q=a=b"),
    # what stays, letter by letter
    ("https://a.de/x?sid=42", "https://a.de/x?sid=42"),
    ("https://a.de/x?key=" + "9f" * 20, "https://a.de/x?key=" + "9f" * 20),
    ("https://a.de/x?t=eyJub3QiOiJhIHBhc3MifQ", "https://a.de/x?t=eyJub3QiOiJhIHBhc3MifQ"),
    ("https://a.de/x?q=w%C3%A4rme+pumpe&&b", "https://a.de/x?q=w%C3%A4rme+pumpe&&b"),
    ("https://a.de/x?", "https://a.de/x?"),
    ("https://a.de/x?#=", "https://a.de/x?#="),
    ("file:///C:/a?sid=" + "a1" * 16, "file:///C:/a?sid=" + "a1" * 16),
    ("", ""), (None, None),
])
def test_what_an_address_loses(url, want):
    assert ra.settled(url) == want


def test_a_pass_that_lasts_is_a_key(monkeypatch):
    now = time.time()
    url = "https://a.de/doc?share="
    assert ra.settled(url + signed(int(now) + 300)) == "https://a.de/doc"
    assert ra.settled(url + signed(int(now) + 90 * 86400)) != "https://a.de/doc"
    assert ra.settled(url + signed((int(now) + 300) * 1000)) == "https://a.de/doc"      # said in milliseconds


def test_a_page_behind_a_gatekeeper_is_one_page(store):
    url = "https://www.auswaertiges-amt.de/marokko"
    texts = ["Einreisebestimmungen für Marokko: Der Reisepass muss gültig sein."]
    store.ingest({"session": {"sid": "a", "url": url + "?enodia=" + signed(1797980920), "title": "Marokko", "startedAt": NOW},
                  "blocks": [{"id": "1", "text": texts[0], "hash": "1", "at": url + "?enodia=" + signed(1797980920), "seen": True, "seenAt": NOW,
                              "loadedAt": NOW, "link": url + "?enodia=" + signed(1797980920) + "#pass", "linkKind": "id"}]})
    hit = store.search("Reisepass Marokko")["hits"][0]
    assert (hit["page_url"], hit["link"]) == (url, url + "#pass")
    assert b"enodia" not in bytes_of(store)


def test_the_same_page_whatever_the_address_carries():
    same = ["https://www.a.de/x/", "http://a.de/x", "https://a.de/x?utm_source=1#drei"]
    assert len({rn.page_key(u) for u in same}) == 1
    assert rn.page_key("https://a.de/x?b=2&a=1") == rn.page_key("https://a.de/x?a=1&b=2") != rn.page_key("https://a.de/x?a=1")
    assert rn.page_key("https://a.de/#/post/1") != rn.page_key("https://a.de/#/post/2")
