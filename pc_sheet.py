"""Spreadsheet programs: what stands in the cells.

LibreOffice paints its cells and names none of them to other programs, Excel
only those in view. Both hand out the whole sheet when everything is selected
and copied, in some 40 ms. The clipboard gets back what it held, and the cell
that was chosen stays chosen. The text comes out as the table of a web page
does (page_text.js), with the letters over it and the numbers beside it:

    |  | A | B |
    | 1 | Customer | Sales |

so that adding up (reckon_rows.py), looking up and going to a cell
(pc_agent.cell_of) work here as they do there."""
import contextlib
import csv
import io
import re
import time

WAIT_S = 1.5                # a large sheet takes a moment until its text is there
MOST_ROWS = 5000
MOST_COLUMNS = 60
OFFICE = {"soffice", "soffice.bin", "libreoffice"}          # Writer and Impress are the same program
ASKS = re.compile(r"\W*(?:und |and |also |so )?(?:was|wie|welche[rsnm]?|wer|wessen|wo|wann|what|how|which|who|whose|where|when)\b", re.I)
_CALC = re.compile(r"\bCalc\b|\.(?:xls[xmb]?|ods|csv|tsv)\b", re.I)


def is_sheet(w) -> bool:
    exe = (getattr(w, "exe", "") or "").lower()
    return exe in ("excel", "scalc", "et") or exe in OFFICE and _CALC.search(getattr(w, "title", "") or "") is not None


def letters(n) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    out = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def number_of(column) -> int:
    """A -> 0, Z -> 25, AA -> 26."""
    n = 0
    for c in column:
        n = n * 26 + ord(c) - 64
    return n - 1


def as_table(text, marked="") -> str:
    """The copied text as a table with letters and numbers; "" when it is
    none. marked: the cells it was copied from, like B2:C9, when not all."""
    rows = list(csv.reader(io.StringIO((text or "").replace("\r\n", "\n").replace("\0", "")), delimiter="\t"))[:MOST_ROWS]
    while rows and not any(c.strip() for c in rows[-1]):
        rows.pop()
    wide = min(MOST_COLUMNS, max((n for r in rows for n, c in enumerate(r, 1) if c.strip()), default=0))
    if not wide or not marked and len(rows) == 1 and wide == 1:          # one cell, or the words of a field: nothing to be had from that
        return ""
    at = re.match(r"([A-Z]+)(\d+)", marked)
    left, top = (number_of(at[1]), int(at[2])) if at else (0, 1)
    clean = lambda c: " ".join(c.replace("|", "/").split())  # noqa: E731
    line = lambda first, cells: "| " + " | ".join([first, *cells]) + " |"  # noqa: E731
    out = [line("", [letters(left + i) for i in range(wide)])]
    out += [line(str(n), [clean(c) for c in (r + [""] * wide)[:wide]]) for n, r in enumerate(rows, top) if any(c.strip() for c in r)]
    return "\n".join(out + [f"(Only the marked cells {marked}. To see the whole table again, go to a single cell.)"] * bool(marked))


def reach(lines) -> str:
    """Where the table in these lines ends, for the model: it gets only the rows that fit the task, and must not guess at the others."""
    if any(ln.startswith("(Only the marked cells") for ln in lines):
        return ""
    head = next((ln for ln in lines if re.match(r"\|  \| A \|", ln)), "")
    last = next((m[1] for ln in reversed(lines) if (m := re.match(r"\| (\d+) \|", ln))), "")
    if not head or not last:
        return ""
    return f"The whole sheet was read: it is filled from A1 to {head.strip(' |').split(' | ')[-1]}{last}, and row {int(last) + 1} is the first empty one. "


def beside_the_column(said, lines, cell) -> str:
    """A figure is about to go below the table into the wrong column: what the model is told then, else "". The task has to name one
    heading of the sheet and no other ("below the last row of the revenue column"), and the cell has to be below the rows that are filled."""
    from pc_agent import fold
    at = re.fullmatch(r"([A-Z]{1,3})(\d+)", cell or "")
    rows = {m[1]: m[2].split(" | ") for ln in lines if (m := re.match(r"\| ?(\d*) \| (.*) \|$", ln))}
    if not at or "" not in rows or "1" not in rows or any(ln.startswith("(Only the marked cells") for ln in lines):
        return ""
    last = max(int(n) for n in rows if n)
    heads = dict(zip(rows[""], (h.strip() for h in rows["1"])))
    words = fold(said)
    named = [c for c, h in heads.items() if len(fold(h)) > 2 and re.search(rf"\b{re.escape(fold(h))}(?:s?spalte)?\b", words)]
    if len(named) != 1 or named[0] == at[1] or int(at[2]) <= last:
        return ""
    here = f"in the column “{heads[at[1]]}”" if heads.get(at[1]) else "in another column"
    return f"{cell} is {here}. The task names the column “{heads[named[0]]}”: its first empty cell is {named[0]}{last + 1}. Go there first."


def _text_there() -> str:
    import ctypes

    import winclip
    if not winclip._user32.IsClipboardFormatAvailable(winclip.CF_UNICODETEXT):
        return ""
    with winclip._Clipboard():
        handle = winclip._user32.GetClipboardData(winclip.CF_UNICODETEXT)
        ptr = winclip._kernel32.GlobalLock(handle) if handle else None
        if not ptr:
            return ""
        try:
            return ctypes.string_at(ptr, winclip._kernel32.GlobalSize(handle)).decode("utf-16-le", "replace").split("\0", 1)[0]
        finally:
            winclip._kernel32.GlobalUnlock(handle)


def copied(press, everything=True) -> str:
    """The text of the whole sheet in front, or of the cells that are marked
    in it. press(keys) -> did the window take them?"""
    import winclip
    with winclip._lock:
        held = winclip._snapshot()
        text = ""
        winclip._replace([])                                # so that what is there afterwards is new
        try:
            if press("ctrl+a ctrl+a ctrl+c" if everything else "ctrl+c"):         # (in Excel the first one takes only the table around the cell)
                end = time.monotonic() + WAIT_S
                while not text and time.monotonic() < end:
                    with contextlib.suppress(OSError):
                        text = _text_there()
                    if not text:
                        time.sleep(0.01)
        finally:
            no_history = winclip._user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
            winclip._replace([*held, (no_history, b"\0\0\0\0")] if held else [])
            # Esc ends the copying: Excel would else put the whole sheet into the cell with the next Enter. Only when cells were copied:
            # to somebody who writes in a cell it would lose what they wrote. Then only the cell is chosen again (no shift+backspace, for the same reason).
            keys = ["esc"] * ("\t" in text or text.endswith("\n")) + ["right left"] * everything
            if keys:
                press(" ".join(keys))
    return text


def chosen(controls) -> str:
    """The cell chosen in the sheet, as the field above it names it; "" while somebody writes in a field, or where there is no sheet."""
    cell = re.compile(r"[A-Z]{1,3}[1-9]\d{0,6}(?::[A-Z]{1,3}[1-9]\d{0,6})?")
    if any("has the cursor" in c.state and c.role in ("field", "dropdown", "combobox") for c in controls):
        return ""
    return next((c.value for c in controls if c.role == "field" and cell.fullmatch(str(getattr(c, "value", "") or ""))), "")
