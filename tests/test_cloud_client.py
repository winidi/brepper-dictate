"""cloud_client.py against stand-ins that keep to each provider's documentation (fake_cloud.py)."""
import json
import threading
import time

import pytest

import cloud_client
import cloud_guard
import cloud_models
import local_model
import pc_agent
import recall_agent
from fake_cloud import KEY, FakeCloud
from local_model import NoModel, Stopped

ALL = [k for k in cloud_models.PROVIDERS if k != "own"]
EVERY = [*ALL, "own"]
STEP = {"type": "object", "properties": {"kind": {"type": "string", "enum": ["do", "look"]}, "n": {"type": "integer", "minimum": 1},
                                         "words": {"type": "array", "items": {"type": "string"}, "maxItems": 3}, "why": {"type": "string"}},
        "required": ["kind", "n", "words"]}


@pytest.fixture
def cloud():
    cloud_client._refused.clear()
    with FakeCloud() as c:
        yield c


@pytest.fixture
def ledger(tmp_path):
    return cloud_guard.Ledger(tmp_path / "spent.json")


def picture(w=2400, h=1200, kind="JPEG") -> bytes:
    from PyQt6.QtCore import QBuffer
    from PyQt6.QtGui import QImage
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(0x336699)
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    img.save(b, kind)
    return bytes(b.data())


def model(cloud, who, ledger, pictures=False, key=KEY, limit=1.0, cfg=None, name=""):
    p = cloud_models.PROVIDERS[who]
    m = p.model(name or p.quick or "some-model")
    choice = cloud_models.Choice(p, cloud.base(who), m, p.model(p.eyes or "some-model") if pictures else None, limit=limit)
    return cloud_client.CloudModel(choice, key, cfg, ledger)


def ask(text="What now?", system="Decide."):
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


# ---------------------------------------------------------------- the three languages

@pytest.mark.parametrize("who", EVERY)
def test_an_answer_in_every_language(cloud, ledger, who):
    seen = []
    cloud.answer = lambda messages, schema: seen.append(messages) or "Grüß dich"
    m = model(cloud, who, ledger)
    said = m.chat([{"role": "system", "content": "Be kind."}, {"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"},
                   {"role": "user", "content": "And now?"}])
    assert said == "Grüß dich"
    texts = [(x["role"], x["content"] if isinstance(x["content"], str) else x["content"][0]["text"]) for x in seen[0]]
    assert texts == [("system", "Be kind."), ("user", "Hi"), ("assistant", "Hello"), ("user", "And now?")]


@pytest.mark.parametrize("who", EVERY)
def test_every_model_we_recommend_takes_the_request(cloud, ledger, who):
    for m in cloud_models.PROVIDERS[who].models:
        cloud.answer = lambda messages, schema: '{"kind": "do", "n": 2, "words": ["a"]}'
        assert model(cloud, who, ledger, name=m.id).json(ask(), STEP) == {"kind": "do", "n": 2, "words": ["a"]}
        assert "".join(model(cloud, who, ledger, name=m.id).stream(ask()))
    assert not cloud_client._refused or not any(cloud_client._refused.values()), "something had to be left out"


@pytest.mark.parametrize("who", EVERY)
@pytest.mark.parametrize("schema", [pc_agent.SORT_SCHEMA, pc_agent.STEP_SCHEMA, pc_agent.CHECK_SCHEMA, recall_agent.PLAN_SCHEMA, recall_agent.FOLLOW_SCHEMA,
                                    recall_agent.JUDGE_SCHEMA, recall_agent.PAGE_SCHEMA, recall_agent.COMPARE_SCHEMA, recall_agent.CHECK_SCHEMA])
def test_our_own_forms_are_allowed_everywhere(cloud, ledger, who, schema):
    def fill(s):
        if "enum" in s:
            return s["enum"][0]
        return {"string": "x", "integer": 1, "boolean": True, "number": 1.5}.get(s.get("type")) or (
            [fill(s["items"])] if s["type"] == "array" else {k: fill(v) for k, v in s["properties"].items()})
    cloud.answer = lambda messages, form: json.dumps(fill(schema)) if form else "no form"
    assert model(cloud, who, ledger).json(ask(), schema) == fill(schema)
    assert len(cloud.requests) == 1


@pytest.mark.parametrize("who", EVERY)
def test_a_stream_in_every_language(cloud, ledger, who):
    text = "Der Zug fährt um 14:05 Uhr – von Gleis 7."
    cloud.answer = lambda messages, schema: text
    cloud.usage = {"in": 900, "cached": 0, "written": 0, "out": 21}
    m = model(cloud, who, ledger)
    pieces = list(m.stream(ask()))
    assert "".join(pieces) == text and len(pieces) > 3
    assert (m.spent["in"], m.spent["out"], m.spent["calls"]) == (900, 21, 1)


@pytest.mark.parametrize("who", [w for w in EVERY if w != "own"])
def test_a_picture_goes_to_the_model_with_eyes_made_smaller(cloud, ledger, who):
    seen = []
    cloud.answer = lambda messages, schema: seen.append(messages) or "blue"
    m = model(cloud, who, ledger, pictures=True)
    assert m.sees is True
    content = [{"type": "text", "text": "Which colour?"}, local_model.image_part(picture())]
    assert m.chat([{"role": "user", "content": content}]) == "blue"
    p = cloud_models.PROVIDERS[who]
    assert cloud.requests[0][2]["model"] == p.eyes
    import base64
    from PyQt6.QtGui import QImage
    img = QImage.fromData(base64.b64decode(seen[0][0]["content"][1]["image_url"]["url"].split(",", 1)[1]))
    assert (img.width(), img.height()) == (p.model(p.eyes).side, p.model(p.eyes).side // 2)


def test_a_small_picture_stays_as_it_is():
    data = picture(300, 200, "PNG")
    assert cloud_client.smaller(data, 1456) == (data, "png")
    assert cloud_client.smaller(b"nothing", 1456)[0] == b"nothing"


def test_without_leave_no_picture_goes_out(cloud, ledger):
    m = model(cloud, "openai", ledger)
    assert m.sees is False
    with pytest.raises(RuntimeError, match="[Pp]icture"):
        m.chat([{"role": "user", "content": [{"type": "text", "text": "?"}, local_model.image_part(picture())]}])
    assert not cloud.requests


def test_thinking_is_off_and_nothing_is_kept_where_that_can_be_said(cloud, ledger):
    for who in ALL:
        model(cloud, who, ledger).chat(ask("x" * 10, "rule " * 600))
    sent = {who: body for who, _, body in cloud.requests}
    assert sent["openai"]["reasoning_effort"] == "none" and sent["openai"]["store"] is False and "temperature" not in sent["openai"]
    assert sent["anthropic"]["thinking"] == {"type": "disabled"} and sent["anthropic"]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert sent["gemini"]["store"] is False and sent["gemini"]["generation_config"]["thinking_level"] == "minimal"
    assert sent["mistral"]["reasoning_effort"] == "none" and sent["mistral"]["prompt_cache_key"].startswith("brepper-")
    assert sent["openrouter"]["provider"] == {"data_collection": "deny", "zdr": True, "require_parameters": True}
    assert sent["openrouter"]["reasoning"] == {"effort": "none"}
    assert sent["groq"]["reasoning_effort"] == "low"


def test_the_thoughts_of_a_model_are_not_the_answer(cloud, ledger):
    cloud.thoughts = True
    for who in ("anthropic", "gemini", "mistral"):
        assert model(cloud, who, ledger).chat(ask()) == "ready"


def test_a_field_that_may_be_missing_is_null_in_a_strict_form_and_gone_after_it(cloud, ledger):
    cloud.answer = lambda messages, schema: '{"kind": "do", "n": 1, "words": [], "why": null}'
    assert model(cloud, "openai", ledger).json(ask(), STEP) == {"kind": "do", "n": 1, "words": []}
    sent = cloud.requests[0][2]["response_format"]["json_schema"]["schema"]
    assert sent["required"] == ["kind", "n", "words", "why"] and sent["additionalProperties"] is False
    assert "additionalProperties" not in STEP, "our own schema was changed"


# ---------------------------------------------------------------- faults

FAULTS = [
    # who, status, the body as the documentation has it, the kind it has to be
    ("openai", 401, {"error": {"message": "Incorrect API key provided: sk-1234.", "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}}, "key"),
    ("openai", 429, {"error": {"message": "You exceeded your current quota", "type": "insufficient_quota", "param": None, "code": "credit_balance_exhausted"}}, "credit"),
    ("openai", 429, {"error": {"message": "x", "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"}}, "credit"),
    ("openai", 404, {"error": {"message": "The model does not exist", "type": "invalid_request_error", "param": None, "code": "model_not_found"}}, "model"),
    ("openai", 400, {"error": {"message": "maximum context length is 1050000 tokens", "type": "invalid_request_error", "param": "messages", "code": "context_length_exceeded"}}, "long"),
    ("openai", 403, {"error": {"message": "Country, region, or territory not supported", "type": "request_forbidden", "param": None, "code": "unsupported_country_region_territory"}}, "forbidden"),
    ("anthropic", 401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}, "key"),
    ("anthropic", 402, {"type": "error", "error": {"type": "billing_error", "message": "x"}}, "credit"),
    ("anthropic", 429, {"type": "error", "error": {"type": "rate_limit_error", "message": "x", "details": {"error_code": "enforced_spend_limit_reached"}}}, "credit"),
    ("anthropic", 413, {"type": "error", "error": {"type": "request_too_large", "message": "x"}}, "long"),
    ("anthropic", 404, {"type": "error", "error": {"type": "not_found_error", "message": "model: claude-x"}}, "model"),
    ("gemini", 400, {"error": {"code": "invalid_request", "message": "API key not valid. Please pass a valid API key."}}, "key"),
    ("gemini", 402, {"error": {"code": "payment_required", "message": "x"}}, "credit"),
    ("gemini", 429, {"error": {"code": "quota_exceeded", "message": "x"}}, "credit"),
    ("gemini", 404, {"error": {"code": "model_not_found", "message": "x"}}, "model"),
    ("openrouter", 402, {"error": {"code": 402, "message": "Insufficient credits"}}, "credit"),
    ("openrouter", 401, {"error": {"code": 401, "message": "No auth credentials found"}}, "key"),
    ("mistral", 401, {"message": "Unauthorized"}, "key"),
    ("groq", 413, {"error": {"message": "Request too large", "type": "tokens"}}, "long"),
]


@pytest.mark.parametrize("who,status,body,kind", FAULTS)
def test_a_fault_that_stays_is_said_once(cloud, ledger, who, status, body, kind):
    cloud.faults = [(status, body, {})] * 4
    with pytest.raises(cloud_client.CloudError) as e:
        model(cloud, who, ledger).chat(ask())
    assert e.value.kind == kind and cloud_models.PROVIDERS[who].name in str(e.value)
    assert "sk-1234" not in str(e.value) and len(cloud.requests) == 1
    assert ledger.today() == {}, "a refused call costs nothing"


@pytest.mark.parametrize("who,status,body", [
    ("openai", 429, {"error": {"message": "Rate limit reached. See your plan and billing details.", "type": "rate_limit_error", "param": None, "code": "slow_down"}}),
    ("openai", 500, {"error": {"message": "x", "type": "server_error", "code": None}}),
    ("anthropic", 529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}),
    ("anthropic", 429, {"type": "error", "error": {"type": "rate_limit_error", "message": "x"}}),
    ("gemini", 429, {"error": {"code": "rate_limit_exceeded", "message": "You exceeded your current quota, please check your plan and billing details."}}),
    ("gemini", 503, {"error": {"code": "service_unavailable", "message": "x"}}),
    ("mistral", 503, {"message": "x"}),
    ("openrouter", 502, {"error": {"code": 502, "message": "x"}}),
    ("openrouter", 402, {"error": {"code": 402, "message": "x", "metadata": {"limit_source": "openrouter_in_flight_budget"}}}),
    ("groq", 498, {"error": {"message": "x", "type": "x"}})])
def test_a_busy_or_broken_server_is_asked_again(cloud, ledger, who, status, body):
    if status == 498:
        cloud.faults = [(429, body, {"retry-after": "0"})]
    else:
        cloud.faults = [(status, body, {"retry-after": "0.05"})] * 2
    assert model(cloud, who, ledger).chat(ask()) == "ready"
    assert ledger.today()["calls"] == 1


def test_it_gives_up_after_three_and_says_so(cloud, ledger):
    cloud.faults = [(503, "service_unavailable", {"retry-after": "0"})] * 9
    with pytest.raises(cloud_client.CloudError, match="fault") as e:
        model(cloud, "mistral", ledger).chat(ask())
    assert e.value.kind == "down" and len(cloud.requests) == 3


def test_a_server_that_says_do_not_is_not_asked_again(cloud, ledger):
    cloud.faults = [(503, "server_is_overloaded", {"x-should-retry": "false"})] * 3
    with pytest.raises(cloud_client.CloudError):
        model(cloud, "openai", ledger).chat(ask())
    assert len(cloud.requests) == 1


def test_a_long_wait_is_said_not_waited_for(cloud, ledger):
    cloud.faults = [(429, "rate_limit_exceeded", {"retry-after": "47"})]
    began = time.monotonic()
    with pytest.raises(cloud_client.CloudError, match="47 seconds"):
        model(cloud, "groq", ledger).chat(ask())
    assert time.monotonic() - began < 2


def test_offline_is_a_sentence(ledger):
    with FakeCloud() as c:
        m = model(c, "openai", ledger)
    with pytest.raises(cloud_client.CloudError, match="OpenAI cannot be reached") as e:
        m.chat(ask(), timeout=(1, 3))
    assert e.value.kind == "offline"


def test_a_redirect_is_not_followed_with_the_key(cloud, ledger):
    def elsewhere(h):
        h._send(307, {}, {"Location": cloud.base("openai") + "/elsewhere"})
    cloud.faults = [elsewhere]
    with pytest.raises(cloud_client.CloudError):
        model(cloud, "anthropic", ledger).chat(ask())
    assert len(cloud.requests) == 1


def test_what_the_documentation_allows_and_the_server_refuses_is_left_out(cloud, ledger):
    cloud.answer = lambda messages, schema: '{"kind": "look", "n": 3, "words": []}'
    cloud.faults = [(400, {"error": {"message": "Invalid schema for response_format 'answer'", "type": "invalid_request_error", "param": "response_format", "code": "invalid_json_schema"}}, {}),
                    (400, {"error": {"message": "Unsupported value: reasoning_effort", "type": "invalid_request_error", "param": "reasoning_effort", "code": "unsupported_value"}}, {})]
    m = model(cloud, "openai", ledger)
    assert m.json(ask(), STEP)["n"] == 3
    last = cloud.requests[-1][2]
    assert "response_format" not in last and "reasoning_effort" not in last and last["max_completion_tokens"] > 1500
    m.json(ask(), STEP)
    assert len(cloud.requests) == 4, "it is remembered"
    assert "exactly this form" in json.dumps(cloud.requests[-1][2]["messages"])


@pytest.mark.parametrize("who", ["openai", "anthropic", "gemini"])
def test_a_refusal_and_an_answer_cut_short(cloud, ledger, who):
    cloud.end = "refused"
    with pytest.raises(cloud_client.CloudError) as e:
        model(cloud, who, ledger).chat(ask())
    assert e.value.kind == "refused"
    cloud.end = "cut"
    answers = ['{"kind": "do", "n"', '{"kind": "do", "n": 1, "words": []}']
    cloud.answer = lambda messages, schema: answers.pop(0)
    before = len(cloud.requests)
    assert model(cloud, who, ledger).json(ask(), STEP, max_tokens=100)["n"] == 1
    a, b = (json.dumps(r[2]) for r in cloud.requests[before:])
    assert '100' in a and '300' in b, "there is more room the second time"


def test_no_form_at_all_is_a_valueerror_without_the_words(cloud, ledger):
    cloud.answer = lambda messages, schema: "I would rather talk about the weather"
    with pytest.raises(ValueError) as e:
        model(cloud, "gemini", ledger).json(ask(), STEP)
    assert "weather" not in str(e.value) and len(cloud.requests) == 2


@pytest.mark.parametrize("who", ["openai", "anthropic", "gemini", "openrouter"])
def test_a_stream_that_breaks_off_is_said_and_paid(cloud, ledger, who):
    cloud.answer = lambda messages, schema: "a sentence that is not finished"
    cloud.break_after = 3
    got = []
    with pytest.raises(cloud_client.CloudError):
        for p in model(cloud, who, ledger).stream(ask()):
            got.append(p)
    assert "".join(got) == "a sentence that"
    assert ledger.today()["calls"] == 1 and ledger.today()["eur"] > 0


# ---------------------------------------------------------------- ending a call

def test_cancel_reaches_a_silent_server_and_a_wait(cloud, ledger):
    go = threading.Event()
    cloud.answer = lambda messages, schema: go.wait(5) and "late" or "late"
    m = model(cloud, "openai", ledger)
    threading.Timer(0.2, m.cancel).start()
    began = time.monotonic()
    with pytest.raises(Stopped):
        m.chat(ask())
    go.set()
    cloud.faults = [(429, "slow_down", {"retry-after": "10"})]
    m = model(cloud, "openai", ledger)
    threading.Timer(0.2, m.cancel).start()
    with pytest.raises(Stopped):
        m.chat(ask())
    assert time.monotonic() - began < 2


def test_after_hanging_up_it_can_be_asked_again(cloud, ledger):
    cloud.faults = [(429, "slow_down", {"retry-after": "10"})]
    m = model(cloud, "openai", ledger)
    threading.Timer(0.2, m.hang_up).start()
    with pytest.raises(RuntimeError):
        m.chat(ask())
    assert m.chat(ask()) == "ready"


# ---------------------------------------------------------------- what goes out

def test_secrets_go_out_covered_and_come_back(cloud, ledger):
    sent = []

    def answer(messages, schema):
        sent.append(json.dumps(messages))
        return '{"kind": "do", "n": 1, "words": ["[account-1]", "[card-1]"]}' if schema else "Your number is [account-1], the card [card-1]."
    cloud.answer = answer
    m = model(cloud, "anthropic", ledger)
    page = ("Web page in front: \"Profile\"  https://shop.example/me?session=abcdef123456&x=1\nIBAN DE89 3704 0044 0532 0130 00, card 4111 1111 1111 1111\n"
            "Passwort: hunter2!\nYour verification code is 482913")
    assert m.json(ask(page), STEP)["words"] == ["DE89 3704 0044 0532 0130 00", "4111 1111 1111 1111"]
    assert "".join(m.stream(ask(page))) == "Your number is DE89 3704 0044 0532 0130 00, the card 4111 1111 1111 1111."
    for secret in ("DE89", "4111", "hunter2", "482913", "abcdef123456"):
        assert secret not in "".join(sent)
        assert secret not in json.dumps([r[2] for r in cloud.requests])


def test_our_own_rules_have_nothing_to_cover():
    for text in (pc_agent.RULES, pc_agent.LOOK, pc_agent.CHECK, recall_agent.PLAN, recall_agent.JUDGE, recall_agent.CHECK):
        assert cloud_guard.Cover().hide(text) == text


def view(**kw):
    return pc_agent.View(kind=kw.pop("kind", "page"), **kw)


@pytest.mark.parametrize("v", [
    view(title="Übersicht", url="https://www.sparkasse-bonn.de/de/home/onlinebanking.html"),
    view(title="PayPal", url="https://www.paypal.com/myaccount/summary"),
    view(kind="window", title="Datenbank.kdbx - KeePassXC", program="KeePassXC"),
    view(kind="window", title="WhatsApp", program="WhatsApp"),
    view(kind="window", title="Kontoübersicht – Banking4", program="Banking4", dialog=True)])
def test_a_private_place_is_never_sent_whoever_asks(cloud, ledger, v):
    m = model(cloud, "mistral", ledger)
    with pytest.raises(cloud_client.CloudError, match="never sent") as e:
        m.json(ask("Task of the person: x\n\nScreen now:\n<<<\n" + pc_agent.screen_text(v, "x") + "\n>>>"), STEP)
    assert e.value.kind == "private" and not cloud.requests


def test_the_windows_beside_it_are_left_out(cloud, ledger):
    v = view(title="Wetter", url="https://www.dwd.de/", others=["Sparkasse Online-Banking – Kontostand", "Einkauf.txt – Editor"])
    m = model(cloud, "mistral", ledger)
    m.chat(ask("Screen now:\n<<<\n" + pc_agent.screen_text(v, "x") + "\n>>>"))
    m.chat(ask('In front of them: "Kontoübersicht – StarMoney" (StarMoney).\nThey say: open the calculator'))
    sent = json.dumps([r[2] for r in cloud.requests], ensure_ascii=False)
    assert "Einkauf.txt" in sent and "Sparkasse" not in sent and "StarMoney" not in sent and "a private window" in sent


def test_the_look_question_and_recalls_places_are_looked_at_as_well(cloud, ledger):
    m = model(cloud, "openai", ledger)
    with pytest.raises(cloud_client.CloudError):
        m.chat(ask("today\nWindow: Umsätze  https://www.paypal.com/activities\nText:\n<<<\n…\n>>>"))
    with pytest.raises(cloud_client.CloudError):
        m.chat(ask("The places:\n\n[1] Umsätze | meine.ing.de | read today\n…"))
    assert not cloud.requests


def test_far_too_much_text_is_not_sent(cloud, ledger):
    with pytest.raises(cloud_client.CloudError, match="too much text"):
        model(cloud, "openai", ledger).chat(ask("x " * 100_000))
    assert not cloud.requests


# ---------------------------------------------------------------- the money

def test_a_call_is_written_down_at_todays_price(cloud, ledger):
    cloud.usage = {"in": 1000, "cached": 4000, "written": 2000, "out": 100}
    m = model(cloud, "anthropic", ledger)
    m.chat(ask())
    usd = (1000 * 0.10 + 4000 * 0.01 + 2000 * 0.125 + 100 * 0.50) / 1e6
    assert m.spent["eur"] == pytest.approx(usd / 1.0690)
    d = ledger.today()
    assert d["eur"] == pytest.approx(usd / 1.0690, rel=1e-3) and (d["in"], d["out"], d["calls"], d["tasks"]) == (7000, 100, 1, 1)
    assert m.spent["cached"] == 4000
    m.chat(ask())
    assert ledger.today()["tasks"] == 1 and ledger.today()["calls"] == 2


def test_openrouter_says_itself_what_it_cost(cloud, ledger):
    model(cloud, "openrouter", ledger).chat(ask())
    assert ledger.today()["eur"] == pytest.approx(0.000123 / 1.0690, rel=1e-3)


def test_the_days_limit_ends_the_next_task_not_this_one(cloud, ledger):
    m = model(cloud, "openai", ledger, limit=0.10)
    m.chat(ask())
    ledger.add("openai", 0.11, 1, 1)
    m.chat(ask())                                       # it is at work already
    fresh = model(cloud, "openai", ledger, limit=0.10)
    assert "limit" in fresh.over_limit()
    with pytest.raises(cloud_client.CloudError, match="limit") as e:
        fresh.chat(ask())
    with pytest.raises(cloud_client.CloudError):
        list(fresh.stream(ask()))
    assert e.value.kind == "limit"
    ledger.add("openai", 0.05, 1, 1)
    with pytest.raises(cloud_client.CloudError):        # but not without end
        m.chat(ask())
    fresh.allow_more()
    assert fresh.over_limit() == "" and fresh.chat(ask()) == "ready"


# ---------------------------------------------------------------- from the settings

def settings(**kw):
    return {"assist_where": "cloud", "cloud_provider": "anthropic", "cloud_keys": {"anthropic": cloud_guard.protect(KEY)},
            "cloud_agreed": {"provider": "anthropic", "pictures": False, "url": ""}, **kw}


def test_only_the_choice_leads_to_the_cloud():
    assert not local_model.LocalModel("http://127.0.0.1:1/v1").cloud
    m = local_model.for_config(settings())
    assert m.cloud and m.url == "https://api.anthropic.com/v1" and m.model == "claude-haiku-5-5" and m.key == KEY and m.sees is False
    with pytest.raises(NoModel):                        # the same settings without the choice: no local model, and still not the cloud
        local_model.for_config({**settings(), "assist_where": "here"})
    with pytest.raises(NoModel):
        local_model.for_config({**settings(), "assist_where": ""})


@pytest.mark.parametrize("change,says", [
    ({"cloud_keys": {}}, "key for Anthropic is missing"),
    ({"cloud_keys": {"anthropic": "dpapi:AAAA"}}, "another Windows account"),
    ({"cloud_provider": ""}, "No cloud provider"),
    ({"cloud_agreed": {}}, "not yet agreed"),
    ({"cloud_agreed": {"provider": "openai"}}, "not yet agreed"),
    ({"cloud_pictures": True}, "not yet agreed"),
    ({"cloud_provider": "own", "cloud_url": "example.com"}, "https://")])
def test_what_is_missing_is_said_and_nothing_else_is_tried(change, says, monkeypatch):
    monkeypatch.setattr(local_model, "_own_polish", lambda cfg: pytest.fail("a local model was tried instead"))
    with pytest.raises(NoModel, match=says):
        local_model.for_config(settings(assist_url="http://127.0.0.1:9/v1", **change) if "cloud_provider" not in change else settings(**change))


def test_another_address_without_https_is_refused_outside_the_own_network():
    own = dict(cloud_provider="own", cloud_model={"own": {"quick": "m"}}, cloud_keys={})
    with pytest.raises(NoModel, match="read along"):
        local_model.for_config(settings(cloud_url="http://example.com/v1", cloud_agreed={"provider": "own", "url": "http://example.com/v1"}, **own))
    m = local_model.for_config(settings(cloud_url="https://example.com/v1/", cloud_agreed={"provider": "own", "url": "https://example.com/v1"}, **own))
    assert m.url == "https://example.com/v1" and m.model == "m"
