"""PC control and Recall with a cloud model: what they hand it, and what stays here."""
import json
from types import SimpleNamespace as NS

import pytest

import bot
import cloud_client
import cloud_guard
import cloud_models
import pc_agent
import recall_agent
import test_pc_agent as pc
import test_recall_agent as rc
from fake_cloud import KEY, FakeCloud
from test_pc_agent import quick  # noqa: F401 — a fixture
from test_recall_agent import clock, store  # noqa: F401 — fixtures


@pytest.fixture
def cloud():
    with FakeCloud() as c:
        yield c


@pytest.fixture
def make(cloud, tmp_path):
    def model(limit=1.0, pictures=True, **cfg):
        p = cloud_models.PROVIDERS["anthropic"]
        return cloud_client.CloudModel(cloud_models.Choice(p, cloud.base("anthropic"), p.model(p.quick), p.model(p.eyes) if pictures else None, limit=limit),
                                       KEY, cfg, cloud_guard.Ledger(tmp_path / "spent.json"))
    return model


def script(cloud, *steps, kind="do", check=None):
    left = list(steps)

    def answer(messages, schema):
        names = set((schema or {}).get("properties") or {})
        if names == {"kind"}:
            return json.dumps({"kind": kind})
        if "finished" in names:
            return json.dumps(check or pc.yes("Hallo"))
        return json.dumps(left.pop(0) if left else pc.step("stop", text="Ende")) if schema else "Antwort"
    cloud.answer = answer


def sent(cloud) -> str:
    return json.dumps([r[2] for r in cloud.requests], ensure_ascii=False)


def test_a_task_runs_with_a_cloud_model(cloud, make):
    desk = pc.Desk(pc.FORM, clicks={"Übernehmen": pc.saved})
    script(cloud, pc.step("type", 1, "Mika"), pc.step("click", 2), pc.step("done", text="Gespeichert als Mika"), check=pc.yes("Gespeichert als Mika", "Der Name ist jetzt Mika."))
    c = pc.client(make(), desk)
    text, _ = pc.run(c)
    assert desk.did == [("set", "Name", "Mika"), ("click", "Übernehmen", "")] and c.outcome == "done" and "Mika" in text


def test_a_private_window_is_not_shown_but_another_one_can_be_opened(cloud, make):
    desk = pc.Desk([("button", "Überweisen", ""), ("text", "Kontostand 1.234,56 €", "")], title="Kontoübersicht", app="starmoney", text="Kontostand 1.234,56 €")
    desk.w.program = "StarMoney"
    script(cloud, pc.step("press", text="ctrl+c"), pc.step("stop", text="Das bleibt privat."))
    c = pc.client(make(), desk)
    text, _ = pc.run(c, "Was steht da?")
    assert cloud.requests and "private window" in sent(cloud)
    for word in ("Kontostand", "1.234", "Überweisen", "StarMoney", "Kontoübersicht", '"image"'):
        assert word not in sent(cloud)
    assert desk.did == [], "the guard still knows that it is a bank"


def test_a_question_about_a_private_window_is_answered_with_the_reason(cloud, make):
    desk = pc.Desk([], title="Umsätze", app="starmoney", text="hunter2")
    desk.w.program = "StarMoney"
    script(cloud, kind="look")
    with pytest.raises(RuntimeError, match="never sent to a cloud model"):
        pc.run(pc.client(make(), desk), "Was steht da?")
    assert "hunter2" not in sent(cloud) and "StarMoney" not in sent(cloud) and "Umsätze" not in sent(cloud) and '"image"' not in sent(cloud)


def test_pictures_only_when_allowed(cloud, make, monkeypatch):
    monkeypatch.setattr(cloud_client, "smaller", lambda data, side: (data, "jpeg"))
    desk = pc.Desk([], text="")
    script(cloud, kind="look")
    pc.run(pc.client(make(pictures=True), desk), "Was ist auf dem Bild?")
    assert '"image"' in sent(cloud)
    cloud.requests.clear()
    with_text = pc.Desk([], text="Ein paar Worte")
    pc.run(pc.client(make(pictures=False), with_text), "Was ist auf dem Bild?")
    assert '"image"' not in sent(cloud) and "Ein paar Worte" in sent(cloud)


@pytest.mark.parametrize("answer,goes_on", [("once", True), ("deny", False)])
def test_at_the_days_limit_the_person_is_asked(cloud, make, answer, goes_on):
    m = make(limit=0.5)
    m.ledger.add("anthropic", 0.51, 1, 1)
    script(cloud, pc.step("stop", text="Ende"))
    c = pc.client(m, pc.Desk(pc.FORM))
    pieces = []
    try:
        text, pieces = pc.run(c, answer=answer)
    except RuntimeError as e:
        assert not goes_on and "limit" in str(e)
    assert bool(cloud.requests) is goes_on
    if goes_on:
        assert isinstance(pieces[0], bot.Approval) and "50 cents" in pieces[0].reason


def test_recall_hands_over_only_the_passages_and_no_private_page(cloud, make, store):  # noqa: F811
    rc.put(store, "https://www.sparkasse.de/onlinebanking/umsaetze", "Umsätze Faultiere e. V.", ["Faultiere Spende 250 Euro an den Verein der Faultiere."], "2026-12-21T21:00")
    seen = []

    def answer(messages, schema):
        text = messages[-1]["content"][0]["text"]
        seen.append(text)
        names = set(schema["properties"])
        if "searches" in names:
            return json.dumps(rc.plan("Faultiere Baum", "Faultiere"))
        if "picks" in names:
            return json.dumps({"picks": [{"n": 1, "why": "x", "fit": "sure", "quote": rc.CARE}], "answer": "Etwa alle acht Tage.", "told": True})
        return json.dumps({"says": "acht Tage", "wrong": "", "true": True})
    cloud.answer = answer
    c = recall_agent.RecallClient({"recall_enabled": True}, NS(store=store, bridge=None), model=make())
    out = "".join(p for p in c.stream([{"role": "user", "content": "How often do sloths (Faultiere) climb down?"}]) if isinstance(p, str))
    assert "acht Tage" in out
    assert any("Faultiere – Wikipedia" in t for t in seen) and "Spende" not in sent(cloud) and "sparkasse" not in sent(cloud)
    assert "Winterreifen" not in sent(cloud), "a page that has nothing to do with it"


def test_the_guard_judges_a_private_window_as_before():
    v = pc_agent.View(kind="window", app="chrome", title="a private window", private="x", called="Online-Banking – Sparkasse")
    c = pc.client(pc.Model(), pc.Desk([]))
    assert c._context(v, pc.step("press", text="enter"))["title"] == "Online-Banking – Sparkasse"


def test_no_picture_of_a_private_window_whoever_asks(cloud, make):
    text = pc_agent.screen_text(pc_agent.View(kind="window", app="x", title="a private window", private="No."), "a task")
    with pytest.raises(cloud_client.CloudError, match="never sent"):
        make().chat([{"role": "user", "content": [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,/9j/"}}]}])
    assert not cloud.requests


@pytest.mark.parametrize("trouble,word", [("limit", "limit of"), ("key", "does not accept the key"), ("credit", "no credit"), ("none", "key for Mistral is missing")])
def test_recall_says_why_the_cloud_model_did_not_think(cloud, make, store, trouble, word):  # noqa: F811
    m, cfg = make(), {}
    if trouble == "limit":
        m.ledger.add("anthropic", 5, 1, 1)
    elif trouble == "key":
        m.key = "wrong"
    elif trouble == "credit":
        cloud.faults.append((402, "credit balance is too low", {}))
    else:
        m, cfg = None, {"assist_where": "cloud", "cloud_provider": "mistral"}
    c = recall_agent.RecallClient(cfg, NS(store=store, bridge=None), model=m)
    out = "".join(p for p in c.stream([{"role": "user", "content": "Wo stand das mit den Faultieren?"}]) if isinstance(p, str))
    assert word in out and "wikipedia.org" in out, "why, and what the words alone found"


def test_a_program_the_person_keeps_brepper_out_of_is_not_named(cloud, make):
    desk = pc.Desk([("text", "Liebes Tagebuch", "")], title="Tagebuch 2026", app="tagebuch")
    desk.w.program = "Mein Tagebuch"
    script(cloud, pc.step("stop", text="Ende"))
    pc.run(pc.client(make(pc_never="tagebuch"), desk, pc_never="tagebuch"), "Mach das fertig")
    assert "private window" in sent(cloud) and "Tagebuch 2026" not in sent(cloud) and "Liebes" not in sent(cloud)


def test_a_private_window_is_not_named_in_plain_talk_or_among_the_others(cloud, make):
    desk = pc.Desk(pc.FORM)
    bank = NS(hwnd=5, pid=2, program="StarMoney", exe="starmoney", title="Umsätze Dezember", own=False, minimized=False)
    desk.windows = lambda: [desk.w, bank]
    script(cloud, pc.step("stop", text="Ende"))
    pc.run(pc.client(make(), desk), "Mach das")
    assert "Testfenster" in sent(cloud) and "Umsätze" not in sent(cloud)
    cloud.requests.clear()
    desk.w = bank
    script(cloud, kind="talk")
    pc.run(pc.client(make(), desk), "Wie hoch ist die Zugspitze?")
    assert cloud.requests and "Umsätze" not in sent(cloud)
