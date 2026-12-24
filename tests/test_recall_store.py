"""Recall's memory: nothing that came in is lost or counted twice, the search
puts the passage first, what is forgotten is gone from the bytes of the file."""
import os
import random
import sqlite3
import threading
import time
import zlib

import pytest

import core
import recall_store as rs
import recall_words as rw

DAY = 86400000
NOW = int(time.time() * 1000)


@pytest.fixture
def store(tmp_path):
    s = rs.RecallStore(tmp_path / "recall" / "recall.sqlite")
    yield s
    s.close()


_n = iter(range(10 ** 9))


def block(text, **k):
    n = next(_n)
    return {"id": f"b.{n}", "text": text, "hash": f"{zlib.crc32(text.encode()):x}", "at": None, "link": None, "linkKind": None,
            "seen": True, "seenAt": NOW, "loadedAt": NOW, "order": f"{100000 + n}", "frame": None, **k}


def page(store, url, title, texts, sid=None, at=NOW):
    """One page with these texts (or blocks)."""
    blocks = [block(t) if isinstance(t, str) else t for t in texts]
    for b in blocks:
        b["at"] = b["at"] or url
        if b["loadedAt"] == NOW:
            b["seenAt"] = at if b["seen"] else None
            b["loadedAt"] = at
    sid = sid or f"s-{next(_n)}"
    store.ingest({"session": {"sid": sid, "url": url, "title": title, "startedAt": at}, "blocks": blocks})
    return sid


def first(store, q, **k):
    hits = store.search(q, **k)["hits"]
    return hits[0]["text"] if hits else None


def marked(parts):
    return [p["t"] for p in parts if p["m"]]


def recounted(store):
    """The visit log, counted anew from the blocks."""
    with store._read() as con:
        return {(r[0], r[1]): tuple(r[2:]) for r in con.execute(f"""
            SELECT b.page_id, {rs.visit_at_sql('p.url')}, COUNT(*), SUM(b.seen), SUM(b.typed IS NOT NULL)
            FROM blocks b JOIN pages p ON p.id = b.page_id GROUP BY 1, 2""")}


def logged(store):
    with store._read() as con:
        return {(r[0], r[1]): tuple(r[2:]) for r in con.execute(
            "SELECT page_id, at, blocks, seen, typed FROM visits WHERE blocks > 0")}


# --- taking in -----------------------------------------------------------------------

def test_a_block_sent_again_is_one_block(store):
    b = block("Der Chor sucht Stimmen.", seen=False, seenAt=None)
    sid = page(store, "https://a.de/x", "Chor", [b])
    b.update(text="Der Chor sucht Stimmen. Proben sind mittwochs.", seen=True, seenAt=NOW + 5, link="https://a.de/x/1", linkKind="stamp")
    page(store, "https://a.de/x", "Chor", [b], sid=sid)
    r = store.search("Proben mittwochs")
    assert len(r["hits"]) == 1 and store.counts()["blocks"] == 1
    h = r["hits"][0]
    assert h["link"] == "https://a.de/x/1" and h["link_kind"] == "stamp" and h["seen"] and h["page_url"] == "https://a.de/x"
    assert h["title"] == "Chor" and h["host"] == "a.de"
    assert logged(store) == recounted(store)


def test_a_recycled_list_gives_the_same_text_new_ids(store):
    a = block("Der neunte Eintrag", hash="h9", link="https://a.de/9")
    sid = page(store, "https://a.de/", "Liste", [a, {**a, "id": "b.other"}, {**a, "id": "b.third"}])
    page(store, "https://a.de/", "Liste", [{**a, "id": "b.other", "text": "Der neunte Eintrag"}], sid=sid)
    assert store.counts()["blocks"] == 1 and logged(store) == recounted(store)


def test_odd_batches_do_no_harm(store):
    for batch in (None, [], {}, {"session": 1, "blocks": []}, {"session": {"sid": ""}, "blocks": []},
                  {"session": {"sid": "a", "url": "https://a.de"}, "blocks": "x"}):
        assert store.ingest(batch) == (0, 0)
    good = block("Etwas Gutes")
    odd = [None, 5, {}, {"id": "x"}, {"id": "x", "text": 5}, {"id": "", "text": "x"}, {"id": "x" * 300, "text": "x"},
           {**good, "id": "l", "text": "halb \ud800 gelesen", "link": "javascript:alert(1)", "seenAt": float("inf"), "category": {"a": 1}}]
    stored, ignored = store.ingest({"session": {"sid": "s", "url": "https://a.de/", "title": None}, "blocks": [good] + odd})
    assert (stored, ignored) == (2, 7)
    assert store.search("halb gelesen")["hits"][0]["link"] is None


def test_the_visits_are_counted_right_whatever_comes(store):
    """The numbers of the visit log are carried on batch by batch; here against a count from the blocks."""
    rnd = random.Random(7)
    addresses = [None, "https://a.de/1", "https://a.de/2", "https://a.de/3", "about:blank"]
    ids = [f"r.{i}" for i in range(25)]
    for step in range(120):
        blocks = [block(rnd.choice(["eins", "zwei", "drei", "vier"]), id=rnd.choice(ids), at=rnd.choice(addresses),
                        hash=rnd.choice(["", "h1", "h2"]), seen=rnd.random() < .5, seenAt=rnd.choice([None, NOW - step]),
                        **({"typed": "draft"} if rnd.random() < .3 else {}),
                        **({"category": rnd.choice(["mail", "banking"])} if rnd.random() < .3 else {}))
                  for _ in range(rnd.randint(1, 8))]
        url = "https://a.de/start" if step < 60 else "https://a.de/2"        # a session's address that is corrected
        store.ingest({"session": {"sid": rnd.choice(["s1", "s2"]), "url": url, "title": "T"}, "blocks": blocks})
        assert logged(store) == recounted(store), step
    with store._read() as con:
        have = {(r[0], r[1]): r[2] for r in con.execute("SELECT page_id, at, category FROM visits WHERE blocks > 0")}
        want = rs.top_categories(((r[0], r[1]), r[2], r[3]) for r in con.execute(f"""
            SELECT b.page_id, {rs.visit_at_sql('p.url')}, b.category, COUNT(*) FROM blocks b JOIN pages p ON p.id = b.page_id
            WHERE b.category IS NOT NULL GROUP BY 1, 2, 3"""))
        assert {k: v for k, v in have.items() if v} == want


def test_a_title_left_over_from_the_address_before(store):
    page(store, "https://v.de/1", "Erstes Video", [block("Eine Katze springt", at="https://v.de/1")], sid="s")
    page(store, "https://v.de/1", "Erstes Video", [block("Ein Hund bellt", at="https://v.de/2", loadedAt=int(time.time() * 1000) + 1)], sid="s")
    hit = store.search("Hund bellt")["hits"][0]
    assert hit["title"] == "" and hit["page_url"] == "https://v.de/2"
    page(store, "https://v.de/1", "Zweites Video", [block("Kommentar dazu", at="https://v.de/2")], sid="s")
    assert store.search("Hund bellt")["hits"][0]["title"] == "Zweites Video"
    assert store.search("Katze")["hits"][0]["title"] == "Erstes Video"
    assert [v["title"] for v in store.places(q="zweites")] == ["Zweites Video"]


def test_the_receivers_own_page_is_not_kept(store):
    store.ingest({"session": {"sid": "s", "url": "http://127.0.0.1:28791/", "title": ""}, "blocks": [block("Echo")]}, {"127.0.0.1:28791"})
    assert store.counts()["blocks"] == 0


# --- finding -------------------------------------------------------------------------

@pytest.fixture
def shelf(store):
    """A small browsing history: pages with menus, headings, passages."""
    menu = ["Startseite", "Werkzeug", "Akkuschrauber", "Rezepte", "Impressum", "Datenschutz und Cookies"]
    for i, (title, texts) in enumerate({
            "Akku-Bohrschrauber im Test | heise+": [
                "Akku-Bohrschrauber im Test", "Der Akkuschrauber von Bosch hält im Test am längsten durch, der Akku ist nach 40 Minuten voll.",
                "Kosten: 129,99 Euro bei den meisten Händlern."],
            "Smarte Heizung nachrüsten | heise": ["Thermostate im Vergleich", "Mit smarten Thermostaten lässt sich die Heizung Raum für Raum regeln."],
            "Linux auf dem Tablet | heise": ["Welche Distribution auf alten Geräten noch läuft und was der Umstieg kostet: 2.000 Zeilen Skript."],
            "Fahrräder | heise": ["Ein Fahrrad mit Riemenantrieb braucht kaum Pflege."]}.items()):
        page(store, f"https://www.heise.de/artikel/{i}", title, menu + texts, at=NOW - i * DAY)
    page(store, "https://www.reddit.com/r/Kochen/comments/1", "Kürbissuppe ohne Sahne : r/Kochen", [
        "Kürbissuppe ohne Sahne", "Ich nehme Kokosmilch und viel Ingwer, das Rezept ist von meiner Großmutter.", "Käse aus der Küche"])
    page(store, "https://www.chefkoch.de/rezepte/1", "Kürbissuppe Rezept | Chefkoch", [
        "Kürbissuppe", "Den Hokkaido mit Schale würfeln, in Butter anschwitzen und mit Brühe aufgießen."])
    page(store, "https://stackoverflow.com/questions/1", "python - What does yield do? - Stack Overflow", [
        "What does the yield keyword do in Python?", "To understand what yield does, you must understand what generators are."])
    page(store, "https://www.ikea.com/kallax", "KALLAX Regal - IKEA", ["Das Regal Kallax passt in jeden Raum und trägt 13 Kilo pro Fach."])
    store._vocabulary_ready.wait(5)
    return store


@pytest.mark.parametrize("question,wanted", [
    ("Akkuschrauber", "Der Akkuschrauber von Bosch"),                               # not the menu
    ("Akku Schrauber", "Der Akkuschrauber von Bosch"),
    ("Akku-Schrauber", "Der Akkuschrauber von Bosch"),
    ("Schrauber von Bosch", "Der Akkuschrauber von Bosch"),
    ("Wo habe ich das mit dem Akkuschrauber gelesen, der so lange durchhält?", "Der Akkuschrauber von Bosch"),
    ("Bohrschrauber", "Akku-Bohrschrauber im Test"),
    ("Rezept mit Ingwer", "Ich nehme Kokosmilch"),
    ("Rezepte Ingwer Kokosmilch", "Ich nehme Kokosmilch"),
    ("Kuerbissuppe auf Reddit", "Kürbissuppe ohne Sahne"),
    ("kurbissuppe bei Chefkoch", "Kürbissuppe"),
    ("Hokkaido Suppe", "Den Hokkaido mit Schale"),
    ("Kaese Kueche", "Käse aus der Küche"),
    ("Käse aus der Küche", "Käse aus der Küche"),
    ("grossmutter", "Ich nehme Kokosmilch"),
    ("Callax Regal", "Das Regal Kallax"),                                           # as speech recognition writes it
    ("Kalax", "Das Regal Kallax"),
    ("Termostat Heizung", "Mit smarten Thermostaten"),
    ("Räder", "Ein Fahrrad mit Riemenantrieb"),                                    # only the title has it: "Fahrräder"
    ("Suppen", "Kürbissuppe"),
    ("2000 Zeilen", "Welche Distribution"),
    ("129,99 Euro", "Kosten: 129,99"),
    ("yield bei Stack Overflow", "To understand what yield does"),
    ("what did I read about generators in python", "To understand what yield does"),
    ("generator", "To understand what yield does"),
    ('"in Butter anschwitzen"', "Den Hokkaido"),
])
def test_the_passage_comes_first(shelf, question, wanted):
    r = shelf.search(question)
    assert r["hits"] and r["hits"][0]["text"].startswith(wanted), [h["text"][:60] for h in r["hits"][:3]]


def test_what_is_nowhere(shelf):
    for q in ("", "   ", "?!", "Quantenverschränkung", "whom ourselves", None):
        assert shelf.search(q)["hits"] == [] and shelf.search(q)["mode"] == "none"
    r = shelf.search("Akkuschrauber Quantenverschränkung")
    assert r["mode"] == "any" and r["missing"] == ["Quantenverschränkung"] and r["hits"][0]["found"] == ["Akkuschrauber"]
    assert shelf.search("Linsensuppe")["mode"] != "all"             # a "Suppe" is there, no "Linsensuppe"
    assert shelf.search("Linsensuppe Kokosmilch")["mode"] == "any"
    for q in ('"', 'NEAR(', "a* OR", "col:x", "'; DROP TABLE blocks", "\x00", "🦔", "x" * 5000):
        shelf.search(q)         # nothing a person says is an error


def test_a_hit_has_all_that_is_needed_to_go_there(shelf):
    h = shelf.search("Bosch Akkuschrauber hält lange")["hits"][0]
    assert h["host"] == "www.heise.de" and h["title"].startswith("Akku-Bohrschrauber") and 0 < h["score"] <= 1
    assert "Akkuschrauber" in marked(h["snippet"]) and "".join(p["t"] for p in h["snippet"]) == h["text"]
    assert shelf.around(h["block"], lines=2) == ["Akku-Bohrschrauber im Test", h["text"], "Kosten: 129,99 Euro bei den meisten Händlern."]
    assert shelf.page_text(h["page"]).startswith("Startseite\nWerkzeug")
    assert set(h) >= {"text", "typed", "field_label", "category", "link", "link_kind", "page_url", "loaded_url", "frame", "seen",
                      "seen_at", "loaded_at", "time", "stored_at", "changed_at", "rank", "count", "visits", "places", "first_time",
                      "last_time", "more", "context", "context_typed", "where", "where_total"}


def test_a_long_text_is_cut_to_its_place(store):
    page(store, "https://a.de", "Lang", [" ".join(["Fülltext und noch mehr davon."] * 200) + " Der Igel schläft im Laub. " + "Ende. " * 300])
    h = store.search("Igel Laub")["hits"][0]
    s = "".join(p["t"] for p in h["snippet"])
    assert marked(h["snippet"]) == ["Igel", "Laub"] and s.startswith("…") and s.endswith("…") and len(s) < 400


def test_the_same_post_in_many_places_is_one_hit(store):
    post = "Der Leuchtturmwärter erzählt von Stürmen auf der Insel."
    for i, url in enumerate(("https://f.de/", "https://f.de/neu", "https://f.de/post/10")):
        page(store, url, f"Forum {i}", [block(post, link="https://f.de/post/10", linkKind="stamp"),
                                        block("Antwort von Mitglied 3", link="https://f.de/post/10", linkKind="stamp"),
                                        block("12:04", link="https://f.de/post/10", linkKind="stamp")], at=NOW - i * DAY)
    r = store.search("Leuchtturmwärter Stürme")
    assert len(r["hits"]) == 1
    h = r["hits"][0]
    assert h["count"] == 3 and h["visits"] == 3 and h["where_total"] == 3 and h["link"] == "https://f.de/post/10"
    assert h["context"] == [post, "Antwort von Mitglied 3"]             # the running clock is no line of it
    assert h["first_time"] == NOW - 2 * DAY and h["last_time"] == NOW


def test_filters(shelf):
    page(shelf, "https://mail.example/", "Post", [block("Rechnung der Stadtwerke", category="mail"),
                                                  block("Meine IBAN", typed="field", fieldLabel="Bankverbindung", category="mail"),
                                                  block("Nie gesehene Rechnung", seen=False)])

    def hosts(q, **k):
        return {h["host"] for h in shelf.search(q, **k)["hits"]}
    assert shelf.search("Heizung", host="heise.de")["hits"][0]["time"] == NOW - DAY
    assert hosts("Heizung", host="reddit.com") == set()
    assert hosts("Kürbissuppe") == {"www.reddit.com", "www.chefkoch.de"}
    assert hosts("Kürbissuppe", host="Reddit") == {"www.reddit.com"}
    assert hosts("Kürbissuppe", host="www.chefkoch.de") == {"www.chefkoch.de"}
    assert hosts("Heizung", since=NOW - DAY + 1) == set() == hosts("Heizung", until=NOW - DAY)
    assert hosts("Heizung", since=NOW - DAY, until=NOW - DAY + 1) == {"www.heise.de"}
    assert first(shelf, "Rechnung", seen_only=True) == "Rechnung der Stadtwerke"
    h = shelf.search("IBAN", typed_only=True)["hits"][0]
    assert h["typed"] == "field" and h["field_label"] == "Bankverbindung"
    assert shelf.set_hide(["mail"]) and not shelf.set_hide("mail") and not shelf.set_hide([5])
    assert [h["text"] for h in shelf.search("Rechnung")["hits"]] == ["Nie gesehene Rechnung"]
    assert first(shelf, "Rechnung", show_all=True) == "Rechnung der Stadtwerke"
    assert shelf.search("IBAN")["hits"] == [] and shelf.search("IBAN", show_all=True)["hits"]
    p = shelf.prefs()
    assert p["hide"] == ["mail"] and {k["key"]: k["blocks"] for k in p["kinds"]}["mail"] == 2


def test_a_menu_on_a_thousand_pages_does_not_hide_the_passage(store):
    page(store, "https://a.de/0", "Alt", ["Ein Akkuschrauber mit Drehmoment für dicke Balken aus Lärche."], at=NOW - 300 * DAY)
    for i in range(1000):
        page(store, f"https://a.de/{i + 1}", f"Seite {i}", ["Akkuschrauber", "Impressum", "Akkuschrauber und Bohrer im Angebot", f"Nummer {i}"])
    r = store.search("Akkuschrauber")
    assert r["hits"][0]["text"].startswith("Ein Akkuschrauber mit Drehmoment")
    assert r["hits"][1]["places"] >= 100


def test_newer_first_between_equals(store):
    for i in (5, 1, 9):
        page(store, f"https://{i}.de/", "", [f"Morgen beginnt der Wochenmarkt auf dem Platz Nummer {i}"], at=NOW - i * 20 * DAY)
    assert [h["host"] for h in store.search("Wochenmarkt")["hits"]] == ["1.de", "5.de", "9.de"]


# --- a page --------------------------------------------------------------------------

def test_a_page_in_document_order_with_the_last_numbers(store):
    sid = page(store, "https://a.de/1", "A", [
        block("dritte Zeile", order="300000"), block("erste Zeile", order="100000"), block("vor 2 Stunden", order="200000"),
        block("im Rahmen", order="000001", frame="https://werbung.de/"), block("12", order="250000"),
        block("woanders", at="https://a.de/2", order="150000")])
    page(store, "https://a.de/1", "A", [block("vor 3 Stunden", order="200000", loadedAt=NOW + 1000, seenAt=NOW + 1000)], sid=sid)
    h = store.search("dritte Zeile")["hits"][0]
    assert store.page_text(h["page"], at="https://a.de/1") == "erste Zeile\nvor 3 Stunden\n12\ndritte Zeile\nim Rahmen"
    assert "woanders" in store.page_text(h["page"])
    assert store.page_text(h["page"], at="https://a.de/1", max_chars=20) == "erste Zeile"
    assert store.around(h["block"]) == ["erste Zeile", "vor 3 Stunden", "12", "dritte Zeile"]
    assert store.around(h["block"], lines=1) == ["12", "dritte Zeile"]
    assert store.around(99999) == [] and store.page_text(99999) == ""


def test_the_visit_log_and_the_sites(store):
    for i in range(7):
        page(store, f"https://www.a.de/{i}", f"Seite {i}", ["Text"], at=NOW - i * DAY)
    page(store, "https://b.de/", "Bäume", ["Text", "Mehr"], at=NOW - 3 * DAY)
    v = store.history(limit=3)
    assert [x["title"] for x in v["visits"]] == ["Seite 0", "Seite 1", "Seite 2"] and v["more"]
    v = store.history(limit=1, before=v["next_before"])
    assert {x["title"] for x in v["visits"]} == {"Seite 3", "Bäume"}                 # the same millisecond stays together
    assert [x["title"] for x in store.places(host="b.de")] == ["Bäume"] == [x["title"] for x in store.places(q="baum")]
    assert len(store.places(since=NOW - DAY)) == 2 and len(store.places(until=NOW - 5 * DAY + 1)) == 2
    assert [x["url"] for x in store.places(q="a.de/4")] == ["https://www.a.de/4"]
    assert store.sites() == [{"host": "www.a.de", "pages": 7, "blocks": 7, "last": NOW}, {"host": "b.de", "pages": 1, "blocks": 2, "last": NOW - 3 * DAY}]
    s = store.stats()
    assert s["pages"] == 8 and s["blocks"] == 9 and s["bytes"] > 0 and s["last_batch_at"] and len(s["last_pages"]) == 8


# --- forgetting ----------------------------------------------------------------------

def on_disk(store, *words):
    """The words whose bytes are still in one of the files."""
    folder = os.path.dirname(store.path)
    data = b""
    for f in os.listdir(folder):
        with open(os.path.join(folder, f), "rb") as fh:
            data += fh.read()
    low = data.lower()
    return [w for w in words if w.encode() in data or w.lower().encode() in low]


SECRETS = ("Geheimwort", "Xylophonkasten", "geheimseite")


def secrets(store):
    """Leaves traces in every corner: text changed and moved, title, address, link, index, free pages."""
    b = block("Xylophonkasten zuerst")
    sid = page(store, "https://geheim.example/geheimseite", "Geheimwort im Titel", [b, *(f"Geheimwort {i} " + "x" * i for i in range(300))])
    page(store, "https://geheim.example/geheimseite", "Geheimwort im Titel", [
        {**b, "text": "Geheimwort danach"}, block("nur ein Link", link="https://geheim.example/geheimseite#1", linkKind="card"),
        block("Feld", typed="field", fieldLabel="Geheimwort")], sid=sid)
    for i in range(60):
        page(store, f"https://a.de/{i}", "Harmlos", [f"Ein Satz über Bienen Nummer {i}"], at=NOW - i * DAY)
    assert {"Geheimwort", "geheimseite"} <= set(on_disk(store, *SECRETS))


@pytest.mark.parametrize("how", ["host", "page", "address", "everything", "time"])
def test_what_is_forgotten_is_gone_from_the_bytes(store, how):
    secrets(store)
    v = store.places(q="Geheimwort")[0]
    n = {"host": lambda: store.forget(host="geheim.example"), "page": lambda: store.forget(page=v["page"]),
         "address": lambda: store.forget(page=v["page"], at=v["url"]), "everything": lambda: store.forget(everything=True),
         "time": lambda: store.forget(since=NOW, until=NOW + 1)}[how]()
    left = {"everything": 0, "time": 59}.get(how, 60)
    assert n == 303 + (60 - left)
    assert on_disk(store, *SECRETS) == []
    assert store.counts()["blocks"] == left and logged(store) == recounted(store)
    assert store.search("Geheimwort")["hits"] == [] and len(store.search("Bienen", limit=100)["hits"]) == left
    assert store._vocabulary_ready.wait(5) and not store.vocabulary.holding("geheim")
    with store._read() as con:
        assert con.execute("SELECT COUNT(*) FROM titles_fts").fetchone()[0] == left
        assert con.execute("SELECT COUNT(*) FROM blocks_words WHERE term LIKE 'geheim%'").fetchone()[0] == 0
    page(store, "https://neu.de/", "Neu", ["Es geht weiter"])
    assert first(store, "geht weiter") == "Es geht weiter"


def test_one_address_of_a_page_that_stays_open(store):
    sid = page(store, "https://app.de/a", "Album A", [block("Das erste Album", at="https://app.de/a")])
    page(store, "https://app.de/a", "Album B", [block("Das zweite Album", at="https://app.de/b")], sid=sid)
    v = next(x for x in store.places() if x["url"].endswith("/a"))
    assert store.forget(page=v["page"], at=v["url"]) == 1
    assert [x["url"] for x in store.places()] == ["https://app.de/b"] and on_disk(store, "app.de/a", "Album A") == []
    page(store, "https://app.de/a", "Album B", [block("Noch ein Lied", at="https://app.de/b")], sid=sid)
    assert store.places()[0]["blocks"] == 2 and logged(store) == recounted(store)


def test_part_of_a_visit(store):
    sid = page(store, "https://a.de/", "Tag und Nacht", ["am Morgen"], at=NOW - 2 * DAY)
    page(store, "https://a.de/", "Tag und Nacht", ["am Abend"], sid=sid, at=NOW)
    assert store.forget(until=NOW - DAY) == 1
    v = store.places()[0]
    assert v["blocks"] == 1 and v["first_at"] == NOW and first(store, "Abend") and not first(store, "Morgen")
    assert store.forget(host="b.de") == 0
    with pytest.raises(ValueError):
        store.forget()


def test_keep_days(store):
    for i in (0, 5, 40, 400):
        page(store, f"https://a.de/{i}", f"vor {i} Tagen", [f"Text {i}"], at=NOW - i * DAY)
    assert store.keep_days(-1) == 0 == store.keep_days(None) == store.keep_days(True) == store.keep_days(1000)
    assert store.keep_days(30) == 2 and len(store.places()) == 2
    assert store.keep_days(30) == 0


@pytest.mark.parametrize("url, host", [("http://nas/fotos", "nas"), ("http://[::1]:3000/", "::1"), ("http://localhost:3000/", "localhost")])
def test_a_computer_of_the_own_network_is_a_site_too(store, url, host):
    page(store, url, "Fotos", ["Der Dachs im Garten"])
    page(store, "https://a.de/", "Anderes", ["Der Dachs im Wald"])
    assert host in [s["host"] for s in store.sites()]
    assert [v["url"] for v in store.places(host=host)] == [url] and first(store, "Dachs", host=host) == "Der Dachs im Garten"
    assert store.forget(host=host) == 1 and store.counts()["blocks"] == 1
    with pytest.raises(ValueError):
        store.forget(host=" ")          # not everything, and no fault of the database


def test_what_a_reader_held_up_leaves_with_the_next_batch(store, monkeypatch):
    """Another program reads the file while something is deleted: its text stays in the write-ahead file for that long."""
    secrets(store)
    c = sqlite3.connect(store.path, isolation_level=None)
    c.execute("BEGIN")
    c.execute("SELECT COUNT(*) FROM blocks").fetchone()
    now = iter(range(0, 10 ** 6, 20))
    monkeypatch.setattr(rs.time, "monotonic", lambda: next(now))    # its ten seconds are over at once
    assert store.forget(host="geheim.example") == 303
    monkeypatch.undo()
    assert store._wal_waits
    c.execute("ROLLBACK")
    c.close()
    page(store, "https://neu.de/", "Neu", ["Es geht weiter"])
    assert not store._wal_waits and on_disk(store, *SECRETS) == []


def test_nobody_else_on_this_computer_may_read_it(tmp_path, monkeypatch):
    path = tmp_path / "recall" / "recall.sqlite"
    if core.IS_WINDOWS:                 # the profile is private there; that the rights are set can be seen all the same
        given = []
        monkeypatch.setattr(core, "IS_WINDOWS", False)
        monkeypatch.setattr(rs.os, "chmod", lambda p, mode: given.append((os.path.basename(p), mode)))
        rs.RecallStore(path).close()
        assert given == [("recall.sqlite", 0o600)]
        return
    path.parent.mkdir()
    rs.RecallStore(path).close()
    os.chmod(path, 0o644)               # a file from before
    s = rs.RecallStore(path)
    page(s, "https://a.de/", "", ["Neubeginn"])
    assert {f.name: f.stat().st_mode & 0o077 for f in path.parent.iterdir()} == {f"recall.sqlite{end}": 0 for end in ("", "-wal", "-shm")}
    s.close()


def aside(store, days=0, word="Geheimwort"):
    """A damaged file kept aside so many days ago, with what was read until then."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - days * 86400))
    path = f"{store.path}.damaged-{stamp}"
    for end in ("", "-wal", "-shm"):
        with open(path + end, "wb") as f:
            f.write(f"SQLite … {word}".encode())
    return path


@pytest.mark.parametrize("args", [{"host": "geheim.example"}, {"since": NOW, "until": NOW + 1}, "page"])
def test_forgetting_in_the_damaged_files_too(store, args):
    secrets(store)
    if args == "page":
        v = store.places(q="Geheimwort")[0]
        args = {"page": v["page"], "at": v["url"]}
    new, old = aside(store), aside(store, 5)
    other = store.path + ".backup"          # not one of them
    with open(other, "wb") as f:
        f.write(b"mine")
    assert store.damaged() == [new, old]
    with store.lock:
        store.set_aside = new
    assert store.forget(**args) >= 303      # without a word about them they stay, and are still told of
    assert on_disk(store, "Geheimwort") == ["Geheimwort"] and store.damaged() == [new, old] and store.set_aside == new
    assert store.forget(**args, damaged=True) == 0
    assert on_disk(store, *SECRETS) == [] and store.damaged() == [] and store.set_aside == "" and os.path.exists(other)
    assert store.counts()["blocks"] >= 59


def test_only_the_damaged_files(store):
    page(store, "https://a.de/", "", ["Der Dachs gräbt"])
    aside(store)
    assert store.forget(damaged=True) == 0 and store.damaged() == [] and first(store, "Dachs")
    assert store.forget(damaged=True) == 0
    aside(store)
    store.forget(everything=True)
    assert store.damaged() == []


def test_a_damaged_file_in_use_is_said(store, monkeypatch):
    page(store, "https://a.de/", "", ["Der Dachs gräbt"])
    path, remove = aside(store), os.remove
    monkeypatch.setattr(rs.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(13, "in use")) if p == path else remove(p))
    with pytest.raises(rs.StoreError, match="could not be deleted"):
        store.forget(host="a.de", damaged=True)
    assert store.counts()["blocks"] == 0 and store.damaged() == [path]          # all the rest is done
    assert store.keep_days(0) == 0                                              # once a day by itself: no fault


def test_keep_days_and_the_damaged_files(store):
    new, old = aside(store, 10), aside(store, 31)
    assert store.keep_days(-1) == 0 and store.damaged() == [new, old]
    assert store.keep_days(30) == 0 and store.damaged() == [new]
    assert not os.path.exists(old + "-wal") and os.path.exists(new + "-wal")
    odd = store.path + ".damaged-by-hand"               # without a time in its name: the time of the file
    with open(odd, "wb") as f:
        f.write(b"x")
    os.utime(odd, (time.time() - 40 * 86400,) * 2)
    assert store.keep_days(30) == 0 and store.damaged() == [new]


def test_a_batch_waits_for_a_longer_job_and_then_comes_back(store):
    done = threading.Event()

    def long_job():
        with store.lock:
            done.wait(5)
    t = threading.Thread(target=long_job)
    t.start()
    time.sleep(0.05)
    with pytest.raises(rs.StoreBusy):
        with store._write(wait=0.1):
            pass
    done.set()
    t.join()
    page(store, "https://a.de/", "", ["geht"])
    assert first(store, "geht")


# --- a file from before, a broken file -----------------------------------------------

def old_file(path):
    """What an early test receiver wrote: no visits, no typed text, no kinds of pages."""
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE pages (id INTEGER PRIMARY KEY, sid TEXT NOT NULL UNIQUE, url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
          host TEXT NOT NULL DEFAULT '', started_at INTEGER, first_at INTEGER NOT NULL, last_at INTEGER NOT NULL, extra TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE blocks (id INTEGER PRIMARY KEY, page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE, block_id TEXT NOT NULL,
          text TEXT NOT NULL, hash TEXT NOT NULL DEFAULT '', at TEXT, link TEXT, link_kind TEXT, seen INTEGER NOT NULL DEFAULT 0,
          seen_at INTEGER, loaded_at INTEGER, frame TEXT, ord TEXT NOT NULL DEFAULT '', extra TEXT NOT NULL DEFAULT '{}',
          sends INTEGER NOT NULL DEFAULT 1, first_at INTEGER NOT NULL, changed_at INTEGER NOT NULL, UNIQUE (page_id, block_id));
        CREATE TABLE block_alias (page_id INTEGER NOT NULL, block_id TEXT NOT NULL, target INTEGER NOT NULL, PRIMARY KEY (page_id, block_id));
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
        CREATE VIRTUAL TABLE blocks_fts USING fts5(text, content='blocks', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
        CREATE TRIGGER blocks_ai AFTER INSERT ON blocks BEGIN INSERT INTO blocks_fts(rowid, text) VALUES (new.id, new.text); END;
        INSERT INTO pages VALUES (1, 's1', 'https://alt.de/seite', 'Alte Seite', 'alt.de', 1, 1000, 2000, '{}');
        INSERT INTO blocks (page_id, block_id, text, at, seen, seen_at, first_at, changed_at, extra)
          VALUES (1, 'a', 'Ein alter Text über Störche', 'https://alt.de/seite', 1, 1500, 1500, 1500, '{"category": "mail", "x": 1}');
    """)
    c.commit()
    c.close()


def test_a_file_of_the_test_receiver_opens_with_everything(tmp_path):
    path = tmp_path / "alt.sqlite"
    old_file(path)
    for _ in range(2):
        s = rs.RecallStore(path)
        h = s.search("Storch alte Texte")["hits"][0]
        assert h["text"] == "Ein alter Text über Störche" and h["title"] == "Alte Seite" and h["category"] == "mail" and h["time"] == 1500
        assert s.places(q="alte")[0]["category"] == "mail" and s.set_aside == ""
        s.close()
    s = rs.RecallStore(path)
    page(s, "https://alt.de/seite", "Alte Seite", ["Ein neuer Satz"], sid="s1")
    assert s.places()[0]["blocks"] == 2
    s.close()


def test_a_damaged_file_is_kept_aside_and_read_as_far_as_it_goes(tmp_path):
    path = tmp_path / "recall.sqlite"
    s = rs.RecallStore(path)
    for i in range(150):
        page(s, f"https://a.de/{i}", f"Seite {i}", [f"Satz {i} {k} über Dachse " + "füll " * 80 for k in range(4)])
    s.close()
    whole = path.read_bytes()
    with open(path, "r+b") as f:            # a hole in the middle
        f.seek(len(whole) // 2 // 4096 * 4096)
        f.write(b"\x55" * 4096 * 4)
    s = rs.RecallStore(path)
    page(s, "https://neu.de/", "Neu", ["Danach geht es weiter"])
    s.search("Dachse", limit=200)
    s._repair(sqlite3.DatabaseError("database disk image is malformed"))    # as a search does that meets the hole
    assert s.set_aside and os.path.getsize(s.set_aside) >= len(whole)
    assert first(s, "danach weiter") == "Danach geht es weiter"
    assert 300 < s.counts()["blocks"] <= 601 and logged(s) == recounted(s)
    s.close()


def test_a_damaged_file_that_another_program_holds(tmp_path, monkeypatch):
    """It cannot be set aside now: that is said, and it is done as soon as it can be, not only after a restart."""
    s = rs.RecallStore(tmp_path / "recall.sqlite")
    page(s, "https://a.de/", "Titel", ["Der Dachs gräbt"])
    damaged = sqlite3.DatabaseError("database disk image is malformed")
    replace, held = os.replace, [True]

    def busy(a, b):
        if held[0]:
            raise PermissionError(13, "in use")
        replace(a, b)
    monkeypatch.setattr(rs.os, "replace", busy)
    with monkeypatch.context() as m:
        m.setattr(s, "_backfill_titles", lambda: (_ for _ in ()).throw(damaged))        # the repair does not help
        with pytest.raises(rs.StoreError, match="in use"):
            s._repair(damaged)
    page(s, "https://b.de/", "Neu", ["Es geht weiter"])
    assert first(s, "geht weiter") == "Es geht weiter" and s.forget(host="a.de") == 1
    with monkeypatch.context() as m:
        m.setattr(s, "_backfill_titles", lambda: (_ for _ in ()).throw(damaged))
        with pytest.raises(rs.StoreError):
            s._repair(damaged)
    s.close()                           # switched off in that state: no fault


def test_forgetting_meets_a_damaged_index(store):
    secrets(store)
    store.w.execute("UPDATE blocks_fts_data SET block = x'55555555' WHERE id > 1000")
    assert store.forget(host="geheim.example") == 303 and on_disk(store, *SECRETS) == []


def test_no_database_at_all(tmp_path):
    path = tmp_path / "recall.sqlite"
    path.write_bytes(b"not a database, but something of the person's " * 100)
    s = rs.RecallStore(path)
    with open(s.set_aside, "rb") as f:
        assert f.read() == b"not a database, but something of the person's " * 100
    page(s, "https://a.de/", "", ["Neubeginn"])
    assert first(s, "Neubeginn")
    # "delete everything" means the damaged copy as well
    aside = s.set_aside
    s.forget(everything=True)
    assert not os.path.exists(aside)
    s.close()


def test_a_broken_index_is_made_anew(store):
    page(store, "https://a.de/", "Titel", ["Der Dachs gräbt"])
    store.w.execute("DELETE FROM blocks_fts_data WHERE id > 1000")
    assert first(store, "Dachs") == "Der Dachs gräbt" and store.set_aside == ""


def test_a_locked_file_gives_a_sentence(tmp_path, monkeypatch):
    path = tmp_path / "recall.sqlite"
    rs.RecallStore(path).close()
    c = sqlite3.connect(path, isolation_level=None)
    c.execute("PRAGMA locking_mode=EXCLUSIVE")
    c.execute("BEGIN EXCLUSIVE")
    c.execute("CREATE TABLE x (a)")
    connect = rs.RecallStore._connect
    monkeypatch.setattr(rs.RecallStore, "_connect", lambda self, busy_s=0: connect(self, 0.1))
    with pytest.raises(rs.StoreError) as e:
        rs.RecallStore(path)
    assert "in use" in str(e.value) and path.exists()
    c.execute("ROLLBACK")
    c.close()
    rs.RecallStore(path).close()


def test_after_close(store):
    store.close()
    store.close()
    with pytest.raises(rs.StoreError):
        store.search("Dachs")
    with pytest.raises(rs.StoreError):
        store.ingest({"session": {"sid": "s", "url": "https://a.de"}, "blocks": []})


def test_many_at_once(store):
    """Pages come in while someone searches and something is forgotten."""
    wrong = []

    def go(f):
        try:
            for i in range(25):
                f(i)
        except Exception as e:
            wrong.append(repr(e))
    jobs = [lambda i, k=k: page(store, f"https://{k}.de/{i}", "T", [f"Wort{i} Dachs {k}"]) for k in range(3)]
    jobs += [lambda i: store.search("Dachs Wort3"), lambda i: store.places(), lambda i: i % 8 or store.forget(host="1.de")]
    threads = [threading.Thread(target=go, args=(f,)) for f in jobs]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not wrong and logged(store) == recounted(store)


# --- words ---------------------------------------------------------------------------

def test_folding_is_sqlites():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
    c.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, 'row')")
    text = "Größe Käse ÀÉÎ Straße naïve Σίσυφος Ёлка e\u0301t\u00e9 don't foo_bar 3,14 x² Smørrebrød Łódź"
    c.execute("INSERT INTO t VALUES (?)", (text,))
    assert {r[0] for r in c.execute("SELECT term FROM v")} == set(rw.tokens(rw.fold(rw.composed(text))))


def test_soft_hyphens_and_other_signs_nobody_sees(store, tmp_path):
    text = "Die Haft\u00adpflicht\u00adver\u00adsiche\u00adrung zahlt\u200b auch bei Miet\u2060sachschäden"
    page(store, "https://a.de/", "", [text])
    h = store.search("Haftpflichtversicherung Mietsachschäden")["hits"][0]
    assert h["text"] == text and marked(h["snippet"]) == ["Haftpflichtversicherung", "Mietsachschäden"]
    assert store.forget(host="a.de") == 1 and store.search("Haftpflichtversicherung")["hits"] == []
    # a file indexed with them
    old_file(tmp_path / "alt.sqlite")
    c = sqlite3.connect(tmp_path / "alt.sqlite")
    c.execute("UPDATE blocks SET text = ?", (text,))
    c.execute("INSERT INTO blocks_fts(blocks_fts) VALUES ('rebuild')")
    c.commit()
    c.close()
    s = rs.RecallStore(tmp_path / "alt.sqlite")
    assert first(s, "Haftpflichtversicherung") == text
    s.w.execute("INSERT INTO blocks_fts(blocks_fts) VALUES ('integrity-check')")
    assert s.forget(everything=True) == 1
    s.close()


def test_forms():
    def forms(word):
        return rw.widen(rw.parse(word))[0].terms
    assert {"rezept", "rezepten"} <= set(forms("Rezepte")) and "rad" in forms("Räder") and "battery" in forms("batteries")
    assert "aufladen" in forms("aufgeladen") and "kaufen" in forms("gekauft") and "strasse" in forms("Straße")
    assert "wales" not in forms("WAL") and "etfs" in forms("ETF")
    assert [g.word for g in rw.parse("Reichweite vom E-Auto")] == ["Reichweite", "E-Auto"]
    assert rw.distance("schraubr", "schrauber", 2) == 1 == rw.distance("ab", "ba", 2) and rw.distance("abc", "xyz", 2) == 3
    assert rw.sound("maier") == rw.sound("meyer") and rw.sound("callax") == rw.sound("kallax")
