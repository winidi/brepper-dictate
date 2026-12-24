"""A table is gone through row by row by the program. The model only says what is asked for: which column, which rows.

    tables(text)                 the tables in the text of a page (its rows stand there as "| Bremen | paid | 12,50 €")
    described(table)             for the model: the columns with what stands in them
    answer(tables, plan, lang)   -> Found, or None when the plan does not fit any of them

plan: {"do": "count" | "add" | "average" | "share" | "most" | "least", "column": "Hours",
       "where": [{"column": "Status", "how": "is" | "is not" | "contains" | "more than" | "less than", "value": "paid"}]}
"""
import re
from dataclasses import dataclass, field

import reckon

HOWS = ("is", "is not", "contains", "more than", "at least", "less than", "at most")
_BIG = re.compile(r"-?\d[\d.,\u202f\u00a0']*\d|-?\d")


@dataclass
class Table:
    head: list
    rows: list
    page: str = ""


@dataclass
class Found:
    n: object                   # an int, or a reckon.Value
    rows: list                  # those that count
    of: int = 0                 # share: of how many
    unit: str = ""


def _fold(s) -> str:
    return re.sub(r"\W+", " ", str(s).lower()).strip()


def tables(text, page="") -> list:
    out, block = [], []
    for ln in [*(text or "").splitlines(), ""]:
        if ln.lstrip().startswith("|"):
            block.append([c.strip() for c in ln.strip()[1:].split("|")])
            continue
        if block and ln.strip():
            out += _table(block, page)
            block = []
    out += _table(block, page) if block else []
    return out or _listed(text, page)


_BESIDE = re.compile(r"\s+[·•|]\s+")


def _listed(text, page) -> list:
    """A list whose lines are all made alike: "- Ahlers KG · Verden · 14 days"."""
    out, block = [], []
    for ln in [*(ln for ln in (text or "").splitlines() if ln.strip()), ""]:
        cells = [c.strip() for c in _BESIDE.split(re.sub(r"^\s*[-•*]\s+", "", ln))]
        if len(cells) > 1 and (not block or abs(len(cells) - len(block[-1])) < 2):
            block.append(cells)
            continue
        if len(block) >= 5:
            out += _table(block, page, headed=False)
        block = [cells] if len(cells) > 1 else []
    return out


def _table(block, page, headed=True) -> list:
    while block and all(len(r) > 1 and not r[-1] for r in block):           # "| a | b |": nothing stands behind the last line
        block = [r[:-1] for r in block]
    if not block:
        return []
    wide = max(n for n in set(map(len, block)) if [len(r) for r in block].count(n) >= 0.05 * len(block))
    rows = [(r + [""] * wide)[:wide] for r in block]            # a row without a phone number is a row all the same: none is left out
    if len(rows) < 2 or wide < 2:
        return []
    if headed and len(rows) > 2 and (sheet := [c for c in rows[0] if c]) == [chr(65 + i) for i in range(len(sheet))] and len(sheet) > 1:       # A, B, C … over a spreadsheet: its own head comes below
        rows = [r for r in rows[1:] if any(r[1:] if re.fullmatch(r"\d+", r[0]) else r)]           # (and its empty lines)
        if len(rows) < 2:
            return []
        full = [i for i in range(wide) if any(r[i] for r in rows)]
        rows, wide = [[r[i] for i in full] for r in rows], len(full)
        numbered = all(re.fullmatch(r"\d+", r[0]) for r in rows)
        if numbered and any(rows[0][1:]):
            rows[0] = ["row", *rows[0][1:]]
    first, rest = rows[0], rows[1:]
    figures = [i for i in range(wide) if sum(bool(_BIG.search(r[i])) for r in rest) > len(rest) * 0.6]
    head = headed and not any(_BIG.search(first[i]) for i in figures) and all(first[i] not in {r[i] for r in rest} for i in range(wide)) and any(first)
    return [Table(first if head else [f"column {i}" for i in range(1, wide + 1)], rest if head else rows, page)]


def _column(table, name):
    """The number of the column with that name; None when there is none."""
    want = _fold(name)
    if not want:
        return None
    heads = [_fold(h) for h in table.head]
    for test in (lambda h: h == want, lambda h: h and (h in want or want in h), lambda h: any(a[:5] == b[:5] and len(a) > 3 for a in h.split() for b in want.split())):
        hits = [i for i, h in enumerate(heads) if test(h)]
        if len(hits) == 1:
            return hits[0]
    return None


def described(table) -> str:
    out = []
    for i, name in enumerate(table.head):
        seen = list(dict.fromkeys(r[i] for r in table.rows if r[i]))
        out.append(f'"{name}": ' + (", ".join(seen) if len(seen) <= 12 else ", ".join(seen[:4]) + f", … ({len(seen)} different ones)"))
    return f"A table with {len(table.rows)} rows. Its columns and what stands in them:\n" + "\n".join(out)


def _value(cell, lang):
    m = re.fullmatch(r"(-?)(\d{1,3}):(\d\d)(?::\d\d)?\s*(?:h|std\.?|stunden|uhr)?", cell.strip(), re.I)
    if m:
        return reckon.Value(reckon.Decimal(int(m[2]) * 60 + int(m[3])) * (-1 if m[1] else 1), "span")
    m = _BIG.search(cell)
    if not m:
        return None
    word = m[0]
    sign = -1 if word.startswith("-") or re.match(r"\s*[−–-]\s*[€$£]?\s*\d", cell) else 1
    try:
        return reckon.Value(sign * reckon.number(word.lstrip("-"), lang), money=bool(re.search(r"[.,]\d\d$", word)) and re.search(r"[€$£]|\b(?:eur|usd|euro)\b", cell, re.I) is not None)
    except reckon.Wrong:
        return None


def _fits(row, wish, table, lang):
    """True, False, or None when the wish cannot be read."""
    how, value = wish.get("how") or "is", str(wish.get("value") or "").strip()
    at = _column(table, wish.get("column"))
    if how in ("more than", "at least", "less than", "at most"):
        if at is None:
            return None
        a, b = _value(row[at], lang), _value(value, lang)
        if b is None:
            return None
        return a is not None and {"more than": a.n > b.n, "at least": a.n >= b.n, "less than": a.n < b.n, "at most": a.n <= b.n}[how]
    want = _fold(value)
    if not want:
        return None
    cells = [_fold(row[at])] if at is not None else [_fold(c) for c in row]
    if how == "contains":
        return any(want in c for c in cells)
    same = any(c == want for c in cells)
    words = any(re.search(rf"(?<!\w){re.escape(want)}(?!\w)", c) for c in cells)
    if how == "is not":
        return not (same or words)
    return same or words


def lang_of(rows, lang) -> str:
    """How the figures of the table are written, whatever the language of the page: "$1,249.50", "1.249,50 €"."""
    text = " ".join(" ".join(r) for r in rows)
    comma, point = len(re.findall(r"\d,\d\d(?!\d)", text)), len(re.findall(r"\d\.\d\d(?!\d)", text))
    return lang if comma == point else "de" if comma > point else "en"


def answer(found, plan, lang="de"):
    do, wishes = plan.get("do"), [w for w in plan.get("where") or [] if isinstance(w, dict) and str(w.get("value") or "").strip()]
    fitting = []
    for t in found:
        if (all(_column(t, w.get("column")) is not None or w.get("how", "is") in ("is", "is not", "contains") for w in wishes)
                and (do in ("count", "share") or _column(t, plan.get("column")) is not None)):
            fitting.append(t)
    if not fitting:
        return None
    fitting = [t for t in fitting if t.head == fitting[0].head]             # the same table over several pages
    every, rows = [], []
    for t in fitting:
        how = lang_of(t.rows, lang)
        for r in t.rows:
            if any(re.fullmatch(r"(?:summe|gesamt\w*|insgesamt|total|sum|zwischensumme|subtotal)\b.*", _fold(c)) for c in r):
                continue                        # the line with its total is no entry
            fits = {}                           # column and kind of wish -> whether it is met; "bread" or "milk" in one column: any of them
            for w in wishes:
                fit = _fits(r, w, t, how)
                if fit is None:
                    return None
                either = w.get("how", "is") in ("is", "contains") and w.get("column")
                fits.setdefault(("any", _fold(w["column"])) if either else ("all", len(fits)), []).append(fit)
            every.append(r)
            if all(any(v) for v in fits.values()):
                rows.append((t, r, how))
    if do == "count":
        return Found(len(rows), [r for _, r, _ in rows])
    if do == "share":
        return Found(len(rows), [r for _, r, _ in rows], of=len(every)) if wishes and every else None
    got = [(r, _value(r[_column(t, plan["column"])], how)) for t, r, how in rows]
    got = [(r, v) for r, v in got if v is not None]
    if not got or len({v.kind for _, v in got}) > 1:
        return None
    t = fitting[0]
    unit = next((u for r, _ in got for u in re.findall(r"[€$£]|\b(?:km/h|km|kg|MB|GB|TB|KB|kWh|min|h|l|m²)\b", r[_column(t, plan["column"])])), "")
    if do in ("most", "least"):
        best = (max if do == "most" else min)(got, key=lambda x: x[1].n)
        return Found(best[1], [r for r, v in got if v.n == best[1].n], unit=unit)
    total = got[0][1]
    for _, v in got[1:]:
        total = reckon._add(total, v, 1)
    if any(v.money for _, v in got):
        total = reckon.Value(total.n, total.kind, True)
    if do == "average":
        total = reckon.Value(total.n / len(got), total.kind, total.money)
    return Found(total, [r for r, _ in got], unit=unit)
