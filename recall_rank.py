"""Which of the texts Recall kept answers a question best (recall_store.search).

The full-text index only says which texts hold which words. Ranked by it
alone, a menu entry of one word would come first, on every page of a site.
Here a text counts by how much of the question it answers: the words in it,
and with less weight what stands right beside it on the page, in the page's
title and in the name of the site (a paragraph rarely repeats its headline,
and "bei heise" stands on no page of heise). Rare words count more than
common ones. Then: words close together, a passage before a line of two
words, a line that repeats on page after page last, what was on the screen
before what was only loaded, and between equals the newer.

The numbers below were set by measuring on real pages (tests/test_recall_store.py
keeps what must hold).
"""
import math
import time

import numpy as np

import recall_words as rw
from recall_words import HAS, STRONG

PER_WORD = 8000             # texts taken per word (the newest); a word in more of them says little by itself
READ, ROUNDS = 1200, 6      # texts read at a time, and how often when all of them are the same menu line
WEIGH = 260                 # different texts looked at word by word
NEAR = 14                   # rows before and after a text that count as standing beside it
SNIPPET = 30                # words

BESIDE = 0.5                    # what a word counts that stands beside the text
IN_TITLE, NEAR_TITLE = 0.7, 0.5 # ... or in the page's title, itself or as a part of another word


def length_factor(n):
    """n words: a line of one or two is a label, a passage says something."""
    if n >= 8:
        return 1.0 if n <= 150 else 0.97 if n <= 600 else 0.93
    return (0.5, 0.6, 0.68, 0.76, 0.84, 0.9, 0.95, 0.97)[n]


def repeat_factor(places, n, linked):
    """The same words at so many addresses of a site: a menu, a footer, a cookie notice. A post with a link of
    its own may be shown in many places and is still a post."""
    if linked or places < 3:
        return 1.0
    if n < 12:
        return 0.55 if places < 8 else 0.4
    return 0.75 if places < 8 else 0.6


class _Text:
    """One text, word by word: how much of each group it holds and where."""

    def __init__(self, text, words, lookup, phrases, groups):
        self.text, self.words, self.n = text, words, len(words)
        weights = [0.0] * groups
        self.at = []            # (place, group, weight) of every word that counts
        for i, word in enumerate(words):
            if word in lookup:
                for g, w in lookup[word]:
                    self.at.append((i, g, w))
                    if w > weights[g]:
                        weights[g] = w
            if word in phrases:
                for phrase, g, w in phrases[word]:
                    if tuple(words[i:i + len(phrase)]) == phrase:
                        self.at += [(i + k, g, w) for k in range(len(phrase))]
                        if w > weights[g]:
                            weights[g] = w
        self.weights = np.array(weights, np.float32)
        self.window = self._window()

    def _window(self):
        """In how many words the text holds each group at least once (its own best form or nearly)."""
        need = {g for g in range(len(self.weights)) if self.weights[g] >= HAS}
        if len(need) < 2:
            return len(need)
        at = sorted((i, g) for i, g, w in self.at if g in need and w >= 0.6 * self.weights[g])
        have, left, best = {}, 0, self.n
        for i, g in at:
            have[g] = have.get(g, 0) + 1
            while len(have) == len(need):
                best = min(best, i - at[left][0] + 1)
                h = at[left][1]
                have[h] -= 1
                if not have[h]:
                    del have[h]
                left += 1
        return max(best, len(need))

    def snippet(self):
        """The part with the most of the question as [{"t", "m"}], m: one of its words."""
        text = rw.composed(self.text)
        spans = [m.span() for m in rw.WORD.finditer(rw.fold(text))]
        if not spans:
            return [{"t": text[:300], "m": False}]
        weight_at = {}
        for i, g, w in self.at:
            weight_at.setdefault(i, {})[g] = w
        best, first = (-1.0, 0), 0
        for start in sorted(weight_at):
            got = {}
            for i in range(start, min(start + SNIPPET, len(spans))):
                for g, w in weight_at.get(i, {}).items():
                    got[g] = max(got.get(g, 0), w)
            value = sum(got.values())
            if value > best[0] + 1e-6:
                best = (value, start)
        start = best[1]
        inside = [i for i in weight_at if start <= i < start + SNIPPET]
        used = (max(inside) - start + 1) if inside else 0
        start = max(0, start - max(3, (SNIPPET - used) // 2))
        end = min(len(spans), start + SNIPPET)
        start = max(0, end - SNIPPET)
        # from the beginning of the sentence when it is near
        for back in range(start, max(-1, start - 8), -1):
            if back == 0 or text[spans[back - 1][1]:spans[back][0]].strip()[:1] in (".", "!", "?", ":", "…"):
                first = back
                break
        else:
            first = start
        parts, at = [], 0 if first == 0 else spans[first][0]
        if first:
            parts.append({"t": "…", "m": False})
        for i in range(first, end):
            if i in weight_at:
                a, b = spans[i]
                if a > at:
                    parts.append({"t": text[at:a], "m": False})
                parts.append({"t": text[a:b], "m": True})
                at = b
        stop = len(text) if end == len(spans) else spans[end - 1][1]
        if stop > at:
            parts.append({"t": text[at:stop], "m": False})
        if end < len(spans):
            parts.append({"t": "…", "m": False})
        return parts


class Ranking:
    """con: a reader's connection. groups: recall_words groups, widened. cond, args: an SQL condition on
    blocks b (JOIN-free) the texts have to meet, "" for none. After run(): best (how much of the question the
    best text answers, 0 to 1), met (the groups found anywhere), lacking (the groups the best text lacks)."""

    def __init__(self, con, groups, cond="", args=()):
        self.con, self.groups, self.cond, self.args = con, groups, cond, list(args)
        self.cur = con.cursor()
        self.cur.row_factory = None
        self.total = self.cur.execute("SELECT COALESCE(MAX(id), 1) FROM blocks").fetchone()[0]
        self.best, self.met, self.lacking, self.cover = 0.0, set(), list(groups), {}
        self._read, self._words, self._visits = {}, {}, {}      # kept for a second run() with more forms

    # -- from the index
    def _ids(self, expression):
        if not expression:
            return np.empty(0, np.int64)
        if self.cond:
            sql = f"""SELECT b.id FROM blocks_fts CROSS JOIN blocks b ON b.id = blocks_fts.rowid
                      WHERE blocks_fts MATCH ? AND {self.cond} ORDER BY blocks_fts.rowid DESC LIMIT ?"""
        else:
            sql = "SELECT rowid FROM blocks_fts WHERE blocks_fts MATCH ? ORDER BY rowid DESC LIMIT ?"
        rows = self.cur.execute(sql, (expression, *self.args, PER_WORD)).fetchall()
        return np.array(rows, np.int64).ravel()[::-1]

    def _titles(self, column, expression):
        if not expression:
            return frozenset()
        return frozenset(r[0] for r in self.cur.execute(
            "SELECT rowid FROM titles_fts WHERE titles_fts MATCH ? ORDER BY rowid DESC LIMIT 20000",
            (f"{column} : ({expression})",)))

    def _look_up(self):
        groups, n = self.groups, len(self.groups)
        strong = [g.expression(STRONG) for g in groups]
        weak = [g.expression(HAS, STRONG) for g in groups]
        found = [(self._ids(s), self._ids(w), self._ids(g.expression(0, HAS))) for g, s, w in zip(groups, strong, weak)]
        # a word in very many texts was cut off: of those, the ones that also hold a rarer word
        cut = [len(s) >= PER_WORD for s, _, _ in found]
        for i in range(n):
            if cut[i]:
                others = [strong[j] for j in range(n) if j != i and strong[j] and (not cut[j] or all(cut)) and len(found[j][0])]
                if others:
                    both = self._ids(f"({strong[i]}) AND ({' OR '.join(others)})")
                    found[i] = (np.union1d(found[i][0], both), *found[i][1:])
        self.importance = np.zeros(n, np.float32)
        for i, (s, w, _) in enumerate(found):
            count = len(s) + len(w) * 0.5
            if cut[i]:
                count = PER_WORD * self.total / max(1, self.total - int(s[-PER_WORD]) + 1)
            count = min(count, self.total)
            self.importance[i] = groups[i].weight * (0.7 + math.log(1 + (self.total - count + 0.5) / (count + 0.5)))
        self.importance /= max(1e-6, float(self.importance.sum()))
        self.in_title = [self._titles("title", s) for s in strong]
        self.near_title = [self._titles("title", w) if g.weight >= 1 else frozenset() for g, w in zip(groups, weak)]
        self.in_site = [self._titles("site", " OR ".join(x for x in (s, w) if x)) if g.weight >= 1 else frozenset()
                        for g, s, w in zip(groups, strong, weak)]
        self.met = {g for i, g in enumerate(groups)
                    if any(map(len, found[i])) or self.in_title[i] or self.near_title[i]
                    or self.in_site[i]}
        return found

    # -- weighing
    def run(self):
        """The texts found, as dicts with the columns of blocks and pages, "time", "rank" (less is better) and
        "snippet" (a function)."""
        groups, n = self.groups, len(self.groups)
        found = self._look_up()
        self.any = [np.union1d(s, w) for s, w, _ in found]
        ids = np.unique(np.concatenate([a for three in found for a in three]))
        own = np.zeros((len(ids), n), np.float32)
        for i, (s, w, part) in enumerate(found):
            own[np.searchsorted(ids, part), i] = 0.35
            own[np.searchsorted(ids, w), i] = 0.55
            own[np.searchsorted(ids, s), i] = 1.0
        beside = np.zeros_like(own)
        if n > 1:
            for i, a in enumerate(self.any):
                if len(a):
                    beside[:, i] = np.where(self._nearest(a, ids)[1] <= NEAR, BESIDE, 0)
        rough = own @ self.importance * 0.5 + np.maximum(own, beside) @ self.importance * 0.5
        order = np.lexsort((-ids, -rough))
        lookup, phrases = {}, {}
        for i, g in enumerate(groups):
            for term, w in g.terms.items():
                lookup.setdefault(term, []).append((i, w))
            for phrase, w in g.phrases.items():
                phrases.setdefault(phrase[0], []).append((phrase, i, w))

        def weigh(text):
            words = self._words.get(text)
            if words is None:
                words = self._words[text] = rw.tokens(rw.fold(rw.composed(text)))
            return _Text(text, words, lookup, phrases, n)
        rows, texts = [], set()
        for k in range(ROUNDS):
            part = order[k * READ:(k + 1) * READ]
            if not len(part):
                break
            got = self._rows(ids[part].tolist())
            rows += got
            texts.update(r["text"] for r in got)
            if len(texts) >= 150:
                break           # else: one menu line on page after page, and the passage may be behind them
        rough_of = dict(zip(ids[order[:len(rows) + READ]].tolist(), rough[order[:len(rows) + READ]].tolist()))
        rows += self._by_title(rows)
        if not rows:
            self.best, self.lacking = 0.0, list(groups)
            return []
        places, about = {}, {}
        for r in rows:
            places.setdefault((r["host"], r["text"]), set()).add(r["address"])
            about.setdefault((r["page_id"], r["address"]), set()).add(r["text"])
        now, by_title = time.time() * 1000, {}

        def quick(r):
            words = r["text"].count(" ") + 1
            if r["nr"] not in by_title:
                by_title[r["nr"]] = float(self._with_title(r, np.zeros(n, np.float32)) @ self.importance) * 0.5
            return ((rough_of.get(r["id"], 0.0) + by_title[r["nr"]]) * length_factor(words)
                    * repeat_factor(len(places[(r["host"], r["text"])]), words, r["link"] is not None))
        for r in rows:
            r["quick"] = quick(r)
        rows.sort(key=lambda r: -r["quick"])
        chosen, looked_at = {}, []
        for r in rows:
            if r["text"] in chosen or len(chosen) < WEIGH:
                if r["text"] not in chosen:
                    chosen[r["text"]] = weigh(r["text"])
                looked_at.append(r)
        near = self._beside(looked_at, chosen) if n > 1 else {}
        for r in rows:
            t = chosen.get(r["text"])
            if t is None:
                r["rank"], r["snippet"] = -0.5 * r["quick"], (lambda x=r["text"]: weigh(x).snippet())
                continue
            r["snippet"] = t.snippet
            mine = t.weights.copy()
            for i, g in enumerate(groups):
                if r["nr"] in self.in_site[i]:
                    mine[i] = 1.0               # "bei heise": the page is there, whatever it says
                elif g.place and self.in_site[i]:
                    mine[i] *= 0.5
            around = self._with_title(r, np.maximum(mine, near.get(r["id"], 0)))
            self.cover[r["id"]] = around
            score = 0.5 * float(mine @ self.importance) + 0.5 * float(around @ self.importance)
            r["answers"] = float(around @ self.importance)
            held = int((t.weights >= HAS).sum())
            if held > 1:
                score *= 1 + 0.12 * held / t.window if t.window <= 40 else 0.86 + 0.14 * 40 / t.window
            score *= max(0.9, length_factor(t.n)) if r["typed"] else length_factor(t.n)
            score *= repeat_factor(len(places[(r["host"], r["text"])]), t.n, r["link"] is not None)
            score *= 1.0 if r["seen"] else 0.93
            score += 0.03 * min(1.0, math.log2(len(about[(r["page_id"], r["address"])])) / 5)
            score += 0.02 * math.exp(-max(0.0, now - r["time"]) / (45 * 86400000))
            r["rank"] = -score
        # a text that only has the "seen" or "article" of the question answers nothing
        named = [i for i, g in enumerate(groups) if g.weight >= 1]
        if named:
            rows = [r for r in rows if r["id"] not in self.cover or any(self.cover[r["id"]][i] >= 0.2 for i in named)]
            looked_at = [r for r in looked_at if r["id"] in self.cover and any(self.cover[r["id"]][i] >= 0.2 for i in named)]
            if not looked_at:
                self.best, self.lacking = 0.0, list(groups)
                return []
        top = min(looked_at, key=lambda r: r["rank"])
        self.best = top["answers"]
        self.lacking = [g for i, g in enumerate(groups) if self.cover[top["id"]][i] < HAS]
        return rows

    @staticmethod
    def _nearest(a, ids):
        """Of the sorted a, the element nearest to each id but not itself, and how far it is."""
        far = 1 << 40
        at = np.searchsorted(a, ids)
        padded = np.concatenate(([-far], a, [far, far]))
        left = padded[at]
        here = padded[at + 1]
        right = np.where(here == ids, padded[at + 2], here)
        closer = ids - left <= right - ids
        return np.where(closer, left, right), np.where(closer, ids - left, right - ids)

    def _rows(self, ids):
        """The rows with these ids, each read once."""
        new = [i for i in ids if i not in self._read]
        for r in self.con.execute(f"""
                SELECT b.id, b.page_id, b.text, b.link, b.link_kind, b.seen, b.seen_at, b.loaded_at, b.first_at, b.changed_at,
                       b.at, b.frame, b.typed, b.field_label, b.category, p.url AS page_url, p.title, p.host
                FROM blocks b JOIN pages p ON p.id = b.page_id WHERE b.id IN ({",".join("?" * len(new))})""", new):
            r = dict(r)
            r["time"] = r["seen_at"] or r["loaded_at"] or r["first_at"]
            r["address"] = r["at"] or r["page_url"]
            r["nr"] = self._visit(r)
            self._read[r["id"]] = r
        return [self._read[i] for i in ids if i in self._read]

    def _visit(self, r):
        key = (r["page_id"], r["address"])
        if key not in self._visits:
            row = self.cur.execute("SELECT nr FROM visits WHERE page_id = ? AND at = ?", key).fetchone()
            self._visits[key] = row[0] if row else None
        return self._visits[key]

    def _with_title(self, r, weights):
        for i in range(len(weights)):
            if r["nr"] in self.in_site[i]:
                weights[i] = 1.0
            elif weights[i] < IN_TITLE and r["nr"] in self.in_title[i]:
                weights[i] = IN_TITLE
            elif weights[i] < NEAR_TITLE and r["nr"] in self.near_title[i]:
                weights[i] = NEAR_TITLE
        return weights

    def _beside(self, rows, chosen):
        """{row id: weights of what stands beside it}: the nearest rows with the words it lacks, if they are of
        the same page (rows are stored as the page was read, so neighbours are neighbours)."""
        n = len(self.groups)
        want = {}
        ids = np.array([r["id"] for r in rows], np.int64)
        lacks = np.array([chosen[r["text"]].weights < HAS for r in rows])
        for i, a in enumerate(self.any):
            if not len(a):
                continue
            who, dist = self._nearest(a, ids)
            for k in np.nonzero((dist <= NEAR) & lacks[:, i])[0]:
                want.setdefault(int(who[k]), []).append((k, i))
        if not want:
            return {}
        page_of = {r["id"]: r["page_id"] for r in rows}
        missing = [x for x in want if x not in page_of]
        for at in range(0, len(missing), 5000):
            part = missing[at:at + 5000]
            page_of.update(self.cur.execute(f"SELECT id, page_id FROM blocks WHERE id IN ({','.join('?' * len(part))})", part))
        out = {}
        for other, wanted in want.items():
            for k, i in wanted:
                if page_of.get(other) == rows[k]["page_id"]:
                    out.setdefault(rows[k]["id"], np.zeros(n, np.float32))[i] = BESIDE
        return out

    def _by_title(self, rows):
        """Pages whose title and site answer the question better than any text of them that was found: their
        first real passage stands for them."""
        score = {}
        for i in range(len(self.groups)):
            for nr in self.in_site[i]:
                score[nr] = score.get(nr, 0) + float(self.importance[i])
            for nr in self.in_title[i] - self.in_site[i]:
                score[nr] = score.get(nr, 0) + float(self.importance[i]) * IN_TITLE
            for nr in self.near_title[i] - self.in_title[i] - self.in_site[i]:
                score[nr] = score.get(nr, 0) + float(self.importance[i]) * NEAR_TITLE
        good = sorted((nr for nr, s in score.items() if s >= 0.45), key=lambda nr: (-score[nr], -nr))[:12]
        if not good:
            return []
        have = {r["nr"] for r in rows}
        out = []
        for nr, page_id, at in self.cur.execute(
                f"SELECT nr, page_id, at FROM visits WHERE nr IN ({','.join('?' * len(good))})", good).fetchall():
            if nr in have:
                continue
            cond = f"AND {self.cond}" if self.cond else ""
            ids = [r[0] for r in self.cur.execute(f"""
                SELECT b.id FROM blocks b JOIN pages p ON p.id = b.page_id
                WHERE b.page_id = ? AND COALESCE(b.at, p.url) = ? AND b.frame IS NULL {cond}
                ORDER BY length(b.text) < 50, b.seen = 0, b.ord LIMIT 1""", (page_id, at, *self.args))]
            out += self._rows(ids) if ids else []
        return out

    # -- about one hit
    def found(self, block):
        """The words of the question this text answers, by itself or by what is around it."""
        v = self.cover.get(block)
        return [] if v is None else [g.word for i, g in enumerate(self.groups) if v[i] >= HAS]

    def complete(self, block):
        v = self.cover.get(block)
        return v is not None and all(v[i] >= HAS for i, g in enumerate(self.groups) if g.weight >= 1)
