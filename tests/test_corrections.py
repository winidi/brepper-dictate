import corrections


def test_a_misheard_name_or_term_is_learnt():
    assert corrections.learnable("Ich teste gerade Rapper auf Linux.", "Ich teste gerade Brepper auf Linux.") == [
        ("Rapper", "Brepper")]
    assert corrections.learnable("frag mal Clod Code", "frag mal Claude Code") == [("Clod", "Claude")]
    assert corrections.learnable("Parakit läuft mit Post Gres", "Parakeet läuft mit Postgres") == [
        ("Parakit", "Parakeet"), ("Post Gres", "Postgres")]


def test_grammar_changed_facts_and_rewrites_are_not_learnt():
    assert corrections.learnable("das ist gut", "dass ist gut") == []                  # too short, no capital
    assert corrections.learnable("wir sehen uns morgen", "wir sehen uns übermorgen") == []
    assert corrections.learnable("am Montag um neun", "am Dienstag um neun") == []      # not alike in sound
    assert corrections.learnable("Wir treffen uns in Hamburg", "Wir treffen uns in Hannover") == []
    assert corrections.learnable("der hund bellt", "der Hund bellt") == []              # only the case
    assert corrections.learnable("Ich habe heute keine Zeit für den Termin, sorry.",
                                 "Heute passt es mir leider gar nicht, können wir verschieben?") == []


def test_the_sound_code_puts_alike_words_close():
    assert corrections.phonetic("Meier") == corrections.phonetic("Mayer")
    assert corrections.phonetic("Parakit") == corrections.phonetic("Parakeet")
    assert corrections.phonetic("Montag") != corrections.phonetic("Dienstag")


def test_learnt_pairs_go_into_names_and_terms_once():
    text = "Parakeet\nrapper -> Rapper2  # old\n"
    out = corrections.add_to_vocabulary(text, [("Rapper", "Brepper"), ("Clod", "Claude")])
    assert out.splitlines() == ["Parakeet", "Rapper -> Brepper", "Clod -> Claude"]
    assert corrections.add_to_vocabulary(out, [("Clod", "Claude")]) == out
