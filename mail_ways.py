"""How the email of mail_draft.py finds its address, and how it leaves.

    prepare(client, draft)      the ways this person has, on the card at once; who else is asked (Hermes) answers behind it
    meant(draft, words, sends)  the way they name ("mit Hermes", "in Gmail"), or the first that fits
    go(client, draft, way, …)   sends it (after the question) or opens it where they write their emails

Two kinds of ways:

- An agent with a mailbox sends it: Hermes (bot.py) or Claude Code (claude_mail.py). The button is there only when the agent really has
  mail. Claude's program lists its connectors by itself, at no cost. Hermes is asked, together with the address that is missing, and is
  believed when its own record of that talk shows that a tool answered. What it says it can do is kept for a week (mail_ways.json).
- Their own mailbox opens with everything filled in, and they press Send there: the addresses Gmail, Outlook and Yahoo have for this,
  Thunderbird and the classic Outlook with the file attached, any other mail program with mailto. Where a way takes no file, the file
  lies on the clipboard and the card says so.

Before an agent sends, the person sees the address, the subject, the files and who sends, and says yes (pc_agent.PcApproval). Afterwards
the record is read: "sent" is said when it shows the call with that address, and when it does not, the card says that instead.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote

import requests

import bot
import claude_code
import claude_mail
import core
import hermes_profiles
import i18n
import local_model
import pc_agent
import pc_guard
from i18n import tr

KNOWN_S = 7 * 86400             # so long an agent's ability counts as known
LONGEST = 1900                  # characters of an address Windows hands to a program
LOOK_S = 60


@dataclass(frozen=True)
class Way:
    id: str
    label: str                  # on the button
    name: str                   # "Hermes", "Gmail"
    does: str = "open"          # "send", "draft" (it lies in their drafts afterwards), "open", "look" (asks for the address)
    files: bool = True          # does the file go along by itself?
    where: str = ""             # an address, or the program's file


# ================================================================ the ways

WEB = {     # id: (name, its pages, the address that opens a new email: {to} {subject} {body}, or its first page)
    "gmail": ("Gmail", r"^mail\.google\.com$", "https://mail.google.com/mail/?view=cm&fs=1&to={to}&su={subject}&body={body}"),
    "outlook": ("Outlook", r"^outlook\.live\.com$|(^|\.)hotmail\.com$", "https://outlook.live.com/mail/0/deeplink/compose?to={to}&subject={subject}&body={body}"),
    "office": ("Outlook", r"^outlook\.(?:office|office365)\.com$|^outlook\.cloud\.microsoft$", "https://outlook.office.com/mail/deeplink/compose?to={to}&subject={subject}&body={body}"),
    "yahoo": ("Yahoo", r"^mail\.yahoo\.com$", "https://compose.mail.yahoo.com/?to={to}&subject={subject}&body={body}"),
    "gmx": ("GMX", r"(^|\.)gmx\.(?:net|de|at|ch|com)$", "https://www.gmx.net"),
    "webde": ("WEB.DE", r"(^|\.)web\.de$", "https://web.de"),
    "proton": ("Proton Mail", r"^mail\.proton\.me$", "https://mail.proton.me"),
    "icloud": ("iCloud Mail", r"^www\.icloud\.com$", "https://www.icloud.com/mail"),
    "tonline": ("T-Online", r"(^|\.)t-online\.de$", "https://email.t-online.de"),
}
_BROWSERS = re.compile(r"(?:chrome|msedge|firefox|brave|opera|vivaldi|iexplore|arc)\.exe$", re.I)


def _open_way(key, where="", name="") -> Way:
    name = name or WEB[key][0]
    return Way(key, tr("Open in {name}", name=name), name, "open", False, where)


def _web_of(url) -> str:
    """The key in WEB whose mailbox this page is, "" for none."""
    import mail_draft
    host = pc_guard.host_of(url)
    key = next((k for k, (_n, pages, _a) in WEB.items() if re.search(pages, host)), "")
    return key if key and mail_draft.mail_place(url) else ""


def told_place(cfg) -> "Way | None":
    """Where they read their mail, as they told Brepper once ("Meine Mails lese ich auf mail.example.com")."""
    import mail_draft
    for line in str(cfg.get("pc_wishes") or "").splitlines():
        if not re.search(r"\b(?:e-?)?mails?\b|\bpostfach\b|\bmailbox\b|\binbox\b", line, re.I):
            continue
        bare = mail_draft.ADDRESS.sub(" ", line)
        url = re.search(r"\b(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?:/[^\s,;)]*)?", bare, re.I)
        if url:
            where = url[0].rstrip(".") if "//" in url[0] else "https://" + url[0].rstrip(".")
            key = next((k for k, (_n, pages, _a) in WEB.items() if re.search(pages, pc_guard.host_of(where))), "")
            return _open_way(key, WEB[key][2]) if key else Way("web", tr("Open in {name}", name=pc_guard.host_of(where)), pc_guard.host_of(where), "open", False, where)
        if re.search(r"\b(?:lese|les|schreib\w*|mach\w*|benutze|nutze|hab\w*|read|write|use|do|in|auf|mit|with|on)\b", bare, re.I):
            key = next((k for k, pattern in mail_draft.PLACES.items() if k in WEB and re.search(rf"\b(?:{pattern})\b", bare, re.I)), "")
            if key:
                return _open_way(key, WEB[key][2])
    return None


def program() -> "Way | None":
    """The mail program of this computer. None when mails open in the browser, or nowhere."""
    import pc_open
    try:
        exe, name = pc_open._handler("mailto")
    except (OSError, AttributeError):
        exe, name = "", ""
    base = os.path.basename(exe).lower()
    if _BROWSERS.search(base):
        return None
    if base == "outlook.exe":
        return Way("classic", tr("Open in {name}", name="Outlook"), "Outlook", "open", True, exe)
    if base == "thunderbird.exe":
        return Way("thunderbird", tr("Open in {name}", name="Thunderbird"), "Thunderbird", "open", True, exe)
    if not exe and not _has_mail_app():
        return None
    return Way("program", tr("Open in my mail program"), name or tr("your mail program"), "open", False, exe)


def _has_mail_app() -> bool:
    """A mail program from the Store (the new Outlook) has no file of its own to name. Windows goes on naming one that was
    uninstalled long ago (its old "Mail" on most computers), and then only asks what to open the address with."""
    if sys.platform != "win32":
        return True
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\mailto\UserChoice") as key:
            kind = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, str(kind)):
            return bool(kind)
    except OSError:
        return False


def mailbox(client) -> tuple:
    """(where they read their emails, its open tab or None, whether that is certain): as they told Brepper, else the mailbox that is
    open in the browser, else the program Windows opens emails with. That one is no more than a guess: Windows names one on every
    computer, also for people who read their emails in the browser. (None, None, False) when nothing is known."""
    told, tabs = told_place(client.cfg), []
    try:
        import pc_again
        tabs = [(t, _web_of(t["url"])) for t in pc_again.open_tabs(client)]
    except (OSError, RuntimeError, KeyError) as e:
        core.log.info("mail: no tabs: %s", type(e).__name__)
    tabs = sorted((x for x in tabs if x[1] or told and told.id == "web" and pc_guard.host_of(x[0]["url"]) == told.name), key=lambda x: not x[0].get("active"))
    if told is not None:
        return told, next((t for t, key in tabs if key == told.id or told.id == "web" and not key), None), True
    if tabs:
        return _open_way(tabs[0][1], tabs[0][0]["url"]), tabs[0][0], True
    return program(), None, False


def open_ways(client, draft) -> list:
    """Where the email can be opened, the likeliest first: where they asked for it, what they told, the mailbox that is open, their program."""
    found = []
    if draft.place in WEB:
        found.append(_open_way(draft.place, WEB[draft.place][2]))
    if draft.answers.get("text") and (draft.answers.get("url") or draft.window):
        home = _web_of(draft.answers.get("url") or "")          # "Öffne sie in Gmail" for an answer to an email in Gmail: there, below that email
        found.append(Way("answer", tr("Answer in {name}", name=WEB[home][0]) if home else tr("Answer there"), WEB[home][0] if home else tr("the email in front"),
                         "open", False, draft.answers.get("url") or ""))
    found.append(told_place(client.cfg))
    own = program()
    if draft.place in ("outlook", "thunderbird") and own is not None and own.name.lower() == draft.place:
        found.insert(0, own)
    try:
        import pc_again
        for tab in pc_again.open_tabs(client):
            key = _web_of(tab["url"])
            if key:
                found.append(_open_way(key, WEB[key][2] if "{to}" in WEB[key][2] else tab["url"]))
    except (OSError, RuntimeError, KeyError) as e:
        core.log.info("mail: no tabs: %s", type(e).__name__)
    found.append(own)
    out = {}
    for w in found:
        if w is not None:
            if draft.answers.get("text") and w.id != "answer":  # the conversation is not in it: the button says so
                w = replace(w, label=tr("As a new email in my mail program") if w.id == "program" else tr("As a new email in {name}", name=w.name))
            out.setdefault(w.id, w)
    return list(out.values()) or [_open_way("gmail", WEB["gmail"][2])]


# ---------------------------------------------------------------- what the agents can do

_can = {}                       # agent -> {"send": …, "at": …}; the file is only for the next start
_can_lock = threading.Lock()


def _file():
    return core.DATA_DIR / "mail_ways.json"


def _key(cfg, agent) -> str:
    if agent == "hermes":
        return f"hermes {str(cfg.get('bot_url') or '').rstrip('/')}"
    return "claude own" if claude_code.own_setup(cfg) else "claude " + ",".join(sorted(claude_code.mcp_servers()))


def known(cfg, agent, what="send") -> str:
    """"send", "draft", "no", or "" when nobody asked yet. what="files": how Claude's tool takes a file ("tool field"), "no" when it takes none."""
    with _can_lock:
        if not _can:
            try:
                data = json.loads(_file().read_text(encoding="utf-8"))
                _can.update({k: v for k, v in data.items() if isinstance(v, dict)})
            except (OSError, ValueError, AttributeError):
                pass
        v = _can.get(_key(cfg, agent)) or {}
    return str(v.get(what) or "") if time.time() - float(v.get("at") or 0) < KNOWN_S else ""


def learned(cfg, agent, send, files=""):
    files = files or (known(cfg, agent, "files") if known(cfg, agent) == send else "")
    with _can_lock:
        _can[_key(cfg, agent)] = {"send": send, "at": int(time.time()), **({"files": files} if files else {})}
        try:
            _file().parent.mkdir(parents=True, exist_ok=True)
            _file().write_text(json.dumps(_can), encoding="utf-8")
        except OSError as e:
            core.log.info("mail: %s", e)


def agents(cfg) -> list:
    """The agents that are set up here: "hermes", "claude"."""
    return (["hermes"] if bot.configured(cfg) else []) + (["claude"] if claude_mail.ready(cfg) else [])


def ways(cfg, draft) -> list:
    """All of them, as the buttons stand: who sends it first, then where it can be opened."""
    out = []
    for agent in agents(cfg):
        can, name = known(cfg, agent), "Hermes" if agent == "hermes" else "Claude"
        if can in ("send", "draft"):
            files = known(cfg, "claude", "files") != "no" if agent == "claude" else hermes_profiles.is_local(cfg.get("bot_url") or "")
            out.append(Way(agent, tr("Send with {name}", name=name) if can == "send" else tr("Into the drafts with {name}", name=name), name, can, files))
        if can != "no" and draft.people and not draft.addressed and not any(p.choices for p in draft.people) and not draft.looking:
            out.append(Way("look " + agent, tr("Ask {name} for the address", name=name), name, "look"))
    out.sort(key=lambda w: (w.id != draft.place, w.does == "look"))
    return out + draft.opens


def in_order(draft) -> list:
    """The ways for the draft as it is now: an agent that cannot take its file along comes after those where the person puts it in."""
    return sorted(draft.ways, key=lambda w: bool(draft.files) and w.does in ("send", "draft") and not w.files)


def of_him(name) -> str:
    """The name behind "an" and "von": German says "an Herrn Falk"."""
    return re.sub(r"\bHerr(?=\s+\w)", "Herrn", name) if i18n.language() == "de" else name


def no_address(draft, name) -> str:
    """Nobody has told the address: how they get on from here. A mailbox in the browser knows its people."""
    said = tr("I do not know the address of {name} yet. Type it on the card, or say it.", name=of_him(name))
    web = next((w for w in in_order(draft) if w.does == "open" and w.id in WEB), None)
    return said + (" " + tr("Or say “Open it in {place}”: there I put the name in, and it finds the address.", place=web.name) if web else "")


def without_file(way) -> str:
    return tr("Claude's mail connector takes no file.") if way.id == "claude" else tr("{name} runs on another computer: the file cannot go along.", name=way.name)


def by_id(draft, wanted) -> "Way | None":
    return next((w for w in draft.ways if w.id == wanted), None)


def meant(draft, words, sends) -> "Way | None":
    """The way they named, else the first one of the kind."""
    import mail_draft
    words = pc_agent.fold(words)
    if words:
        for w in in_order(draft):
            if w.does != "look" and (pc_agent.fold(w.name) in words or words in pc_agent.fold(w.name)):
                return w
        key = next((k for k, pattern in mail_draft.PLACES.items() if re.search(rf"\b(?:{pattern})\b", words, re.I)), "")
        if key in WEB:
            return _open_way(key, WEB[key][2])
        if key:
            return Way(key, "", key.capitalize(), "missing")
    return next((w for w in in_order(draft) if w.does in (("send", "draft") if sends else ("open",))), None)


# ================================================================ behind the card

def prepare(client, draft):
    """The buttons at once; what has to be asked first is asked behind the card, one agent at a time."""
    cfg = client.cfg
    if not draft.opens:
        draft.opens = open_ways(client, draft)
    draft.changed(ways=ways(cfg, draft))
    names = [p.name for p in draft.people if p.name and not p.address and not p.choices and "@" not in p.name]
    ask_claude = claude_mail.ready(cfg) and not known(cfg, "claude")
    # Their agent is asked by itself when it runs with them, or when they let "Do it" ask it for facts. Else there is a button.
    ask_hermes = bot.configured(cfg) and known(cfg, "hermes") != "no" and (names or not known(cfg, "hermes")) and (cfg.get("do_ask_bot") or local_model.is_own(cfg.get("bot_url") or ""))
    if not (ask_claude or ask_hermes) or draft.looking:
        return
    if ask_hermes and names:
        draft.changed(looking="Hermes")

    def work():
        try:
            if ask_claude:
                ask_claude_what_it_can(cfg)
                draft.changed(ways=ways(cfg, draft))
            if ask_hermes:
                look_with_hermes(cfg, draft, names)
        except Exception as e:  # noqa: BLE001 — the card works without it
            core.log.info("mail: the agent was not asked: %s", type(e).__name__)
        finally:
            draft.looking = ""
            draft.changed(ways=ways(cfg, draft))
    threading.Thread(target=work, name="mail-ways", daemon=True).start()


def ask_claude_what_it_can(cfg) -> str:
    try:
        can = claude_mail.ability(claude_mail.tools(cfg)) or "no"
    except (OSError, RuntimeError) as e:
        core.log.info("mail: Claude did not say what it has: %s", e)
        return ""
    learned(cfg, "claude", can)
    return can


LOOK = """You help the email program Brepper with one look into the person's mail and contacts. Look only: write, send and change nothing.
Answer with one line of JSON and nothing else:
{"send": "yes" when a tool you have here sends emails, "drafts" when it only writes drafts, "no" when you have none, "people": [{"name": "…", "address": "…"}]}
people: everyone your tools find under the name asked for, each with the address as the tool shows it. The name was heard, not read: look for similar spellings as well. Nobody found is an empty list."""


def _bot(cfg):
    return bot.BotClient(cfg.get("bot_url") or "", cfg.get("bot_key") or "", cfg.get("bot_model") or "", "none")


def _record(client) -> list:
    """What Hermes itself wrote down about the talk: its tool calls and what came back. [] for a bot that keeps none."""
    at = client._asks_back_at
    if not (at and client.session_id):
        return []
    try:
        r = requests.get(at["root"] + at["messages"].replace("{session_id}", quote(client.session_id, safe="")), params={"order": "latest", "limit": 100}, headers=client._headers(), timeout=(3, 10))
        r.raise_for_status()
        rows = r.json().get("data") or []
    except (requests.RequestException, ValueError, AttributeError) as e:
        core.log.info("mail: no record from Hermes: %s", type(e).__name__)
        return []
    return [m for m in rows if isinstance(m, dict)]


def _results(rows) -> str:
    return "\n".join(bot._output_text(m.get("content")) for m in rows if m.get("role") == "tool")


def _json_in(text, keys=("send", "people")) -> dict:
    for m in re.finditer(r"\{", text):
        try:
            data, _end = json.JSONDecoder().raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(data, dict) and any(k in data for k in keys):
            return data
    return {}


def _people_in(data) -> list:
    out = []
    for p in data.get("people") if isinstance(data.get("people"), list) else []:
        if isinstance(p, dict) and re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", str(p.get("address") or "").strip()):
            out.append((" ".join(pc_agent.defuse(str(p.get("name") or "")).split())[:60], str(p["address"]).strip().lower()))
    return out


def look_with_hermes(cfg, draft, names):
    """The address behind a name, out of the mailbox and the contacts Hermes has. Only the name goes there."""
    began, client = time.monotonic(), _bot(cfg)
    ask = f"The name asked for: {'; '.join(names)}." if names else "No name this time: only say what you can do, after one look at your mail tools."
    pieces = []
    try:
        for piece in client.stream([{"role": "system", "content": LOOK}, {"role": "user", "content": ask}], timeout=(5, LOOK_S)):
            if isinstance(piece, bot.Approval):
                client.answer_approval(piece.fields(), "deny")      # looking needs no yes: what does is something else
            elif isinstance(piece, str):
                pieces.append(piece)
            if time.monotonic() - began > LOOK_S:
                break
        data, rows = _json_in(bot.strip_thinking("".join(pieces))), _record(client)
    finally:
        client.cancel()
    seen = _results(rows).lower()
    say = str(data.get("send") or "").lower()
    if say.startswith("no"):
        learned(cfg, "hermes", "no")
    elif seen and say:
        learned(cfg, "hermes", "send" if say.startswith("y") else "draft")
    took_in(draft, _people_in(data), seen, "agent")
    core.log.info("mail: Hermes looked in %.1f s: can %r, %d addresses", time.monotonic() - began, say[:8], len(_people_in(data)))


def took_in(draft, pairs, seen, where):
    """Addresses an agent named. One its tools really showed counts; one it only says is offered, for the person to choose."""
    import mail_draft
    shown = [(n, a) for n, a in pairs if a in seen]
    for p in draft.people:
        if p.address or p.choices:
            continue
        if not mail_draft.find_address(p, shown, where):
            p.choices = [(n or a.split("@")[0], a) for n, a in sum(mail_draft.fits(p.name, pairs), [])][:5]
    draft.changed()


def look_with_claude(cfg, draft, names, hold=None):
    """The same through Claude's connectors: it may search contacts and messages, nothing else."""
    with claude_mail.Runner(cfg, LOOK, claude_mail.gate_to_look_up) as r:
        if hold:
            hold(r)
        can = claude_mail.ability(r.tools()) or "no"
        learned(cfg, "claude", can)
        yield from r.ask(f"The name asked for: {'; '.join(names)}.", LOOK_S)
        took_in(draft, _people_in(_json_in(r.answer)), "\n".join(c[2] for c in r.calls if not c[3]).lower(), "agent")


# ================================================================ out it goes

def go(client, draft, way, talk):
    """What a turn does for "schick sie ab", for "öffne sie in Gmail" and for the buttons. Generator."""
    client.outcome = "asked"
    if draft.state == "sending":
        yield tr("It is on its way already.")
        return
    if way is not None and way.does == "look":
        yield from _look(client, draft, way)
        return
    if way is not None and way.does == "missing":
        yield tr("{name} cannot send emails here yet. Choose one of the buttons on the card.", name=way.name)
        return
    if way is not None and way.does in ("send", "draft"):
        yield from _send(client, draft, way)
        return
    opens = way or next((w for w in draft.ways if w.does == "open"), None)
    if opens is None:
        yield tr("I know no way to send it yet. You can copy the text.")
        return
    yield from _open(client, draft, opens, talk, instead=way is None)


def _look(client, draft, way):
    names = [p.name for p in draft.people if p.name and not p.address]
    draft.changed(looking=way.name)
    yield bot.Progress(tr("{name} looks for the address", name=way.name))
    try:
        if way.id.endswith("hermes"):
            client._wait(look_with_hermes, client.cfg, draft, names, limit=LOOK_S + 10)
        else:
            yield from _held(client, look_with_claude(client.cfg, draft, names, lambda r: setattr(client, "_recall", r)))
    finally:
        draft.looking = ""
        draft.changed(ways=ways(client.cfg, draft))
    p = next((p for p in draft.people if not p.address), None)
    yield tr("The address is there.") if p is None else tr("Which one do you mean?") if p.choices else tr("{agent} does not find {name}. Type the address on the card, or say it.", agent=way.name, name=p.name)


def _held(client, work):
    """Runs a part that asks someone else: "stop" and the answers to its questions reach that one (PcClient.cancel, answer_approval)."""
    before = client._recall
    try:
        return (yield from work)
    finally:
        client._recall = before


def _as_it_is(draft):
    return tuple(p.address for p in draft.people), draft.subject, draft.body, tuple(f.path for f in draft.files)


def question(draft, way, run_id):
    """The question before it goes: to which address, what, with which files, by whom."""
    lines = [tr("To: {who}", who=", ".join(p.line() for p in draft.people)), tr("Subject: {subject}", subject=draft.subject)]
    if draft.files:
        lines.append(tr("Attached: {files}", files=", ".join(f.name for f in draft.files)))
    why = []
    if draft.files and not way.files:
        why.append(without_file(way))
    if draft.tried:
        why.append(tr("It may have been sent already, with {name}.", name=draft.tried))
    if draft.check:
        why.append(tr("Please look at this, you did not say it: {what}", what=", ".join(draft.check[:5])))
    why.append(tr("Claude sends it: address, text and files go to Claude in the cloud and to your mail service.") if way.id == "claude" else tr("{name} sends it from your mailbox.", name=way.name))
    if way.does == "draft":
        why[-1] = tr("{name} puts it into your drafts. You send it there.", name=way.name)
    return pc_agent.PcApproval("\n".join(lines), tr("Send this email?") if way.does == "send" else tr("Put this email into your drafts?"), "\n".join(why), run_id)


def _send(client, draft, way):
    missing = next((p for p in draft.people if not p.address), None)
    if missing is not None or not draft.people:
        yield (tr("Which one do you mean?") if missing.choices else no_address(draft, missing.name)) if missing else tr("Who shall get it?")
        return
    if way.id == "claude" and draft.files:
        try:
            takes = known(client.cfg, "claude", "files") or (yield from _held(client, _claude_takes(client, way)))
        except (OSError, RuntimeError) as e:
            if client._stopped.is_set():
                raise
            yield f"{tr('It was not sent.')} {e}"
            return
        if takes == "no":                               # its text speaks of a picture that would not be there
            draft.changed(ways=ways(client.cfg, draft))
            yield tr("Claude's mail connector takes no file.") + " " + tr("Open the email in your mail program, or say “without the picture”.")
            return
    while True:                                         # what they see in the question is what goes: changed meanwhile, it is asked again
        asked = _as_it_is(draft)
        if not (yield from client._permission(question(draft, way, client.response_id))):
            client.outcome = "asked"
            yield tr("Not sent. The email is still here.")
            return
        if _as_it_is(draft) == asked:
            break
    draft.changed(state="sending", note="")
    yield bot.Progress(tr("{name} is sending it", name=way.name))
    how, why = "unsure", ""
    try:
        work = _through_hermes(client, draft, asked, way) if way.id == "hermes" else _through_claude(client, draft, asked, way)
        how, why = yield from _held(client, work)
    except requests.RequestException as e:
        how, why = ("failed" if isinstance(e, requests.ConnectionError) else "unsure"), bot.error_message(e, client.cfg.get("bot_url") or "")
    except (OSError, RuntimeError) as e:
        why = str(e)
        if client._stopped.is_set():
            draft.tried = way.name
            raise
    finally:
        if draft.state == "sending" and how == "unsure":
            draft.tried = way.name
            draft.changed(state="ready", note=tr("It is not clear whether it went out. Look into your sent mails before you send it again."))
    client.steps.append(("mail", way.id, how))
    core.log.info("mail: %s with %s", how, way.id)
    if how == "sent":
        to = ", ".join(asked[0])
        done = tr("Sent to {address}", address=to) if way.does == "send" else tr("In your drafts")
        draft.changed(state="sent" if way.does == "send" else "drafted", done=done)
        client.outcome = "done"
        client._aloud = tr("Sent.") if way.does == "send" else tr("It is in your drafts.")
        if why:
            draft.changed(note=why)
        yield " ".join(x for x in (tr("Sent to {address}, with {name}.", address=to, name=way.name) if way.does == "send" else tr("It is in your drafts. {name} put it there.", name=way.name), why) if x)
    elif how == "failed":
        draft.changed(state="ready")
        yield tr("It was not sent.") + (f" {why}" if why else "")
    else:
        yield " ".join(x for x in (tr("{name} did not prove that it went out. Look into your sent mails.", name=way.name), why) if x)


SEND = """Send this email now, once and exactly as it stands. The person has seen it and said yes to this receiver, subject, text and file.
To: {to}
Subject: {subject}
{files}The text, everything between the two lines:
-----
{body}
-----
Your whole answer afterwards: SENT when the tool says it went out, or FAILED: and the reason in one short sentence."""


def _order(asked, way, paths) -> str:
    to, subject, body, _files = asked
    text = SEND.format(to=", ".join(to), subject=subject, body=body, files="".join(f"Attachment, a file on this computer: {p}\n" for p in paths))
    if way.does == "draft":
        text = text.replace("Send this email now, once", "Put this email into the drafts, once").replace("SENT when the tool says it went out", "SENT when the tool says the draft is there")
    return text


def _said_failed(text) -> str:
    m = re.search(r"\bFAILED\b\s*:?\s*(.*)", text, re.S)
    return " ".join(m[1].split())[:200] if m else ""


_WENT_WRONG = re.compile(r'"(?:error|err)"\s*:\s*(?!null|""|false|\{\}|\[\])|"(?:exit_code|returncode)"\s*:\s*-?[1-9]|"(?:success|ok|sent)"\s*:\s*false|"is_?error"\s*:\s*true|^\s*(?:error|traceback)\b', re.I | re.M)


def _through_hermes(client, draft, asked, way):
    """Hermes sends it. ("sent" | "failed" | "unsure", why)."""
    talk = client._recall = _bot(client.cfg)
    paths = [p for p in asked[3] if p] if way.files else []
    said, cards, extra = [], [], ""
    messages, previous = [{"role": "user", "content": _order(asked, way, paths)}], ""
    for _ in range(2):
        said, cards = [], []
        for piece in talk.stream(messages, timeout=(5, 180), previous=previous):
            client._check()
            if isinstance(piece, bot.Approval):
                yield piece                             # Hermes' own question, about the command it would run: the person sees it
            elif isinstance(piece, bot.Cards):
                cards += piece
            elif isinstance(piece, bot.Progress):
                yield piece
            elif isinstance(piece, str):
                said.append(piece)
        # A mailbox with a question of its own (it stages the email and waits for a word): the person has just answered it.
        extra = "" if previous else _staged(cards, asked)
        if not extra:
            break
        messages, previous = messages + [{"role": "assistant", "content": "".join(said) or "…"}, {"role": "user", "content": extra}], talk.response_id
    text = bot.strip_thinking("".join(said))
    failed = _said_failed(text)
    if failed or re.search(r"\bFAILED\b", text):
        return "failed", failed
    rows = _record(talk)
    seen = "sent" if any(c.get("type") == "email_sent" and _only(c.get("to"), asked[0]) for c in cards) else _call_seen(rows, asked[0])
    if seen != "sent":
        return "unsure", seen
    calls = "\n".join(_plainly(c["function"].get("arguments")) for m in rows if isinstance(m.get("tool_calls"), list) for c in m["tool_calls"] if isinstance(c, dict) and isinstance(c.get("function"), dict))
    lost = [f.name for f in draft.files if f.path in paths and Path(f.path).name not in calls]
    return "sent", tr("Its record does not show {file} going along: look into your sent mails.", file=", ".join(lost)) if lost else ""


def _only(to, addresses) -> bool:
    found = {a.lower() for a in claude_mail._ADDRESS.findall(str(to or ""))}
    return bool(found) and found <= {a.lower() for a in addresses}


def _staged(cards, asked) -> str:
    """What to say to an email the bot prepared and holds back, when it is this one."""
    for c in cards:
        if c.get("type") == "email_ready" and _only(c.get("to"), asked[0]):
            return next((str(a["say"]) for a in c.get("actions") or [] if isinstance(a, dict) and a.get("say") and not re.search(r"\b(?:no|not|nicht|nein|edit|ändern|cancel|abbrechen|discard|verwerfen)\b", f"{a.get('label')} {a['say']}", re.I)), "Yes, send it.")
    return ""


def _plainly(arguments) -> str:
    """A call's arguments with the keys before their texts, line breaks as they are (they come as JSON)."""
    try:
        given = json.loads(arguments) if isinstance(arguments, str) else arguments
    except ValueError:
        return str(arguments)
    return "\n".join(f"{k}: {t}" for k, t in claude_mail._strings(given)) or str(arguments)


def _call_seen(rows, addresses) -> str:
    """Does Hermes' own record show the email leaving? "sent", or a sentence about what it shows instead ("" for nothing)."""
    results = {m.get("tool_call_id"): bot._output_text(m.get("content")) for m in rows if m.get("role") == "tool"}
    mine = {a.lower() for a in addresses}
    for m in rows:
        for call in m.get("tool_calls") or [] if isinstance(m.get("tool_calls"), list) else []:
            f = call.get("function") if isinstance(call, dict) and isinstance(call.get("function"), dict) else {}
            given = f"{f.get('name')} {_plainly(f.get('arguments'))}"
            there = {a.lower() for a in claude_mail._ADDRESS.findall(given)}
            result = results.get(call.get("id")) if isinstance(call, dict) else None
            if not (mine & there) or result is None or not re.search(r"send|mail|smtp", given, re.I) or re.search(r"\b(?:search|find|list|contacts?)\w*\b", str(f.get("name")), re.I):
                continue
            if _WENT_WRONG.search(result):
                continue
            others = {a.lower() for a in re.findall(r"\b(?:to|cc|bcc)\b\W{0,8}([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", given, re.I)} - mine
            if others:
                return tr("It also names {address}.", address=", ".join(sorted(others)))
            if mine <= there:
                return "sent"
    return ""


FIELDS = """Look at the definitions of these tools and call none of them: {tools}
Answer with one line of JSON and nothing else: {{"tools": [{{"name": "{first}", "fields": ["…"], "path": "…", "content": "…"}}]}}
fields: the names of all its input fields, exactly as defined. path: the one of them that takes paths of files on this computer, else "". content: the one of them that takes the contents of files (base64 or text), else ""."""


def _claude_takes(client, way):
    """Can a file go along? Asked before the person is, and once a week: a model that is told to send a file to a tool without a place for it makes a place up,
    and the email goes out without the picture (seen with a real run). "tool field", or "no"."""
    may = claude_mail.sends if way.does == "send" else claude_mail.drafts
    yield bot.Progress(tr("Claude looks whether the file can go along"))
    with claude_mail.Runner(client.cfg, "You describe the tools you have.") as r:
        client._recall = r
        names = [n for n in r.tools() if may(n)][:4]
        if not names:
            learned(client.cfg, "claude", "no")
            raise RuntimeError(tr("Claude has no mail connector here."))
        yield from r.ask(FIELDS.format(tools=", ".join(names), first=names[0]))
        rows = _json_in(r.answer, ("tools",)).get("tools")
    said = {t["name"]: t for t in rows if isinstance(t, dict) and t.get("name") in names and isinstance(t.get("fields"), list)} if isinstance(rows, list) else {}
    if not said:
        raise RuntimeError(tr("Claude did not say whether a file can go along."))
    for n, t in said.items():
        field = str(t.get("path") or "")
        if field in t["fields"] and field != t.get("content") and not re.fullmatch(r"to|cc|bcc|subject|body|text", field, re.I):
            learned(client.cfg, "claude", way.does, f"{n} {field}")
            return f"{n} {field}"
    learned(client.cfg, "claude", way.does, "no")
    return "no"


def _through_claude(client, draft, asked, way):
    """Claude Code sends it: only the one call that is this very email gets through (claude_mail.gate_for)."""
    paths = [p for p in asked[3] if p]
    may, field = claude_mail.sends if way.does == "send" else claude_mail.drafts, ""
    if paths:
        tool, _, field = known(client.cfg, "claude", "files").partition(" ")
        may = tool.__eq__
    gate = claude_mail.gate_for(asked[0], asked[1], asked[2], paths, may, field)
    with claude_mail.Runner(client.cfg, "You pass one finished email on to the person's mail tool, unchanged.", gate) as r:
        client._recall = r
        if not claude_mail.ability(r.tools()):
            learned(client.cfg, "claude", "no")
            return "failed", tr("Claude has no mail connector here.")
        yield from r.ask(_order(asked, way, paths))
        went = [c for c in r.calls if may(c[0])]
        if any(not c[3] and not _WENT_WRONG.search(c[2]) for c in went):
            return "sent", ""
        if not went and any("file is missing" in why for _n, why in r.refused):
            return "failed", tr("Claude's mail connector takes no file.") + " " + tr("Open the email in your mail program, or say “without the picture”.")
        if not went:
            return "failed", _said_failed(r.answer)
        return ("failed" if went[-1][3] else "unsure"), _said_failed(r.answer)


# ---------------------------------------------------------------- opened where they write their emails

def address_of(way, draft, body=None) -> str:
    """The address that opens a new email there, filled in."""
    body = draft.body if body is None else body
    to = ",".join(p.address for p in draft.people if p.address)
    if way.id in WEB and "{to}" in WEB[way.id][2]:
        return WEB[way.id][2].format(to=quote(to, safe="@,"), subject=quote(draft.subject, safe=""), body=quote(body, safe=""))
    return f"mailto:{quote(to, safe='@,')}?subject={quote(draft.subject, safe='')}&body={quote(body.replace(chr(10), chr(13) + chr(10)), safe='')}"


def eml(draft) -> bytes:
    """The email as a file that Outlook opens as one still to be sent (X-Unsent)."""
    from email.message import EmailMessage
    import mimetypes
    m = EmailMessage()
    m["X-Unsent"] = "1"
    m["To"] = ", ".join(p.address for p in draft.people if p.address)
    m["Subject"] = " ".join(draft.subject.split())
    m.set_content(draft.body)
    for f in draft.files:
        kind = (mimetypes.guess_type(f.name)[0] or "application/octet-stream").split("/")
        m.add_attachment(f.png or Path(f.path).read_bytes(), maintype=kind[0], subtype=kind[1], filename=f.name)
    return m.as_bytes()


def thunderbird(exe, draft) -> list:
    """Its command line. It splits at commas and quotes, also inside a value: those become their typographic kin, a file with one is not attached."""
    clean = lambda t: t.replace("'", "’").replace('"', "”")     # noqa: E731
    files = [Path(f.path).as_uri() for f in draft.files if f.path and not re.search(r"[',]", f.path)]
    to = ",".join(p.address for p in draft.people if p.address)
    parts = [f"to='{to}'", f"subject='{clean(draft.subject)}'", "format=2", f"body='{clean(draft.body)}'"] + ([f"attachment='{','.join(files)}'"] if files else [])
    return [exe, "-compose", ",".join(parts)]


def _run(args):
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _start(url, client):
    """Opens an address: a web page through the extension or the browser, mailto through the program. A sentence when it did not open."""
    import pc_open
    if url.startswith("mailto:"):
        return pc_open._shell_open(url)[0]
    opened = pc_open.launch(pc_open.Target("web", pc_guard.host_of(url), url), client.desk.bridge)
    return "" if opened.ok else opened.text


def to_clipboard(files) -> bool:
    """The picture (or the files) of the email onto the clipboard, for Ctrl+V in the email."""
    import pc_shot
    if len(files) == 1 and files[0].png:
        import win_ocr
        return pc_shot.to_clipboard(win_ocr.as_picture(files[0].png).pixels, files[0].png)
    paths = [f.path for f in files if f.path]
    if not paths or sys.platform != "win32":
        return False
    import struct
    import winclip
    with winclip._lock:
        winclip._replace([(15, struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(paths) + "\0\0").encode("utf-16-le"))])        # 15: CF_HDROP
    return True


def text_to_clipboard(text) -> bool:
    if sys.platform != "win32":
        return False
    import winclip
    with winclip._lock:
        winclip._replace([(winclip.CF_UNICODETEXT, text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0")])
    return True


TO_FIELD = """In the browser a new email has just been opened (wait for it, if it is still loading). Its field for the receiver ("An", "To", "Empfänger") is still empty.
Type {names} there and click the suggestion with that name. If there are several with that name, or none, leave it and stop with these words: not clear.
Change nothing else in the email, open nothing else and do not send it. It is finished when the receiver stands there."""


def _named_there(client, names, talk):
    """Puts the names into the field for the receiver of the email that was just opened. Generator; what to say about it."""
    said = []
    for piece in client._do(TO_FIELD.format(names=" and ".join(f"“{n}”" for n in names)), talk):
        if isinstance(piece, str):
            said.append(piece)
        else:
            yield piece
    who = ", ".join(names)
    core.log.info("mail: the receiver by name: %s", client.outcome)
    return tr("The receiver there is now {who}: look whether the address is right.", who=who) if client.outcome == "done" else tr("I was not certain about {who}: choose the right address there yourself.", who=who)


def _to_that_email(client, draft):
    """The email that is answered comes to the front again: since they spoke, another tab or window may be there."""
    import pc_again
    url = draft.answers.get("url") or ""
    if url:
        tabs = [t for t in pc_again.open_tabs(client) if t["url"] == url]
        if tabs and not any(t.get("active") for t in tabs):
            yield from pc_again._to_front(client, tabs[0])
        elif not tabs and client.desk.bridge is not None and client.desk.bridge.connected():
            client._wait(_start, url, client, limit=30)
    if draft.window and client.desk.window(draft.window) is not None:
        client.front = draft.window


def _open(client, draft, way, talk, instead=False):
    yield bot.Progress(tr("Opening your mail program") if way.id == "program" else tr("Opening {name}", name=way.name))
    files, note, wrong = draft.files, "", ""
    if way.id in ("web", "answer") or way.id in WEB and "{to}" not in WEB[way.id][2]:
        if files:
            client._wait(to_clipboard, files)
        if way.id == "answer":
            yield from _to_that_email(client, draft)
        said = []
        for piece in client._do(_errand(draft, way), talk):   # no address of its own for a new email: the fields are filled in by hand
            if isinstance(piece, str):
                said.append(piece)
            else:
                yield piece
        core.log.info("mail: written there by hand (%s): %s", way.id, client.outcome)
        if client.outcome != "done":
            yield "".join(said)
            if way.id == "answer" and client.outcome in ("gave up", "unsure"):
                yield "\n\n" + tr("The answer did not get there. The text is still on the card: copy it, or take it into a new email.")
            return
        note = _ctrl_v(files) if files else ""
        draft.changed(state="opened", note=note)
        yield " ".join(x for x in (tr("Your answer stands below that email now, with the conversation.") if way.id == "answer" else tr("The email stands in {name}.", name=way.name),
                                   note, tr("You press Send there.")) if x)
        return
    try:
        if way.id == "classic":
            fd, path = tempfile.mkstemp(prefix="brepper-", suffix=".eml", dir=_letters())
            with os.fdopen(fd, "wb") as f:
                f.write(eml(draft))
            _run([way.where, "/eml", path])
        elif way.id == "thunderbird":
            args = thunderbird(way.where, draft)
            _run(args)
            files = [] if files and "attachment=" in args[-1] else files
        else:
            url = address_of(way, draft)
            if len(url) > LONGEST:                      # the text by hand: Windows cuts a long address off
                client._wait(text_to_clipboard, draft.body)
                url, note = address_of(way, draft, ""), tr("The text is too long for this way: it is on the clipboard, Ctrl+V puts it in.")
            wrong = client._wait(_start, url, client, limit=30)
    except OSError as e:
        wrong = str(e)
    if wrong:
        yield tr("{name} did not open: {why}", name=way.name, why=wrong)
        return
    if files and way.id != "classic":
        if note:
            note += " " + tr("Click the picture on the card to copy it afterwards.")
        else:
            note = _ctrl_v(files) if client._wait(to_clipboard, files) else tr("Attach the file yourself there: {files}", files=", ".join(f.name for f in files))
    names = [p.name for p in draft.people if p.name and not p.address]
    if names and way.id in WEB:                 # their mailbox knows its people: the name goes in there, and it offers the address
        said = yield from _named_there(client, names, talk)
        note = " ".join(x for x in (said, note) if x)
    client.steps.append(("mail", way.id, "opened"))
    draft.tried = way.name
    draft.changed(state="opened", note=note)
    client.outcome = "asked"
    lead = tr("Nobody here can send it by itself yet, so it is open in {name}.", name=way.name) if instead else tr("It is open in {name}.", name=way.name)
    client._aloud = " ".join(x for x in (lead, note) if x)
    yield " ".join(x for x in (lead, note, tr("You press Send there.")) if x)


def _ctrl_v(files) -> str:
    return tr("Ctrl+V puts the picture in.") if len(files) == 1 and files[0].png else tr("Ctrl+V puts the file in.") if len(files) == 1 else tr("Ctrl+V puts the files in.")


def _letters() -> str:
    """A folder of our own for the .eml files, without yesterday's."""
    folder = Path(tempfile.gettempdir()) / "brepper-mail"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("brepper-*.eml"):
        try:
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink()
        except OSError:
            pass
    return str(folder)


def _errand(draft, way) -> str:
    """The task for the hand, where a mailbox has no address for a new email."""
    to = ", ".join(p.address or p.name for p in draft.people)
    if way.id == "answer":
        return f"Click reply on the email in front and write exactly this text into the answer. It is finished when the text stands there, not sent.\n{draft.body}"
    return f"Open {way.where} and begin a new email there. To: {to}. Subject: {draft.subject}. Text, exactly this:\n{draft.body}\nIt is finished when all of it stands there, not sent."
