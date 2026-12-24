"""German texts of Recall and the PC control (assist_ui.py and the modules
behind it); i18n.py takes them into its own dictionary."""

DE = {
    # hands: what is changed, marked, moved, and whom a message reaches
    "Marking “{words}”": "Markiere „{words}“",
    "Changing “{old}” to “{new}”": "Ändere „{old}“ in „{new}“",
    "Taking out “{old}”": "Nehme „{old}“ heraus",
    "I tried “{what}” several times, and nothing on the screen changed.": "Ich habe „{what}“ mehrmals versucht, und am Bildschirm hat sich nichts getan.",
    "Nothing I did there changed anything on the screen.": "Nichts, was ich dort versucht habe, hat am Bildschirm etwas geändert.",
    "The text is no longer what it was. Ctrl+Z in there brings it back.": "Der Text ist nicht mehr, wie er war. Strg+Z darin holt ihn zurück.",
    "It goes to: {name}": "Geht an: {name}",
    "The window shows: {name}": "Im Fenster steht: {name}",
    "You said “{name}”.": "Du hast „{name}“ gesagt.",
    "The window does not show who gets it. You said “{name}”.": "Das Fenster zeigt nicht, wer es bekommt. Du hast „{name}“ gesagt.",
    "Marked in the list: “{name}”. Whether it goes there, the window does not say.": "In der Liste markiert: „{name}“. Ob es dorthin geht, sagt das Fenster nicht.",
    "The window shows “{shown}” as the one who gets it, and you said “{name}”. I sent nothing.": "Das Fenster zeigt „{shown}“ als Empfänger, und du hast „{name}“ gesagt. Ich habe nichts gesendet.",
    "“{words}” could not be marked.": "„{words}“ ließ sich nicht markieren.",
    "“{words}” does not stand in “{name}”.": "„{words}“ steht nicht in „{name}“.",
    "The words to mark are missing.": "Es fehlt, was markiert werden soll.",
    "Nothing can be marked in “{name}”.": "In „{name}“ lässt sich nichts markieren.",
    "Nothing can be marked here.": "Hier lässt sich nichts markieren.",
    "“{name}” stands at {value} and does not go to {wanted}.": "„{name}“ steht auf {value} und lässt sich nicht auf {wanted} stellen.",
    "“{name}” takes a number.": "„{name}“ braucht eine Zahl.",
    "“{name}” goes from {low} to {high}.": "„{name}“ geht von {low} bis {high}.",
    "For all tasks:": "Für alle Aufgaben:",
    "I write mail in Thunderbird. Meetings take 30 minutes. My company is called …": "Mails schreibe ich in Thunderbird. Termine dauern 30 Minuten. Meine Firma heißt …",
    "• “Do it”: say what is to happen on this PC, or let it show you where something is.\n• “Recall”: find a page again by what you read there.":
        "• „Mach es“: Sag, was an diesem PC passieren soll, oder lass dir zeigen, wo etwas ist.\n• „Recall“: Finde eine Seite wieder, an dem, was du dort gelesen hast.",
    "Look at Recall and “Do it” now (both are off until you switch them on)": "Recall und „Mach es“ jetzt ansehen (beides ist aus, bis du es einschaltest)",
    "Later any time: Settings, or \"Set up agent and circle…\" in the tray menu.": "Später jederzeit: in den Einstellungen oder über „Agent und Kreis einrichten …“ im Menü des Symbols.",
    "Waits until the other task is done": "Wartet, bis die andere Aufgabe fertig ist",
    # assist_ui.py: the settings page
    "Recall": "Recall",
    "Status:": "Status:",
    "Pause": "Pause",
    "Go on reading": "Weiter mitlesen",
    "Paused.": "Pause.",
    "nothing read yet": "noch nichts gelesen",
    "{pages} pages, {blocks} passages, {size}": "{pages} Seiten, {blocks} Textstellen, {size}",
    "last {when}": "zuletzt {when}",
    "The old file was damaged and is kept as {path}.": "Die alte Datei war beschädigt und liegt noch unter {path}.",
    "The extension in the browser does not know this Brepper yet. See \"Browser extension\" below.":
        "Die Erweiterung im Browser kennt dieses Brepper noch nicht. Siehe „Browser-Erweiterung“ weiter unten.",
    "An extension that does not know this Brepper is there. Copy the code, click Brepper's icon in the browser and paste it "
    "there.":
        "Hier ist eine Erweiterung, die dieses Brepper noch nicht kennt. Kopier den Code, klick im Browser auf das Symbol "
        "von Brepper und füg ihn dort ein.",
    "Copy the code": "Code kopieren",
    "The browser extension is not connected yet.": "Die Browser-Erweiterung ist noch nicht verbunden.",
    "Reading along in {browser}.": "Liest mit in {browser}.",
    "the browser": "deinem Browser",
    "Type {page} into the address bar of your browser (Chrome, Brave, Edge …) and switch on \"Developer mode\" "
    "there. Leave it on: without it the browser switches the extension off.":
        "Gib {page} in die Adresszeile deines Browsers ein (Chrome, Brave, Edge …) und schalte dort den "
        "„Entwicklermodus“ ein. Lass ihn an: Ohne ihn schaltet der Browser die Erweiterung ab.",
    "No browser with the extension is connected now. Is the browser open, and is Brepper switched on under {page}?":
        "Gerade ist kein Browser mit der Erweiterung verbunden. Ist der Browser offen, und ist Brepper unter {page} "
        "eingeschaltet?",
    "Press \"Load unpacked\" and choose the folder below. An older \"Brepper Do it\" in the list is replaced by it.":
        "Klick auf „Entpackte Erweiterung laden“ und wähle den Ordner unten. Ein älteres „Brepper Do it“ in der Liste wird "
        "dadurch ersetzt.",
    "Copy {page}": "{page} kopieren",
    "Copy the folder's path": "Pfad des Ordners kopieren",
    "Show the folder": "Ordner zeigen",
    "Recall is not on your circle yet.": "Recall liegt noch nicht in deinem Kreis.",
    "Also what you type into pages (never passwords or card numbers)":
        "Auch was du in Seiten eintippst (nie Passwörter oder Kartennummern)",
    "Also pages with a password or card field (never the field itself)":
        "Auch Seiten mit einem Passwort- oder Kartenfeld (nie das Feld selbst)",
    "What was read …": "Was gelesen wurde …",
    "Keep it:": "Aufheben:",
    "for good": "dauerhaft",
    "1 year": "1 Jahr",
    "Asks you:": "Fragt nach:",
    "before sending, deleting and the like": "vor dem Senden, Löschen und Ähnlichem",
    "before every step that changes something": "vor jedem Schritt, der etwas ändert",
    "There is no voice to fetch for this language yet.": "Für diese Sprache gibt es noch keine Stimme zum Laden.",
    "If you touch the mouse, it": "Berührst du die Maus,",
    "goes on, in its own window": "macht es in seinem Fenster weiter",
    "stops at once": "hört es sofort auf",
    "Waits until you pause for a moment": "Wartet, bis du kurz Pause machst",
    "Its tab is not the one in front.": "Ihr Tab ist gerade nicht der vorderste.",
    "You did something else meanwhile, so this step was broken off.": "Du hast währenddessen etwas anderes gemacht, deshalb wurde dieser Schritt abgebrochen.",
    "The window or tab I was working in was closed, so I stopped.": "Das Fenster oder der Tab, in dem ich gearbeitet habe, ist geschlossen, deshalb habe ich aufgehört.",
    "Now:": "Zurzeit:",
    "Check": "Prüfen",
    "Checking …": "Prüfe …",
    "{model} on {host} answers in {s} s.": "{model} auf {host} antwortet in {s} s.",
    "The model": "Das Modell",
    "empty: the first one the server offers": "leer: das erste, das der Server anbietet",
    "What Recall reads": "Was Recall liest",
    "Ordinary pages are always read. These kinds only with a check mark:":
        "Gewöhnliche Seiten liest Recall immer. Diese Arten nur mit Haken:",
    "Never read these sites (one per line, e.g. example.com):":
        "Diese Websites nie lesen (eine pro Zeile, z. B. beispiel.de):",
    "OK": "OK",
    # the history window's tab
    "Site": "Website",
    "Page": "Seite",
    "This page": "Diese Seite",
    "Everything from {site} …": "Alles von {site} …",
    "Everything from this site …": "Alles von dieser Website …",
    "The last hour": "Die letzte Stunde",
    "Today": "Heute",
    "Everything Recall read …": "Alles, was Recall gelesen hat …",
    "Delete everything Recall read on {site}, and the conversations with Recall that name it? This cannot be undone.":
        "Alles löschen, was Recall auf {site} gelesen hat, und die Gespräche mit Recall, die es nennen? Das lässt sich "
        "nicht rückgängig machen.",
    "Delete everything Recall read today, and today's conversations with Recall? This cannot be undone.":
        "Alles löschen, was Recall heute gelesen hat, und die heutigen Gespräche mit Recall? Das lässt sich nicht "
        "rückgängig machen.",
    "A damaged file of Recall from before is still kept and may hold these texts too. Delete that file as well?":
        "Von früher liegt noch eine beschädigte Datei von Recall da, in der diese Texte auch stehen können. Diese Datei "
        "auch löschen?",
    "Deleting did not work: {err}": "Löschen hat nicht geklappt: {err}",
    "Could not read what Recall holds: {err}": "Was Recall gespeichert hat, war nicht lesbar: {err}",
    # showing the place
    "today": "heute",
    "yesterday": "gestern",
    "you typed this": "von dir getippt",
    "Show the place": "Stelle zeigen",
    "Read here": "Hier lesen",
    "as you read it then": "so, wie du es damals gelesen hast",
    "The text is no longer there.": "Der Text ist nicht mehr da.",
    "Opening the page …": "Öffne die Seite …",
    "“{title}” is in front.": "„{title}“ ist jetzt vorne.",
    "I did not find that place on it.": "Die Stelle habe ich darauf nicht gefunden.",
    "Marks the place": "Markiere die Stelle",
    "More": "Mehr",
    "Listen": "Anhören",
    "Voice: <a href=\"{page}\">Kartoffel-TinyVoca-Small</a> by Sebastian Bodza, CC BY 4.0, converted for Brepper. It is made by a machine.":
        "Stimme: <a href=\"{page}\">Kartoffel-TinyVoca-Small</a> von Sebastian Bodza, CC BY 4.0, für Brepper umgewandelt. Sie ist künstlich erzeugt.",
    "the best one for the language": "die beste für die Sprache",
    "Fetch a more natural voice: {language} ({mb} MB)": "Natürlichere Stimme holen: {language} ({mb} MB)",
    "Made by a machine: {voices}.": "Künstlich erzeugte Stimme: {voices}.",
    "woman": "Frau", "man": "Mann",
    "German": "Deutsch", "Spanish": "Spanisch", "French": "Französisch", "Italian": "Italienisch", "Portuguese": "Portugiesisch", "Dutch": "Niederländisch",
    "Polish": "Polnisch", "Turkish": "Türkisch", "Russian": "Russisch", "Chinese": "Chinesisch", "Japanese": "Japanisch", "Hindi": "Hindi", "Arabic": "Arabisch",
    "Korean": "Koreanisch", "Greek": "Griechisch",
    "Hello, I am Brepper. This is how I sound when I read an answer to you.": "Hallo, ich bin Brepper. So klinge ich, wenn ich dir eine Antwort vorlese.",
    "Ctrl": "Strg",
    "Shift": "Umschalt",
    "Space": "Leertaste",
    "Caps Lock": "Feststelltaste",
    "Read aloud": "Vorlesen",
    "Quiet": "Still",
    "Being read aloud.": "Wird vorgelesen.",
    "Being read aloud. {key} makes it quiet.": "Wird vorgelesen. Mit {key} ist es still.",
    "I am speaking, but the sound of your computer is off.": "Ich spreche gerade, aber der Ton deines Rechners ist aus.",
    "The sound of the computer is off.": "Der Ton des Rechners ist aus.",
    "Sound on": "Ton an",
    "Brepper is listening": "Brepper hört zu",
    "Brepper is thinking": "Brepper überlegt",
    "Brepper is speaking": "Brepper spricht",
    "Brepper asks something": "Brepper fragt etwas",
    "Brepper is paused": "Brepper macht Pause",
    "Less": "Weniger",
    "Read the answers aloud, the short part": "Antworten vorlesen, den kurzen Teil",
    "Says aloud:": "Liest vor:",
    "answers, questions and what went wrong": "Antworten, Rückfragen und was schiefging",
    "also what it has done": "auch, was er getan hat",
    "The email to {to} is ready. Shall it be sent?": "Die E-Mail an {to} ist fertig. Soll sie raus?",
    "The email is ready. Shall it be sent?": "Die E-Mail ist fertig. Soll sie raus?",
    "Show in folder": "Im Ordner zeigen",
    "{name}: on the clipboard and saved.": "{name}: kopiert und gespeichert.",
    "{name}: saved under Pictures, Screenshots.": "{name}: gespeichert unter Bilder, Screenshots.",
    "{name}: on the clipboard.": "{name}: kopiert.",
    "This is the whole window.": "Das ist das ganze Fenster.",
    "I do not see that here. Which part do you mean?": "Das sehe ich hier nicht. Welchen Teil meinst du?",
    "There is no picture of that window. Is it minimised?": "Von dem Fenster gibt es gerade kein Bild. Ist es minimiert?",
    "The picture could not be saved.": "Das Bild ließ sich nicht speichern.",
    "The model may not look at pictures (Settings, Recall & Do it), so I cannot find a part of the window.": "Das Modell darf keine Bilder ansehen (Einstellungen, Recall & Mach es), deshalb finde ich keinen einzelnen Teil.",
    "The model reads no pictures, so I cannot find a part of the window.": "Das Modell kann keine Bilder lesen, deshalb finde ich keinen einzelnen Teil.",
    "This window is not shown to a model in the cloud.": "Dieses Fenster zeige ich keinem Modell in der Cloud.",
    "Press the key you speak with, and it is quiet.": "Drück die Taste, mit der du sprichst, dann ist es still.",
    "It says: “{quote}”": "Dort steht: „{quote}“",
    "The page could not be opened ({err}).": "Die Seite ließ sich nicht öffnen ({err}).",
    "The page could not be opened.": "Die Seite ließ sich nicht öffnen.",
    "The page is open, but this text is no longer on it. \"Read here\" shows it as you read it.":
        "Die Seite ist offen, aber dieser Text steht nicht mehr darauf. „Hier lesen“ zeigt ihn, wie du ihn gelesen hast.",
    "With the Brepper extension connected, the passage would be marked too.":
        "Mit verbundener Brepper-Erweiterung wäre auch die Stelle markiert.",
    "Yes": "Ja",
    "No": "Nein",
    "None of these": "Nichts davon",
    # the answer window, the tray
    "Stop": "Stopp",
    "Stopped.": "Gestoppt.",
    "Brepper is waiting for your answer.": "Brepper wartet auf deine Antwort.",
    "Brepper no longer waited for this answer.": "Brepper hat auf diese Antwort nicht mehr gewartet.",
    "Recall reads along": "Recall liest mit",
    "Recall is switched off.": "Recall ist ausgeschaltet.",
    "Recall is still starting. Ask again in a moment.": "Recall startet noch. Frag gleich noch einmal.",
    "That did not work ({err}).": "Das hat nicht geklappt ({err}).",
    "The local model stopped answering. Is its server still running?":
        "Das lokale Modell antwortet nicht mehr. Läuft sein Server noch?",
    # the circle
    "Put {name} on the circle": "{name} in den Kreis legen",
    "Which place should {name} get? What is there now stays available under Settings\u00a0>\u00a0Circle.":
        "Welchen Platz soll {name} bekommen? Was dort jetzt liegt, findest du weiter unter "
        "Einstellungen\u00a0>\u00a0Kreis.",
    "Put {name} here": "{name} hierhin legen",
    # local_model.py
    "No local model answers. Enter one under Settings (Ollama, LM Studio, llama-server …), or let Brepper download one "
    "under \"Written text\".":
        "Kein lokales Modell antwortet. Trag eins in den Einstellungen ein (Ollama, LM Studio, llama-server …) oder lass "
        "Brepper unter „Schrifttext“ eins herunterladen.",
    "The model answered with error {code}: {detail}": "Das Modell meldet Fehler {code}: {detail}",
    # recall_store.py, recall_server.py, assist_service.py
    "Recall's memory is in use by another program.":
        "Das Gedächtnis von Recall wird gerade von einem anderen Programm benutzt.",
    "There is no space left for Recall's memory.": "Für das Gedächtnis von Recall ist kein Speicherplatz mehr frei.",
    "Recall's memory cannot be opened: {error}": "Das Gedächtnis von Recall lässt sich nicht öffnen: {error}",
    "Recall is off.": "Recall ist aus.",
    "Recall's memory is busy.": "Das Gedächtnis von Recall ist gerade beschäftigt.",
    "Recall's memory is damaged and in use by another program.":
        "Das Gedächtnis von Recall ist beschädigt und wird gerade von einem anderen Programm benutzt.",
    "No browser with the Brepper extension is connected.":
        "Es ist kein Browser mit der Brepper-Erweiterung verbunden.",
    "The connection to the browser was lost.": "Die Verbindung zum Browser ist abgerissen.",
    "The browser did not answer in time.": "Der Browser hat nicht rechtzeitig geantwortet.",
    "Port {port} on this computer is in use by another program, so the browser extension cannot reach Brepper. "
    "Close that program or choose another port in the settings.":
        "Port {port} auf diesem Computer wird von einem anderen Programm benutzt, deshalb erreicht die "
        "Browser-Erweiterung Brepper nicht. Schließe das Programm oder wähle in den Einstellungen einen "
        "anderen Port.",
    "Messengers": "Messenger",
    "Online banking": "Online-Banking",
    "Payment services": "Bezahldienste",
    "Sign-in pages and accounts": "Anmeldeseiten und Konten",
    "Sign-up and checkout": "Registrierung und Kasse",
    "Password managers": "Passwort-Manager",
    "Health portals": "Gesundheitsportale",
    "Translators": "Übersetzer",
    "What you typed": "Was du getippt hast",
    # recall_show.py and the browser extension
    "The page could not be loaded.": "Die Seite konnte nicht geladen werden.",
    "The page is open in the browser.": "Die Seite ist im Browser offen.",
    "The passage is marked on the page.": "Die Stelle ist auf der Seite markiert.",
    "The passage is folded away on the page. The nearest place that can be seen is marked.":
        "Die Stelle ist auf der Seite eingeklappt. Markiert ist die nächste sichtbare Stelle.",
    "The page has changed since then. The nearest passage is marked.":
        "Die Seite hat sich seitdem geändert. Die ähnlichste Stelle ist markiert.",
    "The page wants you to sign in. After that the passage is shown by itself.":
        "Die Seite will, dass du dich anmeldest. Danach wird die Stelle von selbst gezeigt.",
    "The page wants to know first whether you are a person. After that the passage is shown by itself.":
        "Die Seite prüft erst, ob du ein Mensch bist. Danach wird die Stelle von selbst gezeigt.",
    "A notice covers the page. Once it is closed, the passage is shown by itself.":
        "Ein Hinweis verdeckt die Seite. Sobald er zu ist, wird die Stelle von selbst gezeigt.",
    "The page is open, but this text is no longer on it.":
        "Die Seite ist offen, aber dieser Text steht nicht mehr darauf.",
    "There is no web address for this.": "Dazu gibt es keine Webadresse.",
    "The video is open at {time}.": "Das Video ist bei {time} offen.",
    "The PDF is open at page {n}.": "Das PDF ist auf Seite {n} offen.",
    "The PDF is open in the browser.": "Das PDF ist im Browser offen.",
    "No page is open in the browser.": "Im Browser ist keine Seite offen.",
    "Only web addresses are opened.": "Es werden nur Webadressen geöffnet.",
    "That is no longer on the page.": "Das ist nicht mehr auf der Seite.",
    "I keep this in mind for all tasks:": "Das merke ich mir für alle Aufgaben:",
    "Nothing yet. Say “Remember that …”, and it goes for all tasks.": "Noch nichts. Sag „Merk dir, dass …“, dann gilt es für alle Aufgaben.",
    "What should I remember?": "Was soll ich mir merken?",
    "I do not remember passwords, PINs or card numbers. A password manager is the place for those.": "Passwörter, PINs und Kartennummern merke ich mir nicht. Die gehören in einen Passwortmanager.",
    "Remembered: {what}": "Gemerkt: {what}",
    "It takes the place of: {what}": "Das ersetzt: {what}",
    "Forget everything I remembered for all tasks?": "Alles vergessen, was ich mir für alle Aufgaben gemerkt habe?",
    "Forgotten.": "Vergessen.",
    "I am on “{title}” now. Is that what you meant?": "Ich bin jetzt auf „{title}“. Meinst du das?",
    "Which of these should I forget?": "Was davon soll ich vergessen?",
    "Forgotten: {what}": "Vergessen: {what}",
    "I cannot work that out for certain from what stands here, so I would rather not name a figure.": "Das kann ich aus dem, was hier steht, nicht sicher ausrechnen. Deshalb nenne ich lieber keine Zahl.",
    "That tab is closed.": "Dieser Tab ist geschlossen.",
    "The page did not answer.": "Die Seite hat nicht geantwortet.",
    "Passwords, codes and card numbers you type yourself.":
        "Passwörter, Codes und Kartennummern tippst du selbst ein.",
    "The browser does not let extensions into this page.": "Der Browser lässt keine Erweiterung in diese Seite.",
    "Nothing can be typed there right now.": "Dort lässt sich gerade nichts eintippen.",
    "Nothing can be typed there.": "Dort lässt sich nichts eintippen.",
    "That is switched off on the page right now.": "Das ist auf der Seite gerade abgeschaltet.",
    "The page did not take the text.": "Die Seite hat den Text nicht angenommen.",
    "There is no such address.": "Diese Adresse gibt es nicht.",
    "There is no page before this one.": "Vor dieser Seite gibt es keine.",
    "There is no page after this one.": "Nach dieser Seite gibt es keine.",
    "The page could not be loaded again.": "Die Seite konnte nicht neu geladen werden.",
    "Something lies over it.": "Etwas liegt darüber.",
    # the pair, the damaged copies
    "The key for the browser extension cannot be written: {error}":
        "Der Schlüssel für die Browser-Erweiterung lässt sich nicht schreiben: {error}",
    "A damaged copy of Recall's memory could not be deleted: another program uses it.":
        "Eine beschädigte Kopie von Recalls Gedächtnis ließ sich nicht löschen: Ein anderes Programm benutzt "
        "sie.",
    # recall_agent.py
    "Looking through what you have read …": "Ich sehe nach, was du gelesen hast …",
    "Searching: {words}": "Suche: {words}",
    "Reading {n} places …": "Ich lese {n} Stellen …",
    "Reading 1 place …": "Ich lese 1 Stelle …",
    "Nothing yet, trying other words …": "Noch nicht dabei, ich versuche es mit anderen Wörtern …",
    "Reading the page again …": "Ich lese die Seite noch einmal …",
    # pc_open.py, pc_commands.py, pc_windows.py
    "{name} runs with higher rights. Windows lets no other program operate it.":
        "{name} läuft mit höheren Rechten. Dort lässt Windows kein anderes Programm ran.",
    "That needs two open windows.": "Dafür braucht es zwei offene Fenster.",
    "{n} windows are side by side.": "{n} Fenster liegen nebeneinander.",
    "{n} windows of {name} are side by side.": "{n} Fenster von {name} liegen nebeneinander.",
    "Only one window of it is open.": "Davon ist nur ein Fenster offen.",
    "{name} opens only one window.": "{name} gibt es nur in einem Fenster.",
    "{a} and {b} are side by side.": "{a} und {b} stehen nebeneinander.",
    "On Wayland a program may not reach other windows; this needs an X11 session.":
        "Unter Wayland kommt ein Programm nicht an andere Fenster heran; dafür braucht es eine X11-Sitzung.",
    "This needs the programs wmctrl and xdotool.": "Dafür braucht es die Programme wmctrl und xdotool.",
    "The computer is locked.": "Der Computer ist gesperrt.",
    "{name} opened.": "{name} geöffnet.",
    "“{name}” can change something on this computer. Really start it?":
        "„{name}“ kann an diesem Computer etwas verändern. Wirklich starten?",
    "“{name}” is a program or script. Really run it?": "„{name}“ ist ein Programm oder Skript. Wirklich ausführen?",
    "Searching: {name}.": "Suche: {name}.",
    "{what} on {site}": "{what} auf {site}",
    "no browser": "kein Browser",
    "That window is no longer open.": "Das Fenster ist nicht mehr offen.",
    "{name} could not be opened: {err}": "{name} ließ sich nicht öffnen: {err}",
    "{name} is starting.": "{name} startet.",
    "{name} is in front.": "{name} ist vorne.",
    "Drive {letter}": "Laufwerk {letter}",
    "Settings: {page}": "Einstellungen: {page}",
    "{name} did not come to the front.": "{name} kam nicht nach vorne.",
    "Something may still be running in “{name}”. Close it anyway?":
        "In „{name}“ läuft vielleicht noch etwas. Trotzdem schließen?",
    "{name} is still open.": "{name} ist noch offen.",
    "New tab.": "Neuer Tab.",
    "Tab closed.": "Tab geschlossen.",
    "Tab is back.": "Tab ist wieder da.",
    "Next tab.": "Nächster Tab.",
    "Previous tab.": "Voriger Tab.",
    "Tab {n}.": "Tab {n}.",
    "Page reloaded.": "Seite neu geladen.",
    "One page back.": "Eine Seite zurück.",
    "One page forward.": "Eine Seite vor.",
    "Larger.": "Größer.",
    "Smaller.": "Kleiner.",
    "Normal size.": "Normale Größe.",
    "Volume {n} percent.": "Lautstärke {n} Prozent.",
    "Playing.": "Läuft.",
    "Next one.": "Nächstes.",
    "Previous one.": "Voriges.",
    "{keys} pressed.": "{keys} gedrückt.",
    "Copied.": "Kopiert.",
    "Cut out.": "Ausgeschnitten.",
    "Pasted.": "Eingefügt.",
    "Everything is marked.": "Alles markiert.",
    "Undone.": "Rückgängig gemacht.",
    "Done again.": "Wiederholt.",
    "Full screen.": "Vollbild.",
    "Nothing is marked.": "Es ist nichts markiert.",
    "{name} asks where to save it.": "{name} fragt, wohin gespeichert werden soll.",
    "Open: {names}.": "Offen: {names}.",
    "There is no window in front.": "Es ist kein Fenster vorne.",
    "Several things fit: {names}. Which one?": "Mehreres passt: {names}. Was davon?",
    "{name} is not open.": "{name} ist nicht offen.",
    "{name} closed.": "{name} geschlossen.",
    "{name} asks something before it closes.": "{name} fragt noch etwas, bevor es schließt.",
    "{name} is out of the way.": "{name} ist aus dem Weg.",
    "{name} fills the screen.": "{name} füllt den Bildschirm.",
    "The desktop is free.": "Der Desktop ist frei.",
    "Scrolled back.": "Zurückgescrollt.",
    "Scrolled.": "Gescrollt.",
    "I cannot reach the volume here.": "An die Lautstärke komme ich hier nicht heran.",
    "Volume as before.": "Lautstärke wie vorher.",
    "Sound off.": "Ton aus.",
    "Sound on.": "Ton an.",
    "Nothing is playing.": "Es läuft gerade nichts.",
    "There is nothing to play.": "Es gibt nichts zum Abspielen.",
    "Written.": "Geschrieben.",
    "The window is on the clipboard.": "Das Fenster liegt in der Zwischenablage.",
    "Mark the part you want.": "Markiere den Bereich.",
    "Screenshot saved under Pictures, Screenshots.": "Screenshot liegt unter Bilder, Screenshots.",
    "No screenshot arrived in the folder Screenshots.": "Im Ordner Screenshots kam kein Bild an.",
    "{n} times {name}": "{n} mal {name}",
    "It is {time}.": "Es ist {time} Uhr.",
    "This computer has no battery.": "Dieser Computer hat keinen Akku.",
    "The battery is at {n} percent and charging.": "Der Akku steht bei {n} Prozent und lädt.",
    "The battery is at {n} percent.": "Der Akku steht bei {n} Prozent.",
    "{name} took no keys.": "{name} nahm keine Tasten an.",
    "I did not find “{words}”.": "„{words}“ habe ich nicht gefunden.",
    "Back at {name}.": "Zurück bei {name}.",
    "{name} is back.": "{name} ist wieder da.",
    "{name} has its normal size.": "{name} hat wieder die normale Größe.",
    "{name} moved.": "{name} verschoben.",
    "There is only one screen.": "Es gibt nur einen Bildschirm.",
    "That did not work.": "Das hat nicht geklappt.",
    "No browser is open.": "Es ist kein Browser offen.",
    "At the top.": "Ganz oben.",
    "At the end.": "Ganz unten.",
    "The text did not arrive.": "Der Text kam nicht an.",
    "Window switched.": "Fenster gewechselt.",
    "These are all windows.": "Das sind alle Fenster.",
    "Start menu.": "Startmenü.",
    "No window is open.": "Es ist kein Fenster offen.",
    "That did not work: {err}": "Das hat nicht geklappt: {err}",
    "Closed again.": "Wieder geschlossen.",
    "{name} has {n} windows open: {names}. Which one?": "{name} hat {n} Fenster offen: {names}. Welches?",
    "The windows are back.": "Die Fenster sind wieder da.",
    "This is the end of the page.": "Hier ist die Seite zu Ende.",
    "This is the top of the page.": "Hier ist der Anfang der Seite.",
    # found in a review
    "That does not work in {name}.": "Das geht in {name} nicht.",
    "Searching for “{words}” here.": "Suche hier nach „{words}“.",
    "Windows takes {keys} only from the keyboard itself.": "{keys} nimmt Windows nur von der Tastatur selbst an.",
    # asked before it is done
    "One moment …": "Einen Moment …",
    "Close the tab “{title}” in the browser?": "Den Tab „{title}“ im Browser schließen?",
    "The clipboard holds {n} lines. Pasted here, they run as commands. Paste them?":
        "In der Zwischenablage stehen {n} Zeilen. Hier eingefügt laufen sie als Befehle. Trotzdem einfügen?",
    # pc_agent.py, pc_guard.py, win_controls.py
    "Controlling programs works on Windows only for now.": "Programme bedienen geht vorerst nur unter Windows.",
    "The program does not answer right now.": "Das Programm antwortet gerade nicht.",
    "That window is no longer there.": "Das Fenster ist nicht mehr da.",
    "That control is no longer there.": "Dieses Element ist nicht mehr da.",
    "The window changed meanwhile.": "Das Fenster hat sich inzwischen geändert.",
    "“{name}” cannot be used right now.": "„{name}“ lässt sich gerade nicht benutzen.",
    "“{name}” cannot be pressed without the mouse.": "„{name}“ lässt sich ohne Maus nicht drücken.",
    "“{name}” is not on the screen.": "„{name}“ ist nicht auf dem Bildschirm.",
    "The window is no longer in front.": "Das Fenster ist nicht mehr vorn.",
    "Another window covers “{name}”.": "Ein anderes Fenster verdeckt „{name}“.",
    "The program did not take that.": "Das Programm hat das nicht angenommen.",
    "A password field stays with you.": "Passwortfelder füllst du selbst aus.",
    "“{name}” cannot be written to.": "In „{name}“ kann man nichts schreiben.",
    "That cannot be scrolled to.": "Dorthin lässt sich nicht scrollen.",
    "“{name}” does not show its entries.": "„{name}“ zeigt seine Einträge nicht.",
    "There is no “{option}” there. There are: {names}": "„{option}“ gibt es dort nicht. Es gibt: {names}",
    "That did not work out: {why}": "Das hat nicht geklappt: {why}",
    "I stopped: it took longer than three minutes.": "Ich habe aufgehört: Es hat länger als drei Minuten gedauert.",
    "Opening {name}": "Öffne {name}",
    "Searching: {name}": "Suche: {name}",
    "Going to “{name}”": "Gehe zu „{name}“",
    "Typing into “{name}”": "Schreibe in „{name}“",
    "Choosing “{entry}” in “{name}”": "Wähle „{entry}“ in „{name}“",
    "I found no way to do it.": "Ich habe keinen Weg gefunden.",
    "You took over, so I stopped.": "Du hast übernommen, deshalb habe ich aufgehört.",
    "Nothing was said.": "Es wurde nichts gesagt.",
    "Recall is switched off, so I do not know what you saw before. You can switch it on in the settings.":
        "Recall ist aus, deshalb weiß ich nicht, was du früher gesehen hast. Du kannst es in den Einstellungen "
        "einschalten.",
    "No window is open in front of you.": "Vor dir ist kein Fenster offen.",
    "Reading “{title}”": "Lese „{title}“",
    "Nothing in this window can be read.": "In diesem Fenster lässt sich nichts lesen.",
    "It took too many steps.": "Es waren zu viele Schritte.",
    "Click “{name}” in {where}": "„{name}“ anklicken in {where}",
    "Clicking “{name}”": "Klicke „{name}“",
    "Type into “{name}”: {words}": "In „{name}“ schreiben: {words}",
    "Press {keys} in {where}": "{keys} drücken in {where}",
    "Pressing {keys}": "Drücke {keys}",
    "I got this far and stop here.": "Bis hierhin bin ich gekommen, weiter gehe ich nicht.",
    "That took too long.": "Das hat zu lange gedauert.",
    "Scrolling": "Scrolle",
    "Going back": "Gehe zurück",
    "Waiting a moment": "Warte kurz",
    "The next step would be {name}.": "Der nächste Schritt wäre {name}.",
    "All right, I leave that.": "In Ordnung, ich lasse es.",
    "What exactly should I do?": "Was genau soll ich tun?",
    "This page first wants to know whether a person is there. Answer that yourself, then say “go on”.":
        "Diese Seite will zuerst wissen, ob ein Mensch davor sitzt. Beantworte das selbst und sag dann „mach weiter“.",
    "(Found on {host}, not on {site}.)": "(Gefunden auf {host}, nicht auf {site}.)",
    "The page wants to know whether a person is there: only you can answer that.":
        "Die Seite will wissen, ob ein Mensch davor sitzt: Das kannst nur du beantworten.",
    "Done.": "Erledigt.",
    "Done for all {n}: {names}.": "Erledigt, bei allen {n}: {names}.",
    "{n} had it already: {names}.": "Bei {n} war es schon so: {names}.",
    "{at} of {all}: {name}": "{at} von {all}: {name}",
    "This window has no text, and the model cannot see pictures.":
        "Dieses Fenster hat keinen Text, und das Modell kann keine Bilder sehen.",
    "I did what I could, but the screen does not show that it is finished: {missing}":
        "Ich habe getan, was ging, aber am Bildschirm ist nicht zu sehen, dass es fertig ist: {missing}",
    "I did what I could. The screen does not say whether it worked, so please have a quick look.":
        "Ich habe getan, was ging. Am Bildschirm steht nicht, ob es geklappt hat. Schau bitte kurz nach.",
    "I went round in circles.": "Ich habe mich im Kreis gedreht.",
    "Send this?": "Abschicken?",
    "This reaches somebody else.": "Das geht an jemand anderen.",
    "Publish this?": "Veröffentlichen?",
    "Others can see it afterwards.": "Andere können es danach sehen.",
    "Start this call?": "Anrufen?",
    "This calls somebody.": "Damit wird jemand angerufen.",
    "Delete this?": "Löschen?",
    "Something is deleted.": "Dabei wird etwas gelöscht.",
    "Uninstall this?": "Deinstallieren?",
    "A program is removed.": "Ein Programm wird entfernt.",
    "Sign out?": "Abmelden?",
    "You are signed out.": "Du wirst abgemeldet.",
    "Shut down or restart?": "Ausschalten oder neu starten?",
    "Programs are closed for it.": "Dafür werden Programme geschlossen.",
    "Format this drive?": "Dieses Laufwerk formatieren?",
    "Everything on it is lost.": "Alles darauf geht verloren.",
    "Replace what is there?": "Vorhandenes ersetzen?",
    "What was there before is lost.": "Was vorher da war, geht verloren.",
    "Close without saving?": "Ohne Speichern schließen?",
    "Changes that are not saved are lost.": "Nicht gespeicherte Änderungen gehen verloren.",
    "Agree to this?": "Zustimmen?",
    "This is an agreement in your name.": "Damit stimmst du etwas zu.",
    "Share this?": "Teilen?",
    "Others get access to it.": "Andere bekommen Zugriff darauf.",
    "Allow this?": "Erlauben?",
    "This gives a permission.": "Damit wird eine Berechtigung erteilt.",
    "Install this?": "Installieren?",
    "Something new gets onto this computer.": "Damit kommt etwas Neues auf diesen Rechner.",
    "Run this command?": "Diesen Befehl ausführen?",
    "Commands can change anything on this computer.": "Befehle können alles auf diesem Rechner ändern.",
    "Put this into the basket?": "In den Warenkorb legen?",
    "Nothing is bought by it.": "Gekauft wird damit noch nichts.",
    "Create an account?": "Ein Konto anlegen?",
    "This signs you up somewhere.": "Damit wirst du irgendwo angemeldet.",
    "Subscribe to this?": "Abonnieren?",
    "This is done in your name.": "Das geschieht in deinem Namen.",
    "Make this binding?": "Verbindlich zusagen?",
    "You said not yet: this step stays with you.": "Du hast gesagt: noch nicht. Diesen Schritt machst du selbst.",
    "This is a commitment to somebody.": "Damit sagst du jemandem etwas zu.",
    "Print this?": "Drucken?",
    "The printer starts.": "Der Drucker legt los.",
    "Do this step?": "Diesen Schritt machen?",
    "The control says nothing about what it does.": "Das Element verrät nicht, was es tut.",
    "It may not be possible to take it back.": "Vielleicht lässt es sich nicht rückgängig machen.",
    "Buying, ordering and paying stay with you.": "Kaufen, Bestellen und Bezahlen machst du selbst.",
    "Banking and wallets stay with you.": "Bankgeschäfte machst du selbst.",
    "Passwords, PINs and card numbers stay with you.": "Passwörter, PINs und Kartennummern gibst du selbst ein.",
    "Turning off protection stays with you.": "Schutzfunktionen schaltest du selbst ab.",
    "Windows asks for administrator rights here: that stays with you.":
        "Windows fragt hier nach Administratorrechten: Das machst du selbst.",
    # asked before a step of the PC control
    "Sign in?": "Anmelden?",
    "You are signed in there afterwards.": "Danach bist du dort angemeldet.",
    "The local model gave no usable answer.": "Das lokale Modell hat keine brauchbare Antwort gegeben.",
    "“{title}” does not come to the front.": "„{title}“ kommt nicht nach vorn.",
    "Never tell me passwords or codes: type them in yourself.":
        "Sag mir nie Passwörter oder Codes: Gib sie selbst ein.",
    "That entry is called “{name}”: it has to be chosen by its full name.":
        "Der Eintrag heißt „{name}“: Er muss mit vollem Namen gewählt werden.",
    "(and press Enter)": "(und Eingabetaste drücken)",
    "[{n} more characters]": "[{n} weitere Zeichen]",
    "The model answered with error {code}.": "Das Modell hat mit Fehler {code} geantwortet.",
    # what a button works on
    "Selected there: {names}": "Ausgewählt ist dort: {names}",
    # the window with what was read (recall_ui.py)
    "Yesterday": "Gestern",
    "{n} min": "{n} Min.",
    "{n} h": "{n} Std.",
    "Search in what you read, or a site: heise.de": "In Gelesenem suchen, auch mit Website: heise.de",
    "Show all sites again": "Wieder alle Websites zeigen",
    "Only {site}": "Nur {site}",
    "Delete this page": "Diese Seite löschen",
    "Everything": "Alles",
    "Last 7 days": "Letzte 7 Tage",
    "Recall is switched off": "Recall ist aus",
    "That did not work": "Das hat nicht geklappt",
    "Nothing found": "Nichts gefunden",
    "Nothing you read fits. Fewer or other words often help; Recall also finds other forms of a word.":
        "Nichts Gelesenes passt dazu. Weniger oder andere Wörter helfen oft; andere Formen eines Wortes findet Recall von selbst.",
    "Nothing read yet": "Noch nichts gelesen",
    "What you read in the browser from now on is found again here. ":
        "Was du ab jetzt im Browser liest, findest du hier wieder. ",
    "{n} pages": "{n} Seiten",
    "{n} passages": "{n} Stellen",
    "Open page": "Seite öffnen",
    # the steps of a task (step_trail.py)
    "1 step": "1 Schritt",
    "{n} steps": "{n} Schritte",
    "stopped": "angehalten",
    "Yes, do it": "Ja, mach das",
    "Brepper keeps out of this program or site.": "Von diesem Programm oder dieser Seite lässt Brepper die Finger.",
    "Type or speak …": "Tippen oder sprechen …",
    "Enter sends, Shift+Enter begins a new line.": "Enter sendet, Umschalt+Enter beginnt eine neue Zeile.",
    # track eins: "Do it" as one feature (assist_ui.py, do_settings.py, pc_picture.py)
    "Recall & Do it": "Recall & Mach es",
    "Finds again what you read on the web: you ask, and Brepper opens the page at the passage. What you read stays on this "
    "computer.":
        "Findet wieder, was du im Netz gelesen hast: Du fragst, und Brepper öffnet die Seite an der Stelle. Was du liest, bleibt "
        "auf diesem Rechner.",
    "Recall reads along in the browser": "Recall liest im Browser mit",
    "What it reads …": "Was es liest …",
    "Say what this computer should do, and Brepper opens, clicks and types it for you: \"Open the calculator\", \"louder\", "
    "\"write a shopping list in the editor\". Or ask \"Show me where …\" and \"Show me how …\": then it marks the place on the "
    "screen, and you click.":
        "Sag, was der Rechner tun soll, und Brepper öffnet, klickt und tippt es für dich: „Öffne den Taschenrechner“, „lauter“, "
        "„schreib im Editor eine Einkaufsliste“. Oder frag „Zeig mir, wo …“ und „Zeig mir, wie …“: Dann markiert es die Stelle "
        "auf dem Bildschirm, und du klickst.",
    "Brepper may open, click and type": "Brepper darf öffnen, klicken und tippen",
    "Do it is not on your circle yet.": "„Mach es“ liegt noch nicht in deinem Kreis.",
    "Key for it:": "Taste dafür:",
    "Hold it, say the task, let go. Pressed again, it stops.":
        "Halten, die Aufgabe sagen, loslassen. Noch einmal gedrückt hört es auf.",
    "Keep out of:": "Finger weg von:",
    "Signal, diary.example": "Signal, tagebuch.example",
    "Password managers and online banking are always left alone.": "Passwort-Manager und Online-Banking sind immer tabu.",
    "The model may look at a picture of the window": "Das Modell darf ein Bild des Fensters ansehen",
    "Ask your bot for your name, address or phone": "Deinen Bot nach Name, Adresse oder Telefon fragen",
    "Tell the speech recognition on the internet what the buttons on the screen are called": "Der Spracherkennung im Internet sagen, wie die Knöpfe auf dem Bildschirm heißen",
    "It then hears unusual names better. Never from banking, messages or private windows.": "Dann versteht sie ungewöhnliche Namen besser. Nie aus Bank, Nachrichten oder privaten Fenstern.",
    "It never buys, pays or types a password. Press Esc, in whatever program you are, and it stops.":
        "Es kauft und bezahlt nie und tippt nie ein Passwort. Drück Esc, egal in welchem Programm du gerade bist, und es hört auf.",
    "Details": "Details",
    "Keep the steps of each task, to find faults": "Die Schritte jeder Aufgabe aufheben, um Fehler zu finden",
    "Ready for short commands like \"louder\". For longer tasks it needs a model: see \"Where does the thinking "
    "happen?\" below.":
        "Bereit für kurze Befehle wie „lauter“. Für längere Aufgaben braucht es ein Modell: siehe unten "
        "„Wo wird nachgedacht?“.",
    "Ready for short commands. Looking for the model …": "Bereit für kurze Befehle. Suche das Modell …",
    "Load it again": "Noch einmal laden",
    "Hide the steps": "Schritte ausblenden",
    "Connected: {browser}.": "Verbunden: {browser}.",
    "Recall reads through it, and Do it works in pages with it. Load it once:":
        "Damit liest Recall mit, und „Mach es“ arbeitet in Webseiten. Lade sie einmal:",
    "{part} is switched off. Switch it on under Settings > Recall & Do it.":
        "{part} ist ausgeschaltet. Du schaltest das unter Einstellungen > Recall & Mach es ein.",
    "Finds again what you read on the web: ask \"Where did I read that about …?\" and the page opens at the passage. Switch it on "
    "under Recall & Do it.":
        "Findet wieder, was du im Netz gelesen hast: Frag „Wo habe ich das über … gelesen?“, und die Seite öffnet sich an der "
        "Stelle. Einschalten unter Recall & Mach es.",
    "Does what you say on this computer: \"Open the calculator\", \"louder\", \"search YouTube for …\". It asks before it sends "
    "or deletes. Press Esc, and it stops. Switch it on under Recall & Do it.":
        "Tut auf diesem Rechner, was du sagst: „Öffne den Taschenrechner“, „lauter“, „such auf YouTube nach …“. Bevor es etwas "
        "sendet oder löscht, fragt es. Drück Esc, und es hört auf. Einschalten unter Recall & Mach es.",
    "Switched on, it finds again what you read on the web: ask \"Where did I read that?\", and the page opens at the passage. "
    "Settings > Recall & Do it. What you read stays on this computer.":
        "Eingeschaltet findet es wieder, was du im Netz gelesen hast: Frag „Wo habe ich das gelesen?“, und die Seite öffnet sich "
        "an der Stelle. Einstellungen > Recall & Mach es. Was du liest, bleibt auf diesem Rechner.",
    "Recall is switched off. Turn it on under Settings → Recall & Do it.":
        "Recall ist ausgeschaltet. Einschalten kannst du es unter Einstellungen → Recall & Mach es.",
    "The model at {host} is not in your own network. Recall and Do it only use a local model, unless you allow it in the "
    "settings.":
        "Das Modell auf {host} liegt nicht in deinem eigenen Netz. Recall und „Mach es“ nutzen nur ein lokales Modell, außer du "
        "erlaubst es in den Einstellungen.",
    "Brepper keeps out of {name}, so I did not look. That is set under Settings > Recall & Do it.":
        "Von {name} lässt Brepper die Finger, ich habe also nicht hineingesehen. Das steht so unter Einstellungen > Recall & Mach es.",
    "Gemma 4 12B — QAT Q4_0 (7 GB, better but slower answers in Recall, needs a GPU with 10 GB)":
        "Gemma 4 12B — QAT Q4_0 (7 GB, bessere, aber langsamere Antworten in Recall, braucht eine GPU mit 10 GB)",
    "Switch on Do it?": "„Mach es“ einschalten?",
    "This part is a beta: you use it at your own risk and without warranty. Check what matters.":
        "Dieser Teil ist Beta: Du benutzt ihn auf eigene Gefahr und ohne Gewähr. Prüfe, was wichtig ist.",
    "Brepper then opens programs and pages, clicks and types for you, in the window you are in. It asks before it sends, deletes "
    "or the like. It never buys, pays or types a password.\n\nPress Esc, and it stops. Have an eye on it: a "
    "model can be wrong.":
        "Brepper öffnet dann Programme und Seiten, klickt und tippt für dich, in dem Fenster, in dem du gerade bist. Bevor es "
        "etwas sendet, löscht oder Ähnliches, fragt es dich. Es kauft und bezahlt nie und tippt nie ein Passwort.\n\nDrück Esc, "
        "und es hört auf. Behalte es im Blick: Ein Modell kann sich irren.",
    "Dexter (optional): a second model that moves the mouse by itself. Leave it empty unless you installed it as the guide says: "
    "{url}":
        "Dexter (freiwillig): ein zweites Modell, das die Maus selbst führt. Lass es leer, außer du hast es nach der Anleitung "
        "installiert: {url}",
    "Without Dexter: the model finds the place to click by itself.": "Ohne Dexter: Das Modell findet die Stelle zum Klicken selbst.",
    "Dexter's Python was not found: check its path in the settings.":
        "Das Python von Dexter wurde nicht gefunden: Prüf den Pfad in den Einstellungen.",
    "Start it when a task comes, stop it after 10 minutes": "Bei einer Aufgabe starten, nach 10 Minuten beenden",
    "Brepper keeps out of {name}.": "Von {name} lässt Brepper die Finger.",
    "For this I would have to look at a picture of the window. Settings > Recall & Do it lets me.":
        "Dafür müsste ich ein Bild des Fensters ansehen. Das erlaubst du unter Einstellungen > Recall & Mach es.",
    "For this the model has to look at pictures, and this one cannot.": "Dafür muss das Modell Bilder ansehen, und dieses kann das nicht.",
    "Moving the mouse there works on Windows and on Linux with X11 for now.":
        "Die Maus bewegen geht vorerst unter Windows und unter Linux mit X11.",
    "The mouse did not get any further there.": "Mit der Maus kam ich dort nicht weiter.",
    "Clicking there": "Klicke dort",
    "Drawing with the mouse": "Ziehe mit der Maus",
    "Hold the mouse button and move it in {where}": "Mit gedrückter Maustaste ziehen in {where}",
    "Drag “{what}” onto “{onto}” in {where}": "„{what}“ auf „{onto}“ ziehen in {where}",
    "Dragging “{what}” onto “{onto}”": "Ziehe „{what}“ auf „{onto}“",
    "I did the steps, but I cannot see for sure that it worked. Please have a look.":
        "Die Schritte sind gemacht, aber ich sehe nicht sicher, dass es geklappt hat. Schau bitte kurz nach.",
    "Sent to {who}: “{words}”. The window itself does not show it, so please have a quick look.":
        "Abgeschickt an {who}: „{words}“. Das Fenster selbst zeigt es nicht an, schau bitte kurz nach.",
    "Sent: “{words}”. The window itself does not show it, so please have a quick look.":
        "Abgeschickt: „{words}“. Das Fenster selbst zeigt es nicht an, schau bitte kurz nach.",
    "Asking your bot": "Frage deinen Bot",
    # track recall: notes on pages, how long a page was read
    "Your note": "Deine Notiz",
    "A small sign at the edge of pages I made a note on": "Ein kleines Zeichen am Rand von Seiten, zu denen ich eine Notiz habe",
    "about {n} min": "etwa {n} Min.",
    "There is nothing in this note.": "In dieser Notiz steht nichts.",
    "Without a page": "Ohne Seite",
    "This note belongs to no page.": "Zu dieser Notiz gehört keine Seite.",
    "Notes": "Notizen",
    "one note": "eine Notiz",
    "{n} notes": "{n} Notizen",
    "Only what you noted yourself": "Nur, was du dir selbst notiert hast",
    "and {n} more": "und {n} weitere",
    "Add a note …": "Notiz dazu …",
    "Change …": "Ändern …",
    "Your note:": "Deine Notiz:",
    "The note could not be kept: {err}": "Die Notiz ließ sich nicht speichern: {err}",
    "Save notes …": "Notizen speichern …",
    "All your notes as a file, to read or for another program": "Alle deine Notizen als Datei, zum Lesen oder für ein anderes Programm",
    "My notes": "Meine Notizen",
    "Could not write the file: {err}": "Die Datei ließ sich nicht schreiben: {err}",
    "No notes yet": "Noch keine Notizen",
    "Say \"Note:\" and your thought while a page is open. Recall keeps it with the page and the place you were at, and finds it again.":
        "Sag „Notiz:“ und deinen Gedanken, während eine Seite offen ist. Recall merkt ihn sich mit der Seite und der Stelle, an der "
        "du warst, und findet ihn wieder.",
    "None of your notes fits.": "Keine deiner Notizen passt.",
    "This note …": "Diese Notiz …",
    "Delete this note …": "Diese Notiz löschen …",
    "Delete this note? This cannot be undone.": "Diese Notiz löschen? Das lässt sich nicht rückgängig machen.",
    "Your own notes stay.": "Deine eigenen Notizen bleiben.",
    "Forget …": "Vergessen …",
    "Remember ways that worked": "Sich Wege merken, die geklappt haben",
    "What was clicked, on this computer only. Never what was typed.": "Was angeklickt wurde, nur auf diesem Rechner. Nie, was getippt wurde.",
    "Show them …": "Ansehen …",
    "Ways that worked": "Wege, die geklappt haben",
    "The next time you ask for something like it, Brepper tries this way first. What you typed is never kept.":
        "Fragst du wieder etwas Ähnliches, versucht Brepper zuerst diesen Weg. Was du getippt hast, wird nie behalten.",
    "Nothing remembered yet.": "Noch nichts gemerkt.",
    "Forget this one": "Diesen vergessen",
    "Forget all of them": "Alle vergessen",
    "what you named": "was du genannt hast",
    "worked once": "einmal geklappt",
    "worked {n} times": "{n}-mal geklappt",
    "What is kept …": "Was gespeichert ist …",
    "What Recall remembers, a pause, forgetting a time or a site": "Was Recall sich merkt, eine Pause, eine Zeit oder eine Website vergessen",
    "What Recall remembers": "Was Recall sich merkt",
    "Pause for an hour": "Eine Stunde Pause",
    "Kept": "Gespeichert",
    "pages": "Seiten",
    "sites": "Websites",
    "notes of yours": "Notizen von dir",
    "on the drive": "auf der Festplatte",
    "Forget": "Vergessen",
    "The last 7 days": "Die letzten 7 Tage",
    "A site …": "Eine Website …",
    "Everything …": "Alles …",
    "My own notes of that time as well": "Auch meine eigenen Notizen dazu",
    "Never read": "Wird nie gelesen",
    "Recall is paused": "Recall macht Pause",
    "Until {time}. It goes on by itself.": "Bis {time} Uhr. Danach geht es von selbst weiter.",
    "Until you go on in the settings.": "Bis du es in den Einstellungen wieder einschaltest.",
    "What you read in the browser. The memory lies on this computer.": "Was du im Browser liest. Das Gedächtnis liegt auf diesem Computer.",
    "Nothing of it leaves it.": "Nichts davon verlässt ihn.",
    "For an answer the passages that fit go to the cloud model you chose, your own notes never.":
        "Für eine Antwort gehen die passenden Textstellen an das Cloud-Modell, das du gewählt hast, deine Notizen nie.",
    "{n} MB": "{n} MB",
    "{n} GB": "{n} GB",
    "Since {date}.": "Seit dem {date}.",
    "{n} texts you typed yourself.": "{n} Texte hast du selbst getippt.",
    "Kept for good.": "Bleibt für immer.",
    "Deleted by itself after {n} days.": "Wird nach {n} Tagen von selbst gelöscht.",
    "private windows": "private Fenster",
    "passwords and card numbers": "Passwörter und Kartennummern",
    "Your own list: {sites}": "Deine eigene Liste: {sites}",
    "Windows does not encrypt this drive. Whoever gets hold of the computer could read the file. You can change that in Windows: "
    "Settings > Privacy & security > Device encryption.":
        "Windows verschlüsselt dieses Laufwerk nicht. Wer den Computer in die Hand bekommt, könnte die Datei lesen. Das kannst du in "
        "Windows ändern: Einstellungen > Datenschutz und Sicherheit > Geräteverschlüsselung.",
    "Windows encrypts this drive: without your sign-in nobody can read the file.":
        "Windows verschlüsselt dieses Laufwerk: Ohne deine Anmeldung kann niemand die Datei lesen.",
    "Which site? (e.g. example.com)": "Welche Website? (z. B. example.com)",
    "Delete what Recall read in the last hour?": "Löschen, was Recall in der letzten Stunde gelesen hat?",
    "Delete what Recall read today?": "Löschen, was Recall heute gelesen hat?",
    "Delete what Recall read in the last 7 days?": "Löschen, was Recall in den letzten 7 Tagen gelesen hat?",
    "Delete what Recall read on {site}?": "Löschen, was Recall auf {site} gelesen hat?",
    "Delete everything Recall ever read?": "Alles löschen, was Recall je gelesen hat?",
    "Your own notes go too: {n}.": "Auch deine eigenen Notizen gehen dann: {n}.",
    "Your own notes of it go too.": "Deine eigenen Notizen dazu gehen mit.",
    "This cannot be undone.": "Das lässt sich nicht rückgängig machen.",
    "Deleted: {n} texts.": "Gelöscht: {n} Textstellen.",
    "And {n}.": "Und {n}.",
    "There was nothing of it.": "Davon war nichts da.",
    "Delete everything Recall ever read, your own notes too, and the conversations with Recall? This cannot be undone.":
        "Alles löschen, was Recall je gelesen hat, auch deine eigenen Notizen und die Gespräche mit Recall? Das lässt sich nicht "
        "rückgängig machen.",
    # track gespraech: the live session (live_ui.py, live_desk.py, live_session.py, live_notes.py, speech_out.py)
    "The microphone is then open as long as Brepper runs, and a sign on the screen shows it. What is said without the name "
    "\"Brepper\" is gone again after fifteen seconds at the latest: not saved, not logged, not sent anywhere. Only \"stop\" while it works and your answer to a question "
    "of Brepper's count without it. But everybody in the room is heard. Tell them, "
    "or leave this off: listening in on what others say in private can be a crime (in Germany § 201 of the Criminal Code).":
        "Das Mikrofon ist dann offen, solange Brepper läuft, und ein Zeichen auf dem Bildschirm zeigt das. Was ohne den Namen "
        "„Brepper“ gesagt wird, ist nach spätestens fünfzehn Sekunden wieder weg: nicht gespeichert, nicht protokolliert, nirgendwohin geschickt. Nur "
        "„Stopp“, während es arbeitet, und deine Antwort auf eine Frage von Brepper gelten auch ohne ihn. Trotzdem wird "
        "jeder im Raum gehört. Sag es den anderen oder lass es aus: Fremde Gespräche heimlich abzuhören kann strafbar sein "
        "(§ 201 StGB).",
    "The microphone is open as long as Brepper runs, and the sign shows it, as with the name. Every sentence near it is turned into words on this "
    "computer. If one sounds like an order or a question to a computer, a model on this computer or in your own network judges that one "
    "sentence. Everything else is forgotten at once. While another program uses the microphone (a call), only the name counts.\n\n"
    "It will be wrong now and then: something said to somebody else, or on television, can open a page or a program. What changes, closes, "
    "writes or sends something waits for your yes, unless you spoke to it just before. When it was wrong, say \"No, that was not for you\": it takes it back where it can "
    "and is stricter for a while.\n\n"
    "Everybody in the room is heard. Tell them, or leave this off.":
        "Das Mikrofon ist offen, solange Brepper läuft, und das Zeichen zeigt das, wie beim Namen auch. Jeder Satz in der Nähe wird auf "
        "diesem Rechner in Worte verwandelt. Klingt einer nach einem Befehl oder einer Frage an einen Computer, beurteilt ein Modell auf "
        "diesem Rechner oder in deinem eigenen Netz diesen einen Satz. Alles andere wird sofort vergessen. Solange ein anderes Programm "
        "das Mikrofon benutzt (ein Anruf), zählt nur der Name.\n\n"
        "Es wird sich ab und zu irren: Etwas, das du zu jemand anderem sagst oder das im Fernsehen läuft, kann eine Seite oder ein "
        "Programm öffnen. Was etwas ändert, schließt, schreibt oder verschickt, wartet auf dein Ja, außer du hast gerade eben mit ihm gesprochen. Wenn es falsch lag, sag "
        "„Nein, das war nicht für dich“: Dann nimmt es das zurück, wo das geht, und ist eine Weile strenger.\n\n"
        "Jeder im Raum wird gehört. Sag es den anderen oder lass es aus.",
    "Brepper decides itself": "Brepper entscheidet selbst",
    "Shall Brepper also obey without hearing its name?": "Soll Brepper auch gehorchen, ohne seinen Namen zu hören?",
    "Only with the name": "Nur mit dem Namen",
    "What is said with the name: \"Brepper, …\"": "Was mit dem Namen gesagt wird: „Brepper, …“",
    "Brepper decides itself, also without the name (being tried out)": "Brepper entscheidet selbst, auch ohne den Namen (zum Ausprobieren)",
    "What counts:": "Was zählt:",
    "Call: waits for \"Brepper\"": "Anruf: wartet auf „Brepper“",
    "{name} uses the microphone. Until it is done, only what is said with the name \"Brepper\" counts.":
        "{name} benutzt das Mikrofon. Bis das vorbei ist, zählt nur, was mit dem Namen „Brepper“ gesagt wird.",
    "Another program": "Ein anderes Programm",
    "Listens for commands": "Hört auf Befehle",
    "Not for you": "Nicht für dich",
    "The microphone gives no sound": "Vom Mikrofon kommt kein Ton",
    "Taken back": "Zurückgenommen",
    "Not sure what this is for": "Nicht sicher, wofür das ist",
    "→ written": "→ geschrieben",
    "Always ready": "Immer bereit",
    "Shall Brepper listen for its name all the time?": "Soll Brepper die ganze Zeit auf seinen Namen hören?",
    "Everybody here knows: switch it on": "Alle hier wissen es: einschalten",
    "Leave it off": "Aus lassen",
    "As a note": "Als Notiz",
    "Write it": "Schreiben",
    "End the session (or right-click)": "Gespräch beenden (oder Rechtsklick)",
    "End the session": "Gespräch beenden",
    "Live session": "Gespräch",
    "Live session: start and end it in the tray menu or with a key": "Gespräch: im Menü neben der Uhr oder mit einer Taste an und aus",
    "Ends by itself:": "Endet von selbst:",
    "Always ready: listens for its name, \"Brepper, …\"": "Immer bereit: hört auf seinen Namen, „Brepper, …“",
    "Say results aloud, in one or two sentences": "Ergebnisse vorlesen, in ein bis zwei Sätzen",
    "Voice:": "Stimme:",
    "I wear a headset: I can also speak while Brepper speaks": "Ich trage ein Headset: Ich kann auch reden, während Brepper spricht",
    "Notes ({n}) …": "Notizen ({n}) …",
    "Download another voice ({mb} MB)": "Weitere Stimme laden ({mb} MB)",
    "Windows brings voices for its own language. Supertonic 3 speaks German and English, also on this computer. Its "
    "<a href=\"{link}\">licence</a> forbids harmful uses and asks you to say that the speech is made by a machine.":
        "Windows bringt Stimmen für seine eigene Sprache mit. Supertonic 3 spricht Deutsch und Englisch, ebenfalls auf diesem Rechner. "
        "Die <a href=\"{link}\">Lizenz</a> verbietet schädliche Zwecke und verlangt den Hinweis, dass eine Maschine spricht.",
    "Starting …": "Startet …",
    "Listening": "Hört zu",
    "Understanding …": "Versteht …",
    "Working …": "Arbeitet …",
    "Speaking": "Spricht",
    "Paused, microphone off": "Pause, Mikrofon aus",
    "You are dictating": "Du diktierst",
    "Ended, microphone off": "Beendet, Mikrofon aus",
    "→ Text": "→ Text",
    "→ Note": "→ Notiz",
    "→ Command": "→ Befehl",
    "→ Task": "→ Aufgabe",
    "→ Question": "→ Frage",
    "→ Recall": "→ Recall",
    "→ Stop": "→ Stopp",
    "→ Yes": "→ Ja",
    "→ No": "→ Nein",
    "Yes?": "Ja?",
    "→ Dictation": "→ Diktat",
    "→ not for me": "→ nicht für mich",
    "→ Ended": "→ Beendet",
    "Undo": "Rückgängig",
    "Click: pause. Right click: end. Drag: move.": "Klick: Pause. Rechtsklick: beenden. Ziehen: verschieben.",
    "Click: go on. Right click: end.": "Klick: weiter. Rechtsklick: beenden.",
    "Switch it on once and just talk. Brepper sorts by itself: what you dictate goes into the field, \"Note: …\" is "
    "kept with the page you are on, a command is carried out, a question is answered. What is meant for somebody "
    "else is left alone. Others in the room are heard too: tell them before you start it.":
        "Einmal einschalten und einfach reden. Brepper sortiert selbst: Diktiertes kommt ins Feld, „Notiz: …“ wird mit der Seite "
        "behalten, auf der du gerade bist, ein Befehl wird ausgeführt, eine Frage beantwortet. Was jemand anderem gilt, bleibt liegen. "
        "Auch andere im Raum werden gehört: Sag es ihnen, bevor du es startest.",
    "after {n} minutes without a word": "nach {n} Minuten ohne ein Wort",
    "fitting the language": "passend zur Sprache",
    "no voice on this computer yet": "noch keine Stimme auf diesem Rechner",
    "Waits for \"Brepper\"": "Wartet auf „Brepper“",
    "Ended: nothing was said for {n} minutes": "Beendet: {n} Minuten lang kein Wort",
    "Ended: the computer is locked": "Beendet: Der Rechner ist gesperrt",
    "Noted. I do not remind you.": "Notiert. Erinnern kann ich dich nicht.",
    "Noted.": "Notiert.",
    "No bot is set up to answer questions. Settings > Bot.": "Für Fragen ist noch kein Bot eingerichtet. Einstellungen > Bot.",
    "There is no open question.": "Es ist keine Frage offen.",
    "You said yes.": "Du hast Ja gesagt.",
    "You said no.": "Du hast Nein gesagt.",
    "That is a password field. Nothing is written there.": "Das ist ein Passwortfeld. Da schreibe ich nichts hinein.",
    "No text field is open. Click into one and say \"Write that\".": "Kein Textfeld offen. Klick in eins und sag „Schreib das rein“.",
    "Another window is in front now. Go back and say \"Write that\".":
        "Jetzt liegt ein anderes Fenster vorn. Geh zurück und sag „Schreib das rein“.",
    "In a terminal a new line would be Enter.": "Im Terminal wäre eine neue Zeile ein Enter.",
    "What should I note? Say \"Note:\" and then the note.": "Was soll ich notieren? Sag „Notiz:“ und dann die Notiz.",
    "Shall I? \"{words}\"": "Soll ich? „{words}“",
    "Nothing was done.": "Nichts gemacht.",
    "The live session needs the speech model on this computer (about {mb} MB). Download it under Settings > Speech recognition.":
        "Das Gespräch braucht das Sprachmodell auf diesem Rechner (rund {mb} MB). Lade es unter Einstellungen > Spracherkennung.",
    "A file of the live session is missing ({name}). Install Brepper again.":
        "Eine Datei für das Gespräch fehlt ({name}). Installiere Brepper noch einmal.",
    "The microphone is gone.": "Das Mikrofon ist weg.",
    "Dictation on. Everything goes into the field until you say \"Stop\".": "Diktat an. Alles kommt ins Feld, bis du „Stopp“ sagst.",
    "Dictation off.": "Diktat aus.",
    "That cannot be taken back.": "Das lässt sich nicht zurücknehmen.",
    "The note could not be kept ({err}).": "Die Notiz ließ sich nicht behalten ({err}).",
    "Not enough space on the disk for the voice (about {mb} MB).": "Zu wenig Platz auf der Platte für die Stimme (rund {mb} MB).",
    "Voice": "Stimme",
    "The voice arrived damaged. Try the download again.": "Die Stimme kam beschädigt an. Lade sie noch einmal.",
    "The voice could not be downloaded ({err}).": "Die Stimme ließ sich nicht laden ({err}).",
    "Supertonic voice {n}": "Supertonic-Stimme {n}",
}

# Track "cloud": where the thinking happens (cloud_models.py, cloud_guard.py, cloud_client.py, cloud_ui.py)
DE.update({
    "Where does the thinking happen?": "Wo wird nachgedacht?",
    "Recall and \"Do it\" need a language model. Both work with the same one.":
        "Recall und „Mach es“ brauchen ein Sprachmodell. Beide nutzen dasselbe.",
    "On this computer (recommended): nothing leaves it": "Auf diesem Rechner (empfohlen): Nichts verlässt ihn",
    "On my own server: I give its address": "Auf meinem eigenen Server: Ich gebe seine Adresse an",
    "In the cloud, with my own key: for computers without a graphics card":
        "In der Cloud, mit meinem eigenen Schlüssel: für Rechner ohne Grafikkarte",
    "A model you already set up in Brepper is used. None yet? Switch on \"Written text\": Brepper downloads one there. "
    "Without a model Recall works as a plain search, and \"Do it\" does the common commands.":
        "Brepper nimmt ein Modell, das du schon eingerichtet hast. Noch keins? Schalte „Schrifttext“ ein: Dort lädt "
        "Brepper eins herunter. Ohne Modell ist Recall eine einfache Suche, und „Mach es“ kann die gängigen Befehle.",
    "It may be outside my own network: what I read then goes there":
        "Er darf außerhalb meines Netzes liegen: Dann geht dorthin, was ich lese",
    "Another address": "Andere Adresse",
    "this server": "diesen Server",
    "{name} (EU)": "{name} (EU)",
    "paste your key here": "Schlüssel hier einfügen",
    "stored": "gespeichert",
    "stored, ends in …{end}": "gespeichert, endet auf …{end}",
    "stored by another Windows account, enter it again": "von einem anderen Windows-Konto gespeichert, bitte neu eingeben",
    "Forget": "Vergessen",
    "You get one at {link}.": "Du bekommst ihn bei {link}.",
    "Leave it empty if that server wants none.": "Lass das Feld leer, wenn der Server keinen verlangt.",
    "Windows encrypts it for your account.": "Windows verschlüsselt ihn für dein Konto.",
    "It is kept in Brepper's settings file, which only your account can read.":
        "Er steht in Breppers Einstellungsdatei, die nur dein Konto lesen kann.",
    "name of the model": "Name des Modells",
    "100 tasks cost about {cost}.": "100 Aufgaben kosten etwa {cost}.",
    "Brepper does not know this model's price. It cannot count the cost, and the limit below does not hold.":
        "Brepper kennt den Preis dieses Modells nicht. Es kann die Kosten nicht zählen, und die Obergrenze unten greift nicht.",
    "Worked on in the EU": "Verarbeitung in der EU",
    "Pictures of the window may go there as well": "Auch Bilder vom Fenster dürfen dorthin",
    "Model for pictures:": "Modell für Bilder:",
    "At most a day:": "Höchstens am Tag:",
    "Then Brepper asks you. Used today: {cost}.": "Dann fragt Brepper dich. Heute verbraucht: {cost}.",
    "Then Brepper asks you. Nothing used today.": "Dann fragt Brepper dich. Heute noch nichts verbraucht.",
    "What leaves this computer:": "Was den Rechner verlässt:",
    "Yes, that may go to {name}": "Ja, das darf an {name} gehen",
    "Not in use yet: the address is missing.": "Noch nicht in Gebrauch: Es fehlt die Adresse.",
    "Not in use yet: the key is missing.": "Noch nicht in Gebrauch: Es fehlt der Schlüssel.",
    "Not in use yet: the model is missing.": "Noch nicht in Gebrauch: Es fehlt das Modell.",
    "Not in use yet: your yes above is missing.": "Noch nicht in Gebrauch: Es fehlt dein Ja weiter oben.",
    "In use.": "In Gebrauch.",
    "Ready. Brepper uses it once you save.": "Bereit. Brepper nutzt es, sobald du speicherst.",
    "Sends a made-up question, nothing of yours. It costs less than 0.1 cents.":
        "Schickt eine erfundene Frage, nichts von dir. Das kostet weniger als 0,1 Cent.",
    "{model} answers in {s} s.": "{model} antwortet in {s} s.",
    "It got the small test task wrong: another model may do better.":
        "Die kleine Testaufgabe hat es falsch gelöst: Ein anderes Modell kann besser sein.",
    "It sees pictures.": "Es sieht Bilder.",
    # the mark in the answer window
    "Cloud: {name}": "Cloud: {name}",
    "Outside: {name}": "Außerhalb: {name}",
    "{name} works this out, with the model {model}. The words needed for it leave this computer.":
        "{name} denkt hier nach, mit dem Modell {model}. Die nötigen Texte verlassen dafür diesen Rechner.",
    "The model at {host} works this out, outside your own network.":
        "Hier denkt das Modell bei {host} nach, außerhalb deines eigenen Netzes.",
    # what leaves the computer
    "Your question then goes to {name}, and with it what is needed to answer: the text of the window or web page in "
    "front of you, and for Recall the few passages of pages you read that fit the question.":
        "Deine Frage geht dann an {name}, und mit ihr, was zum Antworten nötig ist: der Text des Fensters oder der Webseite "
        "vor dir und bei Recall die wenigen Stellen aus gelesenen Seiten, die zur Frage passen.",
    "Pictures of your window go there as well.": "Auch Bilder von deinem Fenster gehen dorthin.",
    "Pictures of your window do not.": "Bilder von deinem Fenster gehen nicht dorthin.",
    "Never sent: pages and programs for banking, payment, health, passwords, signing in and private messages. Card "
    "numbers, codes and passwords in a text are covered up.":
        "Nie geschickt werden: Seiten und Programme für Bank, Bezahlen, Gesundheit, Passwörter, Anmeldung und private "
        "Nachrichten. Kartennummern, Codes und Passwörter in einem Text werden unkenntlich gemacht.",
    "Not used for training. Kept up to 30 days against misuse, in a country OpenAI chooses.":
        "Wird nicht zum Training genutzt. Liegt bis zu 30 Tage zum Schutz vor Missbrauch in einem Land, das OpenAI bestimmt.",
    "Only for accounts OpenAI has approved for storage in the EU.":
        "Nur für Konten, die OpenAI für die Speicherung in der EU freigeschaltet hat.",
    "Not used for training without your permission. Deleted after 30 days, kept in the USA until then.":
        "Wird ohne deine Erlaubnis nicht zum Training genutzt. Nach 30 Tagen gelöscht, bis dahin in den USA gespeichert.",
    "Not used for training in the EU, Switzerland and the UK, or with a paid account. May be stored in any country. "
    "Google allows this service for work, not for private use, and in Europe only with a paid account.":
        "Wird in der EU, der Schweiz und Großbritannien oder mit bezahltem Konto nicht zum Training genutzt. Kann in jedem "
        "Land gespeichert werden. Google erlaubt diesen Dienst für die Arbeit, nicht privat, und in Europa nur mit "
        "bezahltem Konto.",
    "From France. Kept 30 days against misuse. Used for training unless you switch that off: at Mistral under Admin, Privacy.":
        "Aus Frankreich. Liegt dort 30 Tage, zum Schutz vor Missbrauch. Wird zum Training genutzt, solange du das nicht "
        "abschaltest: bei Mistral unter Admin, Privacy.",
    "Passes the question on to one of many companies. Brepper asks only for those that store nothing and train on nothing.":
        "Gibt die Frage an eine von vielen Firmen weiter. Brepper verlangt nur solche, die nichts speichern und mit nichts "
        "trainieren.",
    "Only with OpenRouter's Business plan.": "Nur mit dem Business-Tarif von OpenRouter.",
    "Not stored as a rule; up to 30 days, in the USA, when a fault or misuse is looked into.":
        "Wird in der Regel nicht gespeichert; bis zu 30 Tage in den USA, wenn eine Störung oder Missbrauch untersucht wird.",
    "What happens to it there is up to whoever runs that server.": "Was dort damit geschieht, bestimmt der Betreiber des Servers.",
    "the model Brepper is tested with on its own computer": "damit wird Brepper auf dem eigenen Rechner getestet",
    "a preview, Groq may withdraw it": "eine Vorschau, Groq kann es zurückziehen",
    # kinds of places a cloud model gets nothing of
    "{what} are never sent to a cloud model. A model on this computer may read them.":
        "{what} gehen nie an ein Cloud-Modell. Ein Modell auf diesem Rechner darf sie lesen.",
    "Banking pages and programs": "Bankseiten und Bankprogramme",
    "Payment pages": "Bezahlseiten",
    "Health pages": "Gesundheitsseiten",
    "Private messages": "Private Nachrichten",
    "Sign-in pages": "Anmeldeseiten",
    "Private browser windows": "Private Browserfenster",
    "Sites on your own list": "Seiten auf deiner eigenen Liste",
    "Pages of this kind": "Seiten dieser Art",
    # the money
    "€{n}": "{n} €",
    "{n} cents": "{n} Cent",
    "less than 0.1 cents": "weniger als 0,1 Cent",
    "Today's limit of {limit} for the cloud model is reached ({spent} used). You can raise it in the settings.":
        "Die Obergrenze von {limit} für das Cloud-Modell ist heute erreicht ({spent} verbraucht). Du kannst sie in den "
        "Einstellungen erhöhen.",
    "Go on with the cloud model today": "Heute mit dem Cloud-Modell weitermachen",
    "Go on in spite of the limit?": "Trotz Obergrenze weitermachen?",
    # what is missing, and what went wrong
    "No cloud provider is chosen yet. Choose one in the settings, or a model on this computer.":
        "Es ist noch kein Cloud-Anbieter gewählt. Wähle einen in den Einstellungen oder ein Modell auf diesem Rechner.",
    "The address of the cloud model is missing or incomplete. It begins with https://":
        "Die Adresse des Cloud-Modells fehlt oder ist unvollständig. Sie beginnt mit https://",
    "The address of the cloud model has to begin with https://, else others can read along.":
        "Die Adresse des Cloud-Modells muss mit https:// beginnen, sonst können andere mitlesen.",
    "Enter the name of the model for this address.": "Gib den Namen des Modells für diese Adresse ein.",
    "The key for {name} is missing. Enter it in the settings.": "Der Schlüssel für {name} fehlt. Gib ihn in den Einstellungen ein.",
    "The key for {name} was stored by another Windows account. Enter it again in the settings.":
        "Den Schlüssel für {name} hat ein anderes Windows-Konto gespeichert. Gib ihn in den Einstellungen neu ein.",
    "You have not yet agreed that your questions go to {name}. Brepper asks you in the settings.":
        "Du hast noch nicht zugestimmt, dass deine Fragen an {name} gehen. Brepper fragt dich in den Einstellungen.",
    "Pictures are not sent to the cloud model. You can allow it in the settings.":
        "Bilder gehen nicht an das Cloud-Modell. Du kannst es in den Einstellungen erlauben.",
    "{name} does not accept the key. Check it in the settings.": "{name} nimmt den Schlüssel nicht an. Prüf ihn in den Einstellungen.",
    "The account at {name} has no credit left, or its own limit is reached.":
        "Das Konto bei {name} hat kein Guthaben mehr, oder seine eigene Obergrenze ist erreicht.",
    "{name} does not allow this: with this key, for this model or from this country.":
        "{name} lässt das nicht zu: mit diesem Schlüssel, für dieses Modell oder aus diesem Land.",
    "{name} does not have the model “{model}” for this key. Choose another one in the settings.":
        "{name} hat das Modell „{model}“ für diesen Schlüssel nicht. Wähle in den Einstellungen ein anderes.",
    "That is too much text for the model at {name}.": "Das ist zu viel Text für das Modell bei {name}.",
    "{name} takes no more questions from this key for the moment. Try again in {n} seconds.":
        "{name} nimmt mit diesem Schlüssel gerade keine Fragen mehr an. Versuch es in {n} Sekunden noch einmal.",
    "{name} takes no more questions from this key for the moment. Try again in a minute.":
        "{name} nimmt mit diesem Schlüssel gerade keine Fragen mehr an. Versuch es in einer Minute noch einmal.",
    "{name} took too long to answer.": "{name} hat zu lange gebraucht.",
    "{name} has a fault at the moment (error {code}). Try again later.":
        "{name} hat gerade eine Störung (Fehler {code}). Versuch es später noch einmal.",
    "{name} cannot be reached. Is this computer online?": "{name} ist nicht erreichbar. Ist dieser Rechner online?",
    "{name} did not want to answer this.": "{name} wollte darauf nicht antworten.",
    "{name} gave no usable answer.": "{name} hat keine brauchbare Antwort gegeben.",
    "{name} could not use the question (error {code}).": "{name} konnte mit der Frage nichts anfangen (Fehler {code}).",
    "The connection to {name} broke off.": "Die Verbindung zu {name} ist abgerissen.",
})

# Track "sehen": showing on the screen (pc_show.py)
DE.update({
    "Here: “{name}”.": "Hier: „{name}“.",
    "Here it is.": "Hier ist es.",
    "“{name}”": "„{name}“",
    "I do not see that here.": "Das sehe ich hier nicht.",
    "I do not know how to show that here.": "Das kann ich hier nicht zeigen.",
    "I lost the way here. Say “you do it” and I will try it myself.":
        "Hier finde ich den Weg nicht weiter. Sag „mach du“, dann versuche ich es selbst.",
    "Nothing happens there. Say “you do it” and I will try it myself.":
        "Dort passiert nichts. Sag „mach du“, dann versuche ich es selbst.",
    "That was it, all done.": "Das war’s, geschafft.",
    "That should be it, though nothing on the screen changed at the last click.": "Das müsste es sein, auch wenn sich beim letzten Klick nichts sichtbar geändert hat.",
    "It already is that way.": "Das ist schon so.",
    "You are there already: this is your mailbox.": "Du bist schon da: Das ist dein Postfach.",
    "You read your emails in {name}. It is in front now.": "Deine Mails liest du in {name}. Ich habe es nach vorn geholt.",
    "Click on an email to read it.": "Klick auf eine Mail, um sie zu lesen.",
    "Where do you read your emails? Tell me once, for example “Remember: I read my emails in Gmail”, then I show it to you there.": "Wo liest du deine Mails? Sag es mir einmal, zum Beispiel „Merk dir: Ich lese meine Mails in Gmail“, dann zeige ich es dir dort.",
    "Step {n} · Esc ends it": "Schritt {n} · Esc beendet",
    "All right, I stop here.": "Gut, ich höre hier auf.",
    "I stop waiting. Say “go on” when you want to continue.": "Ich warte nicht länger. Sag „weiter“, wenn es weitergehen soll.",
    "All right.": "Gut.",
    "Press {keys}.": "Drück {keys}.",
    "Scroll down a little.": "Scroll ein Stück nach unten.",
    "Scroll up a little.": "Scroll ein Stück nach oben.",
    "Click on “{name}”.": "Klick auf „{name}“.",
    "Click here to open “{name}”.": "Klick hier, dann öffnet sich „{name}“.",
    "Now type “{name}” and press Enter.": "Jetzt „{name}“ tippen und die Eingabetaste drücken.",
    "Click on Start, type “{name}” and press Enter.": "Klick auf Start, tippe „{name}“ und drück die Eingabetaste.",
    # what the person says to a lesson, and where a thing is (lesson.py)
    "That should be it. Have a look whether it is what you wanted.": "Das müsste es sein. Schau mal, ob es so ist, wie du es wolltest.",
    "To keep it, click on “{name}” as well.": "Damit es so bleibt, klick noch auf „{name}“.",
    "That one only you can do.": "Das kannst hier nur du machen.",
    "At the top left": "Oben links", "At the top, in the middle": "Oben in der Mitte", "At the top right": "Oben rechts",
    "On the left": "Links", "In the middle of the window": "In der Mitte vom Fenster", "On the right": "Rechts",
    "At the bottom left": "Unten links", "At the bottom, in the middle": "Unten in der Mitte", "At the bottom right": "Unten rechts",
    "Show with a green pointer what it presses": "Mit einem grünen Zeiger zeigen, was es drückt",
    "Only drawn: your mouse stays where it is. Not while a task works in the background.": "Nur gezeichnet: Deine Maus bleibt, wo sie ist. Nicht, wenn eine Aufgabe im Hintergrund läuft.",
    # reading words off a picture (win_ocr.py)
    "Reading text from pictures works on Windows only for now.": "Text aus Bildern lesen geht vorerst nur unter Windows.",
    "Windows has no text recognition installed for your language.": "Windows hat für deine Sprache keine Texterkennung installiert.",
})

# Track "tempo": the end of a task (pc_agent.py)
DE.update({
    "Please check: it says “{held}” there, not “{typed}”.": "Bitte schau noch mal hin: Dort steht „{held}“, nicht „{typed}“.",
    "Nothing was deleted.": "Gelöscht ist nichts.",
    "What was filled in is still there.": "Was eingetragen ist, steht noch da.",
})

# Track "eins": whom a message reaches (pc_receiver.py)
DE.update({
    "It would go to {others} as well, and you named only “{name}”. I sent nothing.": "Es ginge auch an {others}, und du hast nur „{name}“ genannt. Ich habe nichts gesendet.",
    "“{words}” was sent to {name}.": "„{words}“ ist an {name} gesendet.",
    "I pressed “{name}” once. The window does not show whether it was sent, so please have a look.":
        "Ich habe „{name}“ einmal gedrückt. Ob es gesendet ist, zeigt das Fenster nicht, schau bitte kurz nach.",
})
