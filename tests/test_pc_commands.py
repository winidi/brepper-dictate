"""pc_commands.py: what is a command and what is a sentence, on an invented
computer (pc_utterances.py), and what running a command does, with the
windows, keys and sound of the computer replaced."""
import datetime
import re
from dataclasses import replace

import pytest

import pc_commands as pc
import pc_open
import pc_utterances as said
import pc_windows as pw

ROWS = list(said.rows(said.SPOKEN))


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    said.invent(monkeypatch)


# ================================================================= understanding
@pytest.mark.parametrize("text", [said.SPOKEN, said.HEARD], ids=["spoken", "heard"])
def test_what_people_say(text):
    wrong = [(u, name, want, pc.match(u)) for u, name, want in said.rows(text) if not said.fits(pc.match(u), name,
        want)]
    assert not wrong, "\n".join(f"{u!r}: want {n} {w}, got {c and (c.name, c.args)}" for u, n, w, c in wrong)


def test_sentences_are_no_commands():
    assert not [s for s in said.SENTENCES.strip().splitlines() if pc.match(s)]


def test_the_lists_are_long_enough():
    assert len(ROWS) >= 250 and len(said.SENTENCES.strip().splitlines()) >= 150
    spoken = [u for u, *_ in ROWS]
    assert len(spoken) - spoken.index("Open the calculator") >= 60          # the English ones


@pytest.mark.parametrize("change", [str.lower, str.upper, lambda s: s.rstrip("?.! "), lambda s: s + "...",
                                    lambda s: "Ähm, " + s,
                                    lambda s: "  " + s.replace(" ", "  ") + " "])
def test_manners_and_marks_do_not_matter(change):
    for u, name, want in ROWS[::17]:
        if name != "type":                                  # there the words are the text itself
            assert said.fits(pc.match(change(u)), name, want), change(u)


@pytest.mark.parametrize("u", ["", "   ", "...", "?", "bitte", "Hey Brepper", "a" * 5000, "öffne", "öffne den",
                               "schließe", "und", "\n\n",
                               "öffne ihn", "Mach es zu und dann auf und dann zu und dann auf"])
def test_nothing_much_is_nothing(u):
    assert pc.match(u) is None


@pytest.mark.parametrize("u", ["Mach den Rechner aus", "Mach den Computer aus", "Rechner aus", "Shut down the computer",
                               "Starte den Rechner neu", "Fahr den PC herunter"])
def test_switching_the_computer_off_is_not_about_the_calculator(u):
    assert pc.match(u) is None and pc.match(u, bare=True) is None


def test_the_bare_name_only_where_commands_are_spoken():
    for u, name in (("Rechner bitte", "Rechner"), ("Word auf", "Word"), ("Ich brauche Chrome", "Google Chrome"),
                    ("YouTube", "YouTube")):
        assert pc.match(u) is None
        assert said.fits(pc.match(u, bare=True), "open", name), u
    assert pc.match("Das Wetter ist schön", bare=True) is None


def test_chains_only_of_harmless_things():
    c = pc.match("Öffne Word und Spotify")
    assert [(s.name, s.matches[0].target.name) for s in c.steps] == [("open", "Word"), ("open", "Spotify")]
    for u in ("Geh zurück und mach das Fenster zu", "Öffne Word und mach es zu", "Öffne Word und mach den Tab zu",
              "Öffne den Editor und schreib Hallo",
              "Markier alles und kopier es", "Öffne Word und sperr den PC"):
        assert pc.match(u) is None, u


def steps(text):
    c = pc.match(text)
    return [(s.name, s.matches[0].target.name if s.matches else "") for s in c.steps] if c else None


@pytest.mark.parametrize("text", [
    "Öffne Word sowie Spotify", "Öffne sowohl Word als auch Spotify", "Öffne Word und auch Spotify",
    "Word und Spotify öffnen", "Mach Word und Spotify auf", "Open Word as well as Spotify", "Open both Word and Spotify",
    "Öffne Word und dann noch Spotify"])
def test_two_things_in_one_sentence(text):
    assert steps(text) == [("open", "Word"), ("open", "Spotify")]


def test_a_verb_counts_for_all_parts():
    assert steps("Öffne Excel und schließe Spotify") == [("open", "Excel"), ("close", "Spotify")]
    assert steps("Mach Spotify zu und den Editor auch") == [("close", "Spotify"), ("close", "Editor")]
    assert steps("Schließe den Editor und Spotify") == [("close", "Editor"), ("close", "Spotify")]
    assert steps("Mach Excel auf und den Editor zu") == [("open", "Excel"), ("close", "Editor")]
    assert steps("Leg den Editor nach links und Word nach rechts") == [("snap", "Editor"), ("snap", "Word")]


def test_one_page_with_two_names_is_opened_once():
    c = pc.match("Öffne die Einstellungen für Farben und Dunkelmodus")
    assert c.name == "open" and "colors" in c.matches[0].target.where


def test_two_folders_are_no_file_that_sounds_like_both(monkeypatch):
    more = [*pc_open.files(), pc_open.Entry("wa_dokument.png", "C:/Users/Anna/Pictures/wa_dokument.png", 1.7e9, False)]
    monkeypatch.setattr(pc_open, "files", lambda wait=0: more)
    assert [name for name, _ in steps("Öffne Bilder und Dokumente")] == ["open", "open"]


@pytest.mark.parametrize("text", [
    "Du, öffne mal bitte Word", "Sei doch so lieb und öffne Word", "Wärst du so nett, mir Word zu öffnen",
    "Könntest du vielleicht einmal Word aufmachen", "Dann öffne einmal Word", "Würden Sie bitte Word öffnen",
    "Sag mal, könntest du mir Word öffnen?", "Wärst du so lieb und machst mir Word auf?"])
def test_more_manners(text):
    assert said.fits(pc.match(text), "open", "Word"), text


@pytest.mark.parametrize("text", ["Dann ging er nach Hause", "Du, das war schön", "Vielleicht öffnen sie morgen",
                                  "Wir legen die Karten nebeneinander", "Ich bräuchte mehr Zeit", "Sag mal, machst du Witze",
                                  "Machst du mir ein Brot"])
def test_manners_make_no_command_of_a_sentence(text):
    assert pc.match(text) is None


def test_a_program_from_downloads_is_asked_about():
    c = pc.match("Öffne die Datei setup tool")
    assert c.name == "open" and c.matches[0].target.ask
    assert pc.match("Öffne die Datei setup tool und Word") is None


@pytest.mark.parametrize("words,keys", [
    ("Steuerung C", "ctrl+c"), ("Strg Umschalt T", "ctrl+shift+t"), ("Alt F4", "alt+f4"), ("Windows D", "win+d"),
    ("F zwölf", "f12"),
    ("Bild ab", "pagedown"), ("Pfeil links", "left"), ("control shift escape", "ctrl+shift+esc"), ("Knopf", ""),
    ("", ""), ("Senden", "")])
def test_spoken_keys(words, keys):
    assert pc.spoken_keys(words) == keys


def test_numbers():
    words = ("30", "dreißig", "fünfundzwanzig", "forty five", "hundert", "null", "viel")
    assert [pc.number(w) for w in words] == [30, 30, 25, 45, 100, 0, None]


# ======================================================================= running
class Desk:
    """The computer behind pc_windows: keeps what was done to it."""

    def __init__(self, monkeypatch):
        self.did, self.level, self.closes = [], 40, True
        self.all = pw.windows()
        for name in ("activate", "minimize", "maximize", "restore", "snap", "press", "type_text", "scroll", "media",
                     "place"):
            monkeypatch.setattr(pw, name, self.doer(name))
        for name, value in (("close", self.close), ("is_open", lambda w: w in self.all), ("volume", self.volume),
                            ("window", lambda hwnd: next((w for w in self.all if w.hwnd == hwnd), None)),
                            ("windows", lambda own=False: list(self.all)), ("placement", lambda w: "as it was"),
                            ("front", lambda own=False: self.all[0] if self.all else None),
                            ("has_dialog", lambda w: not self.closes), ("clipboard_count", lambda: 0),
                            ("clipboard_lines", lambda: 0), ("password_field", lambda: False),
                            ("show_desktop", self.doer("desktop")), ("lock_screen", self.doer("lock")),
                            ("battery", lambda: (81, False))):
            monkeypatch.setattr(pw, name, value)
        monkeypatch.setattr(pc_open, "launch", self.launch)

    def doer(self, name):
        def act(*args):
            self.did.append((name, *(getattr(a, "program", a) for a in args)))
            return True
        return act

    def close(self, w, wait=2.0):
        self.did.append(("close", w.program))
        if self.closes:
            self.all.remove(w)
        return self.closes

    def volume(self, step=0, absolute=False):
        if step in ("mute", "unmute"):
            self.level = abs(self.level) * (-1 if step == "mute" else 1)
        else:
            self.level = step if absolute else self.level + step
        return max(-1, self.level)

    def launch(self, target, bridge=None, wait=8.0):
        self.did.append(("launch", target.name))
        return pc_open.Opened(True, target.name + " opened.", target.window)


@pytest.fixture
def desk(monkeypatch, computer):
    return Desk(monkeypatch)


class Bridge:
    def __init__(self, browser="Chrome", answer=None, error=None):
        self.asked, self.browser, self.answer, self.error = [], browser, answer or {}, error

    def connected(self):
        return True

    def clients(self):
        return [{"browser": self.browser}]

    def call(self, op, timeout=10, **args):
        self.asked.append((op, args))
        if self.error:
            raise RuntimeError(self.error)
        return self.answer


def do(text, bridge=None, front=None):
    return pc.run(pc.match(text), pc.Context(bridge, front))


def named(desk, program):
    return next(w for w in desk.all if w.program == program)


def test_keys_go_to_the_window_in_front(desk):
    assert do("Neuer Tab").ok and desk.did == [("press", "ctrl+t", "Google Chrome")]


def test_tab_commands_find_the_browser_behind_another_window(desk):
    do("Neuer Tab", front=named(desk, "Word"))
    assert desk.did == [("press", "ctrl+t", "Google Chrome")]


def test_closing_a_tab_behind_another_window_is_asked_about(desk):
    r = do("Tab schließen", front=named(desk, "Word"))
    assert r.ask and "Tagesschau" in r.ask and not desk.did
    assert r.go().ok and desk.did == [("press", "ctrl+w", "Google Chrome")]


def test_nothing_is_typed_into_a_password_field(desk, monkeypatch):
    monkeypatch.setattr(pw, "password_field", lambda: True)
    r = do("Schreib Hallo Welt")
    assert not r.ok and "yourself" in r.text and not [d for d in desk.did if d[0] == "type_text"]


def test_several_lines_for_a_terminal_are_asked_about(desk, monkeypatch):
    terminal(desk)
    monkeypatch.setattr(pw, "clipboard_lines", lambda: 3)
    r = do("Einfügen")
    assert r.ask and "3" in r.ask and not desk.did
    assert r.go().ok and desk.did == [("press", "ctrl+shift+v", "Terminal")]
    monkeypatch.setattr(pw, "clipboard_lines", lambda: 1)
    assert do("Einfügen").ok


def test_undo_of_a_closed_tab(desk):
    do("Schließe den Tab").undo()
    assert desk.did[-1] == ("press", "ctrl+shift+t", "Google Chrome")


def test_scrolling_over_the_extension(desk):
    bridge = Bridge(answer={"y": 900, "below": 0})
    r = do("Scroll runter", bridge)
    assert r.ok and bridge.asked == [("scroll", {"to": "down", "pages": 1})] and not desk.did and "end" in r.text


def test_scrolling_by_wheel_when_the_extension_fails_or_is_in_another_browser(desk):
    do("Scroll runter", Bridge(error="lost"))
    do("Scroll hoch", Bridge(browser="Firefox"))
    assert [(d[0], d[1] > 0) for d in desk.did] == [("scroll", True), ("scroll", False)]


def test_back_over_the_extension_only_in_the_browser_in_front(desk):
    bridge = Bridge()
    assert do("Geh zurück", bridge).ok and bridge.asked == [("back", {})]
    do("Geh zurück", bridge, front=named(desk, "Explorer"))
    assert desk.did == [("press", "alt+left", "Explorer")] and len(bridge.asked) == 1


def test_undoing_the_sound_leaves_it_as_it_was(desk):
    do("Ton an").undo()
    assert desk.level == 40
    do("Ton aus").undo()
    assert desk.level == 40


def test_nothing_to_go_back_to(desk):
    class Fresh(Bridge):
        def call(self, op, **args):
            raise RuntimeError(pc.tr("There is no page before this one."))
    r = do("Geh zurück", Fresh())
    assert not r.ok and "no page before" in r.text and not desk.did


def test_a_browser_built_from_chromium_is_known(desk):
    bridge = Bridge()
    bridge.clients = lambda: [{"browser": "Chromium"}]
    testing = replace(named(desk, "Google Chrome"), program="Google Chrome for Testing", exe="chrome")
    assert pc.pc_open.runs_in(bridge, testing) and not pc.pc_open.runs_in(bridge, named(desk, "Explorer"))


def test_volume_and_its_undo(desk):
    r = do("Lautstärke auf 70 Prozent")
    assert desk.level == 70 and "70" in r.text
    r.undo()
    assert desk.level == 40


def test_close_tells_when_a_question_is_open(desk):
    desk.closes = False
    r = do("Schließe Word")
    assert not r.ok and "asks" in r.text and ("activate", "Word") in desk.did


def test_close_with_two_windows_asks_which(desk):
    desk.all.append(replace(named(desk, "Word"), hwnd=77, title="Brief.docx - Word"))
    r = do("Schließe Word")
    assert not r.ok and not desk.did and {c.name for c in r.choices} == {"Angebot Müller.docx - Word",
        "Brief.docx - Word"}
    assert next(c for c in r.choices if c.name.startswith("Brief")).go().ok and desk.did == [("close", "Word")]
    assert [w.title for w in desk.all if w.program == "Word"] == ["Angebot Müller.docx - Word"]


def test_a_terminal_is_not_closed_without_a_question(desk):
    desk.all.insert(0, replace(desk.all[0], hwnd=88, program="Terminal", exe="windowsterminal", title="build"))
    r = do("Schließe das Fenster")
    assert not r.ok and r.ask and r.go and not desk.did
    assert r.go().ok and desk.did == [("close", "Terminal")]


def test_who_names_a_page_means_its_tab_and_not_the_browser(desk):
    r = do("Schließ die Tagesschau")
    assert r.ok and desk.did == [("press", "ctrl+w", "Google Chrome")]
    r.undo()
    assert desk.did[-1] == ("press", "ctrl+shift+t", "Google Chrome")
    do("Schließ Chrome")
    assert desk.did[-1] == ("close", "Google Chrome")


def terminal(desk):
    desk.all.insert(0, replace(desk.all[0], hwnd=88, program="Terminal", exe="windowsterminal", title="build"))


def test_a_tab_of_the_terminal_is_asked_about_and_no_other_tab_goes(desk):
    terminal(desk)
    r = do("Tab schließen")
    assert not r.ok and r.ask and not desk.did
    assert r.go().ok and desk.did == [("press", "ctrl+shift+w", "Terminal")]
    r = do("Letzten Tab wiederherstellen")
    assert not r.ok and "Terminal" in r.text and len(desk.did) == 1


@pytest.mark.parametrize("u", ["Rückgängig", "Speichern", "Ausschneiden", "Such hier nach Fehler"])
def test_what_would_harm_a_terminal_is_not_done_there(desk, u):
    terminal(desk)
    r = do(u)
    assert not r.ok and "Terminal" in r.text and not desk.did


def test_searching_in_the_page_never_presses_enter(desk, monkeypatch):
    monkeypatch.setattr(pc.time, "sleep", lambda s: None)
    assert do("Such auf dieser Seite nach Preis").ok
    assert desk.did == [("press", "ctrl+f", "Google Chrome"), ("type_text", "Preis", "Google Chrome")]
    monkeypatch.setattr(pw, "type_text", lambda text, w=None: False)
    assert not do("Such auf dieser Seite nach Preis").ok


def test_the_hotkey_pressed_over_our_own_window_or_the_desktop(desk):
    ours = replace(desk.all[0], hwnd=90, program="Brepper", exe="dictate", own=True)
    desktop = replace(desk.all[0], hwnd=91, program="Explorer", exe="explorer", title="Program Manager", kind="Progman")
    for front in (ours, desktop) if pw.sys.platform == "win32" else (ours,):
        desk.all.append(front)
        desk.did.clear()
        do("Schreib Hallo Welt", front=front)
        assert desk.did[-1] == ("type_text", "Hallo Welt", "Google Chrome")
        do("Minimiere das Fenster", front=front)
        assert desk.did[-1] == ("minimize", "Google Chrome")


def test_alt_f4_closes_with_the_same_questions(desk):
    do("Alt F4")
    assert desk.did == [("close", "Google Chrome")]
    terminal(desk)
    assert do("Drück Alt F4").ask and len(desk.did) == 1


def test_locking(desk, monkeypatch):
    assert do("Drück Windows L").ok and desk.did == [("lock",)]
    monkeypatch.setattr(pw, "lock_screen", lambda: False)
    r = do("PC sperren")
    assert not r.ok and "locked" not in r.text


@pytest.mark.skipif(pw.sys.platform != "win32", reason="Windows only")
def test_keys_that_no_program_can_press(desk):
    r = do("Drück Steuerung Alt Entfernen")
    assert not r.ok and "Ctrl+Alt+Delete" in r.text and not desk.did


def test_a_quotation_mark_that_never_closes():
    assert pc.match('Write "hello world"').args["text"] == "hello world"
    assert pc.match("Schreib „Hallo Welt“").args["text"] == "Hallo Welt"


def test_closing_what_is_not_open(desk):
    r = do("Schließe Discord")
    assert not r.ok and "not open" in r.text and not desk.did


def test_a_risky_target_is_asked_about_before_it_runs(desk):
    r = do("Öffne die Datei setup tool")
    assert not r.ok and r.ask and not desk.did
    assert r.go().ok and [d[0] for d in desk.did] == ["launch"]


def test_copy_says_when_nothing_was_marked(desk, monkeypatch):
    monkeypatch.setattr(pw, "clipboard_count", lambda: 5)
    r = do("Kopieren")
    assert not r.ok and "marked" in r.text


def test_copy_in_a_terminal_does_not_stop_the_program(desk):
    desk.all.insert(0, replace(desk.all[0], hwnd=88, program="Terminal", exe="windowsterminal"))
    do("Kopieren")
    assert ("press", "ctrl+c", "Terminal") not in desk.did and desk.did == [("press", "ctrl+shift+c", "Terminal")]


def test_a_chain_stops_where_it_fails(desk, monkeypatch):
    monkeypatch.setattr(pc_open, "launch", lambda t, *a, **k: pc_open.Opened(False, "no"))
    r = do("Öffne Word und Spotify")
    assert not r.ok and r.text == "no"


def test_a_chain_goes_on_after_the_answer(desk, monkeypatch):
    """The first asks which of two windows; once that is said, the second is not forgotten."""
    other = replace(named(desk, "Editor"), hwnd=99, title="Brief – Notepad")
    desk.all.append(other)
    desk.all.insert(0, desk.all.pop(1 + 1))                 # neither of the two is in front
    r = do("Schließe den Editor und Spotify")
    assert not r.ok and len(r.choices) == 2 and ("close", "Spotify") not in desk.did
    after = r.choices[0].go()
    assert after.ok and [d for d in desk.did if d[0] == "close"] == [("close", "Editor"), ("close", "Spotify")]


def test_side_by_side(desk):
    r = do("Leg Word und den Editor nebeneinander")
    assert r.ok and [d for d in desk.did if d[0] == "snap"] == [("snap", "Word", "left"), ("snap", "Editor", "right")]
    assert r.undo().ok and [d[1] for d in desk.did if d[0] == "place"] == ["Word", "Editor"]
    desk.did.clear()
    assert do("Die beiden Fenster nebeneinander").ok
    assert [d[1] for d in desk.did if d[0] == "snap"] == [w.program for w in desk.all[:2]]
    del desk.all[1:]
    r = do("Beide Fenster nebeneinander")
    assert not r.ok and r.text


def test_the_window_before(desk):
    for u in ("Zurück zum vorigen Fenster", "Vorheriges Fenster", "Geh wieder ins letzte Fenster"):
        assert pc.match(u).name == "switch_last", u


def test_answers(desk, monkeypatch):
    monkeypatch.setattr(pc, "language", lambda: "de")
    assert re.search(r"\d\d:\d\d", do("Wie spät ist es?").text)
    day = pc._run_clock(pc.Command("date"), None, datetime.datetime(2026, 12, 24))
    assert day.text == "Heute ist Donnerstag, der 24. Dezember 2026."
    assert "81" in do("Wie voll ist der Akku?").text
    assert all(n in do("Was ist offen?").text for n in ("Word", "Spotify", "Editor"))


def test_nothing_in_front(desk):
    desk.all.clear()
    for u in ("Scroll runter", "Minimiere das Fenster", "Kopieren", "Drück Enter", "Schreib Hallo Welt",
              "Fenster schließen"):
        r = do(u)
        assert not r.ok and r.text, u


def test_run_never_raises(desk, monkeypatch):
    def broken(*a):
        raise OSError("gone")
    monkeypatch.setattr(pw, "press", broken)
    r = do("Neuer Tab")
    assert not r.ok and "gone" in r.text


def test_every_command_can_run():
    assert {name for _, name, _ in ROWS} | {rule[0] for rule in pc._RULES} <= set(pc._RUN)


@pytest.mark.parametrize("said", [
    "Such hier nach Fahrradkette und sag mir, wer die Rollenkette erfunden hat.",
    "Such hier das Wort Rhythmus und sag mir, wie man es trennt.",
    "Such hier nach Schuhen und klick auf das erste Ergebnis",
    "Such hier nach Fahrradkette, wer hat sie erfunden?",
    "Such auf YouTube nach Fahrradkette wechseln und spiel das erste Video ab",
    "Such auf Google nach Bremen und sag mir, wie viele Einwohner es hat",
    "Google mal Bremen und lies mir den ersten Treffer vor",
    "Such bei Amazon nach Kopfhörern und leg sie in den Warenkorb",
    "Search here for shoes and tell me the price",
    "Search YouTube for bike chains and play the first one, then open the comments"])
def test_a_search_with_a_second_task_behind_it_goes_to_the_model(said):
    c = pc.match(said)
    assert c is None or c.name == "chain", c


@pytest.mark.parametrize("said, words", [
    ("Such hier nach Romeo und Julia", "Romeo und Julia"), ("Such hier nach Lesen und Schreiben", "Lesen und Schreiben"),
    ("Such hier nach Kauf und Miete", "Kauf und Miete"), ("Such hier das Wort Rhythmus", "Rhythmus"),
    ("Search here for plug and play", "plug and play"), ("Search here for search and rescue", "search and rescue")])
def test_an_and_in_the_search_words_stays(said, words):
    assert pc.match(said).args["text"] == words


@pytest.mark.parametrize("said", ["Such auf Wikipedia nach Romeo und Julia", "Such auf Google, wie man Reis kocht",
                                  "Such auf YouTube nach Fahrradkette wechseln", "Search YouTube for stop and go traffic"])
def test_a_plain_web_search_stays_instant(said):
    assert pc.match(said).name == "open"


@pytest.mark.parametrize("said", ["Schreib Brot auf die Einkaufsliste", "Schreib Brot und Butter auf meinen Zettel", "Tippe Hamburg in das Suchfeld",
                                  "Gib Hamburg in die Suche ein", "Write milk on the shopping list"])
def test_a_place_that_is_named_is_looked_for_and_not_typed(said):
    assert pc._to_type(said) is None


@pytest.mark.parametrize("said, text", [("Schreib ich freue mich auf die Ferien", "ich freue mich auf die Ferien"), ("Schreib Treffpunkt vor dem Kino", "Treffpunkt vor dem Kino"),
                                        ("Schreib: Brot auf die Liste", "Brot auf die Liste"), ("Schreib „Brot auf die Liste“", "Brot auf die Liste"), ("Schreib Milch", "Milch")])
def test_a_text_of_ones_own_is_typed_as_it_was_said(said, text):
    assert pc._to_type(said).args["text"] == text


@pytest.mark.parametrize("said, text", [("Search this page for shipping", "shipping"), ("Look for the word refund on this page", "refund"), ("Find shipping on this page", "shipping"), ("Such auf der Seite nach Versand", "Versand")])
def test_searching_the_page_in_both_languages(said, text):
    c = pc.match(said)
    assert c.name == "find_here" and c.args["text"] == text


@pytest.mark.parametrize("said, step", [("Turn it up a little", 5), ("Turn it down a bit", -5), ("Turn it up", 10), ("Mach mal etwas lauter", 5)])
def test_a_little_louder_in_both_languages(said, step):
    c = pc.match(said)
    assert (c.name, c.args) == ("volume", {"step": step})
