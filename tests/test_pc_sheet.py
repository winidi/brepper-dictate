"""Spreadsheets: their cells as a table, for reading, for adding up and for going to a cell. The windows are made up; that LibreOffice
hands its cells out this way was measured with the real one."""
import sys
from types import SimpleNamespace as NS

import pytest

import pc_agent
import pc_sheet
import reckon
import reckon_rows
from test_pc_agent import CFG, Desk, Model, run, step, yes

SALES = "Kunde\tOrt\tUmsatz\r\nBrandt\tKöln\t1539,44\r\nLinde\tBonn\t541,67\r\n\t\t\r\nKaya\tKöln\t100\r\n"


def test_the_copied_cells_become_a_table_with_letters_and_numbers():
    assert pc_sheet.as_table(SALES).splitlines() == [
        "|  | A | B | C |", "| 1 | Kunde | Ort | Umsatz |", "| 2 | Brandt | Köln | 1539,44 |", "| 3 | Linde | Bonn | 541,67 |", "| 5 | Kaya | Köln | 100 |"]


def test_the_program_adds_up_that_table_by_itself():
    table, = reckon_rows.tables(pc_sheet.as_table(SALES), "Umsatz.xlsx")
    assert table.head[1:] == ["Kunde", "Ort", "Umsatz"]
    done = reckon_rows.answer([table], {"do": "add", "column": "Umsatz", "where": [{"column": "Ort", "how": "is", "value": "Köln"}]}, "de")
    assert str(done.n.n) == "1639.44" and len(done.rows) == 2


@pytest.mark.parametrize("text", ["", "\r\n", "ein Wort", "ein Wort\r\n", "\t\t\r\n\t\t\r\n"])
def test_one_cell_or_the_words_of_a_field_are_no_table(text):
    assert pc_sheet.as_table(text) == ""


def test_a_line_break_or_a_bar_in_a_cell_does_not_break_the_row():
    assert pc_sheet.as_table('"A\nB"\tx | y\r\n1\t2\r\n').splitlines()[1] == "| 1 | A B | x / y |"


def test_marked_cells_keep_their_own_letters_and_numbers():
    lines = pc_sheet.as_table("Bremen\t1973,55\r\nKöln\t541,67\r\n", "B3:C4").splitlines()
    assert lines[:3] == ["|  | B | C |", "| 3 | Bremen | 1973,55 |", "| 4 | Köln | 541,67 |"] and "Only the marked cells B3:C4" in lines[3]


def test_a_very_long_sheet_is_cut():
    assert len(pc_sheet.as_table("1\t2\r\n" * 9000).splitlines()) == pc_sheet.MOST_ROWS + 1


@pytest.mark.parametrize("n, name", [(0, "A"), (25, "Z"), (26, "AA"), (27, "AB"), (701, "ZZ"), (702, "AAA")])
def test_columns_are_named_as_in_the_program(n, name):
    assert pc_sheet.letters(n) == name and pc_sheet.number_of(name) == n


@pytest.mark.parametrize("exe, title, sheet", [
    ("excel", "Mappe1 - Excel", True), ("soffice", "Umsatz.xlsx – LibreOffice Calc", True), ("soffice.bin", "Unbenannt 1 – LibreOffice Calc", True),
    ("soffice", "Angebot.docx – LibreOffice Writer", False), ("notepad", "Umsatz.csv – Editor", False), ("chrome", "Umsatz.xlsx", False), ("", "", False)])
def test_what_counts_as_a_spreadsheet(exe, title, sheet):
    assert pc_sheet.is_sheet(NS(exe=exe, title=title)) is sheet


def test_no_cell_is_chosen_while_somebody_writes_in_a_field():
    name = NS(role="field", value="A1", state=[])
    assert pc_sheet.chosen([name]) == "A1"
    assert pc_sheet.chosen([name, NS(role="field", value="Müller", state=["has the cursor"])]) == ""
    assert pc_sheet.chosen([NS(role="field", value="Raum 7", state=[])]) == ""


class Sheet(Desk):
    """A spreadsheet that paints its cells: only the field with the chosen cell is a control."""

    def __init__(self, cells=SALES, chosen="A1"):
        super().__init__([("field", "Namenfeld", chosen)], title="Umsatz.xlsx – LibreOffice Calc", app="soffice", text="Datei Bearbeiten")
        self.cells, self.copies = cells, []

    def copied(self, w, everything=True):
        self.copies.append(everything)
        return self.cells


def looks(desk, model=None):
    c = pc_agent.PcClient(CFG, None, 77, model=model or Model(), desk=desk)
    return c, c._read_window(desk.w)


def test_the_cells_are_seen_and_read_again_only_after_somebody_did_something():
    desk = Sheet()
    c, view = looks(desk)
    assert "| 2 | Brandt | Köln | 1539,44 |" in view.lines and pc_agent.cell_of(view) == "A1"
    c._read_window(desk.w)
    assert c._text_in(desk.w).startswith("|  | A | B | C |") and desk.copies == [True]
    with desk.watch.own():
        pass                                # a key of ours went out
    c._read_window(desk.w)
    desk.watch.acted = pc_agent.time.monotonic() + 1
    c._read_window(desk.w)
    assert desk.copies == [True] * 3


def test_marked_cells_stay_marked():
    desk = Sheet("Köln\t541,67\r\n", chosen="B3:C3")
    assert "| 3 | Köln | 541,67 |" in looks(desk)[1].lines and desk.copies == [False]


def test_a_clipboard_that_is_held_costs_only_the_cells():
    desk = Sheet()
    desk.copied = lambda w, everything=True: (_ for _ in ()).throw(OSError("held"))
    c, view = looks(desk)
    assert view.lines == ["Datei Bearbeiten"] and c._text_in(desk.w) == "Datei Bearbeiten"


def test_no_other_window_is_copied_from():
    desk = Sheet()
    desk.w.title = "Angebot.docx – LibreOffice Writer"
    looks(desk)
    assert desk.copies == []


def test_a_question_about_the_sheet_is_answered_from_it_and_added_up_by_the_program():
    class Plans(Model):
        kind = "do"                         # (what the small model says to "What is the sum …?")

        def json(self, messages, schema, **kw):
            if "calculation" in schema.get("properties", {}):
                return {"do": "add", "calculation": "", "column": "Umsatz", "where": [], "unit": "", "missing": ""}
            return super().json(messages, schema, **kw)
    m, desk = Plans(), Sheet()
    m.said = "Zusammen sind es 2.181,11."
    text, _ = run(pc_agent.PcClient(CFG, None, 77, model=m, desk=desk), "Was ist die Summe aller Umsätze?")
    assert text == "Zusammen sind es 2.181,11." and not any(k[0] in ("keys", "set", "click") for k in desk.did)


def test_a_cell_is_gone_to_by_typing_its_name():
    """LibreOffice shows a value that was only put into the field, and forgets it when the cursor comes in."""
    desk = Sheet()
    run(pc_agent.PcClient(CFG, None, 77, model=Model([step("type", 1, "C6", enter=True), step("done")], [yes("C6")]), desk=desk), "Geh zu C6")
    assert ("keys", "C6", "") in desk.did and ("press", "enter", "") in desk.did and not any(d[0] == "set" for d in desk.did)


@pytest.mark.skipif(sys.platform != "win32", reason="the clipboard of Windows")
@pytest.mark.parametrize("everything, keys", [(True, ["ctrl+a ctrl+a ctrl+c", "esc right left"]), (False, ["ctrl+c", "esc"])])
def test_the_clipboard_gets_back_what_it_held(monkeypatch, everything, keys):
    import winclip
    board = {"has": [(13, "Meins\0".encode("utf-16-le"))]}
    monkeypatch.setattr(winclip, "_snapshot", lambda: list(board["has"]))
    monkeypatch.setattr(winclip, "_replace", lambda items: board.update(has=list(items)))
    monkeypatch.setattr(pc_sheet, "_text_there", lambda: next((d.decode("utf-16-le").strip("\0") for f, d in board["has"] if f == 13), ""))
    pressed = []

    def press(what):
        pressed.append(what)
        if "ctrl+c" in what:
            board["has"] = [(13, SALES.encode("utf-16-le"))]
        return True
    assert pc_sheet.copied(press, everything) == SALES and pressed == keys
    assert board["has"][0] == (13, "Meins\0".encode("utf-16-le")) and len(board["has"]) == 2      # (the second one keeps it out of the history)


@pytest.mark.parametrize("found, marked", [("Angebot  Terrasse\r\n", True), ("Angebot", False), ("", False)])
def test_words_in_a_letter_are_marked_by_the_programs_own_search(monkeypatch, found, marked):
    import win_controls
    monkeypatch.setattr(pc_agent, "WINDOWS", True)
    monkeypatch.setattr(win_controls, "finds_to_mark", lambda w: True)
    monkeypatch.setattr(pc_sheet, "copied", lambda press, everything=True: press("ctrl+c") and found)
    monkeypatch.setattr(pc_agent.time, "sleep", lambda s: None)
    desk = Desk([])
    if marked:
        assert desk.mark(None, "Angebot Terrasse", desk.w) == "marked"
    else:
        with pytest.raises(win_controls.ControlError):
            desk.mark(None, "Angebot Terrasse", desk.w)
    assert [d[1] for d in desk.did] == ["ctrl+f", "Angebot Terrasse", "enter", "esc", "ctrl+c"]


@pytest.mark.skipif(sys.platform != "win32", reason="the clipboard of Windows")
def test_who_writes_in_a_cell_loses_nothing(monkeypatch):
    """Then Ctrl+A takes only the words in the cell, and Esc would throw them away."""
    import winclip
    board = {"has": []}
    monkeypatch.setattr(winclip, "_snapshot", lambda: [])
    monkeypatch.setattr(winclip, "_replace", lambda items: board.update(has=list(items)))
    monkeypatch.setattr(pc_sheet, "_text_there", lambda: "halb geschrieb")
    pressed = []
    assert pc_sheet.as_table(pc_sheet.copied(lambda keys: pressed.append(keys) or True)) == ""
    assert pressed == ["ctrl+a ctrl+a ctrl+c", "right left"]


@pytest.mark.parametrize("question, many", [("Wie viele Kunden kommen aus Köln und was haben sie zusammen bezahlt?", 2), ("Was haben die aus Köln zusammen bezahlt?", 0)])
def test_two_questions_in_one_get_both_numbers(question, many):
    plan = {"do": "add", "calculation": "", "column": "Umsatz", "where": [{"column": "Ort", "how": "is", "value": "Köln"}], "unit": "€", "missing": ""}
    t = reckon.tally(lambda *a: plan, question, [("Umsatz.xlsx", pc_sheet.as_table(SALES))], "de")
    assert t.many == many and ("there are 2 of them" in t.told()) is bool(many)
    assert t.whole("Zusammen haben sie 1.639,44 € bezahlt.") == "Zusammen haben sie 1.639,44 € bezahlt." + (" Es sind 2." if many else "")
    assert t.whole("Es sind zwei, sie zahlten 1.639,44 €.").count("2") == 0 or not many
    assert t.holds("2 Kunden zahlten 1.639,44 €.") and t.holds("Sie zahlten 1.639,44 €.") and t.holds("16 Kunden zahlten 1.639,44 €.") is not bool(many)


def test_a_button_that_is_on_is_seen_in_libreoffice(monkeypatch):
    import ctypes

    import win_controls as wc
    states = {1: 0x100008, 2: 0x100000}
    monkeypatch.setattr(wc, "_pattern", lambda el, which: NS(ptr=el))
    monkeypatch.setattr(wc, "_method", lambda el, at, kind: lambda p, out: (setattr(ctypes.cast(out, ctypes.POINTER(ctypes.c_int)).contents, "value", states[p]), 0)[1])
    bold, plain = (wc.Control(role="button", name=n, rect=(0, 0, 9, 9), hwnd=5, _ref=NS(ptr=i)) for i, n in ((1, "Fett"), (2, "Kursiv")))
    wc._pressed_in([bold, plain])
    assert bold.state == ["checked"] and plain.state == []


def test_the_model_is_told_where_the_table_ends():
    desk = Sheet("\r\n".join(f"Kunde {n}\tOrt {n}\t{n},50" for n in range(1, 400)))
    c, view = looks(desk)
    text = pc_agent.screen_text(view, "Schreib die Summe unter die letzte Zeile")
    assert "filled from A1 to C399, and row 400 is the first empty one" in text and "Kunde 200 " not in text
    assert pc_sheet.reach(["|  | B | C |", "| 3 | x | y |", "(Only the marked cells B3:C3. …)"]) == "" == pc_sheet.reach(["Datei"])


def test_what_goes_into_the_cell_is_not_typed_into_the_field_that_names_it():
    """In LibreOffice that is an error, and a word there gives the cell a name."""
    desk = Sheet(chosen="C6")
    m = Model([step("type", 1, "C6", enter=True), step("type", 1, "=SUMME(C2:C5)"), step("done")], [yes("C6")])
    run(pc_agent.PcClient(CFG, None, 77, model=m, desk=desk), "Schreib die Summe in C6")
    assert "C6 is the chosen cell already" in m.asked[1]
    assert [d[:2] for d in desk.did if d[0] in ("keys", "set", "press", "focus")] == [("keys", "=SUMME(C2:C5)"), ("press", "enter")]


def test_a_sum_does_not_land_below_another_column():
    """Filmed once in nine runs: "Write the total below the last row of the revenue column" ended in the column beside it, and was called done."""
    desk = Sheet(chosen="B6")
    m = Model([step("type", 1, "=SUMME(C2:C5)"), step("type", 1, "C6", enter=True), step("done")], [yes("C6")])
    run(pc_agent.PcClient(CFG, None, 77, model=m, desk=desk), "Schreib die Summe unter die letzte Zeile in die Spalte Umsatz")
    assert "B6 is in the column “Ort”. The task names the column “Umsatz”: its first empty cell is C6." in m.asked[1]
    assert ("keys", "=SUMME(C2:C5)", "") not in desk.did and ("keys", "C6", "") in desk.did


@pytest.mark.parametrize("said, cell, told", [
    ("Write the total below the last row of the revenue column and save", "B6", "C6"),
    ("Schreib die Summe unter die Umsatzspalte", "A6", "C6"),
    ("Write the total below the last row of the revenue column", "C6", ""),
    ("Write the total below the last row", "B6", ""),                                       # (names no column)
    ("Write the revenue of all customers from Cologne below the city", "B6", ""),           # (names two)
    ("Write 12 into the revenue column", "B4", ""),                                         # (within the table: the model knows better)
])
def test_which_column_a_task_names(said, cell, told):
    lines = pc_sheet.as_table("Customer\tCity\tRevenue\r\nBrandt\tCologne\t1539.44\r\nLinde\tBonn\t541.67\r\n\t\t\r\nKaya\tCologne\t100\r\n").splitlines()
    if "Umsatz" in said:
        lines = [ln.replace("Revenue", "Umsatz") for ln in lines]
    note = pc_sheet.beside_the_column(said, lines, cell)
    assert (f"its first empty cell is {told}." in note) if told else note == ""
