import json
import threading
import time

import pytest

import core


# --- vocabulary ------------------------------------------------------------

def test_parse_vocabulary_terms_replacements_and_comments():
    terms, repl = core.parse_vocabulary(
        "Parakeet\n# a comment\nPost Gres -> PostgreSQL   # trailing comment\n\n  ->  broken\n"
    )
    assert terms == ["Parakeet", "PostgreSQL"]
    assert repl == [("Post Gres", "PostgreSQL")]


def test_apply_replacements_whole_words_any_case_longest_first():
    repl = [("Gres", "X"), ("Post Gres", "PostgreSQL"), ("parakit", "Parakeet")]
    text = "Wir nutzen post gres und PARAKIT, aber nicht Postgresql."
    assert core.apply_replacements(text, repl) == "Wir nutzen PostgreSQL und Parakeet, aber nicht Postgresql."


def test_whisper_prompt_is_unique_and_bounded():
    assert core.whisper_prompt(["a", "b", "a"]) == "a, b"
    long = ["x" * 100] * 20
    prompt = core.whisper_prompt(long)
    assert prompt == "x" * 100          # duplicates collapse
    many = [f"term{i:03d}" + "y" * 90 for i in range(20)]
    assert len(core.whisper_prompt(many)) <= core.PROMPT_MAX_CHARS


def test_vocabulary_terms_from_config():
    cfg = {"vocabulary": "Anna Schmidt\nParakit -> Parakeet\nParakeet"}
    assert core.vocabulary_terms(cfg) == ["Anna Schmidt", "Parakeet"]


def test_fresh_config_starts_on_the_local_model(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CONFIG_PATH", tmp_path / "config.json")
    cfg = core.load_config()
    assert cfg["provider"] == "parakeet_local"
    assert cfg["model"] == core.PROVIDERS["parakeet_local"]["default_model"]


def test_config_without_provider_stays_on_groq(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CONFIG_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"api_key": "gsk_x", "key": "f9"}))
    cfg = core.load_config()
    assert (cfg["provider"], cfg["model"]) == ("groq", "whisper-large-v3-turbo")
    (tmp_path / "config.json").write_text(json.dumps({"provider": "openai"}))
    assert core.load_config()["provider"] == "openai"


def test_load_config_migrates_polish_vocabulary(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CONFIG_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"polish_vocabulary": "Alt", "key": "f8"}))
    cfg = core.load_config()
    assert cfg["vocabulary"] == "Alt"
    assert "polish_vocabulary" not in cfg
    assert cfg["key"] == "f8"
    assert cfg["output_method"] == "paste"


# --- paste shortcut per window -----------------------------------------------

@pytest.mark.parametrize("wm_class, shortcut", [
    ("gnome-terminal-server Gnome-terminal", "ctrl+shift+v"),
    ("konsole konsole", "ctrl+shift+v"),
    ("Alacritty Alacritty", "ctrl+shift+v"),
    ("xterm XTerm", "shift+Insert"),
    ("urxvt URxvt", "shift+Insert"),
    ("firefox Navigator", "ctrl+v"),
    ("", "ctrl+v"),
    (None, "ctrl+v"),
])
def test_paste_shortcut(wm_class, shortcut):
    assert core.paste_shortcut(wm_class) == shortcut


def test_paste_x11_unavailable_on_wayland(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    with pytest.raises(core.PasteUnavailable):
        core.paste_x11("hallo")


def test_type_text_falls_back_to_typing_once_told(monkeypatch):
    told = []
    typed = []
    monkeypatch.setattr(core, "IS_LINUX", True)
    monkeypatch.setattr(core, "IS_WINDOWS", False)
    monkeypatch.setattr(core, "_paste_fallback_told", False)
    monkeypatch.setattr(core, "notify", lambda msg, **kw: told.append(msg))
    monkeypatch.setattr(core, "_type_keys", lambda text: typed.append(text) or True)

    def no_paste(text):
        raise core.PasteUnavailable("no clipboard tool")
    monkeypatch.setattr(core, "paste_x11", no_paste)
    assert core.type_text("eins", method="paste") is True
    assert core.type_text("zwei", method="paste") is True
    assert typed == ["eins", "zwei"]
    assert len(told) == 1                 # the notice comes once per run
    assert core.type_text("", method="paste") is True


def test_type_text_method_type_skips_paste(monkeypatch):
    calls = []
    monkeypatch.setattr(core, "_paste", lambda text, app: calls.append("paste") or True)
    monkeypatch.setattr(core, "_type_keys", lambda text: calls.append("type") or True)
    core.type_text("x", method="type")
    core.type_text("y", method="paste")
    assert calls == ["type", "paste"]


# --- download progress -------------------------------------------------------

def test_format_progress_lines():
    assert core.format_progress("Model", 212e6, 640e6, 14.2e6, 30) == "Model: 212 / 640 MB · 14.2 MB/s · about 30 s left"
    assert core.format_progress("", 5e6, 0) == "5 MB downloaded"
    assert core.format_progress("M", 1e6, 640e6) == "M: 1 / 640 MB · calculating time left ..."
    assert core.format_progress("M", 640e6, 640e6, 1e6, 0) == "M: 640 / 640 MB · 1.0 MB/s"
    assert core.format_duration(90) == "1 min 30 s"
    assert core.format_duration(3700) == "1 h 1 min"
    assert core.format_speed(512e3) == "512 kB/s"


def test_progress_meter_speed_eta_and_throttle():
    clock = [100.0]
    lines, fractions = [], []
    m = core.ProgressMeter("f", lines.append, fractions.append, clock=lambda: clock[0])
    m.update(0, 1000)                     # first report: no speed yet
    clock[0] += 0.1
    assert m.update(10, 1000) is None     # too soon
    clock[0] += 2.0
    text = m.update(210, 1000)            # 210 bytes in 2.1 s -> 100 B/s, 790 left -> ~8 s
    assert "about 8 s left" in text
    assert fractions[-1] == pytest.approx(0.21)
    clock[0] += 0.05
    assert m.update(1000, 1000) is not None   # finished reports even when it is soon
    assert fractions[-1] == 1.0
    assert lines[0] == "f: 0 / 1000 MB · calculating time left ...".replace("0 / 1000 MB", "0 / 0 MB")


def test_run_watching_folder_reports_growth(tmp_path):
    seen = []
    meter = core.ProgressMeter("x", fraction_cb=seen.append)

    def download():
        (tmp_path / "a.part").write_bytes(b"x" * 50)
        time.sleep(0.4)                   # longer than the meter's report interval
        (tmp_path / "a.part").write_bytes(b"x" * 100)
        time.sleep(0.1)
        return "done"

    assert core.run_watching_folder(download, tmp_path, 100, meter, interval=0.02) == "done"
    assert seen[0] == 0.0 and seen[-1] == 1.0
    assert any(0 < f < 1 for f in seen)


def test_run_watching_folder_unknown_total(tmp_path):
    fractions = []
    meter = core.ProgressMeter("x", fraction_cb=fractions.append)
    core.run_watching_folder(lambda: None, tmp_path, 0, meter)
    assert fractions == [None, None]


# --- failed recordings -------------------------------------------------------

def test_keep_failed_audio_keeps_newest_three(tmp_path, monkeypatch):
    import numpy as np
    monkeypatch.setattr(core, "FAILED_DIR", tmp_path)
    counter = iter(range(100))
    monkeypatch.setattr(core.time, "strftime", lambda fmt: f"{next(counter):04d}.wav")
    for _ in range(5):
        core.keep_failed_audio(np.zeros((160, 1), dtype=np.int16))
    assert sorted(p.name for p in tmp_path.glob("*.wav")) == ["0002.wav", "0003.wav", "0004.wav"]


def test_letters_the_keyboard_lacks_are_pasted_instead_of_typed(monkeypatch):
    """Typing goes key by key: ł on a German keyboard would vanish."""
    did = []
    monkeypatch.setattr(core, "IS_LINUX", True)
    monkeypatch.setattr(core, "keyboard_layout", lambda: "de")
    monkeypatch.setattr(core, "_paste", lambda text, app: did.append(("paste", text)) or True)
    monkeypatch.setattr(core, "_type_keys", lambda text: did.append(("type", text)) or True)
    assert core.type_text("Grüße aus Köln", method="type")
    assert core.type_text("Mówię dość dobrze po polsku.", method="type")
    assert did == [("type", "Grüße aus Köln"), ("paste", "Mówię dość dobrze po polsku.")]
    assert not core.keys_lack("Mówię dość", "pl") and core.keys_lack("Señor", "de")
    assert core.keys_lack("é", "") and not core.keys_lack("plain text", "")


def test_terminals_are_known_by_their_program_name():
    for name in ("gnome-terminal-server", "kitty", "konsole", "WindowsTerminal.exe", "WindowsTerminal",
                 "pwsh", "xterm", "st", "ptyxis", "org.wezfurlong.wezterm"):
        assert core.is_terminal(name), name
    for name in ("", None, "brave-browser", "code", "thunderbird", "notepad"):
        assert not core.is_terminal(name), name


def test_a_key_the_platform_lacks_is_not_offered():
    # macOS has no Pause, Scroll Lock or Insert: the import must not fail there.
    assert core._keys("no_such_key_anywhere") == set()
    assert all(core.KEY_MAP.values())
    assert core.APP_NAME == "Brepper Dictate"


def test_the_mac_keyboard_layout_is_pinned_only_on_a_mac_main_thread(monkeypatch):
    assert core.pin_mac_keyboard_layout() is (False if not core.IS_MACOS else True)
    monkeypatch.setattr(core, "IS_MACOS", True)
    out = []
    t = threading.Thread(target=lambda: out.append(core.pin_mac_keyboard_layout()))
    t.start()
    t.join()
    assert out == [False]          # never from another thread: that is what macOS forbids


def test_a_mac_that_refuses_key_presses_gets_the_text_on_the_clipboard_and_is_told(monkeypatch):
    monkeypatch.setattr(core, "IS_MACOS", True)
    monkeypatch.setattr(core, "IS_LINUX", False)
    monkeypatch.setattr(core, "IS_WINDOWS", False)
    monkeypatch.setattr(core, "mac_may_send_keys", lambda ask=False: False)
    board, told = [], []
    monkeypatch.setattr(core, "mac_set_clipboard", board.append)
    monkeypatch.setattr(core, "notify", lambda msg, **kw: told.append(msg))
    monkeypatch.setattr(core, "paste_mac", lambda text: pytest.fail("no key press without the permission"))
    assert core.type_text("Hallo Welt", method="paste") is False
    assert board == ["Hallo Welt".encode()]
    assert "Accessibility" in told[0] and "Cmd+V" in told[0]


def test_a_mac_pastes_with_cmd_v_and_puts_the_old_clipboard_back(monkeypatch):
    monkeypatch.setattr(core, "IS_MACOS", True)
    monkeypatch.setattr(core, "IS_LINUX", False)
    monkeypatch.setattr(core, "IS_WINDOWS", False)
    monkeypatch.setattr(core, "mac_may_send_keys", lambda ask=False: True)
    monkeypatch.setattr(core, "PASTE_SETTLE_S", 0)
    board, keys = [], []

    class Run:
        stdout = b"old text"
    monkeypatch.setattr(core.subprocess, "run", lambda *a, **kw: Run())
    monkeypatch.setattr(core, "mac_set_clipboard", board.append)

    class Controller:
        def pressed(self, key):
            import contextlib
            keys.append(("hold", key))
            return contextlib.nullcontext()

        def press(self, k):
            keys.append(("press", k))

        def release(self, k):
            keys.append(("release", k))
    monkeypatch.setattr(core.keyboard, "Controller", Controller)
    assert core.type_text("Grüße", method="paste") is True
    assert board == ["Grüße".encode(), b"old text"]
    assert keys == [("hold", core.keyboard.Key.cmd), ("press", "v"), ("release", "v")]


def test_the_hotkey_is_ctrl_unless_chosen():
    assert core.DEFAULT_CONFIG["key"] == "ctrl" and "ctrl" in core.KEY_MAP


def test_with_trailing_space_adds_one_space_only_where_none_is():
    assert core.with_trailing_space("Hallo Welt.") == "Hallo Welt. "
    assert core.with_trailing_space("Hallo Welt. ") == "Hallo Welt. "
    assert core.with_trailing_space("Zeile\n") == "Zeile\n"
    assert core.with_trailing_space("") == ""


# --- typing on Wayland (issue #24) -----------------------------------------

class _Tools:
    """subprocess.run as the typing code sees it: which tools are installed
    and with what each one exits."""

    def __init__(self, codes):
        self.codes, self.calls = codes, []

    def __call__(self, cmd, **kw):
        if cmd[0] not in self.codes:
            raise FileNotFoundError(cmd[0])
        self.calls.append((cmd[0], kw))
        import subprocess
        return subprocess.CompletedProcess(cmd, self.codes[cmd[0]])

    def used(self):
        return [tool for tool, _ in self.calls]


def _wayland(monkeypatch, codes, layout=("de", "nodeadkeys")):
    monkeypatch.setattr(core, "IS_WINDOWS", False)
    monkeypatch.setattr(core, "IS_MACOS", False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.delenv("DOTOOL_XKB_LAYOUT", raising=False)
    monkeypatch.delenv("DOTOOL_XKB_VARIANT", raising=False)
    monkeypatch.setattr(core, "_layout_cache", layout)
    monkeypatch.setattr(core, "_us_keys_told", False)
    notes = []
    monkeypatch.setattr(core, "notify", lambda msg, **kw: notes.append(msg))
    tools = _Tools(codes)
    monkeypatch.setattr(core.subprocess, "run", tools)
    return tools, notes


def test_kde_wayland_types_through_dotool_in_the_keyboard_layout(monkeypatch):
    """KWin refuses wtype; dotool gets the text line by line and the layout."""
    tools, notes = _wayland(monkeypatch, {"wtype": 1, "dotool": 0, "ydotool": 0})
    assert core._type_keys("Grüße äöü ß\nYZ yz")
    assert tools.used() == ["wtype", "dotool"]
    kw = tools.calls[1][1]
    assert kw["input"] == "type Grüße äöü ß\nkey enter\ntype YZ yz\n"
    assert kw["env"]["DOTOOL_XKB_LAYOUT"] == "de" and kw["env"]["DOTOOL_XKB_VARIANT"] == "nodeadkeys"
    assert notes == []


def test_a_layout_the_user_gave_dotool_is_kept(monkeypatch):
    tools, _ = _wayland(monkeypatch, {"wtype": 1, "dotool": 0}, layout=("ch", ""))
    monkeypatch.setenv("DOTOOL_XKB_LAYOUT", "fr")
    assert core._type_keys("salut")
    env = tools.calls[1][1]["env"]
    assert env["DOTOOL_XKB_LAYOUT"] == "fr" and "DOTOOL_XKB_VARIANT" not in env


def test_dotool_without_access_to_uinput_leaves_it_to_ydotool(monkeypatch):
    tools, _ = _wayland(monkeypatch, {"wtype": 1, "dotool": 1, "ydotool": 0}, layout=("us", ""))
    assert core._type_keys("hello")
    assert tools.used() == ["wtype", "dotool", "ydotool"]


def test_ydotool_on_a_german_keyboard_says_once_that_letters_may_be_wrong(monkeypatch):
    """ydotool sends US keys and exits 0: the text is wrong and nothing failed."""
    tools, notes = _wayland(monkeypatch, {"wtype": 1, "ydotool": 0})
    assert core._type_keys("Grüße")
    assert core._type_keys("noch einmal")
    assert tools.used() == ["wtype", "ydotool", "wtype", "ydotool"]
    assert len(notes) == 1 and "dotool" in notes[0] and "de" in notes[0]


def test_ydotool_on_a_us_keyboard_says_nothing(monkeypatch):
    _, notes = _wayland(monkeypatch, {"wtype": 1, "ydotool": 0}, layout=("us", ""))
    assert core._type_keys("hello")
    assert notes == []


def test_no_typing_tool_at_all_is_reported(monkeypatch):
    _, notes = _wayland(monkeypatch, {})
    assert not core._type_keys("hello")
    assert len(notes) == 1 and "dotool" in notes[0]


def test_dotool_commands_keep_empty_lines_as_enter():
    assert core.dotool_commands("a\r\n\nb") == "type a\nkey enter\nkey enter\ntype b\n"
    assert core.dotool_commands(" leading space") == "type  leading space\n"


@pytest.mark.parametrize("out, expected", [
    ("rules:      evdev\nmodel:      pc105\nlayout:     de,us\nvariant:    nodeadkeys,\n", ("de", "nodeadkeys")),
    ("rules:      evdev\nlayout:     ch\n", ("ch", "")),
    ("[('xkb', 'de+nodeadkeys'), ('xkb', 'us')]\n", ("de", "nodeadkeys")),
    ("[('xkb', 'ch')]\n", ("ch", "")),
    ("[Layout]\nDisplayNames=,\nLayoutList=de,us\nUse=true\nVariantList=,dvorak\n", ("de", "")),
    ("[Layout]\nLayoutList=ch\nVariantList=fr\n", ("ch", "fr")),
    ("   System Locale: LANG=de_DE.UTF-8\n       VC Keymap: de-nodeadkeys\n      X11 Layout: de\n"
     "       X11 Model: pc105\n     X11 Variant: nodeadkeys\n", ("de", "nodeadkeys")),
    ("", ("", "")),
])
def test_layout_and_variant_from_each_source(out, expected):
    assert core.layout_and_variant_of(out) == expected


def test_kde_without_setxkbmap_still_knows_the_layout(monkeypatch, tmp_path):
    """Fedora's KDE often has no setxkbmap; KDE keeps the layout in kxkbrc."""
    def missing(cmd, **kw):
        raise FileNotFoundError(cmd[0])
    monkeypatch.setattr(core.subprocess, "run", missing)
    kxkbrc = tmp_path / "kxkbrc"
    kxkbrc.write_text("[Layout]\nLayoutList=de,us\nUse=true\nVariantList=,\n")
    monkeypatch.setattr(core, "KDE_LAYOUT_FILE", kxkbrc)
    monkeypatch.setattr(core, "_layout_cache", None)
    assert core.keyboard_layout_and_variant() == ("de", "")
    assert core.keyboard_layout() == "de"
