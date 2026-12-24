"""A PDF the person read in the browser, as Recall keeps it.

The browser's own viewer shows its words to no extension, so nothing of a PDF
came into Recall. The extension says when one has been in front long enough to
be read (notes.js), Brepper asks for the file (op `pdf`: from the browser's
cache, with the person's own sign-in, at most 11 MB) and takes the words out
of it here (viewer.pdf_text). The file itself is not kept.

batch() makes of them what the extension sends for a page: passages in their
order, each with the address of the PDF at its page ("…/regeln.pdf#page=12"),
which is where "show" opens it. What was in view nobody can tell in a PDF; only
the first page counts as seen.
"""
import hashlib
import re

MOST_TEXT = 1200000         # characters of one PDF: about 400 full pages
PASSAGE = 900               # a paragraph longer than this is cut at a sentence
LINK = re.compile(r"#page=(\d{1,5})(?:&|$)")

_PAGE = re.compile(r"^\[Page (\d+)\]$", re.M)
_BULLET = re.compile(r"^(?:[•▪■●○\-–—*]|\(?\d{1,3}[.)]|[a-z]\)|§ ?\d+)\s")


def page_of(link) -> int:
    """The page an address of a passage leads to, 0 for none."""
    m = LINK.search(str(link or ""))
    return int(m.group(1)) if m else 0


def _paragraphs(text) -> list:
    """The lines of one PDF page put together again to paragraphs. A PDF knows lines only: a new paragraph begins after an
    empty line, at a bullet or number, and after a line clearly shorter than the others that ends a sentence (or is a
    heading or a row of a table, which stay by themselves)."""
    lines = [" ".join(x.split()) for x in text.split("\n")]
    long = sorted(len(x) for x in lines if x)
    full = long[int(len(long) * 0.75)] if long else 0
    out, now = [], ""

    def end():
        nonlocal now
        if now:
            out.append(now)
        now = ""
    for line in lines:
        if not line:
            end()
            continue
        if now and _BULLET.match(line):
            end()
        if re.search(r"[^\W\d_]-$", now) and re.match(r"[a-zäöüß]", line):
            now = now[:-1] + line                   # a word divided at the end of the line
        else:
            now = f"{now} {line}" if now else line
        if full >= 30 and len(line) < 0.7 * full:   # the last line of a paragraph, a heading, a row
            end()
    end()
    return out


def _cut(text) -> list:
    out = []
    while len(text) > PASSAGE:
        ends = [m.end() for m in re.finditer(r"[.!?;:]\s", text[:PASSAGE])]
        at = ends[-1] if ends and ends[-1] > PASSAGE / 3 else text.rfind(" ", 1, PASSAGE) + 1 or PASSAGE
        out.append(text[:at].strip())
        text = text[at:].strip()
    return [*out, text] if text else out


def passages(text) -> list:
    """(page, passage) of what viewer.pdf_text gives."""
    parts = _PAGE.split(text)
    out = []
    for n, page in zip(parts[1::2], parts[2::2]):
        out += [(int(n), p) for whole in _paragraphs(page.strip()) for p in _cut(whole) if re.search(r"\w", p)]
    return out


def name_of(title, url, text) -> str:
    """What the PDF is called: the title of its tab, unless that is only the name of the file; then its first line with a
    few words."""
    path = url.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1]
    title = " ".join(str(title or "").split())
    if title and title.lower() != path.lower() and not re.search(r"\.(?:pdf|docx?|indd|qxd|tmp)$|^(?:untitled|unbenannt|microsoft word)\b", title, re.I) \
            and "/" not in title:
        return title[:300]
    lines = [p for _, p in passages(text[:6000]) if len(re.findall(r"[^\W\d_]{3,}", p)) >= 2]
    if lines:                       # a licence or a note above the title is a sentence, a title is not
        p = next((p for p in lines[:6] if len(p) <= 120 and p[-1:] not in ".,;:" and p[:1].isupper()), lines[0]) if len(lines[0]) > 120 else lines[0]
        return p if len(p) <= 120 else p[:119].rsplit(" ", 1)[0] + "…"
    return title[:300] or path[:300]


def batch(text, url, sid, title="", started=None, now=None) -> dict:
    """The batch recall_store.ingest takes. url: the address without its "#…"."""
    url = url.split("#")[0]
    blocks = []
    for i, (n, p) in enumerate(passages(text)):
        blocks.append({"id": f"pdf{i}", "text": p, "hash": hashlib.sha256(p.encode("utf-8", "replace")).hexdigest()[:16], "at": url,
                       "link": f"{url}#page={n}", "linkKind": "id", "order": f"{i:07d}", "seen": n == 1, "seenAt": now if n == 1 else None,
                       "loadedAt": now})
    return {"session": {"sid": sid, "url": url, "title": name_of(title, url, text), "startedAt": started}, "blocks": blocks}
