"""Counting and reckoning is the program's work (reckon.py), and no figure gets into an answer that stands nowhere."""
from decimal import Decimal
from types import SimpleNamespace as NS

import pc_agent
import pc_figures
import pytest
import reckon


@pytest.mark.parametrize("expr, lang, result", [
    ("6/9*100", "de", "66,67"), ("84,50+39,90", "de", "124,40"), ("84.50+39.90", "en", "124.40"), ("1.249*19%", "de", "237,31"), ("1249*0.19", "de", "237,31"),
    ("1,249.50+1", "en", "1,250.50"), ("15:30-14:10", "de", "1 Stunde und 20 Minuten"), ("6:00-22:00", "de", "8 Stunden"), ("14:10+90", "de", "15:40"), ("2027-01-08-2026-12-23", "de", "16 Tage"),
    ("2026-12-23+14", "en", "6 January 2027"), ("sum(1,5; 2; 3)", "de", "6,5"), ("avg(4, 5, 9)", "en", "6"), ("max(3; 8)", "de", "8"), ("(980+84,50)/2", "de", "532,25"), ("1.249,50 €*2", "de", "2.499"),
    ("round(7,1234; 1)", "de", "7,1"), ("-5+3", "de", "-2"), ("0/5", "de", "0"), ("17*23=", "en", "391")])
def test_a_calculation_is_worked_out_and_written_as_people_write_it(expr, lang, result):
    assert reckon.worked_out(expr, lang) == result


@pytest.mark.parametrize("expr", ["", "3*", "6/0", "import os", "(3+4", "3 4", "__import__('os')", "2026-13-40+1", "9"*50 + "**9"])
def test_what_is_no_calculation_is_refused(expr):
    with pytest.raises(reckon.Wrong):
        reckon.worked_out(expr)


def test_calculations_in_a_sentence_are_filled_in_and_are_made_of_what_stands_there():
    known = reckon.figures("6 von 9 Besuchern")
    assert reckon.filled("Das sind {{6/9*100}} %.", "de", known) == ("Das sind 66,7 %.", "")
    assert reckon.filled("Das sind {{6/9}} Prozent.", "de", known) == ("Das sind 66,7 Prozent.", "")          # it forgot the hundred
    assert "13 stands nowhere" in reckon.filled("Das sind {{6/13*100}} %.", "de", known)[1]
    assert reckon.filled("Noch {{2027-01-08-2026-12-23}} Tage.", "de")[0] == "Noch 16 Tage."
    assert reckon.filled("Offen {{3+4", "de")[1]


@pytest.mark.parametrize("said, odd", [("Es sind 67 Prozent.", "67"), ("Es sind 6 von 9.", ""), ("Es sind fünf Artikel.", "fünf"), ("Am 24.12.2026 um 15:30.", ""), ("Der Preis ist 84,5 Euro.", ""),
                                       ("Es kostet 1.249 €.", ""), ("Eine Seite.", ""), ("Zwei davon.", ""), ("Um 15:45.", "15:45")])
def test_a_figure_that_stands_nowhere_is_noticed(said, odd):
    assert reckon.strange(said, reckon.figures("6 von 9, am 24. Dezember 2026 um 15:30 Uhr, 84,50 €, 1.249,00 €, 12.")) == odd


def told(pieces, known=None, **more):
    box = {}
    return "".join(reckon.checked(iter(pieces), "de", None if known is None else reckon.figures(known), box, **more)), box


def test_an_answer_is_let_through_a_sentence_at_a_time():
    assert told(["Das waren {{6/", "9*100}} Pro", "zent. Am 8. Januar um 9."], "6 von 9, am 8. Januar")[0] == "Das waren 66,7 Prozent. Am 8. Januar um 9."
    text, box = told(["Das waren 67 Pro", "zent. Und so."], "6 von 9")
    assert text == "" and box["faults"] and box["whole"] == "Das waren 67 Prozent. Und so."            # asked again, with what it had said
    assert told(["Es gibt Kuchen. Das sind 12 Stück. Er ist frisch."], "Kuchen")[0].split() == "Es gibt Kuchen. Er ist frisch.".split()
    assert told(["Es sind 12."], None)[0] == "Es sind 12."                                             # read off a picture: nobody can check it
    assert told(["Du sparst 40 €."], "79,90 und 39,90, 40", must=True)[0] == ""                        # in the head
    assert told(["Du sparst {{79,90-39,90}} €."], "79,90 und 39,90", must=True)[0] == "Du sparst 40 €."
    assert told(["Er war billiger. {{17,34-15,90}} €"], "17,34 15,90")[0].strip() == "Er war billiger."


@pytest.mark.parametrize("said, lang, answer", [
    ("Was sind 19 Prozent von 1249?", "de", "19 Prozent von 1.249 sind 237,31."), ("Wie viel ist 3 mal 4?", "de", "3 × 4 = 12"), ("How much is 15 percent of 80?", "en", "15 percent of 80 is 12."),
    ("Was ist sieben mal acht?", "de", "7 × 8 = 56"), ("Rechne mal 100 geteilt durch 8 aus", "de", "100 ÷ 8 = 12,5"), ("Was ist 5 minus 3 mal 2?", "de", "5 - 3 × 2 = -1"),
    ("Was ist los und was kommt?", "de", ""), ("Was ist ein Auto?", "de", ""), ("Was sind die 10 Gebote?", "de", ""), ("Öffne den Rechner und rechne 3 mal 4", "de", ""), ("Was ist 8 durch 0?", "de", "")])
def test_a_plain_sum_needs_no_model(said, lang, answer):
    assert reckon.asked(said, lang) == answer


@pytest.mark.parametrize("question, yes", [
    ("Wie viele Kunden sind aus Bremen?", True), ("An wie vielen Tagen war ich im Lager?", True), ("How many mails are unread?", True), ("Was hat das alles zusammen gekostet?", True), ("Wer schuldet am meisten?", True),
    ("Fass das zusammen", False), ("Was steht da?", False), ("Wie heißt der Chef?", False), ("What percentage is paid?", True), ("Wie lange dauert die Fahrt?", True)])
def test_what_may_have_to_be_counted_or_worked_out(question, yes):
    assert reckon.may(question) is yes


TABLE = "Kunden\nName | Ort | Status | Betrag\n" + "\n".join(f"Kunde {i} | {o} | {s} | {b}" for i, (o, s, b) in enumerate(
    [("Bremen", "bezahlt", "10,50 €"), ("Köln", "offen", "1.200,00 €"), ("Bremen", "offen", "20,25 €"), ("Bremen", "bezahlt", "5,00 €"), ("Köln", "bezahlt", "7,00 €")], 1))


class Points:
    """A model that points at lines: what it says is given."""
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, system, user, schema, most):
        self.asked.append(user)
        return self.answers.pop(0) if self.answers else {}


def points(lines, words=(), stands="", missing=""):
    return {"stands": stands, "words": list(words), "lines": lines, "missing": missing}


def test_the_program_counts_what_was_pointed_at():
    ask = Points(points([3, 5, 6], ["Bremen"]))
    t = reckon.tally(ask, "Wie viele sind aus Bremen?", [("Kunden", TABLE)], op="count")
    assert t.n == 3 and len(ask.asked) == 1 and "3: Kunde 1 | Bremen" in ask.asked[0]


def test_a_line_that_was_overlooked_or_pointed_at_wrongly_is_looked_at_again():
    ask = Points(points([3, 4, 5], ["Bremen"]), {"lines": [{"line": 4, "why": "Köln", "when": "", "counts": False}, {"line": 6, "why": "Bremen", "when": "", "counts": True}]})
    t = reckon.tally(ask, "Wie viele sind von da?", [("Kunden", TABLE)], op="count")
    assert t.n == 3 and [ln.split(" |")[0] for _, ln in t.lines] == ["Kunde 1", "Kunde 3", "Kunde 4"] and "4: Kunde 2" in ask.asked[1] and "3: " not in ask.asked[1].split("The lines:")[1]


def test_what_is_counted_is_called_by_its_name():
    page = "Januar\n4.\n09:00 Teambesprechung\n5.\n14:00 Aufmaß\n8.\n09:00 Teambesprechung"
    assert reckon.tally(Points(points([3, 5, 7])), "Wie viele Teambesprechungen hab ich?", [("K", page)], op="count").n == 2            # it pointed at the other appointment as well
    assert reckon.tally(Points(points([3, 5, 7])), "Wie viele Termine hab ich?", [("K", page)], op="count").n == 3


def test_what_is_overlooked_or_cancelled_is_found_by_the_words_they_say():
    page = "#1 Delivered Emma Stone $10.00\n#2 Cancelled Emma Stone $20.00\n#3 Delivered Noah Hill $30.00\n#4 Processing Emma Stone $40.00\n#5 Delivered Emma Stone $50.00"
    ask = Points(points([1, 4]), {"lines": [{"line": 5, "why": "hers", "when": "", "counts": True}]})
    t = reckon.tally(ask, "What do Emma Stone's orders add up to?", [("O", page)], "en", op="sum")
    assert t.figure() == "$100.00" or "100" in t.figure()
    assert t.left == 1 and "1 more is cancelled and left out" in t.plainly() and "left out" in t.told()


def test_a_list_whose_lines_are_made_alike_is_a_table_and_no_row_is_left_out():
    import reckon_rows
    one, = reckon_rows.tables("Kunden\n- Ahlers KG · Verden\n\n- Behrens · Bremen\n- Cordes · Kiel\n- Dierks · Bremen\n- Evers · Ulm\nImpressum")
    assert len(one.rows) == 5 and reckon_rows.answer([one], plan("count", where=[("Ort", "is", "Bremen")])).n == 2
    one, = reckon_rows.tables("| Name | Ort | Telefon\n| A | Bremen\n| B | Bremen\n| C | Ulm | 3")
    assert [r[0] for r in one.rows] == ["A", "B", "C"] and one.head[1] == "Ort"
    assert reckon_rows.tables("Start · Impressum\nEin Satz.\nNoch einer.") == []


def test_the_amounts_are_read_and_added_by_the_program():
    t = reckon.tally(Points(points([3, 5, 6], ["Bremen"])), "Was macht das bei Bremen zusammen?", [("Kunden", TABLE)], op="sum")
    assert "35,75 €" in t.told() and t.holds("Zusammen sind es 35,75 €.") and not t.holds("Zusammen sind es 36 €.") and t.plainly() == "Zusammen sind es 35,75 €."
    t = reckon.tally(Points(points([3, 5], ["Bremen"]), {"lines": []}), "Was ist der Durchschnitt bei Bremen?", [("Kunden", TABLE)], op="average")
    assert t.n.n == (Decimal("10.50") + Decimal("20.25")) / 2


def test_what_the_page_says_itself_needs_no_counting():
    t = reckon.tally(Points(points([], stands="14 Treffer")), "Wie viele Treffer sind es?", [("Suche", "Suche\n14 Treffer\nEins\nZwei")], op="count")
    assert t.stands == "14 Treffer" and t.told() == ""
    t = reckon.tally(Points(points([3, 4], stands="99 Treffer")), "Wie viele Treffer sind es?", [("Suche", "Suche\n14 Treffer\nEins\nZwei")], op="count")
    assert not t.stands and t.n == 2                    # (made up: it stands nowhere)


def test_what_was_cancelled_does_not_count_unless_it_is_asked_for():
    page = "4.\nBesprechung\n8.\nBesprechung (abgesagt)\n9.\nBesprechung"
    assert reckon.tally(Points(points([2, 4, 6], ["Besprechung"])), "Wie viele Besprechungen?", [("K", page)], op="count").n == 2
    assert reckon.tally(Points(points([4], ["abgesagt"])), "Wie viele sind abgesagt?", [("K", page)], op="count").n == 1


def test_over_two_pages_the_same_thing_counts_once():
    jan, feb = "Januar\n30.\nTeam\n31.\n1. Feb\nTeam", "Februar\n30. Jan\nTeam\n1.\nTeam\n8.\nTeam"
    things = [(3, "30 Jan", "Januar"), (6, "1 Feb", "Februar"), (9, "30 Jan", "Januar"), (11, "1 Feb", "Februar"), (13, "8 Feb", "Februar")]
    t = reckon.tally(Points({"stands": "", "words": ["Team"], "things": [dict(line=n, when=w, part=p) for n, w, p in things], "missing": ""}),
                     "Wie viele Team-Termine im Januar und Februar zusammen?", [("K", jan), ("K", feb)], op="count")
    assert t.n == 3 and t.parts == {"Januar": 1, "Februar": 2}


@pytest.mark.parametrize("n, said, holds", [(12, "12 Kunden sind aus Bremen.", True), (12, "Es sind zwölf.", True), (5, "Es gibt 6 im Januar, davon 5 aktiv.", False), (1, "Es ist eine Mail.", True), (0, "Keine.", True),
                                            (2, "Du hast zwei Mails.", True), (3, "Es sind vier.", False), (13, "Ein Kunde hat 13 Sachen.", True), (4, "Es sind viele.", False)])
def test_the_sentence_has_to_say_the_number_that_was_counted(n, said, holds):
    assert reckon.Tally("count", n).holds(said) is holds


# ================================================================ in a task

def agent(**more):
    a = NS(_pages={}, _leads={}, _tally=(None, None), _asks="Wie viele Termine im Januar und Februar?", _figures=set(), _check=lambda: None)
    for k, v in more.items():
        setattr(a, k, v)
    return a


def test_a_page_that_grew_takes_the_place_of_its_beginning():
    a = agent()
    pc_figures.keep(a, "Liste", "eins\nzwei")
    pc_figures.keep(a, "Liste", "eins\nzwei\ndrei")
    pc_figures.keep(a, "Liste", "eins")
    pc_figures.keep(a, "Andere", "vier")
    assert [t for _, t in a._pages] == ["eins\nzwei\ndrei", "vier"]


def test_what_is_missing_counts_only_when_the_question_names_it():
    q = "Wie viele Termine im Januar und Februar?"
    assert pc_figures.elsewhere(q, reckon.Tally("count", 3, missing="Februar 2027"))
    assert not pc_figures.elsewhere(q, reckon.Tally("count", 3, missing="maybe more results"))
    a = agent(_leads={"Nächster Monat": True})
    assert '"Nächster Monat"' in pc_figures.go_on(a, reckon.Tally("count", 3, missing="Februar"))


def test_a_number_that_was_worked_out_in_the_head_is_not_typed():
    a = agent(_figures=reckon.figures("84,50 39,90"))
    assert pc_figures.typed(a, "{{84,50+39,90}}", "") == ("124,40", "") and "12440" in a._figures
    assert pc_figures.typed(a, "{{84,50+77}}", "")[1]
    a = agent(_figures=reckon.figures("84,50 39,90"))
    goal = "Rechne die Summe aus und trag sie ein"
    assert pc_figures.in_the_head(a, "124,40", goal) == "124,40" and not pc_figures.in_the_head(a, "=SUMME(B2:B10)", goal) and not pc_figures.in_the_head(a, "B11", goal)
    assert not pc_figures.in_the_head(a, "84,50", goal) and not pc_figures.in_the_head(a, "Summe", goal)


def test_the_models_are_told_to_write_the_calculation():
    for text in (pc_agent.LOOK, pc_agent.TELL, pc_agent.FOUND, pc_agent.SAID, pc_agent.TALK.format(now="heute")):
        assert "{{6/9*100}}" in text


# ================================================================ "the second one"

@pytest.mark.parametrize("said, n, what", [
    ("Ja, den zweiten Artikel vom Spiegel.", 2, "Artikel vom Spiegel"), ("Worum geht es in der sechsten Mail?", 6, "Mail"), ("Nein, lieber den Zweiten in der Liste", 2, "entries of the list"), ("Öffne die 3. Mail", 3, "Mail"),
    ("Der dritte bitte", 3, "entries of the list"), ("open the second result", 2, "result"), ("Zeig mir den ersten Artikel vom Spiegel", 1, "Artikel vom Spiegel"), ("Mach den ersten auf", 0, None),
    ("Was habe ich am zweiten Mai?", 0, None), ("am 2. März", 0, None), ("zum zweiten Mal", 0, None), ("in der zweiten Hälfte", 0, None), ("Öffne die Mail", 0, None)])
def test_which_one_of_several(said, n, what):
    assert reckon.nth(said) == n and (what is None or reckon.what_of(said) == what)


def row(*names):
    return NS(items=[pc_agent.Item(i, "link", n) for i, n in enumerate(names, 1)], lines=[], private="", kept_out="")


def picker(said, *lines):
    a = agent(_asks=said)
    a.heard = []
    a._ask_model = lambda messages, schema, max_tokens=0: a.heard.append(messages[1]["content"]) or {"things": [{"line": n, "belongs": ""} for n in lines]}
    return a


NEWS = "News\nDer Spiegel\nTrump und die Partei\nFAZ\nDer Haushalt im Jahr\nDer Spiegel\nEine neue Umfrage"


def test_the_program_takes_the_second_one_the_model_only_lists_them():
    view = row("News", "Trump und die Partei", "Der Haushalt im Jahr", "Eine neue Umfrage")
    a = picker("den zweiten Artikel vom Spiegel", 7, 3)                      # in whatever order it gives them
    assert '[4] link "Eine neue Umfrage"' in pc_figures.the_nth(a, "", view, NEWS)
    assert "zweiten" not in a.heard[0] and "Artikel vom Spiegel" in a.heard[0]        # else it picks one by itself
    assert '[4] link "Eine neue Umfrage"' in pc_figures.the_nth(picker("den zweiten Artikel vom Spiegel", 2, 6), "", view, NEWS)     # it pointed at the line with the paper
    assert "only 1 of them" in pc_figures.the_nth(picker("den zweiten Artikel vom Spiegel", 3), "", view, NEWS)
    assert pc_figures.the_nth(picker("den zweiten Artikel vom Spiegel"), "", view, NEWS) == "" == pc_figures.the_nth(picker("die Mail", 3), "", view, NEWS)


def test_a_heading_is_not_the_first_of_the_list():
    view = row("Trump und die Partei", "Der Haushalt im Jahr", "Eine neue Umfrage")
    assert '"Der Haushalt im Jahr"' in pc_figures.the_nth(picker("den zweiten in der Liste", 1, 3, 5, 7), "", view, "News of the day\n\nx\nTrump und die Partei\ny\nDer Haushalt im Jahr\nz\nq\nEine neue Umfrage".replace("\n\n", "\n")) \
        or '"Der Haushalt im Jahr"' in pc_figures.the_nth(picker("den zweiten in der Liste", 1, 2, 3, 4), "", view, "News of the day\nTrump und die Partei\nDer Haushalt im Jahr\nEine neue Umfrage")


def test_a_share_is_counted_twice_and_worked_out():
    ask = Points(points([3, 5, 6], ["Bremen"]), points([3, 4, 5, 6, 7]))
    s = reckon.share(ask, "Wie viel Prozent sind aus Bremen?", [("Kunden", TABLE)])
    assert s.how == "3 of 5" and s.plainly() == "Das sind 60 %, nämlich 3 von 5."
    assert reckon.share(Points(points([3, 4]), points([3])), "Wie viel Prozent?", [("K", TABLE)]) is None


# ================================================================ tables: the program goes through them row by row

SHOP = "Orders\n| Order | Status | Customer | Total\n| #1 | Shipped | Emma Stone | $1,249.50\n| #2 | Cancelled | Liam Reed | $20.00\n| #3 | Shipped | Liam Reed | $5.25\n| #4 | Processing | Emma Stone | $100.00\n| Total | | | $1,374.75\nEnd"


def plan(do, column="", where=(), calculation="", unit="", missing=""):
    return {"do": do, "column": column, "where": [dict(column=c, how=h, value=v) for c, h, v in where], "calculation": calculation, "unit": unit, "missing": missing}


def on_table(question, p, text=SHOP, lang="de"):
    return reckon.tally(Points(p), question, [("Orders", text)], lang)


@pytest.mark.parametrize("p, said", [
    (plan("count", where=[("Status", "is", "Shipped")]), "Es sind 2."),
    (plan("count", where=[("Status", "is not", "Shipped"), ("Customer", "contains", "emma")]), "Es ist 1."),
    (plan("count", where=[("Customer", "is", "Emma Stone"), ("Customer", "is", "Liam Reed")]), "Es sind 4. Davon ist 1 abgesagt oder storniert."),          # any of them; the line with the total is no order
    (plan("add", "Total", [("Customer", "is", "Emma Stone")]), "Zusammen sind es 1.349,50 $."),
    (plan("add", "Total", [("Total", "more than", "50")]), "Zusammen sind es 1.349,50 $."),
    (plan("average", "Total", [("Status", "is", "Shipped")]), "Im Durchschnitt sind es 627,38 $."),
    (plan("share", where=[("Status", "is", "Shipped")]), "Das sind 50 %, nämlich 2 von 4."),
    (plan("most", "Total"), "1.249,50 $: #1 | Shipped | Emma Stone | $1,249.50")])
def test_a_table_is_gone_through_by_the_program(p, said):
    assert on_table("Wie viele sind das?", p).plainly() == said


def test_there_are_none_is_only_said_when_the_names_are_there():
    none = on_table("How many of Liam's are processing?", plan("count", where=[("Status", "is", "Processing"), ("Customer", "is", "Liam Reed")]))
    assert none.n == 0 and none.good and none.holds("None of them.")
    assert not on_table("Wie viele sind bezahlt?", plan("count", where=[("Status", "is", "bezahlt")])).good      # the model named it otherwise than the table does


def test_a_calculation_holds_only_figures_that_stand_there():
    page = "Tabelle\n| Verein | Siege | Unentschieden\n| Werder | 9 | 4\n| Kiel | 5 | 6\n"
    t = on_table("Wie viele Punkte hat Werder?", plan("calculate", calculation="9*3+4*1", unit="Punkte"), page + "drei Punkte je Sieg, 3 und 1")
    assert t.plainly() == "Das sind 31 Punkte." and t.holds("Werder hat 31 Punkte.") and not t.holds("Werder hat 30 Punkte.")
    assert on_table("Wie viele Punkte?", plan("calculate", calculation="17*3")) is None              # 17 stands nowhere
    assert on_table("Wie viele Punkte?", plan("calculate", calculation="31")) is None                # a result, no calculation


def test_a_few_named_figures_are_not_the_whole_column():
    page = "Bon\n| Artikel | Preis\n| Brot | 7,99 €\n| Milch | 17,34 €\n| Seife | 12,17 €\n"
    assert on_table("Was kosten Brot und Milch zusammen?", plan("add", "Preis", calculation="7,99+17,34", unit="€"), page).plainly() == "Das sind 25,33 €."
    assert on_table("Was kosten Brot und Milch zusammen?", plan("add", "Preis", [("Artikel", "is", "Brot"), ("Artikel", "is", "Milch")]), page).plainly() == "Zusammen sind es 25,33 €."


def test_a_list_that_goes_on_over_pages_is_said_to():
    t = on_table("Wie viele sind verschickt?", plan("count", where=[("Status", "is", "Shipped")]), SHOP + "\nSeite 1 von 13")
    assert "page" in t.told() and t.plainly() == "Es sind 2. Das gilt nur für diese Seite der Liste (1 von 13)."


def test_the_page_says_it_itself_or_no_number_is_needed():
    assert on_table("Wie viel kostet das?", plan("read")) is None and on_table("Wie viele?", {}) is None


def test_a_table_without_a_heading_and_figures_written_the_other_way():
    import reckon_rows
    one, = reckon_rows.tables("x\n| Brot | 2,50\n| Milch | 1,20\n| Eier | 3,10\ny")
    assert one.head == ["column 1", "column 2"] and len(one.rows) == 3
    assert [reckon_rows.lang_of(t.rows, "de") for t in reckon_rows.tables(SHOP)] == ["en"]
    hours = reckon_rows.answer(reckon_rows.tables("| Tag | Zeit\n| Mo | 7:30\n| Di | 8:15\n"), plan("add", "Zeit"), "de")
    assert reckon.shown(hours.n, "de") == "15 Stunden und 45 Minuten"


def test_roots_and_powers():
    assert reckon.asked("Was ist die Wurzel aus 144 plus 5 mal 3?", "de") == "√144 + 5 × 3 = 27" and reckon.worked_out("2^10", "en") == "1,024"
    for bad in ("sqrt(-1)", "9^99999", "2^(1:30)"):
        with pytest.raises(reckon.Wrong):
            reckon.worked_out(bad)


@pytest.mark.parametrize("said, yes", [("Zähl mal, wie oft es um die Rechnung geht", True), ("Wie oft kommt Bremen vor?", True), ("How often does it say paid?", True), ("Zahl die Rechnung", False), ("Was erzählt er da?", False)])
def test_what_asks_for_a_count(said, yes):
    assert reckon.may(said) is yes


def month(days, entries, title):
    """A month's page: every day with what is on it below."""
    out = [title]
    for (m, d) in days:
        out += [f"{d}. {reckon._ENGLISH[m - 1][:3]}" if d == 1 else f"{d}."] + entries.get((m, d), [])
    return "\n".join(out)


JAN = [(12, d) for d in range(28, 32)] + [(1, d) for d in range(1, 32)] + [(2, d) for d in range(1, 8)]
FEB = [(2, d) for d in range(1, 29)] + [(3, d) for d in range(1, 15)]
TEAM = {k: ["09:00 Team"] for k in [(12, 28), (1, 8), (1, 15), (1, 22), (2, 1), (2, 8), (2, 15), (2, 22), (3, 2)]} | {(1, 19): ["18:00 Teamessen"]}


def test_an_entry_two_month_pages_show_counts_once_and_only_in_its_month():
    """Said by the program before: 8. The first of February stands on January's page as well, the 28th of December too."""
    pages = [("Kalender", month(JAN, TEAM, "Januar 2027")), ("Kalender", month(FEB, TEAM, "Februar 2027"))]
    lines = [(f"p{i}", ln) for i, (_, text) in enumerate(pages) for ln in text.splitlines()]
    days = reckon.days_of(lines)
    assert {days[i] for i, (_, ln) in enumerate(lines) if ln == "09:00 Team"} == {k for k, v in TEAM.items() if v == ["09:00 Team"]}
    every = [i + 1 for i, (_, ln) in enumerate(lines) if ln == "09:00 Team"]

    def ask(system, user, schema, most):                    # points at all of them, with no idea of their days
        assert "[1 February] 09:00 Team" in user
        return {"stands": "", "words": ["Team"], "missing": "", "things": [{"line": n, "when": "", "part": ""} for n in every]}
    t = reckon.tally(ask, "Wie viele Teambesprechungen hab ich im Januar und Februar zusammen?", pages, op="count")
    assert t.n == 7 and t.parts == {"Januar": 3, "Februar": 4}


@pytest.mark.parametrize("said, months", [
    ("Wie viele Termine im Januar und Februar?", {1: "Januar", 2: "Februar"}), ("How many meetings from March to May?", {3: "March", 4: "April", 5: "May"}), ("How many may I invite?", {}),
    ("Wie viele Termine habe ich am 3. Januar?", {}), ("Wie viele Termine habe ich nach Januar?", {}), ("Wie viele Termine habe ich?", {}), ("Wie viele von November bis Januar?", {11: "November", 12: "December", 1: "Januar"})])
def test_the_months_they_ask_for(said, months):
    assert reckon.months_asked(said) == months


def test_days_that_do_not_run_are_none():
    assert reckon.days_of([("L", x) for x in "1 2 3 4 5 9 12 14".split()]) == {}
    small = [("K", str(d)) for d in [*range(28, 32), *range(1, 32)]]            # the small calendar beside it, with no month over it
    assert reckon.days_of(small) == {}


def test_a_month_that_is_not_all_there_is_missing():
    """February was never opened: what January's page shows of it is not February."""
    pages = [("Kalender", month(JAN, TEAM, "Januar 2027"))]

    def ask(system, user, schema, most):
        return {"stands": "", "words": ["Team"], "missing": "", "lines": [n + 1 for n, ln in enumerate(pages[0][1].splitlines()) if ln == "09:00 Team"]}
    t = reckon.tally(ask, "Wie viele Teambesprechungen hab ich im Januar und Februar zusammen?", pages, op="count")
    assert t.missing == "Februar"
    pages.append(("Kalender", month(FEB, TEAM, "Februar 2027")))
    whole = set()
    reckon.days_of([(f"p{i}", ln) for i, (_, text) in enumerate(pages) for ln in text.splitlines()], whole)
    assert whole == {1, 2}


HOUSE = "| | A | B | C |\n| 1 | Posten | Betrag | Notiz |\n| 2 | Miete | 980,00 € | |\n| 3 | Strom | 84,50 € | |\n| 5 | Lebensmittel | 420,00 € | mit Drogerie |\n| 11 | Summe | 1.484,50 € | |"


@pytest.mark.parametrize("task, row", [("Mach den teuersten Posten fett.", "Miete"), ("Färb den billigsten Posten grün", "Strom"), ("Mach den Posten fett", None), ("Vergleich den teuersten mit dem billigsten", None)])
def test_which_row_is_the_most_expensive_the_program_says(task, row):
    def ask(system, user, schema, most):
        return {"do": "read", "calculation": "", "column": "Betrag", "where": [], "unit": "€", "missing": ""}
    t = reckon.extreme(ask, task, [("Haushalt", HOUSE)])
    assert t is None if row is None else row in t.lines[0][1] and len(t.lines) == 1


def test_a_spreadsheet_has_its_own_head_below_the_letters():
    import reckon_rows
    sheet = "| | A | B | C | D\n| 1 | Kategorie | Monat | Anmerkung | |\n| 2 | Miete | 980,00 € | warm | |\n| 3 | Strom | 84,50 € | | |\n| 4 | Auto | 165,00 € | Rate | |\n| 5 | | | | |\n| 6 | | | | |"
    t, = reckon_rows.tables(sheet, "Haushalt")
    assert t.head[:4] == ["row", "Kategorie", "Monat", "Anmerkung"] and len(t.rows) == 3
    assert reckon_rows.answer([t], {"do": "add", "column": "Monat"}).n.n == reckon.Decimal("1229.50") and reckon_rows.answer([t], {"do": "count"}).n == 3


def test_a_sign_can_be_what_tells_them():
    """Seen: "how many have asked me something?" was six instead of seven once in four; the model had named the "?" itself."""
    page = "Jonas\nHier ist der Link\nChef\nKommst du morgen?\nMama\nWann passt es dir?\nVerein\nAlles klar\nTina\nRufst du mich an?"
    asked = []

    def ask(system, user, schema, most):
        asked.append(system)
        if system.startswith(reckon.TALLY[:40]):
            return {"stands": "", "words": ["?"], "lines": [4, 6], "missing": ""}
        raise AssertionError("a line has the sign or has not: nothing is left to be asked")
    done = reckon.tally(ask, "Wie viele haben mir eine Frage gestellt?", [("Chats", page)], op="count")
    assert done.n == 3 and len(asked) == 1


def test_what_belongs_to_a_number_is_said_with_it():
    """Seen: "297.07 $." for orders of which three more were cancelled and left out: nobody was told."""
    t = reckon.Tally("sum", reckon.Decimal("297.07"), [("", "x")], lang="en", unit="$", left=3)
    assert t.figure() == "$297.07"
    assert t.whole("They add up to $297.07.") == "They add up to $297.07. 3 more are cancelled and left out."
    assert t.whole("$297.07, and three cancelled ones are left out.") == "$297.07, and three cancelled ones are left out."
    d = reckon.Tally("count", 7, [("", "x")], lang="de", off=2, more="1 of 4")
    assert d.whole("Du hast 7 Termine.") == "Du hast 7 Termine. Davon sind 2 abgesagt oder storniert. Das gilt nur für diese Seite der Liste (1 von 4)."
    assert d.whole("Auf dieser Seite sind es 7, zwei davon abgesagt.") == "Auf dieser Seite sind es 7, zwei davon abgesagt."
    assert reckon.Tally("count", 7, lang="de").whole("Es sind 7.") == "Es sind 7."


def test_a_part_of_a_large_number_is_no_number_that_is_known():
    """"19 customers paid 19,770.62": said by a small model, and there were 9."""
    assert reckon.strange("19 Kunden haben zusammen 19.770,62 € bezahlt.", reckon.figures("9 Kunden, 19.770,62")) == "19"
    assert reckon.strange("9 Kunden haben zusammen 19.770 € bezahlt.", reckon.figures("9 Kunden, 19.770,62")) == ""
    assert {"24", "12", "2026", "15", "30"} <= reckon.figures("24.12.2026 15:30")


SALES = ("| Customer | City | Revenue |\n| Brandt | Cologne | €1,500.50 |\n| Kaya | Bonn | €900.00 |\n| Linde | Cologne | €541.67 |\n| Nowak | Bremen | €1,158.62 |")
LISTED = "Statistics\nOpen offers\nBrandt family\n€1,240\nSunny Hill School\n€3,900\nCafé Linden\n€860"


def _plan(do, column="", calculation="", where=()):
    return {"do": do, "calculation": calculation, "column": column, "where": list(where), "unit": "€", "missing": ""}


@pytest.mark.parametrize("asked", ["How many customers are from Cologne, and what did they pay in total?", "Wie viele Kunden kommen aus Cologne und was haben sie zusammen bezahlt?",
                                   "How much did the customers from Cologne pay, and how many are there?", "Was haben die Kunden aus Cologne bezahlt und wie viele sind es?"])
def test_two_questions_in_one_get_two_numbers(asked):
    """Seen in the film: "There are 9 customers from Cologne." and not a word of what they paid: the plan was for the first question only."""
    here, seen = [{"column": "City", "how": "is", "value": "Cologne"}], []

    def ask(system, user, schema, most):
        seen.append(user)
        return _plan("add", "Revenue", where=here) if "two things" in user else _plan("count", where=here)
    t = reckon.tally(ask, asked, [("Sales", SALES)], "en")
    assert (t.op, t.many, t.figure()) == ("sum", 2, "€2,042.17") and "Say both numbers" in t.told() and len(seen) == 2
    assert t.plainly() == "That is €2,042.17 altogether. There are 2."


def test_one_question_is_planned_once():
    seen = []

    def ask(system, user, schema, most):
        seen.append(user)
        return _plan("count", where=[{"column": "City", "how": "is", "value": "Cologne"}])
    assert reckon.tally(ask, "How many customers are from Cologne?", [("Sales", SALES)], "en").n == 2 and len(seen) == 1


def test_two_questions_over_a_list_without_a_table():
    asked = "How many open offers are there and what do they add up to?"
    t = reckon.tally(lambda *a: _plan("add", calculation="1240+3900+860"), asked, [("Statistics", LISTED)], "en")
    assert t.many == 3 and t.figure() == "€6,000"

    def ask(system, user, schema, most):            # it points at the name and at the amount in the line after it
        return _plan("add") if "do" in schema["properties"] else {"stands": "", "words": [], "lines": [3, 4, 5, 6, 7, 8], "missing": ""}
    t = reckon.tally(ask, asked, [("Statistics", LISTED)], "en")
    assert (t.many, t.figure()) == (3, "€6,000")


def test_the_heading_is_none_of_them():
    """"Unread" over the unread mails has the word they are asked for by, and is no mail."""
    page = "Inbox\nUnread\nAnna – Invoice\nTom – Lunch\nRead\nBank – Statement"
    t = reckon.tally(lambda s, u, schema, m: _plan("count") if "do" in schema["properties"] else {"stands": "", "words": ["Unread"], "lines": [2, 3, 4], "missing": ""}, "How many unread emails do I have?", [("Mail", page)], "en")
    assert t.n == 2


def test_entries_are_cancelled_and_not_hours():
    t = reckon.Tally("sum", reckon.Value(reckon.Decimal("9.5")), lang="en", unit="h", off=1)
    assert t.whole("You worked 9.5 hours.") == "You worked 9.5 hours. 1 entry in it is cancelled."
    assert t.whole("9.5 hours") == "9.5 hours. 1 entry in it is cancelled."
    t.lang = "de"
    assert t.whole("Du hast 9,5 Stunden gearbeitet.") == "Du hast 9,5 Stunden gearbeitet. Davon ist 1 Eintrag abgesagt oder storniert."


@pytest.mark.parametrize("said, may", [("Sum up this page for me", False), ("Sum this up", False), ("Can you sum up the article?", False), ("Summarize the page", False), ("Fass mir die Seite zusammen", False), ("Sum up column C", True), ("Sum up the hours", True),
                                       ("Sum up these numbers", True), ("What is the sum?", True), ("Sum up the page and tell me how many offers there are", True), ("Summe von Spalte C", True)])
def test_to_sum_up_a_page_is_no_adding(said, may):
    """Seen: "Sum up this page for me" was answered with "The total is ...", the sum of all figures on it."""
    assert reckon.may(said) is may


@pytest.mark.parametrize("table, asked, unit", [(SALES, "What is the total revenue?", "€"), (SALES.replace("€", ""), "What is the total revenue?", ""), (SALES.replace("€", ""), "How many euros is that altogether?", "€"),
                                                (SALES.replace("€", "").replace("Revenue", "Revenue (EUR)"), "What is the total revenue?", "€"), (SALES.replace("€", ""), "Wie hoch ist der Gesamtumsatz?", "")])
def test_no_currency_is_made_up(table, asked, unit):
    """Seen: a column "Revenue" with bare numbers, and the answer said €."""
    assert reckon.tally(lambda *a: _plan("add", next(h for h in ("Revenue (EUR)", "Revenue") if h in table)), asked, [("Sales", table)], "en").unit == unit


def test_a_sign_for_money_the_model_adds_is_taken_away():
    t = reckon.Tally("sum", reckon.Value(reckon.Decimal("19770.62"), money=True), lang="en")
    for said in ("They paid €19,770.62 in total.", "They paid 19,770.62 € in total."):
        agent = NS(_model=NS(chat=None), _wait=lambda *a, **k: said)
        assert pc_figures.tell(agent, "What did they pay in total?", t) == "They paid 19,770.62 in total."


@pytest.mark.parametrize("said, may", [("What do the open offers come to?", True), ("Tell me what the offers come to", True), ("What does it all come to in euros?", True), ("Sag mir, was die Angebote ergeben", True), ("What time does he come to Bremen?", False), ("Did they come to the party?", False)])
def test_what_it_comes_to_is_worked_out(said, may):
    """Seen: the model added the offers up by itself, for these words were none that ask for adding."""
    assert reckon.may(said) is may


def test_the_heading_is_none_of_them_when_the_words_come_late():
    """Seen: "You have 4 unread emails", with the inbox and its heading among them; the model named no words at first."""
    page, seen = "Inbox\nUnread\nAnna – Invoice\nTom – Lunch\nRead\nBank – Statement", []

    def ask(system, user, schema, most):
        seen.append(user)
        return _plan("count") if "do" in schema["properties"] else {"stands": "2", "words": [], "lines": [1, 2, 3, 4], "missing": ""} if len(seen) == 2 else {"stands": "", "words": ["Unread"], "lines": [], "missing": ""}
    assert reckon.tally(ask, "How many unread emails do I have?", [("Mail", page)], "en").n == 2


def test_the_program_does_not_speak_of_itself_and_no_pages_are_made_up():
    """Seen: "The program counted 4 unread emails. More pages follow." over a page that was read to its end."""
    asked, says = [], ["The program counted 3 unread emails.", "You have 3 unread emails."]

    def wait(chat, messages, **kw):
        asked.append(str(messages))
        return says.pop(0)
    t = reckon.Tally("count", n=3, lang="en")
    assert pc_figures.tell(NS(_model=NS(chat=None), _wait=wait), "How many unread emails do I have?", t) == "You have 3 unread emails."
    assert len(asked) == 2 and "pages follow" not in asked[0].lower()
    t = reckon.Tally("count", n=3, lang="en", more="page 1 of 4")
    assert "page 1 of 4" in pc_figures.tell(NS(_model=NS(chat=None), _wait=lambda *a, **k: "You have 3 unread emails."), "How many unread emails do I have?", t)


@pytest.mark.parametrize("said, lang, answer", [
    ("Rechne mal, wie viel 10 Millionen durch 100.000 sind.", "de", "10.000.000 ÷ 100.000 = 100"),
    ("Was ist 10 Millionen durch 10tausend?", "de", "10.000.000 ÷ 10.000 = 1.000"),
    ("Was sind 2,5 Mio. mal 4?", "de", "2.500.000 × 4 = 10.000.000"),
    ("What is two million divided by 500?", "en", "2,000,000 ÷ 500 = 4,000"),
    ("Was sind 10 Prozent von 3 Millionen Euro?", "de", "10 Prozent von 3.000.000 Euro sind 300.000 Euro."),
    ("Wie viele Millionen Menschen leben in Wien?", "de", ""),
    ("Rechne mal, wie viel 100 Euro in Dollar sind", "de", "")])
def test_large_numbers_as_people_say_them(said, lang, answer):
    assert reckon.asked(said, lang) == answer


def test_a_calculation_is_not_equal_to_itself():
    assert reckon.filled("{{10.000.000/100.000}} = {{10.000.000/100.000}}.") == ("10.000.000 ÷ 100.000 = 100.", "")
    assert reckon.filled("Das sind {{84,50+39,90}} €.")[0] == "Das sind 124,40 €."
