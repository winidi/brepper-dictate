"""Where a spoken note goes.

    note = keep(text, page, window, at, service)     # {"id", "home", …}
    delete(note, service)

With Recall on it goes to Recall, with the page and the place on it
(recall_controls.Controls.add_note). With Recall off it has a small file of
its own in the data folder, one JSON object a line: live_notes.jsonl. Only
notes are in there, never what else was said in a session.
"""
import json
import os
import re
import threading
import time

import core
from i18n import tr

FILE = core.DATA_DIR / "live_notes.jsonl"
MOST = 20000                    # characters of a note
_lock = threading.Lock()
# A private window's title tells what was open in it.
_PRIVATE = re.compile(r"inprivate|incognito|inkognito|private browsing|privater modus|privates fenster|\(private\)|\(privat\)", re.I)


def _clean(text, most=500) -> str:
    return " ".join(str(text or "").split())[:most]


class Store:
    """The file. Notes are few: it is read and written whole."""

    def __init__(self, path=None):
        self.path = path or FILE

    def notes(self) -> list:
        """All of them, the newest first."""
        with _lock:
            return self._read()[::-1]

    def add(self, text, page="", window="", at=None, app="") -> dict:
        text = str(text or "").strip()[:MOST]
        if not re.search(r"\w", text):
            raise ValueError("a note without a word")
        private = bool(_PRIVATE.search(window or ""))
        with _lock:
            every = self._read()
            note = {"id": max((n["id"] for n in every), default=0) + 1, "text": text, "at": int(at or time.time() * 1000),
                    "url": "" if private else _clean(page, 8000), "window": "" if private else _clean(window), "app": _clean(app, 200)}
            self._write(every + [note])
        core.log.info("live: a note was kept (%s)", "on a page" if note["url"] else "without a page")
        return note

    def delete(self, note) -> bool:
        with _lock:
            every = self._read()
            left = [n for n in every if n["id"] != int(note)]
            if len(left) == len(every):
                return False
            self._write(left)
            return True

    def _read(self) -> list:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        out = []
        for line in lines:
            try:
                n = json.loads(line)
                if isinstance(n, dict) and isinstance(n.get("id"), int) and n.get("text"):
                    out.append(n)
            except ValueError:
                core.log.warning("live: a line of the notes cannot be read")
        return out

    def _write(self, notes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_name(self.path.name + ".new")
        new.write_text("".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes), encoding="utf-8")
        os.replace(new, self.path)


def _recall(service):
    """Recall, when it is on and can keep notes."""
    return service if getattr(service, "store", None) is not None and callable(getattr(service, "add_note", None)) else None


def keep(text, page="", window="", at=None, service=None, front=None, app="") -> dict:
    """Keeps a note and says where ("home": recall | file). at: ms, when it
    was said. Raises RuntimeError with a sentence."""
    at = int(at or time.time() * 1000)
    recall = _recall(service)
    if recall is not None:
        try:
            note = recall.add_note(text, front=front, source="live", at=at)
            return {**(note if isinstance(note, dict) else {"id": note}), "home": "recall"}
        except Exception as e:  # noqa: BLE001 — a note is not lost because Recall is busy
            core.log.warning("live: Recall did not take a note (%s)", type(e).__name__)
    try:
        return {**Store().add(text, page, window, at, app), "home": "file"}
    except ValueError:
        raise RuntimeError(tr("There is nothing in this note.")) from None
    except OSError as e:
        raise RuntimeError(tr("The note could not be kept ({err}).", err=type(e).__name__)) from e


def delete(note, service=None) -> bool:
    if note.get("home") == "recall":
        recall = _recall(service)
        return bool(recall and recall.delete_note(note["id"]))
    return Store().delete(note["id"])
