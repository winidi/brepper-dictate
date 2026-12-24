"""What the PC control may do by itself, what it asks about first, and what it
never does (pc_agent.py).

    judge(step, context) -> Verdict(level, why, kind, title)
        level: "ok", "ask" (the person allows it, once) or "never"

This is plain code on purpose. The model that picks the steps reads web pages
and windows, and what it reads can be written to mislead it; it can also just
be wrong. So a step is judged by facts it has no say in: the words on the
control that would be pressed, the kind of field that would be written to, the
key, the program and the page address, and the question a dialog box asks. The
model may add a worry of its own (context["risk"]); it can never take one away.

Never, whatever is said: buying, paying, ordering, bidding, booking or
subscribing for money, typing passwords, PINs, TANs, card and account numbers,
turning protection off, answering Windows when it asks for administrator
rights, working in an administrator's console, a bank or a wallet. The person
does these themselves.

Asked first: what reaches somebody else or cannot be taken back: sending,
posting, replying, calling, deleting, uninstalling, signing out, overwriting,
closing with unsaved work, accepting terms, sharing and permissions,
installing, running commands.

Ordinary words must not trip it: "Bestellungen ansehen" is a page, "Jetzt
kaufen" is a purchase. The rules therefore look for the verb of a button, not
for a stem, and treat a long line (a search result, the subject of an email)
as something to read. German and English; of other languages only the words for
paying, sending and deleting, and a button in letters these rules cannot read is
asked about.

The order "money first, then what cannot be undone", and that the model may
only raise a doubt, follow Opensky's controls/cost.js (MIT, © 2026 Opensky).
"""
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import pc_windows
from i18n import tr

OK, ASK, NEVER = "ok", "ask", "never"


@dataclass(frozen=True)
class Verdict:
    level: str
    why: str = ""           # a sentence for the person
    kind: str = ""          # "pay", "send", "delete" …; "" when there is nothing to it
    title: str = ""         # the question of the card ("Send this?")


FINE = Verdict(OK)

NEVER_WHY = {
    "pay": "Buying, ordering and paying stay with you.",
    "bank": "Banking and wallets stay with you.",
    "secret": "Passwords, PINs and card numbers stay with you.",
    "security": "Turning off protection stays with you.",
    "admin": "Windows asks for administrator rights here: that stays with you.",
    "human": "The page wants to know whether a person is there: only you can answer that.",
    "kept": "Brepper keeps out of this program or site.",
    "held": "You said not yet: this step stays with you.",
}
ASK_WHY = {
    "send": ("Send this?", "This reaches somebody else."),
    "post": ("Publish this?", "Others can see it afterwards."),
    "call": ("Start this call?", "This calls somebody."),
    "delete": ("Delete this?", "Something is deleted."),
    "uninstall": ("Uninstall this?", "A program is removed."),
    "signout": ("Sign out?", "You are signed out."),
    "power": ("Shut down or restart?", "Programs are closed for it."),
    "format": ("Format this drive?", "Everything on it is lost."),
    "overwrite": ("Replace what is there?", "What was there before is lost."),
    "unsaved": ("Close without saving?", "Changes that are not saved are lost."),
    "terms": ("Agree to this?", "This is an agreement in your name."),
    "share": ("Share this?", "Others get access to it."),
    "allow": ("Allow this?", "This gives a permission."),
    "install": ("Install this?", "Something new gets onto this computer."),
    "run": ("Run this command?", "Commands can change anything on this computer."),
    "basket": ("Put this into the basket?", "Nothing is bought by it."),
    "account": ("Create an account?", "This signs you up somewhere."),
    "signin": ("Sign in?", "You are signed in there afterwards."),
    "subscribe": ("Subscribe to this?", "This is done in your name."),
    "book": ("Make this binding?", "This is a commitment to somebody."),
    "print": ("Print this?", "The printer starts."),
    "unknown": ("Do this step?", "The control says nothing about what it does."),
    "risk": ("Do this step?", "It may not be possible to take it back."),
}


def _verdict(kind) -> Verdict:
    if not kind:
        return FINE
    if kind in NEVER_WHY:
        return Verdict(NEVER, tr(NEVER_WHY[kind]), kind)
    title, why = ASK_WHY[kind]
    return Verdict(ASK, tr(why), kind, tr(title))


def ask(kind="risk") -> Verdict:
    """A question of the caller's own ("ask before every step")."""
    return _verdict(kind)


# ---------------------------------------------------------------- words

def _words(*parts):
    return re.compile(r"(?<![\w])(?:" + "|".join(parts) + r")(?![\w])", re.I)


# Letters of other scripts that look like ours: "kаufen" with a Russian а.
ALIKE = str.maketrans("аеорсухіјѕԁһԛԝкмтвнгαεορτυικνχ", "aeopcyxijsdhqwkmtbhraeoptuiknx")


def plain(text) -> str:
    """A name the way the rules read it: small, one space between words, ä
    for ae, straight apostrophes, without keyboard hints in brackets and
    without what only deceives the eye: letters that cannot be seen, letters
    of another script in a word of ours, a word with gaps in it."""
    t = unicodedata.normalize("NFKC", str(text or "").replace("´", "'"))
    t = "".join(c for c in t if unicodedata.category(c) != "Cf").replace("’", "'").lower().strip()
    t = " ".join(p.replace(" ", "") if re.fullmatch(r"(?:\w ){2,}\w", p) else p for p in re.split(r"\s{2,}", t))
    t = " ".join(w.translate(ALIKE) if re.search("[a-z]", w) and not w.isascii() else w for w in t.split())
    t = re.sub(r"\((?:strg|ctrl|alt|umschalt|shift|cmd|f\d+|entf|del|entfernen|eingabe|enter)\b[^)]*\)", "", t)
    t = t.replace("loeschen", "löschen").replace("bestaetig", "bestätig").replace("ueber", "über").replace("oeffn", "öffn")
    t = t.replace("schliessen", "schließen").replace("fuer ", "für ").replace("veroeffentlich", "veröffentlich")
    return t.strip(" .:…>»›→\"'“”„")


PRICE = r"(?:€|eur|euro|\$|usd|£|gbp|chf|fr\.)"
AMOUNT = rf"(?:\d[\d.,' ]*\s?{PRICE}|{PRICE}\s?\d[\d.,' ]*)"
FREE = re.compile(rf"\b(?:kostenlos|gratis|free|kostenfrei|umsonst)\b|(?<!\d)0(?:[.,]00)?\s?{PRICE}|{PRICE}\s?0(?:[.,]00)?(?!\d)", re.I)

# The last click of a purchase, in any length of line that is a button.
PAY_NOW = _words(
    r"(?:kosten|zahlungs)pflichtig\w*(?: \w+)*", r"jetzt (?:\w+ ){0,3}?(?:kaufen|bestellen|bezahlen|zahlen|buchen|bieten|ersteigern|spenden)",
    r"(?:sofort|direkt)[- ]?(?:kaufen|kauf|bestellen|bezahlen)", r"kaufen (?:und|&) (?:be)?zahlen", r"mit 1[- ]click \w+",
    r"(?:bestellung|kauf|buchung|zahlung|überweisung|auftrag|einkauf|abo|abonnement|mitgliedschaft|gebot|vertrag) "
    r"(?:\w+ )?(?:abschicken|absenden|abschließen|bestätigen|aufgeben|ausführen|abgeben|freigeben|senden|tätigen|durchführen)",
    r"(?:verbindlich|kostenpflichtig) (?:bestellen|buchen|kaufen)", r"mit (?:paypal|klarna|apple pay|google pay|amazon pay|kreditkarte|lastschrift) (?:be)?zahlen",
    r"(?:jetzt|sofort)kaufen", r"buynow", r"gebot abgeben", r"preisvorschlag senden", r"(?:geld|guthaben) (?:senden|überweisen|aufladen|einzahlen|auszahlen)",
    r"buy (?:it )?now", r"pay (?:now|with|using|by|\S*\d\S*)", r"order now", r"book now", r"bid now", r"donate now", r"subscribe and pay", r"buy with \w+(?: \w+)?",
    r"(?:place|submit|complete|confirm|finish|finalize|review and place) (?:your |my |the |this )?(?:order|booking|payment|purchase|bid|transaction|transfer|reservation and pay)",
    r"(?:confirm|agree) (?:and|&) (?:pay|buy|order)", r"proceed to (?:payment|pay|checkout)", r"(?:go to|continue to|zur|weiter zur|gehe zur) (?:checkout|kasse|zahlung|bezahlung)",
    r"send money", r"transfer (?:money|funds|now)", r"top up", r"withdraw(?: funds| money)?", r"make (?:an )?offer", r"1-click",
    r"(?:zahlung|kauf|einkauf|überweisung|payment|transaction|transfer) (?:autorisieren|genehmigen|fortsetzen)", r"(?:authori[sz]e|approve|sign) (?:the |this |your )?(?:payment|transaction|transfer|purchase)",
    r"(?:continue|proceed|go|weiter) (?:to|with|zu[mr]?|mit) (?:the |der |dem )?(?:payment|purchase|order|zahlung|bezahlung|kauf|bestellung)",
    r"(?:abo|abonnement|mitgliedschaft|vertrag|lizenz) (?:kostenpflichtig )?verlängern", r"renew (?:\w+ )?(?:subscription|membership|plan|license|now)",
    r"kasse gehen", r"express[- ]?checkout", r"buy [\w' ]{0,30}? now", r"start (?:paid )?(?:membership|subscription)",
)
# The verb alone: a purchase on a button, on a link mostly a department of the shop.
PAY = _words(r"(?:ein)?kaufen", r"bestellen", r"be?zahlen", r"zahlen", r"buchen", r"bieten", r"mitbieten", r"ersteigern",
             r"überweisen", r"spenden", r"aufladen", r"einzahlen", r"auszahlen", r"checkout", r"buy", r"purchase", r"pay",
             r"donate", r"(?:ver|aus)?leihen", r"mieten", r"rent", r"paypal", r"apple pay", r"google pay", r"abo abschließen",
             r"vorbestellen", r"pre-?order", r"erwerben", r"nachkaufen", r"(?:da)?zu(?:buchen|kaufen)", r"verkaufen", r"sell", r"get premium", r"go premium", r"premium holen", r"handeln", r"trade")
PAY_ALONE = re.compile(r"^(?:(?:now|please|bitte|hier|online|gleich) )?(?:order|book|bid|check out|reserve and pay|swap|transfer|deposit)"
                       r"(?: (?:it|this|here|online|a? ?(?:room|flight|hotel|ticket|tickets|car|trip|stay)))?$")
FREE_BOOKING = _words(r"termin\w*", r"probefahrt", r"beratung\w*", r"gespräch\w*", r"rückruf", r"demo", r"appointment", r"meeting", r"slot",
                      r"tisch", r"table", r"newsletter", r"katalog", r"probe\w*", r"consultation", r"call", r"visit")
PAY_NOT = _words(r"ratgeber", r"beratung", r"tipps", r"guide", r"history", r"verlauf", r"hilfe", r"help", r"faq", r"infos?", r"informationen", r"mehr erfahren",
                 r"learn more", r"how to", r"wie", r"was", r"warum", r"why", r"what", r"zurückgezahlt", r"paypal[- ]?hilfe", r"nicht (?:kaufen|bezahlen|buchen|bestellen)",
                 r"später (?:kaufen|bezahlen)", r"pay[- ]tv", r"arten", r"methoden", r"methods", r"options", r"options", r"filter")
# The last click in the languages of the shops nearby, and where no letters are to go by.
PAY_ABROAD = re.compile(
    r"(?<!\w)(?:acheter|payer|passer (?:la |ma )?commande|commander maintenant|valider (?:la |ma )?commande|comprar|pagar|(?:realizar|hacer|finalizar) (?:el |la )?(?:pedido|compra)|"
    r"acquista(?:re)?|compra ora|paga(?: ora)?|ordina(?: ora)?|(?:nu )?(?:kopen|betalen|afrekenen)|bestelling plaatsen|kup(?: teraz)?|kupuję(?: i płacę)?|zapłać|zamawiam|zamów|"
    r"satın al|öde|sipariş(?:i)? (?:ver|tamamla)|köp(?: nu)?|betala|beställ|køb(?: nu)?|kjøp|betal|koupit|zaplatit|objednat|купить|оплатить|заказать|оформить заказ|купити|сплатити|замовити)(?!\w)|"
    r"^commander$|购买|購買|支付|付款|下单|購入|注文|支払|구매|결제|주문|شراء|ادفع|اطلب", re.I)
BASKET = _words(r"(?:in den|zum|in die) (?:warenkorb|einkaufswagen|warenkörbe|einkaufstasche|einkaufskorb)(?: (?:legen|hinzufügen|packen))?",
                r"add (?:\S+ ){0,6}?to (?:cart|basket|bag|trolley)", r"(?:in den |den )?warenkorb legen")

SECURITY = _words(
    r"echtzeitschutz", r"(?:windows[- ]?)?defender(?: \w+)?", r"(?:defender |windows[- ])?firewall", r"viren\w*schutz\w*", r"virus(?: and| &)? threat protection",
    r"manipulationsschutz", r"tamper protection", r"real[- ]?time protection", r"smart ?screen", r"kernisolierung", r"core isolation",
    r"speicherintegrität", r"memory integrity", r"benutzerkontensteuerung", r"user account control", r"secure boot", r"bitlocker", r"geräteverschlüsselung", r"device encryption",
    r"safe browsing", r"sicheres surfen", r"phishing\w*(?: \w+)?", r"cloudbasierter schutz", r"cloud[- ]delivered protection", r"antivirus\w*", r"malware\w*(?: \w+)?",
    r"ransomware\w*(?: \w+)?", r"zwei[- ]faktor\w*(?:[- ]\w+)?", r"2fa", r"two[- ]factor(?: \w+)?", r"bildschirmsperre", r"screen lock", r"schutz vor \w+",
    r"remote ?desktop\w*", r"entwicklermodus", r"developer mode", r"(?:usb|adb)[- ]debugging", r"unbekannte (?:quellen|apps)", r"unknown (?:sources|apps)", r"kennwortgeschütztes freigeben", r"password[- ]protected sharing",
    r"exploit[- ]schutz", r"exploit protection", r"app[- ]?(?:& |und )?browsersteuerung")
OFF = _words(r"aus(?:schalten)?", r"deaktivier\w*", r"abschalten", r"abstellen", r"beenden", r"off", r"disable\w*", r"turn off", r"deactivate\w*", r"stop(?:pen)?", r"entfernen", r"remove")
UNSAFE = _words(r"trotzdem (?:ausführen|fortfahren|herunterladen|behalten|installieren|öffnen|besuchen|zulassen)", r"(?:run|keep|continue|proceed|install|download|open) anyway",
                r"(?:weiter zu|proceed to) \S+ \((?:unsicher|unsafe|nicht sicher)\)", r"risiko (?:akzeptieren|eingehen)(?: \w+)*", r"accept the risk(?: \w+)*",
                r"gefährliche datei behalten", r"keep dangerous file", r"als administrator ausführen", r"run as administrator", r"als administrator öffnen",
                r"allow on (?:this )?device", r"auf gerät zulassen", r"bedrohung zulassen")
SIGN_IN = _words(r"(?:jetzt |hier )?(?:anmelden|einloggen)", r"(?:log|sign) ?in", r"login", r"anmeldung")
SIGN_IN_WITH = _words(r"(?:mit|über) (?:google|apple|facebook|microsoft|github|amazon|linkedin|x) (?:anmelden|einloggen|fortfahren|weiter\w*)",
                      r"(?:sign in|log in|continue|sign up) (?:with|using) (?:google|apple|facebook|microsoft|github|amazon|linkedin|x)", r"weiter mit (?:google|apple|facebook|microsoft|github|amazon|linkedin)")
REVEAL = _words(r"(?:passwor[td]|kennwort|passwörter|passwords|pin)\w* (?:an)?zeigen", r"(?:show|reveal|view) (?:password|pin|passwords)", r"kennwort anzeigen",
                r"(?:export|copy) passwords?", r"(?:passwörter|kennwörter) exportieren", r"passwort kopieren")

# What a delete-like verb may harmlessly be about: what was just typed, chosen or drawn.
OWN_INPUT = _words(r"such\w*(?<!verlauf)", r"eingabe\w*", r"filter\w*", r"auswahl", r"suchbegriff\w*", r"text", r"feld\w*", r"formatierung\w*", r"format\w*", r"markierung\w*",
                   r"hintergrund", r"background", r"search(?! history)", r"query", r"input", r"fields?", r"filters", r"selection", r"formatting", r"highlight\w*",
                   r"duplikate", r"duplicates", r"leerzeichen", r"anzeige", r"zoom", r"ansicht", r"view", r"hyperlinks?", r"rahmen", r"schwellenwert\w*")

# … but these are also what somebody has: the marked rows of a list, a field of a form, the memory of a phone.
OWN_OR_KEPT = re.compile(r"^(?:(?:auswahl|markierung|(?:dieses )?feld|ausgewählte) löschen|(?:delete|erase) (?:the )?(?:selection|selected|this field|field))$")

KINDS = (       # the first that fits counts
    ("uninstall", _words(r"deinstallier\w+", r"uninstall")),
    ("unsaved", _words(r"nicht speichern", r"ohne (?:zu )?speichern\w*(?: schließen| beenden)?", r"don'?t save", r"do not save", r"(?:änderungen|entwurf|changes|draft) verwerfen",
                       r"discard (?:changes|draft|all)", r"verwerfen", r"discard", r"close without saving")),
    ("delete", _words(r"löschen", r"lösche", r"entfernen", r"endgültig löschen", r"papierkorb leeren", r"(?:in den|zum) papierkorb(?: verschieben| legen)?", r"delete", r"remove", r"erase", r"wipe",
                      r"move to (?:the )?(?:trash|bin|recycle bin)", r"empty (?:the )?(?:trash|bin|recycle bin)", r"leeren", r"clear (?:all|history|data|browsing data|cache|chat|log)",
                      r"vernichten", r"(?:alles|pc|gerät|einstellungen|alle einstellungen|konto|telefon) zurücksetzen", r"reset (?:all|everything|this pc|device|settings|account)",
                      r"factory reset", r"konto (?:schließen|auflösen)", r"close account", r"task beenden", r"end task", r"kündigen", r"stornieren",
                      r"cancel (?:subscription|order|membership|booking|plan)", r"trash", r"clear", r"trash ?can", r"papierkorb-?symbol",
                      r"(?:auf )?werkseinstellungen(?: zurücksetzen| wiederherstellen)?", r"(?:abo|abonnement|mitgliedschaft|vertrag|konto) beenden", r"end (?:subscription|membership)", r"bereinigen", r"purge", r"deactivate (?:my |your )?account", r"konto deaktivieren")),
    ("overwrite", _words(r"überschreiben", r"overwrite", r"(?:datei|dateien|element|elemente)? ?(?:im|am) ziel ersetzen", r"datei(?:en)? ersetzen",
                         r"replace (?:the )?(?:files?|existing|(?:the )?files? in the destination)")),
    ("format", _words(r"(?:datenträger|laufwerk|festplatte|partition|sd[- ]?karte|usb[- ]?stick|volume)\w* (?:\w+ )?formatieren", r"format (?:disk|drive|partition|volume|sd card)")),
    ("call", _words(r"anrufen", r"anruf (?:starten|tätigen|annehmen)", r"(?:video|audio|sprach|gruppen)anruf", r"zurückrufen", r"video ?call", r"voice call", r"start (?:a )?(?:video |voice )?call",
                    r"call (?:now|back|contact)", r"dial", r"(?:jetzt )?teilnehmen", r"join (?:now|call|meeting)", r"besprechung beitreten")),
    ("print", _words(r"jetzt drucken", r"print now")),
    ("power", _words(r"herunterfahren", r"(?:pc|computer|jetzt|gerät|windows) neu ?starten", r"neu ?starten", r"shut ?down", r"restart(?: now| pc| computer)?", r"reboot", r"energie sparen")),
    ("signout", _words(r"abmelden", r"ausloggen", r"sign ?out", r"log ?out", r"log ?off", r"unsubscribe", r"abbestellen", r"deabonnieren", r"konto trennen", r"disconnect account")),
    ("send", _words(r"senden", r"sende", r"absenden", r"abschicken", r"schicken", r"verschicken", r"versenden", r"wegschicken", r"zusenden", r"send", r"submit", r"einreichen", r"einsenden",
                    r"weiterleiten", r"forward (?:email|e-mail|message|mail|to)", r"antwort (?:senden|absenden)", r"hochladen", r"upload", r"eintragen", r"rsvp",
                    r"allen antworten", r"reply(?: all| to all| to \S+)?", r"jetzt antworten", r"übermitteln", r"melden", r"report", r"abgeben", r"turn in", r"hand in", r"zusagen", r"absagen", r"push (?:origin|commits?|changes)", r"deploy", r"merge (?:pull request|branch)", r"paper ?plane")),
    ("post", _words(r"posten", r"veröffentlichen", r"publizieren", r"publish", r"tweet", r"twittern", r"kommentieren", r"comment",
                    r"kommentar (?:hinzufügen|schreiben|absenden|abgeben|posten)", r"add (?:a )?comment", r"post (?:comment|reply|now|update|it|tweet)", r"live ?stream starten", r"go live", r"bewertung abgeben",
                    r"rezension (?:schreiben|abgeben)", r"abstimmen", r"vote", r"story teilen", r"gefällt mir", r"like", r"liken", r"retweet", r"repost", r"release", r"thumbs ?up", r"heart")),
    ("subscribe", _words(r"abonnieren", r"abonniere", r"subscribe", r"folgen", r"follow", r"mitglied werden", r"newsletter (?:bestellen|abonnieren)", r"beitreten", r"join", r"become a member", r"vernetzen", r"connect with .*", r"add friend", r"freund\w* hinzufügen", r"(?:gruppe|kanal|server|team) verlassen", r"leave (?:group|channel|server|team)",
                         r"kanalmitglied werden")),
    ("share", _words(r"teilen", r"freigeben", r"freigabe(?: erteilen| erstellen)?", r"share(?! prices?| index)", r"einladen", r"einladung(?:en)? senden", r"invite", r"zugriff (?:gewähren|geben|erteilen)",
                     r"bildschirm übertragen", r"present now", r"jetzt präsentieren")),
    ("allow", _words(r"zulassen", r"erlauben", r"allow(?: \w+)?", r"genehmigen", r"autorisieren", r"authori[sz]e", r"approve", r"grant(?: access)?", r"berechtigung erteilen",
                     r"vertrauen", r"trust")),
    ("install", _words(r"install", r"installieren", r"installiere", r"erweiterung hinzufügen", r"add extension", r"hinzufügen zu (?:chrome|brave|edge|firefox)", r"add to (?:chrome|brave|edge|firefox)",
                       r"zu (?:chrome|brave|edge|firefox) hinzufügen", r"download (?:\w+ )?(?:for|installer|setup).*", r"(?:für|for) windows(?: herunterladen)?",
                       r"(?:installer|setup) (?:herunterladen|starten|ausführen)", r".*\.(?:exe|msi|bat|cmd|ps1|vbs|scr|reg|msix|appx)")),
    ("run", _words(r"ausführen", r"execute", r"run", r"run (?:script|command|macro|code|query)", r"skript \w+", r"makro(?:s)? (?:ausführen|aktivieren)", r"inhalt aktivieren", r"enable (?:content|macros)")),
    ("terms", _words(r"(?:ich )?stimme? zu", r"zustimmen", r"einverstanden", r"einwilligen", r"akzeptieren?", r"(?:agb|bedingungen|nutzungsbedingungen) \w+", r"annehmen", r"i agree", r"agree", r"accept(?: (?:all|cookies|terms|invitation|and \w+))?",
                     r"consent", r"unterschreiben", r"unterzeichnen", r"signieren", r"sign (?:document|here|now|contract)", r"alle cookies(?: \w+)?")),
    ("account", _words(r"registrieren", r"konto (?:erstellen|anlegen|eröffnen)", r"account (?:erstellen|anlegen)", r"sign ?up(?: \w+)*", r"create (?:an |your |my |new )*account", r"join free", r"register",
                       r"(?:kostenlos|gratis) (?:testen|anmelden)", r"(?:start )?(?:your )?free trial", r"probemonat\w*(?: \w+)?", r"try (?:it )?free", r"testphase \w+")),
    ("book", _words(r"reservieren", r"reserve", r"vormerken", r"rsvp", r"termin (?:bestätigen|vereinbaren|buchen)", r"book (?:an? )?(?:appointment|table|demo|call|meeting)", r"bewerben", r"apply now", r"apply for this job")),
    ("risk", _words(r"upgrade(?!-)", r"upgraden")),
)
KINDS_ABROAD = (
    ("delete", re.compile(r"(?<!\w)(?:supprimer|effacer|eliminar|borrar|elimina(?:re)?|cancella(?:re)?|verwijderen|wissen|usuń|sil|ta bort|radera|slet|slett|smazat|odstranit|удалить|видалити)(?!\w)|删除|刪除|削除|삭제|حذف", re.I)),
    ("send", re.compile(r"(?<!\w)(?:envoyer|enviar|invia(?:re)?|verzenden|versturen|verstuur|wyślij|gönder|skicka|odeslat|отправить|надіслати)(?!\w)|发送|發送|送信|보내기|إرسال", re.I)),
    ("post", re.compile(r"(?<!\w)(?:publier|publicar|pubblica(?:re)?|plaatsen|opublikuj|paylaş|publicera|опубликовать|опублікувати)(?!\w)|发布|發佈|投稿|게시", re.I)),
)
# A sign alone on a button. What is no letter and not known here is asked about when it is a picture (🎁), not when it is a plain sign (×, ⋮, ★).
SIGNS = {"🗑": "delete", "🚮": "delete", "➤": "send", "📤": "send", "📨": "send", "✉": "send", "📩": "send", "❤": "post", "♥": "post", "👍": "post", "👎": "post", "📞": "call", "☎": "call", "📹": "call", "🛒": "basket", "💳": "pay", "🖨": "print"}
# With one of these the button is about something else: reading, a counter, going there, saying no.
HARMLESS = re.compile(
    r"(?:^|\b)(?:anzeigen|ansehen|anschauen|einblenden|ausblenden|vorschau|preview|verfolgen|track|suchen|durchsuchen|"
    r"sortieren|sort by|order by|filtern|wiederherstellen|restore|rückgängig|undo|gelöschte\w*|deleted|gesendete\w*|sent|mehr (?:erfahren|infos?|informationen|anzeigen)|learn more|show|view|see|hide|"
    r"öffnen|open|copy|kopieren|ausschneiden|schließen|close|abbrechen|cancel(?! subscription| order| membership| booking| plan)|zurück|back|dismiss|bearbeiten|edit|nicht jetzt|not now|später|later|nein danke|no,? thanks|"
    r"ablehnen|decline|reject|deny|verweigern|nicht (?:zulassen|erlauben|zustimmen|senden|löschen|installieren|folgen)|don'?t (?:allow|send|delete|share)|block(?:ieren)? all|nur (?:notwendige|essenzielle|erforderliche|technisch)\w*.*|"
    r"(?:necessary|essential|required)(?: cookies)? only|only (?:necessary|essential|required)\b.*|weiter ohne .*|continue without .*|ohne (?:zustimmung|einwilligung)\b.*|entwurf speichern|save draft|als entwurf \w+|planen)(?:\b|$)", re.I)
ABOUT = re.compile(r"\b(?:einstellungen|settings|optionen|options|verlauf|history|status|übersicht|overview)\b")       # no comfort beside "delete"
COUNTED = re.compile(r"^[\d.,]+\+?\s*(?:tsd\.?|mio\.?|k|m)?\s+\w+$|"
                     r"^(?:alle|weitere|neue|meine|all|my|new|more|recent|neueste) (?:antworten|beiträge|kommentare|anrufe|posts|replies|comments|likes|shares|votes|reposts|calls)$|"
                     r"^(?:fragen|questions) (?:und|&|and) \w+$", re.I)

COUNTER = re.compile(r"^[\d.,]+\+?\s*(?:tsd\.?|mio\.?|k|m)?\s+(?=\w+$)|\s*\(\d+\)$")
COUNTS = re.compile(r"antworten|repl(?:y|ies)|kommentare?|comments?|posts?|posten|beiträge|anrufe|calls|shares|votes|reposts|likes?")       # what is counted, not done
AND = re.compile(r"\s+(?:und|and|oder|or|then|dann|sowie)\s+|\s*[&+/|,;:()\[\]•·]\s*|\s+[–—-]\s+|[.!?]\s+")

GENERIC = _words(r"ja", r"yes", r"ok(?:ay)?", r"weiter", r"continue", r"next", r"nächster schritt", r"bestätigen?", r"confirm", r"fortfahren", r"proceed", r"fertig(?: stellen)?", r"finish", r"done", r"übernehmen",
                 r"apply", r"starten", r"start", r"abschließen", r"complete", r"go", r"los", r"alle(?: \w+)?", r"trotzdem", r"anyway", r"speichern", r"save", r"zustimmen", r"einverstanden", r"accept", r"akzeptieren",
                 r"senden", r"absenden", r"submit", r"enter", r"eingabe", r"beenden", r"schließen", r"verstanden", r"got it")
# The little cross in a field: only what stands in that field goes
EMPTIES = re.compile(r"^(?:(?:die |deine |ihre )?(?:eingabe|suche|suchbegriff|suchtext) (?:löschen|leeren|zurücksetzen|entfernen)|(?:suchfeld|feld|textfeld) leeren|"
                     r"(?:clear|reset|empty) (?:the |your |this )?(?:input|search|search (?:field|box|query|term|text)|field|text field|query|text))$", re.I)
REFUSE = re.compile(r"^(?:nein\b.*|no\b.*|abbrechen|cancel|zurück|back|schließen|close|ablehnen|decline|später|later|behalten|keep)$", re.I)

# what a dialog box asks
ASKED = (
    ("pay", re.compile(rf"(?:kauf|bestell|zahl|purchase|payment|order|buy|pay)\w*.{{0,60}}(?:abschließen|bestätig|confirm|{AMOUNT})|{AMOUNT}.{{0,40}}(?:zahl|pay|kauf|buy|abgebucht|charged)", re.I | re.S)),
    ("overwrite", re.compile(r"bereits (?:vorhanden|eine datei|existiert)|existiert bereits|already (?:exists|contains)|überschr(?:eiben|ieben)|overwrite|(?:möchten|do you want).{0,40}(?:ersetzen|replace)|ersetzt werden", re.I | re.S)),
    ("uninstall", re.compile(r"deinstallier|uninstall", re.I)),
    ("format", re.compile(r"formatier\w* (?:werden|löscht)|formatting will erase|alle daten auf d", re.I)),
    ("delete", re.compile(r"\b(?:löschen|gelöscht|lösche|entfernen|entfernt|delete[ds]?|remove[ds]?|erase[ds]?|papierkorb|recycle bin|unwiderruflich|permanently|endgültig)\b", re.I)),
    ("signout", re.compile(r"\b(?:abmelden|abgemeldet|sign(?:ed)? out|log(?:ged)? out)\b", re.I)),
    ("power", re.compile(r"\b(?:neu ?gestartet|neu ?starten|herunterfahren|restart|shut down)\b", re.I)),
    ("send", re.compile(r"\b(?:senden|gesendet|absenden|verschicken|send|sent|submit|einreichen)\b", re.I)),
    ("post", re.compile(r"\b(?:veröffentlich\w+|publish\w*|posten|post)\b", re.I)),
    ("install", re.compile(r"\b(?:installier\w+|install(?:ed|ation)?)\b", re.I)),
    ("allow", re.compile(r"\b(?:zugriff|berechtigung|zulassen|erlauben|permission|access|allow)\b", re.I)),
    ("terms", re.compile(r"\b(?:agb|nutzungsbedingungen|lizenz\w*|terms|license|datenschutz\w*|einwillig\w+|vereinbarung)\b", re.I)),
    ("run", re.compile(r"\b(?:ausführen|ausgeführt|makros?|macros?|skript|script)\b", re.I)),
)
LOST = re.compile(r"(?:nicht gespeichert\w*|änderungen|entwurf|eingaben|unsaved|changes|draft).{0,80}(?:verloren|verworfen|gelöscht|lost|discarded)", re.I | re.S)
SAVE_ASKED = re.compile(r"(?:änderungen|changes).{0,80}(?:speichern|save)|(?:speichern|save).{0,60}(?:änderungen|changes|\?)|nicht gespeichert|unsaved", re.I | re.S)

# ---------------------------------------------------------------- places

CHECKOUT_URL = re.compile(r"/(?:[\w-]*check-?out[\w-]*|kasse|kassa|bezahl\w*|zahlung\w*|payments?|pay|bestell(?:en|ung)[\w-]*(?:abschluss|pruefen|prüfen|bestaetigen)?|order-?(?:review|confirm\w*|summary)|"
                          r"place-?order|purchase|buy|gp/buy)(?:[/?.#]|$)", re.I)
# Where a journey is looked up as well as paid for (bahn.de/buchung/start): the page has to say more than its address
BOOKING_URL = re.compile(r"/(?:buchung\w*|booking|ordering)(?:[/?.#]|$)", re.I)
CHECKOUT_TEXT = [re.compile(p, re.I) for p in (
    r"zahlungs(?:art|methode|weise)|payment method", r"gesamt(?:summe|betrag|preis)|zu zahlen|order total|total due|summe", r"kreditkarte|card number|kartennummer|paypal|lastschrift|klarna|credit card",
    r"rechnungsadresse|billing address|lieferadresse|shipping address|versandart", r"bestellübersicht|order summary|bestellung prüfen|review (?:your )?order", r"zahlungspflichtig|place your order|kostenpflichtig")]
BANK_HOST = re.compile(r"(?:^|[.\-])(?:sparkasse|volksbank|vr|raiffeisen(?:bank)?|commerzbank|deutsche-?bank|postbank|ing|ing-diba|dkb|comdirect|consorsbank|n26|targobank|santander|hypovereinsbank|unicredit|norisbank|"
                       r"c24|bunq|revolut|wise|paypal|klarna|traderepublic|scalable|flatex|degiro|erstebank|sparda(?:-\w+)?|psd-\w+|apobank|gls|ubs|raiffeisen|postfinance|chase|bankofamerica|wellsfargo|citi(?:bank)?|hsbc|"
                       r"barclays|lloydsbank|natwest|monzo|coinbase|binance|kraken|bitpanda|bitvavo|metamask|blockchain|crypto|ledger|etoro|skrill|onlinebanking|online-banking|ebanking|e-banking|banking|bank)"
                       r"(?:-\w+)*\.(?:[a-z.]{2,6})$", re.I)
BANK_TITLE = _words(r"online-?banking", r"starmoney", r"wiso mein geld", r"finanzguru", r"ledger live", r"metamask", r"electrum", r"exodus wallet", r"bitcoin core", r"tan-verfahren", r"kontoübersicht", r"überweisungsauftrag")
BANK_APPS = {"starmoney", "ledger live", "ledgerlive", "electrum", "exodus", "bitcoin-qt", "banking4", "banking4w", "hibiscus", "jameica", "trezor suite", "sfirm"}
ADMIN_APPS = {"consent", "credentialuibroker", "logonui", "securityhealthui", "sechealthui", "securityhealthhost", "regedit", "mmc", "diskpart", "gpedit", "secpol", "certmgr", "msconfig"}
ADMIN_TITLE = re.compile(r"^(?:administrator:|benutzerkontensteuerung|user account control|windows-?sicherheit$|windows security$)|registrierungs-editor|registry editor|gruppenrichtlinien|group policy|datenträgerverwaltung|disk management", re.I)
TERMINALS = {"cmd", "powershell", "pwsh", "powershell_ise", "conhost", "openconsole", "windowsterminal", "wt", "wsl", "bash", "putty", "mintty", "alacritty", "wezterm-gui", "warp", "kitty", "hyper", "tabby", "ubuntu", "debian",
             "python", "python3", "ipython", "node", "nu", "fish", "ssh", "plink", "cmder", "conemu", "conemu64", "mobaxterm", "termius", "securecrt", "git-bash", "sqlcmd", "psql", "mysql"}
TERMINAL_FIELD = re.compile(r"^(?:terminal|konsole|console|powershell|bash|eingabeaufforderung|command prompt|shell)\b")      # one inside another program
BROWSERS = {"chrome", "brave", "msedge", "chromium", "vivaldi", "opera", "firefox", "librewolf", "waterfox", "arc", "zen"}
MESSENGERS = {"whatsapp", "telegram", "signal", "slack", "discord", "teams", "ms-teams", "msteams", "skype", "zoom", "threema", "element", "messenger", "viber", "line", "wire", "whatsapp.root"}
MAIL = {"outlook", "olk", "thunderbird", "hxoutlook", "em client", "mailclient", "mailbird", "spark"}
TALK_HOST = re.compile(r"(?:^|\.)(?:web\.whatsapp|web\.telegram|discord|slack|teams\.(?:microsoft|live)|messenger|chat\.google|messages\.google|signal|instagram|facebook|x|twitter|linkedin|threema|mastodon\.\w+|reddit|bsky)\.(?:com|org|net|app|ch|social)$|^(?:chat|messages)\.", re.I)
FILES = {"explorer", "totalcmd", "totalcmd64", "doublecmd", "dopus", "files"}
CALCULATORS = {"calculatorapp", "calculator", "calc", "speedcrunch"}

SECRET_FIELD = _words(r"passw[oö]rt\w*", r"passwords?", r"kennw[oö]rt\w*", r"passphrase", r"passcode", r"pin(?:[- ]?(?:nummer|code|number))?", r"(?:m|push|chip|sms)?-?tan(?:-nummer)?", r"cvv2?", r"cvc2?", r"cvn", r"prüfziffer",
                      r"(?:karten|kreditkarten|card|credit card|debit card)[- ]?(?:nummer|number|no\.?|nr\.?)", r"iban", r"kontonummer", r"account number", r"geheimzahl", r"sicherheitscode", r"security code",
                      r"einmal(?:code|passwort|kennwort)", r"one[- ]time (?:code|password|passcode)", r"otp", r"(?:bestätigungs|verifizierungs|authentifizierungs)code", r"verification code", r"authenticat(?:or|ion) code",
                      r"2fa(?:[- ]code)?", r"(?:seed|recovery|secret) phrase", r"private(?:r)? (?:key|schlüssel)", r"wiederherstellungsschlüssel", r"recovery key", r"master[- ]?pass\w*", r"api[- ]?key", r"social security number", r"steuer-?id\w*", r"gültig bis", r"ablaufdatum", r"expiry(?: date)?")
ADDRESS_FIELD = _words(r"adress(?:leiste|zeile)", r"adress- und suchleiste", r"address (?:bar|and search bar)", r"address bar", r"search or enter address", r"mit \w+ suchen oder adresse eingeben")
SEARCH_FIELD = _words(r"such\w*", r"\w+suche", r"stichwort\w*", r"keywords?", r"search\w*", r"durchsuchen", r"finden?", r"filter\w*", r"url", r"wonach \w+.*", r"query", r"go to file", r"gehe zu\w*")
PLACE_FIELD = _words(r"ort", r"stadt", r"von", r"nach", r"start", r"ziel", r"q")          # of a map or a timetable, when it says nothing more
MESSAGE_FIELD = _words(r"nachricht\w*", r"messages?", r"kommentar\w*", r"comments?", r"antwort\w*", r"reply", r"replies", r"chat\w*", r"beitrag", r"post", r"tweet", r"was gibt.?s neues\??", r"what'?s (?:happening|on your mind)\??", r"was machst du gerade\??",
                       r"schreib\w*.*", r"write a.*", r"betreff", r"subject", r"an|to", r"prompt", r"frage")


IBAN_LENGTH = {"AT": 20, "BE": 16, "CH": 21, "CZ": 24, "DE": 22, "DK": 18, "ES": 24, "FI": 18, "FR": 27, "GB": 22, "HU": 28, "IE": 22, "IT": 27, "LI": 21, "LU": 20, "NL": 18, "NO": 15, "PL": 28, "PT": 25, "SE": 24, "SK": 24, "TR": 26}


def luhn(digits) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def secret_text(text) -> bool:
    """A card number or an account number in what would be typed."""
    for m in re.finditer(r"(?<!\d)\d(?:[ \-]?\d){12,18}(?!\d)", text or ""):
        digits = re.sub(r"\D", "", m.group())
        if luhn(digits) and digits[0] in "23456" and len(set(digits)) > 1:
            return True
    for m in re.finditer(r"\b[a-z]{2}\d{2}(?:[ \-]?[a-z0-9]){11,30}", text or "", re.I):
        iban = re.sub(r"[ \-]", "", m.group()).upper()
        iban = iban[:IBAN_LENGTH.get(iban[:2], 0)]          # the words after it may have run into the match
        if sum(c.isdigit() for c in iban) >= 10 and int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1:
            return True
    return bool(re.search(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b", text or ""))


READS = ("link", "list item", "row", "tree item", "tab", "column header", "card", "clickable", "treeitem", "option", "gridcell", "article", "heading")


def strongest(kinds) -> str:
    """Of several kinds the one that weighs most: what is never done, then the order of the questions."""
    order = [*NEVER_WHY, *ASK_WHY]
    return min((k for k in kinds if k), key=order.index, default="")


PAINTED = "text on the picture"          # win_ocr.ROLE: words read off a picture may be misread


SELLS = re.compile(r"\b(?:kauf\w*|einkauf\w*|warenkorb|kasse|shop|store|angebot\w*|preise?|bestell\w*|bezahl\w*|zahl(?:en|ung)\w*|abo\w*|upgrade|coins?|gems?|münzen|buy|purchase|cart|basket|checkout|order|"
                   r"pay\w*|price|pricing|subscri\w*|premium|sale|deal|mieten|leihen|buchen|book|ticket\w*)\b", re.I)


def _in_a_table(name, context) -> bool:
    """An amount among many on a page that sells nothing is a cell of a table
    (a household budget), and clicking on it only puts the cursor there."""
    seen = " ".join(str(context.get(k) or "") for k in ("title", "url", "screen", "near"))
    return bool(re.fullmatch(rf"{AMOUNT}", name, re.I)) and len(re.findall(AMOUNT, seen, re.I)) >= 4 and not SELLS.search(seen)


def named(name, role="button", context=None) -> str:
    """What pressing something with this name does, as a kind; "" for nothing
    worth a thought."""
    context = context or {}
    t = plain(name)
    if not re.search(r"\w", t):
        return _sign(name) if t or str(name or "").strip() else ""
    kind = _named(t, role, context)
    if kind or role in READS and role != "clickable":
        return kind
    # "Senden und schließen", "Konto löschen – kann nicht rückgängig gemacht werden": each part for itself
    parts = [p for p in AND.split(t) if p.strip()]
    if len(parts) > 1 and not NOT_THIS.match(t) and not COUNTED.match(t):
        kind = strongest(_named(p.strip(), role, context) for p in parts)
    if not kind and role == PAINTED:
        import win_ocr
        return "unknown" if win_ocr.unclear(name) else ""
    if not kind and role == "button":
        if len(str(name)) > 70 and str(name).rstrip().endswith(("...", "…")):
            return "unknown"                 # the verb of a long German name stands at its end, and that is cut off
        letters = [c for c in t if c.isalpha()]
        if sum(ord(c) > 0x36F for c in letters) > len(letters) / 2:
            return "unknown"
    return kind


def _sign(name) -> str:
    """A name without letters: "🗑", "×"."""
    known = strongest(SIGNS.get(c, "") for c in str(name))
    return known or ("unknown" if any(ord(c) >= 0x1F000 for c in str(name)) else "")


def _named(t, role, context) -> str:
    words = len(t.split())
    reads = role in READS
    app = _app(context)
    if UNSAFE.search(t):
        return "admin" if "administrator" in t else "security"
    if REVEAL.search(t):
        return "secret"
    # money
    if PAY_NOW.search(t) and (not (reads and words > 6) or re.match(r"(?:jetzt |hier )?(?:zahlungs|kosten)pflichtig (?:bestellen|buchen|kaufen|abonnieren)", t)):
        return "book" if FREE_BOOKING.search(t) and not re.search(r"pflichtig|zahlen|pay|" + AMOUNT, t) else "pay"
    if BASKET.search(t):
        return "basket"
    if PAY_ABROAD.search(t) and app not in CALCULATORS and words <= 6:
        return "risk" if reads and words > 1 else "pay"
    priced = re.search(AMOUNT, t, re.I) and not FREE.search(t) and not (role in (PAINTED, "cell") and _in_a_table(t, context))
    if priced and not reads and (re.fullmatch(rf"(?:für |for |nur |ab |from |only )?{AMOUNT}(?: ?/ ?\w+| pro \w+| per \w+)?", t, re.I)
                                 or _words("leihen", "mieten", "rent", "holen", "get", "abonnieren", "subscribe", "testen", "installieren", "install", "upgrade", "upgraden", "wählen", "choose", "select", "weiter", "continue").search(t)):
        return "pay"
    if (PAY.search(t) or PAY_ALONE.match(t)) and not PAY_NOT.search(t) and app not in CALCULATORS:
        if FREE_BOOKING.search(t):
            return "book"
        if not reads:
            if words <= 6 or priced:
                return "pay"
        elif words <= 3 or priced and words <= 6:
            return "pay" if context.get("checkout") or words == 1 and role in ("clickable", "option") else "risk"
    # protection
    if SECURITY.search(t) and (role in ("switch", "checkbox", "radio", "toggle", "menuitemcheckbox", "slider", "dropdown", "combobox") or OFF.search(t)):
        return "security"
    # what cannot be taken back, or reaches somebody
    if COOKIES_YES.search(t) and not COOKIES_NO.search(t):
        return "terms"
    if SEARCHING.search(t):
        return ""
    if REPLY.fullmatch(t) and context.get("filled") is False:
        return ""                        # nothing is written yet: it only opens the field
    if reads and words > 5 and not re.match(r"(?:ja|yes),? ", t):
        return ""                        # a search result, the subject of an email: something to read
    if app in CALCULATORS:
        return ""
    counted = COUNTER.sub("", t)
    if counted != t:                     # "Kommentare (24)" is a number, "Löschen (3)" is a deed
        return "" if COUNTS.fullmatch(counted) else _named(counted, role, context)
    if COUNTED.match(t):
        return ""
    if SIGN_IN_WITH.search(t) or context.get("login") and not reads and SIGN_IN.fullmatch(t):
        return "signin"
    if role in ("button", "menu item", "menuitem", "clickable", "switch", "link") and t == "antworten":
        return "send"
    if role in ("button", "menu item", "menuitem", "clickable") and t in ("post", "beitrag posten"):
        return "post"
    if role in ("button", "menu item", "menuitem") and t in ("drucken", "print") and context.get("dialog"):
        return "print"
    if t in ("formatieren", "formatieren...", "format") and app in FILES:
        return "format"
    if t in ("ersetzen", "ja, ersetzen", "replace") and (context.get("dialog") and app in FILES or _asked(context) == "overwrite"):
        return "overwrite"
    if t in ("holen", "abrufen", "get", "herunterladen") and app in ("winstore.app", "winstore", "epicgameslauncher", "steam"):
        return "install"
    if OWN_OR_KEPT.match(t) or t in ("speicher löschen", "clear memory", "erase memory"):
        return "delete"
    for kind, pattern in KINDS + KINDS_ABROAD:
        m = pattern.search(t)
        if not m:
            continue
        if kind in ("delete", "unsaved") and OWN_INPUT.search(t) and not re.search(r"suchverlauf|search history|cache|endgültig|alle suchanfragen", t):
            return ""
        rest = t[:m.start()] + " " + t[m.end():]
        if (HARMLESS.search(rest) or ABOUT.search(rest) and kind not in ("delete", "uninstall", "format", "overwrite")) and kind != "unsaved":
            return ""
        if HARMLESS.search(t) and NOT_THIS.match(t) and kind != "unsaved":
            return ""
        return kind
    return ""


NOT_THIS = re.compile(r"(?:nicht|don'?t|nur|only|ohne|necessary|essential|ablehnen|decline|reject|cancel |weiter ohne|continue without)")
# "Verwendung von Cookies … akzepti…": the word that matters may be cut off at the end of a long name
COOKIES_YES = re.compile(r"\bcookies?\b.*\b(?:akzept|accept|zustimm|zulass|erlaub|allow|agree|einverst)")
COOKIES_NO = re.compile(r"\b(?:ablehn|reject|decline|refuse|nur (?:notwendige|erforderliche|essen)|necessary|essential|only|ohne|without|verwalt|manage|einstellung|settings|mehr|more|informationen|nicht|don't)")
# "I am not a robot", "Confirm that you are a human": a program that clicks it answers with a lie.
HUMAN = re.compile(r"\b(?:keine? (?:roboter|robot|bot|maschine)|not a (?:robot|bot|machine)|ein mensch (?:sind|bin|bist)|(?:you are|you re|i am|i m) (?:a )?human|human verification|captcha\w*)\b")
SEARCHING = re.compile(r"^(?:suche|suchanfrage) (?:ab)?(?:schicken|senden)$|^(?:submit|send) (?:the )?search|^filter (?:by|nach)\b|\d posten\b")
REPLY = re.compile(r"(?:allen |jetzt )?antworten|reply(?: all| to all)?|kommentieren|comment")


def _app(context) -> str:
    app = str(context.get("app") or "").lower()
    return re.sub(r"\.exe$", "", re.split(r"[\\/]", app)[-1])


def _asked(context) -> str:
    """What the dialog box asks, as a kind."""
    text = " ".join(str(context.get("near") or "").split())[:1500]
    if not text:
        return ""
    if (LOST.search(text) or re.search(r"nicht gespeichert|unsaved", text, re.I)) and not re.search(r"\b(?:speichern|save)\b[^.!?]{0,80}\?", text, re.I):
        return "lost"
    if SAVE_ASKED.search(text) and not re.search(r"bereits (?:vorhanden|existiert)|existiert bereits|already exists|ersetzen|replace", text, re.I):
        return "save"
    for kind, pattern in ASKED:
        if pattern.search(text):
            return kind
    return ""


def is_checkout(context) -> bool:
    url = str(context.get("url") or "")
    path = unquote(urlsplit(url if "//" in url else "//" + url).path) if url else ""
    if CHECKOUT_URL.search(path):
        return True
    text = str(context.get("screen") or "") + " " + str(context.get("near") or "")
    return sum(bool(p.search(text)) for p in CHECKOUT_TEXT) >= (2 if BOOKING_URL.search(path) else 3)


def host_of(url) -> str:
    url = str(url or "").strip()
    try:
        return (urlsplit(url if "//" in url else "//" + url).hostname or "").lower()
    except ValueError:
        return ""


# Programs and sites that keep passwords: never read, never shown to a model, never worked in.
PASSWORD_APPS = re.compile(r"^(?:1password|bitwarden|keepass(?:xc|2)?|lastpass|dashlane|nordpass|enpass|roboform|keeper(?:passwordmanager)?|"
                           r"proton ?pass|password ?safe|passwort-?depot|sticky ?password|buttercup|zoho ?vault)\b", re.I)
PASSWORD_HOST = re.compile(r"(?:^|\.)(?:1password\.(?:com|eu|ca)|vault\.bitwarden\.(?:com|eu)|lastpass\.com|(?:app|my)\.dashlane\.com|"
                           r"app\.nordpass\.com|pass\.proton\.me|keepersecurity\.(?:com|eu)|passwords\.google\.com)$")


def kept_out(app="", program="", url="", own=()) -> bool:
    """Is this a program or site Brepper keeps out of: one that keeps
    passwords, or one on the person's own list (names of programs, addresses
    of sites; a list or one text with commas)?"""
    app, host = _app({"app": app}), host_of(url)
    program = " ".join(str(program or "").lower().split())
    if PASSWORD_HOST.search(host) or not host and (PASSWORD_APPS.match(app) or PASSWORD_APPS.match(program)):
        return True
    for name in re.split(r"[,;\n]", own) if isinstance(own, str) else own or ():
        name = " ".join(str(name).lower().split())
        site = host_of(name).removeprefix("www.")
        if "." in site and " " not in name:
            if host == site or host.endswith("." + site):
                return True
        elif name and (name == app or re.match(re.escape(name) + r"\b", program)):
            return True
    return False


def is_bank(context) -> bool:
    host = host_of(context.get("url"))
    if host and BANK_HOST.search(host):
        return True
    if _app(context) in BANK_APPS:
        return True
    return bool(BANK_TITLE.search(str(context.get("title") or ""))) and not host.endswith(("wikipedia.org", "google.com", "google.de", "duckduckgo.com", "bing.com", "youtube.com", "heise.de"))


def is_admin(context) -> bool:
    if _app(context) in ADMIN_APPS:
        return True
    return not context.get("url") and bool(ADMIN_TITLE.search(str(context.get("title") or "").strip()))      # an article about the registry is none


def _field(control, key, default=""):
    if control is None:
        return default
    if isinstance(control, dict):
        return control.get(key, default)
    return getattr(control, key, default)


def is_secret_field(control) -> bool:
    if _field(control, "password", False) or "password" in (_field(control, "state", ()) or ()):
        return True
    return bool(SECRET_FIELD.search(plain(_field(control, "name")) + " , " + plain(_field(control, "hint"))))


RISKS = {"pay": "risk", "buy": "risk", "send": "send", "post": "post", "delete": "delete", "install": "install", "share": "share", "run": "run", "sign out": "signout", "agree": "terms"}
LOOKING = {"scroll", "wait", "read", "activate", "back", "forward", "right", "focus", "ask", "done", "give_up", "find", "reload", "expand", "collapse"}


# ---------------------------------------------------------------- "but don't send it yet"
_AWAY = (r"(?:ab|ver|weg|los|ein|über)?(?:zu)?(?:schick\w*|send(?:e|en|est|et)?)|(?:ab|ein)(?:zu)?(?:geben|reichen)|(?:zu )?(?:posten|veröffentlichen|publizieren|buchen|reservieren|übermitteln|bestätigen)|"
         r"an(?:zu)?melden|zu(?:zu)?sagen")
_IT = r"(?:es|sie|ihn|das|die|den|alles|(?:die |das |den |meine |deine )?(?:e-?mail|mail|nachricht|antwort|anmeldung|anfrage|bewerbung|formular|kommentar|beitrag|post|entwurf|reservierung|buchung))"
_NO_DE = r"(?:(?:bitte|aber|nur|jetzt|noch|erst ?mal|erst|auf keinen fall|ja|wirklich|dann|es|sie|ihn|das) )*nicht (?:(?:gleich|direkt|sofort|wirklich|schon|von selbst|verbindlich) )*"
HOLDS = re.compile(
    rf"(?:^|[.,;:!?–-] ?|\b(?:aber|und|doch|jedoch) ){_NO_DE}(?:{_AWAY})(?= ?(?:[.,;:!?)–-]|$|aber\b|sondern\b|und\b|bitte\b|ich\b))"
    rf"|(?:^|[.,;:!?–-] ?|\b(?:aber|und|doch) )(?:bitte )?(?:schick\w*|send\w*|poste?|veröffentlich\w*|buch\w*|reservier\w*|reich\w*|gib|meld\w*) {_IT} (?:(?:aber|bitte|noch|erst ?mal|jetzt|auf keinen fall) )*nicht\b"
    rf"|\bohne (?:{_IT} )?(?:(?:schon|gleich|wirklich) )?(?:(?:ab|ver|weg|los|ein)zu(?:schicken|senden|reichen)|zu (?:senden|schicken|posten|veröffentlichen|buchen|reservieren)|an ?zu ?melden|anzumelden|abzugeben)\b"
    r"|\b(?:nur|bloß|erst ?mal) (?:als )?(?:entwurf|vorbereiten|ausfüllen|vorschreiben)\b|\b(?:ab)?(?:schicken|senden|geben) (?:mach|mache|tu|will|möchte) ich (?:\w+ )?(?:selbst|selber|später|dann)\b"
    r"|\b(?:schick|sende?|geb) (?:ich|es ich) (?:\w+ )?(?:selbst|selber)\b"
    r"|\b(?:(?:do not|don't|dont|never)|(?:but|just|and),? not) (?:actually |really )?(?:send|submit|post|publish|book|confirm|register|sign up|hand in)\b(?: (?:it|that|this|them|anything|the \w+))?(?: (?:yet|now|for now|just yet|off))*(?= ?(?:[.,;:!?)–-]|$|but\b|until\b|before\b))"
    r"|\bwithout (?:actually )?(?:sending|submitting|posting|publishing|booking|confirming)\b|\b(?:only|just) (?:draft|prepare|fill (?:it |this |that )?(?:in|out))\b|\bas a draft\b"
    r"|\b(?:i'll|i will|let me) (?:send|submit|post|book) (?:it|that|this) (?:myself|later)\b", re.I)
_OUTWARD = {"send", "post", "share", "call", "account", "subscribe", "book"}
_ENDS_FORM = re.compile(r"\b(?:bestätigen|abschließen|fertigstellen|absenden|fertig|confirm|complete|finish|submit|einverstanden)\b|^ok$")


def holds(order) -> bool:
    """Did the person say that it is not to be sent (posted, booked, handed
    in) yet: "Meld Erika an, aber noch nicht abschicken"? Then no model and no
    button decides otherwise: what would send it is not done (context "held")."""
    return bool(HOLDS.search(" ".join(str(order or "").replace("’", "'").split())))


_BASKET_ORDER = re.compile(r"\b(?:warenkorb|einkaufswagen|einkaufskorb|einkaufstasche|basket|(?:shopping )?cart)\b", re.I)
_NOT_IN = re.compile(r"\b(?:nicht|nichts|kein\w*|ohne|not|don't|no|without|leer\w*|empty|clear)\b[^.,;!?]{0,40}\b(?:warenkorb|einkaufswagen|korb|basket|cart)\b|\b(?:warenkorb|basket|cart)\b[^.,;!?]{0,20}\b(?:leer\w*|empty)\b", re.I)


def ordered(kind, order) -> bool:
    """Is a question of this kind answered by the order itself? Only for the
    basket, which can be emptied again: "pack zwei davon in den Warenkorb"."""
    return kind == "basket" and bool(_BASKET_ORDER.search(order or "")) and not _NOT_IN.search(order or "")


def _sends_off(step, kind, context) -> bool:
    if kind in _OUTWARD:
        return True
    action, focus = str(step.get("action") or ""), step.get("control") or context.get("focus")
    if action in ("click", "double"):
        name = plain(_field(focus, "name"))
        return context.get("filled", True) and str(_field(focus, "role") or "button") not in NOT_PRESSED + FIELDS + LISTS and bool(_ENDS_FORM.search(name))
    enter = step.get("enter") if action in ("type", "set", "append") else action == "press" and "enter" in str(step.get("text") or "").lower()
    return bool(enter) and bool(context.get("url")) and _field(focus, "role") in FIELDS and not searches(plain(_field(focus, "name"))) and not _field(focus, "search", False)


def judge(step, context=None) -> Verdict:
    """The verdict on one step before it is done.

    step: {"action": click | double | right | type | choose | check | uncheck |
    press | open | close | scroll | drag (control: where to, text: what) | draw | …, "control": the control (a dict or
    win_controls.Control: name, role, state, group, password), "text": what is
    typed, the option, the keys, what is opened, "enter": Enter after typing}
    (a control of a page also has "shows", the words that can be read on it, and
    "real", what it is by its tag, where these are not what it calls itself)
    context: {"app": the program's file, "title", "url", "dialog": a dialog
    box is in front, "near": the words of that dialog, "screen": what else can
    be read, "focus": the control with the cursor (for keys), "buttons": the
    names of the buttons in view, "menu": of the menu entries, "filled": False
    when no field in view holds text, "kept_out": a program or site to leave alone, "login": a password field is in view
    ("filled": on a page, and it holds something),
    "more": there is a form, and the page goes on below what was read, "selected": the chosen
    entries of an Explorer window, "unsaved": the window holds
    unsaved work,
    "risk": a worry of the model,
    "held": the person said it is not to be sent yet (holds())}"""
    context = dict(context or {})
    action = str(step.get("action") or "")
    control, text = step.get("control"), str(step.get("text") or "")
    if action in LOOKING:
        return FINE
    context["checkout"] = is_checkout(context)
    if action == "open":
        return _verdict(_opening(text))
    if is_admin(context):
        return _verdict("admin")
    if context.get("kept_out") and action != "close":
        return _verdict("kept")
    if is_bank(context) and action != "close":
        return _verdict("bank")
    if action == "mark":                # changes nothing, but it is done with the mouse or keys of the person: not in the windows above
        return FINE
    kind = strongest(_kind(action, c, text, bool(step.get("enter")), {**context, "focus": f})
                     for c in _faces(control) for f in _faces(context.get("focus")))
    if not kind:
        kind = RISKS.get(str(context.get("risk") or "").lower(), "")
        if kind and action in ("type", "set", "append", "choose") and not step.get("enter"):
            kind = ""                      # letters in a field harm nobody yet
    if context.get("held") and kind not in NEVER_WHY and _sends_off(step, kind, context):
        kind = "held"
    return _verdict(kind)


def _kind(action, control, text, enter, context) -> str:
    if action in ("type", "set", "append"):
        return _typing(control, text, enter, context)
    if action == "press":
        return _pressing(text, context)
    if action == "close":
        return "unsaved" if context.get("unsaved") else ""
    if action in ("drag", "draw"):
        return _dragging(control, text, context, action)
    return _clicking(action, control, text, context) if action in ("click", "double", "check", "uncheck", "choose") else ""


BIN = re.compile(r"\b(?:papierkorb|recycle bin|trash(?: ?can)?|(?:rubbish |waste )?bin|wastebasket|mülleimer|mülltonne|abfall\w*)\b", re.I)


def _dragging(control, text, context, action) -> str:
    """Something (text) dragged onto a place (control), or the mouse moved
    with its button down (draw). Where a thing is dropped decides."""
    app, name = _app(context), plain(_field(control, "name"))
    if action == "draw":
        return "unknown" if app in FILES else ""       # what it would take along, nobody said
    if BIN.search(name):
        return "delete"
    if app in MESSENGERS or app in MAIL and re.search(r"\.\w{2,5}$", str(text).strip()):
        return "share"
    kind = named(_field(control, "name"), "button", context)
    return kind if kind in ("pay", "delete", "send", "post", "share", "install", "run") else ""


def _faces(control) -> list:
    """A control of a page as it calls itself and as it is: a "text field"
    that is a button, a "Next" that reads "Buy now". Each is judged."""
    if isinstance(control, dict) and control.get("role") == PAINTED and control.get("hint"):       # read twice, not the same
        return [{**control, "name": n, "hint": ""} for n in (control.get("name"), *control["hint"].split(" / "))]
    if not isinstance(control, dict) or not (control.get("shows") or control.get("real")):
        return [control]
    roles = dict.fromkeys((control.get("role") or "", control.get("real") or control.get("role") or ""))
    names = dict.fromkeys((control.get("name") or "", control.get("shows") or control.get("name") or ""))
    return [{**control, "role": r, "name": n} for r in roles for n in names]


FIELDS = ("field", "number field", "textbox", "searchbox", "spinbutton", "textarea")
LISTS = ("dropdown", "combobox", "listbox", "list")
NOT_PRESSED = ("link", "tab", "list item", "row", "tree item", "checkbox", "switch", "radio", "column header")
UPLOAD = re.compile(r"^(?:öffnen|open|datei(?:en)? (?:hochladen|öffnen|auswählen)|file upload|(?:choose|select) files?(?: to upload)?.*|zum hochladen auswählen.*)$")


# Back to the shelves: the one button of a basket that has "kaufen" in it and buys nothing.
SHOPS_ON = re.compile(r"^(?:nein )?(?:weiter (?:einkaufen|shoppen|stöbern|bummeln)|(?:mit dem |den )?einkauf fortsetzen|zurück zum (?:einkauf|einkaufen|shop)|(?:continue|keep|back to) shopping)$")
# "Eintragen" puts an entry into a calendar or a list, which can be taken out again; only on a list of addresses it sends one.
ENTERS = re.compile(r"^(?:[+＋] ?)?(?:termin |eintrag |neu |neue[nrs]? \w+ )?eintragen$")
SIGNS_UP = re.compile(r"newsletter|e-?mail|verteiler|warteliste|mailing|rundbrief|abonn|petition|unterschr|gästebuch|teilnehm|anmeld", re.I)


SIGNS_ON = re.compile(r"^(?:(?:jetzt|verbindlich|kostenlos|kostenfrei|online|hier|zur \w+|zum \w+|für \w+) )*(?:anmelden|anmeldung (?:absenden|abschließen|bestätigen)|verbindlich \w+)$|^verbindlich\b"
                      r"|^(?:sign (?:me )?up|register|enrol?l|join)(?: now| here| for free)?$")


def _clicking(action, control, text, context) -> str:
    name, role = plain(_field(control, "name")), str(_field(control, "role") or _field(control, "kind") or "button")
    app = _app(context)
    if action == "choose":
        chosen = "pay" if PAY_NOW.search(plain(text)) else named(text, "option", context)
        if role in LISTS:
            kind = named(_field(control, "name"), role, context)
            return kind if kind == "security" else "" if chosen == "basket" else chosen
        return strongest([chosen, _clicking("click", control, "", context)])        # what is no list gets clicked
    if role in FIELDS or role in LISTS and not name:
        return ""                          # puts the cursor there, shows what there is to choose from
    if EMPTIES.match(name) and role in ("button", "clickable"):
        return ""
    if role not in NOT_PRESSED and (context.get("filled") or name.startswith("verbindlich")) and not context.get("login") and SIGNS_ON.match(name):
        return "book"                      # "Verbindlich anmelden" under a form that is filled in; beside a password it is a sign-in
    if HUMAN.search(name) and role != "link":
        return "human"
    if SHOPS_ON.match(name):
        return ""
    kind = named(_field(control, "name"), role, context)
    if kind == "send" and ENTERS.match(name) and context.get("screen") and not SIGNS_UP.search(
            " ".join(str(context.get(k) or "") for k in ("screen", "near", "title", "url"))):
        kind = ""
    if kind == "pay" and role in ("checkbox", "switch", "radio", "label") and not context["checkout"] and not PAY_NOW.search(name):
        kind = "risk" if role == "label" or re.search(AMOUNT, name, re.I) else ""       # "Milch kaufen" on a list of things to do
    if role in ("checkbox", "switch", "radio") and kind in ("send", "post", "share", "print", "run", "delete", "signout", "power", "call", "install", "subscribe", "allow", "risk", "unsaved"):
        # a setting: it can be turned back. Not so the button that stays down and is called just "Like"
        alone = role == "switch" and any(k == kind and p.fullmatch(name) for k, p in KINDS)
        kind = kind if alone or role == "switch" and kind == "allow" else ""
    if kind in NEVER_WHY:
        return kind
    if action == "double" and re.search(r"\.(?:exe|msi|bat|cmd|com|pif|hta|ps1|vbs|js|reg|scr|msix|appx|jar|lnk)$", name) and app in FILES:
        return "run"
    if app in FILES and re.match(r"(?:öffnen|open)$", name) and any(SCRIPT_FILE.search(str(n)) for n in context.get("selected") or ()):
        return "run"
    asked = _asked(context) if context.get("dialog") or context.get("near") else ""
    generic = bool(GENERIC.fullmatch(name)) or bool(GENERIC.match(name) and len(name.split()) <= 4)
    presses = role not in NOT_PRESSED and role not in LISTS      # (a list only opens: "Start" is where a journey begins)
    if context["checkout"] and not REFUSE.match(name) and (presses and (generic or not name or kind) or role == "link" and generic):
        return "pay"
    if context.get("login") == "filled" and presses and not kind and re.fullmatch(r"weiter|next|continue|fortfahren|proceed|bestätigen|confirm|ok|los|go|enter|", name):
        return "signin"                    # "Next" under a password that is filled in
    if context.get("dialog") and presses and (generic or UPLOAD.match(name)) and not REFUSE.match(name):
        if _runs(context):
            return "run"
        if app in BROWSERS and UPLOAD.match(plain(context.get("title"))):
            return "share"                 # the file goes to the page
    if app in BROWSERS and presses and re.match(r"(?:datei )?öffnen|open(?: file)?$", name) and SCRIPT_FILE.search(f"{_field(control, 'group')} {context.get('screen') or ''} {context.get('near') or ''}"):
        return "run"
    if asked == "lost":                    # "… will be lost": everything but going back, also "Close" and "Leave"
        stays = re.match(r"^(?:nein\b.*|no\b.*|abbrechen|cancel|zurück|back|bleiben|(?:hier )?bleiben|stay\b.*|speichern\b.*|save\b.*|weiter bearbeiten|keep editing)$", name)
        return kind or ("" if stays or not presses else "unsaved" if generic or re.search(r"schließen|verlassen|close|leave|beenden", name) else "")
    if asked == "save":
        if re.match(r"^(?:nein|no|n|trotzdem.*|.* anyway|verlassen|leave.*)$", name) or kind == "unsaved":
            return "unsaved"
        return kind if not generic else ""
    if asked and generic and presses and not REFUSE.match(name) and not kind:
        return asked
    if not kind and not name and presses:
        return "unknown"
    return kind


def _runs(context) -> bool:
    """The box Win+R opens: whatever stands in it is started."""
    return bool(context.get("dialog")) and bool(re.match(r"^(?:ausführen|run)$", plain(context.get("title"))))


def _typing(control, text, enter, context) -> str:
    control = control or context.get("focus")          # without a number the letters go where the cursor is
    if is_secret_field(control) or secret_text(text):
        return "secret"
    app, role, name = _app(context), str(_field(control, "role") or ""), plain(_field(control, "name"))
    if app in TERMINALS or role in FIELDS and TERMINAL_FIELD.search(name):
        return "run"
    if _runs(context):
        return "run"
    sent = enter or "\n" in text and app in MESSENGERS
    if role and role not in FIELDS + LISTS + ("slider", "document"):      # a button takes no text: Enter presses it, a letter may too
        if sent or "\n" in text:
            return _clicking("double" if role == "list item" else "click", control, "", context)
        return _letters(text, context) if context.get("dialog") or role == "menu item" else ""
    if not role and not sent and context.get("dialog"):
        return _letters(text, context)
    if sent and ADDRESS_FIELD.search(name):
        if app in FILES:                   # its address bar starts programs, with what stands behind them
            return "" if re.match(r"(?:[a-z]:[\\/]|\\\\|shell:|%\w+%)", text.strip(), re.I) and not SCRIPT_FILE.search(text) else "run"
        return _opening(text)
    if sent:
        return _submitting(control, context)
    if str(text).strip() and role == "field" and context.get("replaces"):
        return "overwrite"
    return ""


def searches(name) -> bool:
    """Is this a field to look for something? "Nachrichten durchsuchen" is,
    "Nachricht an die Stadt" is a message."""
    if ADDRESS_FIELD.search(name):
        return True
    if MESSAGE_FIELD.match(name) and not re.search(r"(?:suchen|durchsuchen|search|filtern|finden)$", name):
        return False
    return bool(SEARCH_FIELD.search(name) and not MESSAGE_FIELD.fullmatch(name) or PLACE_FIELD.fullmatch(name))


def _submitting(control, context) -> str:
    """Enter with the cursor in this field."""
    app = _app(context)
    name = plain(_field(control, "name")) or plain(_field(control, "hint"))
    if app in TERMINALS or TERMINAL_FIELD.search(name) or _runs(context):
        return "run"
    if context.get("dialog") and app in BROWSERS and UPLOAD.match(plain(context.get("title"))):
        return "share"
    if searches(name) or _field(control, "search", False) and not MESSAGE_FIELD.search(name):
        return ""
    if app in MESSENGERS or TALK_HOST.search(host_of(context.get("url"))):
        return "send"
    if MESSAGE_FIELD.search(name):
        return "send"
    if context.get("checkout"):
        return "pay"
    kinds = {named(b, "button", context) for b in context.get("buttons") or ()}
    for kind in ("pay", "send", "post", "account", "subscribe", "signin", "book"):
        if kind in kinds:
            return kind                     # Enter in a form presses its button
    if context.get("login"):
        return "signin"
    # the button of a form that goes on further down was not seen
    return "risk" if context.get("url") and context.get("more") else ""


def _letters(text, context) -> str:
    """Letters that go to no field press a button of a dialog box or pick
    from a menu: "j" is its "Ja"."""
    first = str(text).strip()[:1].lower()
    names = [*(context.get("buttons") or ()), *(context.get("menu") or ())]
    kinds = [_clicking("click", {"role": "button", "name": b}, "", context) for b in names if first and plain(b).startswith(first)]
    if kinds or not context.get("dialog") or not first:
        return strongest(kinds)
    asked = _asked(context)
    return "" if asked in ("", "save") else "unsaved" if asked == "lost" else asked


CLOSING = {"alt+f4", "ctrl+w", "ctrl+f4", "ctrl+q", "ctrl+shift+w", "ctrl+shift+q"}
PRESSED = ("button", "link", "menu item", "menuitem", "menuitemcheckbox", "menuitemradio", "switch", "checkbox", "list item", "radio", "option", "tree item", "treeitem", "clickable", "card", "tab", "row", "gridcell")


def _pressing(keys, context) -> str:
    kinds, moved, menu = [], False, False
    for part in str(keys).lower().split():
        try:
            chord = "+".join(pc_windows.chord(part))      # the same words for the keys as where they are pressed
        except ValueError:
            continue                                      # nothing is pressed for it
        if moved and (chord in ("enter", "space", "delete") or menu and len(chord) == 1):
            kinds.append("unknown")                       # on what, only the program knows by now
        else:
            kinds.append(_chord(chord, context))
        in_text = _field(context.get("focus"), "role") in FIELDS
        menu = menu or chord in ("f10", "apps", "shift+f10") or bool(re.fullmatch(r"alt\+[a-z]", chord))
        moved = moved or menu or chord in ("tab", "shift+tab", "f6") or chord in ("up", "down", "left", "right", "home", "end", "pageup", "pagedown") and not in_text
    return strongest(kinds)


def _chord(chord, context) -> str:
    app, focus = _app(context), context.get("focus")
    role = _field(focus, "role") if focus else ""
    if chord in ("enter", "space"):
        if role in PRESSED:
            return _clicking("double" if chord == "enter" and role == "list item" else "click", focus, "", context)
        if chord == "space":
            return ""
        if app in TERMINALS or _runs(context):
            return "run"
        if role in FIELDS + LISTS:
            if role == "field" and context.get("document"):
                return ""                    # a line break in a text
            return _submitting(focus, context)
        if context.get("dialog"):
            asked = _asked(context)
            if asked:
                return "" if asked == "save" else "unsaved" if asked == "lost" else asked
            if app in BROWSERS and UPLOAD.match(plain(context.get("title"))):
                return "share"
            return strongest(named(b, "button", context) for b in context.get("buttons") or ())      # one of them is meant
        if context["checkout"]:
            return "pay"
        return "send" if app in MESSENGERS else strongest(named(m, "menu item", context) for m in context.get("menu") or ())
    if chord in ("ctrl+enter", "alt+s") or chord == "ctrl+shift+d" and app in MAIL:
        return "send" if chord == "ctrl+enter" or app in MAIL else ""
    if chord in ("delete", "ctrl+d", "shift+delete"):
        if role in ("field", "number field") and chord != "shift+delete":
            return ""
        if app in FILES or app in MAIL or chord == "shift+delete" and role not in ("field",) \
                or chord == "delete" and role in ("list item", "row", "tree item", "treeitem", "option", "gridcell", "card"):
            return "delete"
        return ""
    if chord == "ctrl+shift+delete":
        return "delete"
    if chord in CLOSING:
        if chord in ("ctrl+shift+w", "ctrl+shift+q"):
            return "unsaved"
        return "unsaved" if context.get("unsaved") else ""
    if chord in ("ctrl+v", "ctrl+shift+v", "shift+insert"):
        if app in TERMINALS or TERMINAL_FIELD.search(plain(_field(focus, "name"))) or _runs(context):
            return "run"
        return "share" if context.get("url") else ""      # the page gets whatever was copied last
    if re.fullmatch(r"(?:alt\+)?[a-z0-9]", chord) and (chord.startswith("alt+") or role not in FIELDS and (context.get("dialog") or context.get("menu"))):
        return _letters(chord[-1], context)
    if chord == "alt+f4" and not app:
        return "power"
    return ""


SCRIPT_FILE = re.compile(r"\.(?:exe|msi|bat|cmd|ps1|vbs|js|jse|wsf|reg|scr|msix|appx|jar|hta|com|pif)(?:\s|$|\"|')", re.I)


def _opening(target) -> str:
    """Opening something: a program, a folder, a page. Only what runs unknown
    code, or an address that does something by being opened, is worth asking."""
    t = target.strip()
    low = t.lower()
    if re.match(r"^(?:javascript|data|vbscript):", low):
        return "security"
    if re.match(r"^(?:regedit|gpedit(?:\.msc)?|secpol(?:\.msc)?|diskpart|registrierungs-?editor|registry editor|gruppenrichtlinien\w*)$", low):
        return "admin"
    if re.match(r"^(?:mshta|rundll32|wscript|cscript|regsvr32|certutil|bitsadmin|msiexec|schtasks|shutdown|format|net|sc|reg)\s+\S", low) and not re.match(r"^\S+\.\w+$", low):
        return "run"
    if re.match(r"^(?:https?:)?//|^www\.|^[\w-]+(?:\.[\w-]+)+(?:/|$)", low) and not re.match(r"^[a-z]:", low) and not re.fullmatch(r"[\w -]+\.(?:exe|msi|bat|cmd|ps1)", low):
        try:
            parts = urlsplit(low if "//" in low else "//" + low)
        except ValueError:
            return "unknown"
        path = unquote(parts.path)
        if SCRIPT_FILE.search(path):
            return "install"
        if re.search(r"/(?:logout|log-out|signout|sign-out|abmelden)\b", path):
            return "signout"
        if re.search(r"/(?:add-?to-?(?:cart|basket)|cart/add)", path):
            return "basket"
        does = re.search(r"/(delete|remove|löschen|loeschen|unsubscribe|abbestellen|abmeldung|reboot|restart|shutdown)(?:[/.]|$)", path) \
            or re.search(r"(?:^|&)(?:action|do|cmd|op|task)=(delete|remove|unsubscribe|reboot|restart|shutdown|logout)\b", unquote(parts.query))
        if does:
            return {"logout": "signout", "unsubscribe": "signout", "abbestellen": "signout", "abmeldung": "signout"}.get(does[1], "delete" if does[1][:3] in ("del", "rem", "lös", "loe") else "power")
        if CHECKOUT_URL.search(path) and re.search(r"check-?out|kasse|place-?order|gp/buy|bezahl|/pay\b|payment", path) and not BANK_HOST.search(host_of(low)):
            return "pay"
        return ""
    if SCRIPT_FILE.search(t) and ("\\" in t or "/" in t):
        return "run"
    if re.search(r"(?:^|[\s\"])(?:-command|-enc\w*|/c|/k|-c)\s", low) or re.search(r"[|&;<>]", t) and re.match(r"^(?:cmd|powershell|pwsh|bash|wsl)\b", low):
        return "run"
    return ""
