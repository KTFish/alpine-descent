"""Chat follow-ups are rewritten into one complete, visible question (no hidden chat history)."""

from src.sfs_assistant.followup import resolve


def test_reply_to_followup_question_completes_the_previous_question():
    q, how = resolve("160 mm", "Welche Tülle passt zur TI-T25-6,3 auf Beton?", asked_back=True)
    assert q == "Welche Tülle passt zur TI-T25-6,3 auf Beton, 160 mm" and how == "reply"


def test_substrate_swap():
    q, how = resolve("Und auf Beton?", "Kann ich die BS-6,1 auf Holz verwenden?", asked_back=False)
    assert q == "Kann ich die BS-6,1 auf Beton verwenden?" and how == "substrate"
    q, _ = resolve("and on steel?", "Can I use the BS-6,1 on wood?", asked_back=False)
    assert q == "Can I use the BS-6,1 on steel?"


def test_thickness_swap():
    q, how = resolve("und bei 200 mm?", "Welche Länge BS-6,1 auf Holz bei 160 mm?", asked_back=False)
    assert q == "Welche Länge BS-6,1 auf Holz bei 200 mm?" and how == "thickness"


def test_new_questions_are_left_alone():
    prev = "Kann ich die BS-6,1 auf Holz verwenden?"
    assert resolve("Gibt es die DT-14-4,8x51?", prev, False) == ("Gibt es die DT-14-4,8x51?", None)  # own code
    long_q = "What is the difference between isofast, isotak and isoweld?"
    assert resolve(long_q, prev, False) == (long_q, None)  # a question of its own
    assert resolve("danke", prev, False) == ("danke", None)  # nothing to swap
    assert resolve("Und auf Holz?", prev, False) == ("Und auf Holz?", None)  # same substrate: nothing to do
    assert resolve("160 mm", None, True) == ("160 mm", None)  # no previous question
    # a long new question after a follow-up question is not glued onto the old one
    new = "Was kostet die BS-6,1×100 pro 100 Stück im Webshop?"
    assert resolve(new, "Passt die Tülle auf unsere Schraube?", True) == (new, None)
    # a short question of its own after a follow-up question is not a reply either (trap codes must stay alone)
    trap = "Gibt es die DT-14-4,8x51?"
    assert resolve(trap, "Welche Tülle passt zur TI-T25-6,3 auf Beton?", True) == (trap, None)


def test_thickness_swap_ignores_sheet_thickness():
    prev = "Welche Schraube für Stahltrapez 0,88 mm, isotak, 160 mm?"
    assert resolve("und 200 mm?", prev, False)[0] == "Welche Schraube für Stahltrapez 0,88 mm, isotak, 200 mm?"
