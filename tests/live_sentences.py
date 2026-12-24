"""What people say while a live session listens (live_session.py), and what
Brepper should make of it. Written by hand before the sorting (live_words.py)
was, German first.

    kind | where | words

kind   stop, end (the session), yes, no, write (goes into the field), note,
       command (runs at once), past (Recall), do (a task), ask (the bot),
       fix:<kind> (the last one was sorted wrongly; none: it was not for
       Brepper), other (not for Brepper: nothing may happen). A second kind
       after a slash is as good.
where  -  no text field has the keyboard; mail, doc, chat: a field in such a
       program has it; web: a page is in front, no field; ?  Brepper has just
       asked something; <kind  what the sentence before was taken for

SENTENCES is what the rules and the words for the model were tuned on.
HELD_OUT is not: it is only counted. OTHERS are the sentences to other people
in the room, on the phone or from a television."""

SENTENCES = """
stop | - | Stopp.
stop | - | Halt, stopp, nicht weiter!
stop | mail | Hör auf.
stop | - | Brepper, lass das.
stop | - | Nein, nein, nein, stopp!
stop | web | Abbrechen.
stop | - | Sei mal still.
stop | - | Stop it.
stop | mail | Cancel that, please.
stop | - | Hold on, stop.
end | - | Das war's, danke.
end | mail | Okay Brepper, das war alles.
end | - | Gespräch beenden.
end | web | Du kannst jetzt aufhören zuzuhören.
end | - | Mikrofon aus.
end | - | That's all, thanks.
end | doc | Stop listening.
yes | ? | Ja, mach das.
yes | ? | Ja bitte.
yes | ? | Klar, schick ab.
no | ? | Nein, lass mal.
no | ? | Nee, doch nicht.
yes | ? | Yes, go ahead.
no | ? | No, don't send it.
command | ? | Mach erst mal lauter.
write | mail | Schreib: Hallo Frau Berger, vielen Dank für die schnelle Antwort.
write | doc | Tipp mal: Protokoll der Sitzung vom dritten Dezember.
write | chat | Tippe bin in zehn Minuten da.
write | mail | Den Vertrag habe ich gestern unterschrieben und in die Post gegeben.
write | mail | Anbei schicke ich Ihnen die Unterlagen, um die Sie gebeten hatten.
write | mail | Mit freundlichen Grüßen, Jonas Keller.
write | doc | Im dritten Quartal sind die Kosten um acht Prozent gestiegen.
write | doc | Außerdem müssen wir prüfen, ob die Fristen eingehalten werden.
write | chat | Ich bin gerade noch im Zug, melde mich später.
write | chat | Passt, dann bis morgen um neun.
write | mail | Könnten Sie mir bitte bis Freitag Bescheid geben, ob der Termin klappt?
write | doc | Kapitel zwei, die Anreise.
write | mail | Ich freue mich auf Ihre Rückmeldung und wünsche Ihnen ein schönes Wochenende.
write | mail | Diktat: Sehr geehrte Damen und Herren, hiermit kündige ich meinen Vertrag zum nächstmöglichen Zeitpunkt.
write | mail | Füg ein: Die Rechnung liegt im Anhang.
write | doc | Das soll da rein: Treffpunkt ist der Haupteingang.
write | mail | Brepper, schreib vielen Dank für Ihre Geduld.
write | mail | Neue Zeile.
write | doc | Neuer Absatz.
write | mail | Bitte überweisen Sie den Betrag innerhalb von vierzehn Tagen auf das unten genannte Konto.
write | doc | Die Wanderung beginnt am Parkplatz hinter der Kirche und dauert etwa drei Stunden.
write | chat | Kannst du mir morgen das Buch mitbringen?
write | mail | Write: Dear Mister Thompson, thank you for getting back to me.
write | mail | I'm happy to confirm our meeting on Thursday at ten.
write | doc | The results of the second test were better than we had expected.
write | chat | Type on my way, be there in five.
write | mail | Please let me know if you need anything else from our side.
write | mail | Put this in: the parcel was sent on Monday.
write | mail | New paragraph.
note | web | Notiz: Preis der Wärmepumpe nochmal mit dem Angebot von Huber vergleichen.
note | web | Merk dir, dass der Artikel hier gut für den Vortrag ist.
note | web | Merk dir mal diese Seite für den Urlaub.
note | - | Notier bitte: Milch, Eier und Batterien.
note | mail | Mach mal eine Notiz, dass ich Herrn Lindner noch antworten muss.
note | web | Notiz an mich: das Rezept am Sonntag ausprobieren.
note | - | Schreib auf: der Handwerker kommt am Dienstag um acht.
note | web | Halt das mal fest, die Förderung läuft Ende März aus.
note | web | Brepper, Notiz, hier steht die neue Telefonnummer vom Amt.
note | - | Idee für später: ein Video über die besten Tastenkürzel.
note | web | Notiere dir den Namen vom Autor.
note/do | - | Erinner mich dran, dass ich morgen den Zahnarzt anrufen muss.
note | mail | Kleine Notiz, die Lieferung kommt erst im Januar.
note | doc | Brepper, merk dir, die Grafik auf Seite vier muss noch neu.
note | web | Speicher mir das als Notiz, der Laden hat montags zu.
note | web | Note to self: renew the passport before March.
note | - | Take a note: the meeting moved to Wednesday.
note | web | Make a note that this page has the good size chart.
note | - | Remember that the code for the gate is on the blue card.
note | mail | Jot this down, call the insurance on Monday.
note | - | Write this down: the train leaves at seven forty.
command | - | Öffne den Rechner.
command | - | Mach mal Spotify auf.
command | web | Scroll ein bisschen runter.
command | web | Weiter runter.
command | web | Geh zurück.
command | web | Neuer Tab bitte.
command | web | Mach den Tab zu.
command | - | Mach leiser.
command | - | Ton aus.
command | - | Lautstärke auf zwanzig Prozent.
command | - | Wie spät ist es?
command | doc | Rückgängig.
command | doc | Kopier das.
command | - | Nächstes Lied.
command | web | Vollbild an.
command | - | Wechsel mal zu Chrome.
command | - | Zeig mir den Desktop.
command | web | Lad die Seite neu.
command | - | Mach einen Screenshot.
command | mail | Öffne die Einstellungen.
command | - | Brepper, öffne mal bitte Word.
command | - | Kannst du mir mal eben den Explorer aufmachen?
command | - | Open the calculator.
command | web | Scroll down.
command | web | Go back.
command | - | Turn it down a little.
command | web | Close this tab.
command | - | Next song please.
command | - | What time is it?
command | mail | Switch to Chrome.
past | - | Wo habe ich das mit der Wärmepumpe gelesen?
past | web | Wo war nochmal dieser Artikel über Fahrradversicherungen?
past | - | Welche Seite hatte ich gestern mit den Öffnungszeiten vom Schwimmbad offen?
past | - | Was hab ich letzte Woche über Balkonkraftwerke gelesen?
past | - | Such mal das Rezept raus, das ich am Sonntag angeschaut habe.
past | mail | Brepper, wo stand das mit der Kündigungsfrist?
past | - | Was hatte ich mir zu dem Hotel notiert?
past | - | Ich habe neulich ein Video über Holzöfen gesehen, wo war das?
past | - | Zeig mir meine Notizen zum Urlaub.
past | - | Where did I read about the new tax rules?
past | web | What was that site with the cheap flights I looked at yesterday?
past | - | Find the article about sourdough I read last week.
past | - | When did I look at that hotel in Porto?
do | mail | Such mir die letzte Mail von Frau Berger raus.
do | web | Klick auf den blauen Knopf oben rechts.
do | - | Geh auf die Seite vom Kölner Zoo und such die Öffnungszeiten.
do | web | Trag hier meinen Namen und die Adresse ein.
do | web | Stell die Seite auf Deutsch um.
do/ask | web | Fass mir diese Seite kurz zusammen.
do | mail | Antworte Frau Berger, dass mir der Dienstag besser passt.
do | - | Schreib Peter eine Nachricht, dass ich mich verspäte.
do/command | web | Such auf YouTube nach einer Anleitung zum Fahrradschlauch wechseln.
do/ask | web | Was steht hier zu den Versandkosten?
do | doc | Mach die Überschrift fett und zentriere sie.
do | - | Schalte mal den dunklen Modus in Windows ein.
do | web | Sortier die Liste nach Preis.
do | web | Leg das in den Warenkorb, aber bestell noch nicht.
do | - | Leg auf dem Desktop einen neuen Ordner an, der Rechnungen heißt.
do | mail | Lösch die Werbung in meinem Posteingang.
do | web | Nimm den zweiten Treffer.
do/ask | - | Brepper, kannst du mir einen Zug nach Hamburg für morgen früh raussuchen?
do | mail | Häng die Datei Angebot Müller an.
do | doc | Ersetz überall Montag durch Dienstag.
do | mail | Schreib ihm zurück, dass ich das Paket bekommen habe.
do/ask | - | Find the cheapest flight to Lisbon in March.
do | web | Click the second link.
do | mail | Reply to Anna that Friday works for me.
do | - | Rename this file to invoice December.
do | web | Fill in the form with my address.
do | - | Turn on night light in the settings.
do/ask | web | Summarize this page.
ask | - | Was ist die Hauptstadt von Australien?
ask | - | Wie viele Kilometer sind es von Köln nach Rom?
ask | doc | Was ist ein anderes Wort für wichtig?
ask | mail | Wie schreibt man Rhythmus?
ask | - | Erklär mir mal, was eine Wallbox macht.
ask | - | Wer hat eigentlich das Telefon erfunden?
ask | web | Was heißt Genehmigung auf Englisch?
ask | - | Brepper, was könnte ich heute Abend kochen?
ask/do | - | Wie wird denn das Wetter morgen in Köln?
ask | - | Sag mir mal drei Ideen für ein Geschenk für meine Mutter.
ask | - | Was ist besser, Butter oder Margarine?
ask | - | What's the difference between baking soda and baking powder?
ask | - | How long do I have to boil an egg?
ask | doc | Who wrote Moby Dick?
ask | - | Explain what inflation is.
ask | - | Brepper, what's a good name for a bakery?
fix:note | <write | Nein, das war eine Notiz.
fix:note | <do | Das sollte eine Notiz werden.
fix:write | <note | Nein, das sollte da rein.
fix:write | <other | Schreib das rein.
fix:write | <do | Das war zum Einfügen.
fix:do | <write | Das war ein Befehl.
fix:none | <write | Das war nicht für dich.
fix:none | <write | Nee, das war nicht für dich, lösch das wieder.
fix:none | <note | Vergiss das wieder.
fix:ask | <write | Nein, das war eine Frage.
fix:note | <write | No, that was a note.
fix:write | <note | That should go in here.
fix:none | <write | That wasn't meant for you.
fix:do | <write | No, that was a command.
"""

OTHERS = """
other | - | Hast du schon die Spülmaschine ausgeräumt?
other | mail | Schatz, kannst du mal kurz die Tür aufmachen?
other | web | Mach bitte mal das Fenster zu, es zieht.
other | - | Kannst du das Licht ausmachen, wenn du hochgehst?
other | mail | Ja, hallo, hier ist Keller, ich rufe wegen der Reparatur an.
other | - | Moment, ich muss mal kurz das Telefon rausholen.
other | doc | Papa, wo ist denn die Fernbedienung?
other | - | Zieh dir die Schuhe an, wir müssen los.
other | web | Oh Mann, das ist ja teuer geworden.
other | - | Nein, am Donnerstag hab ich schon den Zahnarzt.
other | mail | Einen Kaffee hätte ich gern, danke.
other | - | Und jetzt zum Wetter, im Norden bleibt es bewölkt bei vier Grad.
other | - | Der Kanzler hat am Abend in Brüssel eine Einigung angekündigt.
other | doc | Tor für Leverkusen in der achtundachtzigsten Minute!
other | - | Wir schalten jetzt live nach Berlin zu unserer Korrespondentin.
other | web | Was möchtest du heute Abend essen?
other | - | Ruf mich einfach nachher nochmal zurück, ja?
other | mail | Sag deiner Schwester, sie soll mal runterkommen.
other | - | Weißt du noch, wie der Film hieß?
other | - | Ich glaube, der Hund muss raus.
other | mail | Ja genau, das habe ich dem auch gesagt.
other | - | Kein Problem, dann machen wir das nächste Woche.
other | chat | Warte, ich bin gerade am Rechner.
other | - | Wie war's in der Schule?
other | web | Hm, wo hab ich denn jetzt meine Brille hingelegt?
other | - | Stell die Teller schon mal auf den Tisch.
other | doc | Hör auf, deine Schwester zu ärgern!
other | - | Jetzt im Angebot, nur für kurze Zeit, sichern Sie sich zwanzig Prozent.
other | - | Rufen Sie jetzt an und bestellen Sie unser Probepaket.
other | mail | Nein, den blauen, der liegt in der Schublade.
other | - | Könnten Sie mich bitte mit der Buchhaltung verbinden?
other | - | Das hat er gestern auch schon gesagt.
other | web | Boah, ist das langsam heute.
other | - | Gib mir mal bitte die Schere.
other | doc | Ach so, das wusste ich gar nicht.
other | - | Merk dir das mal, wenn du noch einmal zu spät kommst, gibt es Ärger.
other | - | Schreib deiner Oma mal wieder einen Brief.
other | mail | Mach mal leiser, ich telefoniere!
other | - | Mein Bruder hört den ganzen Tag nur Rapper aus Berlin.
other | web | Das kannst du gleich in den Müll werfen.
other | - | Und? Wie findest du's?
other | - | Um zwanzig Uhr fünfzehn der Spielfilm, danach die Tagesthemen.
other | ? | Ja, ich komme gleich, Schatz.
other | - | Did you feed the cat?
other | web | Can you close the window, it's freezing in here.
other | mail | Sorry, I'm on the phone right now.
other | - | Honey, where did you put the car keys?
other | - | Yeah, I'll be down in a minute.
other | doc | Stop pulling your sister's hair!
other | - | The markets closed lower on Monday after a volatile session.
other | - | Coming up next, the five biggest mistakes people make with their money.
other | mail | I can't believe he said that.
other | - | Let's order pizza tonight.
other | - | Could you hold the line for a second, please?
other | - | Don't forget your lunch box.
other | web | He told me the same thing yesterday.
other | - | Who wants ice cream?
other | - | Open your mouth, please.
other | - | We'll be right back after this short break.
other | mail | No, I already paid for it.
"""

HELD_OUT = """
stop | - | Halt mal an.
stop | mail | Nein, nicht das, stopp.
stop | - | Quiet, please.
end | - | Danke, das reicht für heute.
end | - | We're done here, thank you.
yes | ? | Ja, passt so.
no | ? | Nein, bloß nicht.
write | mail | Schreib bitte: Leider muss ich unseren Termin am Mittwoch absagen.
write | mail | Für Rückfragen stehe ich Ihnen gerne zur Verfügung.
write | doc | Zutaten: zweihundert Gramm Mehl, drei Eier und eine Prise Salz.
write | chat | Alles klar, ich bringe den Salat mit.
write | mail | We would like to order twenty more of the small boxes.
write | doc | Insert: figure three shows the temperature over the whole week.
write | mail | Wie telefonisch besprochen, sende ich Ihnen das geänderte Angebot.
note | web | Merke dir bitte, dass die Tickets hier am ersten Februar in den Verkauf gehen.
note | - | Notiz, bei Aldi Kerzen holen.
note | mail | Schreib dir auf, Rückruf Steuerberater vor Weihnachten.
note | web | Mach dazu eine Notiz: Quelle prüfen.
note | - | Add a note, buy new windshield wipers.
note | web | Remember this page for the kitchen project.
command | - | Starte mal bitte Firefox.
command | web | Ganz nach oben.
command | - | Etwas lauter bitte.
command | doc | Speichern.
command | web | Nächster Tab.
command | - | Spiel weiter.
command | - | Volume up.
command | web | Reload the page.
past | - | Auf welcher Seite hab ich nochmal die Anleitung für den Router gefunden?
past | web | Wann hab ich mir das letzte Mal die Preise für Winterreifen angesehen?
past | - | Which page had that chart about electricity prices?
do | web | Geh in die Einstellungen und schalte die Benachrichtigungen ab.
do | mail | Leite die Mail an Sandra weiter.
do | web | Wähl die Größe M aus.
do | - | Such mir bei Google Maps den Weg zum Krankenhaus.
do | web | Scroll down until you see the reviews.
do | - | Create a new folder on the desktop called Taxes.
ask | - | Wie lange hält sich gekochter Reis im Kühlschrank?
ask | doc | Schreibt man E-Mail mit Bindestrich?
ask | - | What does the word ubiquitous mean?
other | - | Räumst du bitte noch dein Zimmer auf?
other | mail | Nee, ich hab ihn heute noch nicht gesehen.
other | - | Achtung, Autofahrer, auf der A drei zwischen Köln und Bonn liegen Gegenstände auf der Fahrbahn.
other | web | Guck mal, was der Hund da macht.
other | - | Hol mal bitte noch eine Flasche Wasser aus dem Keller.
other | doc | Ich komme in fünf Minuten, fangt schon mal an.
other | - | Guten Tag, ich hätte gern einen Termin zum Haareschneiden.
other | - | Welche Jacke soll ich denn anziehen?
other | mail | Das ist mir ehrlich gesagt völlig egal.
other | - | Mach die Tür hinter dir zu.
other | web | Du, ich muss dir was erzählen.
other | - | Bleiben Sie dran, gleich geht es weiter.
other | chat | Lass uns das nachher besprechen, ich hab jetzt gleich einen Anruf.
other | - | Stopp mal den Mixer, ich versteh nichts.
other | - | Is dinner ready yet?
other | mail | She's in a meeting, can I take a message?
other | - | Tonight at nine, a brand new episode.
other | web | Put your phone away and eat.
other | - | Nice, what did you get for it?
other | doc | Could you turn the music down, I'm working.
"""


def rows(block) -> list:
    """(kinds, where, words): kinds is a tuple, the first one the best."""
    out = []
    for line in block.strip().splitlines():
        if line.strip() and not line.startswith("#"):
            kind, where, words = (p.strip() for p in line.split("|", 2))
            out.append((tuple(kind.split("/")), where, words))
    return out
