"""The same thing for many entries: "Set the term to 30 days for all customers from Bremen and save each one."

A model that does that alone loses count: it needs three steps for each of fourteen customers, leaves two out and says that all are
done. Here the program keeps the list. The model says once which entries are meant (counted in reckon.py) and does the whole change
for one of them. Those steps are the recipe, and the program goes through it for all the others by itself, without a model: the same
control beside the next name, the same value, the same button. Every one of these steps goes the same way as any other (the guard, the
question to the person, the look at what it did), and an entry it does not work for is told and given back to the model.

    each = Each(agent, goal)        None-like (each.off) when the task is not about several entries
    each.begin(view)                the list is in view: which ones are meant -> a line for the model
    each.went(…)                    every step that was done: the recipe, or how far it is
    each.closes(view)               the model is done with the first one: "" (the program goes on), or what is missing
    each.next(view)                 the next step, None when all are done
"""
import re

import core
import reckon
import reckon_rows

EVERY = re.compile(r"\b(?:alle[nr]?|jede[nmrs]?|sämtliche[nr]?|beide[nr]?|every|each|all(?: the| of the| my)?)\b(?!\s*(?:paar|\d|tage?|wochen?|stunden?|zusammen|again|day|week|hours?)\b)", re.I)
AND_THEN = re.compile(r"\b(?:und dann|dann|danach|anschlie(?:ß|ss)end|zum schluss|am ende|and then|then|afterwards|after that|finally)\b", re.I)
SELECTS = ("option", "row", "list item", "listitem", "tree item", "treeitem", "link", "cell", "gridcell", "tab", "clickable", "article")
VALUES = ("type", "choose", "change")
FEWEST, MOST_PLACES, MOST_PAGES = 3, 30, 60
_SIGNS = r"[\s>›»→▶<‹«←◀.…]*"
NEXT = re.compile(rf"(?:{_SIGNS}(?:weiter|vorwärts|(?:zur )?nächsten?(?: seite)?|next(?: page)?|ältere(?: einträge)?|older(?: entries| posts)?){_SIGNS}|[\s>›→▶]+)", re.I)
MORE = re.compile(r"(?:mehr|weitere|load|show|view)\s+(?:\w+\s+)?(?:laden|anzeigen|zeigen|more)\W*|load more\W*|show more\W*", re.I)
BEFORE = re.compile(rf"(?:{_SIGNS}(?:zurück|(?:zur )?vorherigen?(?: seite)?|prev(?:ious)?(?: page)?|back|neuere(?: einträge)?|newer(?: entries| posts)?){_SIGNS}|[\s<‹←◀]+)", re.I)


def meant(goal) -> bool:
    return bool(EVERY.search(goal or ""))


def _fold(s) -> str:
    return re.sub(r"\W+", " ", str(s).lower()).strip()


class Each:
    def __init__(self, agent, goal):
        self.agent, self.goal = agent, goal
        self.lines, self.entries = [], []           # every line of the list (folded -> as it reads), those that are meant
        self.tail = []                              # the last words of nearly every line: its buttons
        self.places = set()                         # where it was looked for already
        self.home = None                            # the page or window with the list
        self.recipe, self.first = [], None          # the steps with one entry, and that entry
        self.running = self.given_back = False
        self.more = ""
        self.at = self.step = self.tries = 0        # which entry, which step of the recipe
        self.ways = {}                              # step of the recipe -> where one had to scroll to for it
        self.did, self.had, self.failed = [], [], []
        self.way = self.wrong = ""
        self.proving = None                         # which entries are still to be opened, to see that the first change was kept
        self.walk, self.walked, self.walk_most = [], False, 40           # where to look for more of them once those in sight are done
        self.pages, self.turning = 0, 0             # how many pages of the list were turned; the program waits for the next one to be drawn
        self.since = 0, 0, 0                        # how many were done, had it or failed before this page of the list
        self.looks = 0                              # how often the form was looked at again for this entry
        self.short = 0                              # how often something was missing at the first one
        self.touched = False                        # something was changed for the entry that is on now
        self.in_a_row = 0

    # -------------------------------------------------- which ones
    def _place(self, view):
        return view.kind, view.hwnd, view.url.split("#")[0], hash(tuple(view.lines) + tuple(i.name for i in view.items if i.role in SELECTS))

    def begin(self, view) -> str:
        """Once for a place that may have the list: which entries are meant."""
        if self.running or self.given_back or view.private or view.kept_out or len(view.lines) + len(view.items) < FEWEST or len(self.places) >= (MOST_PLACES if self.recipe else 3):
            return ""
        if self.entries and not (self.recipe and self.more):
            return ""
        place = self._place(view)
        if place in self.places:
            return ""
        self.places.add(place)
        lines, new, more = self._listed(view)
        if len(new) < (1 if self.recipe or self._next_page(view) else FEWEST):
            return ""
        self._takes(lines, new, more, view)
        if self.recipe:                             # the next page of the list: what is to be done is known
            self.running = True
            return ""
        return (f"The program has listed the entries this task is about, {len(new)} of them: " + "; ".join(self.name(e) for e in new[:40]) + ("; …" if len(new) > 40 else "")
                + f'. Do the change for one of them now, for "{self.name(new[0])}": exactly what the task says and nothing beyond it, up to the button that saves it when there is one. Then say done at once: the program repeats the same steps for all the others by itself.')

    def _takes(self, lines, new, more, view):
        ends = [e.split()[-1] for e in new]
        self.lines = list(dict.fromkeys([*self.lines, *(x for ln in lines if (x := self._plain(ln)))]))
        self.tail = [w for w in set(ends) if ends.count(w) > 0.8 * len(ends) and re.search(r"[^\W\d_]", w) and len(new) > 2] or self.tail
        self.entries, self.home, self.more, self.at, self.step = new, (view.kind, view.hwnd, view.url.split("#")[0]), more, 0, 0
        core.log.info("pc: the same for %d entries", len(new))

    def _listed(self, view) -> tuple:
        """(the lines of the list, those that are meant and are not done yet, "1 of 13" when it goes on over pages)"""
        agent = self.agent
        rows = ["| " + " | ".join([i.name, *re.split(r"\s+·\s+", i.group)]) if i.group else "| " + i.name for i in view.items if i.role in ("row", "list item", "tree item", "option") and i.name]
        head = [i.name for i in view.items if i.role == "column header" and i.name]
        if head and any(ln.count("|") > 1 for ln in rows):
            rows.insert(0, "| " + " | ".join(head[:max(ln.count("|") for ln in rows)]))
        text = agent._wait(agent._page_text) if view.kind == "page" else "\n".join(rows if len(rows) >= FEWEST else view.lines)      # (a window's list is made of its rows)
        lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
        if self.recipe and all(self._known(self._plain(ln)) for ln in lines):       # nothing that was not there before
            return lines, [], ""

        def ask(system, user, schema, most):
            return agent._ask_model([{"role": "system", "content": system}, {"role": "user", "content": user}], schema, max_tokens=most)
        try:
            found = reckon.tally(ask, f"How many entries of this list is this task about: “{self.goal}”? Every entry that it is to be done to counts, also one where it is so already.", [(view.title, "\n".join(lines))], "en", op="entries")
        except RuntimeError:
            agent._check()
            return lines, [], ""
        if found is None or found.stands or not found.lines:
            return lines, [], ""
        as_it_reads = {_fold(ln): self._plain(ln) for ln in reversed(lines)}
        return lines, [e for e in dict.fromkeys(as_it_reads.get(_fold(ln), self._plain(ln)) for _, ln in found.lines) if e and not self._handled(e)], found.more

    def _handled(self, line) -> bool:
        """One that is done, also when its row says so by now ("Ahlers | Verden | 21 days")."""
        said = _fold(self.goal).split()
        stem = lambda w: any(w[:5] == g[:5] for g in said) and not w.isdigit()              # ("Archive" in it is "archived" now)
        first = lambda x: [w for w in _fold(re.split(r"\s*[|·•]\s*", x)[0]).split() if not stem(w)]        # (and "Flat 30" is not "Flat 3", though the task has a 30 in it)
        return any(line == e or first(line) == first(e) and all(w in _fold(e).split() or w in said or stem(w) for w in _fold(line).split()) for e in [*self.did[self.since[0]:], *self.had[self.since[1]:], *(e for e, _ in self.failed[self.since[2]:])])

    def _known(self, line) -> bool:
        return not line or line in self.lines or self._handled(line)

    @staticmethod
    def _plain(line) -> str:
        return " ".join(line.lstrip("-•*| ").split())

    def name(self, entry) -> str:
        entry = re.sub(r"(?:[\s|·•–-]+" + "|[\\s|·•–-]+".join(map(re.escape, self.tail)) + ")+$", "", entry) if self.tail else entry        # "Edit", "Archive": the buttons of the row
        return next((c.strip() for c in re.split(r"\s*[|·•–]\s+|\s{2,}", entry) if re.search(r"[^\W\d_]", c)), entry)[:60]

    def whose(self, item):
        """The line of the list a control belongs to: by its own words or by what stands beside it. None when that is not one."""
        if item is None:
            return None
        for said in (item.group, item.name):
            t = _fold(said)
            if len(t) < 3:
                continue
            hits = [ln for ln in self.lines if (f := _fold(ln)) == t] or [ln for ln in self.lines if (f := _fold(ln)) and (f" {t} " in f" {f} " or len(f) > 5 and f" {f} " in f" {t} ")]
            if len(hits) == 1:
                return hits[0]
        return None

    # -------------------------------------------------- the recipe
    def went(self, step, item, view, after, how="", same=False, held=False):
        """A step was done (held: there was nothing to do, the field had it already)."""
        action, mine, failed = step["action"], bool(step.get("each")), how.startswith("failed")
        if mine:
            self._advance(step, item, after, failed, same, held)
            return
        if self.running or self.given_back or not self.entries or failed or action in ("scroll", "read", "wait", "done", "mark"):
            return
        whose = w if (w := self.whose(item)) in self.entries else None          # (a label of the form is a line of the page as well)
        if action == "choose" and whose is not None and item.role in SELECTS:
            action, step = "click", {**step, "text": ""}            # "choose" the customer in the list: that is a click on it
        if whose is not None and whose != self.first:
            self.first, self.recipe = whose, []     # it had only looked at the one before
        if self.first is None or same and not held and action not in VALUES or action == "choose" and not self._holds(after, item, step["text"]):
            return
        if action in ("open", "search", "switch", "drag", "hand"):
            self.given_back = True                  # nothing that can be repeated blindly
            return
        alike = [i.number for i in view.items if item is not None and i.role == item.role and i.name == item.name and (whose is not None or i.group == item.group)]
        self.recipe.append(dict(action=action, text=step["text"], enter=step["enter"], own=whose is not None, role=getattr(item, "role", ""), name=getattr(item, "name", ""), group="" if whose is not None else getattr(item, "group", ""),
                                named=whose is not None and _fold(getattr(item, "name", "")) in _fold(whose) and self._tells(getattr(item, "name", "")), nth=alike.index(item.number) if item is not None and whose is None and item.number in alike else 0,
                                checked=next(("checked" in i.state for i in after.items if item is not None and i.key == item.key), None) if item is not None and item.role in ("checkbox", "switch", "radio") else None))

    def _tells(self, name) -> bool:
        """Is that name one of the entry itself, and not "Edit", which stands beside each of them?"""
        t = f" {_fold(name)} "
        return sum(t in f" {_fold(ln)} " for ln in self.lines) == 1

    def _whole(self) -> bool:
        """Do these steps change something, and only to what was said?"""
        said = _fold(self.goal)
        for s in self.recipe:
            if s["action"] in VALUES and not s["own"] and not all(w in said for w in _fold(s["text"].rpartition("=>")[2]).split()):
                core.log.info("pc: what went in was not said: not repeated")
                self.given_back = True
                return False
        return any(self._changes(s) for s in self.recipe)

    def _changes(self, s) -> bool:
        """Is that a step that makes the change, and not one on the way to it (choosing the entry, saving)?"""
        import pc_agent
        import pc_text
        if s["action"] in VALUES or s["checked"] is not None or s["action"] == "press" and re.search(r"\bdel|entf|space|leer", s["text"], re.I):
            return True
        return s["role"] in ("button", "link", "menu item", "clickable") and not pc_text.KEEPS.fullmatch(s["name"].strip()) and bool(pc_agent._hits(pc_agent.keywords(self.goal), s["name"]))

    def strays(self, step, item) -> bool:
        """It is time for the program to take over: the change is made, and the model wants to press something else in that row that nobody spoke of ("Archive", after the
        box was ticked): that is not done, neither here nor for the others."""
        if self.running or self.given_back or self.first is None or item is None or step["action"] not in ("click", "double", *VALUES):
            return False
        if (whose := self.whose(item)) in self.entries and whose != self.first:         # it goes on to the next one itself: from here on the program does
            return self._whole()
        if step["action"] in VALUES or item.role not in ("button", "link", "clickable"):
            return False
        import pc_agent
        import pc_text
        changed = any(s["checked"] is not None or s["action"] in VALUES or s["role"] == "button" for s in self.recipe)
        return changed and whose == self.first and not pc_text.KEEPS.fullmatch(item.name.strip()) and not pc_agent._hits(pc_agent.keywords(self.goal), item.name) and self._whole()

    def closes(self, view):
        """The model says that the first one is done. None: that has nothing to do with it; "": the program goes on; else what is still missing."""
        if self.running or self.given_back or not self.entries or self.first is None:
            return None
        import pc_text
        if not self._whole():                       # it chose the entry and saved it, and nothing in it is another than before
            self.short += 1
            return None if self.given_back or self.short > 2 else f'Nothing was changed for "{self.name(self.first)}" so far. Make the change itself first (set the field, the box or the dropdown), then save it, then say done.'
        keep = pc_text.keeper(view)
        if keep is not None and any(s["action"] in VALUES and not s["own"] for s in self.recipe) and not any(s["name"] == keep.name for s in self.recipe):
            return f'What was filled in for "{self.name(self.first)}" is not kept yet: click [{keep.number}] button "{keep.name}", then say done.'
        self._start(None)
        return ""

    def _start(self, on):
        """The recipe is known. on: the entry the next step was already done for."""
        self.did.append(self.first)
        self.entries = [e for e in self.entries if e != self.first and e != on]
        if on:
            self.entries.insert(0, on)
        self.running, self.at, self.step, self.touched = True, 0, 0, False
        self.walk = ["top", "down"] if self.home[0] == "window" else ["bottom"]
        # Is it kept, too? Another one is opened and then the first one again, before it is done to all of them.
        if self.recipe[0]["own"] and self.recipe[0]["checked"] is None and any(s["action"] in VALUES and not s["own"] for s in self.recipe[1:]) and self.entries:
            self.proving = [self.entries[0], self.first]
        core.log.info("pc: %d steps are repeated for %d entries", len(self.recipe), len(self.entries))

    # -------------------------------------------------- the repeating
    def next(self, view):
        """The next step, None when there is nothing left to do."""
        if self.running and self.proving is not None:
            step = self._prove(view)
            if step is not None or not self.running:
                return step
        while self.running and self.at < len(self.entries):
            entry, todo = self.entries[self.at], self.recipe[self.step]
            self.tries += 1
            if self.tries > 6:
                self._fails("it did not get on")
                continue
            step = {"thought": "", "action": todo["action"], "number": 0, "text": todo["text"], "enter": todo["enter"], "risk": "none", "then": [], "each": True}
            if not todo["role"]:
                return step
            item = self._same_control(todo, entry, view)
            if item is None:
                if todo["own"]:
                    if (view.kind, view.hwnd, view.url.split("#")[0]) != self.home and self.tries <= 2:
                        return {**step, "action": "back", "text": ""}
                    words = [self.name(entry), " ".join(entry.replace("|", " ").split()[:3]), entry.split()[0]]
                    if self.tries <= 4 and view.kind == "page":
                        return {**step, "action": "scroll", "text": words[min(self.tries - 1, 2)]}
                elif self.tries <= 4:                   # it comes a moment after the click, or it stands in a part that went out of sight
                    if view.kind == "page" and (self.tries > 1 or self.step in self.ways):
                        self.way = self.ways[self.step] if self.tries == 1 else ("", todo["name"], "top", "bottom")[self.tries - 1] or "top"
                        return {**step, "action": "scroll", "text": self.way}
                    self.agent._pause(0.3)
                    return {**step, "action": "wait", "text": ""}
                self._fails(f'“{todo["name"] or todo["role"]}” was not there')
                continue
            if self.way:
                self.ways[self.step], self.way = self.way, ""
            so = todo["action"] == "choose" and any(_fold(s) == _fold(todo["text"]) for s in [*item.state, str(getattr(item.ref, "value", "") or "")]) or todo["action"] == "type" and self.agent._has_it(item, todo["text"])
            if not todo["own"] and self.step and self.recipe[self.step - 1]["own"] and (self._of_another(view, entry) or so and self.looks < 1):
                self.looks += 1                     # the form still shows the one before, or what it says is worth a second look
                if self.looks > 5:
                    self._fails("the form shows another one")
                    continue
                self.tries -= 1
                self.agent._pause(0.3)
                return {**step, "action": "wait", "text": ""}
            if so and todo["action"] == "choose":
                self._on(changed=False)
                continue
            if todo["checked"] is not None and ("checked" in item.state) == todo["checked"]:
                self._on(changed=False)             # it is so already, and another click would take it back
                continue
            return {**step, "number": item.number}
        if (step := self._further(view)) is not None:
            return step
        self.running = False
        return None

    def _further(self, view):
        """All that could be seen are done. A window tells only of the rows in sight, and some pages load more on the way down: it is gone
        through from the top to the end. A step, or None when there are no others."""
        while len(self.failed) < 3:
            if self.turning:
                lines, new, more = self._turned(view)
                if lines is None:                   # not there yet
                    self.agent._pause(0.3)
                    return {"thought": "", "action": "wait", "number": 0, "text": "", "enter": False, "risk": "none", "then": [], "each": True}
                if new:
                    return self.next(view)
                if not lines:
                    return None
            if not self.walk:
                item = self._next_page(view) if self.pages < MOST_PAGES else None
                if item is None:
                    if self.pages and self.pages < MOST_PAGES:
                        self.more = ""              # that was the last one
                    return None
                core.log.info("pc: the list goes on: next page")
                self.turning = 1
                return {"thought": "", "action": "click", "number": item.number, "text": "", "enter": False, "risk": "none", "then": [], "each": True}
            way = self.walk[0]
            if not self.walked:
                if (view.kind, view.hwnd, view.url.split("#")[0]) != self.home:
                    return None
                self.walked = True
                return {"thought": "", "action": "scroll", "number": 0, "text": way, "enter": False, "risk": "none", "then": [], "each": True}
            self.walked = False
            lines, new, _ = self._listed(view)
            fresh = [x for ln in lines if not self._known(x := self._plain(ln))]
            if way == "top" or not fresh:
                self.walk = self.walk[1:]
            elif len(self.walk) < 2:                # (as long as something new comes)
                self.walk_most -= 1
                self.walk = [way] if self.walk_most > 0 else []
            self.lines += fresh
            if new:
                self.entries, self.at, self.step, self.tries = new, 0, 0, 0
                core.log.info("pc: %d more of them further on", len(new))
                return self.next(view)
        return None

    def _next_page(self, view):
        """The button that leads to the next page of the list, or loads more of it; None when there is none, or when it may be the "Next" of
        a form: beside it stands the way back, the number of the page, or the numbers of the others."""
        if any((at := reckon.paged(ln)) and at[0] >= at[1] for ln in view.lines):               # "Page 3 of 3"
            return None
        items = [i for i in view.items if i.role in ("button", "link", "clickable") and "disabled" not in i.state]
        more = [i for i in items if MORE.fullmatch(i.name.strip())]
        on = [i for i in items if NEXT.fullmatch(i.name.strip())]
        pager = any(reckon.paged(ln) for ln in view.lines) or any(BEFORE.fullmatch(i.name.strip()) for i in view.items if i.role in ("button", "link", "clickable")) \
            or sum(i.name.strip().isdigit() for i in items) > 1 or any(re.search(r"seite|page", i.name, re.I) for i in on)
        return on[-1] if on and pager else more[-1] if more else None

    def _turned(self, view) -> tuple:
        """After the click on the next page: (its lines, those that are meant, more), (None, …) while it is not there yet, ([], …) when nothing new came."""
        text = self.agent._wait(self.agent._page_text) if view.kind == "page" else "\n".join(view.lines)
        there = {self._plain(" ".join(ln.split())) for ln in (text or "").splitlines()}
        if not there - set(self.lines) or all(self._known(ln) for ln in there):
            self.turning += 1
            if self.turning <= 6:
                return None, [], ""
            core.log.info("pc: the next page of the list did not come")
            self.turning, self.pages = 0, MOST_PAGES            # (whoever says "all of them" now has not seen them all)
            self.more = self.more or "the next page did not open"
            return [], [], ""
        last = [e for e in [*self.did[self.since[0]:], *self.had[self.since[1]:], *(e for e, _ in self.failed[self.since[2]:])]]
        if 2 * sum(any(self.name(e) in ln for ln in there) for e in last) <= len(last):         # another page, and not the same one with more below: its entries may be called the same as earlier ones
            self.since, self.lines = (len(self.did), len(self.had), len(self.failed)), []
        self.turning, self.pages = 0, self.pages + 1
        self.walk, self.walked = ["top", "down"] if view.kind == "window" else ["bottom"], False
        lines, new, more = self._listed(view)
        self._takes(lines, new, more or self.more, view)
        self.tries = 0
        return lines or ["-"], new, more

    def _prove(self, view):
        """The step that leads to the first entry once more; None when it is seen (or cannot be) that the change was kept."""
        self.tries += 1
        value = next(s for s in self.recipe if s["action"] in VALUES and not s["own"])
        want = _fold(value["text"].rpartition("=>")[2])
        row = next((ln for ln in view.lines if f" {_fold(self.name(self.first))} " in f" {_fold(ln)} " and f" {want} " in f" {_fold(ln)} "), "")
        if self.tries > 8 or row and len(self.proving) == 2:            # the list itself says it
            self.proving, self.tries = None, 0
            return None
        step = {"thought": "", "number": 0, "text": "", "enter": False, "risk": "none", "then": [], "each": True}
        if self.proving:
            item = self._same_control(self.recipe[0], self.proving[0], view)
            if item is not None:
                return {**step, "action": self.recipe[0]["action"], "number": item.number}
            if (view.kind, view.hwnd, view.url.split("#")[0]) != self.home:
                return {**step, "action": "back"}
            return {**step, "action": "scroll", "text": self.name(self.proving[0])}
        item = self._same_control(value, self.first, view)
        if item is None or self._of_another(view, self.first):
            self.agent._pause(0.3)
            return {**step, "action": "wait"} if self.tries < 3 or view.kind != "page" else {**step, "action": "scroll", "text": value["name"] if self.tries < 5 else "top"}
        held = _fold(str(getattr(item.ref, "value", "") or "") or " ".join(s.removeprefix("holds") for s in item.state if s.startswith(("holds", '"')) or _fold(s) in map(_fold, item.options)))
        self.proving, self.tries = None, 0
        if held and want not in held and held not in want:
            core.log.info("pc: the first one was not kept")
            self.wrong = f'It was not kept: "{self.name(self.first)}" shows "{held}" again, not "{value["text"]}". Do it once more for this one, so that it is kept (set it, then save it), then say done.'
            self.running, self.entries, self.recipe, self.first, self.did = False, [self.first, *self.entries], [], None, []
            self.short += 1
            self.given_back = self.short > 2
        return None

    def _of_another(self, view, entry) -> bool:
        """Does a field of the form still name the entry that was on before, and none this one?"""
        held = [_fold(getattr(i.ref, "value", "") or "") for i in view.items if i.role in ("field", "textbox")]
        others = {_fold(self.name(e)) for e in [*self.entries, *self.did, *self.had, *(e for e, _ in self.failed)]} - {_fold(self.name(entry))}
        return any(h and h in others for h in held) and _fold(self.name(entry)) not in held

    def _same_control(self, todo, entry, view):
        if todo["own"]:
            mine = [i for i in view.items if i.role == todo["role"] and self.whose(i) == entry and (todo["named"] or i.name == todo["name"])]
            return mine[0] if mine else None
        alike = [i for i in view.items if i.role == todo["role"] and i.name == todo["name"] and i.group == todo["group"]] or [i for i in view.items if i.role == todo["role"] and i.name == todo["name"]]
        return alike[todo["nth"]] if todo["nth"] < len(alike) else alike[0] if len(alike) == 1 else None

    def _advance(self, step, item, after, failed, same, held):
        if self.walked or self.at >= len(self.entries):
            return
        if self.proving is not None:
            if self.proving and step["action"] == self.recipe[0]["action"] and not failed:
                self.proving, self.tries = self.proving[1:], 0
            return
        todo = self.recipe[self.step]
        if step["action"] != todo["action"]:        # scrolled there, waited, went back: now the step itself
            return
        if failed or todo["action"] in ("type", "choose") and not held and not self._holds(after, item, todo["text"]):
            if self.tries >= 2:
                self._fails("the field did not take it" if not failed else "it did not work")
            return
        self._on(changed=not held and (todo["action"] in VALUES or todo["checked"] is not None or todo["role"] not in SELECTS and not same))

    def _holds(self, after, item, text) -> bool:
        now = next((i for i in after.items if item is not None and i.role == item.role and i.name == item.name), None)
        if now is None or self.agent._holds(after, item, text):             # (gone: the page went on with Enter)
            return True
        shown = str(getattr(now.ref, "value", "") or "") or next((s for s in now.state if _fold(s) in map(_fold, now.options)), "")
        return item.role in ("dropdown", "combobox") and (not shown or _fold(text) in _fold(shown))          # (a dropdown that does not say what is chosen in it)

    def _on(self, changed):
        values = [s["action"] in VALUES or s["checked"] is not None for s in self.recipe]
        self.touched = self.touched or changed and (values[self.step] or not any(values))
        self.step, self.tries, self.way, self.looks = self.step + 1, 0, "", 0
        if self.step >= len(self.recipe):
            (self.did if self.touched else self.had).append(self.entries[self.at])
            self.at, self.step, self.touched, self.in_a_row = self.at + 1, 0, False, 0

    def missed(self, why):
        """A step of the program was not taken: something about it is not as it was with the first one."""
        core.log.info("pc: a repeated step was not taken")
        if self.at < len(self.entries):
            self._fails(why)
        else:
            self.walk, self.turning = [], 0
            self.pages = max(self.pages, MOST_PAGES)            # no further, and that is told

    def _fails(self, why):
        self.failed.append((self.entries[self.at], why))
        self.at, self.step, self.tries, self.touched, self.looks, self.in_a_row = self.at + 1, 0, 0, False, 0, self.in_a_row + 1
        if self.in_a_row >= 3:                      # then it is not the entry, it is the recipe
            self.failed += [(e, why) for e in self.entries[self.at:]]
            self.at = len(self.entries)

    # -------------------------------------------------- what is said of it
    def progress(self) -> str:
        from i18n import tr
        return tr("{at} of {all}: {name}", at=len(self.did) + len(self.had) + len(self.failed) + 1, all=len(self.did) + len(self.had) + len(self.failed) + len(self.entries) - self.at, name=self.name(self.entries[self.at])) if self.at < len(self.entries) else ""

    def is_all(self) -> bool:
        """Is the task over with that? Not when a second one follows, when something failed, or when the list goes on."""
        return not self.wrong and not self.failed and not self.more and self.pages < MOST_PAGES and not AND_THEN.search(self.goal)

    def over(self) -> str:
        """The sentence for the person."""
        from i18n import tr
        done = [self.name(e) for e in self.did]
        text = tr("Done for all {n}: {names}.", n=len(done), names=", ".join(done[:8]) + (" …" if len(done) > 8 else "")) if done else ""
        if self.had:
            text += " " + tr("{n} had it already: {names}.", n=len(self.had), names=", ".join(self.name(e) for e in self.had[:6]) + (" …" if len(self.had) > 6 else ""))
        return text.strip()

    def gives_back(self) -> tuple:
        """(for the history, the next note) for the model, which takes over from here."""
        if self.wrong:
            told, self.wrong = self.wrong, ""
            return "looked at the first entry again: its change was not kept", told
        self.given_back = not self.more or bool(self.failed)
        done = f"the program did the same for {len(self.did)} entries and saw each of them change" + (f", and {len(self.had)} had it already" if self.had else "")
        if self.failed:
            left = "; ".join(f"{self.name(e)} ({why})" for e, why in self.failed[:12])
            return f"{done}. It did not work for: {left}", f"It is done for {len(self.did) + len(self.had)} entries; do not touch these again. Do it yourself for the ones that are left: {left}. Then say done."
        if self.more or self.pages >= MOST_PAGES:
            return f"{done}, on this page of the list ({self.more})", "All entries on this page of the list are done; do not touch them again. The list goes on: go to its next page, the program goes on there. If there is no next page, say done."
        return done, f"It is done for all {len(self.did) + len(self.had)} entries; do not touch them again. Go on with what else the task asks for, or say done."
