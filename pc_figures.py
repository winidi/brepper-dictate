"""Where "Do it" says a figure, it stood on the screen or the program worked it out (reckon.py). These functions bring the two
together: what has to be counted on which pages, and which figures an answer may hold.

    sum_of(agent, said)             "Was sind 19 Prozent von 1249?" at once, without a model; "" when it is something else
    passes(agent, view)             while a task has to count something: keeps the text of every page it comes by
    count(agent, question, view)    the reckon.Tally of all those pages, None when nothing has to be counted
    typed(agent, text, goal)        what goes into a field, calculations filled in -> (text, what is wrong)
"""
import re
from dataclasses import replace
from datetime import date, datetime, timedelta

import core
import local_model
import reckon

PAGES, LONGEST = 10, 60000
LEADS_ON = re.compile(r"\b(?:nächste\w*|vorherige\w*|vorige\w*|weiter|zurück|mehr (?:laden|anzeigen)|ältere|neuere|seite \d+|next|previous|prev|older|newer|more|page \d+)\b|^[<>«»‹›→←]+$", re.I)


def lang_of(text) -> str:
    import speech_out
    return speech_out.language_of(text or "")


_BY = r"(?:\s+(?:gerade|jetzt|denn|eigentlich|heute|bitte|now|right now|today|please|noch))*\s*[?.!]*\s*$"
_CLOCK = re.compile(r"^\W*(?:(?:sag|sagst du|kannst du|weißt du|tell|can you|do you know)\b[\w\s,]*?\s)?(?:wie ?spät (?:ist es|es ist|haben wir)|wie ?viel uhr (?:ist es|es ist|haben wir)|what(?:'s| is)? (?:the )?time(?: is it| it is)?)" + _BY, re.I)
_DATE = re.compile(r"^\W*(?:welche[rsn]? (?:wochen)?(?:tag|datum) (?:ist|haben wir|heute ist)|den wievielten haben wir|der wievielte ist|what(?:['’]s| is)? (?:the |today['’]?s )?(?:day|date)(?: is it| it is)?)" + _BY, re.I)
_WEEK = re.compile(r"^\W*(?:welche (?:kalender)?woche (?:ist|haben wir)|what (?:calendar )?week is it)" + _BY, re.I)
_UNTIL = re.compile(r"\b(?:wie ?viele?|how many)\s+(?P<what>tage?|wochen|nächte|days|weeks|nights)\b.{0,30}?\b(?:bis|until|till|to)\s+(?:(?:zum|zu|the|an|nächsten|next|am|my)\s+)*(?P<day>[^?!]+?)[\s?!.]*$", re.I)
_FEASTS = {"heiligabend": (24, 12), "weihnachten": (24, 12), "silvester": (31, 12), "neujahr": (1, 1), "christmas eve": (24, 12), "christmas": (25, 12), "new year": (1, 1), "new year's eve": (31, 12), "new years eve": (31, 12)}
_MONTHS = {m: i % 12 + 1 for i, m in enumerate("januar februar märz april mai juni juli august september oktober november dezember january february march april may june july august september october november december".split())}
_WEEKDAYS = {d: i % 7 for i, d in enumerate("montag dienstag mittwoch donnerstag freitag samstag sonntag monday tuesday wednesday thursday friday saturday sunday".split())} | {"sonnabend": 5}


def _day_named(text, today):
    """The next day of that name: "Silvester", "15. Januar", "15.1.2027", "January 15", "Freitag"; None for any other word."""
    text = " ".join(text.lower().split()).strip(" .")
    dm = _FEASTS.get(text)
    year = re.search(r"\b(20\d\d)$", text)
    if dm is None and text in _WEEKDAYS:
        return today + timedelta(days=(_WEEKDAYS[text] - today.weekday() - 1) % 7 + 1)
    if dm is None and (m := re.fullmatch(r"(\d{1,2})\.\s?(\d{1,2})\.?(?:\s?20\d\d)?", text)):
        dm = int(m[1]), int(m[2])
    if dm is None and (m := re.fullmatch(r"(\d{1,2})(?:\.|st|nd|rd|th)?\s*(?:of\s+)?([^\W\d]+)(?:\s+20\d\d)?|([^\W\d]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+20\d\d)?", text)):
        month = _MONTHS.get(m[2] or m[3])
        dm = (int(m[1] or m[4]), month) if month else None
    try:
        if dm is None:
            return None
        day = date(int(year[1]) if year else today.year, dm[1], dm[0])
        return day if year or day >= today else date(today.year + 1, dm[1], dm[0])
    except ValueError:
        return None


def clock_of(said, now=None) -> str:
    """The time, the date and the days until another one: the computer knows them, a model would guess. "" when nothing of that is asked."""
    now, de = now or datetime.now(), lang_of(said) != "en"
    today, week = now.date(), now.isocalendar()[1]
    if _CLOCK.search(said):
        return f"Es ist {now:%H:%M} Uhr." if de else f"It is {now:%H:%M}."
    if _DATE.search(said):
        return f"Heute ist {_NAMES[now.weekday()]}, der {now.day}. {_NAMES[7:][now.month - 1]} {now.year}." if de else f"Today is {now:%A}, {now:%B} {now.day}, {now.year}."
    if _WEEK.search(said):
        return f"Wir haben die Kalenderwoche {week}." if de else f"It is calendar week {week}."
    m = _UNTIL.search(said)
    day = _day_named(m["day"], today) if m else None
    if day is None:
        return ""
    n, weeks = (day - today).days, m["what"].lower() in ("wochen", "weeks")
    when = f"{_NAMES[day.weekday()]}, {day.day}. {_NAMES[7:][day.month - 1]} {day.year}" if de else f"{day:%A}, {day:%B} {day.day}, {day.year}"
    if n == 0:
        return "Das ist heute." if de else "That is today."
    days = (f"{n} Tag" + ("e" if n > 1 else "") if de else f"{n} day" + ("s" if n > 1 else ""))
    if weeks and n >= 7:
        w, rest = divmod(n, 7)
        days = (f"{w} Woche" + ("n" if w > 1 else "") + (f" und {rest} Tag" + ("e" if rest > 1 else "") if rest else "")) if de else f"{w} week" + ("s" if w > 1 else "") + (f" and {rest} day" + ("s" if rest > 1 else "") if rest else "")
    return f"Noch {days}, bis {when}." if de else f"{days[0].upper() + days[1:]}, until {when}."


_NAMES = "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()


def sum_of(agent, said) -> str:
    known = clock_of(said)
    if known:
        return known
    answer = reckon.asked(said, lang_of(said))
    if answer:
        w = agent._first_window()
        if w is not None and "calc" in (w.exe or "").lower():       # with the calculator in front it is to be done there
            return ""
    return answer


def _text_of(agent, view) -> str:
    if view.private or view.kept_out:
        return ""
    if view.kind == "page":
        return agent._page_text()
    return agent._text_in(view.window) if view.window is not None else ""


def passes(agent, view):
    if not reckon.may(agent._asks) or view.kind not in ("page", "window"):
        return
    try:
        text = agent._wait(_text_of, agent, view)
    except local_model.Stopped:
        raise
    except Exception as e:  # noqa: BLE001 — then this one is not counted, and count() says what is missing
        core.log.info("pc: no text to count in: %s", type(e).__name__)
        return
    keep(agent, view.title, text)
    agent._leads |= {i.name: view.url for i in view.items if i.role in ("link", "button", "tab") and LEADS_ON.search(i.name) and "disabled" not in i.state}


def keep(agent, title, text):
    """The same page once, in the order they were seen; a page that only grew (a longer list) takes the place of its beginning."""
    text = "\n".join(ln.strip() for ln in (text or "").splitlines() if ln.strip())[:LONGEST]
    if not text:
        return
    for old in [k for k in agent._pages if text.startswith(k[1]) or k[1].startswith(text)]:
        text = max(text, old[1], key=len)
        del agent._pages[old]
    agent._pages[title, text] = True
    while len(agent._pages) > PAGES:
        del agent._pages[next(iter(agent._pages))]


def count(agent, question="", pages=None):
    question = question or agent._asks
    pages = list(agent._pages) if pages is None else pages
    if not pages or not reckon.may(question):
        return None
    key = question, tuple(pages)
    if agent._tally[0] != key:
        def ask(system, user, schema, most):
            return agent._ask_model([{"role": "system", "content": system}, {"role": "user", "content": user}], schema, max_tokens=most)
        try:
            agent._tally = key, reckon.tally(ask, question, pages, lang_of(question))
        except RuntimeError as e:
            agent._check()
            core.log.info("pc: nothing was counted: %s", type(e).__name__)
            agent._tally = key, None
        if agent._tally[1] is not None:
            t = agent._tally[1]
            core.log.info("pc: counted %s on %d pages%s", "what stands there" if t.stands else t.op, len(pages), ", more is missing" if t.missing else "")
    return agent._tally[1]


ALL_OF = """You get the lines of a page or window, numbered, and the name of one kind of things on it ("article from the paper", "unread mails", "offers"). You list every one of those things, from the first line to the last. A program does something with the list, so it has to be complete.
things: for each the line with its title or name, once. What belongs to one (who wrote it, from where, when, its price) mostly stands in the lines right after its title, sometimes before it: only those things that fit every word of the name. Menus, tabs, the title of the page, headings of a part and advertising are none."""
_ALL = {"type": "object", "properties": {"things": {"type": "array", "items": {"type": "object", "properties": {"line": {"type": "integer"}, "belongs": {"type": "string"}}, "required": ["line", "belongs"], "additionalProperties": False}}},
        "required": ["things"], "additionalProperties": False}


def _that_reads(view, line):
    """The link, button or row with these words, or None."""
    bare = re.sub(r"\W+", "", line.lower())
    return next((i for i in view.items if (b := re.sub(r"\W+", "", i.name.lower())) and len(b) > 3 and (b == bare or b in bare and len(b) > 10 or bare in b and len(bare) > 10)), None)


def _named_so(view, what) -> list:
    """The links that have the name after "von", "from" … in them or right beside them: "Kaffee von Melitta"."""
    m = re.search(r"\b(?:von|vom|by|from|of|über|about|mit|with)\s+(?:(?:der|dem|den|the)\s+)?(?P<name>.+)$", what, re.I)
    words = [w for w in re.findall(r"\w{3,}", m["name"].lower())] if m else []
    return [i for i in view.items if i.role in ("link", "row", "list item") and len(re.findall(r"\w+", i.name)) > len(words) and all(re.search(rf"\b{re.escape(w)}\b", f"{i.name} {i.group}".lower()) for w in words)] if words else []


ADVERT = re.compile(r"\b(?:anzeigen?|werbung|gesponsert\w*|sponsored|promoted|advertisement|ad)\b", re.I)


def evened(found, opens, most, but=lambda k: False) -> list:
    """The lines of a list with those the model overlooked: where all others stand at the same distance from each other, a gap of
    twice or three times that distance has one or two more in it. opens(k): is there something at this line (or one beside it)
    that can be opened? Also before the first one, but only what is just like them. but(k): what was left out for a reason."""
    gaps = [b - a for a, b in zip(found, found[1:])]
    if len(gaps) < 3:
        return found
    step = max(set(gaps), key=gaps.count)
    if gaps.count(step) < len(gaps) * 0.6 or step > 6:
        return found
    like = [d for d in range(step) if all(k + d <= most and opens(k + d) for k in found)]          # where in an entry its link is
    not_like = [d for d in range(step) if all(k + d <= most and not opens(k + d) for k in found[:-1])]
    if not like:
        return found
    same = lambda k: k >= 1 and not but(k) and k + max(like) <= most and all(opens(k + d) for d in like) and not any(opens(k + d) for d in not_like if k + d <= most)
    out = set(found)
    for a, gap in zip(found, gaps):
        if gap in (2 * step, 3 * step):
            out |= {k for k in range(a + step, a + gap, step) if same(k)}
    if step > 1:                                    # (where every line is an entry, the line before the first one may be a button above the list)
        k = found[0] - step
        while same(k):
            out.add(k)
            k -= step
    return sorted(out)


def the_nth(agent, goal, view, text="") -> str:
    """For the model: which one "the second article" is on this screen, counted by the program; "" when none was asked for that way.
    text: the whole page, when it is known."""
    said = agent._asks if reckon.nth(agent._asks) else goal
    n, what = reckon.nth(said), reckon.what_of(said)
    if not n or not what or view.private or view.kept_out:
        return ""
    lines = [ln for ln in (" ".join(x.split()) for x in (text or "\n".join(view.lines)).splitlines()) if ln][:400]
    if len(lines) < n:
        return ""
    try:
        r = agent._ask_model([{"role": "system", "content": ALL_OF}, {"role": "user", "content": "\n".join(f"{i}: {ln[:150]}" for i, ln in enumerate(lines, 1)) + f"\n\nThe things: {what}"}], _ALL, max_tokens=900)
    except RuntimeError:
        agent._check()
        return ""
    found = sorted({t["line"] for t in (r or {}).get("things") or [] if isinstance(t, dict) and isinstance(t.get("line"), int) and 0 < t["line"] <= len(lines)})
    listed = len(found)
    if len(re.sub(r"\b(?:der|die|das|den|dem|the|liste?|list|page|seite|hier|here|in|auf|on|of)\b", " ", what, flags=re.I).split()) == 1:       # "unread mails", "mails from Anna": there a gap is meant
        found = evened(found, lambda k: _that_reads(view, lines[k - 1]) is not None, len(lines), lambda k: ADVERT.search(" ".join(lines[max(0, k - 2):k + 2])))
    core.log.info("pc: number %d of %d listed%s", n, listed, f", {len(found) - listed} more by their places" if len(found) > listed else "")
    ones = []                                           # what opens them; the line that says whose it is stands right beside the title
    for at in found:
        one = next((i for k in (at, at + 1, at - 1, at + 2) if 0 < k <= len(lines) and (k == at or k not in found) and (i := _that_reads(view, lines[k - 1]))), None)
        if one is not None and one not in ones:
            ones.append(one)
    named = _named_so(view, what)
    if len(named) >= max(n, 2) and [i.number for i in named] != [i.number for i in ones]:       # the name they said stands there: that is sure, what the model listed is not
        core.log.info("pc: taken from the %d with that name", len(named))
        ones = named
    if len(ones) >= n and len(ones) >= len(set(found)) * 0.6 or ones and ones is named:
        one = ones[n - 1]
        agent._picked = one.number, one.name
        return f'Counted by the program: number {n} of them is [{one.number}] {one.role} "{one.name[:90]}". That one, no other.'
    if not found:
        return ""
    if n > len(found) or ones:
        return f"Counted by the program: only {len(ones) or len(found)} of them can be seen here. Number {n} may stand further down: scroll."
    return f'Counted by the program: number {n} of them is "{lines[found[n - 1] - 1][:90]}". That one, no other.'


def the_most(agent, goal, view, text="") -> str:
    """For the model: which row of the table on this screen "the most expensive one" is, compared by the program; "" when there is
    none. (Seen: of 980 and 420 the model took the 420, and the one that checked it agreed.)"""
    if view.private or view.kept_out:
        return ""

    def ask(system, user, schema, most):
        return agent._ask_model([{"role": "system", "content": system}, {"role": "user", "content": user}], schema, max_tokens=most)
    try:
        found = reckon.extreme(ask, goal, [(view.title, text or "\n".join(view.lines))], lang_of(goal))
    except RuntimeError:
        agent._check()
        return ""
    if found is None or not found.lines or found.n is None:
        return ""
    core.log.info("pc: %s looked up in the table", found.op)
    agent._figures |= found.known()
    rows = " and ".join(f"“{ln[:110]}”" for _, ln in found.lines[:4])
    return f"Looked up by the program, this is certain: the {'highest' if found.op == 'most' else 'lowest'} is {found.figure()}, in the row {rows}. " + ("That one, no other." if len(found.lines) == 1 else "These are equal.")


FREE = re.compile(r"\b(?:frei\w*|nichts|kein\w*\s+(?:termin\w*|eintr\w+)|leer\w*|lücken?|zeit|platz|free|nothing|empty|available|no\s+(?:appointments?|meetings?|events?))\b", re.I)
_WEEKDAY = re.compile(r"(mo|di|mi|do|fr|sa|so|mon|tue|wed|thu|fri|sat|sun)(?:n?tag|ntag|enstag|ttwoch|nnerstag|eitag|mstag|nntag|day|sday|nesday|rsday|urday)?\.?,?(?:\s+(\d{1,2})\.?)?", re.I)
_DATED = re.compile(rf"\b(?:(\d{{1,2}})\.?\s+({reckon._MONTH})\b|({reckon._MONTH})\s+(\d{{1,2}})(?!\d))\.?(?:,?\s+(\d{{4}}))?", re.I)


def the_days(goal, view, lines=(), today=None) -> str:
    """For the model: what is on which day of the week a calendar shows, and which days have nothing, sorted by the program;
    "" when nobody asks for free time or this is no calendar. A calendar names the day in each entry ("Zahnarzt, Dienstag, 29. Dezember"),
    and writes the days over its columns; that a column is empty stands nowhere."""
    if not FREE.search(goal) or view.private or view.kept_out:
        return ""
    today = today or date.today()
    dated = {}
    for i in view.items:
        m = _DATED.search(i.name) if i.role in ("button", "link", "clickable", "row", "list item", "gridcell") and len(i.name) > 14 else None
        if m is None:
            continue
        month = reckon._STEMS[(m[2] or m[3])[:3].lower()]
        for year in [int(m[5])] if m[5] else sorted((today.year - 1, today.year, today.year + 1), key=lambda y: abs(y * 12 + month - today.year * 12 - today.month)):
            try:
                day = date(year, month, int(m[1] or m[4]))
            except ValueError:
                continue
            what = re.sub(r"(?:\s*,\s*)+", ", ", re.sub(r"\b(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", "", i.name[:m.start()] + i.name[m.end():], flags=re.I)).strip(" ,.")
            dated.setdefault(day, []).append(what[:70])
            break
    if not dated:
        return ""
    heads, lines = [], [" ".join(x.split()) for x in lines or view.lines]
    for at, ln in enumerate(lines):
        m = _WEEKDAY.fullmatch(ln)
        after = m[2] if m and m[2] else lines[at + 1].rstrip(".") if m and at + 1 < len(lines) and re.fullmatch(r"\d{1,2}\.?", lines[at + 1]) else ""
        if after:
            heads.append(int(after))
    shown = next(([day + timedelta(days=k - at) for k in range(len(heads))] for day in sorted(dated) for at, n in enumerate(heads) if n == day.day), []) if 3 <= len(heads) <= 14 else []
    if not shown or [d.day for d in shown] != heads or not set(dated) <= set(shown):        # (the days over the columns have to be those of the entries)
        return ""
    return (f"The calendar for the week from {shown[0].isoformat()}, before this task changed anything, sorted by day by the program, this is certain: "
            + "; ".join(f"{d.strftime('%A')} {d.day} {reckon._ENGLISH[d.month - 1]} ({d.isoformat()}): " + (" + ".join(dated[d]) if d in dated else "NOTHING, a free day") for d in shown) + ".")


TOLD = """Someone asked a question, and a program has counted or added up the answer. Tell them in one short sentence, in the language of the question (in German with "du", never "Sie"), with exactly the program's number and before any other. Nothing else is added, and the program is not mentioned."""


_IN = {k: f"\n(The answer in {v}.)" for k, v in {"de": "German", "en": "English", "es": "Spanish", "fr": "French", "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "pl": "Polish", "tr": "Turkish", "ru": "Russian"}.items()}


def in_language(question) -> str:
    """Said once more at the very end: a small model forgets it over a page in another language."""
    return _IN.get(lang_of(question), "")


_GERMAN_TOO = re.compile(r"(?:,? ?\(in German with|; in German) \"du\", never \"Sie\"\)?")


def for_language(system, lang) -> str:
    """What a model is told, for somebody who speaks English: "in German with du, never Sie" stands in there for the others, and a
    small model takes the mere word for a reason to answer in German (seen in one of four answers to an English question)."""
    return re.sub(r"\bin the language of the (?:question|task)\b", "in English", _GERMAN_TOO.sub("", system), flags=re.I) if lang == "en" else system


def tell(agent, question, counted) -> str:
    """The count in a sentence. The number in it is the program's, or the sentence is the program's as well."""
    import speech_out
    lang, told = lang_of(question), replace(counted, off=0, left=0, more="").told()          # (what is cancelled and that the list goes on is said by whole(): a model made "one hour is cancelled" of one entry, and more pages of none)
    for _ in range(2):
        said = str(agent._wait(agent._model.chat, [{"role": "system", "content": for_language(TOLD, lang)}, {"role": "user", "content": f"Question: {question}\n{told}{in_language(question)}"}], max_tokens=100) or "").strip()
        said = re.sub(r"\*\*|__|\{\{|\}\}", "", said)
        if not re.search(r"[€$£]", f"{question}\n{told}"):          # no money is named anywhere: a sign for it is made up
            said = re.sub(r"[€$£]\s?(?=\d)|(?<=\d)\s?[€$£]", "", said)
        if re.search(r"\b(?:the|das|dem|vom) programm?\b", said, re.I) and not re.search(r"\bprogramm?", question, re.I):       # "The program counted 4 ..."
            continue
        if said and counted.holds(said) and not speech_out.in_the_other(said, lang) and not reckon.strange(said, counted.known() | reckon.figures(f"{question}\n{told}")):
            return counted.whole(said)
    core.log.info("pc: the count is said in plain words")
    return counted.plainly()


def elsewhere(question, counted) -> str:
    """What the question names itself and no page so far had (another month); a model that only supposes "maybe on the next page" does not count."""
    import pc_agent
    return counted.missing if counted is not None and counted.missing and set(pc_agent.keywords(counted.missing)) & set(pc_agent.keywords(question)) else ""


def go_on(agent, counted) -> str:
    """For the model: what is missing for the count, and what leads there."""
    ways = [f'"{n}"' for n in agent._leads][-4:]
    return f"Not on any page so far: {counted.missing}. Go there" + (f": {' or '.join(ways)} may lead there (scroll to it when it is not listed)" if ways else "")


def in_percent(agent) -> str:
    """The sentence with their share, when they asked for one that no page says and that no figures on it give."""
    if not agent._pages or not reckon.SHARE.search(agent._asks) or not re.search(r"\b(?:wie ?viele?|welcher|how many|what)\b", agent._asks, re.I):
        return ""

    def ask(system, user, schema, most):
        return agent._ask_model([{"role": "system", "content": system}, {"role": "user", "content": user}], schema, max_tokens=most)
    try:
        found = reckon.share(ask, agent._asks, list(agent._pages)[-1:], lang_of(agent._asks))
    except RuntimeError:
        agent._check()
        return ""
    return found.plainly() if found else ""


def way_on(agent, view) -> str:
    """The words to scroll to when the count needs another page and the link to it was seen on this one, but is out of sight now."""
    counted = agent._tally[1]
    if counted is None or view.kind != "page" or not elsewhere(agent._asks, counted) or view.url in agent._led:
        return ""
    names = [n for n, at in agent._leads.items() if at == view.url]
    if not names or any(i.name in names for i in view.items):
        return ""
    agent._led.add(view.url)
    return names[0]


def typed(agent, text, goal) -> tuple:
    """Raises nothing: (text, "") or (text, why it cannot be typed)."""
    if "{{" not in text:
        return text, ""
    out, fault = reckon.filled(text, lang_of(agent._asks), agent._figures | reckon.figures(goal))
    if not fault:
        agent._figures |= reckon.figures(out)
    return (text, fault) if fault else (out, "")


def in_the_head(agent, text, goal, more="") -> str:
    """The figure a model wants to write into a field and has worked out by itself; "" when there is none. A formula of a table
    ("=SUM(B2:B10)") reckons for itself, and days and times are written in many ways."""
    import pc_agent
    if len(text) > 60 or text.lstrip().startswith("=") or pc_agent.DAYS.search(goal) or pc_agent.ROUND.search(goal) or not agent._figures:
        return ""
    if len(text) > 12 and re.search(r"[-+*/=]", text):        # a calculation for a calculator
        return ""
    text = re.sub(r"\b[A-Za-z]{1,3}\d+\b", " ", text)          # B11 is a cell
    odd = reckon.strange(text, agent._figures | reckon.figures(f"{goal}\n{more}"))
    return odd if any(c.isdigit() for c in odd) and len(re.sub(r"\D", "", odd)) > 1 else ""
