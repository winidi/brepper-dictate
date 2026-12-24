"""What the person decides about Recall, and their notes: the part of
AssistService (assist_service.py) that windows, the spoken conversation and
the browser extension call.

    notes      note_place() where the person is now, add_note(), notes(),
               change_note(), delete_note(), show_note(), export_notes()
    pause      pause_for(minutes), go_on(), paused()
    forget     forget("hour" | "today" | "week" | "site" | "page" |
               "period" | "everything")
    overview   what_is_kept(): what is there, what is never read

Where a note belongs is found out without guessing: the extension says which
page is in front and where in it the person is. A browser window the extension
does not vouch for (a private window, a browser without the extension, a page
of a kind that is never read) gives only the browser's name: its title would
already tell what was open.

No Qt. Every function may take a moment (a disk, a browser): not on the
window's thread. An exception's text is a sentence for the person.
"""
import base64
import datetime as dt
import json
import threading
import time
from pathlib import Path

import cloud_models
import core
import i18n
import recall_store
from i18n import tr
from recall_address import as_int, host_of, is_http, page_key

PLACE_S = 4                 # the browser is asked no longer than this: the note is kept without its page then
PDF_S = 30
HOUR_MS = 3600 * 1000


class NoteError(ValueError):
    """A note that was not kept, with a sentence."""


def _today_ms(days=0) -> int:
    return int(dt.datetime.combine(dt.date.today() - dt.timedelta(days=days), dt.time()).timestamp() * 1000)


def _front(front):
    """The window: given as a handle, as pc_windows.Window, or None for the one in front now."""
    import pc_windows
    try:
        if front is None or front == 0:
            return pc_windows.front()
        return pc_windows.window(int(front)) if isinstance(front, (int, str)) else front
    except Exception as e:  # noqa: BLE001 — then nobody knows the window
        core.log.info("recall: the window of a note is unknown (%s)", type(e).__name__)
        return None


def _is_browser(w) -> bool:
    import pc_guard
    return bool(w) and (w.exe or "").lower() in pc_guard.BROWSERS


def _kept_out(w, url="") -> bool:
    """A password manager, or what the person keeps "Do it" out of."""
    import pc_guard
    out = getattr(pc_guard, "kept_out", None)
    return bool(out and out(app=getattr(w, "exe", ""), program=getattr(w, "program", ""), url=url))


def when(ms, lang="") -> str:
    """"gestern Abend, 19:42": when a note was made, as the cards say it."""
    import recall_agent
    at = dt.datetime.fromtimestamp(ms / 1000)
    return f"{recall_agent.day_of(ms, lang or i18n.language())}, {at:%H:%M}"


class Controls:
    """Mixed into AssistService. Uses its store, bridge, _cfg, _changed and _extension_settings."""

    _until = 0.0                # ms: paused until then, 0: not for a time

    # ------------------------------------------------------------------ pause
    def paused(self) -> bool:
        """Is nothing read just now: switched off by the person, or for a time that is not over?"""
        return bool(self._cfg["recall_paused"]) or self.paused_until() > 0

    def paused_until(self) -> int:
        """ms when reading goes on by itself, 0 when it is not paused for a time."""
        return int(self._until) if self._until > time.time() * 1000 else 0

    def pause_for(self, minutes=60) -> int:
        """Nothing is read for so long, also after Brepper was started anew. Returns until when (ms)."""
        self._set_pause(time.time() * 1000 + max(1, min(float(minutes), 60 * 24 * 7)) * 60000)
        return self.paused_until()

    def go_on(self):
        """Ends a pause for a time. (The switch recall_paused is a setting: the window changes it.)"""
        self._set_pause(0)

    def _set_pause(self, until):
        self._until = until
        store = self.store
        if store is not None:
            try:
                store.remember("paused_until", int(until))
            except Exception as e:  # noqa: BLE001 — it holds until Brepper ends
                core.log.warning("recall: the pause could not be written down (%s)", type(e).__name__)
        core.log.info("recall: %s", f"paused for {max(0, until / 1000 - time.time()) / 60:.0f} min" if until else "goes on")
        self._told_extension()
        with self._cond:
            self._cond.notify_all()         # the service's thread wakes when the pause is over
        self._changed()

    def _pause_from_before(self, store):
        """The memory was opened: a pause from before Brepper was started anew still holds."""
        try:
            until = float(store.remembered("paused_until") or 0)
        except (ValueError, recall_store.StoreError):
            until = 0
        # a clock that was set wrong never pauses for more than the longest pause there is
        self._until = until if 0 < until - time.time() * 1000 < 7 * 24 * HOUR_MS else self._until

    def _until_pause_ends(self) -> float:
        """Seconds the service's thread may sleep at most."""
        until = self.paused_until()
        return max(0.05, until / 1000 - time.time() + 0.05) if until else 24 * 3600

    def _pause_is_over(self):
        """Called by the service's thread whenever it wakes."""
        if self._until and not self.paused_until():
            self._until = 0
            self._changed()                 # (the settings go out by themselves: they differ from the last ones)

    def _note_signs(self):
        """{address: how many notes} for the extension, False: no signs."""
        store = self.store
        if store is None or self._cfg["recall_note_signs"] is False:
            return False
        try:
            return store.note_counts()
        except Exception as e:  # noqa: BLE001 — it is just being closed
            core.log.debug("recall: no signs now (%s)", type(e).__name__)
            return False

    def _told_extension(self):
        """The extension hears the settings when they are others than the last ones it was told."""
        settings = self._extension_settings()
        if settings != self._pushed:
            self._pushed = settings
            self.bridge.push_settings()

    # ------------------------------------------------------------------ forget
    def forget(self, what, host="", page=None, at="", since=None, until=None, notes=False) -> dict:
        """Deletes for good: "hour" (the last one), "today", "week" (the last seven days), "site" (host), "page" (page and at of a
        hit), "period" (since, until: ms), "everything". notes: the person's own notes of the same time or site too; with
        "everything" they always go. Returns {"texts", "notes"}: how many there were."""
        store = self._open()
        span = {"hour": (int(time.time() * 1000) - HOUR_MS, None), "today": (_today_ms(), None), "week": (_today_ms(7), None),
                "period": (since, until)}.get(what)
        if what == "everything":
            n = store.count_notes()
            return {"texts": store.forget(everything=True), "notes": n}
        if span is not None and span != (None, None):
            args = {"since": span[0], "until": span[1], "host": host}
        elif what == "site" and host.strip():
            args = {"host": host}
        elif what == "page" and page is not None:
            return {"texts": store.forget(page=page, at=at), "notes": 0}
        else:
            raise ValueError("forget what?")
        n = store.count_notes(**args) if notes else 0
        return {"texts": store.forget(**args, notes=bool(notes)), "notes": n}

    def visits_of(self, url) -> list:
        """Every visit of one page, whatever its address carried besides (rows of recall_store.places)."""
        store, want, before, out = self._open(), page_key(url), None, []
        while want:
            got = store.history(host=host_of(url), limit=300, before=before, show_all=True)
            out += [v for v in got["visits"] if page_key(v["url"]) == want]
            before = got["next_before"]
            if not got["more"]:
                break
        return out

    def forget_page(self, url) -> dict:
        """Deletes one page, every time it was read. Its notes stay."""
        store = self._open()
        return {"texts": sum(store.forget(page=v["page"], at=v["url"]) for v in self.visits_of(url)), "notes": 0}

    # ------------------------------------------------------------------ what is there
    def what_is_kept(self) -> dict:
        """For a page of controls: pages, texts, typed (texts the person typed), notes, sites, bytes, since (ms, the oldest visit),
        days (kept so long, -1 for good), path; paused, paused_until (ms); never and read: the kinds of pages that are never
        read and those that are, each [{"key", "label"}]; own_sites: the person's own list; private_windows: always False (no
        extension of ours runs in them); cloud: whether a cloud model answers; disk: "encrypted", "open" or "" (not known): whether Windows encrypts the drive the
        memory lies on."""
        store, c = self._open(), self._cfg
        chosen = c["recall_categories"] if isinstance(c["recall_categories"], dict) else {}
        kinds = _kinds()
        reads = {k: bool(chosen.get(k, chosen.get("*", read))) for k, (_label, read) in kinds.items()}
        numbers = store.counts()
        return {**{k: numbers.get(k, 0) for k in ("pages", "blocks", "bytes")}, "texts": numbers.get("blocks", 0), **store.kept(),
                "notes": store.count_notes(), "days": c["recall_days"], "path": str(store.path), "paused": self.paused(),
                "paused_until": self.paused_until(), "typed_too": bool(c["recall_typed"]),
                "never": [{"key": k, "label": kinds[k][0]} for k, read in reads.items() if not read],
                "read": [{"key": k, "label": kinds[k][0]} for k, read in reads.items() if read],
                "own_sites": list(c["recall_blocklist"]) if isinstance(c["recall_blocklist"], list) else [],
                "private_windows": False, "disk": disk_state(store.path), "cloud": cloud_models.where(c) == "cloud"}

    # ------------------------------------------------------------------ notes
    def _open(self):
        store = self.store
        if store is None:
            raise recall_store.StoreError(tr("Recall is off."))
        return store

    def note_place(self, front=None) -> dict:
        """Where the person is now, for add_note(place=…): best asked when they begin to speak, for they may go on before they are
        done. front: the window that was in front (a handle or pc_windows.Window); None: the one in front now. On a page: url,
        title, quote, lines, heading, marked, second, pdf_page, app. Elsewhere: app and window."""
        w = _front(front)
        browser = _is_browser(w)
        app = (getattr(w, "program", "") or getattr(w, "exe", "")) if w else ""
        if (browser or w is None) and self.bridge.connected():
            try:
                p = self.bridge.call("place", timeout=PLACE_S)
            except RuntimeError as e:
                core.log.info("recall: the browser does not say where the person is (%s)", getattr(e, "kind", ""))
                p = {}
            if self._is_it(p, w):
                return {**_place(p), "app": app}
        if w is None or browser or getattr(w, "own", False) or _kept_out(w):
            return {"app": app if browser else ""}
        return {"app": app, "window": w.title or ""}

    @staticmethod
    def _is_it(p, w) -> bool:
        """Is what the extension says about the window the note was spoken in? Its own window is in front, or that window has the
        title of its page (Brepper's answer lies in front of it meanwhile)."""
        if not p or p.get("closed") or not is_http(p.get("url")):
            return False
        if w is None:
            return p.get("front") is True
        import browser_session
        there = " ".join(browser_session.page_title(w.title or "").split()).lower()
        here = " ".join(str(p.get("title") or "").split()).lower()
        # a tab without a title shows its address, a count in front of a title changes ("(3) …")
        return bool(there) and (there.startswith(here[:60]) if here else there.split("/")[0] in str(p.get("url")).lower())

    def add_note(self, text, front=None, source="voice", place=None, at=None) -> dict:
        """Keeps a thought with the page (or the program) it came up in, and returns it as notes() lists it. place: what
        note_place() gave; without it the place is asked for now, by the window `front`. source: voice, typed, live, browser.
        at: ms, when it was said. NoteError, or StoreError while Recall is off, with a sentence."""
        store = self._open()
        place = dict(place) if isinstance(place, dict) else self.note_place(front)
        known = ("url", "title", "quote", "lines", "marked", "heading", "second", "pdf_page", "app", "window")
        try:
            return store.add_note(text, at=at, source=source, **{k: place[k] for k in known if place.get(k) is not None})
        except ValueError:
            raise NoteError(tr("There is nothing in this note.")) from None

    def notes(self, q="", **limits) -> list:
        """recall_store.notes(): q, url, host, since, until, limit."""
        return self._open().notes(q, **limits)

    def change_note(self, note, text) -> dict:
        try:
            return self._open().change_note(note, text)
        except ValueError:
            raise NoteError(tr("There is nothing in this note.")) from None

    def delete_note(self, note) -> int:
        return self._open().delete_note(note)

    def export_notes(self, form="markdown") -> str:
        return self._open().export_notes(form)

    def show_note(self, note):
        """Opens the page of a note (its id, or the note) where the person was; recall_show.Shown."""
        import recall_show
        if not isinstance(note, dict):
            note = self._open().note(note)
        return recall_show.show(recall_show.of_note(note or {}), self.bridge)

    # ------------------------------------------------------------------ what the extension asks for (notes.js)
    def on_want(self, msg) -> dict:
        """The answer to one question of the extension; called in a thread of its own."""
        want = msg.get("want")
        if self.store is None or not self._recall():
            return {"error": "off"}
        if want == "notes":
            rows = self.store.notes(url=str(msg.get("url") or "")[:8192], limit=30) if is_http(msg.get("url")) else []
            return {"notes": [{"id": n["id"], "text": n["text"][:2000], "when": when(n["at"])} for n in rows]}
        if want == "show":
            note = self.store.note(as_int(msg.get("note")) or 0)
            if note:
                self.show_note(note)
            return {"ok": True}
        if want == "add":
            p = msg.get("place") if isinstance(msg.get("place"), dict) else {}
            try:
                self.add_note(str(msg.get("text") or ""), source="browser", place={"app": ""} if p.get("closed") else _place(p))
            except NoteError as e:
                return {"error": str(e)}
            return {"ok": True}
        if want == "pdf":
            return self._keep_pdf(msg)
        return {"error": "unknown"}

    def _keep_pdf(self, msg) -> dict:
        """A PDF was in front long enough to be read: its words are kept like those of a page. {"again"}: ask me later."""
        import recall_pdf
        import viewer
        url, sid = str(msg.get("url") or "").split("#")[0], msg.get("sid")
        if not is_http(url) or not isinstance(sid, str) or not sid or self.paused():
            return {"again": True}
        try:
            got = self.bridge.call("pdf", timeout=PDF_S)
        except RuntimeError as e:
            core.log.info("recall: a PDF was not given (%s)", getattr(e, "kind", ""))
            return {"ok": False} if getattr(e, "kind", "") == "refused" else {"again": True}
        if str(got.get("url") or "").split("#")[0] != url:
            return {"again": True}                  # another page came in front meanwhile
        try:
            text = viewer.pdf_text(base64.b64decode(got.get("pdf") or ""), recall_pdf.MOST_TEXT)
        except Exception as e:  # noqa: BLE001 — a damaged or locked file
            core.log.info("recall: a PDF could not be read (%s)", type(e).__name__)
            return {"ok": False}
        if not text:                                # pictures of pages: no words in it
            return {"ok": False}
        batch = recall_pdf.batch(text, url, sid, str(msg.get("title") or ""), as_int(msg.get("startedAt")), int(time.time() * 1000))
        if not self.take(batch):
            return {"again": True}
        core.log.info("recall: a PDF was kept (%s passages)", len(batch["blocks"]))
        return {"ok": True}


def _place(p) -> dict:
    """What the extension's op `place` gives, under the names of a note. Everything in it is a page's word: only text and numbers
    pass."""
    def text(k, most):
        return p[k][:most] if isinstance(p.get(k), str) else ""
    out = {"url": text("url", 8192), "title": text("title", 1000), "quote": text("quote", 2000), "heading": text("heading", 300),
           "lines": [x[:600] for x in p.get("lines") or [] if isinstance(x, str)][:12] if isinstance(p.get("lines"), list) else [],
           "marked": p.get("marked") is True, "second": as_int(p.get("second")), "pdf_page": as_int(p.get("pdfPage"))}
    return out if is_http(out["url"]) else {}


def _kinds() -> dict:
    """The kinds of pages the extension knows (blocklist.json): {key: (label, read unless said otherwise)}."""
    import assist_service
    try:
        data = json.loads((Path(assist_service.extension_source()) / "blocklist.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, c in (data.get("categories") or {}).items():
        label = c.get("label") or {}
        out[key] = (label.get(i18n.language()) or label.get("en") or key, bool(c.get("read")))
    return out


def disk_state(path) -> str:
    """Does Windows encrypt the drive this file lies on (BitLocker, "device encryption")? "encrypted", "open", "" when it does not
    say. Asked the way the Explorer finds out about its padlock, so without the rights of an administrator."""
    import sys
    if sys.platform != "win32":
        return ""
    import ctypes
    import pc_windows as w
    try:
        store_of = ctypes.WinDLL("shell32").SHGetPropertyStoreFromParsingName
        store_of.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        store_of.restype = ctypes.c_long
        with w.Com() as com:
            key, value, out = w.PROPERTYKEY(), w.PROPVARIANT(), ctypes.c_void_p()
            if ctypes.WinDLL("propsys").PSGetPropertyKeyFromName(ctypes.c_wchar_p("System.Volume.BitLockerProtection"), ctypes.byref(key)) < 0 \
                    or store_of(Path(path).absolute().anchor, None, 0, ctypes.byref(w.GUID.of(w.IID_PROPERTY_STORE)), ctypes.byref(out)) < 0:
                return ""
            com.call(com.keep(out.value), 5, (ctypes.c_void_p, ctypes.addressof(key)), (ctypes.c_void_p, ctypes.addressof(value)))
            # a number: 1 on, 2 off, 3 being encrypted, 4 being decrypted, 5 suspended, 6 on and locked, 7 not known, 8 without a key
            state = (value.val or 0) & 0xFFFFFFFF if value.vt == 3 else 0
        return {1: "encrypted", 6: "encrypted", 2: "open", 4: "open", 5: "open", 8: "open"}.get(state, "")
    except (OSError, AttributeError, ValueError) as e:
        core.log.debug("recall: whether the drive is encrypted is not known (%s)", type(e).__name__)
        return ""
