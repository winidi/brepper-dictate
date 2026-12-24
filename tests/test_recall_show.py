"""recall_show: which address is opened, what is asked of the extension, what the person is told. No browser is
started here; tests/extension holds the tests in a real one."""
import json
import re
import urllib.parse
from pathlib import Path

import pytest

import recall_show
from recall_show import at_time, fragment_link, pdf_page, show, video_time, web_address

LONG = "The lighthouse keeper wrote down every ship that passed between the two islands in the autumn of 1911."


class Refused(RuntimeError):
    def __init__(self, text, kind="refused"):
        super().__init__(text)
        self.kind = kind


class FakeBridge:
    """answers: one per call, a dict or an exception. comes: the extension connects while it is waited for."""

    def __init__(self, *answers, connected=True, comes=False):
        self.answers, self.on, self.comes, self.calls = list(answers), connected, comes, []

    def connected(self):
        return self.on

    def wait_connected(self, timeout=5.0):
        self.on = self.on or self.comes
        return self.on

    def call(self, op, timeout=10, **args):
        self.calls.append((op, timeout, args))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            self.on = getattr(a, "kind", "") not in ("lost", "offline")
            raise a
        return a


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(recall_show, "open_in_browser", lambda u: urls.append(u) or True)
    monkeypatch.setattr(recall_show, "_let_browser_forward", lambda: None)
    return urls


def directives(link):
    return [tuple(urllib.parse.unquote(x) for x in d.removeprefix("text=").split(",")) for d in link.split(":~:")[1].split("&")]


# ---------------------------------------------------------------------- addresses
@pytest.mark.parametrize("bad", ["", None, "javascript:alert(1)", "file:///C:/Windows/win.ini", "ftp://x.org/a", "ms-settings:display",
                                 "C:\\Windows\\notepad.exe", "\\\\server\\share", "data:text/html,x", "http://", "https:///x", "//x.org",
                                 "http://x.org:99999/", "http://x.org/\r\nSet: 1", "chrome://settings", "x.org/a"])
def test_only_web_addresses(bad, opened):
    assert web_address(bad) == ""
    assert show({"url": bad, "link": bad, "quote": LONG}, None).how == "failed"
    assert opened == []
    assert fragment_link(bad, LONG) == ""


def test_the_real_opener_checks_the_address_again(monkeypatch):
    monkeypatch.setattr(recall_show.os, "startfile", lambda u: pytest.fail("opened"), raising=False)
    monkeypatch.setitem(__import__("sys").modules, "webbrowser", None)
    assert recall_show.open_in_browser("file:///etc/passwd") is False


def test_addresses_keep_what_they_say():
    assert web_address(" https://x.org/a?b=c%20d&e=ü#f ") == "https://x.org/a?b=c%20d&e=ü#f"
    assert web_address('https://x.org/a b"c') == "https://x.org/a%20b%22c"


# ---------------------------------------------------------------------- text fragments
def test_short_quote_is_whole():
    link = fragment_link("https://x.org/a", "Preheat the oven, then wait")
    assert link == "https://x.org/a#:~:text=Preheat%20the%20oven%2C%20then%20wait"


def test_long_quote_is_start_and_end():
    first, second = directives(fragment_link("https://x.org/a", LONG))
    assert first == ("The lighthouse keeper wrote down every", "islands in the autumn of 1911")
    assert len(second) == 1 and second[0] in LONG


def test_what_has_a_meaning_in_a_fragment_is_encoded():
    link = fragment_link("https://x.org/", "well-known: a, b & c = d")
    said = link.split("text=")[1]
    assert not re.search(r"[,&=\-]", said) and urllib.parse.unquote(said) == "well-known: a, b & c = d"


def test_a_fragment_of_its_own_stays():
    assert fragment_link("https://x.org/a#part-2", "three little words").startswith("https://x.org/a#part-2:~:text=")
    assert fragment_link("https://x.org/a#:~:text=old", "three little words") == "https://x.org/a#:~:text=three%20little%20words"


def test_left_out_words_and_lines_are_not_looked_for():
    first = directives(fragment_link("https://x.org/a", "… keeper wrote down every ship … in the autumn of 1911 …"))[0]
    assert first == ("keeper wrote down every ship", "in the autumn of 1911")
    first = directives(fragment_link("https://x.org/a", "A head line of the page\nand the text that stands below it"))[0]
    assert first == ("A head line of the page", "the text that stands below it")


def test_scripts_without_spaces():
    q = "灯台守は一九一一年の秋に、二つの島の間を通るすべての船を書き留めた。それは長い仕事だった。"
    first = directives(fragment_link("https://x.jp/", q))[0]
    assert first == ("灯台守は一九一一年の秋に", "それは長い仕事だった")


def test_no_words_no_fragment_and_never_endless():
    assert fragment_link("https://x.org/a", "— … !") == "https://x.org/a"
    assert len(fragment_link("https://x.org/a", "ü" * 9000)) < 2500
    assert len(fragment_link("https://x.org/" + "a" * 1800, LONG)) < 2300


# ---------------------------------------------------------------------- videos and PDFs
@pytest.mark.parametrize("quote, lines, want", [
    ("[12:34] and then he said", [], 754), ("1:02:03 the end of it", [], 3723), ("0:05 hello there", [], 5),
    ("and then he said", ["12:30 before that", "12:34 and then he said so"], 754),
    ("and then he said", ["see 12:34 for more"], None), ("at 12:34 he says it", [], None),
    ("a comment without any time", ["Two days ago"], None), ("12:345 is a number", [], None)])
def test_video_time(quote, lines, want):
    assert video_time({"quote": quote, "lines": lines}) == want


def test_at_time_replaces_the_old_time():
    assert at_time("https://www.youtube.com/watch?v=abc&t=5s&list=x#c", 754) == "https://www.youtube.com/watch?v=abc&list=x&t=754s"
    assert at_time("https://youtu.be/abc123", 5) == "https://youtu.be/abc123?t=5s"


def test_a_line_of_a_transcript_opens_the_video_there(opened):
    b = FakeBridge({"tab": 1, "url": "https://www.youtube.com/watch?v=abc&t=754s", "title": "V"})
    out = show({"url": "https://www.youtube.com/watch?v=abc", "quote": "[12:34] and then he said"}, b)
    assert out.how == "opened" and "12:34" in out.text and opened == []
    assert b.calls[0][0] == "open" and b.calls[0][2]["url"].endswith("&t=754s")
    show({"url": "https://www.youtube.com/watch?v=abc", "quote": "[12:34] and then he said"}, None)
    assert opened == ["https://www.youtube.com/watch?v=abc&t=754s"]


def test_a_comment_under_a_video_is_a_passage(opened):
    b = FakeBridge({"how": "exact", "tab": 1, "url": "u", "text": "x"})
    show({"url": "https://www.youtube.com/watch?v=abc", "quote": "What a lovely lighthouse this is"}, b)
    assert b.calls[0][0] == "show"


def test_pdf_opens_at_its_page(opened):
    assert pdf_page({"quote": "Seite 3 von 12"}) == 3 and pdf_page({"quote": "x", "lines": ["[Page 7]"]}) == 7
    assert pdf_page({"quote": "Pages are many"}) is None
    out = show({"url": "https://x.org/paper.pdf", "quote": "three little words", "lines": ["[Page 7]"]}, None)
    assert opened == ["https://x.org/paper.pdf#page=7:~:text=three%20little%20words"] and "7" in out.text
    show({"url": "https://x.org/paper.pdf#page=4", "quote": "three little words"}, None)
    assert opened[1].startswith("https://x.org/paper.pdf#page=4:~:text=")


# ---------------------------------------------------------------------- the extension
HIT = {"title": "T", "host": "x.org", "time": 1, "quote": LONG, "url": "https://x.org/list", "link": "https://x.org/post/1",
       "at": "https://x.org/list?p=2", "lines": ["one", "two"], "block": 5, "page": 9}


@pytest.mark.parametrize("answer, how", [
    ({"how": "exact"}, "exact"), ({"how": "close"}, "close"), ({"how": "close", "why": "hidden"}, "close"), ({"how": "gone"}, "gone"),
    ({"how": "blocked", "why": "dialog"}, "blocked"), ({"how": "blocked", "why": "sign-in"}, "blocked"), ({"how": "blocked", "why": "check"}, "blocked"),
    ({"how": "gone", "why": "error"}, "failed"), ({"how": "gone", "why": "newer"}, "opened"), ({"how": "??"}, "failed")])
def test_what_the_extension_says(answer, how, opened):
    b = FakeBridge({"tab": 3, "url": "https://x.org/post/1", "text": "x", "ms": 5, **answer})
    out = show(HIT, b)
    assert (out.how, out.url) == (how, "https://x.org/post/1") and out.text.endswith(".") and opened == []
    op, timeout, args = b.calls[0]
    assert op == "show" and timeout > args["wait"] + 5
    assert args["link"] == HIT["link"] and args["url"] == HIT["url"] and args["at"] == HIT["at"] and args["quote"] == LONG and args["lines"] == ["one", "two"]
    json.dumps(args)


def test_no_extension_opens_the_default_browser(opened):
    out = show(HIT, FakeBridge(connected=False))
    assert out.how == "opened" and opened == [out.url] and out.url.startswith("https://x.org/post/1#:~:text=The%20lighthouse")
    assert show(HIT, None).how == "opened"


def test_the_browser_starts_and_brings_the_extension(opened):
    b = FakeBridge({"how": "exact", "url": "https://x.org/post/1"}, connected=False, comes=True)
    assert show(HIT, b).how == "exact" and len(opened) == 1


def test_the_extension_loads_itself_again_meanwhile(opened):
    b = FakeBridge(Refused("lost", "lost"), {"how": "exact", "url": "u"}, comes=True)
    assert show(HIT, b).how == "exact" and opened == [] and len(b.calls) == 2


def test_the_extension_refuses(opened):
    assert show(HIT, FakeBridge(Refused("no"))).how == "opened" and len(opened) == 1


def test_no_answer_does_not_open_the_page_twice(opened):
    assert show(HIT, FakeBridge(Refused("late", "timeout"))).how == "opened" and opened == []


def test_a_page_without_a_passage(opened):
    b = FakeBridge({"tab": 1, "url": "https://x.org/post/1", "title": ""})
    assert show({**HIT, "quote": ""}, b).how == "opened" and b.calls[0][0] == "open"


def test_nothing_can_be_opened(monkeypatch):
    monkeypatch.setattr(recall_show, "open_in_browser", lambda u: False)
    assert show(HIT, None).how == "failed"


def test_what_is_logged_holds_no_text(opened, caplog):
    caplog.set_level("INFO")
    show(HIT, FakeBridge({"how": "exact", "url": "https://x.org/post/1"}))
    show(HIT, None)
    assert "lighthouse" not in caplog.text and "x.org" not in caplog.text


# ---------------------------------------------------------------------- the extension's files
def test_the_extension_has_one_build_number():
    """Brepper compares build.json with what the running extension says of itself (BUILD in background.js): were they
    different, it would load itself again and still be the old one."""
    base = Path(recall_show.__file__).parent / "browser-extension"
    disk = json.loads((base / "build.json").read_text(encoding="utf-8"))
    code = re.search(r"^const BUILD = '(\d+)';", (base / "background.js").read_text(encoding="utf-8"), re.M).group(1)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    assert disk["build"] == code and disk["version"] == manifest["version"]


def test_the_extension_knocks_at_brepper_s_port():
    """The port stands in two places, the extension cannot read core.py: were they different, neither would find the other."""
    import core
    import recall_server
    code = (Path(recall_show.__file__).parent / "browser-extension" / "background.js").read_text(encoding="utf-8")
    port = int(re.search(r"^const DEFAULT_SINK_PORT = (\d+);", code, re.M).group(1))
    assert port == recall_server.PORT == core.DEFAULT_CONFIG["assist_port"]


@pytest.mark.parametrize("line, second", [("0:35", 35), ("1:02:03", 3723), ("35 Sekunden", 35), ("1 Minute, 15 Sekunden", 75), ("2 Minuten", 120),
                                          ("1 hour, 2 minutes, 3 seconds", 3723), ("1:15 1 Minute, 15 Sekunden", 75), ("12", None), ("vor 3 Minuten", None), ("3 Minuten kochen", None),
                                          ("0:35 and then", None), ("", None), ("5 h", 18000)])
def test_a_line_that_is_only_a_time(line, second):
    assert recall_show._time_line(line) == second


def test_the_second_a_line_of_a_transcript_is_spoken_at():
    lines = ["Great talk, 12 minutes well spent", "Kapitel 1", "35 Sekunden", "I never graduated from college.", "47 Sekunden", "Three stories from my life.", "Mehr anzeigen", "9:00", "x",
             "0:59 with the time in it"]
    assert recall_show.second_before(lines, "graduated from college") == 35 and recall_show.second_before(lines, "Three stories") == 47
    assert recall_show.second_before(lines, "with the time in it") == 59 and recall_show.second_before(lines, "Great talk, 12 minutes") is None
    assert recall_show.second_before(lines, "not there at all") is None
    said = ["4:10", "It wasn't all romantic, I didn't have a dorm room", "4:14", "so I slept on the floor in friends' rooms", "4:18", "I returned Coke bottles for the 5 cent deposits",
            "4:22", "to buy food with and I would walk the seven miles", "4:25", "across town every Sunday night to get one good meal a week"]
    assert recall_show.second_before(said, "I returned coke bottles for the 5 cent deposits to buy food with, and I would walk the 7 miles across town every Sunday night") == 258
    assert recall_show.second_before(said, "He tells how he had no money at all and slept in the park every night") is None
