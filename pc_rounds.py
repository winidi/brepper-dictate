"""Does a task of "Do it" get on, or does it go round in circles?

    r = Rounds(goal, view)
    r.look(view, steps)             how many steps in a row brought nothing that was not there before
    r.again(step, item, steps)      why a step is not taken once more, for the model; "" when it is fine
    r.went(step, item, told)        what came of a step

pc_agent.py knows the same step on the same screen, and that one it does not
take twice. A circle of several steps passed by that: a menu opened and
closed, words marked and made bold and marked and made plain again. On a
page something small differs each time ("draft saved" comes and goes), so
the whole screen was never quite the same. So what is there is taken piece by
piece here: a control with its state, a line of the text. A step gets on when
a piece comes that never was there, or one goes that never went before. Each
piece can do that once, so a circle has nothing left soon, whatever it is made
of. (A page that counts the seconds always has something new; the steps and
the time are limited all the same.)
"""
import re
from urllib.parse import urlsplit

NOTE, CHECK, END = 3, 5, 8          # so many steps for nothing: told to the model, looked at whether it is done, over
ACTS = {"click", "double", "type", "choose", "press", "back", "change", "drag", "hand", "open", "search", "switch"}
CLOCK = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
PICTURE = re.compile(r"\bpicture in the window changed|\bcannot be seen just now\b")
KEYS = {"b": "bold", "i": "italic", "u": "underlined"}
STYLES = re.compile(r"\b(?:fett|bold|kursiv|italics?|unterstr\w*|underlined?|durchgestr\w*|strike\w*|aufzählung\w*|\w*liste|bullet\w*|numbered|\w*list|zitat|quote)\b", re.I)
LOOKS = ((r"fett(?:e[mnrs]?|gedruckt\w*|schrift)?|bold", ("bold", "heading")), (r"kursiv\w*|italics?", ("italic",)), (r"unterstr\w+|underlined?", ("underlined",)),
         (r"größer|bigger|larger", ("larger", "heading")), (r"aufzählung\w*|stichpunkt\w*|bullet\w*|nummerier\w+|numbered", ("list",)),
         (r"rot(?:e[mnrs]?)?|red", ("red",)), (r"blau(?:e[mnrs]?)?|blue", ("blue",)), (r"grün(?:e[mnrs]?)?|green", ("green",)), (r"gelb(?:e[mnrs]?)?|yellow", ("yellow",)))
UNDRESS = re.compile(r"\b(?:nicht|kein\w*|ohne|entfern\w*|weg|normal\w*|remove|not|no longer|plain|without)\b", re.I)
SAME_AGAIN = 2                      # so often a thing is refused; who still wants it gets it


def _fold(text) -> str:
    import pc_agent                     # it imports this module
    return pc_agent.fold(text)


def pieces(view) -> set:
    """What there is to see, piece by piece, without where the cursor is and the time of day."""
    at = view.kind, view.hwnd, urlsplit(view.url)._replace(fragment="").geturl() if view.url else ""
    return {(at, i.role, i.name, i.group, *sorted(CLOCK.sub("", s) for s in i.state if s != "has the cursor")) for i in view.items} \
        | {(at, CLOCK.sub("", ln)) for ln in view.lines} | {at}


def unstyled(goal, view, steps) -> list:
    """What the task says of the looks of words ("fett", "rot", "als Aufzählung") and what no word in the text on the page has yet.
    The model says "all done" as well when it forgot to mark the heading first; the page tells how its words look."""
    import pc_agent
    goal = re.sub(r"[\"„“”«»].*?[\"“”«»]", " ", goal)
    if view.kind != "page" or UNDRESS.search(goal) or not any(s[0] == "mark" for s in steps):
        return []
    now = " ".join(re.sub(r'"[^"]*"', "", pc_agent.look_of(i)) for i in view.items)
    asked = [(m[0], names) for rx, names in LOOKS if (m := re.search(rf"\b(?:{rx})\b", goal, re.I))]
    return [word for word, names in asked if not any(re.search(rf"\b{n}\b", now) for n in names)]


class Rounds:
    def __init__(self, goal, view):
        self.goal = goal
        self.there = pieces(view)
        self.seen, self.gone = set(self.there), set()
        self.counted = 0            # how many of the steps were looked at
        self.barren = 0             # steps in a row that brought nothing
        self.words = ""             # what is marked now
        self.marks = {}             # words -> what came of marking them last, and after how many steps that was
        self.styled = {}            # (words, button) -> how often it was refused to press that for them once more

    def look(self, view, steps) -> int:
        now, new = pieces(view), steps[self.counted:]
        acted = [s for s in new if s[0] in ACTS]
        self.counted = len(steps)
        lost = self.there - now - self.gone
        drawn = any(PICTURE.search(s[2]) or s[0] == "hand" and s[2].startswith("done") for s in acted)       # a line on a drawing board is no word
        if now - self.seen or lost or drawn:
            self.barren = 0
        else:
            self.barren += len(acted)
        self.seen |= now
        self.gone |= lost
        self.there = now
        return self.barren

    def note(self) -> str:
        return (f"The last {self.barren} steps only brought back what was on the screen before: that is a circle. If what the task asks for is there, say done. "
                "What worked once is not done again. Else take a way that was not tried yet, or stop and say what is missing.")

    def _button(self, step, item) -> tuple:
        """The button or the keys that give marked words a look, and take it back the second time."""
        if step["action"] == "click" and item is not None and item.role in ("button", "clickable", "switch", "checkbox") and STYLES.search(item.name):
            return item.role, item.name
        key = re.fullmatch(r"(?:ctrl|strg|cmd)\+([biu])", step["text"].strip().lower()) if step["action"] == "press" else None
        return ("keys", KEYS[key[1]]) if key else ()

    def again(self, step, item, steps) -> str:
        import pc_agent
        if step["action"] == "mark":
            words = _fold(step["text"])
            how, at = self.marks.get(words, ("", 0))
            if how.startswith("failed") and "in one piece" not in how:
                return "These words were not found there just now. Copy words exactly as they stand in the text, one line of it is enough."
            if how and "(place" not in how and words == self.words and not any(s[0] in ACTS and not s[2].startswith("failed") for s in steps[at:]):
                return ("These words are marked already, that worked. Now comes what is to be done with them: its button, by the number in the list, or the keys for it "
                        "(ctrl+b bold, ctrl+i italic, ctrl+u underlined).")
            return ""
        button = self._button(step, item)
        if not button or not self.words or pc_agent.BACK_AGAIN.search(self.goal) or self.styled.get((self.words, button), SAME_AGAIN) >= SAME_AGAIN:
            return ""
        self.styled[self.words, button] += 1
        return (f'That was done to these very words already, by your own step, and it worked: "{pc_agent._short(button[1], 40)}" once more would take it back. '
                "Go on with what is left of the task, or say done.")

    def went(self, step, item, told):
        if step["action"] == "mark":
            words = _fold(step["text"])
            self.marks[words] = told, self.counted + 1
            if told.startswith("marked"):
                self.words = words
            return
        if told.startswith("failed"):
            return
        button = self._button(step, item)
        if button and self.words:
            if "the marked words are plain" in told or "nothing on the screen changed" in told:
                self.styled.pop((self.words, button), None)
            else:
                self.styled[self.words, button] = 0
        elif step["action"] in ("type", "change"):
            self.words = ""             # the text is another one now
            self.marks.clear()
            self.styled.clear()
