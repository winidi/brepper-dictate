"""What can be opened on this computer, found by the words somebody said.

    find("den Rechner")               [Match(1.0, Target("program", "Rechner", …))]
    find("die letzte Datei in Downloads"), find("heise punkt de"),
    find("Bluetooth-Einstellungen"), find("such auf YouTube nach Katzen")
    clear(matches)                    the one to open without asking, or None
    open_target(target)               opens it and tells how it went

Words come from speech recognition, so names are compared by letters and by
sound: "Wott Säpp" is WhatsApp, "Eksel" is Excel, "Paint Punkt Net" is
Paint.NET. German and English names of the same program are the same program.
The score of a match says how sure it is; whoever calls opens a clear winner
and lets the person choose between near ties. Nothing good: no match, rather
than the wrong program.

Programs come from the Start menu's own list (all installed programs, Store
apps too, with the names shown there), on Linux from the .desktop files, on
macOS from the Applications folders. Folders and files: a walk over the
person's own folders with a limit on entries and time, held in memory, what
was opened lately, and Windows' own search index. All of it is read in the
background (warm()) and again when it is old.

What would run a program or script that came from somewhere (a file with a
dangerous ending, a program in Downloads, "Uninstall …") is never opened just
like that: target.ask holds the question to put first.

Knowing a Store app by its application id is an idea from Opensky's
windows-apps.js (MIT).
"""
import ctypes
import difflib
import functools
import heapq
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass, field, replace
from pathlib import Path

import core
import pc_windows
from i18n import tr
from pc_sites import SITES

IS_WINDOWS, IS_MACOS, IS_LINUX = pc_windows.IS_WINDOWS, pc_windows.IS_MACOS, pc_windows.IS_LINUX

GOOD = 0.74             # below this a match is not shown at all
SURE = 0.80             # from here on a winner is opened without asking
AHEAD = 0.06            # and it has to be this much better than the next one
PROGRAMS_AGE = 600      # seconds until the list of programs is read again
FILES_AGE = 900         # the same for folders and files
WALK_ENTRIES = 60_000   # limits of one walk over the person's folders
WALK_SECONDS = 12.0
WINDOW_WAIT = 8.0       # seconds a program gets to show its window
KINDS = ("program", "window", "settings", "folder", "site", "web", "search", "file")

# For tests, and for a browser other than the default one: [program, argument …].
BROWSER: list = []


@dataclass(frozen=True)
class Target:
    """One thing that can be opened. where: application id, path or address."""
    kind: str                       # one of KINDS
    name: str                       # as it is told to the person
    where: str = ""
    ask: str = ""                   # the question to put before opening it, "" for none
    detail: str = ""                # tells near ties apart: the folder of a file, the address of a site
    new: bool = False               # a new window even when one is open
    path: str = field(default="", compare=False)            # the program's file, where it is known
    window: object = field(default=None, compare=False)     # an open window of it


@dataclass(frozen=True)
class Match:
    score: float
    target: Target


@dataclass(frozen=True)
class Opened:
    ok: bool
    text: str                       # the sentence for the person
    window: object = None           # the window that came to the front


# ================================================================ comparing words
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "æ": "ae", "ø": "o"})


@functools.lru_cache(8192)
def fold(text: str) -> str:
    """Lower case, umlauts written out, no accents, only letters, digits and
    single spaces: "Datei-Explorer" -> "datei explorer"."""
    text = text.lower().translate(UMLAUTS)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9+#]+", " ", text).strip()


# Letters to sounds, read the German way (what the recognition writes) and the
# English way (how most program names are meant). Capitals are sounds of their
# own: S sch, C tsch, J dsch, X ch, A ei, O eu, U au. First match wins.
_GERMAN = [(r"tsch|tzsch", "C"), (r"dsch", "J"), (r"sch", "S"), (r"^s(?=[tp])", "S"), (r"chs|cks|ks|x", "ks"),
           (r"^ch(?=[lrao])", "k"), (r"ch", "X"), (r"ck|qu(?=$)", "k"), (r"qu", "kw"), (r"ph|pf|v", "f"),
           (r"tz|z|ts", "ts"), (r"th|dt", "t"), (r"c(?=[eiy])", "ts"), (r"c", "k"), (r"aeu|eu|oi|oy", "O"),
           (r"ei|ai|ay|ey", "A"), (r"au", "U"), (r"ou", "u"), (r"ie|ih|ieh", "i"), (r"ae", "e"), (r"oe", "o"),
           (r"ue|y", "i"), (r"(?<=[aeiou])h", ""), (r"j", "j"), (r"w", "w"), (r"er$", "a"), (r"b$", "p"), (r"d$", "t"),
           (r"g$", "k"), (r"dg", "J")]
_ENGLISH = [(r"tch|ch(?=[aeiou])(?!ro)", "C"), (r"sch", "sk"), (r"sh|tion$", "S"), (r"ch", "k"), (r"dge|j", "J"),
            (r"^g(?=[ei])", "J"), (r"g(?=e$)", "J"), (r"ph", "f"), (r"ck", "k"), (r"x", "ks"), (r"qu", "kw"),
            (r"^wh|wh", "w"), (r"v", "w"), (r"^kn", "n"), (r"^wr", "r"), (r"th", "s"), (r"c(?=[eiy])", "s"),
            (r"c", "k"), (r"z", "s"), (r"igh", "A"), (r"i(?=[bcdfgklmnprstvz]e$)", "A"),
            (r"y(?=[bcdfgklmnprstvz]e$)", "A"), (r"o(?=[bcdfgklmnprstvz]e$)", "o"),
            (r"a(?=[bcdfgklmnprstvz]e$)", "e"), (r"u(?=[bcdfgklmnprstvz]e$)", "u"), (r"ea|ee|ie", "i"),
            (r"oo|ew|ou(?=[bpt])", "u"), (r"ou|ow", "U"), (r"au|aw", "o"), (r"oa", "o"), (r"ai|ay|ey$", "e"),
            (r"oi|oy", "O"),
            (r"er$|or$", "a"), (r"^you", "ju"), (r"y$", "i"), (r"y", "i"), (r"(?<=[aeiou])e$|(?<=[a-z]{2})e$", ""),
            (r"u(?=[bcdfgklmnprstvz]{1,2}(?:$|[aeiou]))", "a"), (r"b$", "p"), (r"d$", "t"), (r"g$", "k")]
_VOWELS = set("aeiouAOU")
_CLOSE = {frozenset(p) for p in ("ae", "ei", "ou", "oU", "uU", "aU", "eA", "iA", "aA", "ao", "OA", "ui", "oa",
                                 "bp", "dt", "gk", "sz", "fw", "SC", "SJ", "CJ", "sS", "kX", "SX", "mn", "ij", "bw",
                                 "Jj", "Jk", "Cs", "gX", "Js")}


def _read(word, rules):
    out, i = [], 0
    while i < len(word):
        for pattern, sound in rules:
            m = pattern.match(word, i)
            if m and m.end() > i:
                out.append(sound)
                i = m.end()
                break
        else:
            out.append(word[i])
            i += 1
    return re.sub(r"([a-zA-Z])\1+", r"\1", "".join(out))


_GERMAN = [(re.compile(p.replace("^", r"\A")), s) for p, s in _GERMAN]
_ENGLISH = [(re.compile(p.replace("^", r"\A")), s) for p, s in _ENGLISH]


@functools.lru_cache(16384)
def sounds(word: str) -> tuple:
    """How a folded word may sound: read as German and as English."""
    return tuple(dict.fromkeys((_read(word, _GERMAN), _read(word, _ENGLISH))))


def _swap(x, y):
    if x == y:
        return 0.0
    if frozenset((x, y)) in _CLOSE:
        return 0.3
    return 0.5 if x in _VOWELS and y in _VOWELS else 1.0


_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789SCJXAOU+#"
_SWAP = {(x, y): _swap(x, y) for x in _ALPHABET for y in _ALPHABET}
_GONE = {x: 0.55 if x in _VOWELS or x == "h" else 1.0 for x in _ALPHABET}


def _distance(a, b, limit):
    """Edit distance where a vowel is cheap and near sounds are cheaper; 99
    as soon as it is sure to be over the limit."""
    row = [0.0]
    for c in b:
        row.append(row[-1] + _GONE[c])
    for x in a:
        gone = _GONE[x]
        left = row[0] + gone
        new, least, j = [left], left, 0
        for y in b:
            cost = row[j] + _SWAP[x, y]
            j += 1
            other = row[j] + gone
            if other < cost:
                cost = other
            other = left + _GONE[y]
            if other < cost:
                cost = other
            new.append(cost)
            left = cost
            if cost < least:
                least = cost
        if least > limit:
            return 99.0
        row = new
    return row[-1]


# Consonants that recognition mixes up count as one here.
_FRAME = str.maketrans("bdgzvwmJCXq", "ptksffnSSkk", "aeiouAOUhj")


_BIT = {c: 6 * i for i, c in enumerate("bcdfgklmnpqrstvwxzSCJXUptksfn0123456789")}


@functools.lru_cache(65536)
def _frames(word):
    """The consonants of a word as it may sound, for a quick look whether two
    words can be alike at all: a set of bits (the first k, the second k …),
    the different ones, and how many there are."""
    found = set()
    for sound in {s.translate(_FRAME) for s in sounds(word)}:
        bits, seen = 0, {}
        for c in sound:
            nth = seen[c] = seen.get(c, -1) + 1
            bits |= 1 << _BIT.get(c, 0) + min(nth, 5)
        found.add((bits, frozenset(sound), len(sound)))
    return tuple(found)


def _hopeless(said, name, most):
    """most: how much the two may differ; a wrong consonant costs 1."""
    for bits, one, size in _frames(said):
        for others, other, length in _frames(name):
            n = max(size, length)
            if n < 2:
                return False
            if (bits & ~others).bit_count() <= most and (others & ~bits).bit_count() <= most \
                    and len(one & other) * 2 >= len(one | other) and abs(size - length) * 2 <= n:
                return False
    return True


def _other_beginning(said, name) -> bool:
    """Compounds that share only their end are different things: "zwei
    Bildschirme" is not the "Sperrbildschirm", however many letters agree."""
    a, b = (re.sub(r"(?:en|e|n|s)$", "", w) for w in (said, name))
    same = len(os.path.commonprefix((a[::-1], b[::-1])))
    a, b = a[:len(a) - same], b[:len(b) - same]
    return same >= 6 and min(len(a), len(b)) >= 3 and _distance(a, b, 99) > 0.5 * max(len(a), len(b))


@functools.lru_cache(65536)
def alike(said: str, name: str) -> float:
    """How alike two folded words are, by letters or by sound: 1.0 the same,
    0 not at all. Short words have to match better."""
    if said == name:
        return 1.0
    if not said or not name or said.isdigit() or name.isdigit():
        return 0.0
    n = max(len(said), len(name))
    # Two letters of three right is chance, eight of ten is not.
    floor = 0.86 if n <= 3 else 0.78 if n <= 5 else 0.70
    if abs(len(said) - len(name)) > 0.6 * n or _hopeless(said, name, (1 - floor) * n + 0.01):
        return 0.0
    best = 1 - _distance(said, name, (1 - floor) * n) / n
    for a in sounds(said):
        for b in sounds(name):
            m = max(len(a), len(b), 1)
            if m > 2:
                best = max(best, 1 - _distance(a, b, (1 - max(floor, best)) * m) / m)
            elif a == b:
                best = 1.0
    return 0.0 if best < floor or _other_beginning(said, name) else min(0.97, best)


# The names of letters, as recognition writes an abbreviation said letter by letter.
_LETTERS = dict(line.split("=") for line in """a=a ah=a be=b bee=b ce=c zeh=c see=c de=d deh=d dee=d e=e eh=e ef=f eff=f
    ge=g geh=g gee=j ha=h aitch=h i=i ih=i jot=j jay=j ka=k kah=k kay=k el=l ell=l em=m emm=m en=n enn=n o=o oh=o pe=p
    peh=p pee=p ku=q kuh=q cue=q er=r es=s ess=s te=t tee=t u=u uh=u vau=v fau=v vee=v we=w weh=w ix=x ex=x ypsilon=y
    zet=z zett=z""".split())


def spelled(said: str) -> str:
    """"oh be es", "v l c" -> "obs", "vlc"; "" for anything else."""
    tokens = said.split()
    letters = [t if len(t) == 1 else _LETTERS.get(t, "") for t in tokens]
    return "".join(letters) if len(tokens) > 1 and all(letters) else ""


# Words in a name that say little: said or not, it is the same program.
_WEAK = {"microsoft", "windows", "google", "adobe", "app", "desktop", "the", "der", "die", "das", "for", "fuer", "von",
         "und", "and", "of", "studio", "start", "x86", "x64", "64bit", "32bit", "bit", "browser", "de", "com", "www",
         "pro",
         "workplace", "client", "launcher", "personal", "free", "edition"}


def _weight(token):
    if token.isdigit() or token in _WEAK:
        return 0.6
    return min(8, len(token)) + 1.0


def likeness(said: str, name: str) -> float:
    """How well what was said names this: 1.0 the very name, less when only
    part of the name was said or when it only sounds alike, 0 for no."""
    said, whole = fold(said), name
    name = fold(re.sub(r"\(.*?\)|\b\d+[- ]?bit\b", " ", name) or name)
    if not said or not name:
        return 0.0
    if "(" in whole and fold(whole) != name and said != fold(whole):
        return round(0.975 * likeness(said, name), 4)         # "PowerShell" before "PowerShell (x86)"
    if said == name:
        return 1.0
    s_joined, n_joined = said.replace(" ", ""), name.replace(" ", "")
    if s_joined == n_joined:
        return 0.995
    s_tokens, n_tokens = said.split(), name.split()
    best = 0.0
    if len(s_joined) > 3:                           # recognition splits and joins words as it likes
        best = 0.97 * alike(s_joined, n_joined)
        core_name = "".join(t for t in n_tokens if t not in _WEAK)
        if core_name and core_name != n_joined:
            best = max(best, 0.95 * alike(s_joined, core_name))
    # Word by word: every word said has to be found in the name.
    left = list(range(len(n_tokens)))
    got = total = 0.0
    used = set()
    i = 0
    while i < len(s_tokens):
        token = s_tokens[i]
        weight = _weight(token)
        quality, where = max(((alike(token, n_tokens[j]), -j) for j in left), default=(0.0, 0))
        where, took = [-where], 1
        # "vs code": first letters of words that follow each other.
        if quality < 0.9 and 2 <= len(token) <= 4 and token.isalpha():
            for j in range(len(n_tokens) - len(token) + 1):
                span = list(range(j, j + len(token)))
                if all(k in left for k in span) and all(n_tokens[k][:1] == c for k, c in zip(span, token)):
                    quality, where = 0.95, span
                    break
        # "power point" for "powerpoint", "bild schirm" for "bildschirm".
        if quality < 0.9 and i + 1 < len(s_tokens):
            pair = token + s_tokens[i + 1]
            q2, j2 = max(((alike(pair, n_tokens[j]), -j) for j in left), default=(0.0, 0))
            if q2 > max(quality, 0.8):
                quality, where, took = q2 * 0.99, [-j2], 2
                weight = _weight(pair)
        # "nachtlauf" in "nachtlaufprotokoll": the start of a longer word.
        if quality < 0.8 and len(token) >= 4:
            starts = [j for j in left if n_tokens[j].startswith(token)]
            if starts:
                quality, where = 0.82, starts[:1]
        total += weight
        got += weight * quality
        if quality:
            used.update(where)
            left = [j for j in left if j not in where]
        i += took
    if total and got:
        said_share = got / total
        name_total = sum(_weight(t) for t in n_tokens)
        name_share = sum(_weight(n_tokens[j]) for j in used) / name_total
        # A word that is not in the name counts double: "Editor für Videos" is not the Editor.
        score = max(0.0, 1 - 1.6 * (1 - said_share)) * (0.80 + 0.19 * name_share)
        best = max(best, score)
    return min(0.99, best)


# ============================================================== what goes by which name
# The same program under its German, English and everyday names. The first
# word of a line that is installed gives all the others their target.
SAME = [line.split(", ") for line in """\
rechner, taschenrechner, calculator, calc
editor, notepad, notizblock, texteditor, text editor, windows editor
einstellungen, settings, windows einstellungen, systemeinstellungen, pc einstellungen, system settings
explorer, datei explorer, dateiexplorer, file explorer, windows explorer, dateimanager, dateien, meine dateien, files, finder
systemsteuerung, control panel
eingabeaufforderung, command prompt, cmd, kommandozeile, konsole
terminal, windows terminal, command line
windows powershell, powershell, power shell
kamera, camera, webcam
uhr, clock, wecker, alarm, uhr und wecker, stoppuhr, alarms clock, timer
kurznotizen, sticky notes, haftnotizen, notizzettel, klebezettel
medienwiedergabe, media player, mediaplayer, windows media player, films tv, filme und tv
fotos, photos, bildanzeige, microsoft fotos, windows fotos
wetter, weather, wettervorhersage, wetterbericht, weather forecast
paint, mspaint, malprogramm, zeichenprogramm, drawing program
kalender, calendar
bildschirmlupe, lupe, magnifier
bildschirmtastatur, on screen keyboard
sprachausgabe, narrator
zeichentabelle, character map, sonderzeichen
audiorekorder, sound recorder, voice recorder, sprachrekorder, sprachaufnahme, diktiergeraet
remotedesktopverbindung, remote desktop connection, remote desktop, remotedesktop
task manager, taskmanager, taskmgr
registrierungs editor, registry editor, regedit, registry
geraete manager, device manager
ausfuehren, run
snipping tool, ausschneiden und skizzieren, snip sketch, bildschirmausschnitt
microsoft store, store, windows store, app store
windows sicherheit, windows security, defender, windows defender, virenschutz
smartphone link, phone link, ihr smartphone, your phone
schnellhilfe, quick assist
datentraegerbereinigung, disk cleanup
datentraegerverwaltung, disk management
ressourcenmonitor, resource monitor
ereignisanzeige, event viewer
aufgabenplanung, task scheduler
dienste, services
computerverwaltung, computer management
systeminformationen, system information
leistungsueberwachung, performance monitor
netzwerkverbindungen, network connections
lautstaerkemixer, volume mixer
microsoft to do, to do, todo, to do liste, aufgabenliste
visual studio code, vs code, vscode
word, microsoft word, winword
excel, microsoft excel
powerpoint, microsoft powerpoint
outlook, microsoft outlook
firefox, mozilla firefox
thunderbird, mozilla thunderbird
chrome, google chrome
edge, microsoft edge
brave, brave browser
vlc, vlc media player, vlc player
teams, microsoft teams
steam, steam launcher
xbox, xbox app
libreoffice writer, writer, libre office writer
libreoffice calc, libre office calc
adobe acrobat, acrobat reader, adobe reader, acrobat
textedit, text edit
system preferences, systemeinstellungen""".splitlines()]

_PROGRAM_NAMES = {name for line in SAME for name in line}

# Tools of Windows that the Start menu does not list.
WINDOWS_TOOLS = [("Geräte-Manager", "devmgmt.msc"), ("Datenträgerverwaltung", "diskmgmt.msc"),
                 ("Netzwerkverbindungen", "ncpa.cpl"), ("Energieoptionen", "powercfg.cpl"),
                 ("Programme und Features", "appwiz.cpl"), ("Lautstärkemixer", "sndvol.exe"),
                 ("Task-Manager", "taskmgr.exe"), ("Eingabeaufforderung", "cmd.exe"),
                 ("Systemsteuerung", "control.exe"), ("Registrierungs-Editor", "regedit.exe"),
                 ("Zeichentabelle", "charmap.exe"), ("Bildschirmtastatur", "osk.exe"),
                 ("Bildschirmlupe", "magnify.exe"), ("Systeminformationen", "msinfo32.exe")]

# Pages of the Windows settings: address, title in German and English, more names.
SETTINGS = [tuple(p.strip() for p in line.split("|")) for line in """\
display|Anzeige|Display|bildschirm; monitor; mehrere bildschirme; zweiter bildschirm; multiple displays; helligkeit; bildschirmhelligkeit; brightness; screen; aufloesung; bildschirmaufloesung; resolution; skalierung; screen brightness
nightlight|Nachtmodus|Night light|blaulichtfilter; nachtlicht; blue light
sound|Sound|Sound|ton; lautstaerke; audio; lautsprecher; volume; klang; soundeinstellung
apps-volume|Lautstärkemixer|Volume mixer|lautstaerke der programme; app lautstaerke
notifications|Benachrichtigungen|Notifications|mitteilungen; mitteilungszentrale
quiethours|Fokus|Focus|fokusmodus; focus mode; nicht stoeren; do not disturb; fokusassistent
powersleep|Energie|Power|energiesparen; energie sparen; akku; stromsparen; ruhezustand; standby; sleep; battery; bildschirm aus
storagesense|Speicher|Storage|speicherplatz; festplattenspeicher; speicherplatz anzeigen; disk space
multitasking|Multitasking|Multitasking|fenster andocken; virtuelle desktops
clipboard|Zwischenablage|Clipboard|zwischenablageverlauf
remotedesktop|Remotedesktop|Remote desktop|
about|Info|About|ueber diesen pc; systeminfo; computername; about this pc; pc infos; geraeteinformationen
activation|Aktivierung|Activation|windows aktivierung; produktkey
recovery|Wiederherstellung|Recovery|pc zuruecksetzen
troubleshoot|Problembehandlung|Troubleshoot|problembehebung; fehlerbehebung
bluetooth|Bluetooth|Bluetooth|bluetooth geraete; bluetooth und geraete; kopfhoerer verbinden; bluetooth devices
printers|Drucker und Scanner|Printers & scanners|drucker; printer; scanner; druckereinstellung
mousetouchpad|Maus|Mouse|mauszeiger geschwindigkeit; maustaste
devices-touchpad|Touchpad|Touchpad|
typing|Eingabe|Typing|rechtschreibung; autokorrektur; tastatureinstellung
autoplay|Automatische Wiedergabe|AutoPlay|
usb|USB|USB|
network-status|Netzwerk und Internet|Network & internet|netzwerk; internet; internetverbindung; network
network-wifi|WLAN|Wi-Fi|wifi; w lan; wi fi; drahtlos; funknetz; wlan netz; wireless
network-ethernet|Ethernet|Ethernet|lan; netzwerkkabel
network-vpn|VPN|VPN|
network-mobilehotspot|Mobiler Hotspot|Mobile hotspot|hotspot
network-airplanemode|Flugmodus|Airplane mode|flugzeugmodus
network-proxy|Proxy|Proxy|proxyserver
datausage|Datennutzung|Data usage|datenverbrauch
personalization|Personalisierung|Personalization|aussehen; design; anpassen
personalization-background|Hintergrund|Background|hintergrundbild; desktophintergrund; wallpaper; bildschirmhintergrund; desktopbild
colors|Farben|Colors|dunkler modus; dunkelmodus; dark mode; akzentfarbe; heller modus
themes|Designs|Themes|thema
lockscreen|Sperrbildschirm|Lock screen|
taskbar|Taskleiste|Taskbar|
personalization-start|Startmenü|Start menu|start
fonts|Schriftarten|Fonts|schriften
appsfeatures|Installierte Apps|Installed apps|apps; apps und features; programme deinstallieren; installierte programme; app einstellung; programme
defaultapps|Standard-Apps|Default apps|standardprogramme; standardbrowser; standardbrowser aendern; default browser
optionalfeatures|Optionale Features|Optional features|
startupapps|Autostart|Startup apps|autostart programme; startup; programme beim start
yourinfo|Ihre Infos|Your info|mein konto; benutzerkonto; konto; account
emailandaccounts|E-Mail und Konten|Email & accounts|konten; accounts
signinoptions|Anmeldeoptionen|Sign-in options|windows hello; pin aendern; anmeldung; fingerabdruck; sign in; kennwort aendern
otherusers|Andere Benutzer|Other users|weitere benutzer; familie und andere benutzer; benutzerkonten; benutzer
backup|Windows-Sicherung|Windows backup|sicherung; datensicherung; backup
dateandtime|Datum und Uhrzeit|Date & time|datum; uhrzeit; zeitzone; zeit; date and time; time zone
regionlanguage|Sprache und Region|Language & region|sprache; region; tastaturlayout; sprachpakete; language
speech|Spracheingabe|Speech|spracherkennung
gaming-gamemode|Spielmodus|Game mode|game modus
easeofaccess|Barrierefreiheit|Accessibility|bedienungshilfen; erleichterte bedienung
easeofaccess-display|Textgröße|Text size|schriftgroesse; groessere schrift; text groesser; font size
easeofaccess-visualeffects|Visuelle Effekte|Visual effects|animationseffekte; transparenz
easeofaccess-mousepointer|Mauszeiger|Mouse pointer|mauszeiger groesse; zeiger; cursor
easeofaccess-magnifier|Bildschirmlupe|Magnifier|
easeofaccess-colorfilter|Farbfilter|Color filters|
easeofaccess-highcontrast|Kontrastdesigns|Contrast themes|kontrast; hoher kontrast; high contrast
easeofaccess-narrator|Sprachausgabe|Narrator|
easeofaccess-keyboard|Tastatur|Keyboard|einrastfunktion; sticky keys; bildschirmtastatur; tasten
privacy|Datenschutz und Sicherheit|Privacy & security|datenschutz; privatsphaere; privacy; sicherheit
privacy-webcam|Kamera|Camera|kamerazugriff; webcam; kamera berechtigung
privacy-microphone|Mikrofon|Microphone|mikrofonzugriff; mikro; mikrofon berechtigung
privacy-location|Standort|Location|ortung; gps
windowsupdate|Windows Update|Windows Update|update; updates; nach updates suchen; aktualisierung; windows aktualisieren; check for updates
windowsdefender|Windows-Sicherheit|Windows Security|virenschutz; firewall; defender
findmydevice|Mein Gerät suchen|Find my device|
developers|Für Entwickler|For developers|entwickler; entwicklermodus; developer mode
""".strip().splitlines()]

# Folders everybody has: name, English name, known folder id (Windows), sub-folder of home elsewhere, more names.
# "asked": only when a folder was asked for, as the name alone means something else ("Öffne den Autostart": the
# settings).
FOLDERS = [tuple(p.strip() for p in line.split("|")) for line in """\
Downloads|Downloads|{374DE290-123F-4565-9164-39C4925E467B}|Downloads|download; heruntergeladene dateien; downloaded files; heruntergeladenes; heruntergeladen
Dokumente|Documents|{FDD39AD0-238F-46AF-ADB4-6C85480369C7}|Documents|eigene dokumente; eigene dateien; my documents; dokumentenordner; dokument; unterlagen
Bilder|Pictures|{33E28130-4E1E-4676-835A-98395C3BC3BB}|Pictures|eigene bilder; fotos; photos; fotoordner; my pictures; images; bild; foto
Videos|Videos|{18989B1D-99B5-455B-841C-AB7C74E4DDFC}|Videos|filme; eigene videos; movies; video
Musik|Music|{4BD8D571-6D19-48D3-BE97-422220080E43}|Music|eigene musik; my music; lieder; songs
Desktop|Desktop|{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}|Desktop|schreibtisch; arbeitsflaeche
Screenshots|Screenshots|{B7BEDE81-DF94-4682-A7D8-57A52620B86F}|Pictures/Screenshots|bildschirmfotos; bildschirmaufnahmen
OneDrive|OneDrive|{A52BBA46-E9E1-435F-B3D9-28DAA648C0F6}|OneDrive|one drive
Benutzerordner|User folder|{5E6C858F-0E22-4760-9AFE-EA3317B67173}|.|persoenlicher ordner; home; home verzeichnis; heimatverzeichnis; benutzerverzeichnis; home folder; user folder
Papierkorb|Recycle Bin|shell:RecycleBinFolder|.local/share/Trash/files|trash; muelleimer; muell; bin
Dieser PC|This PC|shell:MyComputerFolder|/|arbeitsplatz; mein computer; my computer; computer; laufwerke; festplatten
Programme|Program Files|{6D809377-6AF0-444B-8957-A3773F02200E}|/usr/share/applications|programmordner; program files
Autostart|Startup|{B97D20BB-F46A-4C97-BA10-5E3608430854}|.config/autostart|startup; autostart programme|asked
Schriftarten|Fonts|{FD228CB7-AE11-4AE3-864C-16F3910AB8FE}|.local/share/fonts|schriften|asked
AppData|AppData|{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}|.config|app data; roaming; anwendungsdaten; programmdaten|asked
Lokales AppData|Local AppData|{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}|.local/share|appdata local; lokale anwendungsdaten|asked
Temp|Temp|%TEMP%|/tmp|temporaer; temporaere dateien; temporary files; tmp|asked
Eigene Aufnahmen|Camera Roll|{AB5FB87B-7CE2-4F83-915D-550846C9537B}|Pictures/Camera Roll|kameraaufnahmen; kamerabilder|asked""".splitlines()]

# Endings of files by what people call them.
TYPES = {
    "pdf": ("pdf",), "bild": ("jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tif", "tiff", "svg"),
    "video": ("mp4", "mkv", "mov", "avi", "webm", "m4v", "wmv"),
    "musik": ("mp3", "wav", "flac", "m4a", "ogg", "aac", "wma"),
    "word": ("docx", "doc", "odt", "rtf"), "excel": ("xlsx", "xls", "ods", "csv", "xlsm"),
    "praesentation": ("pptx", "ppt", "odp", "key"), "text": ("txt", "md", "log", "rtf"),
    "zip": ("zip", "7z", "rar", "tar", "gz"),
}
TYPES["dokument"] = TYPES["pdf"] + TYPES["word"] + TYPES["text"] + TYPES["excel"] + TYPES["praesentation"]
TYPE_WORDS = {
    "pdf": "pdf", "pdfs": "pdf", "bild": "bild", "bilder": "bild", "foto": "bild", "fotos": "bild", "picture": "bild",
    "photo": "bild", "image": "bild", "screenshot": "bild", "bildschirmfoto": "bild", "video": "video",
    "film": "video", "movie": "video", "clip": "video", "aufnahme": "video", "lied": "musik", "song": "musik",
    "word": "word", "excel": "excel", "tabelle": "excel", "exceltabelle": "excel", "spreadsheet": "excel",
    "worddokument": "word", "worddatei": "word", "exceldatei": "excel", "pdfdatei": "pdf", "textdatei": "text",
    "powerpoint": "praesentation", "praesentation": "praesentation", "presentation": "praesentation",
    "zip": "zip", "zipdatei": "zip", "dokument": "dokument", "document": "dokument",
}
# Files that run something when they are opened.
DANGEROUS = set("""exe msi msix msixbundle appx appxbundle appinstaller com scr pif bat cmd ps1 psm1 psd1 vb vbs vbe js jse
    mjs ws wsf wsh wsc hta cpl msc jar reg inf scf lnk url website gadget application chm iso img vhd vhdx py pyw sh bash
    run command desktop deb rpm appimage dmg pkg rb pl ahk xll
    msp mst msu msh ps1xml psc1 pssc cdxml sct settingcontent-ms library-ms search-ms appref-ms appcontent-ms theme
    themepack deskthemepack diagcab ppkg wsl jnlp pyc pyo pyz pyzw mpkg app scpt applescript workflow action prefpane
    terminal tool fileloc inetloc""".split())
# What Windows tries when a name without an ending is opened, before the file or folder of that very name.
TRIED_FIRST = ("pif", "com", "exe", "bat", "lnk", "cmd")
# Entries of the Start menu that change the computer when they are started.
CHANGES = re.compile(r"\b(?:un|de)?-?install|uninst|deinstall|\b(?:setup|update[rs]?|upgrade|remove|entfernen|"
                     r"reset|zurücksetzen|repair|reparieren|format|turn .* (?:on|off)|regedit|registr)|"
                     r"\bservice (?:start|stop)|\bdaemon|^stop\b", re.I)
# Papers that come with a program: found, but after the program itself.
PAPERS = re.compile(r"\b(?:read ?me|manuals?|handbuch|help|hilfe|docs?|documentation|dokumentation|license|lizenz|"
                    r"changelog|release notes|faqs?|samples?|home ?page|website|support|web ?site|copying|news|"
                    r"reference|privater? |private|privates?|konfiguration|configuration)\b", re.I)


# ==================================================================== programs
@dataclass(frozen=True)
class Program:
    name: str                   # as the Start menu shows it
    where: str                  # application id (Windows), file (.desktop, .app)
    path: str = ""              # the program's file
    aliases: tuple = ()
    minor: bool = False         # papers, uninstallers


_lock = threading.RLock()
_programs: list = []
_programs_at = 0.0
_programs_ready = threading.Event()


def _com_items(com, folder):
    """The items of a shell folder."""
    ways = (ctypes.c_void_p, None), (ctypes.c_void_p,
                                     ctypes.addressof(com.guid("{94F60519-2850-4924-AA5A-D15E84868039}"))), \
        (ctypes.c_void_p, ctypes.addressof(com.guid("{70629033-E363-4A28-A567-0DB78006E6D7}")))
    items = com.obj(folder, 3, *ways)                                   # BindToHandler(BHID_EnumItems)
    while True:
        out, n = ctypes.c_void_p(), ctypes.c_ulong()
        got = com.call(items, 3, (ctypes.c_ulong, 1), (ctypes.c_void_p, ctypes.addressof(out)),
                       (ctypes.c_void_p, ctypes.addressof(n)))
        if got != 0 or not out.value:
            return
        yield com.keep(out.value)


def _shell_item(com, name):
    out = ctypes.c_void_p()
    shell = ctypes.WinDLL("shell32")
    hr = shell.SHCreateItemFromParsingName(ctypes.c_wchar_p(name), None,
                                           ctypes.byref(com.guid(pc_windows.IID_SHELL_ITEM)), ctypes.byref(out))
    return com.keep(out.value) if hr == 0 and out.value else None


PARSING_NAME = ctypes.c_int(0x80018001).value               # SIGDN_PARENTRELATIVEPARSING
_FILE_PATH = ctypes.c_int(0x80058000).value                 # SIGDN_FILESYSPATH
_LINK_TARGET = ("{B9B4B3FC-2B51-4A42-B5D8-324146AFCF25}", 2)
_LINK_ARGUMENTS = ("{436F2667-14E2-4FEB-B30A-146C53B5B674}", 100)


def _start_menu_names():
    """The English file names behind the names the Start menu shows:
    {"Remotedesktopverbindung": "Remote Desktop Connection"}."""
    names = {}
    roots = [Path(os.environ.get(v) or "?") / "Microsoft/Windows/Start "
             "Menu/Programs" for v in ("ProgramData", "APPDATA")]
    with pc_windows.Com() as com:
        for root in roots:
            for link in root.rglob("*.lnk"):
                item = _shell_item(com, str(link))
                shown = com.text(item, 5, (ctypes.c_int, 0)) if item else ""
                if shown and fold(shown) != fold(link.stem):
                    names[shown] = link.stem
    return names


def _windows_programs():
    try:
        english = _start_menu_names()
    except Exception:  # noqa: BLE001
        core.log.debug("no English names from the Start menu", exc_info=True)
        english = {}
    found = []
    with pc_windows.Com() as com:
        out = ctypes.c_void_p()
        ctypes.WinDLL("shell32").SHGetKnownFolderItem(
            ctypes.byref(com.guid(pc_windows.APPS_FOLDER)), 0, None, ctypes.byref(com.guid(pc_windows.IID_SHELL_ITEM)),
            ctypes.byref(out))
        for item in _com_items(com, com.keep(out.value)):
            name = com.text(item, 5, (ctypes.c_int, 0))
            ident = com.text(item, 5, (ctypes.c_int, PARSING_NAME))
            if not name or not ident:
                continue
            path = args = ""
            try:
                store = com.obj(com.query(item, "{7E9FB0D3-919F-4307-AB2E-9B1860310C93}"), 8, (ctypes.c_int, 0),
                                (ctypes.c_void_p, ctypes.addressof(com.guid(pc_windows.IID_PROPERTY_STORE))))
                path = com.prop(store, *_LINK_TARGET)
                path = "" if path.startswith("::") else path            # a place of Windows, not a file
                args = com.prop(store, *_LINK_ARGUMENTS)
            except OSError:
                pass
            aliases = [english[name]] if name in english else []
            package = re.match(r"(?:[\w-]+\.)+?(?:Windows|Microsoft)?([A-Z][A-Za-z]+)_\w+!", ident)
            if package:                             # "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"
                aliases.append(package.group(1))
            elif path and not args:                 # "obs64" for OBS; not for what runs through another program
                stem = Path(path).stem
                if path.lower().endswith(".exe") and len(stem) > 2:
                    aliases.append(stem)
            ending = Path(path or ident).suffix.lower().lstrip(".")
            # ("Microsoft News" is a Store app and no paper beside a program.)
            minor = bool("!" not in ident and PAPERS.search(name) or CHANGES.search(name)) or ident.startswith("http") \
                or ending in ("txt", "pdf", "html", "htm", "url", "chm") or bool(path and not ending)
            found.append(Program(name, ident, path, tuple(dict.fromkeys(aliases)), minor))
    root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    known = {fold(p.name) for p in found}
    for name, file in WINDOWS_TOOLS:
        path = root / "System32" / file
        if fold(name) not in known and (path.exists() or (root / file).exists()):
            found.append(Program(name, str(path if path.exists() else root / file), str(path), (path.stem,)))
    found += _app_paths({Path(p.path).name.lower() for p in found if p.path} | {fold(p.name) for p in found})
    return found


def _app_paths(known):
    """Programs that registered their file under "App Paths" and are not in
    the Start menu (portable ones, old installers)."""
    import winreg
    found = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths") as key:
                names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
                paths = []
                for name in names:
                    try:
                        paths.append(winreg.QueryValue(key, name))
                    except OSError:
                        continue
        except OSError:
            continue
        for path in paths:
            path = os.path.expandvars((path or "").strip('"'))
            if Path(path).name.lower() in known or not path.lower().endswith(".exe") or not os.path.isfile(path) \
                    or "\\internet explorer\\" in path.lower():         # opens Edge since Windows 11
                continue
            name = pc_windows.file_description(path) or Path(path).stem
            if fold(name) in known or "windowsapps" in path.lower():
                continue
            known.add(Path(path).name.lower())
            found.append(Program(name, path, path, (Path(path).stem,), bool(CHANGES.search(name))))
    return found


def parse_desktop(text: str, language="de") -> dict:
    """The [Desktop Entry] part of a .desktop file: {"Name", "Name[de]", "Exec" …}."""
    values, on = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            on = line == "[Desktop Entry]"
        elif on and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values.setdefault(key.strip(), value.strip())
    values["shown"] = values.get(f"Name[{language}]") or values.get("Name", "")
    return values


def _linux_programs():
    from i18n import language
    found, seen = [], set()
    roots = [os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")]
    roots += (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    roots += ["/var/lib/flatpak/exports/share", os.path.expanduser("~/.local/share/flatpak/exports/share"),
              "/var/lib/snapd/desktop"]
    for root in dict.fromkeys(roots):
        for file in sorted(Path(root, "applications").glob("**/*.desktop")):
            if file.name in seen:
                continue
            seen.add(file.name)
            try:
                entry = parse_desktop(file.read_text(encoding="utf-8", errors="replace"), language())
            except OSError:
                continue
            if entry.get("NoDisplay") == "true" or entry.get("Hidden") == "true" or not entry["shown"]:
                continue
            exe = re.sub(r"\s+%\w", "", entry.get("Exec", "")).strip()
            more = [entry.get(k, "") for k in ("Name", f"GenericName[{language()}]", "GenericName")]
            found.append(Program(entry["shown"], str(file), exe.split(" ")[0].strip('"'),
                                 tuple(dict.fromkeys(m for m in more if m and m != entry["shown"]))))
    return found


def _mac_programs():
    found = []
    for root in ("/Applications", "/System/Applications", "/System/Applications/Utilities", "/Applications/Utilities",
                 os.path.expanduser("~/Applications")):
        for app in Path(root).glob("*.app"):
            found.append(Program(app.stem, str(app), str(app)))
    return found


def programs(fresh=False) -> list:
    """All installed programs; read once, then again in the background when
    the list is old."""
    global _programs, _programs_at
    with _lock:
        if _programs and not fresh:
            if time.monotonic() - _programs_at > PROGRAMS_AGE:
                _programs_at = time.monotonic()
                threading.Thread(target=programs, args=(True,), name="programs", daemon=True).start()
            return _programs
    try:
        found = _windows_programs() if IS_WINDOWS else _mac_programs() if IS_MACOS else _linux_programs()
    except Exception:  # noqa: BLE001
        core.log.exception("could not read the installed programs")
        found = []
    with _lock:
        if found or not _programs:
            _programs = found
        _programs_at = time.monotonic()
        _names_of.cache_clear()
        return _programs


@functools.lru_cache(2048)
def _names_of(program) -> tuple:
    """All names a program answers to, each with how sure it is by it."""
    own = [program.name, *program.aliases]
    less = 0.97 if "(" in program.name else 1.0             # "PowerShell" before "PowerShell (x86)"
    names = [(program.name, 1.0)] + [(a, 0.97 * less) for a in program.aliases]
    folded = {fold(n) for n in own}
    for line in SAME:
        if folded & set(line):
            names += [(other, 0.985 * less) for other in line if other not in folded]
    return tuple(names)


def _best_name(said, names) -> float:
    """likeness() to the best of several names [(name, how sure)], the first
    being the proper one. Of the others the whole name has to be said:
    "Fenster" is not "Fenster andocken"."""
    best = 0.0
    for i, (name, sure) in enumerate(names):
        if best >= sure:
            continue
        score = likeness(said, name) * sure
        if i and score > best and len(said) < 0.7 * len(fold(name)):
            score *= 0.8
        best = max(best, score)
    return best


def _handler(what):
    """(file, name) of the program that opens this kind of address by default."""
    if not IS_WINDOWS:
        return "", ""
    query = ctypes.WinDLL("shlwapi").AssocQueryStringW
    out = []
    for code in (2, 4):                                     # ASSOCSTR_EXECUTABLE, _FRIENDLYAPPNAME
        buf, n = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        hr = query(0x1000, code, ctypes.c_wchar_p(what), None, buf, ctypes.byref(n))    # ASSOCF_IS_PROTOCOL
        out.append(buf.value if hr == 0 else "")
    return ("", "") if out[0].lower().endswith("\\openwith.exe") else tuple(out)


ROLES = {"browser": "https", "webbrowser": "https", "web browser": "https", "internet": "https",
         "internetbrowser": "https", "internet browser": "https", "standardbrowser": "https",
         "default browser": "https",
         "mail": "mailto", "mails": "mailto", "e mail": "mailto", "e mails": "mailto", "email": "mailto",
         "emails": "mailto", "mailprogramm": "mailto", "e mail programm": "mailto", "mail programm": "mailto",
         "email programm": "mailto", "mail app": "mailto", "postfach": "mailto", "posteingang": "mailto"}


def _by_role(said):
    """"The browser", "my mails": the program Windows uses for it."""
    path, name = _handler(ROLES[said])
    if not path:
        return None
    program = next((p for p in programs() if p.path and p.path.lower() == path.lower() and not p.minor), None)
    return _program_target(program) if program else Target("program", name or Path(path).stem, path, path=path)


# --------------------------------------------------------------- open windows
def _same_program(program, w):
    if w.app_id and w.app_id.lower() == program.where.lower():
        return True
    if program.path and w.path and program.path.lower() == w.path.lower():
        return "\\explorer.exe" not in w.path.lower() or fold(program.name) in ("explorer", "datei explorer",
                                                                                 "file explorer")
    return False


def _window_of(program, open_windows):
    found = [w for w in open_windows if _same_program(program, w)]
    if not found:
        # Launchers whose window belongs to another file of theirs: by the name.
        found = [w for w in open_windows if fold(w.program) == fold(program.name)]
    return found[0] if found else None


def _program_target(program, open_windows=None, new=False):
    changes = CHANGES.search(program.name) or (program.path and CHANGES.search(Path(program.path).stem))
    in_downloads = "\\downloads\\" in f"{program.path}\n{program.where}".lower()
    ask = tr("“{name}” can change something on this computer. Really start it?", name=program.name) \
        if changes or in_downloads else ""
    w = None if new or open_windows is None else _window_of(program, open_windows)
    return Target("program", program.name, program.where, ask, new=new, path=program.path, window=w)


# ============================================================= folders and files
SKIP_FOLDERS = {"node_modules", "__pycache__", "appdata", "$recycle.bin", "system volume information", "windows",
                "program files", "program files (x86)", "programdata", "recovery", "perflogs", "venv", "env",
                "site-packages", "dist-packages", "cache", "caches", "library", "proc", "sys", "dev", "snap", "target",
                "build", "dist", "obj", "msocache", "config.msi", "windows.old", "onedrivetemp", "winreagent"}


@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    changed: float
    folder: bool


_files: list = []
_files_at = 0.0
_files_busy = False
_files_ready = threading.Event()


@functools.lru_cache(32)
def known_folder(ident) -> str:
    """The path of a folder everybody has ("{374DE290-…}": Downloads), wherever
    the person moved it."""
    if not IS_WINDOWS:
        home = Path.home()
        return str(home if ident == "." else home / ident)
    out = ctypes.c_wchar_p()
    try:
        guid = pc_windows.GUID.of(ident)
    except ValueError:
        return ident
    fn = ctypes.WinDLL("shell32").SHGetKnownFolderPath
    fn.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
    hr = fn(ctypes.byref(guid), 0, None, ctypes.byref(out))
    path = out.value if hr == 0 else ""
    ctypes.WinDLL("ole32").CoTaskMemFree(out)
    return path or ""


def _folder_path(row):
    if IS_WINDOWS:
        if row[2].startswith("%"):
            return os.path.realpath(os.path.expandvars(row[2]))
        return row[2] if row[2].startswith("shell:") else known_folder(row[2])
    return row[3] if row[3].startswith("/") else known_folder(row[3])


def _drives() -> list:
    """(letter, label) of the drives with a disk in them."""
    if not IS_WINDOWS:
        return []
    k = ctypes.WinDLL("kernel32")
    bits, found = k.GetLogicalDrives(), []
    for i in range(26):
        if bits >> i & 1:
            root = f"{chr(65 + i)}:\\"
            kind = k.GetDriveTypeW(ctypes.c_wchar_p(root))
            if kind not in (2, 3, 6):                       # removable, fixed, RAM disk; never a network that sleeps
                continue
            buf = ctypes.create_unicode_buffer(261)
            if k.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, None, 0):
                found.append((root, buf.value))
    return found


def _roots():
    """(folder, how deep) to look for names in, the person's own things first."""
    ours = [(p, 7) for p in dict.fromkeys(_folder_path(r) for r in FOLDERS[:6]) if p and os.path.isdir(p)]
    drive = known_folder("{A52BBA46-E9E1-435F-B3D9-28DAA648C0F6}") if IS_WINDOWS else ""
    if drive and os.path.isdir(drive):
        ours.append((drive, 5))
    ours.append((str(Path.home()), 3))
    return ours + [(root, 3) for root, _ in _drives()]


def _walk(roots, limit=WALK_ENTRIES, seconds=WALK_SECONDS):
    """Names, places and dates below roots, level by level, so that what lies
    near the top is there even when the limit is reached."""
    end = time.monotonic() + seconds
    queue = [(n, 0, path, depth) for n, (path, depth) in enumerate(roots)]
    heapq.heapify(queue)
    seen, found, order = set(), [], len(queue)
    while queue and len(found) < limit and time.monotonic() < end:
        _, level, path, depth = heapq.heappop(queue)
        key = path.lower().rstrip("\\/")
        if key in seen:
            continue
        seen.add(key)
        try:
            with os.scandir(path) as entries:
                for n, e in enumerate(entries):
                    if n > 3000:                          # a folder of machine-made files
                        break
                    name = e.name
                    if name.startswith((".", "~$", "$")) or name.lower() == "desktop.ini":
                        continue
                    try:
                        folder = e.is_dir(follow_symlinks=False)
                        info = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if IS_WINDOWS and info.st_file_attributes & 0x6:           # hidden, system
                        continue
                    if folder:
                        if name.lower() in SKIP_FOLDERS:
                            continue
                        if level + 1 < depth:
                            order += 1
                            heapq.heappush(queue, (level * 100 + 10 + order / 1e7, level + 1, e.path, depth))
                    found.append(Entry(name, e.path, info.st_mtime, folder))
        except OSError:
            continue
    return found


def files(wait=0.0) -> list:
    """The names of folders and files, from memory. Read in the background
    when there are none yet or they are old; wait: seconds to wait for the
    first reading."""
    global _files_at, _files_busy
    with _lock:
        old = not _files_at or time.monotonic() - _files_at > FILES_AGE
        if old and not _files_busy:
            _files_busy = True
            threading.Thread(target=_read_files, name="files", daemon=True).start()
    if wait and not _files_ready.is_set():
        _files_ready.wait(wait)
    return _files


def _read_files():
    global _files, _files_at, _files_busy
    t0 = time.monotonic()
    try:
        found = _walk(_roots())
        _names_index(found)
        with _lock:
            _files, _files_at = found, time.monotonic()
        core.log.info("names of %d folders and files read in %.1f s", len(found), time.monotonic() - t0)
    except Exception:  # noqa: BLE001
        core.log.exception("could not read the names of the files")
        _files_at = time.monotonic()
    finally:
        _files_busy = False
        _files_ready.set()


def warm():
    """Reads programs and files in the background, so the first command does
    not wait for it. Call it when the PC control is switched on."""
    files()
    threading.Thread(target=programs, name="programs", daemon=True).start()


def _fresh(folder):
    """What lies in one folder right now: a download of a minute ago is not in
    the names read before."""
    found = _walk([(folder, 1)], limit=3000, seconds=1.0)
    return found


def _recent():
    """What was opened lately: {path without the ending .lnk: when}."""
    if not IS_WINDOWS:
        return {}
    root = Path(os.environ.get("APPDATA") or "?") / "Microsoft/Windows/Recent"
    found = {}
    try:
        with os.scandir(root) as entries:
            for e in entries:
                if e.name.lower().endswith(".lnk"):
                    found[e.name[:-4].lower()] = e.stat().st_mtime
    except OSError:
        pass
    return found


class _Automation:
    """Just enough of COM automation (IDispatch) for ADO: call("Open", text)."""

    class VARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3), ("val", ctypes.c_void_p),
                    ("v2", ctypes.c_void_p)]

    def __init__(self, com, ptr):
        self.com, self.ptr, self.ole = com, ptr, ctypes.WinDLL("oleaut32")
        self.ole.SysAllocString.restype = ctypes.c_void_p
        self.ole.VariantClear.argtypes = [ctypes.c_void_p]

    def call(self, name, *args):
        V = self.VARIANT
        words, ident = (ctypes.c_wchar_p * 1)(name), ctypes.c_long()
        null = self.com.guid("{00000000-0000-0000-0000-000000000000}")
        self.com.call(self.ptr, 5, (ctypes.c_void_p, ctypes.addressof(null)),
                      (ctypes.c_void_p, ctypes.addressof(words)),
                      (ctypes.c_uint, 1), (ctypes.c_uint, 0), (ctypes.c_void_p, ctypes.addressof(ident)))
        values = (V * max(1, len(args)))()
        for v, a in zip(values, reversed(args)):            # COM wants them back to front
            if isinstance(a, str):
                v.vt, v.val = 8, self.ole.SysAllocString(ctypes.c_wchar_p(a))
            else:
                v.vt, v.val = 3, a
        params = (ctypes.c_void_p * 3)(ctypes.addressof(values), None, len(args))     # rgvarg, names, counts
        out = V()
        try:
            self.com.call(self.ptr, 6, (ctypes.c_long, ident.value), (ctypes.c_void_p, ctypes.addressof(null)),
                          (ctypes.c_uint, 0), (ctypes.c_ushort, 3), (ctypes.c_void_p, ctypes.addressof(params)),
                          (ctypes.c_void_p, ctypes.addressof(out)), (ctypes.c_void_p, None), (ctypes.c_void_p, None))
            if out.vt == 9 and out.val:
                ptr, out.vt = out.val, 0
                return _Automation(self.com, self.com.keep(ptr))
            return ctypes.wstring_at(out.val) if out.vt == 8 and out.val else None
        finally:
            for v in values:
                self.ole.VariantClear(ctypes.byref(v))
            self.ole.VariantClear(ctypes.byref(out))


def _search_index(tokens, limit=60, wait=1.5, inside=False) -> list:
    """Files and folders with words in their name that begin with these, from
    Windows' own search index; [] when it does not answer in time. inside: when
    there is none, also in the middle of a word ("rechnung" in "Zahnarztrechnung").
    That reads every name in the index: up to two seconds when nothing fits."""
    tokens = [t for t in tokens if t.isalnum() and len(t) > 2]
    if not IS_WINDOWS or not tokens:
        return []
    result = []

    def work():
        try:
            with pc_windows.Com() as com:
                clsid = ctypes.c_void_p()
                guid = pc_windows.GUID()
                if ctypes.WinDLL("ole32").CLSIDFromProgID(ctypes.c_wchar_p("ADODB.Connection"), ctypes.byref(guid)):
                    return
                hr = ctypes.WinDLL("ole32").CoCreateInstance(
                    ctypes.byref(guid), None, 1, ctypes.byref(com.guid("{00020400-0000-0000-C000-000000000046}")),
                    ctypes.byref(clsid))
                if hr < 0:
                    return
                db = _Automation(com, com.keep(clsid.value))
                db.call("Open", 'Provider=Search.CollatorDSO;Extended Properties="Application=Windows"')
                text = ""
                for one in ("CONTAINS(System.FileName, '\"{}*\"')", "System.FileName LIKE '%{}%'")[:2 if inside else 1]:
                    names = " AND ".join(one.format(t) for t in tokens)
                    try:
                        rows = db.call("Execute", "SELECT TOP " + str(limit) + " System.ItemUrl, System.ItemType FROM SystemIndex "
                                                  "WHERE " + names + " ORDER BY System.DateModified DESC")
                        text = rows.call("GetString", 2, limit, "\t", "\n", "")
                    except OSError:
                        continue                 # nothing found: there is no first row to read
                    if text:
                        break
                db.call("Close")
                for line in (text or "").splitlines():
                    url, _, kind = line.partition("\t")
                    path = url.removeprefix("file:").replace("/", "\\")
                    parts = {p.lower() for p in path.split("\\")[:-1]}
                    if not url.startswith("file:") or parts & SKIP_FOLDERS or any(p.startswith(".") for p in parts):
                        continue
                    try:
                        result.append(Entry(Path(path).name, path, os.path.getmtime(path), kind == "Directory"))
                    except OSError:
                        continue
        except OSError as e:
            core.log.debug("windows search: %s", e)
    t = threading.Thread(target=work, name="search index", daemon=True)
    t.start()
    t.join(wait)
    return list(result)


@functools.lru_cache(512)
def _windows_warns(ending) -> bool:
    """Whether Windows itself counts files with this ending as dangerous."""
    if not pc_windows.IS_WINDOWS:
        return False
    fn = ctypes.WinDLL("shlwapi").AssocIsDangerous
    fn.argtypes, fn.restype = [ctypes.c_wchar_p], ctypes.c_int
    return bool(fn("." + ending))


def _runs(path) -> bool:
    """Whether opening this file runs something."""
    ending = Path(path).suffix.lower().lstrip(".")
    if ending:
        # "Invoice.{3050f4d8-…}": the class in the braces opens it, whatever the icon says.
        return ending in DANGEROUS or ending.startswith("{") or _windows_warns(ending)
    if pc_windows.IS_WINDOWS:
        return any(os.path.exists(f"{path}.{e}") for e in TRIED_FIRST)
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _danger(path) -> str:
    """The question to put before opening this file, "" for harmless ones."""
    return tr("“{name}” is a program or script. Really run it?", name=Path(path).name) if _runs(path) else ""


def _file_target(entry):
    where = str(Path(entry.path).parent)
    if entry.folder:
        # On a Mac programs and installers are folders with an ending.
        ask = _danger(entry.path) if IS_MACOS and Path(entry.path).suffix else ""
        return Target("folder", entry.name, entry.path, ask, detail=where)
    return Target("file", entry.name, entry.path, _danger(entry.path), detail=where)


MONTHS = {m: i for i, line in enumerate((
    "januar january jan", "februar february feb", "maerz march mrz", "april apr", "mai may", "juni june jun",
    "juli july jul", "august aug", "september sept sep", "oktober october okt oct", "november nov",
    "dezember december dez dec"), 1) for m in line.split()}


def _stem(entry):
    """The name of an entry as words: "RechnungDezember_2026.pdf" -> "rechnung dezember 2026"."""
    stem = entry.name if entry.folder else Path(entry.name).stem
    return fold(re.sub(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ][a-zäöü])", " ", stem))


class _Names:
    """The words of all names, to find the entries for a word without
    comparing it with every name."""

    def __init__(self, entries):
        self.entries = list(entries)
        self.stems = [_stem(e) for e in self.entries]
        self.words, self.sounding = {}, {}
        for i, stem in enumerate(self.stems):
            for word in {*stem.split(), stem.replace(" ", "")}:
                self.words.setdefault(word, []).append(i)
        for word in self.words:
            if len(word) > 3 and not word.isdigit():
                for frame in _frames(word):
                    self.sounding.setdefault(frame, []).append(word)

    def with_word(self, token, by_sound) -> set:
        """The entries that may have this word in their name."""
        found = set(self.words.get(token, ()))
        if len(token) >= 4:
            for word, where in self.words.items():
                if token in word:
                    found.update(where)
            if by_sound:
                for frame in _frames(token):
                    for word in self.sounding.get(frame, ()):
                        if alike(token, word):
                            found.update(self.words[word])
        return found


_index = (None, None)               # the list of files it was made from, _Names


def _names_index(entries):
    global _index
    if _index[0] is not entries:
        _index = (entries, _Names(entries))
    return _index[1]


def _dated(stem, month):
    """Whether a file name has that month in it: "2026 12 08", "8 12", "12 2026"."""
    if re.search(r"\b20\d\d\b", stem):
        return bool(re.search(rf"\b20\d\d 0?{month}\b|\b0?{month} 20\d\d\b", stem))
    return bool(re.search(rf"\b\d\d? 0?{month}\b", stem))


def _name_score(said, tokens, stem):
    """likeness() of a file name, where "Dezember" also finds "2026-12"."""
    score = likeness(said, stem)
    if score < GOOD and any(t in MONTHS for t in tokens):
        months = [MONTHS[t] for t in tokens if t in MONTHS]
        dated = any(_dated(stem, m) for m in months)
        rest = " ".join(t for t in tokens if t not in MONTHS and not re.fullmatch(r"20\d\d", t))
        if dated and rest:
            score = max(score, 0.93 * likeness(rest, re.sub(r"\d+", " ", stem)))
    return score


def _entries(said, folders=True, plain_files=True, endings=(), asked=False, below="") -> list:
    """Matches among folders and files. asked: the person said "file" or
    "folder". Without it only a name said as it is written counts, or two
    words of it: else half the disk sounds like a program that is missing.
    below: only what lies in this folder."""
    tokens = [t for t in fold(said).split() if t not in ("die", "der", "das", "mit", "von", "vom", "fuer", "im", "in",
                                                         "the", "for", "from", "und", "and")]
    said = " ".join(tokens)
    if not tokens:
        return []
    keys = sorted((t for t in tokens if t not in MONTHS or len(tokens) == 1), key=len)[-2:] or tokens[-1:]
    scored, seen = [], set()

    def rate(names):
        some = [names.with_word(k, asked) for k in keys]
        joined = names.words.get(said.replace(" ", ""), ())
        both = set.intersection(*some) or (set.union(*some) if asked else set())
        for i in both | set(joined):
            e = names.entries[i]
            if e.path.lower() in seen or e.folder and not folders or not e.folder and not plain_files:
                continue
            seen.add(e.path.lower())
            if endings and (e.folder or Path(e.name).suffix.lower().lstrip(".") not in endings):
                continue
            score = _name_score(said, tokens, names.stems[i])
            if len(tokens) < len(names.stems[i].split()) and set(tokens) <= set(names.stems[i].split()):
                # All words are in it: what else the name holds does not make it the better one.
                score = max(0.74, 0.93 - 0.01 * (len(names.stems[i].split()) - len(tokens)))
            if not asked:
                words = names.stems[i].split()
                whole = said.replace(" ", "") == names.stems[i].replace(" ", "")
                if not whole and (e.folder or len(tokens) < 2 or
                                  not all(t in words or t in MONTHS for t in tokens)):
                    continue
                if not whole and _danger(e.path):
                    continue
            if score >= GOOD:
                scored.append((score, e))
    if below:
        start = below.lower().replace("\\", "/").rstrip("/") + "/"
        rate(_Names([*(e for e in files(wait=2.0) if e.path.lower().replace("\\", "/").startswith(start)),
                     *_walk([(below, 2)], limit=4000, seconds=1.0)]))
    else:
        rate(_names_index(files(wait=2.0)))
        rate(_Names(e for row in (FOLDERS[0], FOLDERS[5], FOLDERS[1]) for e in _fresh(_folder_path(row))))
        if not any(s >= 0.9 for s, _ in scored) and (asked or len(tokens) > 1):
            rate(_Names(_search_index(keys, inside=asked)))
    if not scored:
        return []
    recent = _recent()
    now = time.time()

    def total(score, e):
        # Among equals the one used lately, not deep down somewhere.
        fresh = max(0.0, 1 - (now - max(e.changed, recent.get(e.name.lower(), 0))) / (90 * 86400))
        depth = max(0, len(Path(e.path).parts) - 5)
        return score + 0.04 * fresh - 0.01 * min(5, depth) - (0.01 if not e.folder and folders else 0)
    best = heapq.nlargest(12, ((total(s, e), e.path, e) for s, e in scored))
    # The highest possible stays below a program of the same name; the very name stays ahead of those it is a part of.
    joined = said.replace(" ", "")
    return [Match(round(min(0.985, max(s - 0.055, 0.97 if _stem(e).replace(" ", "") == joined else 0)), 3),
                  _file_target(e)) for s, _, e in best]


# --------------------------------------------------------------- "the last download"
_LAST = r"(?:letzten?|letztes|letzter|neue?sten?|neue?stes|neue?ster|aktuellsten?|aktuellstes|juengsten?|juengstes|" \
        r"last|latest|newest|most recent|zuletzt)"
_CAME = r"(?: (?:heruntergeladene|gespeicherte|geaenderte|bearbeitete|hinzugefuegte|erstellte|downloaded|saved|" \
        r"changed|modified)[nrs]?)?"
_THING = (r"(?P<thing>datei|dateien|file|download|downloads|" + "|".join(sorted(TYPE_WORDS, key=len,
    reverse=True)) + r")")
LATEST = re.compile(rf"(?:(?:die|der|das|den|dem|mein|meine|meinen|the|my) )?{_LAST}{_CAME} {_THING}(?: (?:datei|file|"
                    rf"dokument))?"
                    r"(?: (?:in|im|aus|aus dem|aus den|vom|von|von meinem|auf|auf dem|in den|in dem|in meinen|in my|"
                    r"in the|"
                    r"from|from the|from my|on the|on my) (?P<place>.+))?")
_HALF = (".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload")


def _latest(said):
    """"the last file in Downloads": the newest one, None when the words are others."""
    m = LATEST.fullmatch(said)
    if not m:
        return None
    thing, place = m["thing"], m["place"]
    kind = TYPE_WORDS.get(thing)
    if place:
        roots = [t.where for t in _places(place)]
        if not roots:
            return None
        if len(roots) > 1:                  # two folders of that name: the newest of each, for the person to choose
            each = [_newest([root], kind) for root in roots]
            return [Match(0.93, _file_target(e)) for _, e in sorted((n for n in each if n), key=lambda n: -n[0])]
    elif thing in ("screenshot", "bildschirmfoto"):
        roots = [p for p in (_folder_path(FOLDERS[6]), _folder_path(FOLDERS[5])) if p]
    elif thing in ("download", "downloads") or re.search("heruntergeladen|downloaded", said):
        roots = [_folder_path(FOLDERS[0])]
    elif kind:
        roots = [p for p in (_folder_path(FOLDERS[i]) for i in (0, 1, 2, 3, 5)) if p]
    else:
        roots = [_folder_path(FOLDERS[i]) for i in (0, 1, 5)]
    newest = _newest(roots, kind)
    return [Match(0.99, _file_target(newest[1]))] if newest else []


def _newest(roots, kind):
    """(when, entry) of the file that came last, None in an empty folder."""
    endings = TYPES[kind] if kind else ()
    newest = None
    for root in roots:
        for e in _walk([(root, 1 if len(roots) == 1 and not kind else 3)], limit=6000, seconds=1.0):
            if e.folder or e.name.lower().endswith(_HALF):
                continue
            if endings and Path(e.name).suffix.lower().lstrip(".") not in endings:
                continue
            try:
                # The date of a download is when it came, not when the file was made elsewhere.
                when = max(e.changed, os.stat(e.path).st_ctime if IS_WINDOWS else 0)
            except OSError:
                continue
            if newest is None or when > newest[0]:
                newest = (when, e)
    return newest


# "Den Ordner code auf Laufwerk C", "die Datei Notiz in Dokumente": what, and the folder it lies in.
_WITHIN = re.compile(r"(?P<what>.+) (?:in|im|auf|aus|unter|on|from|under|inside) (?P<place>.+)")
_PLACE_WORD = re.compile(r"^(?:\w*ordner|verzeichnis|folder) | (?:\w*ordner|verzeichnis|folder)$")


def _places(said) -> list:
    """The folder a file or folder is said to lie in: one Target, several
    when they have the same name, [] when it is no folder we know."""
    said = _strip(said)
    name = _strip(_PLACE_WORD.sub("", said))
    known = [m for m in _folders(name, asked=True) if m.score >= 0.9 and not m.target.where.startswith("shell:")]
    if known:
        return [known[0].target]
    if name == said:                                # "in Italien": no word says that a folder is meant
        exact = [m for m in _entries(name, plain_files=False) if fold(m.target.name) == name]
    else:
        exact = _entries(name, plain_files=False, asked=True)
    return [m.target for m in exact if m.score >= max(0.86, exact[0].score - 0.02)][:4]


def _inside(said, allowed) -> list:
    """Matches for "X in the folder Y", [] when that was not said."""
    m = _WITHIN.fullmatch(said)
    if not m:
        return []
    what = _strip(m["what"])
    wanted = {"file", "folder"} & allowed
    for pattern, only in ((_PLACE_WORD, {"folder"}), (re.compile(r"^(?:datei|file) | (?:datei|file)$"), {"file"})):
        rest = _strip(pattern.sub("", what))
        if pattern.search(what) and rest:
            what, wanted = rest, only & allowed
            break
    kind, bare = _type_in(what) if "file" in wanted else (None, what)
    if not wanted or not bare:
        return []
    found = []
    for place in _places(m["place"]):
        for f in _entries(bare, "folder" in wanted and not kind, "file" in wanted, TYPES[kind] if kind else (),
                          asked=True, below=place.where):
            # "Fotos auf Laufwerk D" is D:\\Fotos, not one of that name five folders down.
            direct = os.path.dirname(f.target.where.rstrip("\\/")).rstrip("\\/") == place.where.rstrip("\\/")
            found.append(f if direct else replace(f, score=min(f.score, 0.9)))
    return sorted((f for f in found if f.score >= SURE), key=lambda f: -f.score)


def _path(words) -> str | None:
    """The place on the disk when the words are one written out, as a model
    likes to do ("C:\\code", "%APPDATA%", "shell:startup"): "" when nothing is
    there, None when it is no such thing. Never a path of the network: to look
    at one already tells the other computer who asks."""
    text = words.strip().strip("\"'")
    if not re.match(r"[a-z]:[\\/]|%\w+%|~[\\/]|shell:[a-z ]+$", text, re.I):
        return None
    if text.lower().startswith("shell:"):
        try:
            with pc_windows.Com() as com:
                item = _shell_item(com, text)
                text = com.text(item, 5, (ctypes.c_int, _FILE_PATH)) if item else ""
        except (OSError, AttributeError):
            text = ""
    text = os.path.normpath(os.path.expanduser(os.path.expandvars(text))) if text else ""
    return text if re.match(r"[a-z]:\\" if IS_WINDOWS else "/", text, re.I) and os.path.exists(text) else ""


def _folders(said, asked=False) -> list:
    """Matches among the folders everybody has and the drives. asked: a folder
    was asked for, not only a name said."""
    from i18n import language
    said = re.sub(r"^(?:der|die|das|den|dem|mein|meine|meinen|meinem|the|my) ", "", fold(said))
    disk = re.sub(r"^(?:externe[nrs]? |external )?(?:laufwerk|festplatte|platte|drive|disk|(?:usb )?stick) |"
                  r" (?:laufwerk|festplatte|platte|drive|disk|(?:usb )?stick)$", "", said)
    found = []
    drive = re.fullmatch(r"(?:laufwerk |festplatte |drive |platte )?([a-z])(?: laufwerk| platte| drive| "
                         r"festplatte)?", said)
    for root, label in _drives():
        named = f"{label} ({root[:2]})" if label else root[:2]
        if drive and drive[1] == root[0].lower():
            found.append(Match(1.0, Target("folder", tr("Drive {letter}", letter=root[:2]), root, detail=label)))
        elif label and likeness(disk, label) >= GOOD:
            found.append(Match(round(likeness(disk, label) * 0.97, 3), Target("folder", named, root)))
    for row in FOLDERS:
        if len(row) > 5 and not asked:
            continue
        path = _folder_path(row)
        if not path or not path.startswith("shell:") and not os.path.isdir(path):
            continue
        names = [row[0], row[1], *(a.strip() for a in row[4].split(";"))]
        score = max(likeness(said, n) * (1.0 if i < 2 else 0.98) for i, n in enumerate(names))
        # "Downloadordner", "Bilder-Ordner"
        score = max(score, *(0.98 * likeness(re.sub(r"s?ordner$|verzeichnis$", "", said), n) for n in names))
        if score >= GOOD:
            name = row[0] if language() == "de" else row[1]
            found.append(Match(round(score, 3), Target("folder", name, path, detail="" if ":" in path[:6]
                                                       and path[1] != ":"
                                                       else path)))
    return sorted(found, key=lambda m: -m.score)


# ================================================================ web
TLDS = set("""de com org net eu at ch io ai app dev info biz tv me co uk fr it es nl pl dk se no fi be cz lu li us ca au nz jp
    cn in br ru ua gov edu int mil shop store online cloud tech site blog page wiki news xyz club digital media live world
    berlin hamburg koeln cologne bayern nrw saarland ruhr wien tirol gmbh reisen haus kaufen verein jetzt studio design
    agency company solutions email chat gg fm ly to cc ws one art games game academy""".split())
_ALOUD = [(r"\b(?:h ?t ?t ?p ?s?)(?: ?:| doppelpunkt| colon)?(?: ?/ ?/| (?:slash|schraegstrich) (?:slash|"
           r"schraegstrich)| doppelslash)? ?", ""),
          (r"\s*\b(?:punkt|dot|point)\b\s*", "."), (r"\s*\b(?:schraegstrich|slash)\b\s*", "/"),
          (r"\s*\b(?:bindestrich|minus|minuszeichen|hyphen|dash)\b\s*", "-"),
          (r"\s*\bunterstrich|underscore\b\s*", "_"),
          (r"\s*\b(?:doppelpunkt|colon)\b\s*", ":"), (r"\bw ?w ?w\b\s*\.?\s*", "www.")]


def address(words) -> str:
    """The web address somebody said: "heise Punkt de" -> "https://heise.de",
    "" when it is none."""
    text = (words or "").strip().lower().rstrip(".!?, ")
    if re.fullmatch(r"https?://\S+", text):
        return (words or "").strip()
    text = text.replace("schrägstrich", "schraegstrich")
    for pattern, new in _ALOUD:
        text = re.sub(pattern, new, text)
    text = re.sub(r"(?<=\.) *", "", text)
    text = re.sub(r"\.([a-z]) ([a-z])$", r".\1\2", text)                  # "punkt d e"
    host, slash, rest = text.partition("/")
    host = host.strip()
    port = re.fullmatch(r"(localhost|\d{1,3}(?:\.\d{1,3}){3})(?: ?: ?(\d{2,5}))?", host)
    if port:
        return f"http://{port[1]}{':' + port[2] if port[2] else ''}{slash}{rest.replace(' ', '')}"
    # Names said as several words are one word in the address; more than three are a sentence.
    if host.count(" ") > 2:
        return ""
    host = host.replace(" ", "")
    if not re.fullmatch(r"(?:[a-z0-9äöüß](?:[a-z0-9äöüß-]*[a-z0-9äöüß])?\.)+[a-z]{2,10}", host) \
            or host.rsplit(".", 1)[1] not in TLDS:
        return ""
    return f"https://{host}{slash}{rest.replace(' ', '')}"


def _site_rows():
    for line in SITES:
        names, url, search = (p.strip() for p in (line + "||").split("|")[:3])
        yield [n.strip() for n in names.split(";")], url, search


_sites = list(_site_rows())


def _host(url):
    return urllib.parse.urlsplit(url).netloc.removeprefix("www.")


def _same_sound(url):
    """The well-known site whose address sounds exactly like this one."""
    name, _, end = _host(url).rpartition(".")
    for names, site, _search in _sites:
        known, _, its_end = _host(site).rpartition(".")
        if end == its_end and fold(name) in (fold(n) for n in names[1:]):
            return names[0], site
        if end == its_end and len(name) > 5 and set(sounds(fold(name).replace(" ",
            ""))) & set(sounds(fold(known).replace(" ", ""))):
            return names[0], site
    return "", ""


def _find_sites(said, floor=GOOD) -> list:
    found = []
    for names, url, _search in _sites:
        host = _host(url)
        score = max(_best_name(said, [(n, 1.0 if i == 0 else 0.985) for i, n in enumerate(names)]),
                    0.985 if fold(said).replace(" ", "") == host.replace(".", "") else 0.0)
        if score >= floor:
            found.append(Match(round(score - 0.004, 3), Target("site", names[0], url, detail=host)))
    return sorted(found, key=lambda m: -m.score)


# "such auf YouTube nach Katzen", "google mal Wetter Münster", "search Amazon for a lamp"
_FOR = r"(?:nach|for|about|ueber|zu)"
SEARCHES = [re.compile(p, re.I) for p in (
    r"(?:such|suche|suchen?|schau|schaue|guck|gucke)(?: mal| doch| bitte| mir)* (?:auf|bei|in|im|ueber) "
    r"(?P<site>.+?) (?:nach|mal nach) (?P<what>.+)",
    r"(?:such|suche)(?: mal| doch| bitte| mir)* nach (?P<what>.+) (?:auf|bei|in|im) (?P<site>[\w.äöüß -]+)",
    r"(?:such|suche)(?: mal| doch| bitte| mir)* (?:auf|bei|in|im) (?P<site>\w+) (?P<what>.+)",
    r"(?:such|suche)(?: mal| doch| bitte| mir)* (?!nach )(?P<what>.+) (?:auf|bei|in|im) (?P<site>[\w.äöüß -]+)",
    r"(?:nach )?(?P<what>.+) (?:auf|bei|in|im) (?P<site>[\w.äöüß-]+) suchen",
    r"(?P<site>google|ecosia|bing|youtube|wikipedia|amazon|ebay)(?: suche)? (?:mal |doch |bitte )*(?:nach "
    r")(?P<what>.+)",
    r"(?P<site>google)(?: mal| doch| bitte)+ (?P<what>.+)",
    r"(?P<what>.+) (?P<site>google)n",
    r"search(?: on| in)? (?P<site>.+?) for (?P<what>.+)",
    r"search for (?P<what>.+) (?:on|in|at) (?P<site>[\w. -]+)",
    r"(?:look up|find) (?P<what>.+) on (?P<site>[\w.-]+)",
    # "google Katzenbilder", but not "Google hat neue Zahlen": a word or two, and no verb.
    r"(?P<site>google) (?!(?:maps|drive|docs|mail|kalender|calendar|photos|fotos|translate|chrome|earth|play|news|meet|"
    r"hat|ist|war|wird|wurde|will|kann|muss|soll|und|oder|has|had|is|was|can|must|and|or|\w+(?:t|s|te|"
    r"ed))\b)(?P<what>\S+(?: \S+)?)")]
WEB = {"internet", "netz", "web", "the web", "the internet", "dem internet", "dem netz", "online"}
# "Ich muss das mal bei Amazon suchen" tells something; nobody looks for "ich muss das mal".
_TELLS = re.compile(r"(?i)\b(?:ich|wir|man|du|ihr|muss|müssen|musst|kann|können|soll|sollen|sollte|will|wollen|wollte|"
                    r"nicht|nie|kein\w*)\b")


_POINTS = re.compile(r"(?i)(?:(?:das|dies|dieses|es|ihn|sie|dich|mich|was|etwas|alles|it|this|that|something)(?: |$)"
                     r"(?:mal|doch|bitte|hier|da|dort|here)? ?)+")


# "Such hier nach Kette und sag mir, wer sie erfunden hat": the rest is a second task and no search word. "Romeo und
# Julia", "Lesen und Schreiben" stay what they are: only an order with something after it counts. (A search word taken
# for a task costs a second, the model does it right; a task taken for a search word is not done at all.)
NEXT_TASK = re.compile(r"(?:,|\bund|\band)\s+(?:(?:dann|danach|anschließend|then|bitte|please)\s+)*(?:"
                       r"(?:sage?|lies|les|lese|klicke?|spiele?|lege?|zeige?|öffne|mache?|nenne?|gib|trage?|schreibe?|schicke?|"
                       r"kopiere?|vergleiche?|fasse?|erkläre?|suche?|nimm|wähle?|gehe?|drücke?|füge?|speich(?:er|ere|re)|"
                       r"merke?|bestelle?|kaufe?|buche?|scrolle?|übersetze?|schaue?|guck|gucke|prüfe?|finde|lade?|starte|stelle?|"
                       r"sortiere?|filter|filtere?|ordne|begrenze?|setze?|schränke?|ruf|rufe|abonniere?|druck|drucke|"
                       r"rechne?|berechne?|zähle?|tippe?|antworte?|schalte?|aktiviere?|deaktiviere?)"
                       r"\s+\S|"
                       r"(?:calculate|compute|work out|type)\s+\S|"
                       r"(?:tell|read|click|play|put|show|open|give|write|send|copy|compare|summari[sz]e|explain|take|choose|"
                       r"pick|select|press|add|save|buy|order|book|find|check|translate|download|go|look|sort|filter|limit|print)"
                       r"\s+(?:me|it|them|the|"
                       r"on|to|that|this|its|my|a|an|how|what|which|who|all|at|into|out|for|if|whether|by)\b)", re.I)


def search(words):
    """Target for a search phrase, None when it is none. "In the internet"
    is a search with Google."""
    text = " ".join((words or "").split()).rstrip(".!? ")
    text = re.sub(r"^(?:bitte |mal |please )+", "", text, flags=re.I)
    # Speech comes with commas: "Such auf Google, wie man Reis kocht".
    text = re.sub(r"(?i),(?= (?:wie|was|wer|wo|wann|warum|ob|how|what|who|where|when|why|if)\b)", "", text, count=1)
    for pattern in SEARCHES:
        m = pattern.fullmatch(text)
        if not m:
            continue
        site, what = m["site"].strip(), m["what"].strip().strip("„“\"'")
        if NEXT_TASK.search(what):                  # "… und sortier nach Preis": more than a search
            continue
        site = re.sub(r"^(?:der|die|das|dem|the) ", "", site, flags=re.I)
        if _POINTS.fullmatch(what):                 # "such das mal im Internet": what, only the screen knows
            continue
        what = re.sub(r"^(?:eine?[nmrs]?|de[rmn]|die|das|an?) (?=\S)", "", what, flags=re.I)       # nobody types it
        if re.search(r"(?i)(?:suchen|googlen)$", text) and _TELLS.search(what):
            continue
        found = search_on("google" if site.lower() in WEB else site, what)
        if found:
            return found
    return None


def search_on(site, what):
    """The search for something on a site we know, None without one."""
    for names, _url, template in _sites:
        if template and max(likeness(site, n) for n in names) >= 0.86:
            return Target("search", tr("{what} on {site}", what=what, site=names[0]),
                          template.replace("%s", urllib.parse.quote_plus(what)), detail=names[0])
    return None


# ================================================================== find
_ARTICLES = r"(?:der|die|das|den|dem|des|ein|eine|einen|einem|mein|meine|meinen|meinem|unser|unsere|the|my|a|an|our|mal|bitte|" \
            r"doch|please|mir|programm|app|anwendung|application|program)"
_KIND_WORDS = [
    (re.compile(r"^(?:laufwerk|festplatte) "), ("folder",), False),
    (re.compile(r"^(?:web ?seite|internet ?seite|home ?page|web ?site|site|seite|adresse)(?: von| of)? |"
                r" (?:web ?seite|internet ?seite|home ?page|web ?site|site|page|im browser|im internet|in the "
                r"browser|online)$"),
     ("site", "web"), True),
    # "Projektordner Garten", "Ordner mit den Screenshots"
    (re.compile(r"^(?:\w*ordner|verzeichnis|folder)(?: mit dem namen| namens| called| named| mit| with)? |"
                r" (?:ordner|verzeichnis|folder)$"),
     ("folder",), True),
    (re.compile(r"^(?:datei|file)(?: mit dem namen| namens| called| named)? | (?:datei|file)$"), ("file",), True),
    (re.compile(r"^(?:\w*programm|app|anwendung|application|program) | "
                r"(?:programm|app|anwendung|application|program)$"),
     ("program", "window", "site"), True),
    (re.compile(r"(?:^(?:die |the )?(?:windows )?(?:einstellung(?:en)?|settings?|optionen|konfiguration)(?: fuer| zu| "
                r"zum| zur| von| vom| for| of)?"
                r"(?: den| die| das| dem| der| the)? )|(?:s?[ ]?(?:einstellung(?:en)?|settings?|optionen|options|"
                r"konfiguration)$)"),
     ("settings",), True)]
_NEW = re.compile(r"\b(?:neues?|neuen|neuer|noch eine?|noch einen|noch mal|ein zweites|eine zweite|einen zweiten|"
                  r"new|another|"
                  r"a second)\b(?: (?:fenster|window)(?: (?:von|vom|of|mit|in))?)?")


def _strip(said):
    while True:
        shorter = re.sub(rf"^{_ARTICLES}(?: |$)", "", said)
        if shorter == said or not shorter:
            return said
        said = shorter


# "Anmeldeoptionen" is the name of a page, not the settings of "Anmelde".
_SETTINGS_TITLES = {fold(title) for row in SETTINGS for title in row[1:3]}


def _find_settings(said) -> list:
    if not IS_WINDOWS:
        return []
    from i18n import language
    found = []
    for page, german, english, more in SETTINGS:
        names = [german, english, *(m.strip() for m in more.split(";") if m.strip())]
        score = _best_name(said, [(n, 1.0 if i < 2 else 0.985) for i, n in enumerate(names)])
        if score >= GOOD:
            name = german if language() == "de" else english
            found.append(Match(round(score - 0.003, 3),
                               Target("settings", tr("Settings: {page}", page=name), "ms-settings:" + page)))
    return sorted(found, key=lambda m: -m.score)


def _find_programs(said, open_windows, new) -> list:
    found = []
    for p in programs():
        score = _best_name(said, _names_of(p))
        if p.minor and not PAPERS.search(said) and not CHANGES.search(said):
            score *= 0.80
        if score >= GOOD:
            found.append(Match(round(score, 3), _program_target(p, open_windows, new)))
    return found


def _find_windows(said, open_windows, only) -> list:
    """Open windows by their title, or by their program where that is not in
    the list of programs."""
    found = []
    for w in open_windows:
        by_name = likeness(said, w.program)
        # Titles are long: what was said has to be in there, how much else is there does not matter.
        parts = [p for p in re.split(r"\s[-–—|·]\s", w.title) if p.strip()] or [w.title]
        by_title = max(likeness(said, p) for p in parts + [w.title])
        score = max(by_name * 0.96, by_title * (0.97 if only else 0.90))
        if score >= GOOD:
            found.append(Match(round(score, 3), Target("window", w.title if by_title > by_name else w.program,
                                                       str(w.hwnd), detail=w.program, window=w)))
    return found


def find(words, kinds=None, new=False) -> list:
    """What these words may mean, the best first: at most eight Match(score,
    target), [] when nothing fits. kinds: only these KINDS. new, or "neu" /
    "noch ein" among the words: a new window even when the program is open."""
    text = " ".join((words or "").split()).strip(" .!?,;:\"„“'")
    if not text:
        return []
    allowed = set(kinds or KINDS)
    if "search" in allowed:
        target = search(text)
        if target:
            return [Match(0.99, target)]
    said = fold(re.sub(r"(?i)(?<=\w) (?:punkt|dot) (?=\w)", ".", text))
    if "file" in allowed or "folder" in allowed:
        path = _path(text)
        if path is not None:
            t = _file_target(Entry(os.path.basename(path) or path, path, 0.0, os.path.isdir(path))) if path else None
            return [Match(1.0, t)] if t and t.kind in allowed else []
        latest = _latest(said)
        if latest is not None:
            return latest
        there = _inside(said, allowed)
        if there:
            return _tidy(there)
    said = _strip(said)
    if _NEW.search(said) and not (kinds and "file" in kinds and len(kinds) == 1):
        shorter = _strip(" ".join(_NEW.sub(" ", said).split()))
        if shorter:
            said, new = shorter, True
    wanted = None
    # "Datei-Explorer", "Snipping Tool App": a name may hold such a word itself.
    whole = "program" in allowed and any(_best_name(said, _names_of(p)) >= 0.97 for p in programs()) \
        or "settings" in allowed and IS_WINDOWS and said in _SETTINGS_TITLES
    for pattern, only, strong in _KIND_WORDS if not whole else ():
        rest = _strip(" ".join(pattern.sub(" ", said, count=1).split()))
        if pattern.search(said) and rest and set(only) & allowed:
            if only == ("folder",) and not strong:          # "Laufwerk D": the letter alone says little
                rest = said
            said, wanted = rest, set(only) & allowed
            break
    here = wanted or allowed
    letters = spelled(said)
    if letters:
        said = letters
    found = []
    open_windows = pc_windows.windows() if {"program", "window"} & here else []
    if "program" in here:
        found += _find_programs(said, open_windows, new)
        if said in ROLES:
            by_role = _by_role(said)
            if by_role:
                w = None if new else next((w for w in open_windows if w.path.lower() == by_role.path.lower()), None)
                found = [Match(0.995, replace(by_role, new=new, window=w))] + found
    if "settings" in here:
        # The s in "Mauseinstellungen" belongs to the mouse, the one in "Anzeigeseinstellungen" to nobody.
        pages = max(_find_settings(said), _find_settings(said + "s") if wanted == {"settings"} else [],
                    key=lambda ms: ms[0].score if ms else 0)
        found += [m if wanted else Match(round(m.score - 0.02, 3), m.target) for m in pages]
        if wanted == {"settings"} and not found:
            wanted, here, said = None, allowed - {"settings"}, _strip(fold(text))      # settings of some program
            open_windows = pc_windows.windows()
            found += _find_programs(said, open_windows, new) if "program" in here else []
    if "folder" in here:
        found += _folders(said, asked=here == {"folder"})
    if "web" in here or "site" in here:
        url = address(_strip_text(text))
        if url:
            known, site = next(((names[0], site) for names, site, _ in _sites if _host(site) == _host(url)), ("", ""))
            if not known:
                # "chefcoch.de" is how it sounded, not what anybody meant.
                known, site = _same_sound(url)
                url = site or url
            found.append(Match(0.985, Target("site", known, url, detail=_host(url)) if known and "/" not in url[8:] else
                               Target("web", url.split("//", 1)[1].rstrip("/"), url, detail=url)))
        if "site" in here:
            found += _find_sites(said)
    if said in _PROGRAM_NAMES:
        # A program we know, heard right, that is not on this computer: "Firefox" is not Verivox then.
        found = [m for m in found if m.target.kind not in ("site", "settings") or m.score >= 0.95]
    if "window" in here and not new:
        listed = {m.target.window.hwnd for m in found if m.target.window}
        found += [m for m in _find_windows(said, open_windows,
                                           here == {"window"}) if m.target.window.hwnd not in listed]
    # Files last: reading their names costs most, and "Chrome" is never meant as a file.
    best = max((m.score for m in found), default=0.0)
    if {"file", "folder"} & here and best < (0.95 if wanted else 0.9):
        kind, bare = _type_in(said) if "file" in here else (None, said)
        found += _entries(bare, "folder" in here and not kind, "file" in here, TYPES[kind] if kind else (),
                          asked=bool(kind or kinds or wanted and {"file", "folder"} & wanted))
    return _tidy(found)


def _strip_text(text):
    """The words as they were said, without the ones in front of a name."""
    return re.sub(rf"^(?:(?:{_ARTICLES}|web ?seite|internet ?seite|home ?page|seite|adresse|site|von)\s+)+", "", text,
                  flags=re.I)


def _type_in(said):
    """("pdf", "rechnung dezember") for "pdf rechnung dezember"."""
    tokens = said.split()
    for i in (0, len(tokens) - 1):
        if len(tokens) > 1 and tokens[i] in TYPE_WORDS:
            rest = tokens[1:] if i == 0 else tokens[:-1]
            if rest and rest[0] in ("datei", "dokument", "tabelle", "file", "document") and len(rest) > 1:
                rest = rest[1:]
            return TYPE_WORDS[tokens[i]], " ".join(rest)
    return None, said


_RANK = {kind: n for n, kind in enumerate(("program", "settings", "folder", "site", "web", "search", "window", "file"))}


def _tidy(found) -> list:
    """Best first, every name once: Spotify the program goes before Spotify
    the site, and what is far behind the best is left out."""
    # An installed program goes before the site of the same service: "Zoom" is Zoom Workplace.
    has_program = any(m.target.kind == "program" and m.score >= 0.95 for m in found)
    found = [replace(m, score=min(m.score, 0.94)) if has_program and m.target.kind == "site" else m for m in found]
    found = sorted((m for m in found if m.score >= GOOD), key=lambda m: (-m.score, _RANK[m.target.kind]))
    out, names, places = [], {}, set()
    for m in found:
        t = m.target
        place = (t.kind, t.where.lower())
        name = fold(t.name.split(": ")[-1])
        if place in places or m.score < found[0].score - 0.2:
            continue
        # The same name twice: files and folders stay (they differ by place), the rest is one thing.
        if name in names and t.kind not in ("file", "folder", "window"):
            continue
        places.add(place)
        names.setdefault(name, m)
        out.append(m)
    return out[:8]


_OPENS = re.compile(r"\b(?:öffne\w*|starte?n?|aufmach\w*|aufzumachen|open|launch|start|bring up)\b|\bmach\w*\b.*\bauf\b", re.I)
_ONE_MORE = re.compile(r"\b(?:noch (?:mal )?ein(?:en?|s)?|ein(?:en?)? (?:zweite[nrs]?|weitere[nrs]?)|another|a second|one more)\s+(?P<name>[\w-]+(?:\s+[\w-]+){0,2})", re.I)


def another(said):
    """(the program, the words for it) when they want one more window of a program: "kannst du noch einen Taschenrechner
    nebenbei öffnen und …". None when it is about anything else."""
    for part in re.split(r"[,.;!?]|\b(?:und|and|dann|then)\b", said if len(said) < 400 else ""):
        more = _ONE_MORE.search(part)
        if more is None or not _OPENS.search(part):
            continue
        words = more["name"].split()
        for n in range(len(words), 0, -1):
            name = " ".join(words[:n])
            best = clear(find(name, ("program",), new=True))
            if best is not None and best.score >= .93 and not best.target.ask:         # ("noch einen Brief" is not Brave, "Termin auf" no terminal)
                return replace(best.target, new=True, window=None), name
    return None


def clear(matches):
    """The match to open without asking back, None when there is none or
    when another one is nearly as good."""
    if not matches or matches[0].score < SURE:
        return None
    if len(matches) > 1 and matches[0].score - matches[1].score < AHEAD:
        first, second = matches[0], matches[1]
        # The very name against one that only contains it.
        if not (first.score >= 0.97 and second.score < first.score - 0.02 or
                first.score >= 0.98 and _RANK[first.target.kind] < _RANK[second.target.kind]):
            return None
    return matches[0]


# ================================================================== opening
def _shell_open(where, folder=""):
    """Opens a path or address as a double click would. ("", process id) or
    (what went wrong, 0)."""
    class INFO(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("mask", ctypes.c_ulong), ("hwnd", ctypes.c_void_p),
                    ("verb", ctypes.c_wchar_p), ("file", ctypes.c_wchar_p), ("params", ctypes.c_wchar_p),
                    ("dir", ctypes.c_wchar_p), ("show", ctypes.c_int), ("inst", ctypes.c_void_p),
                    ("idlist", ctypes.c_void_p), ("cls", ctypes.c_wchar_p), ("key", ctypes.c_void_p),
                    ("hot", ctypes.c_ulong), ("icon", ctypes.c_void_p), ("process", ctypes.c_void_p)]
    result = {}

    def work():
        ole, shell, kernel = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32", use_last_error=True), \
            ctypes.WinDLL("kernel32")
        ole.CoInitializeEx(None, 2)                         # the shell wants a single-threaded apartment
        try:
            info = INFO(size=ctypes.sizeof(INFO), mask=0x40 | 0x100 | 0x400, file=where, dir=folder or None, show=1)
            #                                          NOCLOSEPROCESS, NOASYNC, FLAG_NO_UI
            if shell.ShellExecuteExW(ctypes.byref(info)):
                result["pid"] = kernel.GetProcessId(ctypes.c_void_p(info.process)) if info.process else 0
                if info.process:
                    kernel.CloseHandle(ctypes.c_void_p(info.process))
            else:
                result["error"] = ctypes.FormatError(ctypes.get_last_error()).strip()
        finally:
            ole.CoUninitialize()
    t = threading.Thread(target=work, name="open", daemon=True)
    t.start()
    t.join(15)
    if t.is_alive():
        return "", 0                                       # a slow start; the window is waited for anyway
    return result.get("error", ""), result.get("pid", 0)


def _start(target):
    """Starts what the target names; (error, process id)."""
    where = target.where
    if target.kind in ("site", "web", "search"):
        if BROWSER:
            return "", subprocess.Popen([*BROWSER, where], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid
        if IS_WINDOWS:
            return _shell_open(where)
        import webbrowser
        return ("" if webbrowser.open(where) else tr("no browser")), 0
    if IS_WINDOWS:
        if target.kind == "program" and not re.match(r"[a-z]:\\", where, re.I):
            where = "shell:AppsFolder\\" + where
        if target.kind == "folder" and not where.startswith("shell:"):
            # Without the stroke at the end Windows runs "Setup.exe" or "Setup.bat" beside the folder "Setup".
            where = where.rstrip("\\/") + "\\"
        pc_windows._user32.AllowSetForegroundWindow(-1)
        return _shell_open(where, str(Path(where).parent) if target.kind == "file" else "")
    if IS_MACOS:
        cmd = ["open", *(["-n"] if target.new else []), *(["-a"] if target.kind == "program" else []), where]
    elif target.kind == "program":
        cmd = ["gtk-launch", Path(where).name]
        if pc_windows._run(cmd) is not None:
            return "", 0
        cmd = ["gio", "launch", where]
    else:
        cmd = ["xdg-open", where]
    return ("" if pc_windows._run(cmd, timeout=10) is not None else " ".join(cmd[:2])), 0


def _belongs(target, w, pid):
    """How well a new window fits what was started: 0 not at all."""
    if pid and w.pid == pid:
        return 3
    if target.kind == "program":
        if w.app_id and w.app_id.lower() == target.where.lower() or \
                target.path and w.path.lower() == target.path.lower():
            return 3
        return 2 if fold(w.program) == fold(target.name) or likeness(target.name, w.title) >= 0.86 else 1
    if target.kind == "settings":
        return 3 if "immersivecontrolpanel" in w.app_id else 0
    if target.kind == "folder":
        return 3 if w.kind == "CabinetWClass" else 0
    if target.kind == "file":
        return 3 if fold(Path(target.where).stem) in fold(w.title) else 1
    return 2


def _shows(target, w, pid):
    """Whether a window that was there before is what was asked for."""
    if target.kind == "folder" and fold(Path(target.where).name or target.name) not in fold(w.title) \
            and fold(target.name) not in fold(w.title):
        return False
    return _belongs(target, w, pid) == 3


def _wait_window(target, before, pid, wait):
    """The window that came for the target: a new one, or one that was there
    and shows it now."""
    old = {w.hwnd: w for w in before}
    start, first = time.monotonic(), None
    # The settings and a folder that is open already show no new window; a second window of a program may take a while.
    grace = {"settings": 0.7, "folder": 0.7, "file": 1.5}.get(target.kind, 3.0)
    while time.monotonic() - start < wait:
        now = pc_windows.windows()
        if time.monotonic() - start > grace:
            there = next((w for w in now if w.hwnd in old and _shows(target, w, pid)), None)
            if there:
                return there
        fresh = [(w, _belongs(target, w, pid)) for w in now if w.hwnd not in old]
        good = [w for w, fit in fresh if fit >= 2]
        if good:
            return good[0]
        if fresh and fresh[0][1] == 1:
            # Not known to belong to it: only when nothing better comes.
            first = first or (time.monotonic(), fresh[0][0])
            if time.monotonic() - first[0] > 1.5 and pc_windows.is_open(first[1]):
                return first[1]
        for w in now:                                      # programs with one window, a browser's new tab
            was = old.get(w.hwnd)
            if was and _belongs(target, w, pid) == 3 and (was.title != w.title or was.minimized and not w.minimized):
                return w
        front = pc_windows.front()
        if front and front.hwnd in old and _belongs(target, front, pid) == 3 and \
                (not before or front.hwnd != before[0].hwnd):
            return front
        time.sleep(0.04)
    return first[1] if first and pc_windows.is_open(first[1]) else None


def launch(target, bridge=None, wait=WINDOW_WAIT, front=True) -> Opened:
    """Opens the target and waits until its window is in front. bridge:
    Brepper's line to the browser extension; with it a page that is open
    already is shown instead of opened twice. The caller has asked target.ask
    before. front=False, or a bridge that stays_behind (pc_place.py): nothing
    is brought to the front, only opened."""
    t0 = time.monotonic()
    front = front and not getattr(bridge, "stays_behind", False)
    try:
        w = target.window
        if w and not target.new and pc_windows.is_open(w):
            if not front:
                return Opened(True, _done(target), w)
            if pc_windows.activate(w):
                return Opened(True, tr("{name} is in front.", name=target.name), w)
            if target.kind == "window":
                return Opened(False, pc_windows.why_not() or
                              tr("{name} did not come to the front.", name=target.name), w)
        if target.kind == "window":
            return Opened(False, tr("That window is no longer open."))
        if target.kind in ("site", "web", "search") and bridge is not None and bridge.connected():
            try:
                bridge.call("open", url=target.where, reuse=target.kind == "site")
                w = _browser_window(bridge)
                if w and front:
                    pc_windows.activate(w)
                return Opened(True, _done(target), w)
            except Exception as e:  # noqa: BLE001 — the default browser opens it as well
                core.log.info("the extension did not open the page: %s", e)
        before = pc_windows.windows()
        error, pid = _start(target)
        if error:
            return Opened(False, tr("{name} could not be opened: {err}", name=target.name, err=error))
        if target.kind in ("site", "web", "search"):
            return _page_opened(target, before, wait, front)
        w = _wait_window(target, before, pid, wait)
        core.log.info("opened a %s in %.2fs, window %s", target.kind, time.monotonic() - t0,
                      "there" if w else "not seen")
        if not w:
            return Opened(True, tr("{name} is starting.", name=target.name))
        if front and not pc_windows.is_front(w):
            pc_windows.activate(w)
        return Opened(True, _done(target), w)
    except Exception as e:  # noqa: BLE001
        core.log.exception("could not open a %s", target.kind)
        return Opened(False, tr("{name} could not be opened: {err}", name=target.name, err=e))


def runs_in(bridge, w) -> bool:
    """Whether the extension runs in the browser of window w. Chromium and
    what is built from it name themselves differently inside and outside."""
    names = {fold(str(c.get("browser") or "")) for c in bridge.clients() if isinstance(c, dict)} - {""}
    here = f"{fold(w.program)} {fold(w.exe)}"
    chromium = w.exe.lower() in ("chrome", "chromium", "chromium-browser")
    return any(n in here or n == "chromium" and chromium for n in names)


def _browser_window(bridge):
    """The window of the browser the extension runs in, the one used last."""
    return next((w for w in pc_windows.windows() if runs_in(bridge, w)), None)


def _page_opened(target, before, wait, front=True):
    """After an address went to the default browser: its window to the front."""
    path = (BROWSER[0] if BROWSER else _handler("https")[0]).lower()
    old = {w.hwnd: w for w in before}
    end = time.monotonic() + wait
    while time.monotonic() < end:
        for w in pc_windows.windows():
            if path and w.path.lower() == path and (w.hwnd not in old or old[w.hwnd].title != w.title):
                if front and not pc_windows.is_front(w):
                    pc_windows.activate(w)
                return Opened(True, _done(target), w)
        if not path:
            break
        time.sleep(0.05)
    return Opened(True, _done(target))


def _done(target):
    if target.kind == "search":
        return tr("Searching: {name}.", name=target.name)
    return tr("{name} opened.", name=target.name)


def open_target(target, bridge=None, wait=WINDOW_WAIT) -> str:
    """launch() with only the sentence for the person."""
    return launch(target, bridge, wait).text
