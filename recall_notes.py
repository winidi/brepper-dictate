"""Notes on pages: a thought the person says or types while something is open,
kept with the page and the place on it (recall_store.RecallStore has these
functions; the table lies in the same file).

A note is the person's own, a page is not. So the two are never mixed: notes
have a table of their own, the search in pages does not find them, an answer
says "you noted", and what Recall forgets of the web by age, by site or by
time leaves the notes alone unless it is told to take them along.

What a note knows of the page is enough to go back there: the address, the
title, the words that stood where the person was (quote: what they had marked,
else the passage in the middle of the window; lines: what stands around it),
the heading above it, the second of a video, the page of a PDF. A note without
a page has the program and the title of its window instead.

Notes are few: thousands after years, not millions. They are weighed in
memory, by the same word forms as the pages (recall_words).
"""
import contextlib
import json
import re
import time

import core
import recall_words as rw
from i18n import tr
from recall_address import as_int, clean, host_condition, host_of, is_http, now_ms, page_key, settled, site_words

MOST = 20000                # characters of a note
QUOTE, LINES, LINE = 2000, 12, 600
SOURCES = ("voice", "typed", "live", "browser")
FIELDS = ("text", "at", "changed_at", "source", "url", "title", "host", "quote", "lines", "marked", "heading", "second", "pdf_page",
          "app", "window")
FORMATS = ("markdown", "json", "text")

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,  -- never given twice: a card may still name a deleted one
  text        TEXT NOT NULL,             -- what the person said or typed
  at          INTEGER NOT NULL,          -- ms, when
  changed_at  INTEGER,                   -- ms, when the text was last changed by hand; NULL: never
  source      TEXT NOT NULL DEFAULT '',  -- voice | typed | live (a spoken conversation) | browser (typed in the extension's window)
  url         TEXT NOT NULL DEFAULT '',  -- the page that was open; '': none
  title       TEXT NOT NULL DEFAULT '',
  host        TEXT NOT NULL DEFAULT '',
  quote       TEXT NOT NULL DEFAULT '',  -- the page's words at the place
  lines       TEXT NOT NULL DEFAULT '[]',-- what stands around them (JSON)
  marked      INTEGER NOT NULL DEFAULT 0,-- 1: the person had selected the quote themselves
  heading     TEXT NOT NULL DEFAULT '',  -- the heading above the place
  second      INTEGER,                   -- of a video
  pdf_page    INTEGER,                   -- of a PDF
  app         TEXT NOT NULL DEFAULT '',  -- without a page: the program in front
  window      TEXT NOT NULL DEFAULT ''   -- ... and the title of its window
);
CREATE INDEX IF NOT EXISTS notes_at ON notes(at);
CREATE INDEX IF NOT EXISTS notes_url ON notes(url) WHERE url <> '';
"""


def _words(text) -> list:
    return rw.tokens(rw.fold(rw.composed(text or "")))


class Notes:
    """The part of RecallStore that keeps notes. Uses its _read, _write, _empty_wal and lock."""

    _note_words = None          # {id: (changed_at, words of the note, words of its page)}; memory only
    on_notes = None             # called without arguments after notes were added or deleted (the extension's signs)

    # ------------------------------------------------------------------ writing
    def add_note(self, text, url="", title="", at=None, quote="", source="voice", lines=(), marked=False, heading="", second=None,
                 pdf_page=None, app="", window="") -> dict:
        """Keeps a thought; returns it as notes() lists it. ValueError for one without a word."""
        text = clean(str(text or "").strip())[:MOST]
        if not re.search(r"\w", text):
            raise ValueError("a note without a word")
        url = settled(str(url or "").strip())
        if not is_http(url):
            url = ""

        def line(v, most):
            return clean(" ".join(str(v or "").split()))[:most]

        def whole(v):
            return as_int(v) if as_int(v) is not None and as_int(v) >= 0 else None
        row = {"text": text, "at": as_int(at) or now_ms(), "changed_at": None, "source": line(source, 20), "url": url[:8192],
               "title": line(title, 1000), "host": host_of(url), "quote": line(quote, QUOTE) if url else "",
               "lines": json.dumps([line(x, LINE) for x in list(lines or ())[:LINES] if line(x, LINE)] if url else []),
               "marked": int(bool(marked) and bool(url)), "heading": line(heading, 300) if url else "", "second": whole(second) if url else None,
               "pdf_page": whole(pdf_page) if url else None, "app": line(app, 200), "window": line(window, 500) if not url else ""}
        with self._write() as c:
            n = c.execute(f"INSERT INTO notes ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
                          [row[k] for k in FIELDS]).lastrowid
        core.log.info("recall: a note was kept (%s)", "on a page" if url else "without a page")
        self._notes_are_others()
        return self.note(n)

    def change_note(self, note, text) -> dict:
        """Another text for a note; the place stays. {} when there is no such note, ValueError without a word."""
        text = clean(str(text or "").strip())[:MOST]
        if not re.search(r"\w", text):
            raise ValueError("a note without a word")
        with self._gone_for_good():
            with self._write() as c:
                c.execute("UPDATE notes SET text = ?, changed_at = ? WHERE id = ? AND text <> ?", (text, now_ms(), int(note), text))
        return self.note(note)

    def delete_note(self, note) -> int:
        """Deletes one note, or several (a list of ids); how many there were."""
        ids = [int(n) for n in (note if isinstance(note, (list, tuple, set)) else [note])]
        n = 0
        with self._gone_for_good():
            with self._write() as c:
                for i in ids:
                    n += c.execute("DELETE FROM notes WHERE id = ?", (i,)).rowcount
        if n:
            self._notes_are_others()
        return n

    def forget_notes(self, host="", since=None, until=None) -> int:
        """Deletes the notes of a site or a time; without either, all of them."""
        cond, args = self._of(host, since, until)
        with self._gone_for_good():
            with self._write() as c:
                n = c.execute(f"DELETE FROM notes WHERE {cond}", args).rowcount
        if n:
            self._notes_are_others()
        return n

    def _notes_are_others(self):
        if self.on_notes is not None:
            try:
                self.on_notes()
            except Exception:
                core.log.exception("recall: on_notes failed")

    @staticmethod
    def _of(host, since, until):
        cond, args = ["1"], []
        if host and host.strip():
            part, args = host_condition(host, "host")
            cond.append(part)
        for edge, sign in ((since, ">="), (until, "<")):
            if edge is not None:
                cond.append(f"at {sign} ?")
                args.append(int(edge))
        return " AND ".join(cond), args

    @contextlib.contextmanager
    def _gone_for_good(self):
        """What is deleted or written over in here is overwritten in the file, not only unlinked."""
        with self.lock:
            if not self._closed:
                self._writer_again()
                self.w.execute("PRAGMA secure_delete=ON")
            try:
                yield
            finally:
                if self.w is not None:
                    self.w.execute("PRAGMA secure_delete=OFF")
                    self._empty_wal()       # a reader in the way: the next batches do it

    # ------------------------------------------------------------------ reading
    @staticmethod
    def _note(r) -> dict:
        out = {k: r[k] for k in ("id", *FIELDS)}
        try:
            out["lines"] = [x for x in json.loads(r["lines"]) if isinstance(x, str)]
        except ValueError:
            out["lines"] = []
        out["marked"] = bool(r["marked"])
        return out

    def note(self, note) -> dict:
        with self._read() as con:
            r = con.execute("SELECT * FROM notes WHERE id = ?", (int(note),)).fetchone()
        return self._note(r) if r else {}

    def notes(self, q="", url="", host="", since=None, until=None, limit=200, least=0.34) -> list:
        """The notes, the newest first; with words (q) those that fit them best first, each with a "score" from 0 to 1. The words
        may stand in the note or in the title, the heading or the place of its page. url: only the notes on this page, whatever
        its address carries besides. host: this site and what is below it. since, until: ms. least: how much of the words has
        to be there."""
        cond, args = self._of(host, since, until)
        if url:
            cond += " AND url <> ''"
        with self._read() as con:
            rows = [self._note(r) for r in con.execute(f"SELECT * FROM notes WHERE {cond} ORDER BY at DESC, id DESC", args)]
        if url:
            want = page_key(url)
            rows = [r for r in rows if page_key(r["url"]) == want]
        if q and q.strip():
            rows = self._weigh_notes(q, rows, least)
        return rows[:max(1, int(limit))]

    def _weigh_notes(self, q, rows, least):
        known = self._note_words or {}
        now = {}
        for r in rows:
            had = known.get(r["id"])
            if had is None or had[0] != r["changed_at"]:
                had = (r["changed_at"], frozenset(_words(r["text"])), frozenset(_words(" ".join(
                    [r["title"], r["heading"], r["quote"], site_words(r["host"]), r["app"], r["window"]]))))
            now[r["id"]] = had
        self._note_words = {**known, **now}
        groups = rw.parse(q)
        rw.widen(groups, rw.Vocabulary(sorted({w for _, own, page in now.values() for w in own | page if rw.Vocabulary.worth(w)})))
        total = sum(g.weight for g in groups) or 1.0
        for r in rows:
            _, own, page = now[r["id"]]
            score = 0.0
            for g in groups:
                forms = {**{p[0]: w for p, w in g.phrases.items() if p}, **g.terms}
                mine = max((w for t, w in forms.items() if t in own), default=0.0)
                there = max((w for t, w in forms.items() if t in page), default=0.0)
                score += g.weight * max(mine, 0.8 * there)
            r["score"] = round(score / total, 4)
        return sorted((r for r in rows if r["score"] >= least), key=lambda r: (-r["score"], -r["at"]))

    def note_covers(self, q, note) -> float:
        """How much of the words (0 to 1) stands in the note itself, without its page: does it speak of this, or was it only made there?"""
        n = self.note(note)
        rows = self._weigh_notes(q, [{**n, "title": "", "heading": "", "quote": "", "host": "", "app": "", "window": "", "id": -int(note), "changed_at": time.monotonic()}],
                                 0.0) if n else []
        self._note_words.pop(-int(note), None) if self._note_words else None
        return rows[0]["score"] if rows else 0.0

    def note_counts(self) -> dict:
        """{address: how many notes} of every page that has some (for the sign the extension shows there)."""
        with self._read() as con:
            return {r[0]: r[1] for r in con.execute("SELECT url, COUNT(*) FROM notes WHERE url <> '' GROUP BY url ORDER BY MAX(at) DESC")}

    def count_notes(self, host="", since=None, until=None) -> int:
        cond, args = self._of(host, since, until)
        with self._read() as con:
            return con.execute(f"SELECT COUNT(*) FROM notes WHERE {cond}", args).fetchone()[0]

    # ------------------------------------------------------------------ taking them out
    def export_notes(self, form="markdown") -> str:
        """All notes as one text, the oldest first: "markdown" (by page, to read or to put into another program), "json" (everything
        that is known of each), "text"."""
        if form not in FORMATS:
            raise ValueError(form)
        with self._read() as con:
            rows = [self._note(r) for r in con.execute("SELECT * FROM notes ORDER BY at, id")]
        if form == "json":
            return json.dumps(rows, ensure_ascii=False, indent=1)
        out, last = [], None
        for r in rows:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["at"] / 1000))
            page = page_key(r["url"]) or r["window"] or r["app"]
            if page != last:
                last = page
                name = r["title"] or r["window"] or r["app"] or r["url"] or tr("Without a page")
                if form == "markdown":
                    out.append(f"\n## {_plain_line(name)}\n" + (f"<{r['url']}>\n" if r["url"] else ""))
                else:
                    out.append(f"\n{name}" + (f"\n{r['url']}" if r["url"] else ""))
            text = r["text"].replace("\n", "\n  ")
            out.append(f"- {when}: {text}" if form == "markdown" else f"  {when}: {text}")
            if r["quote"] and r["marked"]:
                out.append(f"  > {_plain_line(r['quote'])}" if form == "markdown" else f"      “{r['quote']}”")
        return "\n".join(out).strip() + "\n" if out else ""


def _plain_line(text) -> str:
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", " ".join(text.split()))


def make(con):
    """The table, in a file that may be from before there were notes."""
    con.executescript(SCHEMA)
