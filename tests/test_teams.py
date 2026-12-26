import random

from mogi_tracker import teams


def _tags(names, fmt, lobby):
    out = teams.group_teams_first_char_primary(
        [{"full_name": n, "white_score": 10, "green_score": 0} for n in names], fmt, lobby)
    return {o["name"]: o["team_identifier"] for o in out}


def test_shared_start_wins_over_shared_ending():
    names = ["Nolanimati", "Koberry", "Qqq..", "Ko int", "W★RedFox", "Q Tae-oh", "Sakuberry", "curryOOF!", "curry",
             "N", "S4k1b3rry", "Wafflecone"]
    tags = _tags(names, "2v2", 12)
    assert tags["Sakuberry"] == tags["S4k1b3rry"] == "S"
    assert tags["Koberry"] == tags["Ko int"] == "KO"


def test_tag_at_the_end_still_works():
    assert teams.team_label_for_group([{"full_name": "AlexRKO"}, {"full_name": "BenRKO"}], "A") == "RKO"


def test_capital_i_read_as_lowercase_l_stays_with_its_team():
    names = ["Lantern", "メロメロ", "Moth", "l:·l 9000K", "メカニカル", "ゆきだるまのぼうし", "Mothra812", "I:·I Tirane",
             "L◇たまごやき", "ゆきだるま", "Goatman4000", "Goatwoman"]
    tags = _tags(names, "2v2", 12)
    assert tags["l:·l 9000K"] == tags["I:·I Tirane"] != tags["Lantern"] == tags["L◇たまごやき"]


def test_rebalance_moves_the_player_that_fits_the_short_team():
    p = lambda n: {"full_name": n}
    grouping = {"L": [p("Lantern"), p("Xl:·l 9000K"), p("L◇たまごやき")], "I": [p("I:·I Tirane")], "W": [p("Moth"), p("Mothra")]}
    out = teams.rebalance(grouping, 2)
    assert sorted(m["full_name"] for m in out["I"]) == ["I:·I Tirane", "Xl:·l 9000K"]
    assert teams.rebalance({"L": [p("Lumi"), p("Lumo"), p("Lami")], "B": [p("Bob")]}, 2)["B"] == [p("Bob")]   # no better fit


def _teams_of(names, fmt, lobby=12):
    grouped = {}
    for p in teams.group_teams_first_char_primary(
            [{"full_name": n, "white_score": 0, "green_score": 0} for n in names], team_format=fmt, lobby_size=lobby):
        grouped.setdefault(p["team_identifier"], set()).add(p["name"])
    return grouped


def test_two_teams_with_one_tag_leave_the_other_teams_alone():
    names = ["A Mario", "A Luigi", "A Peach", "A Yoshi", "A Toad", "A Wario",
             "B Koopa", "B Rosario", "B Daisy", "C Boo", "C Hario", "C Kamek"]
    first = _teams_of(names, "3v3")
    assert {"B Koopa", "B Rosario", "B Daisy"} in first.values() and {"C Boo", "C Hario", "C Kamek"} in first.values()
    assert sorted(map(len, first.values())) == [3, 3, 3, 3]
    for seed in range(20):
        assert _teams_of(random.Random(seed).sample(names, 12), "3v3") == first


def test_teams_that_share_a_first_letter_are_split_by_the_rest_of_their_tag():
    grouped = _teams_of(["AB Mario", "AC Peach", "AB Luigi", "AC Toad", "AB Yoshi", "AC Wario",
                         "D Koopa", "D Rosa", "D Daisy", "E Boo", "E Birdo", "E Kamek"], "3v3")
    assert {"AB Mario", "AB Luigi", "AB Yoshi"} in grouped.values() and {"AC Peach", "AC Toad", "AC Wario"} in grouped.values()
