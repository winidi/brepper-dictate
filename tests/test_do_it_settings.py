"""Two features became one "Do it": settings saved before that are taken over
once and nothing of them is lost (core.take_over_do_it)."""
import json

import pytest

import core
import pie


def taken(saved, dexter=False):
    core.take_over_do_it(saved, dexter=dexter)
    return saved


def test_a_new_installation_has_nothing_to_take_over():
    assert core.DEFAULT_CONFIG["do_merged"] and not core.DEFAULT_CONFIG["pc_enabled"] and not core.DEFAULT_CONFIG["do_agreed"]
    assert not core.take_over_do_it(dict(core.DEFAULT_CONFIG))


@pytest.mark.parametrize("saved, dexter, on", [
    ({"do_enabled": True}, False, True), ({"do_enabled": False}, False, False), ({"pc_enabled": True}, False, True),
    ({"do_enabled": False, "pc_enabled": True}, False, True), ({"do_dexter_python": "/opt/d/python"}, True, True),
    ({"do_dexter_python": "/opt/d/python"}, False, False), ({"do_dexter_python": "  "}, True, False), ({}, True, False)])
def test_whoever_had_one_of_the_two_on_has_it_on_and_is_not_asked_again(saved, dexter, on):
    got = taken(dict(saved), dexter)
    assert bool(got.get("pc_enabled")) is on and bool(got.get("do_agreed")) is on and "do_enabled" not in got


def test_the_model_is_taken_over_whole_and_never_over_one_that_is_set():
    old = {"do_planner_url": " http://a/v1 ", "do_planner_model": "m", "do_planner_key": "k"}
    got = taken(dict(old))
    assert (got["assist_url"], got["assist_model"], got["assist_key"]) == ("http://a/v1", "m", "k")
    assert not any(k.startswith("do_planner") for k in got)
    got = taken(dict(old, assist_url="http://b/v1"))
    assert got["assist_url"] == "http://b/v1" and "assist_key" not in got        # a key goes to its own server only
    assert got["do_planner_url"] == " http://a/v1 " and got["do_planner_key"] == "k"          # kept in the file


def test_its_place_on_the_circle_stays_and_there_is_one_only():
    got = taken({"pie_slots": ["builtin:clean", core.DO_PLACE, "", core.PC_PLACE],
                 "pie_tiles": [{"name": "Mehr", "slots": [core.DO_PLACE, "mail"]}, "broken"]})
    assert got["pie_slots"] == ["builtin:clean", pie.PC_ID, "", ""]
    assert got["pie_tiles"] == [{"name": "Mehr", "slots": [pie.PC_ID, "mail"]}, "broken"]
    assert taken({"pie_slots": ["", pie.PC_ID]})["pie_slots"] == ["", pie.PC_ID]


def test_it_happens_once_and_a_later_choice_stays():
    saved = taken({"do_enabled": True, "do_key": "shift", "do_ask_bot": True, "do_trace": True})
    assert (saved["do_key"], saved["do_ask_bot"], saved["do_trace"]) == ("shift", True, True)
    saved.update(pc_enabled=False, do_enabled=True)          # an older Brepper wrote its switch once more
    assert not core.take_over_do_it(saved) and saved["pc_enabled"] is False


def test_a_saved_file_is_read_with_everything_in_it(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"provider": "local", "do_enabled": True, "do_planner_url": "http://a/v1", "do_key": "f9",
                                "pie_slots": [core.DO_PLACE, "", "", ""], "something_else": 7}), encoding="utf-8")
    monkeypatch.setattr(core, "CONFIG_PATH", path)
    cfg = core.load_config()
    assert cfg["pc_enabled"] and cfg["assist_url"] == "http://a/v1" and cfg["do_key"] == "f9" and cfg["something_else"] == 7
    assert cfg["pie_slots"][0] == pie.PC_ID
