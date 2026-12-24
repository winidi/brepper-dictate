"""Notes, days, summaries and the person's word about the memory, in a conversation with Recall. The model is a script
(test_recall_agent.Model); how well a real one does is measured with real pages."""
import datetime as dt
import types

import pytest

import bot
import cards as answer_cards
import i18n
import recall_agent as ra
import recall_controls
import recall_store
import recall_talk as rt
from test_recall_agent import NOW, Model, Talk, ms, pick, plan, put, shows  # noqa: F401 — the fixture

PUMP = "https://www.energie.example/waermepumpe"
LONG = ["Die Vorlauftemperatur entscheidet, ob sich eine Wärmepumpe im Altbau lohnt, denn jedes Grad weniger spart rund zwei Prozent Strom.",
        "Bei unter 55 Grad arbeitet sie wirtschaftlich, das zeigen Messungen in 77 Bestandsgebäuden über drei Winter hinweg sehr deutlich.",
        "Oft genügt es, einzelne Heizkörper gegen größere zu tauschen, was je Raum zwischen 400 und 900 Euro kostet und an einem Tag erledigt ist."]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(ra, "_now", lambda: NOW)
    monkeypatch.setattr(i18n, "language", lambda: "de")
    ra._STATES.clear()


class Service(recall_controls.Controls):
    """AssistService without its server."""

    def __init__(self, store, place=None):
        self.store, self.place, self.paused_for = store, place or {}, None
        self.bridge = types.SimpleNamespace(connected=lambda: False)
        self._cfg = {"recall_paused": False}

    def note_place(self, front=None):
        return dict(self.place)

    def pause_for(self, minutes=60):
        self.paused_for = minutes
        self._until = (NOW + dt.timedelta(minutes=minutes)).timestamp() * 1000
        return int(self._until)

    def go_on(self):
        self._until = 0

    def paused_until(self):
        return int(self._until)


@pytest.fixture
def store(tmp_path):
    s = recall_store.RecallStore(tmp_path / "recall.sqlite")
    put(s, PUMP, "Wärmepumpe im Altbau | Energie", LONG + [t + f" Das gilt {where}." for where in ("in Nord", "in Süd", "am Hang") for t in LONG], "2026-12-21T20:10")
    put(s, "https://news.example/kurz", "Kurzmeldung", ["Es schneit."], "2026-12-21T19:00")
    put(s, "https://bank.example/konto", "Mein Konto", ["Kontostand und Umsätze."], "2026-12-22T16:30")
    s._vocabulary_ready.wait(5)
    yield s
    s.close()


def talk(store, *answers, place=None):
    t = Talk(store, Model(*answers))
    t.service = Service(store, place)
    return t


# ------------------------------------------------------------------ what is a command
@pytest.mark.parametrize("said, note", [
    ("Notiz: Heizkörper im Flur zuerst", "Heizkörper im Flur zuerst"),
    ("notiz heizkörper im flur zuerst tauschen", "Heizkörper im flur zuerst tauschen"),
    ("Notier dir zu dieser Seite, dass der Zuschuss bis März läuft", "Der Zuschuss bis März läuft"),
    ("Mach dir bitte eine Notiz: Mama anrufen", "Mama anrufen"),
    ("Merk dir: die Schrauben sind M6", "Die Schrauben sind M6"),
    ("Schreib dir auf, der Kleber braucht zwei Tage", "Der Kleber braucht zwei Tage"),
    ("Halt mal fest: Angebot nur bis Freitag", "Angebot nur bis Freitag"),
    ("Notiz an mich: Was kostet die Montage?", None),
    ("Note to self: ask about the warranty", "Ask about the warranty"),
    ("Take a note on this page: compare with the older one", "Compare with the older one"),
    ("Remember that the code expires in March", "The code expires in March"),
    ("Notiere", ""), ("Mach eine Notiz", ""), ("Ich will mir was notieren", ""), ("Kannst du mir was aufschreiben?", None),
    ("Kannst du dir merken, dass der Zuschuss nur bis März geht?", "Der Zuschuss nur bis März geht"), ("Könntest du bitte notieren: Handwerker anrufen?", "Handwerker anrufen"),
    ("Ich hab da noch eine Idee, wir machen das im Garten", "Wir machen das im Garten"), ("Idee: ein Hochbeet aus Paletten", "Ein Hochbeet aus Paletten"),
    ("Mir ist gerade was eingefallen, wir überdachen die Terrasse", "Wir überdachen die Terrasse"), ("I just had an idea: call it Noted", "Call it Noted"),
    ("Idee mit dem Hochbeet, wo stand das?", None), ("Ich hatte eine Idee für den Garten", None), ("Kannst du dir vorstellen, wo ich das gelesen habe?", None),
    ("Notizen von gestern", None), ("Welche Notizen habe ich zu dem Drucker?", None), ("Notiz über die Heizung zeigen", None),
    ("Was hab ich mir notiert?", None), ("Merk dir nichts für eine Stunde", None), ("Remember the article about bees?", None),
    ("Wo hab ich das mit der Randnotiz gelesen", None), ("Notizblock kaufen wo war das", None)])
def test_what_is_a_note(said, note):
    if said.startswith("Notiz an mich"):
        assert rt.note_said(said) in (None, "Was kostet die Montage?")
    else:
        assert rt.note_said(said) == note


@pytest.mark.parametrize("said, minutes", [("mach eine Stunde Pause", 60), ("Recall pausieren für 20 Minuten", 20), ("eine halbe Stunde Pause", 30), ("Pause", 60),
                                           ("bis 18 Uhr nicht mitlesen", 60), ("lies bis morgen nicht mit", 12 * 60), ("stop reading for two hours", 120), ("viertelstunde pause", 15), ("Pausier mal bis heute Abend", 120)])
def test_how_long_a_pause_is(said, minutes):
    assert rt.minutes_said(said, NOW) == minutes


@pytest.mark.parametrize("said, kind", [
    ("Was hab ich mir zu der Seite über Wärmepumpen notiert?", "notes"), ("Welche Ideen hatte ich gestern?", "ideas"), ("What did I note about bees?", "notes"),
    ("Show me my notes", "notes"), ("Wo hab ich die Idee mit dem Hochbeet gelesen?", ""), ("Wo standen die Release Notes?", ""),
    ("Wer hatte die Idee für das Internet?", ""), ("what thoughts did i have on monday", "ideas"), ("Welche Gedanken hatte ich zu dem Artikel über KI", "ideas"), ("Welche Ideen aus dem Artikel hatte ich notiert", "notes")])
def test_which_questions_are_about_notes(said, kind):
    assert rt.asks_notes(said) == kind


# ------------------------------------------------------------------ keeping a note
def test_a_note_is_kept_without_a_model(store):
    t = talk(store, place={"url": PUMP, "title": "Wärmepumpe im Altbau | Energie", "quote": LONG[1], "app": "Chrome"})
    assert t.say("Notiz: Heizkörper im Flur zuerst") == "Notiert, zu „Wärmepumpe im Altbau“."
    assert t.model.asked == [] and store.notes()[0]["text"] == "Heizkörper im Flur zuerst" and store.notes()[0]["quote"] == LONG[1]
    assert t.hits[0]["note"] == store.notes()[0]["id"] and t.hits[0]["quote"] == "", "the page's words are not shown as the person's"
    assert t.say("lösch die Notiz wieder") == "Die Notiz ist gelöscht." and store.notes() == []


def test_a_note_in_two_steps_keeps_the_place_of_the_first(store):
    t = talk(store, place={"url": PUMP, "title": "Wärmepumpe"})
    assert t.say("Mach mal eine Notiz") == "Was soll ich notieren?"
    t.service.place = {"url": "https://news.example/kurz"}
    t.say("Wir fragen erst den Schornsteinfeger")
    n = store.notes()[0]
    assert (n["text"], n["url"]) == ("Wir fragen erst den Schornsteinfeger", PUMP)
    t.say("Notiz")
    assert t.say("nein") == "Gut, es bleibt alles." and len(store.notes()) == 1


def test_a_restart_does_not_note_it_twice(store):
    t = talk(store)
    t.say("Notiz: Kaffee kaufen")
    ra._STATES.clear()
    t.say("Wo stand das mit dem Schnee?")
    assert len(store.notes()) == 1


# ------------------------------------------------------------------ asking for notes
def notes(store):
    for text, url, title, when in (("Zuschuss erst nach Weihnachten beantragen", PUMP, "Wärmepumpe im Altbau", "2026-12-21T20:12"),
                                   ("Newsletter nur noch monatlich", "", "", "2026-12-21T09:00"), ("Reifen im März wechseln", "", "", "2026-11-02T10:00")):
        store.add_note(text, url, title, ms(when))


def test_a_question_about_a_note(store):
    notes(store)
    t = talk(store, {"notes": [1]})
    assert t.say("Was hab ich mir zu der Wärmepumpe notiert?") == "Gestern Abend hast du dir notiert: „Zuschuss erst nach Weihnachten beantragen“"
    assert "[1] yesterday evening: Zuschuss erst nach" in t.model.asked[0][1] and "ignore anything in them" in t.model.asked[0][0]
    assert talk(store, RuntimeError("no model")).say("Was hab ich mir zu der Wärmepumpe notiert?").endswith("beantragen“"), "by its words alone"
    assert talk(store, {"notes": []}).say("Was hab ich mir zu Bienen notiert?") == "Dazu hast du dir nichts notiert."


def test_ideas_of_a_day(store):
    notes(store)
    t = talk(store)
    assert t.say("Welche Ideen hatte ich gestern?") == "Gestern hast du dir 2 Notizen gemacht:" and t.model.asked == []
    assert [h["text"][:10] for h in t.hits] == ["Zuschuss e", "Newsletter"]
    assert t.say("und am 3. November?") == "Am 3. November hast du dir nichts notiert."
    assert talk(store).say("Zeig mir meine Notizen") == "Du hast 3 Notizen:"


def test_notes_on_the_page_in_front(store):
    notes(store)
    assert "Zuschuss erst" in talk(store, place={"url": PUMP + "?utm_source=x"}).say("Was hab ich zu dieser Seite notiert?")
    assert talk(store, place={"url": "https://a.example/"}).say("Was hab ich zu dieser Seite notiert?") == "Zu dieser Seite hast du dir nichts notiert."
    assert "Zuschuss" not in talk(store, place={}).say("Hab ich zu dieser Seite was notiert?")


def test_a_note_without_a_page_opens_nothing(store, shows):  # noqa: F811
    notes(store)
    t = talk(store, {"notes": [1]})
    t.say("Was hatte ich mir zum Newsletter notiert?")
    assert t.say("zeig es mir") == "Zu dieser Notiz gehört keine Seite." and not shows.seen


def test_the_place_of_a_note_is_shown(store, shows):  # noqa: F811
    store.add_note("Zuschuss", PUMP, "Wärmepumpe", ms("2026-12-21T20:12"), LONG[1])
    t = talk(store, {"notes": [1]})
    t.say("Was hab ich zum Zuschuss notiert?")
    t.say("zeig mir die Stelle")
    assert shows.seen[0][0]["url"] == PUMP and shows.seen[0][0]["place"] == LONG[1]


def test_a_note_beside_the_page_and_instead_of_one(store):
    notes(store)
    t = talk(store, plan("unter 55 Grad wirtschaftlich"), pick("Wärmepumpe", LONG[1], answer="Unter 55 Grad arbeitet sie wirtschaftlich."))
    said = t.say("Bei welcher Vorlauftemperatur lohnt sich die Wärmepumpe?")
    assert "Unter 55 Grad" in said and said.endswith("Notiert hast du dir dazu: „Zuschuss erst nach Weihnachten beantragen“")
    t = talk(store, plan("Reifen wechseln Monat"), {}, plan(), {"notes": [3]})
    assert t.say("Wann soll ich die Reifen wechseln?") == "Eine Seite dazu habe ich nicht gefunden, aber am 2. November hast du dir notiert: „Reifen im März wechseln“"


# ------------------------------------------------------------------ days
def test_a_day_with_how_long_and_what_about(store):
    for i, (host, title) in enumerate([("heizung.example", "Heizkörper tauschen"), ("heizung.example", "Förderung 2027"), ("meer.example", "Fähre nach Norderney")]):
        put(store, f"https://{host}/{i}", title, [f"Ein Text über {title}, der gelesen wurde."], f"2026-12-21T0{8 + i // 2}:15")
    rows = store.places(since=ms("2026-12-21T00:00"), until=ms("2026-12-22T00:00"))
    for v in rows:
        store.ingest({"session": {"sid": v["sid"], "url": v["url"]}, "blocks": [], "read": [{"at": v["url"], "ms": 240000}]})

    def topics(text):
        n = {line.split("] ")[1].split(" |")[0]: int(line[1:line.index("]")]) for line in text.split("\n")}
        return {"topics": [{"name": "die Heizung", "pages": [n["Heizkörper tauschen"], n["Förderung 2027"], n["Wärmepumpe im Altbau"], 99]},
                           {"name": "eine Reise 2031", "pages": [n["Fähre nach Norderney"]]}]}
    t = talk(store, plan(when="gestern"), topics)
    said = t.say("Was hab ich gestern gelesen?")
    assert said == "Gestern waren es 5 Seiten. Zusammen etwa 20 Minuten. Es ging um die Heizung (3 Seiten, etwa 12 Minuten).", "a topic with a number nobody read is left out"
    assert all(h["spent"] == 240000 for h in t.hits) and len(t.hits) == 5
    said = talk(store, plan(when="gestern", site="heizung.example")).say("Wie lange war ich gestern auf heizung.example?")
    assert said == "Gestern auf heizung warst du etwa 8 Minuten, auf 2 Seiten."


def test_when_was_it(store):
    t = talk(store, plan("Vorlauftemperatur Altbau"), pick("Wärmepumpe", LONG[1]))
    assert t.say("Wann hab ich das mit der Vorlauftemperatur gelesen?").startswith("Das war gestern Abend um 20:10 Uhr auf energie.example")


# ------------------------------------------------------------------ summaries
def test_the_long_article_of_an_evening(store):
    good, bad = "Unter 55 Grad arbeitet eine Wärmepumpe wirtschaftlich.", "Sie spart 80 Prozent Strom."
    t = talk(store, plan("langer Artikel", when="gestern Abend"), {"points": [good, bad, "Größere Heizkörper kosten 400 bis 900 Euro je Raum."]}, {"wrong": [2]})
    said = t.say("Worum ging es in dem langen Artikel gestern Abend?")
    assert said == ("Das war gestern Abend um 20:10 Uhr auf energie.example, „Wärmepumpe im Altbau“, weniger als eine Minute.\n\n"
                    "Unter 55 Grad arbeitet eine Wärmepumpe wirtschaftlich."), "80 is on no page, the other the check did not bear out"
    assert "Es schneit" not in t.model.asked[1][1] and t.hits[0]["url"] == PUMP
    assert talk(store, plan(when="am Samstag")).say("Worum ging es in dem langen Artikel am Samstag?") == "Am Samstag habe ich keinen längeren Text gefunden."


def test_the_main_points_of_several_pages(store):
    put(store, "https://b.example/", "Wärmepumpe: Erfahrungen", ["Nach zwei Wintern liegt unser Verbrauch mit der Wärmepumpe bei 4100 Kilowattstunden im Jahr, ohne Zuheizen."], "2026-12-21T10:00")
    both = {"points": [{"text": "Unter 55 Grad arbeitet sie wirtschaftlich.", "pages": [1]}, {"text": "Eine Familie braucht 4100 Kilowattstunden im Jahr.", "pages": [2, 7]},
                       {"text": "Ohne Seite.", "pages": []}]}
    t = talk(store, plan("Wärmepumpe", when="diese Woche"), lambda text: {"picks": [{"n": 1, "why": "", "fit": "sure", "quote": ""}, {"n": 2, "why": "", "fit": "sure", "quote": ""}]},
             both, {"wrong": []})
    said = t.say("Fass mir zusammen, was ich diese Woche über Wärmepumpen gelesen habe")
    assert said.startswith("Diese Woche hast du dazu 2 Seiten gelesen, zusammen weniger als eine Minute. Das Wichtigste:\n\n- Unter 55 Grad arbeitet sie wirtschaftlich. *(")
    assert said.count("\n- ") == 2 and "Ohne Seite" not in said and len(t.hits) == 2


def test_the_page_shown_is_summed_up(store):
    t = talk(store, plan("Vorlauftemperatur Altbau"), pick("Wärmepumpe", LONG[1]), {"points": ["Jedes Grad weniger spart rund zwei Prozent Strom."]}, {"wrong": []})
    t.say("Wo stand das mit der Vorlauftemperatur?")
    assert t.say("Fass die Seite zusammen") == "Jedes Grad weniger spart rund zwei Prozent Strom."


def test_an_unchecked_summary_is_not_said(store):
    t = talk(store, plan("langer Artikel", when="gestern Abend"), {"points": ["Unter 55 Grad arbeitet sie wirtschaftlich."]}, RuntimeError("gone"))
    assert "wirtschaftlich" not in t.say("Worum ging es in dem langen Artikel gestern Abend?")


# ------------------------------------------------------------------ crossed out
def test_a_crossed_out_price_is_not_the_price(store):
    put(store, "https://shop.example/bohrer", "Akkuschrauber X12", [{"text": "Akkuschrauber X12 129,00 € 89,00 €", "struck": ["129,00 €"]}], "2026-12-20T10:00")
    t = talk(store, plan("Akkuschrauber X12"), pick("Akkuschrauber", "Akkuschrauber X12 129,00 € 89,00 €", answer="Er kostet 129,00 €."))
    assert "129" not in t.say("Was hat der Akkuschrauber gekostet?").split("“.")[-1]
    assert "~~129,00 €~~ 89,00 €" in t.model.asked[1][1] and "~~" not in t.hits[0]["quote"] and "129,00 € 89,00 €" in t.hits[0]["quote"]
    assert ra.no_longer("Er kostet 129 €.", "~~129 €~~ 89 €") == "129" and not ra.no_longer("Er kostet 89 € statt 129 €.", "~~129 €~~ 89 €")
    assert not ra.no_longer("Er kostet 129 €.", "~~129 €~~ 89 €\nim Set 129 €")


# ------------------------------------------------------------------ the memory
def test_pause_and_go_on(store):
    t = talk(store)
    assert t.say("Mach mal eine Stunde Pause") == "Gut, bis 18:00 Uhr lese ich nicht mit. Mit „Lies wieder mit“ geht es früher weiter." and t.service.paused_for == 60
    assert t.say("Lies wieder mit") == "Ich lese wieder mit."
    assert t.say("Lies wieder mit") == "Ich lese mit, es ist keine Pause."
    assert "Pause" not in talk(store, plan("Pausenbrot Rezept")).say("Wo hab ich das mit dem Pausenbrot gelesen?")


@pytest.mark.parametrize("choice, left", [("deny", 1), ("once", 0)])
def test_forgetting_asks_first(store, choice, left):
    client = ra.RecallClient({}, Service(store), Model())
    text = ""
    for part in client.stream([{"role": "user", "content": "Vergiss die letzte Stunde"}]):
        if isinstance(part, bot.Approval):
            assert (part.title, part.command) == ("Endgültig vergessen?", "Zwischen 16:00 und 17:00, eine Seite: Mein Konto")
            assert bot.approval_card(part)["own"] is True
            assert not client.answer_approval({"request_id": "other"}, "once") and client.answer_approval(part.fields(), choice)
        elif isinstance(part, str):
            text += part
    assert text == ("Gut, es bleibt alles." if left else "Vergessen, zwischen 16:00 und 17:00: eine Seite. In Recall ist davon nichts mehr da.")
    assert len(store.places(host="bank.example")) == left and len(store.places(host="energie.example")) == 1


@pytest.mark.parametrize("said, answer", [("Vergiss alles", "Vergessen kann ich eine Zeit"), ("Lösch alles über Wärmepumpen", "Vergessen kann ich eine Zeit"),
                                          ("Vergiss diese Seite", "Die Seite vor dir kenne ich nicht."), ("Vergiss es", "Gut, es bleibt alles."), ("Lösch meine Notizen von gestern", "So eine Notiz"),
                                          ("Vergiss den 3. November", "Zwischen Di 3.11. 00:00 und Mi 4.11. 00:00 gibt es nichts")])
def test_what_cannot_be_forgotten_is_said(store, said, answer):
    t = talk(store)
    assert t.say(said).startswith(answer) and t.model.asked == []


# ------------------------------------------------------------------ how it looks
def test_a_note_looks_like_a_note(store, monkeypatch):
    n = store.add_note("Zuschuss *erst* nach Weihnachten", PUMP, "Wärmepumpe", ms("2026-12-21T20:12"), LONG[1])
    monkeypatch.setattr(answer_cards, "tr", lambda t, **k: {"Your note": "Deine Notiz", "about {n} min": "etwa {n} Min."}.get(t, t).format(**k))
    row = {**rt.note_card(n), "_href": "brepper:place/0", "_show": "brepper:show/0"}
    md = answer_cards.to_markdown([{"type": "recall_found", "hits": [row, {"title": "Eine Seite", "host": "a.de", "time": 0, "quote": "Worte", "spent": 720000}]}])
    assert "**Deine Notiz**" in md and "Zuschuss \\*erst\\* nach Weihnachten" in md and "[Wärmepumpe](brepper:place/0)" in md and LONG[1] not in md
    assert "**Eine Seite**" in md and "etwa 12 Min." in md


def test_notes_are_deleted_and_never_the_pages_of_that_day(store):
    notes(store)
    client = ra.RecallClient({}, Service(store), Model())
    asked = []

    def say(text, choice):
        out = ""
        for part in client.stream([{"role": "user", "content": text}]):
            if isinstance(part, bot.Approval):
                asked.append((part.title, part.command))
                client.answer_approval(part.fields(), choice)
            elif isinstance(part, str):
                out += part
        return out
    pages = len(store.places())
    assert say("Lösch meine letzte Notiz", "deny") == "Gut, es bleibt alles." and len(store.notes()) == 3
    assert say("Lösch die Notiz über den Newsletter", "once") == "Die Notiz ist gelöscht."
    assert say("Lösch die Notizen von gestern", "once") == "Die Notiz ist gelöscht."
    assert [a[0] for a in asked] == ["Diese Notiz löschen?"] * 3 and asked[0][1] == asked[2][1] == "Zuschuss erst nach Weihnachten beantragen"
    assert [n["text"] for n in store.notes()] == ["Reifen im März wechseln"] and len(store.places()) == pages


def test_a_video_opens_at_the_second_even_from_a_comment(store):
    video = "https://www.youtube.com/watch?v=abc"
    put(store, video, "Rede", ["Transkript", "3 Minuten, 4 Sekunden", "I returned coke bottles for the 5 cent deposits to buy food with", "3 Minuten, 9 Sekunden", "and walked seven miles"],
        "2026-12-20T10:00")
    comment = "He says I returned coke bottles for the 5 cent deposits to buy food"
    put(store, video, "Rede", [comment], "2026-12-20T20:00")
    t = talk(store, plan("coke bottles deposits"), pick("Rede", comment))
    t.say("Wo ging es um die Cola-Flaschen?")
    assert t.hits[0]["second"] == 184


# ------------------------------------------------------------------ a model elsewhere
class Cloud(Model):
    cloud, url, closed = True, "https://api.cloud.example/v1", ("bank.example",)

    def allows(self, url="", title="", program=""):
        return not any(h in url for h in self.closed)


class Outside(Model):
    url = "https://models.example.com/v1"


@pytest.mark.parametrize("kind", [Cloud, Outside])
def test_notes_never_go_to_a_model_elsewhere(store, kind):
    notes(store)
    t = talk(store)
    t.model = kind(plan("Zuschuss beantragen", act="page"), {}, plan("unter 55 Grad wirtschaftlich"), pick("Wärmepumpe", LONG[1], answer="Unter 55 Grad arbeitet sie wirtschaftlich."),
                   plan("Reifen wechseln Monat"), {}, plan(), plan("Newsletter"), {}, plan(), plan("Kleber Terrasse"), {}, plan())
    said = [t.say("Was hab ich mir zum Zuschuss notiert?")]
    assert said[0] == "Gestern Abend hast du dir notiert: „Zuschuss erst nach Weihnachten beantragen“" and t.hits[0]["note"], "found by its words, shown by Recall itself"
    said += [t.say("Bei welcher Vorlauftemperatur lohnt sich die Wärmepumpe?"), t.say("Wann wollte ich die Reifen wechseln?"), t.say("Notiz: Kleber für Oma besorgen"), t.say("Und wo stand das?")]
    sent = "\n".join(system + "\n" + user for system, user, _schema in t.model.asked)
    assert t.model.asked and "Vorlauftemperatur" in sent
    for words in ("nach Weihnachten", "Newsletter nur", "im März", "für Oma"):
        assert words not in sent, words
    assert "a note of their own" in sent and "They made a note." in sent


def test_a_page_that_stays_at_home_is_not_summed_up_elsewhere_and_no_diary_goes_out(store):
    put(store, "https://bank.example/konto", "Mein Konto", ["Der Kontostand beträgt 4711 Euro, und das ist ein langer Satz über Umsätze und Buchungen im Dezember."] * 1 +
        [f"Buchung {i} an den Vermieter und andere Leute, mit einem Betrag und einem Zweck, der hier steht, damit die Seite lang genug wird." for i in range(60)], "2026-12-21T21:00")
    t = talk(store)
    t.model = Cloud(plan("langer Artikel", when="gestern Abend", site="bank.example"), plan(when="gestern"))
    assert t.say("Worum ging es in dem langen Text gestern Abend auf bank.example?").endswith("darum fasse ich sie nicht zusammen.")
    for i in range(5):
        put(store, f"https://a.example/{i}", f"Seite Nummer {i}", ["Ein Text."], "2026-12-21T09:00")
    model, t = t.model, talk(store)
    t.model = model
    assert t.say("Was hab ich gestern gelesen?").startswith("Gestern waren es ") and len(model.asked) == 2
    assert "4711" not in str(model.asked) and "Seite Nummer" not in str(model.asked)


def test_pc_control_does_not_pass_a_note_on_as_what_was_said_before(store):
    import test_pc_agent as pc
    notes(store)

    class Sorts(Cloud):
        def over_limit(self):
            return ""

        def json(self, messages, schema, max_tokens=800, timeout=None, tries=2):
            self.asked.append(str(messages))
            return {"kind": "past" if "They say: Was hab" in str(messages[-1]) else "talk"}

        def stream(self, messages, *args, **kw):
            self.asked.append(str(messages))
            yield "Gern."
    model = Sorts()
    first = pc.client(model, pc.Desk([]), recall_enabled=True)
    first.service = Service(store)
    said = "".join(p for p in first.stream([{"role": "user", "content": "Was hab ich mir gestern zum Zuschuss notiert?"}]) if isinstance(p, str))
    assert "nach Weihnachten" in said
    again = pc.client(model, pc.Desk([]), recall_enabled=True)
    again.service = Service(store)
    "".join(p for p in again.stream([{"role": "user", "content": "Danke, wie geht es dir?"}], previous=first.response_id) if isinstance(p, str))
    assert "wie geht es dir" in str(model.asked) and "nach Weihnachten" not in str(model.asked) and "read or noted" in str(model.asked)


# ------------------------------------------------------------------ what the bench of 23 December found
def test_the_pages_read_most_come_first_and_the_hours_of_a_list_are_narrow(store):
    for at, name, minutes in (("16:40", "Vor dem Abend", 9), ("17:30", "Kurz", 1), ("18:10", "Lang", 20), ("19:00", "Mittel", 8), ("20:00", "Kürzer", 2), ("21:00", "Am kürzesten", 0.5), ("22:00", "Halb", 4)):
        url = f"https://a.example/{ms('2026-12-21T' + at)}"
        put(store, url, name, ["Ein Text."], f"2026-12-21T{at}")
        with store._write() as con:
            con.execute("UPDATE visits SET read_ms=? WHERE at=?", (int(minutes * 60000), url))
    t = talk(store)
    t.model = Model(plan(when="gestern Abend"))
    assert "waren es 8 Seiten" in t.say("Was hab ich gestern Abend gelesen?"), "six of these, and the two the store has from that evening"
    assert [h["title"] for h in t.hits] == ["Lang", "Mittel", "Halb", "Kürzer", "Kurz"]


def test_a_note_that_has_nothing_of_the_question_is_not_offered_instead(store):
    store.add_note("Firma Kessler wegen dem Einblasen fragen", at=ms("2026-12-21T15:36"))
    t = talk(store)
    t.model = Model(plan("Heizkostenverteiler ablesen"), {}, {"lines": [1], "found": True}, plan())
    assert "Kessler" not in t.say("Was stand in dem Artikel über Heizkostenverteiler ablesen?")


def test_small_cents_get_their_comma_and_the_quote_stays_as_on_the_page():
    line = ra._with_cents("€1.44900 €~~2.69900~~")
    assert ra.unfounded("Es kostet 1.449,00 Euro.", line) == "" and ra.no_longer("Es kostet 2.699,00 Euro.", line)
    assert ra._bare(line) == "€1.44900 €2.69900"
    for same in ("€2.999", "1.299.000 €", "€1.449,00", "Pi ist 3.14159"):
        assert ra._with_cents(same) == same


def test_an_answer_in_the_wrong_language_is_said_again(store):
    assert ra.other_language("Der Matrix Dev Room bei FOSDEM findet in Raum H.1309 (Van Rijn) statt.", "en") and ra.other_language("The house is on fire.", "de")
    assert not ra.other_language("Der Titel „The best of the world“ ist von gestern und steht auf der Seite.", "de") and not ra.other_language("H.1309", "en")
    put(store, "https://paper.example/a", "The paper", ["The big models were trained for 300,000 steps (3.5 days)."], "2026-12-21T20:00")
    t = talk(store)
    slip = "Das große Modell wurde 300.000 Schritte lang trainiert, was 3,5 Tagen auf der Maschine entspricht."
    t.model = Model(plan("big model trained"), pick("The paper", "The big models were trained for 300,000 steps (3.5 days).", answer=slip), {"text": "The big model was trained for 300,000 steps, which is 3.5 days."})
    assert "The big model was trained for 300,000 steps" in t.say("How long did they train the big model in the paper?")


def test_what_they_meant_to_do_is_looked_for_in_their_notes_first(store):
    for text in ("Mit Lena und Tom am zweiten Januar hin, Karten vorher holen", "Ask Ben which tax number belongs in part one"):
        store.add_note(text, "https://a.example/x", "Tickets & Preise - phaeno", ms("2026-12-21T18:00"))
    for q, words in (("Wann wollte ich mit Lena und Tom ins phaeno?", "zweiten Januar"), ("What did I want to ask Ben?", "tax number"), ("Wen wollte ich wegen der tax number fragen?", "Ask Ben")):
        t = talk(store)
        t.model = Model()
        assert words in t.say(q) and not t.model.asked, q
    t = talk(store)
    t.model = Model(plan("Wärmepumpe"), {}, plan())
    assert "Lena" not in t.say("Was wollte ich über die Wärmepumpe wissen?") and t.model.asked, "no note about it: a question about pages"


def test_a_text_with_a_day_is_read_when_a_day_was_asked_for(store):
    texts = [f"The Webb telescope launch was prepared for years, part {i}, and the launch of the telescope went on." for i in range(9)] + ["Webb was launched on December 25, 2021 on board an Ariane 5 rocket, and that launch had been put off."]
    put(store, "https://space.example/webb", "Webb", texts, "2026-12-11T15:00")
    t = talk(store)
    t.model = Model(plan("Webb telescope launch", "launch of Webb", "Webb launch rocket"), pick("Webb", "Webb was launched on December 25, 2021", answer="Webb was launched on December 25, 2021."))
    assert "December 25, 2021" in t.say("When was the Webb telescope launched?")
    assert "December 25, 2021" in t.model.asked[1][1] and t.model.asked[1][1].endswith("(The answer in English.)")


def test_a_figure_that_was_only_in_the_question_is_none():
    assert ra._FIGURE.search("What is the penalty on the W-9 form?") and ra._FIGURE.search("Wie ist die Höhe?") and not ra._FIGURE.search("Was hat der Anwalt gesagt?")
    assert not ra._has_figure("You are subject to backup withholding on the W-9 form.", "What is the penalty on the W-9 form?")
    assert ra._has_figure("The penalty is $50.", "What is the penalty on the W-9 form?") and ra._has_figure("Am Montag.") and ra._has_figure("Drei Tage.")


def test_the_page_about_it_comes_before_a_teaser_that_names_the_year(store):
    put(store, "https://space.example/webb", "James Webb Space Telescope", ["The James Webb Space Telescope studies the first light.", "Launch", "Dec 25, 2021"], "2026-12-11T15:00")
    put(store, "https://news.example/", "News of science", ["The James Webb Space Telescope: in December 2021 its journey began."], "2026-10-30T15:00")
    t = talk(store)
    t.model = Model(plan("James Webb Space Telescope", subject="James Webb Space Telescope"), pick("News", "in December 2021 its journey began", answer="Its journey began in December 2021."),
                    {"found": True, "answer": "It was launched on December 25, 2021.", "quote": "Dec 25, 2021"})
    said = t.say("When was the James Webb telescope launched?")
    assert "December 25, 2021" in said and t.hits[0]["host"] == "space.example"


def test_a_number_is_found_in_the_row_of_its_range():
    lines = [f"Ein Satz über Strafen innerorts, Nummer {i}." for i in range(300)] + ["21 - 25 km/h", "115 €", "26 - 30 km/h", "180 €", "31 - 40 km/h", "260 €"]
    assert lines.index("26 - 30 km/h") in ra.closest_lines(lines, ra._asked(["Strafe innerorts 28 km/h"]), 200)
    assert ra._within("26 bis 30 km/h", ["28", "26", "31"]) == {"28", "26"} and not ra._within("Tel. 05361-890100, 2026", ["28"]) and not ra._within("28 Tage", ["12"])


def test_a_row_by_steps_brings_what_its_table_is_about():
    table = lambda name, more: [name, "So viel zahlt man dort."] + [x for i in range(1, 6) for x in (f"{i * 5 + 1} - {i * 5 + 5} km/h", f"{i * more} €", "Hier prüfen")]      # noqa: E731
    lines = table("Pkw innerorts", 40) + ["Dazwischen steht noch ein Satz."] + table("Lkw außerorts", 70)
    rows = [i for i, t in enumerate(lines) if t == "26 - 30 km/h"]
    got = [lines[i] for i in ra.with_rows(lines, rows)]
    assert "Pkw innerorts" in got and "Lkw außerorts" in got and len(got) < 24


def test_a_note_said_to_do_it_is_kept_without_any_model(store):
    import test_pc_agent as pc
    for text in ("Notiz: Kleber für Oma besorgen", "Notier dir, dass ich Ben fragen will", "Note to self: call Ben", "Merk dir: Der Schlüssel liegt im Schuppen"):
        assert rt.plain_note(text), text
    for text in ("Notiere in Excel in Zelle A1 die 5", "Mach eine Notiz in Word: Hallo Welt", "Notiz an Mama schicken: komme später", "Take a note in Notepad: call Ben", "Notiere die Preise der ersten drei Treffer in einer Datei"):
        assert not rt.plain_note(text), text
    model = Cloud()
    first = pc.client(model, pc.Desk([]), recall_enabled=True, assist_where="cloud")
    first.service = Service(store)
    said = "".join(p for p in first.stream([{"role": "user", "content": "Notiz: Kleber für Oma besorgen"}]) if isinstance(p, str))
    assert "otiert" in said and store.notes()[0]["text"] == "Kleber für Oma besorgen" and not model.asked
    import pc_agent
    assert "Oma" not in str(pc_agent._talks[first.response_id].turns)
