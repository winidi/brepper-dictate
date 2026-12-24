"""Settings: "Where does the thinking happen?" The cloud is used only when it was chosen, with a key and a yes."""
import ast
import dataclasses
import json
import time
import types
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

import assist_ui  # noqa: E402
import cloud_client  # noqa: E402
import cloud_guard  # noqa: E402
import cloud_models  # noqa: E402
import cloud_ui  # noqa: E402
import gui  # noqa: E402
import i18n  # noqa: E402
import local_model  # noqa: E402
import theme  # noqa: E402
from fake_cloud import KEY, FakeCloud  # noqa: E402
from test_gui import app, window  # noqa: E402,F401


@pytest.fixture(autouse=True)
def book(monkeypatch, tmp_path):
    monkeypatch.setattr(cloud_guard, "ledger", cloud_guard.Ledger(tmp_path / "spent.json"))
    monkeypatch.setattr(i18n, "language", lambda: "en")
    return cloud_guard.ledger


@pytest.fixture
def part(window, monkeypatch):  # noqa: F811
    """Opens the settings with this config: the part, as the person sees it."""
    dialogs = []

    def make(**cfg):
        dlg = gui.SettingsDialog({**window.cfg, "recall_enabled": True, **cfg}, window)      # the part shows while something needs a model
        dialogs.append(dlg)
        dlg.tabs.setCurrentIndex(dlg.TAB_ASSIST)
        return dlg.findChild(assist_ui.AssistPage).think
    monkeypatch.setattr(local_model, "for_config", lambda cfg, probe=True: (_ for _ in ()).throw(local_model.NoModel("none here")))
    yield make
    for d in dialogs:
        d.close()


def choose(t, provider="mistral", key=KEY, yes=True):
    t.where_btns["cloud"].setChecked(True)
    t.provider_box.setCurrentIndex(t.provider_box.findData(provider))
    if key:
        t.cloud_key_edit.setText(key)
    if yes:
        t.yes_box.click()


def rows(t):
    return {name for name, w in (("url", t.url_edit), ("provider", t.provider_box), ("address", t.cloud_url_edit), ("eu", t.eu_box),
                                 ("eyes", t.eyes_box), ("yes", t.yes_box), ("here", t._rows["here"][0])) if t.form.isRowVisible(w)}


def test_this_computer_comes_first_and_shows_nothing_of_the_cloud(part):
    t = part()
    assert t.where() == "here" and rows(t) == {"here"}
    v = t.values()
    assert v["assist_where"] == "here" and v["cloud_provider"] == "" and v["cloud_agreed"] == {} and v["cloud_keys"] == {} and v["cloud_pictures"] is False


def test_an_address_from_before_is_the_own_server(part):
    t = part(assist_url="http://10.0.0.5:8080/v1", assist_model="m", assist_key="k", assist_allow_remote=True)
    assert t.where() == "server" and rows(t) == {"url"}
    v = t.values()
    assert (v["assist_where"], v["assist_url"], v["assist_model"], v["assist_key"], v["assist_allow_remote"]) == ("server", "http://10.0.0.5:8080/v1", "m", "k", True)


def test_nothing_is_used_before_choice_key_and_yes(part, window):  # noqa: F811
    t = part()
    choose(t, key="", yes=False)
    assert "key is missing" in t.status.text()
    t.cloud_key_edit.setText(KEY)
    assert "your yes" in t.status.text()
    with pytest.raises(local_model.NoModel, match="not yet agreed"):
        cloud_client.for_config({**window.cfg, **t.values()})
    t.yes_box.click()
    assert "Ready" in t.status.text()
    v = t.values()
    m = cloud_client.for_config({**window.cfg, **v})
    assert m.url == "https://api.eu.mistral.ai/v1" and m.key == KEY and m.sees is False
    assert KEY not in json.dumps(v) or cloud_guard.sys.platform != "win32"


def test_what_was_saved_is_there_again_and_the_key_is_not_shown(part):
    t = part()
    choose(t, "openai")
    t.cloud_pictures_box.click()
    assert not t.yes_box.isChecked(), "pictures on top: the yes has to be a new one"
    t.yes_box.click()
    t.limit_box.setValue(2.5)
    t2 = part(**t.values())
    assert t2.where() == "cloud" and t2.provider().key == "openai" and t2.yes_box.isChecked() and t2.limit_box.value() == 2.5
    assert t2.cloud_key_edit.text() == "" and KEY[-4:] in t2.cloud_key_edit.placeholderText() and KEY not in t2.cloud_key_edit.placeholderText()
    assert t2.status.text() == "In use." and "eyes" in rows(t2)
    a, b = t.values(), t2.values()
    assert {**a, "cloud_keys": 0} == {**b, "cloud_keys": 0} and cloud_guard.reveal(b["cloud_keys"]["openai"]) == KEY


def test_another_provider_asks_again_and_keeps_the_keys_apart(part):
    t = part()
    choose(t, "mistral")
    t.provider_box.setCurrentIndex(t.provider_box.findData("anthropic"))
    assert not t.yes_box.isChecked() and t.cloud_key_edit.text() == "" and "key is missing" in t.status.text()
    assert "Anthropic" in t.terms.text() and "eu" not in rows(t)
    t.provider_box.setCurrentIndex(t.provider_box.findData("mistral"))
    assert set(t.values()["cloud_keys"]) == {"mistral"} and "eu" in rows(t) and t.eu_box.isChecked()
    t.forget_btn.click()
    assert t.values()["cloud_keys"] == {} and "key is missing" in t.status.text()


def test_an_own_address_needs_one_and_a_yes_of_its_own(part):
    t = part()
    choose(t, "own", key="", yes=False)
    assert "address" in rows(t) and "address is missing" in t.status.text()
    t.cloud_url_edit.setText("https://llm.example.org/v1/")
    t.quick_box.setEditText("big-model")
    t.yes_box.click()
    assert "Ready" in t.status.text() and "price" in t.cost_note.text()
    m = cloud_client.for_config(t.values())
    assert m.url == "https://llm.example.org/v1" and m.model == "big-model"
    t.cloud_url_edit.setText("https://other.example.org/v1")
    assert not t.yes_box.isChecked() and "other.example.org" in t.yes_box.text()


def test_the_usual_model_is_not_written_down(part):
    t = part()
    choose(t, "openai")
    assert t.values()["cloud_model"] == {}, "so that a better one can take its place"
    t.quick_box.setCurrentIndex(1)
    assert t.values()["cloud_model"] == {"openai": {"quick": "gpt-6.1-terra"}}


def test_going_back_to_this_computer_uses_the_cloud_no_more(part):
    t = part()
    choose(t)
    kept = t.values()
    t2 = part(**kept)
    t2.where_btns["here"].setChecked(True)
    v = t2.values()
    assert v["assist_where"] == "here" and v["cloud_provider"] == "mistral" and cloud_models.where(v) == "here" and cloud_models.chosen(v) is None


def test_what_leaves_is_said_in_full(part):
    t = part()
    choose(t, yes=False)
    text = t.terms.text()
    for word in ("Mistral", "text of the window", "Recall", "Never sent", "Used for training unless"):
        assert word in text
    assert "Pictures of your window do not." in text
    t.cloud_pictures_box.click()
    assert "Pictures of your window go there" in t.terms.text()


def test_the_test_button_says_how_fast_and_what_it_costs(part, monkeypatch, book):
    monkeypatch.undo()
    monkeypatch.setattr(cloud_guard, "ledger", book)
    monkeypatch.setattr(i18n, "language", lambda: "en")
    with FakeCloud() as cloud:
        cloud.answer = lambda messages, schema: json.dumps({"number": 5, "why": "pots"}) if schema else "Red"
        p = cloud_models.PROVIDERS["anthropic"]
        monkeypatch.setitem(cloud_models.PROVIDERS, "anthropic", dataclasses.replace(p, url=cloud.base("anthropic")))
        t = part()
        choose(t, "anthropic", yes=False)
        t.cloud_pictures_box.click()
        t.check_btn.click()
        end = time.time() + 8
        while "answers in" not in t.status.text() and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.02)
        assert "Claude Haiku 5.5 answers in" in t.status.text() and "100 tasks cost about" in t.status.text() and "sees pictures" in t.status.text()
        assert "your yes" in t.status.text() and t.values()["cloud_agreed"] == {}, "a test is not a yes"
        assert len(cloud.requests) == 2 and book.today()["calls"] == 2
        assert "Garden shop" in json.dumps(cloud.requests[0][2])


def test_the_sign_for_the_answer_window():
    p = cloud_models.PROVIDERS["mistral"]
    m = cloud_client.CloudModel(cloud_models.Choice(p, p.url_eu, p.model(p.quick), None, True), KEY)
    text, colour, tip = cloud_ui.sign(m)
    assert text == "Cloud: Mistral" and colour == theme.WARN and "Mistral Small 4" in tip
    assert cloud_ui.sign(None) == cloud_ui.sign(local_model.LocalModel("http://127.0.0.1:1/v1", "m")) == ("", "", "")
    assert cloud_ui.sign(local_model.LocalModel("https://llm.example.org/v1", "m", anywhere=True))[0] == "Outside: llm.example.org"
    assert cloud_ui.sign(types.SimpleNamespace(model="scripted")) == ("", "", "")


def test_the_sign_by_the_settings():
    yes = {"provider": "mistral", "pictures": False, "at": "x", "url": ""}
    cfg = {"assist_where": "cloud", "cloud_provider": "mistral", "cloud_agreed": yes}
    assert cloud_ui.sign_for(cfg)[0] == cloud_ui.sign_for(cfg, "recall")[0] == "Cloud: Mistral"
    assert cloud_ui.sign_for(cfg, "bot")[0] == "" == cloud_ui.sign_for({**cfg, "cloud_agreed": {}})[0] == cloud_ui.sign_for({"assist_where": "cloud"})[0]
    far = {"assist_url": "https://llm.example.org/v1"}
    assert cloud_ui.sign_for({**far, "assist_allow_remote": True})[0] == "Outside: llm.example.org" and cloud_ui.sign_for(far)[0] == ""
    assert cloud_ui.sign_for({"assist_url": "http://10.0.0.5/v1"})[0] == "" == cloud_ui.sign_for({})[0]


def test_the_answer_window_shows_the_sign(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui.threading, "Thread", lambda *a, **k: types.SimpleNamespace(start=lambda: None))
    win = window._new_answer_window("recall")
    window.cfg.update(assist_where="cloud", cloud_provider="mistral", cloud_agreed={"provider": "mistral", "pictures": False, "url": ""})
    window._ask(win, "Wo war das?", "")
    assert win.sign.text() == "Cloud: Mistral" and not win.sign.isHidden() and "Mistral Small 4" in win.sign.toolTip()
    window.cfg["assist_where"] = "here"
    window._ask(win, "Und das?", "")
    assert win.sign.isHidden()


def test_every_sentence_has_its_german():
    here = Path(cloud_ui.__file__).parent
    said = {n.args[0].value for f in ("cloud_models", "cloud_guard", "cloud_client", "cloud_ui", "local_model")
            for n in ast.walk(ast.parse((here / f"{f}.py").read_text(encoding="utf-8")))
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr" and n.args and isinstance(n.args[0], ast.Constant)}
    for p in cloud_models.PROVIDERS.values():
        said |= {x for x in (p.data, p.eu_note, *(m.note for m in p.models)) if x}
    assert sorted(t for t in said if t not in i18n.DE) == []
