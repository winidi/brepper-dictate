"""What a sorted sentence of a live session does on this computer: the words
go into the field, a note is kept, a command is carried out, a task or a
question goes to the answer window. live_session.LiveSession tells it, one
sentence after the other, in a thread of its own; no Qt here.

What it may do is what the hotkey and the circle may do, by the same ways:
Assist.instant() with pc_guard behind it, the answer windows, core.type_text.
Three things are stricter, because nobody pressed a key: nothing is written
into a password field, nothing into a window the person did not begin to speak
in, and closing something is asked first when the name was not said.
"""
import re
import threading
import time
from dataclasses import replace

import core
import live_name
import live_notes
import live_words
import misheard
import pc_windows
from i18n import tr
from live_session import Deed, Host, Where

ASK_S = 25.0                    # a question of ours is open so long
ECHO_S = 12.0                   # what was said aloud may come back through the microphone for so long
SHOWS_S = 0.8                   # ... and to list its buttons
FOCUS_S = 0.4                   # so long the program in front may take to say where the keyboard is
EDIT, COMBO, DOCUMENT = 50004, 50003, 50030        # UI Automation's kinds of controls
NEVER = {50000, 50002, 50005, 50006, 50007, 50008, 50009, 50010, 50011, 50013, 50014, 50018, 50019, 50021, 50022, 50023, 50024, 50031, 50032}


def field_in_focus(pid=0, deadline=FOCUS_S) -> tuple:
    """(a text field has the keyboard: True, False, None for nobody knows; it
    is one for a password). pid: the program it has to belong to."""
    if not core.IS_WINDOWS:
        return None, False
    import win_uia as u
    found, end = [], time.monotonic() + deadline

    def look():
        com = None
        try:
            com = u._Com(end)
            el = com.obj(com.auto, u.AUTO_GetFocusedElement)
            if not el or (pid and com.int(el, u.EL_ProcessId) != pid):
                return
            kind = com.int(el, u.EL_ControlType)
            if com.int(el, u.EL_IsPassword):
                found.append((True, True))
                return
            read_only = com._control_read_only(el)
            if kind == COMBO and com.pattern(el, u.UIA_TextPatternId, u.IID_TextPattern) is None:
                found.append((False, False))        # a list to pick from: it says it can be written, and means the choice
                return
            if read_only is None or (read_only and kind == DOCUMENT):
                # Word, a mail in the browser: the place of the cursor says whether it can be written over.
                tp = com.pattern(el, u.UIA_TextPatternId, u.IID_TextPattern)
                ranges = com.obj(tp, u.TEXT_GetSelection) if tp else None
                if ranges and com.int(ranges, u.RANGES_Length):
                    r = com.obj(ranges, u.RANGES_GetElement, (u.ctypes.c_int, 0))
                    here = com._range_read_only(r) if r else None
                    read_only = here if here is not None else read_only
            if read_only is None:
                found.append((True if kind == EDIT else False if kind in NEVER else None, False))
            else:
                found.append((not read_only and kind not in NEVER, False))
        except u._Late:
            pass
        except Exception:  # noqa: BLE001
            core.log.debug("live: the field with the keyboard", exc_info=True)
        finally:
            if com is not None:
                com.close()
    t = threading.Thread(target=look, name="live-field", daemon=True)
    t.start()
    t.join(deadline + 0.1)
    return found[0] if found else (None, False)


class Desk(Host):
    """assist: assist_ui.Assist. recording(): does the hotkey dictation record?
    answers(): the open answer windows. ask(backend, text, where): a question
    or a task to the answer window. reply(window, text): the person's yes or
    no to a question in one. stop(window): "Stop" there. speaker: speech_out."""

    def __init__(self, cfg, assist, recording=None, answers=None, ask=None, reply=None, stop=None, speaker=None):
        self.cfg, self.assist = cfg, assist
        self.recording = recording or (lambda: False)
        self.answers = answers or (lambda: ())
        self.ask, self.reply, self.stop_window = ask, reply, stop
        self.speaker = speaker
        self._go = None, 0.0            # what a yes does, and until when

    # ------------------------------------------------------------------ the place
    def busy(self) -> bool:
        return bool(self.recording())

    def locked(self) -> bool:
        return pc_windows.locked()

    def front(self):
        return pc_windows.front()

    def where(self, front=None) -> Where:
        w = front if front is not None else pc_windows.front()
        if w is None:
            return Where(field=False if core.IS_WINDOWS else None)
        terminal = core.is_terminal(w.exe)
        field, secret = (True, False) if terminal else field_in_focus(w.pid)
        if field is None and core.IS_WINDOWS:
            time.sleep(0.15)                # the first question wakes a browser's accessibility, the second is answered
            field, secret = field_in_focus(w.pid)
        return Where(field=field, app=w.exe, title=w.title, window=w, secret=secret)

    # ------------------------------------------------------------------ questions and stop
    def _window_asking(self):
        for w in reversed(list(self.answers())):
            if not getattr(w, "gone", False) and callable(getattr(w, "open_question", None)) and w.open_question() is not None:
                return w
        return None

    def question(self) -> bool:
        go, until = self._go
        return (go is not None and time.monotonic() < until) or self._window_asking() is not None

    def refuses(self, text) -> bool:
        w = self._window_asking()
        if w is None:
            return False
        import answer
        return answer.yes_or_no(text) is False

    def answer(self, yes, text) -> Deed:
        (go, until), self._go = self._go, (None, 0.0)
        if go is not None and time.monotonic() < until:
            return self._result(go()) if yes else Deed(True, tr("Nothing was done."))
        w = self._window_asking()
        if w is None or self.reply is None:
            return Deed(False, tr("There is no open question."))
        self.reply(w, text)
        return Deed(True, tr("You said yes.") if yes else tr("You said no."))

    def _ask_first(self, question, go) -> Deed:
        self._go = go, time.monotonic() + ASK_S
        return Deed(True, question, asks=True)

    def _tasks(self) -> list:
        return [w for w in list(self.answers()) if not getattr(w, "gone", False) and getattr(w, "streaming", False)
                and (getattr(w, "live", False) or getattr(w, "backend", "") == "pc")]

    def working(self) -> bool:
        return bool(self._tasks())

    def interrupt(self):
        self._go = None, 0.0
        self.hush()
        for w in self._tasks():
            if self.stop_window is not None:
                self.stop_window(w)

    def hush(self):
        for v in self._voices():
            v.stop()

    def _voices(self) -> list:
        """The live session's voice, and the one that reads the answers of "Do it" and Recall aloud."""
        return [v for v in (self.speaker, getattr(self.assist, "_speaker", None)) if v is not None]

    def speaking(self) -> bool:
        return any(v.speaking for v in self._voices())

    def outside(self, heard) -> bool:
        if heard.kind not in ("do", "ask", "past") or heard.kind == "ask" and self._bot(heard):
            return False
        import cloud_ui
        return bool(cloud_ui.sign_for(self.cfg)[0])

    def _bot(self, heard) -> bool:
        """Does the bot answer this question? One that only seemed to be for Brepper stays in the person's own network."""
        import bot
        import local_model
        return bot.configured(self.cfg) and (not heard.guessed or local_model.is_own(self.cfg["bot_url"]))

    def echo(self, words) -> bool:
        """Is that what Brepper said itself a moment ago, back through the microphone? A sentence that calls it is only that
        when Brepper spoke its own name: "Brepper, open the calculator" after "I open the calculator" is the person."""
        named = live_name.holds(words)
        said = set(re.findall(r"\w+", live_words.fold(words)))
        for v in self._voices():
            text, at = getattr(v, "lately", ("", 0.0))
            if text and said and (not named or live_name.holds(text)) and time.monotonic() - at < ECHO_S and len(said & set(re.findall(r"\w+", live_words.fold(text)))) >= 0.7 * len(said):
                return True
        return False

    def shows(self, words, front):
        """Does a button, a link or a field of the window in front bear the name of what is to be clicked? None when the
        window does not tell. Only asked for a sentence that sounds like a click; what stands there is not kept."""
        hwnd = getattr(front, "hwnd", None)
        if not hwnd or not core.IS_WINDOWS:
            return None
        import pc_agent
        import win_controls
        wanted = [w for w in pc_agent.keywords(words) if not re.match(r"(?:klick|drueck|waehl|click|press|select|knopf|button|taste|link|feld|field)", live_words.fold(w))]
        if not wanted:
            return None
        try:
            found = win_controls.controls(hwnd, deadline=SHOWS_S, painted=False)
        except Exception as e:  # noqa: BLE001 — a window that does not answer
            core.log.info("live: the window did not say what it shows (%s)", type(e).__name__)
            return None
        if any(pc_agent._hits(wanted, c.name) == len(wanted) for c in found if c.name):
            return True
        return None if found.partial or len(found) < 3 else False

    # ------------------------------------------------------------------ the deeds
    def do(self, heard, where) -> Deed:
        if heard.kind in ("command", "do", "ask", "past"):         # as with the key: "the grafs" are the graphs; what is dictated stays as it was heard
            heard = replace(heard, words=misheard.put_right(self.cfg, heard.words, getattr(where.window, "hwnd", None) or 0))
        return {"write": self._write, "note": self._note, "command": self._command, "do": self._task, "ask": self._question,
                "past": self._past}[heard.kind](heard, where)

    def _write(self, heard, where) -> Deed:
        w = where.window
        if where.secret:
            return Deed(False, tr("That is a password field. Nothing is written there."))
        if where.field is False:
            return Deed(False, tr("No text field is open. Click into one and say \"Write that\"."))
        if w is not None and not pc_windows.is_front(w):
            return Deed(False, tr("Another window is in front now. Go back and say \"Write that\"."))
        terminal = core.is_terminal(where.app)
        if terminal and "\n" in heard.words:
            return Deed(False, tr("In a terminal a new line would be Enter."))
        if w is not None and not terminal and field_in_focus(w.pid)[1]:
            return Deed(False, tr("That is a password field. Nothing is written there."))
        text = core.with_trailing_space(heard.words) if self.cfg.get("trailing_space", True) else heard.words
        if not core.type_text(text, where.app, self.cfg.get("output_method", "paste")):
            return Deed(False, tr("The text did not arrive."))
        undo = None
        if w is not None and not terminal:
            def undo():
                return pc_windows.is_front(w) and pc_windows.press("ctrl+z", w) is not False
        return Deed(True, "", undo=undo)

    def _note(self, heard, where) -> Deed:
        if not live_words.has_word(heard.words):
            return Deed(False, tr("What should I note? Say \"Note:\" and then the note."))
        w = where.window
        service = getattr(self.assist, "service", None)
        page = where.url or self._page(w)
        note = live_notes.keep(heard.words, page, where.title, None, service, front=w, app=getattr(w, "program", "") or where.app)
        reminds = live_words.wants_reminding(heard.words)
        text = tr("Noted. I do not remind you.") if reminds else tr("Noted.")
        return Deed(True, text, undo=lambda: live_notes.delete(note, service))

    @staticmethod
    def _page(w) -> str:
        """The address of the page in front, as its browser shows it."""
        import a11y_url
        if w is None or not core.IS_WINDOWS or not a11y_url.is_browser(w.exe):
            return ""
        try:
            import win_uia
            url = win_uia.lookup(w.hwnd, w.pid, True)["url"]
        except Exception:  # noqa: BLE001 — then the note has the window's title
            core.log.exception("live: the page of a note")
            return ""
        return "https://" + url if re.match(r"[\w-]+(?:\.[\w-]+)+(?::\d+)?(?:[/?#]|$)", url) else url if "://" in url else ""

    def _command(self, heard, where) -> Deed:
        self._needs("pc_enabled")
        if heard.careful:
            return self._ask_first(tr("Shall I? \"{words}\"", words=heard.words.rstrip(" .!?")), lambda: self._run(heard, where))
        return self._run(heard, where)

    def _run(self, heard, where):
        """An instant command; one that turns out to be none goes to the model."""
        result = self.assist.instant(live_words.wording(heard.words), getattr(where.window, "hwnd", None))
        return self._task(heard, where) if result is None else self._result(result)

    def _result(self, r) -> Deed:
        """A pc_commands.Result as a Deed."""
        if isinstance(r, Deed):
            return r
        if getattr(r, "ask", "") and r.go:
            return self._ask_first(r.ask, r.go)
        if getattr(r, "choices", ()):
            self.assist.done(r)                 # the buttons to pick from, at the pointer
            return Deed(True, r.text)
        undo = getattr(r, "undo", None) if r.ok else None
        self.assist._undo = undo, time.monotonic()          # "undo that" said later, or on the circle, means this one
        return Deed(r.ok, r.text, undo=(lambda: bool(getattr(undo(), "ok", True))) if undo else None)

    def _task(self, heard, where) -> Deed:
        self._needs("pc_enabled")
        return self._to_window("pc", heard.words, where)

    def _past(self, heard, where) -> Deed:
        self._needs("recall_enabled")
        return self._to_window("recall", heard.words, where)

    def _question(self, heard, where) -> Deed:
        if self._bot(heard):
            return self._to_window("bot", heard.words, where)
        self._needs("pc_enabled", tr("No bot is set up to answer questions. Settings > Bot."))
        return self._to_window("pc", heard.words, where)

    def _to_window(self, backend, text, where) -> Deed:
        if self.ask is None:
            return Deed(False, tr("That did not work."))
        self.ask(backend, text, where)
        return Deed(True, "", running=True)

    def _needs(self, switch, sentence=""):
        if not self.cfg.get(switch):
            import pie
            entry = pie.RECALL_ID if switch == "recall_enabled" else pie.PC_ID
            raise RuntimeError(sentence or tr("{part} is switched off. Switch it on under Settings > Recall & Do it.",
                                              part=pie.assist_entry(self.cfg, entry)["name"]))
