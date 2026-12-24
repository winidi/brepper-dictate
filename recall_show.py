"""Opens the page of something Recall found, at the passage itself.

    show(hit, bridge) -> Shown(how, url, text)
    show(of_note(note), bridge)     the page of a note, where the person was

With the Brepper extension connected (bridge: recall_server.Bridge) the
browser opens the page, or takes the tab that shows it already, finds the
passage, scrolls it into view, marks it, and says what came of it:

    exact    the passage is marked, and it was checked that it can be seen
    close    some words have changed since, or only the lines around it are
             left: the nearest passage is marked
    blocked  a cookie notice, a sign-in or a check lies over the page; once
             the person has answered it, the passage is shown by itself
    gone     the page is open, the passage is no longer on it

Without the extension the address is opened in the default browser with a
text fragment (…#:~:text=first words,last words), which Chrome, Edge, Brave
and Safari look for and mark by themselves; nobody can tell whether they
found it, so that is "opened". So are a video, opened at the time of a line
of its transcript, a PDF, opened at its page, and a page without a passage.
"failed" is the rest. Shown.text is always the sentence for the person.

Only http and https addresses are ever opened, whatever stands in the
archive: a page could have put any address there.
"""
import os
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass, field

import core
import recall_pdf
from i18n import tr
from recall_address import settled

SHOW_S = 25                 # so long the browser looks for the passage
ANSWER_S = SHOW_S + 12      # and so long its answer is waited for
MAX_LINK = 1900             # longer addresses are cut by some programs between here and the browser


@dataclass
class Shown:
    how: str                # exact, close, blocked, gone, opened, failed
    url: str = ""
    text: str = ""          # what became of it, in a sentence
    details: dict = field(default_factory=dict)     # what the browser said: why, over, tab, ms


def web_address(url) -> str:
    """The address, fit to be opened, or "" when it is none of the web."""
    url = str(url or "").strip()
    if not url or len(url) > 16000 or re.search(r"[\x00-\x1f\x7f]", url):
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            return ""
        parts.port      # noqa: B018 — raises when it is none
    except ValueError:
        return ""
    # nothing a shell or a browser could read as something else than a part of the address
    return re.sub(r"[\s\"<>\\^`{|}]", lambda m: urllib.parse.quote(m.group()), url)


# ------------------------------------------------------------------ the link for a browser without the extension
def _enc(words) -> str:
    # a comma, a hyphen and "&" have a meaning in the fragment
    return urllib.parse.quote(words, safe="").replace("-", "%2D")


def _edges(words) -> str:
    return re.sub(r"^[^\w]+|[^\w]+$", "", words)


def _pieces(quote) -> list:
    """The text of a passage without what stands for something left out."""
    return [p for p in (_edges(" ".join(x.split())) for x in re.split(r"\s*(?:\[…\]|\[\.\.\.\]|…|\.{3})\s*|\n+", quote)) if p]


def _directives(quote) -> list:
    pieces = _pieces(quote)
    if not pieces:
        return []
    whole = " ".join(pieces)
    words = whole.split()
    if len(words) < 3 and len(whole) > 24:
        # a script without spaces: a stretch between two marks is found, a cut in the middle of a word is not
        runs = [r for r in re.split(r"[、。，．！？；：,.!?;:「」『』（）()\s]+", whole) if r]
        if len(runs) > 2:
            return [f"{_enc(runs[0][:60])},{_enc(runs[-1][:60])}", _enc(max(runs, key=len)[:60])]
        return [_enc(max(runs or [whole], key=len)[:80])]
    if len(pieces) == 1 and len(words) <= 9:
        return [_enc(whole)]
    first, last = pieces[0].split(), pieces[-1].split()
    n = min(6, len(first) // 2) if len(pieces) == 1 else 6
    head, tail = _edges(" ".join(first[:n])), _edges(" ".join(last[-n:]))
    out = [f"{_enc(head)},{_enc(tail)}"] if head and tail else []
    # should its end have changed: a stretch of it by itself
    middle = _edges(" ".join(max(pieces, key=len).split()[:8]))
    if len(middle.split()) >= 3:
        out.append(_enc(middle))
    return out


def fragment_link(url, quote) -> str:
    """The address with a text fragment for the quote. A fragment of its own (#section) stays; the browser goes to
    the text and falls back to it."""
    url = web_address(url)
    if not url:
        return ""
    base, _, own = url.partition("#")
    own = own.split(":~:")[0]
    found = _directives(str(quote or ""))
    while found:
        link = f"{base}#{own}:~:" + "&".join("text=" + d for d in found)
        if len(link) <= MAX_LINK or (len(found) == 1 and len(link) - len(url) < 400):
            return link
        found.pop()
    return base + ("#" + own if own else "")


# ------------------------------------------------------------------ videos and PDFs
_TIME = re.compile(r"^\W{0,2}(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)(?!\d|:)\W{0,3}")


def _seconds(line):
    m = _TIME.match(line or "")
    return None if m is None else int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


# The time as a player says it aloud, a line of its own before what is spoken: "7 Sekunden", "1 Minute, 15 Sekunden", "1 hour, 2 minutes"
_ALOUD = re.compile(r"(?:(\d{1,2})\s*(?:std|stunden?|h|hrs?|hours?|heures?|horas?|ore|ora|uur|godzin\w*)\b\W{0,3}(?:(?:und|and|et|y|e)\s+)?)?"
                    r"(?:(\d{1,3})\s*(?:m|min|minut\w*)\b\W{0,3}(?:(?:und|and|et|y|e)\s+)?)?(?:(\d{1,2})\s*(?:s|sek|sec|sekund\w*|second\w*|segundo\w*)\b)?\W?", re.I)


def _time_line(line):
    """The second a line names that holds nothing but a time, else None."""
    line = str(line or "").strip()
    if len(line) > 48 or not line[:1].isdigit():
        return None
    m = _TIME.match(line)
    if m:
        return _seconds(line) if m.end() == len(line) or _ALOUD.fullmatch(line[m.end():].strip()) else None
    m = _ALOUD.fullmatch(line)
    return sum(int(n or 0) * f for n, f in zip(m.groups(), (3600, 60, 1))) if m and any(m.groups()) else None


def second_before(lines, quote):
    """The second of a video a passage is spoken at: the transcript's time stands in the line before it, or begins it. Words of a
    comment that repeats what is said there are found in the transcript too. lines: the page's, in their order."""
    want = _plain(quote)
    if len(want) < 8:
        return None
    spoken, at, since = [], None, 9                 # (second, words) of every line of the transcript
    for line in lines:
        own = _time_line(line)
        if own is not None:
            at, since = own, 0
            continue
        since += 1
        t = _seconds(line)
        t = at if t is None and since <= 2 else t
        if t is not None:
            if want in _plain(line):
                return t
            spoken.append((t, _plain(line).split()))
    words = {w for w in want.split() if len(w) > 3 or w.isdigit()}
    if len(words) < 6:
        return None

    def shares(i):
        return len(words & {w for _, line in spoken[i:i + 4] for w in line})
    best = max(range(len(spoken)), key=shares, default=0)
    if not spoken or shares(best) < 0.75 * len(words):
        return None
    while best + 1 < len(spoken) and len(words & set(spoken[best][1])) < 3:       # the first line that has some of it
        best += 1
    return spoken[best][0]


def _plain(text) -> str:
    return " ".join(re.findall(r"\w+", str(text or "").lower()))


def video_time(hit):
    """The second of the video a line of its transcript belongs to, or None: the passage begins with a time
    ("[12:34] and then"), or the line it was taken from does."""
    quote = str(hit.get("quote") or "").strip()
    at = _seconds(quote)
    if at is not None:
        return at
    want = _plain(quote)
    if len(want) < 8:
        return None
    for line in hit.get("lines") or []:
        for part in str(line).split("\n"):
            if _seconds(part) is not None and want in _plain(_TIME.sub("", part)):
                return _seconds(part)
    return None


def is_video(url) -> bool:
    """A page whose video can be opened at a time."""
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    if host == "youtu.be":
        return len(p.path) > 5
    return (host == "youtube.com" or host.endswith(".youtube.com")) and p.path in ("/watch", "/watch/") and "v=" in p.query


def at_time(url, seconds) -> str:
    p = urllib.parse.urlsplit(url)
    query = [q for q in p.query.split("&") if q and not re.match(r"(?:t|start|time_continue)=", q)]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "&".join([*query, f"t={int(seconds)}s"]), ""))


def _pdf(url, hit=None) -> bool:
    """Is it one? Its address says so, or its passages have addresses with pages (recall_pdf: "…/download?id=7#page=3")."""
    return urllib.parse.urlsplit(url).path.lower().endswith(".pdf") or bool(hit and (hit.get("pdf_page") or recall_pdf.page_of(hit.get("link"))))


def pdf_page(hit):
    """The page of a PDF the passage stands on: known, or a line says so ("[Page 3]", "Seite 3 von 12")."""
    known = hit.get("pdf_page") or recall_pdf.page_of(hit.get("link"))
    if known:
        return int(known)
    for line in [hit.get("quote"), *(hit.get("lines") or [])]:
        m = re.match(r"\W{0,2}(?:page|seite)\s*(\d{1,5})\b", str(line or "").strip(), re.I)
        if m:
            return int(m.group(1))
    return None


def pdf_link(url, page, quote) -> str:
    base, _, own = url.partition("#")
    own = own.split(":~:")[0]
    if page:
        own = f"page={page}"
    return fragment_link(base + ("#" + own if own else ""), re.sub(r"^\W{0,2}(?:page|seite)\s*\d+\W*", "", quote, flags=re.I))


# ------------------------------------------------------------------ opening
def _let_browser_forward():
    """Windows lets a program bring itself to the front only when the one in front says so; that is Brepper now."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except (OSError, AttributeError):
        pass


def open_in_browser(url) -> bool:
    """The default browser; only ever an address of the web."""
    url = web_address(url)
    if not url:
        return False
    try:
        if sys.platform == "win32":
            os.startfile(url)
            return True
        import webbrowser
        return bool(webbrowser.open(url))
    except OSError as e:
        core.log.warning("recall: the browser could not be opened: %s", type(e).__name__)
        return False


def _connected(bridge) -> bool:
    return bridge is not None and bool(bridge.connected())


def _wait(bridge, seconds) -> bool:
    wait = getattr(bridge, "wait_connected", None)
    return bool(wait(seconds)) if wait else False


def _said(answer, url) -> Shown:
    """The browser's answer, in a sentence."""
    how, why = str(answer.get("how") or ""), str(answer.get("why") or "")
    url = str(answer.get("url") or url)
    details = {k: answer[k] for k in ("why", "over", "tab", "ms", "marked") if k in answer}
    if why == "error":
        return Shown("failed", url, tr("The page could not be loaded."), details)
    if how == "gone" and why in ("no text", "newer"):
        return Shown("opened", url, tr("The page is open in the browser."), details)
    if how == "exact":
        text = tr("The passage is marked on the page.")
    elif how == "close" and why == "hidden":
        text = tr("The passage is folded away on the page. The nearest place that can be seen is marked.")
    elif how == "close":
        text = tr("The page has changed since then. The nearest passage is marked.")
    elif how == "blocked" and why == "sign-in":
        text = tr("The page wants you to sign in. After that the passage is shown by itself.")
    elif how == "blocked" and why == "check":
        text = tr("The page wants to know first whether you are a person. After that the passage is shown by itself.")
    elif how == "blocked":
        text = tr("A notice covers the page. Once it is closed, the passage is shown by itself.")
    elif how == "gone":
        text = tr("The page is open, but this text is no longer on it.")
    else:
        return Shown("failed", url, tr("The page could not be opened."), details)
    return Shown(how, url, text, details)


def _open(url, bridge, text, reuse=False) -> Shown:
    """A page without a passage to mark: in the browser that has the extension, else in the default one. reuse: a tab
    that shows it already will do."""
    _let_browser_forward()
    if _connected(bridge):
        try:
            answer = bridge.call("open", timeout=20, url=url, reuse=reuse)
            return Shown("opened", str(answer.get("url") or url), text)
        except RuntimeError as e:
            if getattr(e, "kind", "") == "timeout":         # it is open and still loading
                return Shown("opened", url, text)
            core.log.info("recall: the extension did not open the page (%s)", getattr(e, "kind", "") or type(e).__name__)
    if open_in_browser(url):
        return Shown("opened", url, text)
    return Shown("failed", url, tr("The page could not be opened."))


def _ask(bridge, args, url):
    """(what came of it, None) or (None, why there is no answer: the kind of the error)."""
    _let_browser_forward()
    try:
        return _said(bridge.call("show", timeout=ANSWER_S, **args), url), None
    except RuntimeError as e:
        kind = getattr(e, "kind", "") or type(e).__name__
        core.log.info("recall: the extension did not show the place (%s)", kind)
        if kind == "timeout":               # the page is open and still at work
            return Shown("opened", url, tr("The page is open in the browser.")), None
        return None, kind


def of_note(note) -> dict:
    """What show() takes, of a note (recall_notes): the place the person was at when they made it."""
    return {"url": note.get("url") or "", "at": note.get("url") or "", "link": "", "quote": note.get("quote") or "", "lines": note.get("lines") or [],
            "title": note.get("title") or "", "second": note.get("second"), "pdf_page": note.get("pdf_page")}


def show(hit, bridge=None) -> Shown:
    """Opens the page of a hit (a card of Recall) at its passage. Takes seconds, so never on the window's thread;
    raises nothing for what a page or a browser does."""
    started = time.monotonic()
    out = _show(hit, bridge)
    why = out.details.get("why")
    core.log.info("recall: showing the place: %s%s, %.1f s", out.how, f" ({why})" if why else "", time.monotonic() - started)
    return out


def _show(hit, bridge) -> Shown:
    link, url, at = (settled(web_address(hit.get(k))) for k in ("link", "url", "at"))
    first = link or url or at
    if not first:
        return Shown("failed", "", tr("There is no web address for this."))
    quote = str(hit.get("quote") or hit.get("place") or "").strip()       # place: where a note was made (recall_talk.note_card)
    page = url or first
    if is_video(page):
        second = hit["second"] if isinstance(hit.get("second"), int) else video_time(hit)
        if second is not None:
            h, m, s = second // 3600, second // 60 % 60, second % 60
            return _open(at_time(page, second), bridge, tr("The video is open at {time}.", time=f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"))
    if _pdf(page, hit):         # the browser shows PDFs itself and lets no extension into them
        n = pdf_page(hit)
        return _open(pdf_link(page, n, quote), bridge,
                     tr("The PDF is open at page {n}.", n=n) if n else tr("The PDF is open in the browser."))
    if not quote:
        return _open(first, bridge, tr("The page is open in the browser."), reuse=True)

    args = {"url": page, "link": link, "at": at, "quote": quote[:20000],
            "lines": [str(x)[:800] for x in (hit.get("lines") or [])[:24]], "wait": SHOW_S}
    if _connected(bridge):
        shown, kind = _ask(bridge, args, first)
        # the extension loads itself again after an update of Brepper: it is back in a second
        if shown is None and kind in ("lost", "offline") and _wait(bridge, 6):
            shown, kind = _ask(bridge, args, first)
        if shown is not None:
            return shown
        came_before = True
    else:
        came_before = False
    target = fragment_link(first, quote)
    _let_browser_forward()
    if not open_in_browser(target):
        return Shown("failed", first, tr("The page could not be opened."))
    # The browser was not running: its extension starts with it, and marks the passage better than the link does
    if not came_before and bridge is not None and _wait(bridge, 5):
        shown, _ = _ask(bridge, args, first)
        if shown is not None:
            return shown
    return Shown("opened", target, tr("The page is open in the browser."))
