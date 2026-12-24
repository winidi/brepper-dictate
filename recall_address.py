"""An address as it is worth keeping: without what only counted the visitor,
named their session, or let them pass once.

Shops and newsletters hang marks on every link (utm_source, gclid), old forums
a session (sid=…), and gatekeepers in front of a site a pass that is good for
minutes and holds, in plain base64, the address of the person's own connection.
None of them belongs to the page: with them one page is ten pages in the
memory, and the old pass leads nowhere when the page is opened again. So they
are taken out before anything is written.

Everything else stays letter by letter, also what looks odd: a long key may be
the only way to a shared document. By name goes only what never decides which
page comes; by its form only a pass that says itself when it ends.
"""
import base64
import functools
import json
import re
import time
from urllib.parse import unquote, urlsplit

# what counts visitors (the same list as COUNTS in browser-extension/tabs.js)
_COUNTS = re.compile(r"utm_\w+|mtm_\w+|pk_\w+|piwik_\w+|itm_\w+|fbclid|gclid|gclsrc|gbraid|wbraid|msclkid|dclid|yclid|twclid|ttclid|srsltid|"
                     r"mc_[ce]id|igshid|igsh|ref_src|ref_url|_ga|_gl|_hsenc|_hsmi|mkt_tok|cmpid|wt_\w+|sc_camp\w*|vero_id|oly_\w+_id|"
                     r"__cf_chl_\w+|cf_chl_\w+", re.I)
_SESSION = re.compile(r"(?:php|j|asp|cf)?sess(?:ion)?_?(?:id)?|aspsessionid\w*|oscsid|zenid|cftoken|sid", re.I)
_RANDOM = re.compile(r"[0-9a-f]{24,}|(?=[^&]*\d)(?=[^&]*[a-z])[a-z0-9]{26,}", re.I)
_PATH_SESSION = re.compile(r";(?:jsessionid|phpsessid)=[^/?#;]*", re.I)
PASS_DAYS = 2               # a pass that ends later than so many days from now is a key to a shared page, not one for the moment


def _ends(value):
    """When a pass ends (seconds since 1970): it is JSON in base64, alone or signed (a JWT), with an "exp". None: it is none."""
    for part in value.split(".")[:2]:
        if not part.startswith("eyJ") or not re.fullmatch(r"[A-Za-z0-9_+/=-]{16,}", part):       # {" in base64
            continue
        try:
            bare = part.replace("+", "-").replace("/", "_").rstrip("=")
            said = json.loads(base64.urlsafe_b64decode(bare + "=" * (-len(bare) % 4)))
        except (ValueError, UnicodeDecodeError):
            continue
        end = said.get("exp") if isinstance(said, dict) else None
        if isinstance(end, (int, float)) and not isinstance(end, bool):
            return end / 1000 if end > 1e11 else end
    return None


def passing(name, value, now=None) -> bool:
    """Is this part of a query only good for the moment, or only there to count?"""
    if _COUNTS.fullmatch(name) or _SESSION.fullmatch(name) and _RANDOM.fullmatch(value):
        return True
    end = _ends(value) if "eyJ" in value else None
    return end is not None and end < (time.time() if now is None else now) + PASS_DAYS * 86400


def settled(url, now=None) -> str:
    """The address without such parts; what stays, stays as it was written."""
    if not isinstance(url, str) or "=" not in url or not re.match(r"https?://", url, re.I):
        return url
    return _settled(url, now)


@functools.lru_cache(maxsize=4096)      # a page's hundreds of texts all come with the same address
def _settled(url, now):
    head, mark, own = url.partition("#")
    path, asks, query = head.partition("?")
    path = _PATH_SESSION.sub("", path)
    if asks:
        kept = []
        for part in query.split("&"):
            name, _, value = part.partition("=")
            if not passing(unquote(name), unquote(value), now):
                kept.append(part)
        query = "&".join(kept)
    return path + ("?" + query if query or asks and kept else "") + mark + own


# --- small things about addresses and values from outside, for the store and its notes ---

def now_ms():
    return int(time.time() * 1000)


def host_of(url):
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def site_words(host):
    """A host as words to search for: "www.heise.de" is "heise"."""
    labels = [p for p in (host or "").lower().split(".") if p]
    if len(labels) > 1 and not labels[-1].isdigit():
        labels.pop()
    return " ".join(p for p in labels if p not in ("www", "m"))


def is_http(url):
    return isinstance(url, str) and re.match(r"^https?://", url, re.I) is not None


def place(addr):
    """An address as a place to go: a single trailing slash does not matter."""
    return addr[:-1] if addr.endswith("/") else addr


def as_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and v == v and abs(v) < 1e15:
        return int(v)
    return None


SURROGATE = re.compile("[\ud800-\udfff]")


def clean(s):
    """A JS string may hold a lone surrogate; SQLite (UTF-8) cannot store one."""
    return SURROGATE.sub("\ufffd", s)


def host_condition(host, column="p.host"):
    """SQL for "this site": the host and what is below it ("heise.de" is also "www.heise.de"); a name without a
    dot, as people say it ("heise"), is any host with that name in it, and a computer of that very name in the
    person's own network ("nas", "::1")."""
    host = clean(host).lower().strip().strip(".")
    esc = host.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    if "." in host or host == "localhost":
        return f"({column} = ? OR {column} LIKE ? ESCAPE '\\')", [host, "%." + esc]
    return f"({column} = ? OR '.' || {column} LIKE ? ESCAPE '\\')", [host, "%." + esc.replace(" ", "") + ".%"]


def page_key(url) -> str:
    """An address as one page: without the part after "#" (an app that routes by it keeps it), a slash at the end,
    "www." and http or https. The extension does the same (pageKey in tabs.js)."""
    url = settled(url or "")
    base, _, own = url.partition("#")
    base = re.sub(r"^https?://(?:www\.)?", "", base, flags=re.I)
    path, asks, query = base.partition("?")
    return path.rstrip("/") + ("?" + "&".join(sorted(query.split("&"))) if asks and query else "") + ("#" + own if re.match(r"!?/", own) else "")
