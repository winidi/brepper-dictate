"""Numbers said as words, and what the hand does with them."""
import pytest

import pc_agent
import said_numbers as s

ONES = "null ein zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn".split()
TENS = "_ _ zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig".split()
EN = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
EN_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def german(n):
    if n >= 1000:
        return german(n // 1000) + "tausend" + (german(n % 1000) if n % 1000 else "")
    if n >= 100:
        return ONES[n // 100] + "hundert" + (german(n % 100) if n % 100 else "")
    if n < 20:
        return ONES[n]
    return (ONES[n % 10] + "und" if n % 10 else "") + TENS[n // 10]


def english(n):
    if n >= 1000:
        return english(n // 1000) + " thousand" + (" " + english(n % 1000) if n % 1000 else "")
    if n >= 100:
        return EN[n // 100] + " hundred" + (" and " + english(n % 100) if n % 100 else "")
    return EN[n] if n < 20 else EN_TENS[n // 10] + ("-" + EN[n % 10] if n % 10 else "")


def test_every_number():
    for n in [*range(0, 3000), *range(3000, 100000, 37)]:
        assert s.of_word(german(n)) == n, (n, german(n))
        if n:
            assert [f for _, f, _ in s.found(english(n))] == [str(n)], (n, english(n))
    for n in range(13, 1000):
        word = german(n) + ("ten" if n % 100 < 20 and n % 100 else "sten")
        if n % 100 > 12 or n % 100 == 0:
            assert [f for _, f, _ in s.found("am " + word)] == [str(n)], word


@pytest.mark.parametrize("said, figures", [
    ("zwölf fünfzig mittagessen am sechzehnten november", "12.50 16"),
    ("neunundachtzig euro hotel und sechs euro zwanzig kaffee", "89 6.20"),
    ("hundertzwanzig Euro und fünf Cent", "120.05"), ("zwanzig Euro und dreißig Euro", "20 30"),
    ("um neun Uhr dreißig", "9:30"), ("um zwölf fünfzig", "12:50"), ("zwei komma fünf Prozent", "2.5"), ("zwölfhundert Euro", "1200"),
    ("eighty-nine euros and six euro twenty", "89 6.20"), ("the twenty first of May", "21"), ("three point five", "3.5"), ("two hundred and five people", "205"),
])
def test_figures(said, figures):
    assert [f for _, f, ok in s.found(said) if ok] == figures.split()


@pytest.mark.parametrize("said", ["Gib mir einen Tipp", "Gib acht, dass nichts fehlt", "Mach die erste auf", "Öffne den Rechner", "Der Tausender ist weg", "Mach mal weiter", "Rechne 19 Prozent von 1249",
                                  "Schreib Hundertwasser eine Mail", "eine Tasche für den Strand", "often listen, the content is fine", "Unter den Zeiten", "die achten Klassen"])
def test_what_is_no_number_is_none(said):
    assert s.line(said) == ""


def test_the_model_is_told_and_a_slip_is_seen():
    goal = "zwölf fünfzig mittagessen und neunundachtzig euro hotel"
    assert "“neunundachtzig” = 89" in s.line(goal) and "“zwölf fünfzig” = 12.50" in s.line(goal)
    assert pc_agent.slip("99.00", goal) == ("99", "89")              # seen: 99 euros were entered, and the task was called done
    assert pc_agent.slip("89.00", goal) == () and pc_agent.slip("12,50", goal) == ()
