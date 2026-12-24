"""The small model behind the rules of a live session (live_words.py): was this
said to the computer at all, and what is it for?

    judge = Judge(cfg)
    heard = judge.settle(heard, moment, before)      # sure=True, or as it was

Asked only when the rules leave a sentence open. It gets that sentence, the
one or two before it and what is in front (program, does a field have the
keyboard), never the text on the screen. What people say to each other in a
room is nobody else's business: only a model on this computer or in the
person's own network is asked, also when a cloud model does the tasks.
"""
import json
import threading
import time
from dataclasses import replace

import core
import live_words as words

TIMEOUT = (2.0, 4.0)        # connecting, answering: later than that and the moment is gone
AGAIN_S = (3.0, 15.0, 60.0)     # a model that did not answer is left alone for so long: the first, the second, every later time
KINDS = ("text", "note", "task", "question", "past", "people")
_AS = {"text": "write", "note": "note", "task": "do", "question": "ask", "past": "past", "people": "other"}
FORM = {"type": "object", "additionalProperties": False, "required": ["for", "sure"],
        "properties": {"for": {"type": "string", "enum": list(KINDS)}, "sure": {"type": "string", "enum": ["yes", "no"]}}}

SYSTEM = """A microphone is open in a room with a computer. It hears the person at the computer, and also other people, phone calls, radio and television. For each sentence decide what it is for:
text: it is part of what the person is writing in the open text field (mail, letter, report, chat message) and reads like a sentence of it
task: it tells the computer to do something on its screen: click, fill in, search, sort, set, open, answer a mail
question: it asks a general assistant for knowledge, a word, an idea, the weather
past: it asks where or when the person read or saw something on the web
note: it asks to keep a thought for later
people: it is said to another person, on the phone, to oneself, or comes from radio or television

Things in the house, in the family, on the body and on the road are for people. Small talk, exclamations, answers to somebody and appointments with somebody are for people, also while a text field is open. News, sports, advertising and announcements come from radio or television, also while a document is open.
sure: "yes" when a listener in the room would have no doubt."""

CALLED = {"type": "object", "additionalProperties": False, "required": ["listener"],
          "properties": {"listener": {"type": "string", "enum": ["Brepper", "a person", "unclear"]}}}
ABOUT = """Brepper is a program on the computer. A microphone hears everything that is said in the room. You get what was just said, as speech recognition wrote it (words are misheard now and then: "schreibt" for "schreib", "merkt ihr" for "merk dir").
Is Brepper spoken to at this moment, or is somebody else being told or asked about it?
listener: who the words are said to. "Brepper" when they would make sense with nobody else in the room: an order, a question it is asked, or a complaint about what is on the screen that it should put right; also a question that needs no name and has it at its end ("Wann macht der Laden zu Brepper?"). "a person" when Brepper is what the sentence is about: it does, did, can, is or costs something, somebody should try, install or ask it, or the speaker repeats what one says to it. "unclear" when it can be either."""


class Judge:
    """Holds the model. One call at a time (the words thread)."""

    def __init__(self, cfg, model=None):
        self.cfg = cfg
        self._model = model
        self._until = 0.0               # no asking before this moment
        self._failed = 0                # how often in a row it did not answer
        self._lock = threading.Lock()
        self.last_s = 0.0

    def ready(self):
        """The model, or None: none is set up, none answers, or it is not in the person's own network."""
        with self._lock:
            if time.monotonic() < self._until:
                return None
            if self._model is not None:
                return self._model
            import local_model
            try:
                cfg = {**self.cfg, "assist_allow_remote": False}
                if cfg.get("assist_where") == "cloud":
                    cfg["assist_where"] = "here"        # the tasks may go to the cloud, what a room says does not
                m = local_model.for_config(cfg)
            except Exception as e:  # noqa: BLE001 — then the rules decide alone
                core.log.info("live: no model for open sentences (%s)", type(e).__name__)
                self._until = time.monotonic() + AGAIN_S[-1]
                return None
            if not local_model.is_own(m.url):
                self._until = time.monotonic() + AGAIN_S[-1]
                return None
            self._model = m
            return m

    def forget(self):
        """Other settings: look for the model anew."""
        with self._lock:
            self._model, self._until, self._failed = None, 0.0, 0

    @staticmethod
    def question(heard, moment, before=()) -> list:
        front = [f"Program in front: {moment.app or 'unknown'}.",
                 {True: "A text field is open and the person can write in it.", False: "No text field is open."}.get(
                     moment.field, "Whether a text field is open is not known.")]
        if moment.question:
            front.append("The computer has just asked whether it may take the next step. \"No\" with what to do instead is a task.")
        for text, kind in list(before)[-2:]:
            front.append(f"Before: {json.dumps(text, ensure_ascii=False)} ({kind})")
        return [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": "\n".join(front) + f"\nSentence: {json.dumps(heard.words or heard.text, ensure_ascii=False)}"}]

    def settle(self, heard, moment, before=()):
        """heard with the model's word on it; unchanged (not sure) when it does not answer or does not know."""
        said = self.ask(self.question(heard, moment, before), FORM)
        return heard if said is None else self.weigh(heard, moment, said)

    def ask(self, messages, form):
        """The model's answer in this form (dict), {} when it was of no use, None when no model answers."""
        model = self.ready()
        if model is None:
            return None
        began = time.monotonic()
        try:
            said = model.json(messages, form, max_tokens=40, timeout=TIMEOUT, tries=1)
        except ValueError:                  # it answered, but not in this form
            said = {}
        except Exception as e:  # noqa: BLE001 — a sentence left open does no harm
            core.log.info("live: the model did not sort a sentence (%s)", type(e).__name__)
            self._until = time.monotonic() + AGAIN_S[min(self._failed, len(AGAIN_S) - 1)]
            self._failed += 1
            return None
        self._failed = 0
        self.last_s = time.monotonic() - began
        return said or {}

    def called(self, words) -> str:
        """Words with Brepper's name in them: said "to" it, "about" it, or "" when nobody knows (live_name.py asks the rules first)."""
        said = self.ask([{"role": "system", "content": ABOUT}, {"role": "user", "content": "Said: " + json.dumps(words, ensure_ascii=False)}], CALLED)
        return {"Brepper": "to", "a person": "about"}.get((said or {}).get("listener"), "")

    def there(self) -> bool:
        """Was there a model when it was asked last? At once, without asking."""
        return self._model is not None and self._failed == 0

    @staticmethod
    def weigh(heard, moment, said):
        """What the model's word is worth: a task or a question nobody is sure of is left to the person."""
        kind, sure = _AS.get(said.get("for"), ""), said.get("sure") == "yes"
        if not kind:
            return heard
        if kind == "write" and moment.field is False:
            sure = False                    # nowhere to put it
        if kind == "do" and len((heard.words or heard.text).split()) <= 3:
            sure = False                    # so few words the rules do not know are more often misheard than a task ("ja, bitt")
        words_ = heard.words or heard.text
        return replace(heard, kind=kind, words=words_, sure=sure, why="model")
