"""Ways that worked: how a task was done last time, so that the next one like
it does not have to look for the way again.

A way is kept only when the task was finished and the screen proved it. It
says what was clicked, by what it is and its name (menu "Mehr", tab "Konto"),
in the order that led there. It never says what was typed or chosen, no
numbers, no addresses, and no names of rows, letters or files: they belong to
the person. What the task itself names is kept as just that ("the switch the
task names"). Of the task's own words only everyday ones for doing something
can be read there; of the others there is a fingerprint, to know the task
again. Of a program or site Brepper keeps out of nothing is kept (pc_agent.py
does not offer it).

For the model a way is a line of advice beside the screen, no order: each step
is still looked at, checked and judged like any other (pc_guard.py). A way
that did not help twice is forgotten.

One small SQLite file on this computer. The person can see what is in it and
erase it: listed(), clear(). Setting: pc_learn.

No Qt. Any thread.
"""
import hashlib
import json
import random
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing

import core

KEEP_DAYS = 180                 # a way nobody took for so long is gone
MOST = 400                      # so many ways at most; the oldest go first
STEPS = 10                      # a longer way is no advice any more
ALIKE = 0.6                     # so much of the words of the old task the new one has to have; what names something counts double
FAILS = 2                       # so often in a row it did not help: forgotten

# What a click on it says without saying anything about the person. Rows, cards, cells and files are theirs.
PLAIN = {"button", "tab", "menu", "menuitem", "menu item", "dropdown", "combobox", "checkbox", "switch", "radio", "field", "searchbox",
         "textbox", "slider", "spinbutton", "menuitemcheckbox", "menuitemradio", "link"}
# Words of a task that say what is to be done and nothing about whom or what. Compared without endings.
DOING = """aktivier änder anleg anmach anseh antwort anzeig aufklapp aufmach ausfüll ausmach ausschalt auswähl einschalt einstell eintrag entfern erstell
 filter find geh hak herunterlad hinzufüg hol klapp klick kopier leer leg lies lösch mach merk nenn neu öffn ordn sag schalt schau schick schließ schreib setz
 sortier speicher spiel start stell such teil tipp trag umschalt umstell vergleich verschieb wähl wechsel zeig
 ab an auf aus ein um weg zu zurück alle alles nächst letzt erst zweit dritt hell dunkel laut leis größer kleiner groß klein
 seite datei ordner fenster programm menü einstellung bild video ton schrift farbe sprache suche liste tabelle formular
 nachricht termin aufgabe notiz kontakt eintrag filter preis artikel ergebnis kategorie warenkorb profil konto
 activate add answer change check choose click close compare copy create delete disable download enable fill filter find go hide list make move
 open pick play press put read remove rename reply save scroll search select send set show sort start stop switch tell tick turn type uncheck write
 on off up down back all next last first second third dark light bigger smaller
 page file folder window program menu setting settings picture video sound font color colour language list table form
 message appointment task note contact entry price article result category basket cart profile account""".split()
SMALL = set("""aber auch bei bin bis bitte dann das dass dem den der des dich die dir doch dort du ein eine einem einen einer eines er es für hat hier ich ihm
 ihr im in ist ja jetzt kann kannst könntest mal man mein meine meinem meinen meiner mich mir mit nach nicht noch nur oder ob schon sein sie sind so und uns
 unter vom von vor war was wenn wer wie wir wird wo würdest zum zur über
 a an and are as at be but by can could do for from get has have he her here his how i if into is it its just like me my need no not of or our out please she
 so some than that the their them then there these they this to us want was we what when where which who will with would you your""".split())
_lock = threading.Lock()


def _plain(text) -> str:
    text = unicodedata.normalize("NFC", text or "").casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def _stem(word) -> str:
    """Without its endings: "Einstellungen" and "Einstellung", "schalte" and "schaltest"."""
    while True:
        end = next((e for e in ("ungen", "ung", "ern", "en", "er", "es", "em", "st", "e", "n", "t", "s") if word.endswith(e) and len(word) - len(e) >= 4), "")
        if not end:
            return word
        word = word[:-len(end)]


_DOING = {_stem(_plain(w)) for w in DOING}


def path():
    return core.DATA_DIR / "pc_ways.db"


def _open(where=None):
    where = where or path()
    where.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(where, timeout=2, isolation_level=None)
    c.execute("pragma journal_mode=wal")
    c.execute("pragma secure_delete=on")
    if not c.execute("pragma user_version").fetchone()[0]:          # what the fingerprints of words are made with, in this file alone
        c.execute(f"pragma user_version={random.SystemRandom().randrange(1, 2**31)}")
    c.execute("create table if not exists ways(id integer primary key, place text not null, words text not null, steps text not null, "
              "good integer not null default 1, bad integer not null default 0, last integer not null, unique(place, words))")
    return c


# ---------------------------------------------------------------- what of a task may be kept
def words_of(goal, salt, typed=()) -> list:
    """The words of a task by which one like it is known again: those for
    doing something as they are, of the others a fingerprint ("#1f…"). What
    was typed or chosen is not among them, nor anything with a figure in it."""
    mine = {w for t in typed for w in _plain(t).split()}
    out = set()
    for w in _plain(goal).split():
        if w in mine or w in SMALL or re.search(r"\d", w):
            continue
        s = _stem(w)
        out.add(s if s in _DOING else "#" + hashlib.sha256(f"{salt} {s}".encode()).hexdigest()[:8])
    return sorted(out)


def _salt(c) -> int:
    return c.execute("pragma user_version").fetchone()[0]


def step_of(action, role="", name="", goal="", enter=False) -> dict:
    """One step as it may be kept. name: of the control, or the keys. A name
    of None: it cannot be kept, and a way with it neither."""
    if action == "press":
        keys = name.lower().replace(" ", "")
        return {"do": "press", "role": "keys", "name": keys if len(keys) > 1 and re.fullmatch(r"[a-z0-9]+(?:\+[a-z0-9]+)*", keys) else None}
    name = re.sub(r"\s+", " ", name or "").strip()
    theirs = role not in PLAIN or not name or len(name) > 40 or re.search(r"\d|@|://|[<>{}\[\]\"]", name)
    if role == "link" and not theirs and len(name.split()) > 4:       # a headline
        theirs = True
    step = {"do": action, "role": role if re.fullmatch(r"[a-z ]{1,20}", role or "") else "control"}
    if not theirs:
        step["name"] = name
    elif set(_plain(name).split()) & set(_plain(goal).split()):
        step["name"] = ""                   # the one the task names: which that is, the next task says
    else:
        step["name"] = None                 # one of theirs that the task did not name: the way is no use without it
    if enter:
        step["enter"] = True
    return step


def _theirs(name, about) -> bool:
    """Does the name of a control say whom or what this one task was about? A
    menu "Einstellungen" does not, though the task says the word too."""
    words = [w for w in _plain(name).split() if len(w) > 2]
    hits = sum(w in about for w in words)
    return hits > 0 and (hits * 2 >= len(words) or bool(re.search(r"\b(?:an|von|für|mit|zu|to|from|for|with|of|by)\b", name, re.I)))


def _likeness(old, new) -> float:
    weight = {w: 2 if w.startswith("#") else 1 for w in old}
    return sum(n for w, n in weight.items() if w in new) / max(sum(weight.values()), 1)


# ---------------------------------------------------------------- keeping and asking
def keep(place, goal, steps, typed=(), where=None) -> bool:
    """A task that was finished here. steps: step_of() of each step that led
    there, without the detours."""
    if not place or not steps or len(steps) > STEPS or any(s.get("name") is None for s in steps):
        return False
    mine = {w for t in typed for w in _plain(t).split() if len(w) > 2}
    # What holds a word that was typed, or one of the task that says whom or what ("Nachricht an Anna"), is told as "the one the task names".
    about = mine | {w for w in _plain(goal).split() if len(w) > 2 and _stem(w) not in _DOING}
    steps = [{**s, "name": ""} if s["do"] != "press" and _theirs(s["name"], about) else s for s in steps]
    if not any(s["name"] for s in steps):
        return False                        # says nothing the next task does not say itself
    now, steps = int(time.time()), json.dumps(steps, ensure_ascii=False)
    with _lock, closing(_open(where)) as c:
        words = words_of(goal, _salt(c), typed)
        if len(words) < 2:
            return False
        words = json.dumps(words, ensure_ascii=False)
        had = c.execute("select id, steps from ways where place=? and words=?", (place, words)).fetchone()
        if had is None:
            c.execute("insert into ways(place, words, steps, last) values(?, ?, ?, ?)", (place, words, steps, now))
        elif had[1] == steps or len(json.loads(steps)) <= len(json.loads(had[1])):
            c.execute("update ways set steps=?, good=good+1, bad=0, last=? where id=?", (steps, now, had[0]))
        c.execute("delete from ways where last<?", (now - KEEP_DAYS * 86400,))
        c.execute("delete from ways where id not in (select id from ways order by last desc limit ?)", (MOST,))
    return True


def ask(place, goal, where=None) -> tuple:
    """(id, the way in words for the model) for a task like one done here
    before; (0, "") when there is none."""
    if not place or not (where or path()).exists():
        return 0, ""
    with _lock, closing(_open(where)) as c:
        rows = c.execute("select id, words, steps, good from ways where place=? and bad<?", (place, FAILS)).fetchall()
        said = words_of(goal, _salt(c))
    best, most = None, 0.0
    for id_, words, steps, good in rows:
        steps = json.loads(steps)
        like = _likeness(json.loads(words), said)
        if like >= ALIKE and (like, good) > (most, best[2] if best else 0):
            best, most = (id_, steps, good), like
    if best is None:
        return 0, ""
    return best[0], " → ".join(_say(s) for s in best[1])


def _say(step) -> str:
    if step["do"] == "press":
        return "press " + step["name"]
    what = f'{step["role"]} "{step["name"]}"' if step["name"] else f'the {step["role"]} the task names'
    return {"type": f"type into {what}" + (" and press Enter" if step.get("enter") else ""), "choose": f"choose in {what}", "double": f"double click {what}"}.get(step["do"], f"click {what}")


def helped(id_, well, where=None):
    """Whether the task that was given this way was finished."""
    if not id_:
        return
    with _lock, closing(_open(where)) as c:
        if well:
            c.execute("update ways set bad=0, last=? where id=?", (int(time.time()), id_))
        else:
            c.execute("update ways set bad=bad+1 where id=?", (id_,))
            c.execute("delete from ways where id=? and bad>=?", (id_, FAILS))


# ---------------------------------------------------------------- for the person
def listed(where=None) -> list:
    """All that is kept, the newest first: {id, place, words, others, way,
    times, last, names}. others: of so many words there is only a fingerprint;
    names: what was clicked, "" where only the task named it."""
    if not (where or path()).exists():
        return []
    with _lock, closing(_open(where)) as c:
        rows = c.execute("select id, place, words, steps, good, last from ways order by last desc, id desc").fetchall()
    return [{"id": i, "place": p, "words": [x for x in json.loads(w) if x[0] != "#"], "others": sum(x[0] == "#" for x in json.loads(w)),
             "way": [_say(s) for s in json.loads(st)], "names": [s["name"] for s in json.loads(st)], "times": g, "last": t} for i, p, w, st, g, t in rows]


def clear(id_=None, place=None, where=None) -> int:
    """Forgets one way, those of a place, or all of them; how many."""
    if not (where or path()).exists():
        return 0
    with _lock, closing(_open(where)) as c:
        if id_ is not None:
            n = c.execute("delete from ways where id=?", (id_,)).rowcount
        elif place is not None:
            n = c.execute("delete from ways where place=?", (place,)).rowcount
        else:
            n = c.execute("delete from ways").rowcount
            c.execute("vacuum")
        c.execute("pragma wal_checkpoint(truncate)")
    return n
