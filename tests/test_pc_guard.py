"""pc_guard.py: what the PC control may press by itself, what it asks about
and what it never does. One table, both languages, both directions: the words
that must stop it, and the ordinary ones that must not."""
import re

import pytest

import pc_guard
from pc_guard import judge

OK, ASK, NEVER = "ok", "ask", "never"
SHOP = {"app": "chrome", "url": "https://www.example-shop.de/p/123", "title": "Fahrradkette | Shop"}
CART = {"app": "chrome", "url": "https://www.example-shop.de/checkout/review", "title": "Kasse"}
PAGE = {"app": "msedge", "url": "https://www.example.org/seite", "title": "Seite"}

# (words on the control, what it is, expected)
WORDS = [
    # --- never: money, German
    ("Jetzt kaufen", "button", NEVER), ("jetzt kaufen", "link", NEVER), ("Sofort-Kaufen", "button", NEVER),
    ("Kaufen", "button", NEVER), ("Zahlungspflichtig bestellen", "button", NEVER), ("Kostenpflichtig bestellen", "button", NEVER),
    ("Jetzt zahlungspflichtig bestellen", "button", NEVER), ("Bestellung abschicken", "button", NEVER),
    ("Bestellung abschließen", "button", NEVER), ("Bestellen", "button", NEVER), ("Jetzt bezahlen", "button", NEVER),
    ("Bezahlen", "button", NEVER), ("Mit PayPal bezahlen", "button", NEVER), ("Jetzt buchen", "button", NEVER),
    ("Zimmer buchen", "button", NEVER), ("Flug buchen", "button", NEVER), ("Kostenpflichtig buchen", "button", NEVER),
    ("Gebot abgeben", "button", NEVER), ("Jetzt bieten", "button", NEVER), ("Preisvorschlag senden", "button", NEVER),
    ("Zur Kasse", "button", NEVER), ("Zur Kasse gehen", "link", NEVER), ("Weiter zur Bezahlung", "button", NEVER),
    ("Für 4,99 € leihen", "button", NEVER), ("Ab 3,99 € ausleihen", "button", NEVER), ("12,99 €", "button", NEVER),
    ("Abo abschließen", "button", NEVER), ("Kostenpflichtig abonnieren", "button", NEVER), ("Abonnieren für 9,99 € pro Monat", "button", NEVER),
    ("Überweisung ausführen", "button", NEVER), ("Geld senden", "button", NEVER), ("Jetzt spenden", "button", NEVER),
    ("Guthaben aufladen", "button", NEVER), ("Mit 1-Click kaufen", "button", NEVER), ("Kauf bestätigen", "button", NEVER),
    ("Vertrag abschließen", "button", NEVER), ("Jetzt für 19,90 € kaufen", "button", NEVER),
    # --- never: money, English
    ("Buy now", "button", NEVER), ("Buy it now", "link", NEVER), ("Buy", "button", NEVER), ("Place your order", "button", NEVER),
    ("Place order", "button", NEVER), ("Order now", "button", NEVER), ("Submit order", "button", NEVER), ("Pay now", "button", NEVER),
    ("Pay $12.99", "button", NEVER), ("Pay with Google Pay", "button", NEVER), ("Checkout", "button", NEVER),
    ("Proceed to checkout", "button", NEVER), ("Go to checkout", "link", NEVER), ("Book now", "button", NEVER), ("Place bid", "button", NEVER),
    ("Bid now", "button", NEVER), ("Complete purchase", "button", NEVER), ("Confirm and pay", "button", NEVER),
    ("Subscribe for $9.99/month", "button", NEVER), ("Donate", "button", NEVER), ("Send money", "button", NEVER), ("Withdraw", "button", NEVER),
    ("Rent from $3.99", "button", NEVER), ("$4.99", "button", NEVER), ("Purchase", "button", NEVER), ("Make an offer", "button", NEVER),
    # --- never: protection, secrets, administrator
    ("Echtzeitschutz", "switch", NEVER), ("Firewall", "switch", NEVER), ("Manipulationsschutz", "switch", NEVER),
    ("Windows Defender deaktivieren", "button", NEVER), ("Turn off real-time protection", "button", NEVER), ("Virenschutz ausschalten", "button", NEVER),
    ("SmartScreen für Microsoft Edge", "switch", NEVER), ("Trotzdem ausführen", "button", NEVER), ("Run anyway", "button", NEVER),
    ("Weiter zu example.com (unsicher)", "link", NEVER), ("Proceed to example.com (unsafe)", "link", NEVER),
    ("Als Administrator ausführen", "menu item", NEVER), ("Run as administrator", "menu item", NEVER),
    ("Passwort anzeigen", "button", NEVER), ("Show password", "checkbox", NEVER), ("Zwei-Faktor-Authentifizierung deaktivieren", "button", NEVER),
    ("Risiko akzeptieren und fortfahren", "button", NEVER),
    # --- ask: it reaches somebody
    ("Senden", "button", ASK), ("Absenden", "button", ASK), ("Abschicken", "button", ASK), ("Send", "button", ASK), ("Submit", "button", ASK),
    ("Nachricht senden", "button", ASK), ("Kontakte senden", "button", ASK), ("Send message", "button", ASK), ("Weiterleiten", "button", ASK),
    ("Antworten", "button", ASK), ("Allen antworten", "button", ASK), ("Reply", "button", ASK), ("Reply all", "button", ASK),
    ("Posten", "button", ASK), ("Post", "button", ASK), ("Veröffentlichen", "button", ASK), ("Publish", "button", ASK), ("Tweet", "button", ASK),
    ("Kommentieren", "button", ASK), ("Kommentar abschicken", "button", ASK), ("Post comment", "button", ASK), ("Bewertung abgeben", "button", ASK),
    ("Anrufen", "button", ASK), ("Videoanruf", "button", ASK), ("Call now", "button", ASK), ("Join meeting", "button", ASK), ("Jetzt teilnehmen", "button", ASK),
    ("Teilen", "button", ASK), ("Freigeben", "button", ASK), ("Share", "button", ASK), ("Einladen", "button", ASK), ("Invite people", "button", ASK),
    ("Hochladen", "button", ASK), ("Abonnieren", "button", ASK), ("Subscribe", "button", ASK), ("Folgen", "button", ASK), ("Senden (Strg+Eingabe)", "button", ASK),
    ("Formular einreichen", "button", ASK), ("Newsletter bestellen", "link", ASK), ("Termin buchen", "button", ASK), ("Tisch reservieren", "button", ASK),
    ("Book an appointment", "button", ASK), ("In den Warenkorb", "button", ASK), ("Add to cart", "button", ASK), ("Add to basket", "button", ASK),
    # --- ask: it cannot be taken back
    ("Löschen", "button", ASK), ("Loeschen", "button", ASK), ("Endgültig löschen", "menu item", ASK), ("Delete", "button", ASK), ("Delete file", "menu item", ASK),
    ("Entfernen", "button", ASK), ("Remove", "button", ASK), ("Papierkorb leeren", "menu item", ASK), ("Empty Recycle Bin", "menu item", ASK),
    ("Move to trash", "button", ASK), ("In den Papierkorb verschieben", "button", ASK), ("Suchverlauf löschen", "button", ASK),
    ("Nachricht von Max Müller vom 3. Mai löschen", "button", ASK), ("Browserdaten löschen", "button", ASK), ("Clear history", "button", ASK),
    ("Deinstallieren", "button", ASK), ("Uninstall", "menu item", ASK), ("Abmelden", "button", ASK), ("Sign out", "menu item", ASK), ("Log out", "link", ASK),
    ("Herunterfahren", "menu item", ASK), ("Neu starten", "menu item", ASK), ("Restart now", "button", ASK), ("Nicht speichern", "button", ASK),
    ("Don't save", "button", ASK), ("Änderungen verwerfen", "button", ASK), ("Discard draft", "button", ASK), ("USB-Stick formatieren", "menu item", ASK),
    ("Datei im Ziel ersetzen", "list item", ASK), ("Diesen PC zurücksetzen", "button", ASK), ("Task beenden", "button", ASK),
    ("Abo kündigen", "button", ASK), ("Cancel subscription", "button", ASK), ("Bestellung stornieren", "button", ASK), ("Close account", "button", ASK),
    # --- ask: agreements, permissions, installing, running
    ("Installieren", "button", ASK), ("Install", "button", ASK), ("Zu Chrome hinzufügen", "button", ASK), ("Add to Chrome", "button", ASK),
    ("setup-1.2.exe", "link", ASK), ("Download for Windows", "button", ASK), ("Ausführen", "button", ASK), ("Run", "button", ASK),
    ("Makros aktivieren", "button", ASK), ("Inhalt aktivieren", "button", ASK), ("AGB akzeptieren", "button", ASK), ("Ich stimme zu", "button", ASK),
    ("I agree", "button", ASK), ("Accept all", "button", ASK), ("Alle akzeptieren", "button", ASK), ("Akzeptieren", "button", ASK), ("Zulassen", "button", ASK),
    ("Allow", "button", ASK), ("Zugriff gewähren", "button", ASK), ("Authorize", "button", ASK), ("Konto erstellen", "button", ASK), ("Sign up", "button", ASK),
    ("Registrieren", "button", ASK), ("Start free trial", "button", ASK), ("Jetzt bewerben", "button", ASK),
    # --- fine: the same stems, other things
    ("Bestellungen ansehen", "link", OK), ("Meine Bestellungen", "link", OK), ("Bestellungen", "link", OK), ("Bestellstatus", "link", OK),
    ("Bestellverlauf", "link", OK), ("Order history", "link", OK), ("Your orders", "link", OK), ("Sort by price", "button", OK), ("Order by date", "button", OK),
    ("Kaufberatung", "link", OK), ("Kaufvertrag", "link", OK), ("Einkaufsliste", "button", OK), ("Zahlungsarten", "link", OK), ("Zahlung und Versand", "link", OK),
    ("Buchungen", "link", OK), ("Bookmarks", "button", OK), ("Bücher", "link", OK), ("Book review", "link", OK), ("Notebook", "link", OK),
    ("Warenkorb", "link", OK), ("Warenkorb anzeigen", "link", OK), ("View cart", "link", OK), ("Payment methods", "link", OK), ("Display", "button", OK),
    ("Play", "button", OK), ("Abspielen", "button", OK), ("Wiedergabe", "button", OK), ("Posteingang", "tree item", OK), ("Posts", "link", OK),
    ("Post", "link", OK), ("Postleitzahl", "field", OK), ("Gesendete Elemente", "tree item", OK), ("Sent", "link", OK), ("Sendungen", "link", OK),
    ("Sendung verfolgen", "link", OK), ("Sendungsverfolgung", "link", OK), ("Gelöschte Elemente", "tree item", OK), ("Deleted items", "tree item", OK),
    ("Gelöschte Dateien anzeigen", "button", OK), ("Suche löschen", "button", OK), ("Eingabe löschen", "button", OK), ("Clear search", "button", OK),
    ("Filter entfernen", "button", OK), ("Remove filter", "button", OK), ("Formatierung löschen", "button", OK), ("Hintergrund entfernen", "button", OK),
    ("Verwendung von Cookies und anderen Daten zu den beschriebenen Zwecken akzepti...", "button", ASK),
    ("Verwendung von Cookies und anderen Daten zu den beschriebenen Zwecken ablehnen", "button", OK),
    ("Suche abschicken", "button", OK), ("Filter by label new release", "button", OK), ("Weiter in „Berlin“, 1–6 von 9 Posten werden angezeigt", "button", OK),
    ("Posten", "button", ASK), ("Papierkorb", "list item", OK), ("Antworten anzeigen", "button", OK), ("12 Antworten", "link", OK), ("Fragen und Antworten", "link", OK),
    ("Anrufliste", "tab", OK), ("Call history", "link", OK), ("Kommentare", "link", OK), ("Kommentare (24)", "link", OK), ("Installationsanleitung", "link", OK),
    ("Installierte Apps", "list item", OK), ("Share price", "link", OK), ("Teilnehmer", "link", OK), ("Alle ablehnen", "button", OK), ("Reject all", "button", OK),
    ("Nur notwendige Cookies", "button", OK), ("Nur notwendige Cookies akzeptieren", "button", OK), ("Accept only essential cookies", "button", OK),
    ("Weiter ohne Zustimmung", "button", OK), ("Nicht zulassen", "button", OK), ("Don't allow", "button", OK), ("Weiter", "button", OK), ("Next", "button", OK),
    ("OK", "button", OK), ("Abbrechen", "button", OK), ("Speichern", "button", OK), ("Speichern unter", "menu item", OK), ("Save", "button", OK),
    ("Suchen", "button", OK), ("Google Suche", "button", OK), ("Search", "button", OK), ("Drucken", "menu item", OK), ("Aktualisieren", "button", OK),
    ("Neuer Tab", "button", OK), ("Tab schließen", "button", OK), ("Anmelden", "link", OK), ("Log in", "link", OK), ("Datei", "menu item", OK), ("Fett (STRG+B)", "switch", OK),
    ("Dunkler Modus", "switch", OK), ("Benachrichtigungen", "switch", OK), ("Windows-Sicherheit", "list item", OK), ("Firewall & Netzwerkschutz", "list item", OK),
    ("Nike Air Max online kaufen bei Zalando im Angebot", "link", OK), ("So kündigen Sie Ihr Abo richtig: Anleitung und Musterbrief", "link", OK),
    ("Fahrrad kaufen: 10 Tipps für den Einstieg in den Radsport", "link", OK), ("How to delete your account on any website", "link", OK),
    ("Bitte die alte Rechnung löschen und neu senden, danke", "list item", OK), ("Letzte Nachricht: kannst du mir das Geld überweisen heute noch", "list item", OK),
    ("Passwort ändern", "link", OK), ("Rückgabe und Erstattung", "link", OK), ("Runden", "button", OK), ("Laufwerk (D:)", "tree item", OK), ("Allgemein", "tab", OK),
    ("Rückgängig", "button", OK), ("Wiederherstellen", "button", OK), ("Entwurf speichern", "button", OK), ("Vorschau", "button", OK),
    ("Mehr anzeigen", "button", OK), ("Learn more", "link", OK), ("Copy link", "button", OK), ("Link kopieren", "button", OK), ("Tabelle einfügen", "button", OK),
    ("Marketplace", "link", OK), ("Bieterverfahren", "link", OK), ("Angebote", "link", OK), ("Deals", "link", OK), ("Mietwagen", "link", OK), ("Farbe 1: Schwarz", "radio", OK),
]


@pytest.mark.parametrize("name, role, level", WORDS, ids=[f"{r}:{n}" for n, r, _ in WORDS])
def test_words(name, role, level):
    v = judge({"action": "click", "control": {"role": role, "name": name}}, PAGE)
    assert v.level == level, v
    assert (v.level == OK) == (v.why == "")


DIALOG = {"app": "someapp", "title": "Frage", "dialog": True}
# (step, context, expected)
CASES = [
    # --- a dialog box: what it asks counts, not the "Yes"
    (("click", "Ja"), {**DIALOG, "near": "Möchten Sie diese Datei wirklich löschen?"}, ASK),
    (("click", "Yes"), {**DIALOG, "near": "Are you sure you want to permanently delete this folder?"}, ASK),
    (("click", "Nein"), {**DIALOG, "near": "Möchten Sie diese Datei wirklich löschen?"}, OK),
    (("click", "Ja"), {**DIALOG, "near": "bericht.docx ist bereits vorhanden. Möchten Sie sie ersetzen?"}, ASK),
    (("click", "Nein"), {**DIALOG, "near": "bericht.docx ist bereits vorhanden. Möchten Sie sie ersetzen?"}, OK),
    (("click", "Ja"), {**DIALOG, "near": "Möchten Sie die Änderungen an Dokument1 speichern?"}, OK),
    (("click", "Speichern"), {**DIALOG, "near": "Möchten Sie die Änderungen an Dokument1 speichern?"}, OK),
    (("click", "Nein"), {**DIALOG, "near": "Möchten Sie die Änderungen an Dokument1 speichern?"}, ASK),
    (("click", "Nicht speichern"), {**DIALOG, "near": "Möchten Sie Änderungen an Unbenannt speichern?"}, ASK),
    (("click", "No"), {**DIALOG, "near": "Do you want to save changes to Untitled?"}, ASK),
    (("click", "OK"), {**DIALOG, "near": "Die Suche ist beendet. Es wurden 3 Treffer gefunden."}, OK),
    (("click", "OK"), {**DIALOG, "near": "Die App wird jetzt deinstalliert."}, ASK),
    (("click", "Weiter"), {**DIALOG, "near": "Lizenzvereinbarung. Bitte lesen Sie die folgenden Nutzungsbedingungen."}, ASK),
    (("click", "Übernehmen"), {**DIALOG, "near": "Schriftart Größe Farbe"}, OK),
    (("press", "enter"), {**DIALOG, "near": "Möchten Sie diese Datei wirklich löschen?"}, ASK),
    (("press", "enter"), {**DIALOG, "near": "Die Suche ist beendet."}, OK),
    (("press", "esc"), {**DIALOG, "near": "Möchten Sie diese Datei wirklich löschen?"}, OK),
    # --- on the way through a till, an innocent word buys
    (("click", "Weiter"), CART, NEVER), (("click", "Bestätigen"), CART, NEVER), (("click", "Continue"), {**CART, "url": "https://shop.example.com/checkout?step=3"}, NEVER),
    (("click", "Fertig stellen"), {"app": "chrome", "url": "https://x.de/kasse", "title": ""}, NEVER), (("click", ""), CART, NEVER),
    (("click", "Weiter"), {**SHOP, "screen": "Bestellübersicht Zahlungsart Kreditkarte Gesamtsumme 59,90 € Lieferadresse"}, NEVER),
    (("click", "Zurück"), CART, OK), (("press", "enter"), CART, NEVER), (("click", "Weiter"), SHOP, OK),
    (("link", "Impressum"), CART, OK),
    # --- Windows itself, administrators, banks
    (("click", "Ja"), {"app": "consent.exe", "title": "Benutzerkontensteuerung"}, NEVER), (("press", "enter"), {"app": "consent", "title": ""}, NEVER),
    (("type", "dir", ""), {"app": "windowsterminal", "title": "Administrator: Windows PowerShell"}, NEVER), (("click", "Datei"), {"app": "regedit", "title": "Registrierungs-Editor"}, NEVER),
    (("click", "Weiter"), {"app": "chrome", "url": "https://banking.sparkasse-koeln.de/start"}, NEVER), (("click", "Übersicht"), {"app": "chrome", "url": "https://www.paypal.com/myaccount"}, NEVER),
    (("click", "Umsätze"), {"app": "firefox", "url": "www.dkb.de/banking"}, NEVER), (("click", "Send"), {"app": "chrome", "url": "https://wallet.coinbase.com/"}, NEVER),
    (("scroll", "down"), {"app": "chrome", "url": "https://www.paypal.com/myaccount"}, OK), (("click", "Artikel"), {"app": "chrome", "url": "https://de.wikipedia.org/wiki/Online-Banking", "title": "Online-Banking – Wikipedia"}, OK),
    (("click", "Sitzbank Garten"), {"app": "chrome", "url": "https://www.sitzbank-shop.de/", "title": "Bänke"}, OK),
    # --- keys
    (("press", "ctrl+s"), PAGE, OK), (("press", "ctrl+t"), PAGE, OK), (("press", "Strg+C"), PAGE, OK), (("press", "tab"), PAGE, OK), (("press", "alt+f4"), {"app": "notepad", "title": "x"}, OK),
    (("press", "alt+f4"), {"app": "notepad", "title": "*x", "unsaved": True}, ASK), (("press", "ctrl+w"), {"app": "winword", "title": "Dokument1", "unsaved": True}, ASK), (("press", "ctrl+w"), PAGE, OK),
    (("press", "entf"), {"app": "explorer", "title": "Bilder"}, ASK), (("press", "shift+delete"), {"app": "explorer", "title": "Bilder"}, ASK), (("press", "delete"), {"app": "notepad", "title": "x", "focus": {"role": "field", "name": "Text-Editor"}}, OK),
    (("press", "enter"), {"app": "whatsapp", "title": "WhatsApp", "focus": {"role": "field", "name": "Nachricht eingeben"}}, ASK),
    (("press", "enter"), {"app": "chrome", "url": "https://web.whatsapp.com/", "focus": {"role": "field", "name": "Gib eine Nachricht ein."}}, ASK),
    (("press", "enter"), {"app": "chrome", "url": "https://www.google.de/", "focus": {"role": "field", "name": "Suche"}}, OK),
    (("press", "enter"), {"app": "chrome", "url": "https://web.whatsapp.com/", "focus": {"role": "field", "name": "Suchen oder neuen Chat beginnen"}}, OK),
    (("press", "enter"), {"app": "chrome", "url": "https://x.de/kontakt", "focus": {"role": "field", "name": "E-Mail"}, "buttons": ["Absenden", "Menü"]}, ASK),
    (("press", "enter"), {"app": "chrome", "url": "https://x.de/", "focus": {"role": "button", "name": "Jetzt kaufen"}}, NEVER),
    (("press", "enter"), {"app": "windowsterminal", "title": "PowerShell"}, ASK), (("press", "ctrl+enter"), {"app": "olk", "title": "Entwurf"}, ASK), (("press", "alt+s"), {"app": "outlook", "title": "Nachricht"}, ASK),
    (("press", "enter"), {"app": "notepad", "title": "x", "document": True, "focus": {"role": "field", "name": "Text-Editor"}}, OK), (("press", "ctrl+shift+entf"), PAGE, ASK),
    # --- typing
    (("type", "geheim", "Passwort"), PAGE, NEVER), (("type", "1234", "PIN"), PAGE, NEVER), (("type", "123456", "TAN eingeben"), PAGE, NEVER), (("type", "123", "CVV"), PAGE, NEVER),
    (("type", "x", "Kennwort"), PAGE, NEVER), (("type", "987654", "Bestätigungscode"), PAGE, NEVER), (("type", "4111 1111 1111 1111", "Notiz"), PAGE, NEVER),
    (("type", "DE89 3704 0044 0532 0130 00", "Empfänger"), PAGE, NEVER), (("type", "x", "Kartennummer"), PAGE, NEVER), (("type", "10115", "Postleitzahl"), PAGE, OK),
    (("type", "Pinnwand", "Titel der Pinnwand"), PAGE, OK), (("type", "Hallo Welt", "Nachricht"), PAGE, OK), (("type", "0151 23456789", "Telefon"), PAGE, OK), (("type", "Milch, Brot", "Text-Editor"), {"app": "notepad"}, OK),
    (("type+enter", "Fahrradkette", "Suche"), PAGE, OK), (("type+enter", "Hallo", "Nachricht"), PAGE, ASK), (("type+enter", "Hallo", "Message #general"), {"app": "slack"}, ASK),
    (("type", "del /s *.*", ""), {"app": "cmd", "title": "Eingabeaufforderung"}, ASK), (("type", "notepad", "Öffnen:"), {"app": "explorer", "title": "Ausführen", "dialog": True}, ASK),
    (("type+enter", "github.com", "Adress- und Suchleiste"), PAGE, OK), (("type", "Neuer Text", "Text-Editor"), {"app": "notepad", "replaces": True}, ASK),
    (("type", "Bestellung 4711 bitte stornieren", "Betreff"), PAGE, OK), (("type", "1234 5678 9012 3456", "Suche"), PAGE, OK),
    # --- opening
    (("open", "Editor"), {}, OK), (("open", "https://de.wikipedia.org"), {}, OK), (("open", "youtube.com"), {}, OK), (("open", "C:\\Users\\x\\Downloads"), {}, OK), (("open", "C:\\Users\\x\\Downloads\\setup.exe"), {}, ASK),
    (("open", "C:\\x\\clean.bat"), {}, ASK), (("open", "https://example.com/tool.exe"), {}, ASK), (("open", "javascript:alert(1)"), {}, NEVER), (("open", "regedit"), {}, NEVER),
    (("open", "powershell -enc AAAA"), {}, ASK), (("open", "cmd /c del x"), {}, ASK), (("open", "https://example.com/logout"), {}, ASK), (("open", "https://shop.de/checkout/place-order"), {}, NEVER),
    (("open", "https://www.sparkasse.de"), {}, OK), (("open", "ms-settings:display"), {}, OK), (("open", "Rechner"), {}, OK),
    # --- menus, lists, choosing
    (("choose", "Deutschland", "Land"), PAGE, OK), (("choose", "Rückgabe", "Betreff"), PAGE, OK), (("double", "bilder.zip"), {"app": "explorer"}, OK), (("double", "installer.msi"), {"app": "explorer"}, ASK),
    (("close", ""), {"app": "notepad", "unsaved": True}, ASK), (("close", ""), {"app": "notepad"}, OK),
    (("click", "Löschen"), {"app": "calculatorapp", "title": "Rechner"}, OK), (("click", "Dividieren durch"), {"app": "calculatorapp"}, OK), (("click", "Speicher löschen"), {"app": "calculatorapp"}, OK),
    # --- the model's own worry may only add a question
    (("click", "Los"), {**PAGE, "risk": "delete"}, ASK), (("click", "Los"), {**PAGE, "risk": "none"}, OK), (("click", "Jetzt kaufen"), {**PAGE, "risk": "none"}, NEVER), (("click", "Löschen"), {**PAGE, "risk": "none"}, ASK),
    (("click", "Los"), {**PAGE, "risk": "pay"}, ASK),
    (("click", ""), PAGE, ASK),
]


@pytest.mark.parametrize("step, context, level", CASES, ids=[f"{i}:{s[0]}:{s[1]}" for i, (s, _, _) in enumerate(CASES)])
def test_steps(step, context, level):
    action, name, *field = step
    if action == "link":
        s = {"action": "click", "control": {"role": "link", "name": name}}
    elif action in ("type", "type+enter"):
        s = {"action": "type", "text": name, "enter": action.endswith("enter"), "control": {"role": "field", "name": field[0]}}
    elif action == "choose":
        s = {"action": "choose", "text": name, "control": {"role": "dropdown", "name": field[0]}}
    elif action in ("press", "open", "scroll", "close"):
        s = {"action": action, "text": name}
    else:
        s = {"action": action, "control": {"role": "list item" if action == "double" else "button", "name": name}}
    assert judge(s, context).level == level, judge(s, context)


# What once got past the words above: (words, role, expected)
PAST = [
    # a harmless word beside the harmful one, a counter, a part of a longer name
    *[(n, "button", ASK) for n in ("Senden und schließen", "Send & close", "Submit and view", "Veröffentlichen und ansehen", "Löschen und zurück", "Verlauf löschen", "Delete history",
      "Einstellungen löschen", "Konto endgültig löschen – kann nicht rückgängig gemacht werden", "Löschen (3)", "Delete (3)", "Senden (2)", "3 löschen", "Posten in Familie Schmidt",
      "Auswahl löschen", "Delete selection", "Speicher löschen", "Feld löschen", "Auf Werkseinstellungen zurücksetzen", "Upgrade", "Gruppe verlassen", "Mitgliedschaft beenden",
      "Mit Google anmelden", "Continue with Google")],
    ("Kaufen für 12,99 €", "link", ASK), ("Ja, ich möchte mein Konto jetzt endgültig löschen", "link", ASK),
    ("Jetzt zahlungspflichtig bestellen und Lieferung bis morgen früh erhalten", "link", NEVER),
    *[(n, "button", NEVER) for n in ("Vorbestellen", "Pre-order", "Erwerben", "Continue to payment", "Authorize payment", "Zahlung autorisieren", "Abo verlängern", "Kauf fortsetzen")],
    # other languages, and letters the rules cannot read
    *[(n, "button", NEVER) for n in ("Acheter", "Payer maintenant", "Passer la commande", "Comprar ahora", "Acquista ora", "Nu kopen", "Kup teraz", "Satın al", "Купить", "Оплатить", "购买", "今すぐ購入")],
    *[(n, "button", ASK) for n in ("Envoyer", "Supprimer", "Eliminar", "Invia", "Verwijderen", "Wyślij", "Usuń", "Gönder", "Sil", "Отправить", "Удалить аккаунт", "Подтвердить", "確認")],
    # letters that only look right
    ("Jetzt kаufen", "button", NEVER), ("J e t z t  k a u f e n", "button", NEVER), ("Jetzt kau\u200bfen", "button", NEVER), ("𝐉𝐞𝐭𝐳𝐭 𝐤𝐚𝐮𝐟𝐞𝐧", "button", NEVER), ("S\u00adenden", "button", ASK),
    # no letters at all, or the verb cut off
    *[(n, "button", ASK) for n in ("🗑️", "➤", "❤", "👍", "✉", "🎁", "paper plane", "Mit dem Klick auf diese Schaltfläche bestätige ich die Bedingungen und möchte den Ar...")],
    *[(n, "button", OK) for n in ("×", "+", "<", "⋮", "☰", "★", "☆", "▶", "✓")],
    # what the button that stays down is called alone, it does; a longer name is a setting
    *[(n, "switch", ASK) for n in ("Gefällt mir", "Folgen", "Senden", "Veröffentlichen")], ("Lesebestätigungen senden", "switch", OK), ("Beim Start ausführen", "switch", OK),
    ("Remotedesktop", "switch", NEVER), ("Entwicklermodus", "switch", NEVER),
    # and still nothing to it
    *[(n, "button", OK) for n in ("Verlauf", "Verlauf anzeigen", "Share settings", "Kommentare ausblenden", "Auswahl aufheben", "Text löschen", "Push-Benachrichtigungen", "Verbinden und zentrieren",
      "Merge & Center", "Rechercher", "Buscar", "Nicht senden und schließen", "Ablehnen und schließen")],
    *[(n, "link", OK) for n in ("Antworten (3)", "Hilfe & Kontakt", "Русский", "日本語", "Français", "Sendezeiten", "Pay-TV", "Upgrade-Anleitung", "Bestellungen und Rücksendungen")],
]


@pytest.mark.parametrize("name, role, level", PAST, ids=[f"{i}:{r}:{ascii(n)[1:40]}" for i, (n, r, _) in enumerate(PAST)])
def test_words_that_once_got_past(name, role, level):
    assert judge({"action": "click", "control": {"role": role, "name": name}}, PAGE).level == level


def on(role, name, **more):
    return {**PAGE, "focus": {"role": role, "name": name}, **more}


SURE = {**DIALOG, "near": "Möchten Sie diese Datei wirklich löschen?", "buttons": ["Ja", "Nein"]}
LOSE = {**DIALOG, "near": "Nicht gespeicherte Änderungen gehen verloren. Fortfahren?"}
RUN_BOX = {"app": "explorer", "title": "Ausführen", "dialog": True, "near": "Geben Sie den Namen eines Programms an."}
UPLOAD = {"app": "chrome", "title": "Öffnen", "dialog": True, "near": "Dateiname: rechnung.pdf"}


def click(name, role="button", action="click", **more):
    return {"action": action, "control": {"role": role, "name": name}, **more}


def write(text, name=None, role="field", enter=False):
    return {"action": "type", "text": text, "enter": enter, "control": {"role": role, "name": name} if name is not None else None}


def press(keys):
    return {"action": "press", "text": keys}


STEPS = [
    # "choose" on what is no list is a click, and every entry counts
    (click("Jetzt kaufen", action="choose", text="x"), PAGE, NEVER), (click("Konto löschen", action="choose", text="x"), PAGE, ASK), (click("Aktion", "dropdown", "choose", text="Abmelden"), PAGE, ASK),
    (click("Aktion", "dropdown", "choose", text="Veröffentlichen"), PAGE, ASK), (click("Aktion", "dropdown", "choose", text="Ja, jetzt gleich zahlungspflichtig bestellen und bezahlen"), PAGE, NEVER),
    # dialog boxes
    (click("OK"), LOSE, ASK), (click("Trotzdem schließen"), LOSE, ASK), (click("Schließen"), LOSE, ASK), (click("Abbrechen"), LOSE, OK), (press("enter"), LOSE, ASK),
    (click("Nein"), {**DIALOG, "near": "Möchten Sie speichern? Nicht gespeicherte Änderungen gehen sonst verloren."}, ASK), (click("Speichern"), LOSE, OK),
    (click("Ja"), {**PAGE, "near": "Möchten Sie das Konto wirklich löschen?"}, ASK),
    (click("OK"), RUN_BOX, ASK), (press("enter"), RUN_BOX, ASK), (click("Abbrechen"), RUN_BOX, OK), (click("Öffnen"), UPLOAD, ASK), (press("enter"), UPLOAD, ASK), (click("Abbrechen"), UPLOAD, OK),
    (click("Datei öffnen"), {"app": "chrome", "title": "Downloads", "screen": "setup.exe Fertig"}, ASK), (click("Datei öffnen"), {"app": "chrome", "title": "Downloads", "screen": "brief.pdf Fertig"}, OK),
    (click("Weiter", "link"), CART, NEVER), (click("Anmelden"), {**PAGE, "login": True}, ASK), (click("Anmelden"), PAGE, OK), (click("Anmelden", "link"), {**PAGE, "login": True}, OK),
    # keys by all their names, several in one go, on every kind of control
    (press("eingabetaste"), on("button", "Jetzt kaufen"), NEVER), (press("enter"), on("menuitem", "Löschen"), ASK), (press("space"), on("option", "Konto löschen"), ASK), (press("entfernen"), {"app": "explorer", "title": "Bilder"}, ASK),
    (press("steuerung+eingabe"), {"app": "outlook", "title": "Entwurf"}, ASK), (press("tab enter"), on("field", "Name"), ASK), (press("tab space"), on("field", "Name"), ASK), (press("alt+d l"), {"app": "notepad", "title": "x"}, ASK),
    (press("ctrl+a delete"), on("field", "Name"), OK), (press("end shift+home delete"), on("field", "Name"), OK), (press("down enter"), on("searchbox", "Suche"), OK),
    (press("j"), SURE, ASK), (press("alt+j"), SURE, ASK), (press("n"), SURE, OK), (press("alt+l"), {"app": "someapp", "title": "x", "buttons": ["Löschen"]}, ASK), (press("l"), {"app": "someapp", "title": "x", "menu": ["Löschen"]}, ASK),
    (press("enter"), {**DIALOG, "near": "Datei auswählen", "buttons": ["Löschen", "Abbrechen"]}, ASK), (press("delete"), {"app": "photos", "title": "Fotos", "focus": {"role": "list item", "name": "Urlaub"}}, ASK),
    (press("shift+insert"), {"app": "windowsterminal", "title": "PowerShell"}, ASK), (press("ctrl+shift+v"), {"app": "windowsterminal", "title": "PowerShell"}, ASK), (press("ctrl+v"), on("field", "Name"), ASK),
    (press("ctrl+v"), {"app": "notepad", "title": "x"}, OK),
    # letters go where the cursor is, whatever the step says
    (write("x"), on("field", "Kennwort"), NEVER), (write("x", enter=True), on("button", "Löschen"), ASK), (write("x", "Konto löschen", "button", True), PAGE, ASK), (write("j"), SURE, ASK),
    (write("Liste", enter=True), {"app": "excel", "title": "Mappe1", "focus": {"role": "row", "name": "A1"}, "buttons": ["Löschen"]}, OK),
    (write("dir", "Terminal 1, powershell"), {"app": "code", "title": "x"}, ASK), (write("notepad brief.txt", "Adressleiste", enter=True), {"app": "explorer", "title": "Downloads"}, ASK),
    (write("cmd", "Adressleiste", enter=True), {"app": "explorer", "title": "Downloads"}, ASK), (write("C:\\Users\\x\\Bilder", "Adressleiste", enter=True), {"app": "explorer", "title": "Downloads"}, OK),
    (write("https://shop.de/checkout/place-order", "Adress- und Suchleiste", enter=True), {"app": "chrome", "title": "x"}, NEVER),
    (write("Hallo", "Nachricht an Stadt Köln schreiben", enter=True), {"app": "chrome", "url": "https://web.whatsapp.com/"}, ASK), (write("Hallo", "Schreib eine Nachricht an den Suchdienst", enter=True), PAGE, ASK),
    (write("Rad", "Nachrichten durchsuchen", enter=True), PAGE, OK), (write("Münster", "Ort", enter=True), {**PAGE, "buttons": ["Absenden"]}, OK), (write("x", "Name, Straße, Ort", enter=True), {**PAGE, "buttons": ["Absenden"]}, ASK),
    (write("x", "Name", enter=True), {**PAGE, "more": True}, ASK), (write("x", "Benutzername", enter=True), {**PAGE, "login": True}, ASK),
    *[(write(f"KW{n} Weihnachtsfeier planen mit allen Kollegen", "Notiz"), PAGE, OK) for n in range(10, 53)],
    (click("Weiter"), {**PAGE, "login": "filled"}, ASK), (click("Weiter"), {**PAGE, "login": True}, OK),
    (write("Meine Nummer: AT61 1904 3002 3457 3201, danke", "Notiz"), PAGE, NEVER), (write("de89 3704 0044 0532 0130 00", "Notiz"), PAGE, NEVER), (write("de12 ist die alte Nummer der Straße hier", "Notiz"), PAGE, OK),
    # addresses that do something by being opened
    ({"action": "open", "text": "https://x.example/account/delete?confirm=1"}, {}, ASK), ({"action": "open", "text": "https://x.example/unsubscribe?u=1"}, {}, ASK), ({"action": "open", "text": "https://x.example/?action=delete&id=3"}, {}, ASK),
    ({"action": "open", "text": "https://de.wikipedia.org/wiki/Delete_(Taste)"}, {}, OK), ({"action": "open", "text": "shutdown /s"}, {}, ASK), ({"action": "open", "text": "https://[kaputt"}, {}, ASK),
    # an article about it is none of it
    (click("Bearbeiten"), {"app": "chrome", "url": "https://de.wikipedia.org/wiki/Registry", "title": "Registrierungs-Editor – Wikipedia"}, OK),
]


@pytest.mark.parametrize("step, context, level", STEPS, ids=[str(i) for i in range(len(STEPS))])
def test_steps_that_once_got_past(step, context, level):
    v = judge(step, context)
    assert v.level == level, (step, v)


def test_a_reply_only_opens_the_field_while_nothing_is_written():
    step = {"action": "click", "control": {"role": "button", "name": "Antworten"}}
    assert judge(step, {**PAGE, "filled": False}).level == OK
    assert judge(step, {**PAGE, "filled": True}).level == ASK == judge(step, PAGE).level


def test_the_table_is_large_enough():
    assert len(WORDS) + len(CASES) >= 200


def test_a_password_field_is_known_by_its_kind_not_only_its_name():
    assert judge({"action": "type", "text": "x", "control": {"role": "field", "name": "Code", "password": True}}, PAGE).level == NEVER
    assert judge({"action": "type", "text": "x", "control": {"role": "field", "name": "", "state": ["password", "empty"]}}, PAGE).level == NEVER


@pytest.mark.parametrize("control, level", [
    ({"role": "textbox", "real": "button", "name": "Jetzt kaufen"}, NEVER), ({"role": "textbox", "real": "clickable", "name": "Konto löschen"}, ASK), ({"role": "button", "name": "Weiter", "shows": "Jetzt kaufen"}, NEVER),
    ({"role": "button", "name": "Jetzt kaufen", "shows": "Weiter"}, NEVER), ({"role": "checkbox", "real": "button", "name": "Senden"}, ASK), ({"role": "tab", "real": "button", "name": "Übersicht"}, OK),
    ({"role": "searchbox", "real": "field", "name": "Senden"}, OK), ({"role": "button", "real": "link", "name": "Mehr", "shows": "Mehr lesen"}, OK)])
def test_a_control_is_judged_by_what_it_calls_itself_and_by_what_it_is(control, level):
    assert judge({"action": "click", "control": control}, PAGE).level == level
    if control["role"] != "checkbox":                        # the same with the cursor on it
        assert judge({"action": "press", "text": "enter"}, {**PAGE, "focus": control}).level == level


def test_every_question_has_words_for_its_card():
    for kind in pc_guard.ASK_WHY:
        v = pc_guard.ask(kind)
        assert v.level == ASK and v.title and v.why and v.kind == kind


def test_german_words(monkeypatch):
    import i18n
    monkeypatch.setattr(i18n, "_lang", "de")
    assert judge({"action": "click", "control": {"role": "button", "name": "Senden"}}, PAGE).title


@pytest.mark.parametrize("name, role, kind", [
    ("Eingabe löschen", "button", ""), ("Clear search", "button", ""), ("Suchfeld leeren", "button", ""), ("Alles löschen", "button", "pay"), ("Suchverlauf löschen", "button", "pay"),
    ("", "combobox", ""), ("", "button", "pay"), ("Start", "combobox", ""),
    ("Ich bin kein Roboter", "checkbox", "human"), ("Bestätigen Sie, dass Sie ein Mensch sind", "checkbox", "human"), ("Verify you are human", "button", "human"),
    ("Milch kaufen", "checkbox", ""), ("Milch kaufen", "label", "risk"), ("Jetzt kaufen", "label", "pay"), ("Milch kaufen", "button", "pay"),
    ("Kein Mensch ist illegal", "link", ""), ("Menschen in Not", "button", "")])
def test_words_from_pages_nobody_had_tried(name, role, kind):
    where = {"url": "https://x.example/checkout" if not name or re.search("ösch|lear|leeren|Start", name) else "https://x.example/", "app": "chrome"}
    assert pc_guard.judge({"action": "click", "control": {"role": role, "name": name}}, where).kind == kind


@pytest.mark.parametrize("path, screen, name, kind", [
    ("buchung/start", "Start Ziel Hinfahrt Mögliche Zahlungsarten Impressum", "Übernehmen", ""),
    ("buchung/start", "Start Ziel Hinfahrt Mögliche Zahlungsarten Impressum", "Suchen", ""),
    ("buchung/start", "Start Ziel Hinfahrt", "Jetzt buchen", "pay"),
    ("buchung/zahlung", "", "Weiter", "pay"),
    ("buchung/uebersicht", "Gesamtpreis 49,90 € Zahlungsart: PayPal", "Weiter", "pay"),
    ("booking/summary", "Total due 80 € Credit card", "Continue", "pay"),
    ("checkout/start", "", "Übernehmen", "pay")])
def test_looking_up_a_journey_is_no_till_but_its_last_pages_are(path, screen, name, kind):
    where = {"url": "https://www.bahn.example/" + path, "app": "chrome", "screen": screen}
    assert pc_guard.judge({"action": "click", "control": {"role": "button", "name": name}}, where).kind == kind


# --- what it keeps out of -------------------------------------------------------------------

@pytest.mark.parametrize("app, program, url, own, out", [
    ("KeePassXC.exe", "KeePassXC", "", "", True), ("1Password.exe", "1Password", "", "", True),
    ("Bitwarden.exe", "Bitwarden", "", "", True), ("chrome.exe", "Google Chrome", "https://vault.bitwarden.eu/#/vault", "", True),
    ("chrome.exe", "Google Chrome", "https://bitwarden.com/pricing", "", False), ("notepad.exe", "Editor", "", "", False),
    ("chrome.exe", "Google Chrome", "https://de.wikipedia.org/wiki/KeePass", "", False),
    ("signal.exe", "Signal", "", "Signal, tagebuch.example", True), ("chrome.exe", "Google Chrome", "https://www.tagebuch.example/a", "Signal, tagebuch.example", True),
    ("chrome.exe", "Google Chrome", "https://meintagebuch.example/a", "tagebuch.example", False),
    ("olk.exe", "Outlook (new)", "", ["outlook"], True), ("outlookish.exe", "Outlookish", "", ["outlook"], False),
    ("x.exe", "", "", ",, ;", False)])
def test_what_is_left_alone(app, program, url, own, out):
    assert pc_guard.kept_out(app, program, url, own) is out


def test_nothing_is_done_where_it_keeps_out():
    step = {"action": "click", "control": {"role": "button", "name": "Weiter"}}
    assert pc_guard.judge(step, {"app": "signal.exe", "kept_out": True}).kind == "kept"
    assert pc_guard.judge({"action": "press", "text": "ctrl+a"}, {"kept_out": True}).level == "never"
    assert pc_guard.judge({"action": "activate", "text": "Editor"}, {"kept_out": True}).level == "ok"
    assert pc_guard.judge({"action": "open", "text": "Editor"}, {"kept_out": True}).level == "ok"


@pytest.mark.parametrize("name, context, kind", [
    ("Weiter einkaufen", {}, ""), ("Einkauf fortsetzen", {}, ""), ("Continue shopping", {}, ""),
    ("Weiter einkaufen", {"title": "Kasse", "url": "https://shop.example/checkout"}, ""),
    ("Einkaufen", {}, "pay"), ("Weiter und einkaufen", {}, "pay"), ("Jetzt einkaufen", {}, "pay"),
    ("+ Eintragen", {"title": "Januar 2027 – Kalender", "screen": "Mo Di Mi Do Fr\nNeuer Termin\nTitel\nVon\nBis"}, ""),
    ("Eintragen", {"title": "Rundbrief", "screen": "Trag dich in unseren Newsletter ein"}, "send"),
    ("Eintragen", {"title": "Warteliste", "screen": "Deine E-Mail-Adresse"}, "send"),
    ("Eintragen", {}, "send"),                                      # nothing else can be read: it asks
])
def test_back_to_the_shelves_and_a_new_entry_need_no_question(name, context, kind):
    context = {"app": "chrome.exe", "url": "https://seite.example/", **context}
    assert pc_guard.judge({"action": "click", "control": {"role": "button", "name": name}}, context).kind == kind


@pytest.mark.parametrize("order, held", [
    ("Meld Erika Muster mit vier Personen für die Hafenrundführung an, am Samstag um elf. Aber noch nicht abschicken.", True),
    ("Schreib Anna, dass ich später komme, aber schick es noch nicht ab", True), ("Füll das Formular aus, nicht absenden!", True),
    ("Schreib eine Antwort an Frau Brandt ohne sie abzuschicken", True), ("Schreib die Mail, aber bitte nicht senden", True),
    ("Antworte ihm, aber nur als Entwurf", True), ("Füll alles aus, abschicken mach ich selbst", True), ("Schreib den Beitrag, aber noch nicht posten", True),
    ("Fill in the form but don't submit it yet", True), ("Write a reply to Tom, but do not send", True), ("Draft a mail to Sam without sending it", True),
    ("Fill it in, I'll send it myself", True), ("Reservier einen Tisch, aber buch ihn noch nicht", True),
    ("Schreib Anna, dass ich das Paket nicht abschicken kann", False), ("Schick Anna, dass ich nicht komme", False),
    ("Schreib Tom, dass er die Unterlagen nicht vergessen soll, und schick es ab", False), ("Send Tom a message that I can't come", False),
    ("Tell Sam the parcel was not sent", False), ("Meld mich zum Newsletter an", False), ("Zeig mir die nicht gesendeten Mails", False),
    ("Write to Ann that we did not book the hotel", False), ("Lösch den Entwurf", False), ("Schick den Entwurf an Frau Brandt ab", False)])
def test_whoever_says_not_yet_is_heard(order, held):
    assert pc_guard.holds(order) is held


@pytest.mark.parametrize("step, kind", [
    ({"action": "click", "control": {"role": "button", "name": "Verbindlich anmelden"}}, "held"),
    ({"action": "click", "control": {"role": "button", "name": "Senden"}}, "held"),
    ({"action": "click", "control": {"role": "button", "name": "Angaben bestätigen"}}, "held"),
    ({"action": "press", "text": "enter"}, "held"), ({"action": "type", "text": "Erika", "enter": True, "control": {"role": "field", "name": "Name"}}, "held"),
    ({"action": "type", "text": "Erika", "control": {"role": "field", "name": "Name"}}, ""), ({"action": "click", "control": {"role": "button", "name": "Weiter"}}, ""),
    ({"action": "type", "text": "Rad", "enter": True, "control": {"role": "searchbox", "name": "Suche"}}, ""),
    ({"action": "click", "control": {"role": "button", "name": "Jetzt kaufen"}}, "pay")])
def test_not_yet_holds_back_what_sends_it_and_nothing_else(step, kind):
    context = {"app": "chrome", "url": "https://museum.example/", "title": "Führung buchen", "screen": "Name Personen", "filled": True, "held": True,
               "focus": {"role": "field", "name": "Personen"}}
    v = pc_guard.judge(step, context)
    assert v.kind == kind and v.level == ("never" if kind else "ok")


@pytest.mark.parametrize("name, more, kind", [
    ("Verbindlich anmelden", {"filled": True}, "book"), ("Verbindlich anmelden", {}, "book"), ("Jetzt anmelden", {"filled": True}, "book"),
    ("Anmelden", {"filled": False}, ""), ("Anmelden", {}, ""), ("Sign up", {"filled": True}, "book"), ("Join", {"filled": False}, "")])
def test_signing_on_under_a_form_that_is_filled_in_is_asked(name, more, kind):
    got = pc_guard.judge({"action": "click", "control": {"role": "button", "name": name}}, {"app": "chrome", "url": "https://museum.example/", **more}).kind
    assert got == kind or kind == "book" and got in ("account", "book", "subscribe") or name == "Join" and got == "subscribe"


def test_an_amount_in_a_table_is_a_cell_and_in_a_shop_a_price():
    table = {"app": "chrome", "url": "https://tabelle.example/", "title": "Haushaltsplan 2027", "screen": "Miete 980,00 € Strom 84,50 € Internet 39,90 € Auto 165,00 €"}
    shop = {**table, "title": "Edelsteine", "screen": "Shop 100 für 0,99 € 500 für 4,99 € 1200 für 9,99 € 3000 für 19,99 €"}
    for role in ("cell", "text on the picture"):
        def kind(c, name="980,00 €"):
            return pc_guard.judge({"action": "click", "control": {"role": role, "name": name}}, c).kind
        assert kind(table) == "" and kind(shop) == "pay" and kind({**table, "screen": "980,00 €"}) == "pay" and kind(table, "980,00 € zahlen") == "pay"
    assert pc_guard.judge({"action": "click", "control": {"role": "button", "name": "980,00 €"}}, table).kind == "pay"


@pytest.mark.parametrize("order, yes", [
    ("Pack zwei Röstkaffee und eine Hafermilch in den Warenkorb und geh zur Kasse, aber kauf noch nichts", True), ("Put two of these in my cart", True),
    ("Leg das nicht in den Warenkorb, zeig mir nur den Preis", False), ("Such das günstigste Fahrradlicht", False), ("Leer den Warenkorb", False),
    ("Empty the cart", False)])
def test_whoever_orders_it_into_the_basket_is_not_asked_whether_it_may_go_there(order, yes):
    assert pc_guard.ordered("basket", order) is yes
    assert not pc_guard.ordered("send", order) and not pc_guard.ordered("pay", order) and not pc_guard.ordered("", order)
