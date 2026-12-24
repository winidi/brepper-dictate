"""What people say to the PC control, with what it should do. SPOKEN: written
by hand as spoken, "utterance | command | arguments"; the arguments are "key=value"
pairs, or for open/switch/close the name of what is meant. HEARD: the same
kind of utterance as speech recognition really wrote it (Windows voices read
SPOKEN and more aloud, Parakeet listened), errors included. SENTENCES are
things people dictate or ask: none of them is a command.

PROGRAMS, WINDOWS and FILES are an invented computer, so the tests do not
depend on the one they run on."""

PROGRAMS = """Google Chrome; Firefox; Microsoft Edge; Word; Excel; PowerPoint; Outlook; OneNote; Microsoft Teams; Visual Studio Code;
Spotify; WhatsApp; Discord; Steam; Paint; Paint.NET; GIMP 2.10.38; OBS Studio; VLC media player; Adobe Photoshop 2026; Zoom Workplace;
Thunderbird; LibreOffice Writer; LibreOffice Calc; Explorer; Editor; Rechner; Einstellungen; Systemsteuerung; Snipping Tool;
Task-Manager; Terminal; Windows PowerShell; Eingabeaufforderung; Uhr; Kamera; Fotos; Kalender; Notion; Obsidian; DaVinci Resolve;
Blender 4.5; Audacity; 7-Zip File Manager; KeePassXC; Dropbox; Adobe Acrobat; Claude; Notepad++; FileZilla; Epic Games Launcher;
Signal; Telegram Desktop; Kurznotizen; Wetter; Microsoft Store; Medienwiedergabe; Bildschirmtastatur; Zeichentabelle;
Remotedesktopverbindung; Registrierungs-Editor; Docker Desktop; Cursor; Affinity Designer 2; HP Smart; Uninstall GIMP"""

# program; title; exe
WINDOWS = """Google Chrome; Tagesschau - Google Chrome; chrome
Editor; Einkaufsliste – Notepad; notepad
Word; Angebot Müller.docx - Word; winword
Explorer; Downloads – Datei-Explorer; explorer
Spotify; Spotify Premium; spotify"""

FILES = """C:/Users/Anna/Documents/Rechnung Dezember 2026.pdf; C:/Users/Anna/Documents/Rechnung 2026-11.pdf;
C:/Users/Anna/Documents/Bewerbung Stadtwerke.docx; C:/Users/Anna/Documents/Steuer 2025/; C:/Users/Anna/Documents/Haushaltsbuch.xlsx;
C:/Users/Anna/Pictures/Urlaub Italien/; C:/Users/Anna/Downloads/setup_tool.exe; C:/Users/Anna/Desktop/Einkaufsliste.txt;
C:/Users/Anna/Documents/Projekte/; C:/Users/Anna/Documents/Mietvertrag.pdf"""

SPOKEN = """
Öffne den Rechner | open | Rechner
Öffne mal den Rechner bitte. | open | Rechner
Kannst du mir bitte mal den Taschenrechner öffnen? | open | Rechner
Mach mal den Editor auf | open | Editor
Starte Word | open | Word
Starte bitte Microsoft Word | open | Word
Öffne Excel | open | Excel
Mach Excel auf | open | Excel
Öffne PowerPoint | open | PowerPoint
Öffne Outlook | open | Outlook
Öffne Chrome | open | Google Chrome
Starte Google Chrome | open | Google Chrome
Ich möchte Firefox öffnen | open | Firefox
Öffne den Browser | open | *
Öffne Visual Studio Code | open | Visual Studio Code
Öffne VS Code | open | Visual Studio Code
Starte Spotify | open | Spotify
Öffne WhatsApp | open | WhatsApp
Öffne Discord | open | Discord
Starte Steam | open | Steam
Öffne Paint | open | Paint
Öffne Paint Punkt Net | open | Paint.NET
Öffne OBS | open | OBS Studio
Starte OBS Studio | open | OBS Studio
Öffne den VLC Player | open | VLC media player
Öffne Photoshop | open | Adobe Photoshop 2026
Öffne Zoom | open | Zoom Workplace
Öffne Thunderbird | open | Thunderbird
Öffne den Datei-Explorer | open | Explorer
Öffne den Explorer | open | Explorer
Öffne die Einstellungen | open | Einstellungen
Zeig mir die Einstellungen | open | Einstellungen
Öffne die Systemsteuerung | open | Systemsteuerung
Öffne das Snipping Tool | open | Snipping Tool
Öffne den Task-Manager | open | Task-Manager
Starte den Taskmanager | open | Task-Manager
Öffne das Terminal | open | Terminal
Öffne die Eingabeaufforderung | open | Eingabeaufforderung
Öffne PowerShell | open | Windows PowerShell
Öffne die Uhr | open | Uhr
Öffne die Kamera | open | Kamera
Öffne den Kalender | open | Kalender
Öffne Notion | open | Notion
Öffne Obsidian | open | Obsidian
Starte DaVinci Resolve | open | DaVinci Resolve
Starte Blender | open | Blender 4.5
Öffne Audacity | open | Audacity
Öffne Adobe Acrobat | open | Adobe Acrobat
Öffne Notepad++ | open | Notepad++
Öffne Telegram | open | Telegram Desktop
Öffne die Bildschirmtastatur | open | Bildschirmtastatur
Öffne die Registry | open | Registrierungs-Editor
Den Rechner öffnen | open | Rechner
Editor starten | open | Editor
Ruf mal den Kalender auf | open | Kalender
Öffne ein neues Fenster von Chrome | open | Google Chrome
Öffne noch einen Explorer | open | Explorer
Öffne die Bluetooth-Einstellungen | open | Einstellungen: Bluetooth
Öffne die WLAN Einstellungen | open | Einstellungen: WLAN
Öffne die Einstellungen für den Bildschirm | open | Einstellungen: Anzeige
Zeig mir die Soundeinstellungen | open | Einstellungen: Sound
Öffne Windows Update | open | Einstellungen: Windows Update
Öffne die Druckereinstellungen | open | Einstellungen: Drucker und Scanner
Öffne Downloads | open | Downloads
Öffne den Downloads-Ordner | open | Downloads
Öffne den Ordner Dokumente | open | Dokumente
Zeig mir meine Bilder | open | Bilder
Öffne den Ordner Bilder | open | Bilder
Öffne den Papierkorb | open | Papierkorb
Öffne den Ordner Urlaub Italien | open | Urlaub Italien
Öffne die Datei Rechnung Dezember | open | Rechnung Dezember 2026.pdf
Öffne die Rechnung Dezember | open | Rechnung Dezember 2026.pdf
Öffne die Datei Mietvertrag | open | Mietvertrag.pdf
Öffne das Dokument Bewerbung Stadtwerke | open | Bewerbung Stadtwerke.docx
Öffne die Excel Tabelle Haushaltsbuch | open | Haushaltsbuch.xlsx
Öffne YouTube | open | YouTube
Geh auf YouTube | open | YouTube
Geh mal auf Amazon | open | Amazon
Öffne die Seite von der Tagesschau | open | Tagesschau
Öffne Google Maps | open | Google Maps
Öffne Gmail | open | Gmail
Öffne Netflix | open | Netflix
Öffne ChatGPT | open | ChatGPT
Öffne Wikipedia | open | Wikipedia
Öffne Kleinanzeigen | open | Kleinanzeigen
Geh auf heise Punkt de | open | Heise
Öffne spiegel.de | open | Spiegel
Öffne brepper Punkt com | open | Brepper
Öffne die Webseite chefkoch.de | open | Chefkoch
Öffne wetteronline.de | open | Wetter Online
Öffne stadt-muenster.de | open | stadt-muenster.de
Öffne die Deutsche Bahn | open | Deutsche Bahn
Such auf YouTube nach Katzenvideos | open | Katzenvideos auf YouTube
Suche bei Amazon nach einer Schreibtischlampe | open | Schreibtischlampe auf Amazon
Google mal nach dem Wetter in Münster | open | Wetter in Münster auf Google
Such im Internet nach günstigen Flügen | open | günstigen Flügen auf Google
Suche auf Wikipedia nach Münsterland | open | Münsterland auf Wikipedia
Such auf eBay nach Kinderfahrrad | open | Kinderfahrrad auf eBay
Wechsel zu Word | switch | Word
Wechsle bitte zu Chrome | switch | Google Chrome
Geh zu Spotify | open | Spotify
Hol den Editor nach vorne | switch | Editor
Bring Word in den Vordergrund | switch | Word
Zeig mir Spotify | open | Spotify
Schließe das Fenster | close |
Schließ das Fenster bitte | close |
Mach das Fenster zu | close |
Fenster schließen | close |
Schließe den Editor | close | Editor
Mach Word zu | close | Word
Beende Spotify | close | Spotify
Schließ mal den Explorer | close | Explorer
Minimiere das Fenster | minimize |
Fenster minimieren | minimize |
Minimiere Chrome | minimize | Google Chrome
Maximiere das Fenster | maximize |
Mach das Fenster groß | maximize |
Fenster maximieren | maximize |
Mach das Fenster kleiner | restore |
Vollbild | fullscreen |
Mach Vollbild an | fullscreen |
Schieb das Fenster nach links | snap | side=left
Schieb das Fenster auf die rechte Seite | snap | side=right
Fenster nach rechts | snap | side=right
Fenster links andocken | snap | side=left
Schieb das Fenster auf den anderen Bildschirm | snap | side=next screen
Verschiebe Word nach links | snap | side=left
Zeig mir den Desktop | show_desktop |
Alle Fenster minimieren | show_desktop |
Minimiere alles | show_desktop |
Nächstes Fenster | switch_last |
Zeig mir alle Fenster | task_view |
Öffne das Startmenü | start_menu |
Neuer Tab | tab_new |
Öffne einen neuen Tab | tab_new |
Mach mal einen neuen Tab auf | tab_new |
Tab schließen | tab_close |
Schließe den Tab | tab_close |
Mach den Tab zu | tab_close |
Schließ diesen Tab | tab_close |
Öffne den letzten Tab wieder | tab_reopen |
Geschlossenen Tab wiederherstellen | tab_reopen |
Hol den Tab zurück | tab_reopen |
Hol den Tab wieder her | tab_reopen |
Hol den letzten Tab zurück | tab_reopen |
Nächster Tab | tab_next |
Wechsel zum nächsten Tab | tab_next |
Vorheriger Tab | tab_previous |
Geh zum vorherigen Tab | tab_previous |
Geh zu Tab drei | tab_number | number=3
Zweiter Tab | tab_number | number=2
Zurück | back |
Geh zurück | back |
Geh mal eine Seite zurück | back |
Zurück zur vorherigen Seite | back |
Vorwärts | forward |
Geh eine Seite vor | forward |
Seite neu laden | reload |
Lade die Seite neu | reload |
Aktualisiere die Seite | reload |
Aktualisieren | reload |
Scroll runter | scroll | to=down
Scroll mal ein bisschen runter | scroll | to=down
Scrolle nach unten | scroll | to=down
Weiter runter | scroll | to=down
Noch weiter runter | scroll | to=down
Nach unten scrollen | scroll | to=down
Scroll hoch | scroll | to=up
Scroll wieder nach oben | scroll | to=up
Nach oben | scroll | to=up
Ein Stück nach oben | scroll | to=up
Ganz nach unten | scroll | to=bottom
Scroll ganz nach unten | scroll | to=bottom
Geh ans Ende der Seite | scroll | to=bottom
Ganz nach oben | scroll | to=top
Scroll zum Anfang | scroll | to=top
Scroll zwei Seiten runter | scroll | to=down
Zoom rein | zoom | to=in
Mach die Schrift größer | zoom | to=in
Reinzoomen | zoom | to=in
Zoom raus | zoom | to=out
Mach den Text kleiner | zoom | to=out
Zoom zurücksetzen | zoom | to=reset
Mach lauter | volume | step=10
Lauter | volume | step=10
Mach mal ein bisschen lauter | volume | step=5
Ton lauter | volume | step=10
Leiser bitte | volume | step=-10
Mach die Musik leiser | volume | step=-10
Etwas leiser | volume | step=-5
Lautstärke auf 30 Prozent | volume | level=30
Stell die Lautstärke auf fünfzig Prozent | volume | level=50
Lautstärke fünfundzwanzig Prozent | volume | level=25
Mach zehn Prozent lauter | volume | step=10
Ton aus | mute |
Schalte den Ton stumm | mute |
Stummschalten | mute |
Mach den Ton aus | mute |
Ton an | unmute |
Mach den Ton wieder an | unmute |
Pause | pause |
Pausiere die Musik | pause |
Halt das Video an | pause |
Stopp die Musik | pause |
Musik abspielen | play |
Spiel die Musik ab | play |
Mach die Musik an | play |
Video weiter abspielen | play |
Nächstes Lied | next |
Überspring das Lied | next |
Spiel den nächsten Song | next |
Vorheriges Lied | previous |
Mach einen Screenshot | screenshot |
Kannst du mal einen Screenshot machen | screenshot |
Bildschirmfoto machen | screenshot |
Mach einen Screenshot vom Fenster | screenshot | what=window
Mach einen Screenshot von einem Bereich | screenshot | what=area
Drück Enter | press | keys=enter
Drücke die Eingabetaste | press | keys=enter
Drück Escape | press | keys=esc
Drück Steuerung C | press | keys=ctrl+c
Drücke Strg und S | press | keys=ctrl+s
Drück Alt Tab | press | keys=alt+tab
Drück die Leertaste | press | keys=space
Drück F5 | press | keys=f5
Drück Steuerung Umschalt T | press | keys=ctrl+shift+t
Drück Pfeil nach unten | press | keys=down
Drück Windows E | press | keys=win+e
Kopieren | copy |
Kopier das | copy |
Kopiere den markierten Text | copy |
Einfügen | paste |
Füg das ein | paste |
Text einfügen | paste |
Ausschneiden | cut |
Alles markieren | select_all |
Markier alles | select_all |
Rückgängig | undo |
Mach das rückgängig | undo |
Rückgängig machen | undo |
Speichern | save |
Speicher die Datei | save |
Schreib Hallo Welt | type | text=Hallo Welt
Tippe Guten Morgen zusammen | type | text=Guten Morgen zusammen
Schreib: Bis später, viele Grüße | type | text=Bis später, viele Grüße
Tipp mal 4711 ein | type | text=4711
Sperr den Bildschirm | lock |
Sperre den PC | lock |
Computer sperren | lock |
Was ist gerade offen? | list |
Welche Programme sind offen? | list |
Welche Fenster habe ich offen? | list |
Wie spät ist es? | time |
Wie viel Uhr ist es? | time |
Wie viel Uhr haben wir? | time |
Welcher Tag ist heute? | date |
Welches Datum haben wir heute? | date |
Den wievielten haben wir heute? | date |
Wie voll ist der Akku? | battery |
Such auf dieser Seite nach Öffnungszeiten | find_here | text=Öffnungszeiten
Öffne den Editor und den Rechner | chain |
Geh zurück und scroll nach unten | chain |
Öffne Word und maximiere es | chain |
Mach die Musik aus | pause |
Hey Brepper, öffne bitte den Kalender | open | Kalender
Ja, mach mal bitte den Tab zu | tab_close |
Könntest du die Lautstärke auf zwanzig Prozent stellen | volume | level=20
Ich möchte gerne die Seite neu laden | reload |
Open the calculator | open | Rechner
Open Chrome | open | Google Chrome
Please open Notepad | open | Editor
Can you open Spotify for me | open | Spotify
Launch Visual Studio Code | open | Visual Studio Code
Start Discord please | open | Discord
Open the settings | open | Einstellungen
Open my downloads folder | open | Downloads
Open my documents | open | Dokumente
Open File Explorer | open | Explorer
Open bluetooth settings | open | Einstellungen: Bluetooth
Go to YouTube | open | YouTube
Go to github.com | open | GitHub
Open Amazon | open | Amazon
Search YouTube for lofi music | open | lofi music auf YouTube
Search for cheap flights on Google | open | cheap flights auf Google
Switch to Word | switch | Word
Close the window | close |
Close this window please | close |
Close Spotify | close | Spotify
Minimize the window | minimize |
Maximize the window | maximize |
Minimize everything | show_desktop |
Show me the desktop | show_desktop |
Full screen | fullscreen |
Snap the window to the left | snap | side=left
Move the window to the other screen | snap | side=next screen
New tab | tab_new |
Open a new tab | tab_new |
Close the tab | tab_close |
Close this tab | tab_close |
Reopen the last tab | tab_reopen |
Next tab | tab_next |
Previous tab | tab_previous |
Go back | back |
Go forward | forward |
Reload the page | reload |
Refresh | reload |
Scroll down | scroll | to=down
Scroll down a bit | scroll | to=down
Scroll up | scroll | to=up
Scroll to the bottom | scroll | to=bottom
Go to the top of the page | scroll | to=top
Page down | scroll | to=down
Zoom in | zoom | to=in
Zoom out | zoom | to=out
Volume up | volume | step=10
Turn the volume down | volume | step=-10
Set the volume to forty percent | volume | level=40
Mute | mute |
Unmute | unmute |
Pause the music | pause |
Play | play |
Next song | next |
Previous track | previous |
Take a screenshot | screenshot |
Press enter | press | keys=enter
Press control S | press | keys=ctrl+s
Press escape | press | keys=esc
Press delete | press | keys=delete
Copy | copy |
Paste | paste |
Select all | select_all |
Undo | undo |
Save the file | save |
Type hello world | type | text=hello world
Lock the computer | lock |
What time is it? | time |
What day is it today? | date |
What's open? | list |
Which windows are open? | list |
"""

HEARD = """
Starte wird. | open | Word
Öffne Chron. | open | Google Chrome
Öffnechron. | open | Google Chrome
Starte Spartify. | open | Spotify
Startesteam. | open | Steam
Startestam. | open | Steam
Öffner Pint. | open | Paint
Öffner Photoshop. | open | Adobe Photoshop 2026
Öffne Sunderboard. | open | Thunderbird
Öffne dem Datei Explorer. | open | Explorer
Starte den Task Manager. | open | Task-Manager
Öffne Power Shell. | open | Windows PowerShell
Starte da Vinci Resolve. | open | DaVinci Resolve
starte Davin Giresolve. | open | DaVinci Resolve
Öffne Adobe Ekrobat. | open | Adobe Acrobat
Öffne Dovi Ekrobat. | open | Adobe Acrobat
Öffne die Registrie. | open | Registrierungs-Editor
E die Tor starten. | open | Editor
Öffne ein neues Fenster von Chrom. | open | Google Chrome
Öffne die Drucker Einstellungen. | open | Einstellungen: Drucker und Scanner
Öffne die Drucke Einstellungen. | open | Einstellungen: Drucker und Scanner
Öffne Download. | open | Downloads
Öffne downlos. | open | Downloads
Öffne dem Ordner Dokumente. | open | Dokumente
Zeig mir ihr meine Bilder. | open | Bilder
Öffne dem Ordner Bilder. | open | Bilder
Öffne den Ordnerurlaub Italien. | open | Urlaub Italien
Öffne die Dateirechnung Dezember. | open | Rechnung Dezember 2026.pdf
Öffne das Dokument für Werbung Stadtwerke. | open | Bewerbung Stadtwerke.docx
Öffne das Dokumentbewerbung Stadtwerke. | open | Bewerbung Stadtwerke.docx
Öffnet ChatGPT? | open | ChatGPT
Öffne Klein Anzeigen. | open | Kleinanzeigen
Öffneprepper.com | open | Brepper
Öffne die Webseitechefkoch.de. | open | Chefkoch
Öffnewetteronline.de. | open | Wetter Online
Besuch auf YouTube nach Katzenvideos. | open | Katzenvideos auf YouTube
Wechsle bitte zu Chrom. | switch | Google Chrome
Wechsel bitte zu krumm. | switch | Google Chrome
Wechsle bitte zu Kron. | switch | Google Chrome
Minimiere Kron. | minimize | Google Chrome
Macht das Fenster gross? | maximize |
Voll wild. | fullscreen |
Mach voll Bild an! | fullscreen |
Schiebt das Fenster nach links. | snap | side=left
Schiebt das Fenster auf die rechte Seite. | snap | side=right
Schiebt das Fenster auf den anderen Bildschirm. | snap | side=next screen
Neue Tab. | tab_new |
Schliesse den Tag. | tab_close |
Mach den Tap zu. | tab_close |
Tab schlissen. | tab_close |
Fenster schliesen. | close |
Schliess diesen Tag. | tab_close |
Nächste Tab. | tab_next |
Nächster Tapp. | tab_next |
Geh zu TAP 3. | tab_number | number=3
Geh zu Tab 3. | tab_number | number=3
Vorwärt. | forward |
Leise bitte. | volume | step=-10
Mach die Musik leise. | volume | step=-10
Lautstärke auf 30%. | volume | level=30
Stell die Lautstärke auf 50%. | volume | level=50
Lautstärke 25%. | volume | level=25
Macht 10% lauter. | volume | step=10
Mach 10% lauter. | volume | step=10
Tun aus. | mute |
Schalte den Tonstum. | mute |
Schalte den Tonstumm. | mute |
Sturm schalten. | mute |
tun an. | unmute |
Überspringen das Lied. | next |
Bildschirm Foto machen. | screenshot |
Rück Escape. | press | keys=esc
Druck Escape. | press | keys=esc
Drück STRG C. | press | keys=ctrl+c
Drück STRG-C. | press | keys=ctrl+c
Fügt das ein. | paste |
Speichere die Datei. | save |
Sperr den Wildschirm. | lock |
Computersperren. | lock |
Ja, mach mal bitte den Tag zu. | tab_close |
Könntest du die Lautstärke auf 20% stellen? | volume | level=20
Can you open Spatifa for me? | open | Spotify
Close Spatifi. | close | Spotify
Set the volume to 40%. | volume | level=40
Press Ctrl S. | press | keys=ctrl+s
Kannst mir bitte mal den Taschenrechner öffnen. | open | Rechner
Starten bitte Microsoft World. | open | Word
Open the power point. | open | PowerPoint
Öffne Kron. | open | Google Chrome
Start the Spartify. | open | Spotify
Startet Spartyfi. | open | Spotify
Öffne paint.net | open | Paint.NET
Öffner obs. | open | OBS Studio
Zeig mir ihr die Einstellungen. | open | Einstellungen
Öffne das Sleeping Tool. | open | Snipping Tool
Öffne den Taskmanager. | open | Task-Manager
Start den Taskmanager. | open | Task-Manager
Öffne die Eingabeauffordung. | open | Eingabeaufforderung
Öffne die Eingabeauforderung. | open | Eingabeaufforderung
Open the power shell. | open | Windows PowerShell
Open a power shell. | open | Windows PowerShell
Start da vinciresolve. | open | DaVinci Resolve
Starteblender. | open | Blender 4.5
Öffne Auto City. | open | Audacity
Öffner Audacity. | open | Audacity
Öffne the registry. | open | Registrierungs-Editor
Öffnen noch einen Exploder. | open | Explorer
Zeig mir ihr die Soundeinstellungen. | open | Einstellungen: Sound
Öffne den Downloadsordner. | open | Downloads
Öffne den Ordnerbilder. | open | Bilder
Öffner Gmail. | open | Gmail
Öffne prepper.com | open | Brepper
Öffne die Webseite Chefcoch.de | open | Chefkoch
Wechsel zu Wirt. | switch | Word
Wechle bitte zu chrom. | switch | Google Chrome
Wechsle bitte zu Chron. | switch | Google Chrome
Schließt das Fenster, bitte. | close |
Schließt das Fenster bitte. | close |
Maximere das Fenster. | maximize |
Mach voll wild an. | fullscreen |
Minimere alles. | show_desktop |
Mach den Tag zu. | tab_close |
Geschlossenen Tag wiederherstellen | tab_reopen |
Hol den letzten Tag zurück. | tab_reopen |
Forwärts | forward |
Aktualisieren die Seite. | reload |
Rein zoomen. | zoom | to=in
Etwas leise. | volume | step=-5
Schalte den Tonsturm. | mute |
Stop the music. | pause |
Stop die Musik. | pause |
Nextes Lied | next |
Überspringt das Lied. | next |
Outschneiden. | cut |
Macht das rückgängig. | undo |
Rückdingig machen. | undo |
Sperret, PC. | lock |
Öffne Word und maximere es. | chain |
Ja, mach mal bitte den Tap zu. | tab_close |
"""

SENTENCES = """
Öffne dich der Welt und sie wird dich beschenken.
Öffne bitte dein Herz für andere Menschen.
Kannst du mir sagen, wie ich in Excel eine Pivot-Tabelle öffne?
Ich habe gestern den Rechner nicht mehr öffnen können.
Wir öffnen am Montag um neun Uhr.
Der Laden öffnet erst um zehn.
Öffnen Sie bitte die Anlage und prüfen Sie die Zahlen.
Mach bitte das Licht aus.
Mach die Tür zu, es zieht.
Mach dir keine Sorgen, das wird schon.
Mach das Fenster auf, hier ist es stickig.
Mach mal Pause, du arbeitest zu viel.
Ich mache jetzt eine Pause und komme später wieder.
Schließe bitte die Augen und atme tief ein.
Schließlich haben wir das Angebot angenommen.
Der Vertrag schließt eine Kündigung aus.
Wir schließen das Projekt bis Freitag ab.
Geh bitte noch einkaufen.
Geh nicht so spät ins Bett.
Geh zurück zu deiner Mutter und entschuldige dich.
Ich gehe zurück nach Hause.
Zurück bleibt nur die Erinnerung.
Zurück zum Thema, wir wollten über das Budget sprechen.
Vorwärts immer, rückwärts nimmer.
Lauter nette Leute waren da.
Die Musik war lauter als erwartet.
Können wir das etwas leiser formulieren?
Der Ton macht die Musik.
Ton an, Kamera läuft, und bitte.
Die Lautstärke auf der Baustelle liegt bei 90 Dezibel.
Schreib eine Mail an Peter, dass ich morgen später komme.
Schreib mir ein Gedicht über den Herbst.
Schreibe eine Zusammenfassung von diesem Artikel.
Schreib Peter eine Nachricht, dass es später wird.
Schreib das bitte noch mal freundlicher.
Schreib mir, wenn du angekommen bist.
Schreibe den Text auf Englisch um.
Schreib dich nicht ab, lern lesen und schreiben.
Schreib auf, was dir einfällt.
Tipp doch mal, wie alt ich bin.
Öffne den Editor und schreib Hallo Welt.
Öffne Word und schreibe einen Brief an das Finanzamt.
Öffne YouTube und spiele das neueste Video von Rezo ab.
Öffne meine Mails und sag mir, was wichtig ist.
Such mir das billigste Hotel in Hamburg raus und buch es.
Such dir bitte einen Platz.
Ich suche nach einer neuen Wohnung in Münster.
Suche Nachmieter für eine Dreizimmerwohnung.
Bestell mir eine Pizza.
Kauf das billigste Ladekabel bei Amazon.
Lösch die Datei Mietvertrag.
Lösche alle Mails von gestern.
Fahr den Computer herunter.
Starte den Computer neu.
Leere den Papierkorb.
Schließe alle Programme.
Schließe alle Tabs außer diesem.
Was steht in der letzten Mail von Anna?
Wie wird das Wetter morgen?
Wie spät kommst du heute nach Hause?
Wie spät war es, als du angerufen hast?
Wie viel Uhr sollen wir uns treffen?
Welcher Tag passt dir nächste Woche am besten?
Welche Programme sind für Videoschnitt gut?
Was ist offen geblieben aus dem letzten Meeting?
Was ist der Unterschied zwischen kopieren und ausschneiden?
Die Seite muss neu geladen werden, damit man die Änderung sieht.
Der nächste Tab zeigt die Umsätze.
Bitte alle Tabs zählen.
Wir müssen den Plan maximieren und die Kosten minimieren.
Minimiere das Risiko, indem du früh testest.
Rechts oben findest du das Logo.
Das Fenster links neben der Tür ist kaputt.
Nach oben hin wird die Luft dünner.
Weiter unten im Text steht die Lösung.
Weiter so, das läuft gut.
Weiter geht es mit dem nächsten Punkt.
Unten links steht die Seitenzahl.
Ganz unten in der Liste steht mein Name.
Drück mir die Daumen für morgen.
Drück auf Senden.
Drück die Kosten unter tausend Euro.
Drücke dich nicht vor der Arbeit.
Kopier mir das bitte bis morgen zehnmal.
Kopieren Sie den Ausweis bitte beidseitig.
Wir können das nicht mehr rückgängig machen.
Speichern Sie Ihre Arbeit regelmäßig.
Den Speicher müssen wir noch aufräumen.
Pause machen wir um zwölf.
Stopp, das war nicht so gemeint.
Spiel nicht mit dem Feuer.
Spiel mir das Lied vom Tod.
Das nächste Lied widme ich meiner Frau.
Nächste Seite, bitte unterschreiben Sie dort.
Wechsel bitte die Reifen am Wochenende.
Wechsel zu einem anderen Anbieter lohnt sich.
Zeig mir, wie man eine Rechnung schreibt.
Zeig doch mal etwas Mitgefühl.
Zeig ihm den Weg zum Bahnhof.
Hol die Kinder um drei ab.
Bring mir bitte einen Kaffee.
Lade die Gäste für Samstag ein.
Starte in den Tag mit einem Lächeln.
Starte die Präsentation bei Folie drei und erkläre die Zahlen.
Sperr die Haustür ab, wenn du gehst.
Der Akku ist nach drei Stunden leer gewesen.
Hallo zusammen, anbei die Unterlagen für morgen.
Vielen Dank für Ihre Nachricht vom 12. Dezember.
Liebe Grüße aus dem Urlaub.
Können wir den Termin auf Donnerstag verschieben?
Ja, passt.
Okay, danke.
Nein, lass mal.
Ich melde mich morgen.
Mit freundlichen Grüßen
Das Meeting beginnt um 14 Uhr im großen Raum.
Kannst du das bitte zusammenfassen?
Übersetze den Text ins Englische.
Was kostet der Rechner bei Amazon?
Der Rechner ist abgestürzt.
Mein Editor speichert die Datei nicht.
Ich finde, wir sollten Chrome nicht mehr verwenden.
Das neue Fenster ist aus dreifach verglastem Glas.
Vergiss nicht, das Fenster zu schließen.
Das Programm schließt einfach.
Die App schließt.
Die Seite schließt.
Das Programm abschließen.
Der Schlüssel zum Fenster.
Die App Schlüssel.
The window closed.
The app closes.
Zu dem Programm.
Willst du das Fenster schließen?
Ich würde das Fenster schließen.
Mach das Internet aus.
Schreib Peter ich komme später.
Write John I'll be late.
Schreib kürzer.
Schreib größer.
Schreib nichts.
Schreib Milch auf.
Drück auf Löschen.
Tippe auf Löschen.
Drück auf Entfernen.
Press back.
Ich muss das mal bei Amazon suchen.
Ich will nicht mehr bei Amazon suchen.
Das kann man googlen.
Hast du das Fenster geschlossen?
Man kann den Explorer auch mit Windows E öffnen.
Google hat heute neue Zahlen vorgelegt.
Google wurde 1998 gegründet.
Amazon liefert morgen.
Spotify ist teurer geworden.
YouTube zeigt immer mehr Werbung.
Ein neuer Tab kostet nichts.
Open source software is great.
Open your mind to new ideas.
The store opens at nine.
Open the door and let the dog out.
Close your eyes and count to ten.
We are close to a deal.
Go back to sleep.
Go ahead and tell him what happened.
Going forward we need a better plan.
Scroll down is what the user has to do first.
Can you write an email to Sarah about the meeting?
Write me a short story about a dragon.
Write a function that sorts a list.
Type two diabetes is common.
Press releases go out on Monday.
Press on with the work.
Copy that, we are on our way.
Paste the recipe in the chat when you find it.
Save the date for our wedding.
Save me a seat please.
Play with the kids for a while.
Next time we should leave earlier.
Next week I'm on vacation.
Turn left at the traffic lights.
Turn down the offer politely.
Mute people cannot speak.
What time does the train leave?
What day works best for you?
Which windows let in the most light?
Take a break and drink some water.
Take the left lane.
Search for a new job, he said.
Find me the cheapest flight to Rome and book it.
Switch to a healthier diet.
Show me how to tie a tie.
Lock the door when you leave.
Volume two of the series is out now.
Delete all files in downloads.
Shut down the computer.
Refresh my memory, who was that?
Undo the damage before it is too late.
Zoom in on the details of the contract and tell me what is wrong.
"""


def rows(text):
    """(utterance, command, {argument: value} or the name meant) per line."""
    for line in text.strip().splitlines():
        said, command, rest = (p.strip() for p in (line + "||").split("|")[:3])
        pairs = dict(p.split("=", 1) for p in [rest] if "=" in p)
        yield said, command, pairs or rest


def invent(monkeypatch):
    """Puts the invented computer in the place of this one."""
    import pc_open
    import pc_windows
    programs, windows, files = [], [], []
    for name in (n.strip() for n in PROGRAMS.replace("\n", " ").split(";")):
        exe = next((e.strip() for n, _t, e in (w.split(";") for w in WINDOWS.splitlines()) if n == name), name.lower())
        programs.append(pc_open.Program(name, "id:" + name, f"C:\\Apps\\{exe}.exe", (),
                                        bool(pc_open.CHANGES.search(name) and name.startswith("Uninstall"))))
    for i, line in enumerate(WINDOWS.splitlines(), 1):
        program, title, exe = (p.strip() for p in line.split(";"))
        windows.append(pc_windows.Window(i, 100 + i, program, exe, title, 0, 0, 1200, 900, path=f"C:\\Apps\\{exe}.exe"))
    for path in (p.strip() for p in FILES.replace("\n", " ").split(";")):
        folder = path.endswith("/")
        path = path.rstrip("/")
        files.append(pc_open.Entry(path.rsplit("/", 1)[1], path, 1.7e9, folder))
    home = {row[0]: f"C:/Users/Anna/{row[1]}" for row in pc_open.FOLDERS}
    for name, value in (("IS_WINDOWS", True), ("programs", lambda fresh=False: programs),
                        ("files", lambda wait=0: files),
                        ("_folder_path", lambda row: row[2] if row[2].startswith("shell:") else home[row[0]]),
                        ("_drives", lambda: [("C:\\", "Windows"), ("D:\\", "Daten")]),
                        ("_search_index", lambda *a, **k: []),
                        ("_fresh", lambda folder: []), ("_recent", dict),
                        ("_handler", lambda what: ("C:\\Apps\\chrome.exe", "Google Chrome"))):
        monkeypatch.setattr(pc_open, name, value)
    real = pc_open.os.path.isdir
    monkeypatch.setattr(pc_open.os.path, "isdir", lambda p: str(p).startswith("C:/Users/Anna") or real(p))
    monkeypatch.setattr(pc_windows, "windows", lambda own=False: list(windows))
    monkeypatch.setattr(pc_windows, "front", lambda own=False: windows[0])
    monkeypatch.setattr(pc_windows, "why_not", lambda: "")
    pc_open._names_of.cache_clear()


def fits(command, name, want) -> bool:
    """Whether a command is the expected one, with the expected arguments."""
    if command is None or command.name != name:
        return False
    if isinstance(want, dict):
        return all(str(command.args.get(k)) == v for k, v in want.items())
    if not want or want == "*":
        return bool(command.matches) or not want
    if not command.matches:
        return False
    target = command.matches[0].target
    if target.kind == "search":
        import urllib.parse
        what, _, site = want.rpartition(" auf ")
        return target.detail == site and urllib.parse.quote_plus(what).lower() in target.where.lower()
    if want.startswith("Einstellungen: "):
        return target.kind == "settings" and target.name.split(": ")[-1] in _both(want.split(": ")[1])
    return target.name in _both(want)


def _both(name):
    """The German name with its English one, whichever the program shows now."""
    import pc_open
    rows = [(r[1], r[2]) for r in pc_open.SETTINGS] + [(r[0], r[1]) for r in pc_open.FOLDERS]
    return {name} | {other for pair in rows for other in pair if name in pair}
