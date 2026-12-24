"""What may leave this computer for a cloud model, and what it may cost.

* cloud_kind / cloud_allowed: pages and programs whose words are never sent:
  the kinds Recall does not read by itself either (browser-extension/
  blocklist.json: banking, payment, health, password managers, signing in,
  messages …), the person's own list of sites, and programs of those kinds.
  That somebody lets Recall read one of them does not open it for the cloud:
  Recall's file stays here.
* Cover: the last look at every text before it is sent. Card numbers, account
  numbers, passwords, codes, keys and the tokens in web addresses become
  "[card-1]", "[key-2]" …; in the answer they are put back here, so a task that
  needs one still works.
* protect / reveal: the person's key, encrypted for their Windows account.
* Ledger: tokens and euros by day, no word of what was asked.

No Qt, no network.
"""
import base64
import ctypes
import json
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import core
import pc_guard
from i18n import tr

# ---------------------------------------------------------------- places

PASSWORD_APPS = {"keepass", "keepassxc", "1password", "bitwarden", "dashlane", "lastpass", "enpass", "nordpass", "roboform",
                 "stickypassword", "protonpass", "proton pass", "keeper", "keeperpasswordmanager", "passwordsafe", "pwsafe",
                 "authy desktop", "winauth", "credentialuibroker"}
PASSWORD_TITLE = re.compile(r"\b(?:keepass(?:xc)?|1password|bitwarden|dashlane|lastpass|enpass|nordpass|proton pass|password manager|"
                            r"passwort-?manager|passwörter|saved passwords|gespeicherte passwörter|anmeldeinformationsverwaltung)\b", re.I)
HEALTH_TITLE = re.compile(r"\b(?:patientenportal|patientenakte|elektronische patientenakte|gesundheitsakte|patient portal|medical records?|"
                          r"doctolib|laborbefunde?|test results? portal)\b", re.I)
PRIVATE_TITLE = re.compile(r"(?:\[?\b(?:inprivate|inkognito|incognito|privates? fenster|privater modus|private browsing|private window)\b\]?)", re.I)
MESSENGER_TITLE = re.compile(r"^(?:whatsapp|signal|telegram|threema|messenger|discord|element)\b|[-–—|] ?(?:whatsapp|signal|telegram|threema|"
                             r"messenger|discord|slack|microsoft teams)(?: web| desktop)?$", re.I)
BROWSER_END = re.compile(r"\s+[-–—]\s+(?:[^-–—]{1,30}\s+[-–—]\s+)?(?:google chrome|chromium|brave|microsoft.? edge|vivaldi|opera|mozilla firefox|firefox|"
                         r"librewolf|waterfox)(?:\s.*)?$", re.I)

_kinds = None


def _patterns() -> dict:
    """{kind: [patterns]} of the kinds that are not read unless asked for."""
    global _kinds
    if _kinds is None:
        here = Path(getattr(sys, "_MEIPASS", "") or Path(__file__).resolve().parent)
        kinds = json.loads((here / "browser-extension" / "blocklist.json").read_text(encoding="utf-8"))["categories"]
        _kinds = {k: [re.compile(p, re.I) for p in c["patterns"]] for k, c in kinds.items() if not c.get("read")}
    return _kinds


def _kind_of_url(url) -> str:
    try:
        kinds = _patterns()
    except (OSError, ValueError, LookupError, re.error):
        core.log.exception("cloud: the list of private pages cannot be read")
        return "unknown"                        # without it nothing of the web is sent
    for kind, patterns in kinds.items():
        if any(p.search(url) for p in patterns):
            return kind
    return ""


def _own_list(url, sites) -> bool:
    """Is the address on one of the person's own sites ("example.com", also what stands below it)?"""
    host = pc_guard.host_of(url)
    for site in sites or []:
        site = str(site or "").strip().lower()
        at = pc_guard.host_of(site) or site
        path = urlsplit(site if "//" in site else "//" + site).path.rstrip("/")
        if at and (host == at.removeprefix("www.") or host.endswith("." + at.removeprefix("www."))):
            if not path or urlsplit(url if "//" in url else "//" + url).path.startswith(path):
                return True
    return False


def cloud_kind(url="", title="", program="", cfg=None) -> str:
    """Why words from there must not go to a cloud model: the kind ("banking",
    "health portals" …), "" when they may. program: the name of the exe or of
    the program, or both in a tuple; cfg: for the person's own sites and
    programs and the kinds they closed."""
    if isinstance(program, tuple):
        return next((kind for kind in (cloud_kind(url, title, p, cfg) for p in program if p) if kind), "") if any(program) else cloud_kind(url, title, "", cfg)
    url, title, program = str(url or "").strip(), str(title or "").strip(), str(program or "").strip().lower()
    app = re.sub(r"\.(?:exe|root)$", "", program.replace("\\", "/").rsplit("/", 1)[-1])
    if url and not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I):
        url = "https://" + url                  # the address bar leaves it out
    cfg = cfg or {}
    if url:
        kind = _kind_of_url(url)
        if kind:
            return kind
        if _own_list(url, cfg.get("recall_blocklist")):
            return "own list"
        for name, on in (cfg.get("recall_categories") or {}).items():
            if on is False and _closed(name, url):
                return name
    if pc_guard.is_bank({"url": url, "title": title, "app": app}):
        return "banking"
    if app in PASSWORD_APPS or PASSWORD_TITLE.search(title) and not url:
        return "password managers"
    if pc_guard.kept_out(app, program, url, cfg.get("pc_never") or ()):
        return "own list"
    if app in pc_guard.MESSENGERS or not url and MESSENGER_TITLE.search(BROWSER_END.sub("", title)):
        return "messengers"
    if PRIVATE_TITLE.search(title) and not url:
        return "private window"
    if HEALTH_TITLE.search(title) and not url:
        return "health portals"
    return ""


def _closed(kind, url) -> bool:
    """A kind that is read as a rule (mail), which this person switched off."""
    try:
        here = Path(getattr(sys, "_MEIPASS", "") or Path(__file__).resolve().parent)
        kinds = json.loads((here / "browser-extension" / "blocklist.json").read_text(encoding="utf-8"))["categories"]
        return any(re.search(p, url, re.I) for p in kinds[kind]["patterns"])
    except (OSError, ValueError, LookupError, re.error):
        return False


def cloud_allowed(url="", title="", program="", cfg=None) -> bool:
    return not cloud_kind(url, title, program, cfg)


def refusal(kind) -> str:
    """The sentence for a place that is not sent."""
    what = {"banking": tr("Banking pages and programs"), "payment": tr("Payment pages"),
            "password managers": tr("Password managers"), "health portals": tr("Health pages"),
            "messengers": tr("Private messages"), "sign-in": tr("Sign-in pages"),
            "private window": tr("Private browser windows"), "own list": tr("Sites on your own list")}.get(kind, tr("Pages of this kind"))
    return tr("{what} are never sent to a cloud model. A model on this computer may read them.", what=what)


# ---------------------------------------------------------------- the last look at a text

SECRET_NAME = (r"(?:access|auth|id|refresh|session|csrf|xsrf|api|reset|login|invite|sso|jwt|bearer|client)?[-_]?"
               r"(?:token|key|secret|sig|signature|password|passwd|pwd|passwort|sessionid|session|sid|auth|otp|code|ticket|assertion|"
               r"credential|credentials|hash|nonce|jwt|saml\w*)")
IN_ADDRESS = re.compile(r"(?i)([?&#;](?:amp;)?(?:x-amz-)?" + SECRET_NAME + r"=)(?!\[[a-z]+-\d+\])([^&#\s\"'<>)\]]{4,})")
USER_IN_ADDRESS = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)([^/\s:@\"']+:[^/\s@\"']+)(?=@)")
LONG_IN_ADDRESS = re.compile(r"(?i)(?<=[/=])([A-Za-z0-9_\-]{22,})(?=[/?&#\s\"'<>)\]]|$)")
KEYS = re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w\-]{16,}|"
                  r"AKIA[0-9A-Z]{16}|AIza[\w\-]{30,}|xox[abprs]-[\w\-]{10,}|ya29\.[\w\-]{20,}|hf_[A-Za-z0-9]{20,}|"
                  r"eyJ[\w\-]{8,}\.[\w\-]{8,}\.[\w\-]*)")
PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
BEARER = re.compile(r"(?i)(\bbearer\s+)([A-Za-z0-9._~+/=\-]{12,})")
CARD = re.compile(r"(?<![\d.,])\d(?:[ \-]?\d){12,18}(?![\d])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")
SAID = re.compile(                      # "Passwort: hunter2", "PIN = 1234", "password is abc"
    r"(?i)(\b(?:passw(?:or[dt]|örter)|kennwort|passphrase|passcode|pwd|pin(?:-?(?:code|nummer|number))?|geheimzahl|(?:sms-?|m)?tan|cvc|cvv|cvc2|cvv2|"
    r"prüfziffer|secret(?: key)?|api[- ]?key|(?:recovery|seed|secret) phrase|wiederherstellungsschlüssel)"
    r"(?:\s+(?:ist|lautet|is))?\s*[:=]\s*|\b(?:passw(?:or[dt])|kennwort|passcode|pin|tan)\s+(?:ist|lautet|is)\s+)(\"[^\"\n]{3,}\"|“[^”\n]{3,}”|[^\s,;\"“”]{3,})")
CODE = re.compile(                      # "Ihr Bestätigungscode lautet 123 456", "123456 is your Google verification code"
    r"(?i)(\b(?:bestätigungs|sicherheits|verifizierungs|einmal|anmelde|zugangs|login-?|sms-?|aktivierungs|authentifizierungs)-?(?:code|passwort|pin)|"
    r"\b(?:verification|security|confirmation|one[- ]time|login|log-in|sign-?in|access|authentication|2fa|sms|activation)[- ](?:code|passcode|password|pin)|\botp)"
    r"([^\d\n]{0,40}?)(\b[A-Z]{0,2}-?\d(?:[ \-]?\d){3,8}\b)")
CODE_FIRST = re.compile(r"(?i)\b(\d(?:[ \-]?\d){3,8})(?= (?:ist (?:dein|ihr|der)|is your)\b[^.\n]{0,40}\b\w*(?:code|passwort|password|pin|tan)\b)")
PLACE = re.compile(r"\[(?:card|account|secret|code|key|token)-\d+\]")
LONGEST_PLACE = 16


def _iban(text) -> bool:
    s = re.sub(r"\s", "", text).upper()
    want = pc_guard.IBAN_LENGTH.get(s[:2])
    if want is None or len(s) != want:
        return False
    s = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in s)) % 97 == 1


def _random_looking(text) -> bool:
    """A long piece of an address nobody would read: letters and digits mixed, no words."""
    digits, upper = sum(c.isdigit() for c in text), sum(c.isupper() for c in text)
    return digits >= 5 and (upper >= 3 or digits >= len(text) / 4) and not re.search(r"[-_][a-z]{3,}[-_][a-z]{3,}", text)


class Cover:
    """Covers secrets in what goes out and puts them back into what comes in.
    One for a task, so the same number has the same name all the way."""

    def __init__(self):
        self.names, self.values = {}, {}

    def _name(self, kind, value) -> str:
        if value not in self.names:
            self.names[value] = f"[{kind}-{1 + sum(n.startswith('[' + kind + '-') for n in self.values)}]"
            self.values[self.names[value]] = value
        return self.names[value]

    def hide(self, text) -> str:
        if not text:
            return text
        text = PEM.sub(lambda m: self._name("key", m.group()), text)
        text = USER_IN_ADDRESS.sub(lambda m: m.group(1) + self._name("secret", m.group(2)), text)
        text = IN_ADDRESS.sub(lambda m: m.group(1) + self._name("token", m.group(2)), text)
        text = LONG_IN_ADDRESS.sub(lambda m: self._name("token", m.group(1)) if _random_looking(m.group(1)) else m.group(), text)
        text = KEYS.sub(lambda m: self._name("key", m.group()), text)
        text = BEARER.sub(lambda m: m.group(1) + self._name("key", m.group(2)), text)
        text = SAID.sub(lambda m: m.group(1) + (m.group(2) if PLACE.search(m.group(2)) else self._name("secret", m.group(2))), text)
        text = CODE.sub(lambda m: m.group(1) + m.group(2) + self._name("code", m.group(3)), text)
        text = CODE_FIRST.sub(lambda m: self._name("code", m.group(1)), text)
        text = IBAN.sub(lambda m: self._iban_in(m.group()), text)
        return CARD.sub(lambda m: self._card_in(m.group()), text)

    def _iban_in(self, text) -> str:
        """An IBAN at the beginning of what looks like one: the word behind it may have been taken along."""
        want = pc_guard.IBAN_LENGTH.get(text[:2])
        if want is None:
            return text
        n = end = 0
        while end < len(text) and n < want:
            n += not text[end].isspace()
            end += 1
        return self._name("account", text[:end]) + text[end:] if _iban(text[:end]) else text

    def _card_in(self, text) -> str:
        digits = re.sub(r"\D", "", text)
        return self._name("card", text) if pc_guard.luhn(digits) and digits[0] in "23456" and len(set(digits)) > 1 else text

    def show(self, text) -> str:
        """The answer with the real words in place of the names."""
        return PLACE.sub(lambda m: self.values.get(m.group(), m.group()), text) if self.values and text else text

    def show_in(self, value):
        """show() in every text of a JSON value."""
        if isinstance(value, str):
            return self.show(value)
        if isinstance(value, list):
            return [self.show_in(v) for v in value]
        if isinstance(value, dict):
            return {k: self.show_in(v) for k, v in value.items()}
        return value

    def pieces(self, texts):
        """show() for an answer that comes in pieces: what may be the beginning of a name waits for its end."""
        held = ""
        for piece in texts:
            held += piece
            at = held.rfind("[")
            wait = at >= 0 and "]" not in held[at:] and len(held) - at < LONGEST_PLACE
            out, held = (held[:at], held[at:]) if wait else (held, "")
            if out:
                yield self.show(out)
        if held:
            yield self.show(held)


# ---------------------------------------------------------------- the key

MARK = "dpapi:"


def _dpapi(data: bytes, seal: bool) -> bytes:
    """Windows encrypts for the signed-in account (Data Protection API): the
    settings file alone, copied or backed up somewhere, gives no key away."""
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]
    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    call = crypt.CryptProtectData if seal else crypt.CryptUnprotectData
    call.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    call.restype = wintypes.BOOL
    held = ctypes.create_string_buffer(data, len(data))
    given, got = Blob(len(data), ctypes.cast(held, ctypes.POINTER(ctypes.c_char))), Blob()
    no_window = 0x1
    if not call(ctypes.byref(given), None, None, None, None, no_window, ctypes.byref(got)):
        raise OSError(ctypes.get_last_error(), "CryptProtectData" if seal else "CryptUnprotectData")
    try:
        return ctypes.string_at(got.data, got.size)
    finally:
        kernel.LocalFree(got.data)


def protect(key: str) -> str:
    """The key as it is kept in the settings: encrypted on Windows; elsewhere
    as it is, like Brepper's other keys, in a file only its owner may read."""
    key = (key or "").strip()
    if not key or sys.platform != "win32":
        return key
    try:
        return MARK + base64.b64encode(_dpapi(key.encode("utf-8"), True)).decode("ascii")
    except (OSError, AttributeError, ValueError):
        core.log.exception("cloud: Windows did not encrypt the key, it is kept as it is")
        return key


def reveal(kept: str) -> str:
    """The key out of the settings; "" when it was encrypted by another
    Windows account or on another computer: it has to be entered again."""
    kept = (kept or "").strip()
    if not kept.startswith(MARK):
        return kept
    try:
        return _dpapi(base64.b64decode(kept[len(MARK):]), False).decode("utf-8")
    except (OSError, AttributeError, ValueError):
        core.log.info("cloud: the key was encrypted elsewhere and cannot be read here")
        return ""


# ---------------------------------------------------------------- the money

DAYS_KEPT = 62
OVER = 1.25                     # a task that is running may go this far beyond the limit, then it ends


class Ledger:
    """What was used, by day: {"2026-12-23": {"eur", "calls", "tasks", "in", "out", "more", "by": {provider: eur}}}.
    more: euros the person allowed for that day on top of the limit."""

    def __init__(self, path=None):
        self.path = path
        self._lock = threading.Lock()
        self._days = None
        self._read_from = None

    def _file(self) -> Path:
        return Path(self.path) if self.path else core.STATE_DIR / "cloud_spent.json"

    def _load(self) -> dict:
        path = self._file()
        if self._days is None or self._read_from != path:
            self._read_from = path
            try:
                days = json.loads(path.read_text(encoding="utf-8"))
                self._days = {str(k): v for k, v in days.items() if isinstance(v, dict)}
            except FileNotFoundError:
                self._days = {}
            except (OSError, ValueError, AttributeError):
                core.log.warning("cloud: the file with what was spent cannot be read, counting from zero")
                self._days = {}
        return self._days

    def _save(self):
        path = self._file()
        for old in sorted(self._days)[:-DAYS_KEPT]:
            del self._days[old]
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(self._days, indent=1), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            core.log.exception("cloud: what was spent could not be written down")     # it still counts until Brepper ends

    @staticmethod
    def day() -> str:
        return time.strftime("%Y-%m-%d")

    def today(self) -> dict:
        with self._lock:
            return dict(self._load().get(self.day()) or {})

    def add(self, provider, eur, tokens_in, tokens_out, new_task=False):
        with self._lock:
            d = self._load().setdefault(self.day(), {})
            for name, n in (("eur", eur), ("calls", 1), ("tasks", int(new_task)), ("in", tokens_in), ("out", tokens_out)):
                d[name] = round(d.get(name, 0) + n, 8)
            by = d.setdefault("by", {})
            by[provider] = round(by.get(provider, 0) + eur, 8)
            self._save()

    def allow_more(self, eur):
        """The person said: go on for today."""
        with self._lock:
            d = self._load().setdefault(self.day(), {})
            d["more"] = round(d.get("more", 0) + max(float(eur), 0), 8)
            self._save()

    def left(self, limit) -> float:
        """€ until today's limit; below zero beyond it."""
        d = self.today()
        return limit + d.get("more", 0) - d.get("eur", 0)

    def month(self) -> float:
        with self._lock:
            return sum(v.get("eur", 0) for k, v in self._load().items() if k.startswith(self.day()[:7]))


ledger = Ledger()
