"""pc_open.py: finding what somebody named, on an invented computer
(pc_utterances.py). Nothing is opened here."""
import os
import sys
import threading
from types import SimpleNamespace

import pytest

import pc_open
import pc_utterances as said
import pc_windows as pw
from pc_open import address, alike, clear, find, fold, likeness


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    said.invent(monkeypatch)


def best(words, kinds=None):
    m = clear(find(words, kinds))
    return m and m.target


@pytest.mark.parametrize("words,kind,name", [
    ("Chrome", "program", "Google Chrome"), ("krom", "program", "Google Chrome"),
    ("den Taschenrechner", "program", "Rechner"),
    ("calculator", "program", "Rechner"), ("Notepad", "program", "Editor"), ("Eksel", "program", "Excel"),
    ("Fotoshop", "program", "Adobe Photoshop 2026"), ("GIMP", "program", "GIMP 2.10.38"),
    ("Task Manager", "program", "Task-Manager"),
    ("heise Punkt de", "site", "Heise"), ("Mietvertrag", "file", "Mietvertrag.pdf"),
    ("den Ordner Projekte", "folder", "Projekte")])
def test_names(words, kind, name):
    t = best(words)
    assert t and (t.kind, t.name) == (kind, name)


@pytest.mark.parametrize("words", ["dein Herz", "die Tür", "den Kühlschrank", "dich der Welt", "", "   ", "xyzzy",
                                   "einen Termin beim Zahnarzt", "?", "123456789"])
def test_nothing_that_is_not_there(words):
    assert best(words) is None


@pytest.mark.parametrize("words", ["Mauseinstellungen", "die Maus Einstellungen", "Einstellungen für die Maus",
                                   "mouse settings"])
def test_settings_pages_however_they_are_said(words):
    t = best(words)
    assert t.kind == "settings" and t.where == best("Mauseinstellungen").where and "mouse" in t.where


def test_a_known_program_that_is_missing_is_no_site_that_sounds_like_it(monkeypatch):
    there = [p for p in pc_open.programs() if p.name != "Firefox"]
    monkeypatch.setattr(pc_open, "programs", lambda fresh=False: there)
    assert not find("Firefox") and best("Verivox").name == "Verivox"


@pytest.mark.parametrize("words,kind,name", [
    ("das Malprogramm", "program", "Paint"), ("das Zeichenprogramm Paint", "program", "Paint"),
    ("mspaint", "program", "Paint"), ("die Wettervorhersage", "program", "Wetter"),
    ("den Projektordner Urlaub Italien", "folder", "Urlaub Italien"),
    ("den Autostart-Ordner", "folder", "Autostart"), ("den AppData Ordner", "folder", "AppData"),
    ("den Ordner mit den Schriftarten", "folder", "Schriftarten"),
    ("den Autostart", "settings", "Einstellungen: Autostart"),
    ("Anmeldeoptionen", "settings", "Einstellungen: Anmeldeoptionen"),
    ("die Einstellung für die Textgröße", "settings", "Einstellungen: Textgröße"),
    ("die Einstellungen für mehrere Bildschirme", "settings", "Einstellungen: Anzeige")])
def test_everyday_names_and_words_for_the_kind(words, kind, name, monkeypatch):
    monkeypatch.setattr(pc_open, "tr", lambda text, **k: text.format(**k).replace("Settings", "Einstellungen"))
    t = best(words)
    assert t and t.kind == kind and t.name.split(": ")[-1] in said._both(name.split(": ")[-1])


@pytest.mark.parametrize("said_,name,same", [
    ("bildschirme", "sperrbildschirm", True), ("wildschirm", "bildschirm", True),
    ("zweibildschirme", "sperrbildschirm", False), ("handschuhfach", "schliessfach", False)])
def test_compounds_that_share_only_their_end(said_, name, same):
    assert bool(alike(said_, name)) is same


@pytest.fixture
def disk(tmp_path, monkeypatch):
    """Two folders with a file and a folder of the same name in each."""
    entries = []
    for place in ("Werkstatt", "Archiv"):
        (tmp_path / place / "Plan").mkdir(parents=True)
        (tmp_path / place / "Notiz.txt").write_text("x")
        entries += [pc_open.Entry(p.name, str(p), 1.7e9, p.is_dir())
                    for p in (tmp_path / place, tmp_path / place / "Plan", tmp_path / place / "Notiz.txt")]
    monkeypatch.setattr(pc_open, "files", lambda wait=0: entries)
    return tmp_path


@pytest.mark.parametrize("words,where", [
    ("die Datei Notiz im Ordner Archiv", "Archiv/Notiz.txt"), ("die Datei Notiz in Werkstatt", "Werkstatt/Notiz.txt"),
    ("den Ordner Plan im Werkstatt-Ordner", "Werkstatt/Plan"), ("the folder Plan in Archiv", "Archiv/Plan")])
def test_a_place_in_a_place(disk, words, where):
    assert best(words).where == str(disk / where)


def test_what_lies_in_the_place_itself_goes_before_what_lies_deeper(disk):
    deep = disk / "Archiv" / "Alt" / "2020" / "Plan"
    deep.mkdir(parents=True)
    pc_open.files().insert(0, pc_open.Entry("Plan", str(deep), 1.9e9, True))
    assert best("den Ordner Plan in Archiv").where == str(disk / "Archiv" / "Plan")


def test_what_is_not_in_the_place_named_is_not_taken_from_elsewhere(disk):
    (disk / "Leer").mkdir()
    pc_open.files().append(pc_open.Entry("Leer", str(disk / "Leer"), 1.7e9, True))
    assert not pc_open._inside("datei notiz im ordner leer", {"file"})


@pytest.mark.skipif(sys.platform != "win32", reason="paths of Windows")
def test_paths_written_out(disk, monkeypatch):
    monkeypatch.setenv("WERK", str(disk / "Werkstatt"))
    assert best(str(disk / "Archiv")).where == str(disk / "Archiv")
    assert best("%WERK%\\Plan").where == str(disk / "Werkstatt" / "Plan")
    assert best(f'"{disk}\\Archiv\\Notiz.txt"', {"file"}).kind == "file"
    for gone in ("C:\\gibt\\es\\nicht", "%GIBTESNICHT%", str(disk / "Archiv" / "x")):
        assert find(gone) == []


def test_a_program_written_out_as_a_path_is_asked_about(disk):
    tool = disk / "Archiv" / "tool.exe"
    tool.write_bytes(b"MZ")
    if sys.platform == "win32":
        assert best(str(tool)).ask


def test_no_path_of_the_network_is_looked_at(monkeypatch):
    """To look at one signs in to the other computer."""
    looked = []
    monkeypatch.setattr(pc_open.os.path, "exists", lambda p: looked.append(p) or True)
    monkeypatch.setenv("FERN", "\\\\other\\share")
    assert pc_open._path("\\\\other\\share") is None and pc_open._path("//other/share") is None
    assert not pc_open._path("%FERN%\\x") and not looked


def test_the_newest_file_of_any_folder(disk):
    new = disk / "Archiv" / "Neu.txt"
    new.write_text("x")
    os.utime(disk / "Archiv" / "Notiz.txt", (1e9, 1e9))
    assert best("die neueste Datei im Ordner Archiv").where == str(new)
    assert best("die zuletzt geänderte Datei im Ordner Archiv").where == str(new)


def test_two_of_a_kind_are_both_offered():
    found = find("die Datei Rechnung 2026")
    assert clear(found) is None and {m.target.name for m in found} >= {"Rechnung Dezember 2026.pdf",
        "Rechnung 2026-11.pdf"}


def test_a_month_finds_its_number():
    assert best("die Datei Rechnung November").name == "Rechnung 2026-11.pdf"
    assert pc_open._dated("handoff 2026 12 08", 12) and not pc_open._dated("handoff 2026 11 12", 12)
    assert pc_open._dated("notiz 8 12", 12) and pc_open._dated("rechnung 12 2026",
        12) and not pc_open._dated("teil 12", 12)


def test_an_open_window_goes_before_a_new_one():
    assert best("Word").window.title == "Angebot Müller.docx - Word"
    assert best("ein neues Fenster von Word").new


def test_risky_things_carry_a_question():
    assert find("Uninstall GIMP")[0].target.ask
    assert best("die Datei setup tool").ask
    assert not best("Word").ask and not best("die Datei Mietvertrag").ask


@pytest.mark.parametrize("name", ["a.exe", "a.BAT", "a.ps1", "a.js", "a.vbs", "a.msi", "a.lnk", "a.reg", "a.hta",
                                  "a.scr", "a.pdf.exe",
                                  "a.jar", "a.cmd", "a.msp", "a.settingcontent-ms", "a.library-ms", "a.theme",
                                  "a.appref-ms", "a.pyz", "a.pyc", "a.diagcab", "a.workflow",
                                  "Rechnung.{3050f4d8-98b5-11cf-bb82-00aa00bdce0b}"])
def test_scripts_and_programs_are_dangerous(name):
    assert pc_open._file_target(pc_open.Entry(name, "C:/Users/Anna/Downloads/" + name, 0, False)).ask


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_a_name_without_an_ending_beside_a_script(tmp_path):
    """Windows runs "Rechnung.bat" when "Rechnung" is opened."""
    (tmp_path / "Rechnung").write_text("x")
    entry = pc_open.Entry("Rechnung", str(tmp_path / "Rechnung"), 0, False)
    assert not pc_open._file_target(entry).ask
    (tmp_path / "Rechnung.bat").write_text("rem")
    assert pc_open._file_target(entry).ask


@pytest.mark.parametrize("path,opened", [("C:\\X\\Setup", "C:\\X\\Setup\\"), ("D:\\", "D:\\"),
                                         ("shell:RecycleBinFolder", "shell:RecycleBinFolder")])
def test_a_folder_is_opened_and_not_the_program_beside_it(monkeypatch, path, opened):
    """Windows runs "Setup.exe" when the folder "Setup" is opened without a stroke at the end."""
    got = []
    monkeypatch.setattr(pw, "_user32", SimpleNamespace(AllowSetForegroundWindow=lambda n: 1), raising=False)
    monkeypatch.setattr(pc_open, "_shell_open", lambda where, folder="": got.append(where) or ("", 0))
    pc_open._start(pc_open.Target("folder", "Setup", path))
    assert got == [opened]


def test_a_mac_program_is_no_folder(monkeypatch):
    monkeypatch.setattr(pc_open, "IS_MACOS", True)
    downloads = "/Users/anna/Downloads/"
    assert pc_open._file_target(pc_open.Entry("Spiel.app", downloads + "Spiel.app", 0, True)).ask
    assert not pc_open._file_target(pc_open.Entry("Version 1.2", downloads + "Version 1.2", 0, True)).ask


def test_a_program_in_downloads_known_by_its_place_only():
    p = pc_open.Program("Rechner", "C:\\Users\\Anna\\Downloads\\Rechner.exe")
    assert pc_open._program_target(p).ask


@pytest.mark.parametrize("words,url", [
    ("heise Punkt de", "https://heise.de"), ("spiegel.de", "https://spiegel.de"),
    ("w w w punkt example punkt com", "https://www.example.com"),
    ("stadt minus muenster punkt de", "https://stadt-muenster.de"), ("example dot org slash hilfe",
    "https://example.org/hilfe"),
    ("localhost:8080", "http://localhost:8080"), ("https://example.org/A?b=C", "https://example.org/A?b=C"),
    ("Das ist ein Satz.", ""), ("Notiz.txt", ""), ("z. B.", ""), ("", ""), ("1.5", "")])
def test_addresses_said_aloud(words, url):
    assert address(words) == url


@pytest.mark.parametrize("words", ["javascript:alert(1)", "file:///C:/Windows/System32/calc.exe", "ms-msdt:/id",
                                   "calc.exe"])
def test_no_address_of_another_kind(words):
    assert not address(words)
    assert all(m.target.where.startswith("http") for m in find(words) if m.target.kind in ("web", "site"))


@pytest.mark.parametrize("words,site,what", [
    ("such auf YouTube nach Katzen", "YouTube", "Katzen"), ("search Amazon for a lamp", "Amazon", "?k=lamp"),
    ("google mal nach Wetter & Wind", "Google", "Wetter+%26+Wind"), ("Suche Lampen auf Amazon", "Amazon", "?k=Lampen"),
    ("Such das Wetter im Internet", "Google", "Wetter")])
def test_searches(words, site, what):
    t = pc_open.search(words)
    assert t.kind == "search" and t.detail == site and what in t.where


@pytest.mark.parametrize("words", ["Google hat neue Zahlen vorgelegt", "ich suche auf dem Dachboden nach Kisten", "",
                                   "Wir müssen das Problem bei Google suchen", "Das kann man googlen",
                                   "Such das mal im Internet", "Suche etwas bei Amazon", "Suche Hilfe in der Not",
                                   "Suche den Fehler in dieser Datei"])
def test_no_searches(words):
    assert pc_open.search(words) is None


def test_every_site_line_is_whole():
    seen = {}
    for names, url, template in pc_open._sites:
        assert names[0] and url.startswith("https://"), names
        assert not template or template.startswith("https://") and "%s" in template, names
        for n in names:
            assert seen.setdefault(fold(n), names[0]) == names[0], n
    assert len(pc_open._sites) >= 150


def test_fold_and_sound():
    assert fold("Öffne  Straße!") == "oeffne strasse"
    assert alike("krom", "chrome") > 0.85 and alike("eksel", "excel") > 0.85
    assert alike("word", "wort") < 1 and alike("", "x") == 0
    assert likeness("paint", "paint net") < likeness("paint", "paint")


def test_kinds_are_kept():
    assert all(m.target.kind == "folder" for m in find("Bilder", ("folder",)))
    assert not find("Word", ("site",))


def test_many_at_once():
    """find() from several threads, as the agent and a command may ask at once."""
    out = []
    threads = [threading.Thread(target=lambda: out.append(best("Chrome").name)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert out == ["Google Chrome"] * 8


# ======================================================================= opening
def test_an_open_window_only_comes_forward(monkeypatch):
    monkeypatch.setattr(pw, "is_open", lambda w: True)
    monkeypatch.setattr(pw, "activate", lambda w: True)
    monkeypatch.setattr(pc_open, "_start", lambda t: pytest.fail("started again"))
    done = pc_open.launch(best("Word"))
    assert done.ok and done.window.program == "Word"


class Bridge:
    def __init__(self):
        self.asked = []

    def connected(self):
        return True

    def clients(self):
        return [{"browser": "Chrome"}]

    def call(self, op, timeout=10, **args):
        self.asked.append((op, args))


def test_a_site_goes_over_the_extension(monkeypatch):
    monkeypatch.setattr(pw, "activate", lambda w: True)
    monkeypatch.setattr(pc_open, "_start", lambda t: pytest.fail("the default browser was not needed"))
    bridge, target = Bridge(), best("YouTube")
    done = pc_open.launch(target, bridge)
    assert done.ok and bridge.asked == [("open", {"url": target.where,
                                                  "reuse": True})] and done.window.program == "Google Chrome"


def test_what_cannot_start_is_a_sentence(monkeypatch):
    monkeypatch.setattr(pc_open, "_start", lambda t: ("no such file", 0))
    done = pc_open.launch(best("Discord", ("program",)))
    assert not done.ok and "no such file" in done.text
    monkeypatch.setattr(pc_open, "_start", lambda t: 1 / 0)
    assert not pc_open.launch(best("Discord", ("program",))).ok


def test_a_window_that_is_gone(monkeypatch):
    monkeypatch.setattr(pw, "is_open", lambda w: False)
    monkeypatch.setattr(pc_open, "_start", lambda t: pytest.fail("nothing to start"))
    w = pw.windows()[1]
    assert not pc_open.launch(pc_open.Target("window", w.title, str(w.hwnd), window=w)).ok


def test_desktop_files():
    entry = pc_open.parse_desktop("[Desktop Entry]\nType=Application\nName=Files\nName[de]=Dateien\nExec=nautilus %U\n"
                                  "[Desktop Action new]\nName=New window\nExec=nautilus -w\n", "de")
    assert entry["shown"] == "Dateien" and entry["Exec"].startswith("nautilus")
    assert "nautilus -w" not in entry.values()


@pytest.mark.parametrize("said, what", [
    ("Such auf Idealo nach einer Kaffeemaschine unter 100 Euro und sortier nach Preis", None),
    ("Such auf eBay nach Fahrrädern, dann filter nach Damenrädern", None),
    ("Search YouTube for bike repair and sort by date", None),
    ("Such auf Idealo nach einer Kaffeemaschine", "Kaffeemaschine"),
    ("Such auf YouTube nach Lesen und Schreiben lernen", "Lesen und Schreiben lernen"),
    ("Such auf Wikipedia nach Romeo und Julia", "Romeo und Julia")])
def test_a_second_task_does_not_end_up_in_the_search_word(said, what):
    target = pc_open.search(said)
    assert target is None if what is None else target is not None and target.name.startswith(what)


def test_the_index_is_read_from_end_to_end_only_for_what_was_called_a_file(monkeypatch):
    """"Öffne den Rechner und rechne 1249 x 19 %": nobody waits seconds for a file named after a sum."""
    asked = []
    monkeypatch.setattr(pc_open, "_search_index", lambda tokens, inside=False: asked.append(inside) or [])
    monkeypatch.setattr(pc_open, "files", lambda wait=0: [])
    monkeypatch.setattr(pc_open, "_fresh", lambda folder: [])
    pc_open._entries("zahnarzt rechnung", True, True, (), asked=False)
    pc_open._entries("zahnarzt rechnung", True, True, (), asked=True)
    assert asked == [False, True]
