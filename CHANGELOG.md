# What is new

## Brepper 0.9.20 (24 December 2026)

For Windows; the Linux packages follow, until then [0.9.15](https://github.com/winidi/brepper-dictate/releases/tag/v0.9.15) stays the version for Linux.

Do it, Recall and a new first start. Everything new is off until you switch it on: after an update from 0.9.15 Brepper
works as before, with your settings, your circle and your history. **"Do it" and Recall are a beta**: they can be wrong, and
you use them at your own risk.

**New since 0.9.15**

- **Do it** (beta): say what this computer should do. "Open the calculator", "louder", "search YouTube for …" run at once. Tasks
  of several steps go to a language model that works with the real buttons and fields of the window, one step at a time. It
  asks before it sends, deletes, signs in or the like, and never buys, pays or types a password. **Esc stops it, in whatever
  program you are.** On Windows you can go on working meanwhile.
- **Numbers by the program, not by the model**: counting, adding up and percentages, also through a whole table or list.
- **The same for many entries**: "Set the term to 30 days for all customers from Bremen."
- **Recall** (beta): "Where did I read that about …?" opens the page at the passage. Text only, no screenshots, in a file on your
  computer. "Note: …" keeps a thought with the page.
- **Show me where, show me how**: Brepper marks the place on your screen, and you click.
- **Emails in one sentence**, with the screenshot attached. You see the email, and you send it.
- **Live session**: switch it on once and just talk. *Always ready* hears its name "Brepper"; it asks you before it is on.
- **Answers read aloud**, with the voices of Windows or a voice to download (German and English, 129 MB).
- **Brepper Trail and Spot** (optional, needs an account): post a web page with what you say about it.
- **A new first start**: a few pages, from the microphone to the first sentence, "Do it", a language model and the browser.
  Downloads go on where they stopped. It is always there under *Setup…*.
- **A cloud model with your own key**, for computers without a graphics card. Off until you choose it, with a text that says
  what leaves the computer and a limit per day.

**What you need**

- Dictation, short commands and the search in Recall need no graphics card.
- "Do it" with a language model on your own computer: from about 8 GB of video memory for simple things, better 10 to 12 GB,
  24 GB for the model Brepper was developed with. Of 43 everyday requests in the browser, on pages of our own, that
  one solved 35 to 38 in its runs. The 12 GB model solved 17 and the 8 GB model 10, measured with an earlier version. More in [Do it](docs/do-it.md#which-model).
- For web pages: Chrome, Edge, Brave or the like, with the extension that comes with Brepper (three steps in the set-up).

**Known to be weak**

- A model can be wrong, and a small one often is. Keep an eye on what it does. The words that count as sending or deleting
  are known in German and English; a button in another language may slip through.
- The cloud services were tried against stand-ins that follow their documentation, **not yet with real accounts**. Press
  *Test* after you enter a key. How well their models solve tasks is not measured.
- The models Brepper downloads itself do not look at pictures, so tasks in drawing programs and games need a server with a
  model that does.
- Beside an open email, "What about Friday instead?" is sometimes taken for a task of its own instead of a change of that email.
  "Write in the email that …" is safer.
- *Always ready* is for quiet rooms: in our test from three metres the English recognition heard the name 16 of 28 times.
- Excel, Thunderbird and the classic Outlook were built from their documentation and not tried with the real programs.
- "Do it" works fully on Windows only. On Linux with X11 it does short commands, web pages and pictures; on Wayland it opens
  programs and pages.
- The installer is not signed: Windows may say "Windows protected your PC" (*More info → Run anyway*).

---

## Brepper 0.9.20 (24. Dezember 2026), auf Deutsch

Für Windows; die Linux-Pakete folgen, bis dahin bleibt [0.9.15](https://github.com/winidi/brepper-dictate/releases/tag/v0.9.15) die Fassung für Linux.

„Mach es“, Recall und ein neuer erster Start. Alles Neue ist aus, bis du es einschaltest: Nach dem Update von 0.9.15 läuft
Brepper wie bisher, mit deinen Einstellungen, deinem Kreis und deinem Verlauf. **„Mach es“ und Recall sind Beta**: Sie können
sich irren, und du benutzt sie auf eigene Gefahr.

**Neu seit 0.9.15**

- **Mach es** (Beta): Sag, was dieser Computer tun soll. „Öffne den Rechner“, „lauter“, „such auf YouTube nach …“ geht sofort.
  Aufgaben mit mehreren Schritten übernimmt ein Sprachmodell, das mit den echten Knöpfen und Feldern des Fensters arbeitet,
  Schritt für Schritt. Es fragt, bevor es etwas sendet, löscht, sich anmeldet oder Ähnliches, und kauft, bezahlt und tippt
  Passwörter nie. **Mit Esc hältst du es an, egal in welchem Programm du bist.** Unter Windows arbeitest du dabei weiter.
- **Zahlen rechnet das Programm, nicht das Modell**: zählen, zusammenrechnen, Prozente, auch über eine ganze Tabelle oder Liste.
- **Dasselbe für viele Einträge**: „Stell bei allen Kunden aus Bremen die Laufzeit auf 30 Tage.“
- **Recall** (Beta): „Wo habe ich das über … gelesen?“ öffnet die Seite an der Stelle. Nur Text, keine Bildschirmfotos, in einer
  Datei auf deinem Computer. „Notiz: …“ hebt einen Gedanken mit der Seite auf.
- **Zeig mir, wo und wie**: Brepper markiert die Stelle auf dem Bildschirm, und du klickst.
- **E-Mails in einem Satz**, mit dem Bildschirmfoto im Anhang. Du siehst die Mail, und du sendest sie.
- **Gespräch**: einmal einschalten und einfach reden. *Immer bereit* hört auf den Namen „Brepper“; vorher fragt es dich.
- **Antworten vorgelesen**, mit den Stimmen von Windows oder einer Stimme zum Herunterladen (Deutsch und Englisch, 129 MB).
- **Brepper Trail und Spot** (freiwillig, braucht ein Konto): eine Webseite posten, mit dem, was du dazu sagst.
- **Ein neuer erster Start**: wenige Seiten, vom Mikrofon bis zum ersten Satz, „Mach es“, Sprachmodell und Browser.
  Abgebrochene Downloads gehen weiter, wo sie waren. Du findest ihn immer unter *Einrichtung …*.
- **Ein Cloud-Modell mit eigenem Schlüssel**, für Computer ohne Grafikkarte. Aus, bis du es wählst, mit einem Text, der sagt,
  was den Computer verlässt, und einer Grenze pro Tag.

**Was du brauchst**

- Diktieren, kurze Befehle und die Suche in Recall brauchen keine Grafikkarte.
- „Mach es“ mit einem Sprachmodell auf dem eigenen Computer: ab etwa 8 GB Grafikspeicher für Einfaches, besser 10 bis 12 GB,
  24 GB für das Modell, mit dem Brepper entwickelt wurde. Von 43 alltäglichen Bitten im Browser, auf eigenen Übungsseiten,
  löste dieses in seinen Durchgängen 35 bis 38. Das Modell für 12 GB löste 17 und das für 8 GB 10, gemessen mit einer früheren Fassung.
- Für Webseiten: Chrome, Edge, Brave oder Ähnliche, mit der Erweiterung, die Brepper mitbringt (drei Schritte in der Einrichtung).

**Bekannte Schwächen**

- Ein Modell kann sich irren, ein kleines tut es oft. Schau ihm zu. Welche Wörter Senden oder Löschen bedeuten, kennt Brepper
  auf Deutsch und Englisch; ein Knopf in einer anderen Sprache kann durchrutschen.
- Die Cloud-Dienste wurden gegen Nachbauten nach ihrer Dokumentation geprüft, **noch nicht mit echten Konten**. Drück nach dem
  Eintragen des Schlüssels auf *Testen*. Wie gut ihre Modelle Aufgaben lösen, ist nicht gemessen.
- Die Modelle, die Brepper selbst lädt, sehen keine Bilder: Aufgaben in Malprogrammen und Spielen brauchen einen Server mit
  einem Modell, das sieht.
- Neben einer offenen Mail hält Brepper „Wie wäre es mit Freitag?“ manchmal für einen eigenen Auftrag statt für eine Änderung
  der Mail. Sicherer ist „Schreib in die Mail, dass …“.
- *Immer bereit* ist für ruhige Räume: Aus drei Metern hörte die englische Erkennung den Namen in unserem Test 16 von 28 Mal.
- Excel, Thunderbird und das klassische Outlook wurden nach ihrer Dokumentation gebaut und nicht mit den echten Programmen
  ausprobiert.
- Ganz arbeitet „Mach es“ nur unter Windows. Unter Linux mit X11 kann es kurze Befehle, Webseiten und Bilder; unter Wayland
  öffnet es Programme und Seiten.
- Das Installationsprogramm ist nicht signiert: Windows meldet vielleicht „Der Computer wurde durch Windows geschützt“
  (*Weitere Informationen → Trotzdem ausführen*).
