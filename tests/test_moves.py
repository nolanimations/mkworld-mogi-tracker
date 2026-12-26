import copy
import random

import pytest

from mogi_tracker import teams
from mogi_tracker.session import POINTS_PER_RACE, TABLE_11P, Session

TABLE = {12: [15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1],
         24: [15, 12, 10, 9, 9, 8, 8, 7, 7, 6, 6, 6, 5, 5, 5, 4, 4, 4, 3, 3, 3, 2, 2, 1]}
WHO = ("Mario Luigi Peach Yoshi Toad Wario Koopa Boo Daisy Rosa Birdo Kamek Lewis Conkdor Fino Spooka Aska Benji Grum "
       "Skill Josh Emil Puseio Alann Tredz Nox Vega Rune Jinx Kiwi Zed Milo Otto Piper Quill Sable").split()


def board(totals):
    return [{"full_name": n, "white_score": t, "green_score": 0} for n, t in sorted(totals.items(), key=lambda x: -x[1])]


def race(totals, order=None, lobby=12):
    order = order or list(totals)
    return {n: totals[n] + pts for n, pts in zip(order, TABLE[lobby])}


def room(tags, size, lobby=12):
    return {f"{tags[i // size]} {n}": 0 for i, n in enumerate(WHO[:lobby])}


def by_team(s):
    return {r["key"]: sorted(m["name"] for m in r["members"]) for r in s.standings()}


def seat(s, name):
    return next(pl["id"] for pl in s.places if pl["name"] == name)


def move(s, name, team):
    return s.move_player(seat(s, name), team, name)


def totals(s):
    return {r["key"]: r["total"] for r in s.standings()}


@pytest.fixture
def shared():
    """3v3 with two teams on the tag A"""
    s = Session(12, "3v3")
    s.t = race(room("AABC", 3))
    s.apply_capture(board(s.t))
    return s


def test_a_moved_player_takes_their_points_along_and_stays(shared):
    s = shared
    before = totals(s)
    name = by_team(s)["A"][0]
    points = s.t[name]
    assert move(s, name, "A2")
    assert totals(s)["A"] == before["A"] - points and totals(s)["A2"] == before["A2"] + points
    assert {r["key"]: r.get("seats") for r in s.standings()} == {"A": "2/3", "A2": "4/3", "B": None, "C": None}
    for _ in range(4):
        s.t = race(s.t, random.sample(list(s.t), 12))
        s.apply_capture(board(s.t))
        assert name in by_team(s)["A2"]
        assert all(r["total"] == sum(m["mogi"] for m in r["members"]) for r in s.standings())


def test_the_gain_of_the_last_race_moves_along(shared):
    s = shared
    first, s.t = s.t, race(s.t, list(s.t)[::-1])
    s.apply_capture(board(s.t))
    name = by_team(s)["A"][0]
    move(s, name, "A2")
    gains = {n: s.t[n] - first[n] for n in s.t}
    for r in s.standings():
        assert r["gain"] == sum(gains[m["name"]] for m in r["members"])


def test_undo_takes_back_the_move_and_automatic_works_after_later_captures(shared):
    s = shared
    before, name = by_team(s), by_team(s)["A"][0]
    move(s, name, "A2")
    assert s.undo_label() == f"moving {name}"
    s.undo()
    assert by_team(s) == before and not any("seats" in r for r in s.standings())
    move(s, name, "A2")
    s.t = race(s.t)
    s.apply_capture(board(s.t))
    assert s.move_player(seat(s, name), None)
    assert by_team(s) == before and not any(pl.get("pin") for pl in s.places)
    s.undo()
    assert name in by_team(s)["A2"]


def test_dragging_a_player_back_leaves_nothing_behind(shared):
    s = shared
    before, name = copy.deepcopy(s.places), by_team(s)["A"][0]
    move(s, name, "A2")
    move(s, name, "A")
    assert [{k: v for k, v in pl.items() if k not in ("in", "auto_in")} for pl in s.places] == before


def test_moves_last_through_a_new_room_and_take_banked_points_along(shared):
    s = shared
    name, other = by_team(s)["A"][0], by_team(s)["A2"][0]
    s.bank_all()
    s.t = race({n: 0 for n in s.t}, list(s.t)[::-1])
    s.apply_capture(board(s.t))
    move(s, name, "A2"), move(s, other, "A")
    assert all(r["total"] == sum(m["mogi"] for m in r["members"]) for r in s.standings())
    teams_now = by_team(s)
    s.bank_all()
    s.t = race({n: 0 for n in s.t}, random.Random(3).sample(list(s.t), 12))
    s.apply_capture(board(s.t))
    assert by_team(s) == teams_now
    assert all(r["total"] == sum(m["mogi"] for m in r["members"]) for r in s.standings())


def test_a_team_without_players_stays_until_others_are_moved_in(shared):
    s = shared
    mine, others = by_team(s)["A"], by_team(s)["A2"]
    for name in mine:
        assert move(s, name, "A2")
    row = next(r for r in s.standings() if r["key"] == "A")
    assert (row["seats"], row["total"], row["members"], row["rank"]) == ("0/3", 0, [], 4)
    s.indivs(), s.clipboard_text("", False)
    for name in others:
        assert move(s, name, "A")
    assert by_team(s)["A"] == others and by_team(s)["A2"] == mine
    assert not any("seats" in r for r in s.standings())


def test_manual_points_stay_with_the_team(shared):
    s = shared
    s.adjust("A2", 20)
    before = totals(s)
    name = by_team(s)["A2"][0]
    move(s, name, "A")
    assert totals(s)["A2"] == before["A2"] - s.t[name]


def test_a_sub_inherits_the_team(shared):
    s = shared
    name = by_team(s)["A"][0]
    move(s, name, "A2")
    t = race(s.t, random.Random(1).sample(list(s.t), 12))
    t["Zz Newcomer"] = t.pop(name) - s.t.pop(name)
    s.apply_capture(board(t))
    assert "Zz Newcomer" in by_team(s)["A2"]


def test_format_change_and_new_mogi_clear_the_moves(shared):
    s = shared
    fresh = copy.deepcopy(s)
    move(s, by_team(s)["A"][0], "A2")
    s.set_format("6v6"), fresh.set_format("6v6")
    assert by_team(s) == by_team(fresh) and not any(pl.get("pin") for pl in s.places)
    s.undo()
    assert any(pl.get("pin") for pl in s.places)
    s.reset()
    assert not s.places and not s.old_room


def test_moves_that_make_no_sense_do_nothing(shared):
    s = shared
    name = by_team(s)["A"][0]
    n = len(s._undo)
    assert not s.move_player(999, "B") and not move(s, name, "A") and not move(s, name, "Q")
    assert not s.move_player(seat(s, name), "B", "Someone Else") and not s.move_player(seat(s, name), None)
    ffa = Session(12, "FFA")
    ffa.apply_capture(board(s.t))
    assert not ffa.move_player(1, ffa.standings()[1]["key"])
    assert len(s._undo) == n and s.snapshot()["movable"] and not ffa.snapshot()["movable"]


def test_handing_back_the_last_of_all_moved_players_is_automatic_again():
    s = Session(12, "2v2")
    t = room("ABCDEF", 2)
    for _ in range(2):
        t = race(t, list(t)[::-1])
        s.apply_capture(board(t))
    before = clean(s)
    where = {pl["name"]: pl["team"] for pl in s.places}
    for name, team in where.items():
        assert move(s, name, "ABCDEF"["ABCDEF".index(team) - 1])
    for name in where:
        assert s.move_player(seat(s, name), None)
    assert clean(s) == before


def test_the_open_spot_of_an_11_player_start_stays():
    s = Session(12, "6v6")
    names = list(room("AB", 6))[:11]
    s.apply_capture(board({n: p for n, p in zip(names, TABLE_11P)}))
    spot = next(pl for pl in s.places if pl.get("open"))
    assert not s.move_player(spot["id"], "A")
    assert move(s, names[0], "B")
    assert {r["key"]: r["seats"] for r in s.standings()} == {"A": "5/6", "B": "7/6"}


def test_a_mogi_saved_by_an_older_version_can_be_moved_in(shared):
    s = shared
    s.bank_all()
    s.apply_capture(board(race({n: 0 for n in s.t})))
    for pl in s.places:
        for k in ("in", "auto_in", "prev"):
            pl.pop(k)
    name = by_team(s)["A"][0]
    assert move(s, name, "A2")
    assert all(r["total"] == sum(m["mogi"] for m in r["members"]) for r in s.standings())


def test_a_reopened_room_saved_by_an_older_version_does_not_crash(shared):
    s = shared
    for _ in range(3):
        s.t = race(s.t)
        s.apply_capture(board(s.t))
    s.apply_capture(board(race({n: 0 for n in s.t})))
    assert s.room_before
    for d in s.places + s.room_before:
        for k in ("in", "auto_in", "prev", "id", "now", "auto") if "names" in d and "points" in d else ("in", "auto_in", "prev"):
            d.pop(k, None)
    name = by_team(s)["A"][0]
    assert move(s, name, "A2") and s.move_player(seat(s, name), None)
    s.apply_suggestion("room")
    assert move(s, name, "A2")
    s.bank_all()


def clean(s):
    skip = ("text", "button", "done")
    drop_zero = lambda d: {k: v for k, v in (d or {}).items() if v}   # noqa E731
    return {"rows": s.standings(), "indivs": s.indivs(), "bank": drop_zero(s.bank), "banked": drop_zero(s.banked),
            "before": drop_zero(s.prev_totals), "race": s.race_info(), "ranks": s.prev_ranks,
            "places": [{k: v for k, v in pl.items() if k not in ("in", "auto_in")} for pl in s.places],
            "earlier": [drop_zero(s._where(pl)) for pl in s.places],
            "old": [(o["names"][0], o["points"], o["team"], drop_zero(o["in"])) for o in s.old_room + s.room_before],
            "suggestions": [{**{k: v for k, v in x.items() if k not in skip}, "adds": sorted(
                str({k: v for k, v in a.items() if k != "team" or "place" not in a}) for a in x["adds"])}
                            for x in s.suggestions]}


@pytest.mark.parametrize("seed", range(12))
def test_automatic_teams_go_on_as_if_nobody_was_moved(seed):
    rnd = random.Random(seed)
    lobby, fmt = rnd.choice([(12, "2v2"), (12, "3v3"), (12, "6v6"), (24, "2v2"), (24, "4v4"), (24, "6v6")])
    size = teams.TEAM_SIZES[fmt]
    plain, moved = Session(lobby, fmt), Session(lobby, fmt)
    both = (plain, moved)
    t = room(("AA" if rnd.random() < 0.6 else "AZ") + "BCDEFGHIJKL", size, lobby)
    spare = [n for n in WHO if not any(n in name for name in t)]
    checked = 0
    for step in range(14):
        what = rnd.random()
        if step and what < 0.12:
            gone = rnd.choice(list(t))
            t.pop(gone)
            t[rnd.choice(spare) + str(step)] = 0
        elif step and what < 0.24:
            t[rnd.choice(list(t))] = 0
        elif step and what < 0.36:
            for s in both:
                s.bank_all()
            t = dict.fromkeys(t, 0)
        elif step and what < 0.46:
            t = dict.fromkeys(t, 0)
        t = race(t, rnd.sample(list(t), lobby), lobby)
        for s in both:
            s.apply_capture(board(t))
        for i in [x["id"] for x in plain.suggestions if x["button"]]:
            if rnd.random() < 0.6:
                for s in both:
                    s.apply_suggestion(i)
        for _ in range(rnd.choice((0, 0, 1, 2, 4))):
            pl = rnd.choice(moved.places)
            total = moved.grand_total()
            moved.move_player(pl["id"], rnd.choice(moved.standings())["key"])
            assert moved.grand_total() == total == plain.grand_total()
        back = copy.deepcopy(moved)
        left = [pl["id"] for pl in back.places if (pl.get("pin") or {}).get("moved")]
        for i in left:
            back.move_player(i, None)
        if not back._pinned():
            checked += bool(left)
            assert clean(back) == clean(plain), (seed, step)
        if rnd.random() < 0.15:
            before, state = clean(moved), copy.deepcopy(moved)
            if moved.move_player(moved.places[0]["id"], moved.standings()[-1]["key"]):
                moved.undo()
                plain._push_undo("the same"), plain.undo()      # should copy session
            assert clean(moved) == before == clean(state)
    assert POINTS_PER_RACE[lobby] == sum(TABLE[lobby])
