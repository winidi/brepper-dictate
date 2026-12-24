"""What runs behind Recall and "Do it": the memory (recall_store), the
receiver and the line to the browser extension (recall_server), started,
stopped and set up as the settings say.

The window calls apply(cfg) after every change of the settings and stop() at
the end. The work is done in one thread of this service, so a slow disk or a
port that hangs never holds up the window; apply() only waits a moment for it.
What cannot start now (port in use, memory locked by another program) is tried
again every half minute, and status() says why in a sentence.

The extension's files come with Brepper. A browser loads an unpacked extension
from a folder and needs that folder to stay, so extension_dir() keeps a copy
beside Brepper's data and renews it when a newer Brepper brings a newer one.
In it lies pair.json, by which Brepper and the extension know each other
(recall_server.pair_secret): made once, of this user alone.

No Qt. on_change is called from other threads.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import core
import recall_controls
import recall_server
import recall_store
from i18n import tr

PAIR = "pair.json"
RETRY_S = 30                    # after something could not start
DAY_S = 24 * 3600               # recall_days is looked after this often

# The kinds of settings that matter here; another change does nothing.
KEYS = ("recall_enabled", "recall_paused", "recall_typed", "recall_secret_pages", "recall_categories", "recall_blocklist",
        "recall_days", "recall_note_signs", "pc_enabled", "assist_port")


# --- the extension's folder ----------------------------------------------------------

def extension_source() -> Path:
    """The extension as it came with this Brepper."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "browser-extension"


def extension_build(folder=None) -> dict:
    """{"version", "build"} of the extension in a folder (its build.json), {} when there is none."""
    try:
        got = json.loads((Path(folder or extension_source()) / "build.json").read_text(encoding="utf-8"))
        return {k: str(got.get(k) or "") for k in ("version", "build")} if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


# The service's thread and the window may both ask for the folder on a fresh
# installation: one copies, the other waits and finds it done.
_copying = threading.Lock()
_copy_failed = {}               # the folder -> when it could not be renewed (monotonic)


def extension_home() -> Path:
    """Where that folder is: beside Brepper's data on Windows, ~/Brepper on
    Linux and macOS. There Brepper's data lies in a hidden folder, which a
    browser installed as a snap cannot open; and the "Do it" of Brepper 0.9
    placed its extension in ~/Brepper too, so the browser finds the new one
    where it knows it."""
    return core.DATA_DIR / "browser-extension" if core.IS_WINDOWS else Path.home() / "Brepper" / "browser-extension"


def pair_code(port) -> str:
    """What the person pastes into an extension that was not loaded from
    Brepper's folder (browser-extension/pair.js): the port and the secret of
    pair.json. Whoever has it can speak as the extension or as Brepper, so it
    is only ever copied, never shown. OSError when there is no pair.json."""
    return f"brepper:{port}:{recall_server.pair_secret(extension_home() / PAIR).hex()}"


def extension_dir() -> Path:
    """The folder the browser loads the extension from: a copy
    (extension_home), made or renewed when needed. Each file is replaced in one
    step and build.json last, so a browser never finds half a file and a copy
    that was interrupted is done again. Files that are not Brepper's stay, and
    pair.json does: a new one would be another key than the extension has read.
    From any thread. OSError when a file cannot be replaced; the settings page
    asks every second or two, so for a while after that the folder is given as
    it is, without waiting for that file again."""
    source, target = extension_source(), extension_home()
    want = extension_build(source)
    if not want:
        return target                   # nothing to copy from (run from a checkout without it)
    try:
        recall_server.pair_secret(target / PAIR)
    except OSError as e:                # the service says it in status() (_start_server)
        core.log.debug("recall: no pair.json (%s)", type(e).__name__)
    files = sorted((p.relative_to(source) for p in source.rglob("*")        # never a key that lies in the source
                    if p.is_file() and "__pycache__" not in p.parts and p.name != PAIR),
                   key=lambda p: (p.name == "build.json", p.name == "manifest.json", str(p)))

    def current():
        try:
            return extension_build(target) == want and all(
                (target / rel).stat().st_size == (source / rel).stat().st_size for rel in files)
        except OSError:
            return False

    def failed_just_now():
        return time.monotonic() - _copy_failed.get(target, -RETRY_S) < RETRY_S
    if not current() and not failed_just_now():
        with _copying:
            if not current() and not failed_just_now():     # else another thread was at it while this one waited
                try:
                    _copy(source, target, files)
                except OSError:
                    _copy_failed[target] = time.monotonic()
                    raise
                core.log.info("recall: extension folder renewed (version %s, build %s)", want["version"], want["build"])
    return target


def _copy(source, target, files):
    target.mkdir(parents=True, exist_ok=True)
    fresh = Path(tempfile.mkdtemp(prefix=f"{target.name}.new-", dir=target.parent))     # beside it: replaced in one step
    try:
        for rel in files:
            (fresh / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / rel, fresh / rel)
        for rel in files:
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            for attempt in range(20):
                try:
                    os.replace(fresh / rel, target / rel)
                    break
                except PermissionError:         # Windows: the browser or a virus scanner reads it just now
                    if attempt == 19:
                        raise
                    time.sleep(0.1)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


# --- the service ---------------------------------------------------------------------

class AssistService(recall_controls.Controls):
    """store: the RecallStore, None while Recall is off (or its file cannot be
    used). bridge: always there; bridge.connected() says whether a browser is.
    on_change: called without arguments, from any thread, when something in
    status() changed that a window shows. ids: extensions that may connect,
    more than Brepper's own only in tests."""

    def __init__(self, cfg=None, on_change=None, ids=(recall_server.EXTENSION_ID,)):
        self.store = None
        self.bridge = recall_server.Bridge(self._extension_settings, lambda: extension_build().get("build", ""), self._changed, self.on_want)
        self.on_change = on_change
        self.ids = tuple(ids)
        self._cfg = self._relevant(cfg or {})
        self._wanted = 0                # how often apply() asked ...
        self._done = 0                  # ... and how much of it is done
        self._cond = threading.Condition()
        self._thread = None
        self._stopping = False
        self._server = None
        self._store_error = self._server_error = ""
        self._pushed = None
        self._cared_for = None          # when recall_days was looked after last (monotonic), with which value
        self._numbers = (0.0, {})

    @staticmethod
    def _relevant(cfg):
        return {k: json.loads(json.dumps(cfg.get(k, core.DEFAULT_CONFIG.get(k)))) for k in KEYS}

    # -- called by the window
    def apply(self, cfg, wait=2.0):
        """Carries out the settings: starts, stops, re-configures. Waits up to
        `wait` seconds until that is done (0: not at all); what takes longer
        goes on by itself. True when done."""
        with self._cond:
            self._cfg = self._relevant(cfg)
            self._stopping = False
            self._wanted += 1
            number = self._wanted
            if self._thread is None:
                if not (self._recall() or self._pc()):
                    self._done = number
                    return True             # both off and nothing running: nothing is started for that
                self._thread = threading.Thread(target=self._run, daemon=True, name="assist-service")
                self._thread.start()
            self._cond.notify_all()
            return self._cond.wait_for(lambda: self._done >= number, wait) if wait else False

    def stop(self):
        """Ends everything, within about three seconds."""
        with self._cond:
            thread, self._stopping = self._thread, True
            self._cond.notify_all()
        if thread is not None and thread is not threading.current_thread():
            thread.join(3)

    def status(self) -> dict:
        """For the settings page: running (the receiver listens), recall and
        pc (as set), paused, paused_until (ms, 0: not for a time), error (a sentence or ""), port, connected,
        browser, version, build (of the extension asked first), browsers (all
        of them), expected ({"version", "build"} of the extension that came
        with Brepper), outdated, stranger (an extension tried to connect in the
        last minute or so that does not know pair.json: loaded from another
        folder, or no extension of Brepper's at all), pages, blocks, bytes, last_batch_at (ms or
        None), set_aside (a damaged memory kept under this path, or "")."""
        server, store = self._server, self.store
        clients = self.bridge.clients()
        expected = extension_build()
        first = clients[0] if clients else {"browser": "", "version": "", "build": ""}
        out = {
            "running": server is not None, "recall": self._recall(), "pc": self._pc(),
            "paused": self.paused(), "paused_until": self.paused_until(), "error": self._store_error or self._server_error,
            "port": server.port if server else self._cfg["assist_port"],
            "connected": bool(clients), "browser": first["browser"], "version": first["version"], "build": first["build"],
            "browsers": clients, "expected": expected,
            "outdated": bool(expected.get("build")) and any(c["build"] != expected["build"] for c in clients),
            "stranger": server is not None and self.bridge.stranger(),
            "pages": 0, "blocks": 0, "bytes": 0, "last_batch_at": None, "set_aside": store.set_aside if store else "",
        }
        if store is not None:
            at, numbers = self._numbers
            if time.monotonic() - at > 1.0:
                try:
                    numbers = store.counts()
                    self._numbers = (time.monotonic(), numbers)
                except Exception as e:              # it is just being closed, or the file is locked
                    core.log.debug("recall: no numbers now (%s)", type(e).__name__)
            out.update(numbers)
        return out

    # -- called by the server
    def take(self, batch) -> bool:
        """A batch of the extension. False: not now, keep it."""
        store = self.store
        if store is None or not self._recall() or self.paused():
            return False
        own = {f"127.0.0.1:{self._port()}", f"localhost:{self._port()}"}
        store.ingest(batch, own)
        return True

    # -- inside
    def _recall(self):
        return bool(self._cfg["recall_enabled"])

    def _pc(self):
        return bool(self._cfg["pc_enabled"])

    def _port(self):
        return self._server.port if self._server else self._cfg["assist_port"]

    def _extension_settings(self) -> dict:
        c = self._cfg
        return {"recall": self._recall(), "paused": self.paused(), "notes": self._note_signs(),
                "typed": bool(c["recall_typed"]), "secretPages": bool(c["recall_secret_pages"]),
                "categories": c["recall_categories"] if isinstance(c["recall_categories"], dict) else {},
                "blocklist": c["recall_blocklist"] if isinstance(c["recall_blocklist"], list) else []}

    def _changed(self):
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                core.log.exception("recall: on_change failed")

    def _run(self):
        while True:
            with self._cond:
                number, stopping = self._wanted, self._stopping
            try:
                if stopping:
                    self._end()
                else:
                    self._carry_out()
            except Exception:
                core.log.exception("recall: the service met an unexpected error")
            with self._cond:
                self._done = max(self._done, number)
                self._cond.notify_all()
                idle = not (self._recall() or self._pc())
                if (stopping or idle) and self._wanted == number and (stopping or not self._stopping):
                    self._thread = None
                    return
                if self._wanted == number and not self._stopping:
                    self._cond.wait(min(RETRY_S if self._store_error or self._server_error else self._until_care(), self._until_pause_ends()))
            self._pause_is_over()
            if not self._stopping:
                self._care()

    def _carry_out(self):
        before = self._server is not None, self.store is not None, self._store_error, self._server_error
        cfg = self._cfg
        if self._recall() and self.store is None:
            self._open_store()
        if self._recall() or self._pc():
            # as text: a port written into the settings file by hand may be one
            if self._server is not None and str(self._server.port) != str(cfg["assist_port"]) and cfg["assist_port"]:
                self._stop_server()
            if self._server is None:
                self._start_server()
        settings = self._extension_settings()
        if settings != self._pushed:
            self._pushed = settings
            if self._recall() or self._pc():
                self.bridge.push_settings()
            else:
                self.bridge.push_settings(wait=0.5)     # Recall went off: the extension hears it before the line ends
        if not self._recall() and self.store is not None:
            store, self.store = self.store, None
            store.close()
        if not self._recall():
            self._store_error = ""
        if not (self._recall() or self._pc()):
            self._stop_server()
            self._server_error = ""
        if before != (self._server is not None, self.store is not None, self._store_error, self._server_error):
            self._numbers = (0.0, {})
            self._changed()

    def _open_store(self):
        path = core.DATA_DIR / "recall" / "recall.sqlite"
        try:
            store = recall_store.RecallStore(path)
        except (recall_store.StoreError, OSError) as e:
            self._store_error = str(e) if isinstance(e, recall_store.StoreError) else tr(
                "Recall's memory cannot be opened: {error}", error=e.strerror or type(e).__name__)
            core.log.warning("recall: the memory cannot be opened (%s)", type(e).__name__)
            return
        self._store_error = ""
        self._pause_from_before(store)
        store.on_notes = self._told_extension
        self.store = store
        self._cared_for = None

    def _start_server(self):
        try:
            extension_dir()
        except OSError as e:            # an old copy still works
            core.log.warning("recall: the extension folder could not be renewed (%s)", e)
        pair = extension_home() / PAIR

        def secret():
            return recall_server.pair_secret(pair)
        try:
            secret()
        except OSError as e:            # without it nobody could be believed: tried again in half a minute
            self._server_error = tr("The key for the browser extension cannot be written: {error}",
                                    error=e.strerror or type(e).__name__)
            core.log.warning("recall: no pair.json (%s)", type(e).__name__)
            return
        server = recall_server.RecallServer(self, self._cfg["assist_port"], self.ids, secret)
        if server.start():
            self._server, self._server_error = server, ""
        else:
            self._server_error = server.error

    def _stop_server(self):
        server, self._server = self._server, None
        if server is not None:
            server.stop()

    def _end(self):
        self._stop_server()
        store, self.store = self.store, None
        if store is not None:
            store.close()
        self._store_error = self._server_error = ""
        self._pushed = None
        self._changed()

    # -- recall_days
    def _until_care(self):
        if self._cared_for is None or self._cared_for[1] != self._cfg["recall_days"]:
            return 0 if self.store is not None else DAY_S
        return max(1.0, self._cared_for[0] + DAY_S - time.monotonic())

    def _care(self):
        """Once a day, and when the setting changed: what is older than recall_days goes."""
        store = self.store
        if store is None or self._until_care() > 1:
            return
        self._cared_for = (time.monotonic(), self._cfg["recall_days"])
        try:
            n = store.keep_days(self._cfg["recall_days"])
            if n:
                core.log.info("recall: %s texts older than %s days deleted", n, self._cfg["recall_days"])
                self._changed()
        except Exception as e:
            core.log.warning("recall: old texts could not be deleted (%s)", type(e).__name__)
