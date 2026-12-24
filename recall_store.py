"""Recall's memory: what the browser extension read along, in one SQLite file
on this computer, and the search in it.

The schema is that of the read-along test receiver (brepper-recall,
recall-test/server.py); a file written by it opens as it is and keeps
everything, columns are only added. One writer behind a lock, every reader has
a connection of its own (WAL), so a search never waits for a page that is just
coming in.

Searching happens in three steps. The words of the question are widened to the
forms a page may use (recall_words). SQLite's full-text index gives the texts
that hold any of them. Then each text is weighed: how much of the question it
holds, what stands right beside it and in the title and the site's name, how
close together, whether it is a passage or a menu line that stands on every
page of the site. The index alone would put the menu line first, because it is
short.

What is forgotten is really gone: rows, index and the file's free pages.

No Qt, no model, nothing logged but counts. Every call may take a moment: call
it off the GUI thread.
"""
import contextlib
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

import core
import recall_notes
import recall_words as rw
from i18n import tr
from recall_address import as_int, clean, host_condition, host_of, is_http, now_ms, place, settled, site_words
from recall_rank import Ranking

MAX_TEXT = 20000            # the extension caps a record at 20,000 characters
MAX_RECS = 5000             # records taken from one batch
LINK_KINDS = {"stamp", "word", "title", "card", "id"}
# text the person typed: on the page as their own (a post), standing in an editable box, a form field's value
TYPED_KINDS = {"copy", "draft", "field"}
# the kind of page a block was recorded on (`category`): any short key of this shape; the known ones have a
# name for people. `typed` is no page kind: as a kind to hide it means the blocks the person typed.
CATEGORY = re.compile(r"[a-z][a-z0-9 \-]{0,39}")
CATEGORY_LABELS = {
    "mail": "Email", "messengers": "Messengers", "banking": "Online banking", "payment": "Payment services",
    "sign-in": "Sign-in pages and accounts", "sign-up and checkout": "Sign-up and checkout",
    "password managers": "Password managers", "health portals": "Health portals", "translators": "Translators",
}
TYPED_KIND, TYPED_LABEL = "typed", "What you typed"
EXT_VALUE = re.compile(r"[A-Za-z0-9._-]{1,20}")
MAX_HIDE = 50
# the block fields that have a column of their own; everything else goes to `extra` (JSON)
BLOCK_FIELDS = {"id", "text", "hash", "at", "link", "linkKind", "seen", "seenAt", "loadedAt", "order", "frame",
                "typed", "fieldLabel", "category"}
SESSION_FIELDS = {"sid", "url", "title", "startedAt"}
NUMBER = re.compile(r"\d+(?:[.,:'’]\d+)*")
# a tab title that another address of the same page session already has may be left over from the address before
# (a single-page app sets its new title a moment after its new address): it goes to the new address only once
# that address has been current this long (ms); then it is the same title on purpose
TITLE_SETTLE_MS = 3000
CURRENT_MAX = 5000          # page sessions whose current address is kept in memory (the oldest change goes)

LOCK_WAIT = 20.0            # seconds a batch waits for a longer job on the file (forgetting) before it is sent back
MORE = 5                    # further matches shown with a hit
WHERE = 12                  # destinations listed per hit (all are counted in where_total)
CTX_LINES, CTX_CHARS, CTX_LINE = 30, 3000, 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
  id          INTEGER PRIMARY KEY,
  sid         TEXT NOT NULL UNIQUE,      -- the extension's session id: one tab + one page load
  url         TEXT NOT NULL,             -- the address the page was loaded under
  title       TEXT NOT NULL DEFAULT '',
  host        TEXT NOT NULL DEFAULT '',
  started_at  INTEGER,                   -- ms, as the extension reports it
  first_at    INTEGER NOT NULL,          -- ms, when the first batch came here
  last_at     INTEGER NOT NULL,          -- ms, when the latest batch came here
  extra       TEXT NOT NULL DEFAULT '{}' -- other session fields (JSON)
);
CREATE TABLE IF NOT EXISTS blocks (
  id          INTEGER PRIMARY KEY,
  page_id     INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  block_id    TEXT NOT NULL,             -- the extension's record id (stable per element)
  text        TEXT NOT NULL,
  hash        TEXT NOT NULL DEFAULT '',
  at          TEXT,                      -- page address the block was first rendered under; NULL: the page's own (pages.url)
  link        TEXT,                      -- own link of the post/comment, or NULL
  link_kind   TEXT,                      -- stamp | word | title | card | id | NULL
  seen        INTEGER NOT NULL DEFAULT 0,-- 1 once it was in the visible area
  seen_at     INTEGER,
  loaded_at   INTEGER,
  frame       TEXT,                      -- frame address when the block sits in an iframe
  ord         TEXT NOT NULL DEFAULT '',  -- the extension's document-order key
  extra       TEXT NOT NULL DEFAULT '{}',-- other block fields (JSON)
  sends       INTEGER NOT NULL DEFAULT 1,-- how often this block arrived
  first_at    INTEGER NOT NULL,          -- ms, when it came here
  changed_at  INTEGER NOT NULL,          -- ms, when it last changed here
  typed       TEXT,                      -- copy | draft | field: the person typed it; NULL: page text
  field_label TEXT,                      -- the form field's label (typed = field only)
  category    TEXT,                      -- the kind of page it was recorded on (mail, banking …); NULL: an ordinary page
  UNIQUE (page_id, block_id)
);
CREATE INDEX IF NOT EXISTS blocks_same ON blocks(page_id, hash);
CREATE INDEX IF NOT EXISTS pages_host ON pages(host);
CREATE INDEX IF NOT EXISTS pages_last ON pages(last_at);
-- a record id that arrived for a block already stored under another id (same text, own link, address and frame:
-- a recycling list re-rendering the same entry)
CREATE TABLE IF NOT EXISTS block_alias (
  page_id     INTEGER NOT NULL,
  block_id    TEXT NOT NULL,
  target      INTEGER NOT NULL REFERENCES blocks(id) ON DELETE CASCADE,
  PRIMARY KEY (page_id, block_id)
);
CREATE INDEX IF NOT EXISTS alias_target ON block_alias(target);   -- else every forgotten block reads the whole table
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""
# The full-text index of the texts, without the signs nobody sees (rw.INVISIBLE): with a soft hyphen in it
# "Haft-pflicht" would be two words. The text itself stays as the page had it.
INDEXED = "{0}"
for _ch in rw.INVISIBLE:
    INDEXED = f"replace({INDEXED}, char({ord(_ch)}), '')"
INDEX = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
  text, content='blocks', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS blocks_ai AFTER INSERT ON blocks BEGIN
  INSERT INTO blocks_fts(rowid, text) VALUES (new.id, {INDEXED.format('new.text')});
END;
CREATE TRIGGER IF NOT EXISTS blocks_ad AFTER DELETE ON blocks BEGIN
  INSERT INTO blocks_fts(blocks_fts, rowid, text) VALUES ('delete', old.id, {INDEXED.format('old.text')});
END;
CREATE TRIGGER IF NOT EXISTS blocks_au AFTER UPDATE OF text ON blocks WHEN old.text IS NOT new.text BEGIN
  INSERT INTO blocks_fts(blocks_fts, rowid, text) VALUES ('delete', old.id, {INDEXED.format('old.text')});
  INSERT INTO blocks_fts(rowid, text) VALUES (new.id, {INDEXED.format('new.text')});
END;
"""
LOG = """
-- the visit log: one row per address inside a page session (a single-page app changes its address many times
-- within one page load)
CREATE TABLE IF NOT EXISTS visits (
  page_id     INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  at          TEXT NOT NULL,             -- the block's http(s) address, else the page's
  title       TEXT NOT NULL DEFAULT '',  -- the session title sent with the newest block under it
  first_at    INTEGER NOT NULL,          -- ms, earliest block time (seen, else loaded, else received)
  last_at     INTEGER NOT NULL,          -- ms, latest block time
  blocks      INTEGER NOT NULL DEFAULT 0,-- block rows under this address
  seen        INTEGER NOT NULL DEFAULT 0,-- of those, the ones that were in the visible area
  typed       INTEGER NOT NULL DEFAULT 0,-- of those, the ones the person typed
  category    TEXT,                      -- the most frequent category of its blocks, NULL when none has one
  PRIMARY KEY (page_id, at)
);
CREATE INDEX IF NOT EXISTS visits_first ON visits(first_at, page_id, at);
CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT);
-- all words of the texts, read once at start (recall_words.Vocabulary)
CREATE VIRTUAL TABLE IF NOT EXISTS blocks_words USING fts5vocab(blocks_fts, 'row');
-- title and site name of each visit, searchable: rowid = visits.nr
CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts USING fts5(title, site, tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS titles_words USING fts5vocab(titles_fts, 'row');
"""
# columns added after a file may already have been made; existing rows get the declared default
COLUMNS_ADDED = (
    ("blocks", "typed", "TEXT"),
    ("blocks", "field_label", "TEXT"),
    ("visits", "typed", "INTEGER NOT NULL DEFAULT 0"),
    ("blocks", "category", "TEXT"),
    ("visits", "category", "TEXT"),
    ("visits", "nr", "INTEGER"),
    ("visits", "read_ms", "INTEGER NOT NULL DEFAULT 0"),   # how long it was looked at (dwell.js); 0: not measured
)
# made after COLUMNS_ADDED (an older file has no such column before)
LATE_INDEXES = """
CREATE INDEX IF NOT EXISTS blocks_category ON blocks(category) WHERE category IS NOT NULL;
CREATE INDEX IF NOT EXISTS blocks_typed ON blocks(typed) WHERE typed IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS visits_nr ON visits(nr) WHERE nr IS NOT NULL;
"""


class StoreError(RuntimeError):
    """A sentence for the person: why the memory cannot be used."""


class StoreBusy(StoreError):
    """A longer job has the file; the batch may come again."""


ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def visit_at(at, page_url):
    """The address a block belongs to in the visit log: the address it was rendered under when that is http(s),
    else the address its page was loaded under. visit_at_sql() is the same rule in SQL (SQLite's lower() folds
    ASCII only, hence the ASCII-only folding here)."""
    if isinstance(at, str) and (at[:7].translate(ASCII_LOWER) == "http://" or at[:8].translate(ASCII_LOWER) == "https://"):
        return at
    return page_url


def visit_at_sql(page_url):
    return ("(CASE WHEN lower(substr(b.at, 1, 7)) = 'http://' OR lower(substr(b.at, 1, 8)) = 'https://'"
            f" THEN b.at ELSE {page_url} END)")


# a block's time: when it was seen, else when it was loaded, else when it arrived here
BLOCK_TIME = "COALESCE(b.seen_at, b.loaded_at, b.first_at)"


def has_word(text):
    """A line that holds a letter or a currency sign; one with neither (a time, a count) is a counter."""
    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] == "L" or cat == "Sc":
            return True
    return False


def struck(text, extra) -> str:
    """The text with ~~ around the parts that are crossed out on the page (mitlesen.js tells them; `extra` of the
    block, or None): an old price, a point that is done."""
    if not extra or '"struck"' not in extra:
        return text
    try:
        parts = json.loads(extra).get("struck")
    except ValueError:
        return text
    for part in sorted({x for x in parts if isinstance(x, str) and x} if isinstance(parts, list) else (), key=len, reverse=True):
        text = re.sub(rf"(?<!~~){re.escape(part)}(?!~~)", lambda m: f"~~{m[0]}~~", text, count=1) if part in text else text
    return text


def as_str(v, limit):
    return clean(v[:limit]) if isinstance(v, str) else None


def is_kind(v):
    """A kind the person can hide: a category key or `typed`."""
    return isinstance(v, str) and CATEGORY.fullmatch(v) is not None


def as_category(v):
    """A block's category: a key of the right shape (`typed` is reserved for typed text), else None."""
    return v if is_kind(v) and v != TYPED_KIND else None


def top_categories(rows):
    """(key, category, blocks) rows -> {key: its most frequent category}; on a tie the first in sort order."""
    best = {}
    for k, cat, n in rows:
        cur = best.get(k)
        if cur is None or n > cur[1] or (n == cur[1] and cat < cur[0]):
            best[k] = (cat, n)
    return {k: v[0] for k, v in best.items()}


class Hide:
    """What retrieval leaves out (the `hide` preference): blocks of these categories, with `typed` the blocks the
    person typed, and visits of these categories. Empty: everything is shown."""

    def __init__(self, kinds=()):
        kinds = {k for k in kinds if is_kind(k)}
        self.typed = TYPED_KIND in kinds
        self.cats = tuple(sorted(kinds - {TYPED_KIND}))

    def __bool__(self):
        return self.typed or bool(self.cats)

    def blocks(self, b="b"):
        """SQL condition (and its arguments) that keeps the shown rows of `blocks` under the alias `b`."""
        cond, args = [], []
        if self.cats:
            cond.append(f"({b}.category IS NULL OR {b}.category NOT IN ({','.join('?' * len(self.cats))}))")
            args += self.cats
        if self.typed:
            cond.append(f"{b}.typed IS NULL")
        return " AND ".join(cond) or "1", args

    def visits(self, v="v"):
        if not self.cats:
            return "1", []
        return f"({v}.category IS NULL OR {v}.category NOT IN ({','.join('?' * len(self.cats))}))", list(self.cats)


def _corrupt(e):
    """Is this SQLite's word for a damaged file (not one that is locked, full or missing)?"""
    code = getattr(e, "sqlite_errorcode", None)
    if code is not None:
        return (code & 0xFF) in (11, 26)            # SQLITE_CORRUPT, SQLITE_NOTADB
    return "malformed" in str(e) or "not a database" in str(e)


class RecallStore(recall_notes.Notes):
    """path: the SQLite file (its folder is made). Raises StoreError, a sentence, when the file cannot be used
    now; a damaged one is set aside (.set_aside: where) and what can be read of it is taken over."""

    def __init__(self, path):
        self.path = str(path)
        self.set_aside = ""
        self.lock = threading.RLock()       # the writer
        self.current = {}       # page_id -> (the address it shows now, since when in ms); memory only
        self.addon = None       # the extension build of the latest batch {version, build, at}; memory only
        self.vocabulary = None  # recall_words.Vocabulary once it is read
        self._vocabulary_ready = threading.Event()
        self._pool, self._pool_lock, self._pool_age = [], threading.Lock(), 0
        self._closed = False
        self.w = None
        self._wal_waits = False # deleted texts are still in the write-ahead file (_empty_wal)
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), mode=0o700, exist_ok=True)
        try:
            self._open()
        except sqlite3.DatabaseError as e:
            self._close_connections()
            if not _corrupt(e):
                raise StoreError(self._sentence(e)) from e
            self._start_anew()
        self._read_vocabulary()

    @staticmethod
    def _sentence(e):
        text = str(e)
        if "locked" in text or "busy" in text:
            return tr("Recall's memory is in use by another program.")
        if "full" in text:
            return tr("There is no space left for Recall's memory.")
        return tr("Recall's memory cannot be opened: {error}", error=text)

    def _private(self):
        """What was read is nobody else's business on this computer: the file is the person's alone before the
        first word is in it. SQLite gives the files beside it (-wal, -shm) the same rights. On Windows the
        folder in the person's profile has them already."""
        if core.IS_WINDOWS:
            return
        with contextlib.suppress(OSError):          # a disk that knows no such rights
            os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
            for end in ("", "-wal", "-shm"):
                if os.path.exists(self.path + end):
                    os.chmod(self.path + end, 0o600)

    def _open(self):
        self._private()
        self.w = self._connect(5)
        self.w.executescript(SCHEMA)
        self._index_without_invisible()
        self.w.executescript(INDEX + LOG)
        recall_notes.make(self.w)
        self._add_columns()
        self.w.executescript(LATE_INDEXES)
        self._backfill_visits()
        self._backfill_titles()

    def _connect(self, busy_s=10):
        c = sqlite3.connect(self.path, timeout=busy_s, check_same_thread=False, isolation_level=None)
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA cache_size=-16000")
        except BaseException:
            c.close()
            raise
        c.row_factory = sqlite3.Row
        return c

    @contextlib.contextmanager
    def _read(self):
        """A reader's connection, on one state of the file from the first question to the last."""
        with self._pool_lock:
            if self._closed:
                raise StoreError(tr("Recall is off."))
            con, age = (self._pool.pop() if self._pool else None), self._pool_age
        if con is None:
            con = self._connect()
        good = False
        try:
            con.execute("BEGIN")
            yield con
            good = True
        finally:
            with contextlib.suppress(sqlite3.Error):
                con.execute("ROLLBACK")
            with self._pool_lock:
                keep = good and not self._closed and age == self._pool_age and len(self._pool) < 3
                if keep:
                    self._pool.append(con)
            if not keep:
                con.close()

    @contextlib.contextmanager
    def _write(self, wait=LOCK_WAIT):
        """The writer's connection in a transaction, ended with a commit."""
        if not self.lock.acquire(timeout=wait):
            raise StoreBusy(tr("Recall's memory is busy."))
        try:
            if self._closed:
                raise StoreError(tr("Recall is off."))
            self._writer_again()
            c = self.w
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    c.execute("ROLLBACK")
                raise
        finally:
            self.lock.release()

    def _writer_again(self):
        """A repair (_repair) that another program's hold on the damaged file stopped half way leaves no writer:
        it is taken up again at the next batch, not only when Brepper starts again."""
        if self.w is not None:
            return
        try:
            self._open()
        except sqlite3.DatabaseError as e:
            self._close_connections()
            if not _corrupt(e):
                raise StoreError(self._sentence(e)) from e
            self._start_anew()
        self._read_vocabulary()

    def _close_connections(self):
        with self._pool_lock:
            pool, self._pool = self._pool, []
            self._pool_age += 1
        for c in pool:
            c.close()
        if self.w is not None:
            self.w.close()
            self.w = None

    def close(self):
        """Ends the use of the file. A search still running ends by itself."""
        with self.lock:
            if self._closed:
                return
            self._closed = True
            self._vocabulary_ready.set()
            if self.w is not None:
                with contextlib.suppress(sqlite3.Error):
                    self.w.execute("PRAGMA optimize")
            self._close_connections()

    # ------------------------------------------------------------------ a file from before, a damaged file
    def _index_without_invisible(self):
        """A file whose index was made from the texts as they are: the texts with invisible signs are indexed
        again, its triggers make way for ours."""
        with self._write() as c:
            old = [r[0] for r in c.execute("SELECT name FROM sqlite_schema WHERE type = 'trigger' AND name LIKE 'blocks_a_' "
                                           "AND sql NOT LIKE '%char(173)%'")]
            if not old:
                return
            for name in old:
                c.execute(f"DROP TRIGGER {name}")
            other = f"text <> {INDEXED.format('text')}"
            c.execute(f"INSERT INTO blocks_fts(blocks_fts, rowid, text) SELECT 'delete', id, text FROM blocks WHERE {other}")
            c.execute(f"INSERT INTO blocks_fts(rowid, text) SELECT id, {INDEXED.format('text')} FROM blocks WHERE {other}")
            # indexes nothing here asks for
            c.execute("DROP INDEX IF EXISTS blocks_new")
            c.execute("DROP INDEX IF EXISTS blocks_page")

    def _add_columns(self):
        """A file from before a column was added gets it; its rows keep what they had. When `blocks.category` is
        added, a category an older receiver kept in a block's `extra` moves into the column (once)."""
        with self._write() as c:
            added = set()
            for table, col, decl in COLUMNS_ADDED:
                if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                    added.add((table, col))
            if ("blocks", "category") in added:
                moved = []
                for r in c.execute("""SELECT id, extra FROM blocks WHERE extra LIKE '%"category"%' """).fetchall():
                    try:
                        e = json.loads(r["extra"])
                    except ValueError:
                        continue
                    if isinstance(e, dict) and "category" in e:
                        moved.append((as_category(e.pop("category")), json.dumps(e), r["id"]))
                c.executemany("UPDATE blocks SET category = ?, extra = ? WHERE id = ?", moved)
                if any(m[0] for m in moved):
                    self._all_visit_categories(c)

    @staticmethod
    def _all_visit_categories(c):
        rows = c.execute(f"""SELECT b.page_id, {visit_at_sql('p.url')}, b.category, COUNT(*)
                             FROM blocks b JOIN pages p ON p.id = b.page_id WHERE b.category IS NOT NULL
                             GROUP BY 1, 2, 3""").fetchall()
        top = top_categories(((r[0], r[1]), r[2], r[3]) for r in rows)
        c.execute("UPDATE visits SET category = NULL WHERE category IS NOT NULL")
        c.executemany("UPDATE visits SET category = ? WHERE page_id = ? AND at = ?",
                      [(cat, pid, at) for (pid, at), cat in top.items()])

    def _backfill_visits(self):
        """A file from before the visit log: one visit per (page session, address) of its blocks, without titles."""
        with self._write() as c:
            if (c.execute("SELECT 1 FROM visits LIMIT 1").fetchone() is None
                    and c.execute("SELECT 1 FROM blocks LIMIT 1").fetchone() is not None):
                c.execute(f"""INSERT INTO visits (page_id, at, title, first_at, last_at, blocks, seen, typed)
                              SELECT b.page_id, {visit_at_sql('p.url')}, '', MIN({BLOCK_TIME}), MAX({BLOCK_TIME}),
                                     COUNT(*), SUM(b.seen), SUM(b.typed IS NOT NULL)
                              FROM blocks b JOIN pages p ON p.id = b.page_id GROUP BY 1, 2""")
                self._all_visit_categories(c)

    def _backfill_titles(self):
        """Visits written by something that did not know the title index get their number and their entry."""
        with self._write() as c:
            rows = c.execute("SELECT v.rowid AS r, v.page_id, v.at, v.title, p.title AS session FROM visits v "
                             "JOIN pages p ON p.id = v.page_id WHERE v.nr IS NULL").fetchall()
            if not rows:
                return
            nr = c.execute("SELECT COALESCE(MAX(nr), 0) FROM visits").fetchone()[0]
            for i, r in enumerate(rows, nr + 1):
                c.execute("UPDATE visits SET nr = ? WHERE rowid = ?", (i, r["r"]))
                c.execute("INSERT OR REPLACE INTO titles_fts (rowid, title, site) VALUES (?, ?, ?)",
                          (i, r["title"] or r["session"], site_words(host_of(r["at"]))))

    def _start_anew(self):
        """The file is damaged: it is kept under another name, a new one takes over what can still be read."""
        aside = f"{self.path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
        n = 1
        while os.path.exists(aside):
            n += 1
            aside = f"{self.path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}-{n}"
        try:
            os.replace(self.path, aside)
            for end in ("-wal", "-shm"):
                if os.path.exists(self.path + end):
                    os.replace(self.path + end, aside + end)
        except OSError as e:
            raise StoreError(tr("Recall's memory is damaged and in use by another program.")) from e
        core.log.warning("recall: the database was damaged; kept as %s", os.path.basename(aside))
        self.set_aside = aside
        try:
            self._open()
        except sqlite3.DatabaseError as e:
            self._close_connections()
            raise StoreError(self._sentence(e)) from e
        try:
            n = self._salvage(aside)
            core.log.info("recall: %s texts taken over from the damaged file", n)
        except (sqlite3.Error, OSError) as e:
            core.log.warning("recall: nothing taken over from the damaged file (%s)", type(e).__name__)

    def _salvage(self, old):
        """Takes over what can still be read of the damaged file, table by table; its index is not needed.
        Returns the number of texts."""
        src = sqlite3.connect(Path(old).absolute().as_uri() + "?mode=ro", uri=True, timeout=2, isolation_level=None)
        src.row_factory = sqlite3.Row
        kept = 0
        try:
            for table in ("notes", "pages", "prefs", "visits", "blocks"):
                have = {r["name"] for r in self.w.execute(f"PRAGMA table_info({table})")} - {"nr"}
                with self._write() as c:
                    c.execute("PRAGMA defer_foreign_keys=ON")
                    for r in self._readable(src, table):
                        cols = [k for k in r.keys() if k in have]
                        with contextlib.suppress(sqlite3.IntegrityError):
                            c.execute(f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) "
                                      f"VALUES ({','.join('?' * len(cols))})", [r[k] for k in cols])
                            kept += table == "blocks"
                    if table in ("visits", "blocks"):
                        self._pages_that_are_missing(c, table)
        finally:
            src.close()
        self._backfill_visits()
        self._backfill_titles()
        with self._write() as c:            # the numbers of the visits of which not every text could be read
            for (page_id,) in c.execute("SELECT DISTINCT page_id FROM visits").fetchall():
                self._recount(c, page_id)
        return kept

    @staticmethod
    def _readable(src, table):
        """The rows of a table of a damaged file: over a damaged place it goes in longer and longer strides."""
        at, stride = 0, 1
        while stride < 1 << 40:
            try:
                for r in src.execute(f"SELECT rowid AS rowid_, * FROM {table} WHERE rowid > ? ORDER BY rowid", (at,)):
                    at, stride = r["rowid_"], 1
                    yield r
                return
            except (sqlite3.DatabaseError, UnicodeDecodeError):
                at += stride
                stride *= 2

    @staticmethod
    def _pages_that_are_missing(c, table):
        """Texts or visits whose page session could not be read get one with what they say themselves."""
        title = "title" if table == "visits" else "''"
        for r in c.execute(f"""SELECT page_id, MAX(at) AS at, MAX({title}) AS title, MIN(first_at) AS first_at
                               FROM {table} WHERE page_id NOT IN (SELECT id FROM pages) GROUP BY page_id""").fetchall():
            c.execute("INSERT INTO pages (id, sid, url, title, host, first_at, last_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (r["page_id"], f"salvaged-{r['page_id']}", r["at"] or "", r["title"], host_of(r["at"] or ""),
                       r["first_at"], r["first_at"]))

    def _repair(self, e):
        """A question or a batch met a damaged place: the search index is made anew from the texts; when that
        does not help the file is set aside. True: try again."""
        if not _corrupt(e) or self._closed:
            return False
        with self.lock:
            core.log.warning("recall: the database is damaged, repairing it")
            try:
                with self._write() as c:
                    c.execute("DROP TABLE blocks_fts")
                    c.execute("DROP TABLE titles_fts")
                    c.execute("UPDATE visits SET nr = NULL")
                self.w.executescript(INDEX + LOG)
                with self._write() as c:
                    c.execute(f"INSERT INTO blocks_fts(rowid, text) SELECT id, {INDEXED.format('text')} FROM blocks")
                self._backfill_titles()
                ok = self.w.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
            except sqlite3.DatabaseError:
                ok = False
            if not ok:
                self._close_connections()
                self._start_anew()
            self._read_vocabulary()
        return True

    def _read_vocabulary(self):
        """All words of the index into memory, in the background: a few hundred thousand take under a second."""
        self._vocabulary_ready.clear()
        age = self._pool_age

        def run():
            try:
                with self._read() as con:
                    cur = con.cursor()
                    cur.row_factory = None
                    words = set()
                    for table in ("blocks_words", "titles_words"):
                        words.update(t for (t,) in cur.execute(
                            f"SELECT term FROM {table} WHERE length(term) BETWEEN 3 AND {rw.Vocabulary.MOST}")
                            if rw.Vocabulary.worth(t))
                if age == self._pool_age:
                    fresh = rw.Vocabulary(sorted(words))
                    if self.vocabulary is not None:
                        fresh.later = set(self.vocabulary.later)    # came in meanwhile
                    self.vocabulary = fresh
            except (sqlite3.Error, StoreError) as e:
                core.log.warning("recall: the vocabulary could not be read (%s)", type(e).__name__)
            finally:
                self._vocabulary_ready.set()
        threading.Thread(target=run, daemon=True, name="recall-vocabulary").start()

    # ------------------------------------------------------------------ taking in
    def ingest(self, batch, own_origins=()):
        """Stores one batch of the extension. Returns (blocks stored or updated, blocks ignored). StoreBusy when
        a longer job has the file: the extension sends the batch again."""
        try:
            return self._ingest(batch, own_origins)
        except sqlite3.DatabaseError as e:
            if self._repair(e):
                return self._ingest(batch, own_origins)
            raise

    def _ingest(self, batch, own_origins):
        if isinstance(batch, dict):
            # which build sent it; none or a malformed one: a build from before the field
            ext = batch.get("ext") if isinstance(batch.get("ext"), dict) else {}

            def known(v):
                return v if isinstance(v, str) and EXT_VALUE.fullmatch(v) else None
            self.addon = {"version": known(ext.get("version")), "build": known(ext.get("build")), "at": now_ms()}
        sess = batch.get("session") if isinstance(batch, dict) else None
        recs = batch.get("blocks") if isinstance(batch, dict) else None
        if not isinstance(sess, dict) or not isinstance(recs, list):
            return 0, 0
        sid = as_str(sess.get("sid"), 200)
        url = settled(as_str(sess.get("url"), 8192) or "")
        if not sid:
            return 0, 0
        if self._own(url, own_origins):
            return 0, len(recs)
        title = as_str(sess.get("title"), 1000) or ""
        started = as_int(sess.get("startedAt"))
        s_extra = json.dumps({k: v for k, v in sess.items() if k not in SESSION_FIELDS})
        t = now_ms()
        stored = ignored = 0
        words = set()
        with self._write() as c:
            row = c.execute("SELECT id, url, title FROM pages WHERE sid = ?", (sid,)).fetchone()
            if not recs:                # only how long the page was looked at: nothing for one that has no text here
                if row:
                    self._looked_at(c, row["id"], batch.get("read"))
                return 0, 0
            if row:
                page_id = row["id"]
                page_url = url or row["url"]
                if page_url != row["url"]:
                    # blocks without a web address of their own stand under the page's: they keep the one they had
                    c.execute(f"UPDATE blocks AS b SET at = ? WHERE page_id = ? AND {visit_at_sql('NULL')} IS NULL",
                              (row["url"], page_id))
                c.execute("""UPDATE pages SET last_at = ?, url = ?, host = CASE WHEN ? <> '' THEN ? ELSE host END,
                             title = CASE WHEN ? <> '' THEN ? ELSE title END, started_at = COALESCE(started_at, ?),
                             extra = CASE WHEN ? <> '{}' THEN ? ELSE extra END WHERE id = ?""",
                          (t, page_url, host_of(url), host_of(url), title, title, started, s_extra, s_extra, page_id))
            else:
                page_id = c.execute("""INSERT INTO pages (sid, url, title, host, started_at, first_at, last_at, extra)
                                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                                    (sid, url, title, host_of(url), started, t, t, s_extra)).lastrowid
                page_url = url
            deltas, newest = {}, None         # visit address -> _Delta; (loadedAt, address) of the newest block
            earliest = {}                     # visit address -> the earliest loadedAt of this batch's blocks under it
            for r in recs[:MAX_RECS]:
                try:
                    key = self._block(c, page_id, page_url, r, t, own_origins, deltas, words)
                except (sqlite3.IntegrityError, sqlite3.DataError, ValueError, TypeError, OverflowError):
                    key = None       # one odd record never holds up the batch (the extension would resend it for ever)
                if key is None:
                    ignored += 1
                    continue
                stored += 1
                la = as_int(r.get("loadedAt"))
                if la is not None:
                    earliest[key] = min(la, earliest.get(key, la))
                la = float("-inf") if la is None else la
                if newest is None or la >= newest[0]:
                    newest = (la, key)      # ties: the later one in the list
            ignored += max(0, len(recs) - MAX_RECS)
            self._count_visits(c, page_id, page_url, deltas, title)
            # the tab's title belongs to the address of the batch's newest block; a later batch for that address
            # replaces it (titles often settle late), the batch's other visits keep theirs. Right after an in-app
            # change of address the tab may still show the title of the address before: a title that another
            # address of this page session already has is written only once the address has been current for
            # TITLE_SETTLE_MS; until then the address keeps what it has.
            if newest is not None:
                addr = newest[1]
                since = self._current(page_id, addr, earliest.get(addr, t))
                if title and (t - since >= TITLE_SETTLE_MS or c.execute(
                        "SELECT 1 FROM visits WHERE page_id = ? AND at <> ? AND title = ? LIMIT 1",
                        (page_id, addr, title)).fetchone() is None):
                    v = c.execute("SELECT nr, title FROM visits WHERE page_id = ? AND at = ?", (page_id, addr)).fetchone()
                    if v and v["title"] != title:
                        c.execute("UPDATE visits SET title = ? WHERE page_id = ? AND at = ?", (title, page_id, addr))
                        c.execute("INSERT OR REPLACE INTO titles_fts (rowid, title, site) VALUES (?, ?, ?)",
                                  (v["nr"], title, site_words(host_of(addr))))
                        words.update(rw.tokens(rw.fold(rw.composed(title))))
            c.execute("INSERT INTO meta (k, v) VALUES ('last_batch_at', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                      (str(t),))
        if self._wal_waits:
            with self.lock:
                if self.w is not None:
                    self._empty_wal()
        if self.vocabulary is not None:
            self.vocabulary.add(words)
        return stored, ignored

    @staticmethod
    def _looked_at(c, page_id, read):
        """How long an address of a page session was looked at since the last time ([{"at", "ms"}])."""
        for r in read[:20] if isinstance(read, list) else ():
            ms, at = (as_int(r.get("ms")), settled(as_str(r.get("at"), 8192))) if isinstance(r, dict) else (None, None)
            if not ms or ms < 0 or not at:
                continue
            # the visit of that address; an address that has no text of its own is the one before it
            c.execute("""UPDATE visits SET read_ms = read_ms + ? WHERE page_id = ? AND at = (
                           SELECT at FROM visits WHERE page_id = ? ORDER BY at <> ?, last_at DESC LIMIT 1)""",
                      (min(ms, 600000), page_id, page_id, at))

    def _current(self, page_id, addr, since):
        """Since when (ms) a page session has shown `addr`: kept while its batches' newest address stays the
        same, set to `since` when it changes. Memory only: after a restart the first batch of a session counts
        as a change (the careful side)."""
        cur = self.current.get(page_id)
        if cur is not None and cur[0] == addr:
            return cur[1]
        self.current.pop(page_id, None)
        self.current[page_id] = (addr, since)
        while len(self.current) > CURRENT_MAX:
            del self.current[next(iter(self.current))]
        return since

    @staticmethod
    def _own(url, own_origins):
        if not own_origins:
            return False
        try:
            u = urlsplit(url)
            return f"{(u.hostname or '').lower()}:{u.port}" in own_origins and u.scheme == "http"
        except ValueError:
            return False

    def _count_visits(self, c, page_id, page_url, deltas, title):
        """The visits this batch touched. Their numbers are carried on, not counted again: a feed left open all
        day has tens of thousands of blocks under one session. first_at and last_at are only ever widened."""
        for at, d in deltas.items():
            row = c.execute("SELECT nr, blocks, category FROM visits WHERE page_id = ? AND at = ?", (page_id, at)).fetchone()
            if row is None:
                if d.blocks <= 0:
                    continue
                nr = c.execute("SELECT COALESCE(MAX(nr), 0) + 1 FROM visits").fetchone()[0]
                c.execute("""INSERT INTO visits (page_id, at, title, first_at, last_at, blocks, seen, typed, nr)
                             VALUES (?, ?, '', ?, ?, ?, ?, ?, ?)""", (page_id, at, d.first, d.last, d.blocks, d.seen, d.typed, nr))
                site = site_words(host_of(at))
                c.execute("INSERT OR REPLACE INTO titles_fts (rowid, title, site) VALUES (?, '', ?)", (nr, site))
                if self.vocabulary is not None:
                    self.vocabulary.add(rw.tokens(rw.fold(rw.composed(site))))
                blocks, category = d.blocks, None
            else:
                blocks, category = row["blocks"] + d.blocks, row["category"]
                c.execute("""UPDATE visits SET blocks = MAX(0, blocks + ?), seen = MAX(0, seen + ?), typed = MAX(0, typed + ?),
                             first_at = MIN(first_at, ?), last_at = MAX(last_at, ?) WHERE page_id = ? AND at = ?""",
                          (d.blocks, d.seen, d.typed, d.first, d.last, page_id, at))
            # the visit's kind is the most frequent one of its blocks: nearly always they are all of one
            if d.categories - {category} or (blocks <= 0 and category):
                rows = c.execute(f"""SELECT 1, b.category, COUNT(*) FROM blocks b WHERE b.page_id = ? AND b.category IS NOT NULL
                                     AND {visit_at_sql('?')} = ? GROUP BY 2""", (page_id, page_url, at)).fetchall()
                c.execute("UPDATE visits SET category = ? WHERE page_id = ? AND at = ?",
                          (top_categories(rows).get(1), page_id, at))

    def _block(self, c, page_id, page_url, r, t, own_origins, deltas, words):
        """Stores or updates one record. Returns its visit address, or None when it was not taken; notes in
        `deltas` what changes for the visits (its own, and the old one if it moved)."""
        if not isinstance(r, dict):
            return None
        bid = r.get("id")
        if isinstance(bid, (int, float)) and not isinstance(bid, bool):
            bid = str(bid)
        text = r.get("text")
        if not isinstance(bid, str) or not bid or len(bid) > 200 or not isinstance(text, str) or not text:
            return None
        text = clean(text[:MAX_TEXT])
        at = settled(as_str(r.get("at"), 8192))
        if at and self._own(at, own_origins):
            return None
        key = visit_at(at, page_url)
        if at == page_url:
            at = None           # the page's own address, as nearly always: not written with every line
        link = settled(clean(r["link"])) if is_http(r.get("link")) and len(r["link"]) <= 8192 else None
        kind = r.get("linkKind") if link and r.get("linkKind") in LINK_KINDS else None
        seen = 1 if r.get("seen") is True else 0
        seen_at = as_int(r.get("seenAt"))
        loaded_at = as_int(r.get("loadedAt"))
        h = as_str(r.get("hash"), 64) or ""
        frame = as_str(r.get("frame"), 8192)
        order = as_str(r.get("order"), 400) or ""
        # typed by the person: one of TYPED_KINDS, anything else is page text; a label only on a form field
        typed = r.get("typed") if isinstance(r.get("typed"), str) and r.get("typed") in TYPED_KINDS else None
        label = (as_str(r.get("fieldLabel"), 1000) or None) if typed == "field" else None
        category = as_category(r.get("category"))
        extra = json.dumps({k: v for k, v in r.items() if k not in BLOCK_FIELDS})

        row = c.execute("SELECT id FROM blocks WHERE page_id = ? AND block_id = ?", (page_id, bid)).fetchone()
        target = row["id"] if row else None
        if target is None:
            a = c.execute("SELECT target FROM block_alias WHERE page_id = ? AND block_id = ?", (page_id, bid)).fetchone()
            target = a["target"] if a else None
        if target is None and h:
            # the same text with the same own link under the same address is one block
            same = c.execute("""SELECT * FROM blocks WHERE page_id = ? AND hash = ? AND text = ?
                                AND link IS ? AND at IS ? AND frame IS ? LIMIT 1""",
                             (page_id, h, text, link, at, frame)).fetchone()
            if same:
                c.execute("INSERT OR IGNORE INTO block_alias (page_id, block_id, target) VALUES (?, ?, ?)",
                          (page_id, bid, same["id"]))
                # the same text under another record id: a typed mark or a category it brings is kept, one stored stays
                times = [x for x in (same["seen_at"], seen_at) if x is not None]
                new = {"seen": max(same["seen"], seen), "seen_at": min(times) if times else None,
                       "typed": same["typed"] or typed, "category": same["category"] or category}
                c.execute("""UPDATE blocks SET sends = sends + 1, seen = ?, seen_at = ?, typed = ?, category = ?,
                             field_label = ? WHERE id = ?""",
                          (new["seen"], new["seen_at"], new["typed"], new["category"],
                           same["field_label"] if same["typed"] else label, same["id"]))
                d = _Delta.of(deltas, key)
                d.change(same, -1)
                d.change({**dict(same), **new}, 1)
                return key
        new = {"seen": seen, "typed": typed, "category": category, "seen_at": seen_at, "loaded_at": loaded_at, "first_at": t}
        if target is None:
            c.execute("""INSERT INTO blocks (page_id, block_id, text, hash, at, link, link_kind, seen, seen_at, loaded_at,
                                             frame, ord, extra, sends, first_at, changed_at, typed, field_label, category)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)""",
                      (page_id, bid, text, h, at, link, kind, seen, seen_at, loaded_at, frame, order, extra, t, t,
                       typed, label, category))
            words.update(rw.tokens(rw.fold(rw.composed(text))))
            _Delta.of(deltas, key).change(new, 1)
            return key
        # a block sent again (grown text, a late own link, now seen): update, never duplicate. The latest record
        # wins, `seen` stays once set, the first seenAt and the earliest loadedAt are kept.
        old = c.execute("SELECT * FROM blocks WHERE id = ?", (target,)).fetchone()
        loads = [x for x in (old["loaded_at"], loaded_at) if x is not None]
        new.update(seen=max(old["seen"], seen), seen_at=seen_at if old["seen_at"] is None else old["seen_at"],
                   loaded_at=min(loads) if loads else None, first_at=old["first_at"])
        changed = old["text"] != text or old["link"] != link or new["seen"] != old["seen"]
        c.execute("""UPDATE blocks SET text = ?, hash = ?, at = ?, link = ?, link_kind = ?, seen = ?, seen_at = ?,
                       loaded_at = ?, frame = ?, ord = ?, extra = ?, typed = ?, field_label = ?, category = ?,
                       sends = sends + 1, changed_at = CASE WHEN ? THEN ? ELSE changed_at END
                     WHERE id = ?""",
                  (text, h, at, link, kind, new["seen"], new["seen_at"], new["loaded_at"], frame, order, extra,
                   typed, label, category, changed, t, target))
        if old["text"] != text:
            words.update(rw.tokens(rw.fold(rw.composed(text))))
        _Delta.of(deltas, visit_at(old["at"], page_url)).change(old, -1)
        _Delta.of(deltas, key).change(new, 1)
        return key

    # ------------------------------------------------------------------ preferences
    @staticmethod
    def _hide_list(con):
        row = con.execute("SELECT value FROM prefs WHERE key = 'hide'").fetchone()
        try:
            hide = json.loads(row["value"]) if row else []
        except ValueError:
            hide = []
        return sorted({k for k in hide if is_kind(k)}) if isinstance(hide, list) else []

    def _hide(self, con, show_all):
        return Hide() if show_all else Hide(self._hide_list(con))

    def prefs(self):
        """The preferences and every kind there is to hide: the known categories, typed text, and any other
        category stored; each with its number of stored blocks."""
        with self._read() as con:
            counts = dict(con.execute("SELECT category, COUNT(*) FROM blocks WHERE category IS NOT NULL GROUP BY category").fetchall())
            typed = con.execute("SELECT COUNT(*) FROM blocks WHERE typed IS NOT NULL").fetchone()[0]
            kinds = [{"key": k, "label": tr(label), "blocks": counts.pop(k, 0)} for k, label in CATEGORY_LABELS.items()]
            kinds.append({"key": TYPED_KIND, "label": tr(TYPED_LABEL), "blocks": typed})
            kinds += [{"key": k, "label": k, "blocks": n} for k, n in sorted(counts.items())]
            return {"hide": self._hide_list(con), "kinds": kinds}

    def remembered(self, name) -> str:
        """Something of Brepper's own that belongs to this memory (until when Recall is paused), "" for nothing."""
        with self._read() as con:
            row = con.execute("SELECT v FROM meta WHERE k = ?", (name,)).fetchone()
        return row["v"] if row else ""

    def remember(self, name, value):
        with self._write() as c:
            c.execute("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (name, str(value)))

    def set_hide(self, kinds):
        """Replaces the `hide` list. False (and nothing changed) unless it is a list of at most MAX_HIDE kinds."""
        if not isinstance(kinds, (list, tuple, set)) or len(kinds) > MAX_HIDE or not all(is_kind(k) for k in kinds):
            return False
        with self._write() as c:
            c.execute("""INSERT INTO prefs (key, value) VALUES ('hide', ?)
                         ON CONFLICT(key) DO UPDATE SET value = excluded.value""", (json.dumps(sorted(set(kinds))),))
        return True

    # ------------------------------------------------------------------ search
    def search(self, q, limit=30, seen_only=False, typed_only=False, show_all=False, host="", since=None, until=None):
        """The places that answer the question best, one hit per post or page: {"q", "mode", "hits", "missing"}.
        mode: "all" when the best hit has every word of the question (in the text, beside it, or in the title or
        the site's name), "any" when only some, "none" without hits. missing: words found nowhere.
        host: only this site ("heise.de", "heise"). since, until: ms, from since up to but not including until.
        A hit's `score` is 0 to 1; `block` and `page` are row ids for around() and page_text()."""
        try:
            return self._search(q, limit, seen_only, typed_only, show_all, host, since, until)
        except sqlite3.DatabaseError as e:
            if self._repair(e):
                return self._search(q, limit, seen_only, typed_only, show_all, host, since, until)
            raise

    def _search(self, q, limit, seen_only, typed_only, show_all, host, since, until):
        groups = rw.parse(q)
        if not groups:
            return {"q": q, "mode": "none", "hits": [], "missing": []}
        self._vocabulary_ready.wait(1.5)
        vocabulary = self.vocabulary
        rw.widen(groups, vocabulary, unfinished=True)
        with self._read() as con:
            hide = self._hide(con, show_all)
            shown, args = hide.blocks("b")
            cond = [shown] if hide else []
            if seen_only:
                cond.append("b.seen = 1")
            if typed_only:
                cond.append("b.typed IS NOT NULL")
            pages, page_args = self._page_condition(host, since, until)
            if pages:
                cond.append(f"b.page_id IN ({pages})")
                args = args + page_args
            if since is not None:
                cond.append(f"{BLOCK_TIME} >= ?")
                args = args + [int(since)]
            if until is not None:
                cond.append(f"{BLOCK_TIME} < ?")
                args = args + [int(until)]
            ranking = Ranking(con, groups, " AND ".join(cond), args)
            members = ranking.run()
            if vocabulary is not None and ranking.best < 0.75 and rw.correct(ranking.lacking, vocabulary):
                members = ranking.run()     # some word is nowhere near: what may have been meant?
            hits = self._group(con, members, limit, hide)
            for h in hits:
                h["found"] = ranking.found(h["block"])
            missing = [g.word for g in groups if g.weight >= 1 and g not in ranking.met]
            mode = "none" if not hits else "all" if ranking.complete(hits[0]["block"]) else "any"
            return {"q": q, "mode": mode, "hits": hits, "missing": missing}

    @staticmethod
    def _page_condition(host, since, until):
        """A question for the ids of the page sessions that can match at all, "" for every one."""
        cond, args = [], []
        if host and host.strip():
            part, args = host_condition(host)
            cond.append(part)
        if since is not None or until is not None:
            cond.append("EXISTS (SELECT 1 FROM visits v WHERE v.page_id = p.id AND v.last_at >= ? AND v.first_at < ?)")
            args = args + [-(1 << 62) if since is None else int(since), 1 << 62 if until is None else int(until)]
        return (f"SELECT p.id FROM pages p WHERE {' AND '.join(cond)}" if cond else ""), args

    @staticmethod
    def _lead_order(m):
        # best rank; then seen; then with an own link; then the newest
        return (m["rank"], not m["seen"], m["link"] is None, -m["time"], -m["id"])

    def _group(self, con, members, limit, hide):
        places = {}
        for m in members:
            page = m["at"] if is_http(m["at"]) else m["page_url"]
            m["where"] = page
            m["host"] = host_of(page) or m["host"]
            # the place: the block's own link, else the page address it was rendered under
            pk = place(page) if page else "\0page:%d" % m["page_id"]
            m["key"] = place(m["link"]) if m["link"] else pk
            # the destination: the own link (none, or one to the very page it stood on) and that page
            own = place(m["link"]) if m["link"] else None
            m["dest"] = (own if own != pk else None, pk)
            places.setdefault(m["key"], []).append(m)
        # the same text on the same host is one hit: places whose lead text and host are equal, with or without
        # an own link (one item under links that differ in their query, and its own page; a menu line on many
        # addresses). Every destination stays listed in the hit's `where`.
        groups, same = [], {}
        for ms in places.values():
            ms.sort(key=self._lead_order)
            k = (ms[0]["host"], ms[0]["text"])
            if k in same:
                same[k].extend(ms)
            else:
                same[k] = ms
                groups.append(ms)
        for ms in groups:
            ms.sort(key=self._lead_order)
        groups.sort(key=lambda ms: (ms[0]["rank"], -max(m["time"] for m in ms), -ms[0]["id"]))
        titles, sessions = {}, {}
        return [self._hit(con, ms, titles, sessions, hide) for ms in groups[:max(1, int(limit))]]

    @staticmethod
    def _title(con, titles, m):
        """The title of the visit a block was seen on: the title stored for its (page session, address); without
        one, the session's title only when the session has a single visit."""
        key = (m["page_id"], visit_at(m["at"], m["page_url"]))
        t = titles.get(key)
        if t is None:
            row = con.execute("SELECT title FROM visits WHERE page_id = ? AND at = ?", key).fetchone()
            t = row["title"] if row and row["title"] else ""
            if not t:
                n = titles.get(m["page_id"])
                if n is None:
                    n = titles[m["page_id"]] = con.execute("SELECT COUNT(*) FROM visits WHERE page_id = ?",
                                                           (m["page_id"],)).fetchone()[0]
                t = (m["title"] or "") if n <= 1 else ""
            titles[key] = t
        return t

    def _where(self, con, ms, titles):
        """Every destination of a hit, newest first: per own link (or none) and page it was seen on, its newest
        member, and whether any member there was seen."""
        dests = {}
        for m in ms:
            d = dests.get(m["dest"])
            if d is None:
                d = dests[m["dest"]] = {"m": m, "seen": False, "own": m["dest"][0] is not None}
            elif (m["time"], m["id"]) > (d["m"]["time"], d["m"]["id"]):
                d["m"] = m
            d["seen"] = d["seen"] or bool(m["seen"])
        order = sorted(dests.values(), key=lambda d: (-d["m"]["time"], -d["m"]["id"]))
        # link None: the text stood on that page itself
        return [{"link": d["m"]["link"] if d["own"] else None, "page_url": d["m"]["where"],
                 "title": self._title(con, titles, d["m"]), "time": d["m"]["time"], "seen": d["seen"]}
                for d in order[:WHERE]], len(order)

    def _hit(self, con, ms, titles, sessions, hide):
        lead = ms[0]
        # the item the hit belongs to: the lead's own link, or (when the best match is an unlinked line under the
        # post's own address) the best match that has one
        anchor = lead if lead["link"] else next((m for m in ms if m["link"]), None)
        where, where_total = self._where(con, ms, titles)
        times = [m["time"] for m in ms]
        more, texts = [], {lead["text"]}
        for m in ms[1:]:
            if len(more) >= MORE:
                break
            if m["text"] in texts:
                continue
            texts.add(m["text"])
            more.append({"snippet": m["snippet"](), "text": m["text"], "typed": m["typed"], "field_label": m["field_label"],
                         "category": m["category"], "block": m["id"]})
        context, context_typed = self._context(con, anchor, sessions, hide) if anchor else ([], [])
        return {
            "block": lead["id"], "page": lead["page_id"], "score": round(min(1.0, max(0.0, -lead["rank"])), 4),
            "snippet": lead["snippet"](), "text": lead["text"],
            # typed by the person (copy | draft | field) or None; a form field's label; the kind of page
            "typed": lead["typed"], "field_label": lead["field_label"], "category": lead["category"],
            "link": anchor["link"] if anchor else None, "link_kind": anchor["link_kind"] if anchor else None,
            "page_url": lead["where"], "loaded_url": lead["page_url"], "title": self._title(con, titles, lead), "host": lead["host"],
            "frame": lead["frame"], "seen": any(m["seen"] for m in ms), "seen_at": lead["seen_at"],
            "loaded_at": lead["loaded_at"], "time": lead["time"], "stored_at": lead["first_at"],
            "changed_at": lead["changed_at"], "rank": lead["rank"],
            "count": len(ms), "visits": len({m["page_id"] for m in ms}),
            "places": len({place(m["where"] or "") for m in ms}),
            "first_time": min(times), "last_time": max(times),
            # context: the item's lines; context_typed: one entry per line, None for page text, {typed,
            # field_label} for a line the person typed
            "more": more, "context": context, "context_typed": context_typed,
            "where": where, "where_total": where_total,
        }

    @staticmethod
    def _latest_lines(rows, counters=True):
        """Rows of one page in document order. An element whose text differs only in its numbers ("2 hrs" ->
        "3 hrs") counts with its latest text; counters False: lines without a word are left out, unless the
        person typed them."""
        keep, latest = [], {}
        for r in rows:
            if r["typed"] is not None:
                keep.append(r)
                continue
            if not counters and not has_word(r["text"]):
                continue
            if not r["ord"]:
                keep.append(r)                 # no order key: nothing to compare it with
                continue
            k = (r["frame"], r["ord"], NUMBER.sub("0", r["text"]))
            cur = latest.get(k)
            if cur is None or (r["loaded_at"] or 0, r["id"]) > (cur["loaded_at"] or 0, cur["id"]):
                latest[k] = r
        keep.extend(latest.values())
        keep.sort(key=lambda r: (r["frame"] is not None, r["frame"] or "", r["ord"], r["id"]))
        return keep

    def _context(self, con, anchor, sessions, hide):
        """The lines of the item: blocks with the same own link in the same page session and under the same
        address, in document order, without running counters; a line the person typed is always kept (unless
        typed text is hidden), hidden kinds never. Returns the lines and, one per line, its mark."""
        links = sessions.get(anchor["page_id"])
        if links is None:           # one walk through the session, not one per hit
            links = sessions[anchor["page_id"]] = {}
            for r in con.execute("SELECT id, link, at FROM blocks WHERE page_id = ? AND link IS NOT NULL", (anchor["page_id"],)):
                links.setdefault((r["link"], r["at"]), []).append(r["id"])
        ids = links.get((anchor["link"], anchor["at"]), [])[:900]
        shown, args = hide.blocks("b")
        rows = con.execute(f"""SELECT id, text, ord, frame, loaded_at, typed, field_label FROM blocks b
                               WHERE id IN ({','.join('?' * len(ids))}) AND {shown}""", (*ids, *args)).fetchall()
        lines, marks, done, total = [], [], {}, 0
        for r in self._latest_lines(rows, counters=False):
            t = r["text"]
            mark = {"typed": r["typed"], "field_label": r["field_label"]} if r["typed"] is not None else None
            if t in done:
                if mark and marks[done[t]] is None:
                    marks[done[t]] = mark      # the same line as page text and as typed: shown once, marked
                continue
            done[t] = len(lines)
            if len(t) > CTX_LINE:
                t = t[:CTX_LINE - 1] + "…"
            if total + len(t) > CTX_CHARS:
                room = CTX_CHARS - total
                if room > 1:
                    lines.append(t[:room - 1] + "…")
                    marks.append(mark)
                break
            lines.append(t)
            marks.append(mark)
            total += len(t)
            if len(lines) >= CTX_LINES:
                break
        return lines, marks

    # ------------------------------------------------------------------ a page
    def marked(self, block) -> str:
        """The text of a block with ~~ around what is crossed out."""
        with self._read() as con:
            r = con.execute("SELECT text, extra FROM blocks WHERE id = ?", (int(block),)).fetchone()
        return struck(r["text"], r["extra"]) if r else ""

    def around(self, block, lines=12, show_all=False, marks=False):
        """What stands around a block on its page, in document order, the block's own text among it: up to
        `lines` further lines, half of them before it (more on one side when the page ends on the other).
        marks: crossed-out text in ~~."""
        with self._read() as con:
            hide, args = self._hide(con, show_all).blocks("b")
            me = con.execute("SELECT id, page_id, at, frame, text, ord FROM blocks WHERE id = ?", (int(block),)).fetchone()
            if me is None:
                return []
            rows = con.execute(f"""SELECT b.id, b.ord, b.frame, b.loaded_at, b.typed, b.text, b.extra FROM blocks b
                                   WHERE b.page_id = ? AND b.at IS ? AND b.frame IS ? AND (b.id = ? OR {hide})""",
                               (me["page_id"], me["at"], me["frame"], me["id"], *args)).fetchall()
        rows = [r for r in rows if r["id"] == me["id"] or not (r["ord"] == me["ord"] and me["ord"]
                                                              and NUMBER.sub("0", r["text"]) == NUMBER.sub("0", me["text"]))]
        rows = self._latest_lines(rows)
        at = next(i for i, r in enumerate(rows) if r["id"] == me["id"])

        def walk(part, most):
            out = []
            for r in part:
                if len(out) >= most:
                    break
                text = struck(r["text"], r["extra"]) if marks else r["text"]
                if text not in out and text != me["text"]:
                    out.append(text)
            return out
        lines = max(0, int(lines))
        before, after = walk(reversed(rows[:at]), lines), walk(rows[at + 1:], lines)
        n_after = min(len(after), max(lines - lines // 2, lines - len(before)))
        return before[:lines - n_after][::-1] + [struck(me["text"], rows[at]["extra"]) if marks else me["text"]] + after[:n_after]

    def sessions_of(self, page, limit=4) -> list:
        """This page session, and the newest others of the same address."""
        with self._read() as con:
            return [int(page)] + [r["id"] for r in con.execute(
                "SELECT id FROM pages WHERE url = (SELECT url FROM pages WHERE id = ?) AND id <> ? ORDER BY id DESC LIMIT ?", (int(page), int(page), limit))]

    def page_text(self, page, at="", max_chars=20000, show_all=False, marks=False):
        """What was read of a page session, line by line in document order; at: only what stood under this
        address (a single-page app shows many). marks: crossed-out text in ~~."""
        with self._read() as con:
            hide, args = self._hide(con, show_all).blocks("b")
            cond = f"AND {visit_at_sql('p.url')} = ?" if at else ""
            rows = con.execute(f"""SELECT b.id, b.ord, b.frame, b.loaded_at, b.typed, b.text, b.extra FROM blocks b
                                   JOIN pages p ON p.id = b.page_id WHERE b.page_id = ? AND {hide} {cond}""",
                               (int(page), *args, *([at] if at else []))).fetchall()
        out, size, last = [], 0, None
        for r in self._latest_lines(rows):
            t = struck(r["text"], r["extra"]) if marks else r["text"]
            if t == last:
                continue
            last = t
            if size + len(t) + 1 > max_chars:
                room = max_chars - size - 1
                if room > 20:
                    out.append(t[:room] + "…")
                break
            out.append(t)
            size += len(t) + 1
        return "\n".join(out)

    # ------------------------------------------------------------------ the visit log
    @staticmethod
    def _shown_counts(con, rows, hide):
        """With something hidden: the numbers of the listed visits counted again from their shown blocks, for
        the visits that can hold a hidden block; the stored numbers count every block."""
        if not hide:
            return {}
        need = {}
        for r in rows:
            if (hide.cats and r["category"] is not None) or (hide.typed and r["typed"]):
                need.setdefault(r["page_id"], (r["page_url"], set()))[1].add(r["at"])
        shown, args = hide.blocks("b")
        out = {}
        for page_id, (page_url, keys) in need.items():
            got = {r[0]: (r[1], r[2], r[3]) for r in con.execute(f"""
                SELECT {visit_at_sql('?')} AS k, COUNT(*), SUM(b.seen), SUM(b.typed IS NOT NULL) FROM blocks b
                WHERE b.page_id = ? AND {shown} GROUP BY k""", (page_url, page_id, *args))}
            for k in keys:
                out[(page_id, k)] = got.get(k, (0, 0, 0))
        return out

    def history(self, host="", limit=100, before=None, show_all=False, since=None, until=None, q=""):
        """The visit log, newest first (by when a visit began): {"visits": [{"page", "url", "title", "host",
        "first_at", "last_at", "blocks", "seen", "typed", "category", "sid", "read_ms"}], "more", "next_before"}. `before`
        (ms) pages backwards. Visits that began in the same millisecond as the last one listed all come on this
        page, so that a later `before` skips none. A visit of a hidden kind is left out. q: words that have to
        be in the title or the address."""
        with self._read() as con:
            hide = self._hide(con, show_all)
            shown, args = hide.visits("v")
            cond = ["v.blocks > 0"]
            if hide.cats:
                cond.append(shown)
            if host and host.strip():
                part, more_args = host_condition(host)
                cond.append(part)
                args = args + more_args
            if since is not None:
                cond.append("v.last_at >= ?")
                args = args + [int(since)]
            if until is not None:
                cond.append("v.first_at < ?")
                args = args + [int(until)]
            for word in clean(q or "").split()[:8]:
                like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                found = rw.tokens(rw.fold(rw.composed(word)))
                cond.append("(v.at LIKE ? ESCAPE '\\'" + (" OR v.nr IN (SELECT rowid FROM titles_fts WHERE titles_fts MATCH ?))"
                                                          if found else ")"))
                args = args + [like] + ([" ".join(f'"{t}"' for t in found) + "*"] if found else [])

            def visits(extra, extra_args, lim):
                return con.execute(f"""
                    SELECT v.page_id, v.at, v.title, v.first_at, v.last_at, v.blocks, v.seen, v.typed, v.category, v.read_ms,
                           p.sid, p.url AS page_url, p.title AS page_title, p.host AS page_host,
                           (SELECT COUNT(*) FROM visits w WHERE w.page_id = v.page_id) AS n
                    FROM visits v JOIN pages p ON p.id = v.page_id WHERE {' AND '.join(cond + ([extra] if extra else []))}
                    ORDER BY v.first_at DESC, v.page_id DESC, v.at DESC {'LIMIT ?' if lim else ''}""",
                                   (*args, *extra_args, *([lim] if lim else []))).fetchall()
            limit = max(1, int(limit))
            rows = visits("v.first_at < ?", [int(before)], limit) if before is not None else visits("", [], limit)
            if len(rows) == limit:
                last = rows[-1]["first_at"]
                rows = [r for r in rows if r["first_at"] != last] + visits("v.first_at = ?", [last], None)
            more = bool(rows) and visits("v.first_at < ?", [rows[-1]["first_at"]], 1) != []
            counts = self._shown_counts(con, rows, hide)
            out = []
            for r in rows:
                n_blocks, n_seen, n_typed = counts.get((r["page_id"], r["at"]), (r["blocks"], r["seen"], r["typed"]))
                out.append({"page": r["page_id"], "url": r["at"],
                            # without a title of its own: the session's title only when the session has one visit
                            "title": r["title"] or (r["page_title"] if r["n"] <= 1 else ""),
                            "host": host_of(r["at"]) or r["page_host"], "first_at": r["first_at"], "last_at": r["last_at"],
                            "blocks": n_blocks, "seen": n_seen, "typed": n_typed, "category": r["category"],
                            "sid": r["sid"], "read_ms": r["read_ms"]})
            return {"host": host, "before": before, "visits": out, "more": more,
                    "next_before": rows[-1]["first_at"] if rows else None}

    def places(self, host="", q="", since=None, until=None, limit=200, before=None, show_all=False):
        """The visits of history() as a plain list, for a window that lists and deletes them:
        forget(page=v["page"], at=v["url"])."""
        return self.history(host, limit, before, show_all, since, until, q)["visits"]

    def kept(self) -> dict:
        """{"since": ms of the oldest visit or None, "sites", "typed": texts the person typed}: for the page of controls."""
        with self._read() as con:
            since, typed = con.execute("SELECT MIN(first_at), SUM(typed) FROM visits WHERE blocks > 0").fetchone()
            sites = con.execute("SELECT COUNT(DISTINCT host) FROM pages WHERE id IN (SELECT page_id FROM visits WHERE blocks > 0)").fetchone()[0]
            return {"since": since, "typed": typed or 0, "sites": sites}

    def read_time(self, page, at) -> tuple:
        """(how long an address of a page session was looked at in ms, was it measured?). Without a measurement (read
        before Brepper took one) it is estimated: from one passage coming into view to the next, at most a minute each."""
        with self._read() as con:
            row = con.execute("SELECT read_ms FROM visits WHERE page_id = ? AND at = ?", (int(page), at)).fetchone()
            if row is None or row[0]:
                return (row[0] if row else 0), True
            times = [r[0] for r in con.execute(f"""SELECT DISTINCT b.seen_at / 1000 FROM blocks b JOIN pages p ON p.id = b.page_id
                                                   WHERE b.page_id = ? AND b.seen_at IS NOT NULL AND {visit_at_sql('p.url')} = ? ORDER BY 1""", (int(page), at))]
        return (sum(min(60, b - a) for a, b in zip(times, times[1:])) + 5) * 1000 if times else 0, False

    def length(self, page, at) -> int:
        """Characters of the passages (not menus, not lists of links) an address of a page session has: how long its article is."""
        with self._read() as con:
            return con.execute(f"""SELECT COALESCE(SUM(n), 0) FROM (SELECT DISTINCT b.text, length(b.text) AS n FROM blocks b JOIN pages p ON p.id = b.page_id
                                   WHERE b.page_id = ? AND length(b.text) >= 120 AND {visit_at_sql('p.url')} = ?)""", (int(page), at)).fetchone()[0]

    def sites(self):
        """Every site there is something of: [{"host", "pages", "blocks", "last"}], the most text first."""
        with self._read() as con:
            return [dict(r) for r in con.execute("""
                SELECT p.host AS host, COUNT(DISTINCT p.id) AS pages, SUM(v.blocks) AS blocks, MAX(v.last_at) AS last
                FROM visits v JOIN pages p ON p.id = v.page_id WHERE v.blocks > 0
                GROUP BY p.host ORDER BY blocks DESC, p.host""")]

    # ------------------------------------------------------------------ numbers
    def size(self):
        """Bytes on the disk, the write-ahead file included."""
        total = 0
        for end in ("", "-wal"):
            with contextlib.suppress(OSError):
                total += os.path.getsize(self.path + end)
        return total

    def counts(self):
        """The few numbers a status line needs, quickly: {"pages", "blocks", "last_batch_at", "bytes"}."""
        with self._read() as con:
            last = con.execute("SELECT v FROM meta WHERE k = 'last_batch_at'").fetchone()
            row = con.execute("SELECT COUNT(DISTINCT page_id), COALESCE(SUM(blocks), 0) FROM visits WHERE blocks > 0").fetchone()
            return {"pages": row[0], "blocks": row[1], "last_batch_at": int(last[0]) if last else None, "bytes": self.size()}

    def stats(self):
        """All numbers (the test receiver's /api/stats, and the bytes on the disk)."""
        with self._read() as con:
            def one(sql):
                return con.execute(sql).fetchone()[0]
            last = con.execute("SELECT v FROM meta WHERE k = 'last_batch_at'").fetchone()
            kinds = {r[0] or "?": r[1] for r in con.execute(
                "SELECT link_kind, COUNT(*) FROM blocks WHERE link IS NOT NULL GROUP BY link_kind ORDER BY 2 DESC")}
            return {
                "pages": one("SELECT COUNT(*) FROM pages"),
                "blocks": one("SELECT COUNT(*) FROM blocks"),
                "blocks_seen": one("SELECT COALESCE(SUM(seen), 0) FROM visits"),
                "blocks_with_link": sum(kinds.values()),
                "links_by_kind": kinds,
                "hosts": [{"host": r[0], "pages": r[1], "blocks": r[2]} for r in con.execute("""
                    SELECT p.host, COUNT(DISTINCT p.id), COALESCE(SUM(v.blocks), 0) FROM pages p LEFT JOIN visits v ON v.page_id = p.id
                    GROUP BY p.host ORDER BY 3 DESC, 1 LIMIT 500""")],
                "last_batch_at": int(last[0]) if last else None,
                "addon": dict(self.addon) if self.addon else None,   # since this start; None before its first batch
                "last_pages": [dict(r) for r in con.execute("""
                    SELECT p.url, p.title, p.host, p.first_at, p.last_at,
                           (SELECT COALESCE(SUM(v.blocks), 0) FROM visits v WHERE v.page_id = p.id) AS blocks
                    FROM pages p ORDER BY p.last_at DESC LIMIT 30""")],
                "bytes": self.size(),
            }

    # ------------------------------------------------------------------ forgetting
    def damaged(self) -> list:
        """The damaged files kept aside, the newest first (set_aside is only the one of this run). They still
        hold what was read until then, also what is forgotten here, unless forget() is told damaged=True."""
        found = {}
        for path, at in self._aside():
            if not path.endswith(("-wal", "-shm")):
                found[path] = at
        return sorted(found, key=lambda p: -found[p])

    def _aside(self):
        """[(path, when it was set aside in ms)] of every file of the damaged databases."""
        folder, name = os.path.split(os.path.abspath(self.path))
        out = []
        for f in os.listdir(folder):
            if f.startswith(name + ".damaged-"):
                path = os.path.join(folder, f)
                try:
                    at = time.mktime(time.strptime(f[len(name) + 9:][:15], "%Y%m%d-%H%M%S"))
                except (ValueError, OverflowError):
                    try:
                        at = os.path.getmtime(path)
                    except OSError:
                        continue
                out.append((path, int(at * 1000)))
        return out

    def _remove_aside(self, before=None) -> bool:
        """Deletes the damaged files kept aside (only those set aside before that time). False: one is in use."""
        gone = True
        for path, at in self._aside():
            if before is None or at < before:
                try:
                    os.remove(path)
                    core.log.info("recall: deleted the damaged file %s", os.path.basename(path))
                except FileNotFoundError:
                    pass
                except OSError as e:
                    gone = False
                    core.log.warning("recall: %s could not be deleted (%s)", os.path.basename(path), type(e).__name__)
        if self.set_aside and not os.path.exists(self.set_aside):
            self.set_aside = ""
        return gone

    def forget(self, host="", since=None, until=None, page=None, at="", everything=False, damaged=False, notes=None):
        """Deletes what matches all that is given: a site (and what is below it), a time (ms, until not
        included), a page session or one address of it. everything: all of it, and the damaged files kept
        aside as well. damaged: those files too, as a whole (nobody can take single texts out of them); alone:
        only them. Returns the number of texts deleted. Afterwards nothing of them is left in the file, its index
        or its free pages; that takes a while for a big file (batches wait meanwhile). StoreError when a damaged
        file could not be deleted; the rest is done then.

        notes: the person's own notes of the same site or time go as well (count_notes() tells how many there
        are). None: only with everything; a single page never takes notes along."""
        some = (host or "").strip() or page is not None or since is not None or until is not None
        if not (everything or damaged or some):
            raise ValueError("forget what?")
        n = 0
        if (everything if notes is None else notes) and page is None and (everything or some):
            self.forget_notes("" if everything else host, *((None, None) if everything else (since, until)))
        if everything or some:
            try:
                n = self._forget(host, since, until, page, at, everything)
            except sqlite3.DatabaseError as e:
                if not self._repair(e):
                    raise
                n = self._forget(host, since, until, page, at, everything)
        if everything or damaged:       # last: a repair just now may have set one more aside
            with self.lock:
                gone = self._remove_aside()
            if not gone:
                raise StoreError(tr("A damaged copy of Recall's memory could not be deleted: another program uses it."))
        return n

    def _forget(self, host, since, until, page, at, everything):
        with self.lock:
            if self._closed:
                raise StoreError(tr("Recall is off."))
            self._writer_again()
            self.w.execute("PRAGMA secure_delete=ON")
            try:
                n, gone = self._forget_all() if everything else self._forget_some(host, since, until, page, at)
                if n or gone:
                    self._scrub()
            finally:
                if self.w is not None:
                    self.w.execute("PRAGMA secure_delete=OFF")
            self.vocabulary = None
            self._read_vocabulary()
        return n

    def _forget_all(self):
        with self._write() as c:
            n = c.execute("SELECT COUNT(*) FROM blocks").fetchone()[0]
            c.execute("DROP TRIGGER blocks_ad")         # the index goes as a whole, not row by row
            for table in ("block_alias", "blocks", "visits", "pages", "meta"):
                c.execute(f"DELETE FROM {table}")
            c.execute("INSERT INTO blocks_fts(blocks_fts) VALUES ('delete-all')")
            c.execute("DELETE FROM titles_fts")
        self.w.executescript(INDEX)
        self.current.clear()
        return n, True

    def _forget_some(self, host, since, until, page, at):
        pages, page_args = self._page_condition(host, since, until)
        cond, args = [], []
        if pages:
            cond.append(f"b.page_id IN ({pages})")
            args += page_args
        if page is not None:
            cond.append("b.page_id = ?")
            args.append(int(page))
            if at:
                cond.append(f"{visit_at_sql('(SELECT url FROM pages WHERE id = b.page_id)')} = ?")
                args.append(at)
        if since is not None:
            cond.append(f"{BLOCK_TIME} >= ?")
            args.append(int(since))
        if until is not None:
            cond.append(f"{BLOCK_TIME} < ?")
            args.append(int(until))
        with self._write() as c:
            c.execute("CREATE TEMP TABLE IF NOT EXISTS going (id INTEGER PRIMARY KEY, page_id INTEGER)")
            c.execute("DELETE FROM going")
            c.execute(f"INSERT INTO going SELECT b.id, b.page_id FROM blocks b WHERE {' AND '.join(cond)}", args)
            n = c.execute("SELECT COUNT(*) FROM going").fetchone()[0]
            touched = [r[0] for r in c.execute("SELECT DISTINCT page_id FROM going")]
            c.execute("DELETE FROM blocks WHERE id IN (SELECT id FROM going)")
            c.execute("DELETE FROM going")
            gone = 0
            for page_id in touched:
                gone += self._recount(c, page_id)
            # visits that had no text any more, and sessions that never had any: named by the same conditions
            if since is None and until is None and (pages or page is not None):
                only, only_args = [], []
                if pages:
                    only.append(f"id IN ({pages})")
                    only_args += page_args
                if page is not None:
                    only.append("id = ?")
                    only_args.append(int(page))
                empty = [r[0] for r in c.execute(f"""SELECT id FROM pages WHERE {' AND '.join(only)}
                                                     AND NOT EXISTS (SELECT 1 FROM blocks b WHERE b.page_id = pages.id)""", only_args)]
                for page_id in empty:
                    gone += self._recount(c, page_id)
        for page_id in touched:
            self.current.pop(page_id, None)
        return n, gone

    def _recount(self, c, page_id):
        """After blocks went: the page session's visits counted again, the empty ones and an empty session
        deleted, and an address or a title that belonged to a deleted visit taken out of the session."""
        p = c.execute("SELECT url, title FROM pages WHERE id = ?", (page_id,)).fetchone()
        got = {r[0]: r for r in c.execute(f"""SELECT {visit_at_sql('?')} AS k, MIN({BLOCK_TIME}), MAX({BLOCK_TIME}), COUNT(*),
                                                     SUM(b.seen), SUM(b.typed IS NOT NULL)
                                              FROM blocks b WHERE b.page_id = ? GROUP BY k""", (p["url"], page_id))}
        gone, gone_titles = 0, set()
        for v in c.execute("SELECT at, nr, title FROM visits WHERE page_id = ?", (page_id,)).fetchall():
            r = got.get(v["at"])
            if r is None:
                c.execute("DELETE FROM visits WHERE page_id = ? AND at = ?", (page_id, v["at"]))
                c.execute("DELETE FROM titles_fts WHERE rowid = ?", (v["nr"],))
                gone += 1
                gone_titles.add(v["title"])
            else:
                c.execute("UPDATE visits SET first_at = ?, last_at = ?, blocks = ?, seen = ?, typed = ? WHERE page_id = ? AND at = ?",
                          (r[1], r[2], r[3], r[4], r[5], page_id, v["at"]))
        if not got:
            c.execute("DELETE FROM block_alias WHERE page_id = ?", (page_id,))
            c.execute("DELETE FROM pages WHERE id = ?", (page_id,))
            return gone + 1
        if gone:
            if p["url"] not in got:
                c.execute("UPDATE pages SET url = ? WHERE id = ?", (next(iter(got)), page_id))
            if p["title"] in gone_titles:
                c.execute("UPDATE pages SET title = '' WHERE id = ?", (page_id,))
        return gone

    def _scrub(self):
        """The index without the traces deleted rows leave in it, the file without free pages, an empty
        write-ahead file."""
        c = self.w
        try:
            for table in ("blocks_fts", "titles_fts"):
                c.execute(f"INSERT INTO {table}({table}) VALUES ('optimize')")
            c.execute("VACUUM")
        except sqlite3.OperationalError as e:       # no space for the copy: the rows themselves are overwritten already
            core.log.warning("recall: the file could not be made smaller (%s)", e)
        end = time.monotonic() + 10
        while not self._empty_wal() and time.monotonic() < end:
            time.sleep(0.05)            # a search still reads the old state
        if self._wal_waits:
            core.log.warning("recall: another program reads the file; what was deleted leaves its write-ahead file later")

    def _empty_wal(self):
        """The write-ahead file still holds deleted texts until it is cut to nothing, which no reader may be in
        the way of. False: one was; the next batches try again."""
        self.w.execute("PRAGMA busy_timeout=0")
        try:
            self._wal_waits = bool(self.w.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0])
        finally:
            self.w.execute("PRAGMA busy_timeout=5000")
        return not self._wal_waits

    def keep_days(self, days):
        """Deletes what is older than so many days, also the damaged files set aside before that; below 0 keeps
        everything. Returns the number of texts."""
        if not isinstance(days, (int, float)) or isinstance(days, bool) or days < 0:
            return 0
        cutoff = now_ms() - int(days * 86400000)
        with self.lock:
            self._remove_aside(before=cutoff)
        with self._read() as con:
            old = con.execute("SELECT 1 FROM visits WHERE first_at < ? LIMIT 1", (cutoff,)).fetchone()
        return self.forget(until=cutoff) if old else 0


class _Delta:
    """What a batch changes in the numbers of one visit."""

    __slots__ = ("blocks", "seen", "typed", "first", "last", "categories")

    def __init__(self):
        self.blocks = self.seen = self.typed = 0
        self.first, self.last = 1 << 62, -(1 << 62)
        self.categories = set()

    @staticmethod
    def of(deltas, key):
        return deltas.setdefault(key, _Delta())

    def change(self, r, sign):
        self.blocks += sign
        self.seen += sign * (1 if r["seen"] else 0)
        self.typed += sign * (r["typed"] is not None)
        self.categories.add(r["category"])
        if sign > 0:
            t = next(x for x in (r["seen_at"], r["loaded_at"], r["first_at"]) if x is not None)
            self.first, self.last = min(self.first, t), max(self.last, t)
