"""cloud_guard.py and cloud_models.py: what may leave, the key, the money, the choice."""
import json
import sys

import pytest

import cloud_guard
import cloud_models
from cloud_guard import Cover, cloud_allowed, cloud_kind


@pytest.mark.parametrize("url,title,program,kind", [
    ("https://www.sparkasse.de/onlinebanking", "", "", "banking"),
    ("https://www.paypal.com/myaccount", "", "", "payment"),
    ("vault.bitwarden.com/#/vault", "", "", "password managers"),
    ("https://web.whatsapp.com/", "", "", "messengers"),
    ("https://accounts.google.com/signin/v2", "", "", "sign-in"),
    ("", "KeePass", r"C:\Program Files\KeePass\KeePass.exe", "password managers"),
    ("", "Anna", "WhatsApp.Root", "messengers"),
    ("", "Telegram Web – Mozilla Firefox", "firefox", "messengers"),
    ("", "Neuer Tab - Google Chrome (Inkognito)", "chrome", "private window"),
    ("", "StarMoney 14", "StarMoney", "banking"),
    ("", "Meine Patientenakte – Google Chrome", "chrome", "health portals")])
def test_private_places_stay_here(url, title, program, kind):
    assert cloud_kind(url, title, program) == kind
    assert not cloud_allowed(url, title, program)
    assert "never sent" in cloud_guard.refusal(kind)


@pytest.mark.parametrize("url,title,program", [
    ("https://de.wikipedia.org/wiki/Girokonto", "Girokonto – Wikipedia", "chrome"),
    ("https://www.heise.de/news/Bitwarden-Luecke-1.html", "Bitwarden: Lücke geschlossen", "chrome"),
    ("https://www.bahn.de/buchung/start", "Fahrplan", "chrome"),
    ("", "Einkaufsliste.txt – Editor", "notepad"),
    ("", "Rechner", "CalculatorApp"),
    ("https://www.amazon.de/dp/B0", "Lampe", "chrome"),
    ("", "", "")])
def test_ordinary_places_may_go(url, title, program):
    assert cloud_kind(url, title, program) == ""


def test_the_persons_own_list_and_closed_kinds_count_and_opened_ones_do_not():
    cfg = {"recall_blocklist": ["intern.example.com", "example.org/privat"], "recall_categories": {"mail": False, "banking": True, "messengers": True}}
    assert cloud_kind("https://wiki.intern.example.com/x", cfg=cfg) == "own list"
    assert cloud_kind("https://example.org/privat/1", cfg=cfg) == "own list" and cloud_allowed("https://example.org/x", cfg=cfg)
    assert cloud_kind("https://mail.google.com/mail/u/0/", cfg=cfg) == "mail" and cloud_allowed("https://mail.google.com/mail/u/0/")
    assert cloud_kind("https://web.whatsapp.com/", cfg=cfg) == "messengers", "reading it into Recall is not sending it"


SECRETS = [
    ("https://a.example/x?access_token=abcd1234efgh&page=2", "abcd1234efgh"),
    ("https://a.example/reset/3fA9xK27Lm41Qz88Rt65Wp90Bn12Vc", "3fA9xK27"),
    ("ftp://dirk:geheim@files.example/", "geheim"),
    ("key sk-proj-ABCdef1234567890abcdef used", "sk-proj"),
    ("Authorization: Bearer abc.def-ghi_jkl123", "abc.def"),
    ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abc", "eyJ"),
    ("-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----", "MIIabc"),
    ("Kennwort: Sommer2026", "Sommer2026"),
    ("Das Passwort lautet Sommer2026.", "Sommer2026"),
    ("PIN: 4711", "4711"),
    ("Ihr Bestätigungscode lautet 482 913", "482 913"),
    ("Your verification code: 482913", "482913"),
    ("482913 ist dein Google-Bestätigungscode", "482913"),
    ("Karte 5555-5555-5555-4444", "5555"),
    ("DE89370400440532013000", "DE8937")]


@pytest.mark.parametrize("text,secret", SECRETS)
def test_secrets_are_covered_and_come_back(text, secret):
    c = Cover()
    out = c.hide(text)
    assert secret not in out and "[" in out
    assert c.show(out) == text
    assert c.hide(out) == out, "covered twice"


@pytest.mark.parametrize("text", [
    "Der Zug RE 5 (26814) fährt um 14:05 Uhr, Gleis 7", "Bestellnummer 302-1234567-1234567", "PLZ 53111 Bonn, Telefon 0228 123456",
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://de.wikipedia.org/wiki/Liste_der_größten_Städte?action=edit",
    "https://news.example/2026/12/23/der-lange-weg-zum-neuen-bahnhof-in-stuttgart-hat-viele-kurven", "ISBN 978-3-16-148410-0",
    "Passwort vergessen?", "The error code is 404", "Preis: 1.299,00 €", "[3] button \"Weiter\"", "Seite 1 von 20"])
def test_ordinary_text_is_left_alone(text):
    assert Cover().hide(text) == text


def test_names_are_the_same_all_the_way_and_put_together_from_pieces():
    c = Cover()
    assert c.hide("PIN: 4711 and PIN: 0815 and PIN: 4711") == "PIN: [secret-1] and PIN: [secret-2] and PIN: [secret-1]"
    assert "".join(c.pieces(["It is [sec", "ret-", "2]", " or [", "x] and [secret-9]"])) == "It is 0815 or [x] and [secret-9]"
    assert "".join(c.pieces(["a [never closed and rather long"])) == "a [never closed and rather long"
    assert c.show_in({"a": ["[secret-1]", 3], "b": None}) == {"a": ["4711", 3], "b": None}


# ---------------------------------------------------------------- the key

def test_the_key_is_kept_encrypted_on_windows_and_readable_elsewhere(monkeypatch):
    kept = cloud_guard.protect(" sk-test-äö ")
    assert cloud_guard.reveal(kept) == "sk-test-äö"
    if sys.platform == "win32":
        assert kept.startswith("dpapi:") and "sk-test" not in kept
        assert cloud_guard.reveal(kept[:-8] + "AAAAAAA=") == ""
    monkeypatch.setattr(sys, "platform", "linux")
    assert cloud_guard.protect("k") == "k" and cloud_guard.protect("") == "" and cloud_guard.reveal("k") == "k"


# ---------------------------------------------------------------- the money

def test_the_ledger_counts_by_day_and_outlives_brepper(tmp_path, monkeypatch):
    path = tmp_path / "state" / "spent.json"
    a = cloud_guard.Ledger(path)
    monkeypatch.setattr(cloud_guard.Ledger, "day", staticmethod(lambda: "2026-12-23"))
    a.add("openai", 0.004, 1000, 50, new_task=True)
    a.add("openai", 0.001, 200, 10)
    b = cloud_guard.Ledger(path)
    assert b.today() == {"eur": 0.005, "calls": 2, "tasks": 1, "in": 1200, "out": 60, "by": {"openai": 0.005}}
    assert b.left(1.0) == pytest.approx(0.995)
    b.allow_more(1)
    assert b.left(1.0) == pytest.approx(1.995)
    monkeypatch.setattr(cloud_guard.Ledger, "day", staticmethod(lambda: "2026-12-24"))
    assert b.today() == {} and b.left(1.0) == 1.0 and b.month() == pytest.approx(0.005)
    assert "openai" in path.read_text() and set(json.loads(path.read_text())) == {"2026-12-23"}


def test_a_damaged_ledger_does_not_stop_anything(tmp_path):
    path = tmp_path / "spent.json"
    path.write_text("[1, 2")
    a = cloud_guard.Ledger(path)
    assert a.today() == {}
    a.add("x", 0.1, 1, 1)
    assert cloud_guard.Ledger(path).today()["eur"] == 0.1


# ---------------------------------------------------------------- the choice

def test_the_table_is_complete():
    for p in cloud_models.PROVIDERS.values():
        assert p.key in cloud_models.ORDER and p.data
        if p.key == "own":
            continue
        assert p.url.startswith("https://") and p.keys_at.startswith("https://")
        assert p.model(p.quick).price_in > 0 and p.model(p.eyes).sees
        for m in p.models:
            assert 0 <= m.price_cached < m.price_in < m.price_out


def test_where_the_thinking_happens():
    where = cloud_models.where
    assert where({}) == "here" and where({"assist_url": "http://x/v1"}) == "server" and where({"assist_url": "x", "assist_where": "here"}) == "here"
    assert where({"assist_where": "cloud"}) == "cloud" and where({"assist_where": "nonsense"}) == "here"


def test_a_choice_and_its_address():
    cfg = {"assist_where": "cloud", "cloud_provider": "mistral"}
    c = cloud_models.chosen(cfg)
    assert c.url == "https://api.eu.mistral.ai/v1" and c.factor == 1.1 and c.model.id == "mistral-small-2603" and c.eyes is None and c.limit == 1.0
    c = cloud_models.chosen({**cfg, "cloud_eu": {"mistral": False}, "cloud_pictures": True, "cloud_limit": "2,5",
                             "cloud_model": {"mistral": {"quick": "mistral-large-4-0"}, "openai": {"quick": "x"}}})
    assert c.url == "https://api.mistral.ai/v1" and c.factor == 1.0 and c.model.id == "mistral-large-4-0" and c.eyes.id == "mistral-small-2603" and c.limit == 1.0
    assert cloud_models.chosen({}) is None
    assert cloud_models.limit_of({"cloud_limit": 0}) == 0 and cloud_models.limit_of({"cloud_limit": float("nan")}) == 1.0


def test_the_question_before_the_first_use_says_what_leaves():
    p = cloud_models.PROVIDERS["mistral"]
    text = cloud_models.what_leaves(p)
    assert "Mistral" in text and "Recall" in text and "do not" in text and "banking" in text and "30 days" in text
    assert "go there as well" in cloud_models.what_leaves(p, pictures=True)
    cfg = {"cloud_pictures": True}
    assert not cloud_models.agreed(cfg, p)
    cfg["cloud_agreed"] = cloud_models.agreement(cfg, p, "2026-12-23")
    assert cloud_models.agreed(cfg, p) and not cloud_models.agreed(cfg, cloud_models.PROVIDERS["openai"])
    own = cloud_models.PROVIDERS["own"]
    cfg = {"cloud_url": "https://a.example/v1"}
    cfg["cloud_agreed"] = cloud_models.agreement(cfg, own, "x")
    assert cloud_models.agreed(cfg, own) and not cloud_models.agreed({**cfg, "cloud_url": "https://b.example/v1"}, own)


def test_money_in_words(monkeypatch):
    import i18n
    assert cloud_models.euros(0) == "less than 0.1 cents" and cloud_models.euros(0.012) == "1.2 cents" and cloud_models.euros(1) == "€1.00"
    monkeypatch.setattr(i18n, "_lang", "de")
    assert cloud_models._number(1.5, 2) == "1,50"
