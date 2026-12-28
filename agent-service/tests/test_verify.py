from planner.verify import allowed_figures, drop_unmatched, unmatched

ALLOWED = allowed_figures({"cost": "$1.3 million", "homes": "1,735 homes", "empty": "10%", "raw": 4046})


def test_accepts_the_same_value_written_differently():
    assert unmatched("It costs $1,300,000 for 1735 homes, 10 percent of them empty, and 4,046 people.", ALLOWED) == []


def test_rejects_changed_or_invented_figures():
    assert unmatched("It costs $1.4 million and 12% are empty.", ALLOWED) == ["1.4 million", "12 %"]
    assert unmatched("About 1735% rose.", ALLOWED) == ["1735 %"]


def test_drops_only_the_wrong_sentence():
    assert drop_unmatched("There are 1,735 homes. About 99 are new. Few are empty.", ALLOWED) == "There are 1,735 homes. Few are empty."
