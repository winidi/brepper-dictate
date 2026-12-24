"""What the computer knows by itself is not asked of a model (pc_figures.py)."""
from datetime import date, datetime
from types import SimpleNamespace as NS

import pc_agent
import pc_figures
import pytest

NOW = datetime(2026, 12, 24, 0, 3)


@pytest.mark.parametrize("said, answer", [
    ("Wie spät ist es?", "Es ist 00:03 Uhr."), ("Sag mal, wie viel Uhr haben wir gerade?", "Es ist 00:03 Uhr."), ("What time is it?", "It is 00:03."), ("Wie spät ist es in Tokio?", ""), ("Wie spät ist es bei Anna geworden?", ""),
    ("Welcher Tag ist heute?", "Heute ist Donnerstag, der 24. Dezember 2026."), ("What day is it today?", "Today is Thursday, December 24, 2026."), ("Welche Kalenderwoche haben wir?", "Wir haben die Kalenderwoche 52."),
    ("Wie viele Tage sind es noch bis Silvester?", "Noch 7 Tage, bis Donnerstag, 31. Dezember 2026."), ("Wie viele Tage sind es bis zum 15. Januar?", "Noch 22 Tage, bis Freitag, 15. Januar 2027."),
    ("Wie viele Wochen sind es noch bis zum 15.1.?", "Noch 3 Wochen und 1 Tag, bis Freitag, 15. Januar 2027."), ("How many days until January 15?", "22 days, until Friday, January 15, 2027."),
    ("Wie viele Tage sind es noch bis Freitag?", "Noch 1 Tag, bis Freitag, 25. Dezember 2026."), ("Wie viele Tage sind es noch bis zur Lieferung?", ""), ("Wie viele Tage bis zum 31. Februar?", ""), ("Welcher Tag ist auf dem Foto?", ""),
    ("Stell den Wecker auf acht", "")])
def test_the_clock_and_the_calendar_are_the_computers(said, answer):
    assert pc_figures.clock_of(said, NOW) == answer


def week(names, days, title="28. Dezember – 3. Januar 2027"):
    """A calendar's week: the entries name their day, the days stand over the columns."""
    lines = [title, *(x for w, d in zip("Mo Di Mi Do Fr Sa So".split(), days) for x in (w, str(d))), "8:00", "9:00"]
    return NS(items=[NS(role="button", name=n) for n in ["+ Eintragen", "Heute", *names]], lines=lines, private=False, kept_out=False)


ON = ["Teambesprechung, Montag, 28. Dezember 2026, 09:00 bis 10:00 Uhr", "Zahnarzt, Dienstag, 29. Dezember 2026, 10:30 bis 11:15 Uhr", "Aufmaß Brandt, Dienstag, 29. Dezember 2026, 14:00 bis 15:00 Uhr",
      "Baustelle, Mittwoch, 30. Dezember 2026, 08:30 bis 12:00 Uhr", "Steuerberater, Freitag, 1. Januar 2027, 13:00 bis 14:00 Uhr"]


def test_the_free_day_of_a_week_is_named_by_the_program():
    """Seen: the model wrote the appointment on Sunday, then on Monday, and called it the only free day."""
    told = pc_figures.the_days("such mir den tag wo ich noch gar nichts habe", week(ON, [28, 29, 30, 31, 1, 2, 3]), today=date(2026, 12, 24))
    assert "Thursday 31 December (2026-12-31): NOTHING" in told and "Monday 28 December (2026-12-28): Teambesprechung" in told and "Zahnarzt" in told.split("Wednesday")[0]
    assert told.count("NOTHING") == 3 and "Friday 1 January (2027-01-01): Steuerberater" in told


@pytest.mark.parametrize("names", [["9 bis 10 Uhr, Team, Mika Vogel, Kein Ort, 28. Dezember 2026"], ["9am to 10am, Team, No location, December 28, 2026"], ["Team, 28. Dezember, 09:00"]])
def test_other_calendars_name_the_day_in_their_own_way(names):
    told = pc_figures.the_days("Wann hab ich frei?", week(names, [28, 29, 30, 31, 1, 2, 3]), today=date(2026, 12, 24))
    assert "Monday 28 December (2026-12-28): 9" in told or "Monday 28 December (2026-12-28): Team" in told


def test_no_free_day_where_it_is_not_known():
    assert pc_figures.the_days("Öffne den Zahnarzt", week(ON, [28, 29, 30, 31, 1, 2, 3])) == ""            # nobody asks for free time
    assert pc_figures.the_days("Wann bin ich frei?", week(ON, [])) == ""                                   # no days over the columns
    assert pc_figures.the_days("Wann bin ich frei?", week([], [28, 29, 30, 31, 1, 2, 3])) == ""             # nothing says which month it is
    assert pc_figures.the_days("Wann bin ich frei?", week(ON, [21, 22, 23, 24, 25, 26, 27])) == ""          # the entries are of another week than the days shown


def test_a_line_the_model_overlooked_is_seen_by_its_place():
    """Seen once in six: "open the third mail" opened the fourth one, for the list the model gave had one missing."""
    links = {2, 4, 6, 8, 10, 12, 14, 16}                            # who wrote it, below it the title with the link; eight mails
    opens = lambda k: k in links
    whole = [1, 3, 5, 7, 9, 11, 13, 15]
    for gone in whole[:-1]:
        assert pc_figures.evened([k for k in whole if k != gone], opens, 16) == whole, gone
    assert pc_figures.evened([1, 3, 7, 9, 11], opens, 16, but=lambda k: k == 5) == [1, 3, 7, 9, 11]          # an advertisement in the list
    assert pc_figures.evened([1, 3, 7, 9, 11], lambda k: k in links - {6}, 16) == [1, 3, 7, 9, 11]          # nothing to open there: a heading
    assert pc_figures.evened([1, 5, 6, 13], opens, 16) == [1, 5, 6, 13]                                      # no even list
    assert pc_figures.evened([4, 5, 6, 7], lambda k: k >= 2, 9) == [4, 5, 6, 7]                              # buttons above a list of single lines are none of it


@pytest.mark.parametrize("goal, right", [("Öffne die dritte Mail", "Titel 3"), ("Öffne die dritte ungelesene Mail", "Titel 4")])
def test_a_gap_is_filled_only_where_all_of_a_kind_are_meant(goal, right):
    lines = [x for n in range(1, 9) for x in (f"Absender {n}", f"Titel {n} der Mail")]

    class Agent:
        _asks, _picked = goal, None

        def _ask_model(self, messages, schema, **_k):
            return {"things": [{"line": 2 * n - 1, "belongs": ""} for n in (1, 2, 4, 5, 6, 7, 8)]}
    view = pc_agent.View(kind="page", app="brave", url="http://localhost/", items=[pc_agent.Item(n, "link", f"Titel {n} der Mail") for n in range(1, 9)], lines=lines)
    agent = Agent()
    assert f'"{right} der Mail"' in pc_figures.the_nth(agent, goal, view, "\n".join(lines)) and agent._picked[1] == right + " der Mail"


@pytest.mark.parametrize("said", ["What's today's date?", "What is today’s date", "What's the date?", "Welches Datum haben wir heute?"])
def test_todays_date_however_it_is_asked(said):
    assert "24" in pc_figures.clock_of(said, datetime(2026, 12, 24, 9, 30)) and "2026" in pc_figures.clock_of(said, datetime(2026, 12, 24, 9, 30))
