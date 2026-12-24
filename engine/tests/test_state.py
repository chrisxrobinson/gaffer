"""What FPL doesn't publish, worked out from what it does: free transfers, selling prices and money."""

import pytest
from conftest import RULES, load, saved

from gaffer import rules as R
from gaffer.state import UserError, find_player, free_transfers, inputs_from, team_from


def week(gw, made=0, cost=0):
    return {"event": gw, "event_transfers": made, "event_transfers_cost": cost}


@pytest.mark.parametrize("weeks, chips, free", [
    ([week(g) for g in range(1, 9)], [], 5),
    ([week(1), week(2), week(3, 3, 4), week(4, 1), week(5)], [], 2),
    ([week(g) for g in range(1, 6)], [{"name": "wildcard", "event": 3}, {"name": "freehit", "event": 5}], 3),
    ([week(1), week(4)], [], 4),  # weeks missing from the history still earn a transfer
    ([], [], 1),
])
def test_free_transfers(weeks, chips, free):
    assert free_transfers(weeks, chips, RULES) == (free, [])


def test_a_week_that_cost_points_corrects_the_count():
    free, notes = free_transfers([week(1), week(2), week(3, 4, 4)], [], RULES)
    assert free == 1 and "3 free, not 2" in notes[0]


def test_every_hit_in_fifty_real_histories_is_explained():
    histories = load("histories.json.gz")
    assert len(histories) == 50 and any(w["event_transfers_cost"] for h in histories for w in h["gws"])
    for h in histories:
        chips = [{"name": w["chip"], "event": w["event"]} for w in h["gws"] if w["chip"]]
        assert free_transfers(h["gws"], chips, RULES)[1] == []


def test_what_an_owner_read_in_the_app():
    for account in load("accounts.json.gz").values():
        team, owner = team_from(account["snapshot"]), account["owner"]
        assert team.free_transfers == owner["free_transfers"]
        assert {str(p): price for p, price in team.sell.items()} == owner["selling_prices"]


def test_the_squad_and_money_go_back_after_a_free_hit():
    s = saved("a")
    team, before = team_from(s), s["picks_before_free_hit"]
    assert s["picks"]["active_chip"] == "freehit"
    assert team.squad == [p["element"] for p in before["picks"]] and team.bank == before["entry_history"]["bank"]


def test_prices_are_unknown_for_a_team_made_late():
    s = saved("d")
    s["entry"]["started_event"], s["transfers"] = 3, []
    team = team_from(s)
    now = {e["id"]: e["now_cost"] for e in s["bootstrap"]["elements"]}
    assert team.sell == {p: now[p] for p in team.squad} and "started late" in team.notes[0]


# --- What the manager can correct


def swap(s):
    """The first defender in the squad and the cheapest one outside it."""
    team, elements = team_from(s), {e["id"]: e for e in s["bootstrap"]["elements"]}
    out = next(p for p in team.squad if elements[p]["element_type"] == 2)
    into = min((e for e in elements.values() if e["element_type"] == 2 and e["id"] not in team.squad), key=lambda e: e["now_cost"])
    return team, out, into


def test_transfers_already_made():
    s = saved("d")
    before, out, into = swap(s)
    after = team_from(s, made=[{"out": out, "in": into["id"]}])
    assert into["id"] in after.squad and out not in after.squad
    assert after.bank == before.bank + before.sell[out] - into["now_cost"]
    assert after.free_transfers == before.free_transfers - 1
    assert team_from(s, made=[{"out": out, "in": into["id"]}], left=4).free_transfers == 4


@pytest.mark.parametrize("change, words", [
    ({"left": 6}, "0 to 5 free transfers"),
    ({"made": [{"out": "Nobody", "in": "Haaland"}]}, "no player called Nobody"),
    ({"made": [{"out": 99999, "in": "Haaland"}]}, "no player with id 99999"),
])
def test_corrections_that_cannot_be_right(change, words):
    with pytest.raises(UserError, match=words):
        team_from(saved("d"), **change)


def test_names_ignore_accents_and_capitals_and_say_when_they_are_unclear():
    b = {"teams": [{"id": 1, "short_name": "ARS"}, {"id": 2, "short_name": "MUN"}], "elements": [
        {"id": 1, "web_name": "Ødegaard", "first_name": "Martin", "second_name": "Ødegaard", "team": 1},
        {"id": 2, "web_name": "João Pedro", "first_name": "João Pedro", "second_name": "Junqueira", "team": 1},
        {"id": 3, "web_name": "Fernandes", "first_name": "Bruno", "second_name": "Fernandes", "team": 2},
        {"id": 4, "web_name": "Fernandes", "first_name": "Mateus", "second_name": "Fernandes", "team": 1}]}
    assert find_player("joao pedro", b) == 2 and find_player("Odegaard", b) == 1 and find_player("4", b) == 4 and find_player("mateus fernandes", b) == 4
    assert find_player("Fernandes", b, squad=[3]) == 3
    with pytest.raises(UserError, match=r"Fernandes of MUN \(id 3\), Fernandes of ARS \(id 4\)"):
        find_player("Fernandes", b)


def test_a_teams_first_week_has_nothing_to_plan_from():
    with pytest.raises(UserError, match="no squad"):
        team_from({**saved(), "picks": None})


def test_inputs_use_only_finished_weeks():
    i = inputs_from(saved())
    assert i.next_gw == 6 and len(i.matches) == 50 and len(i.prev_matches) == 380
    assert all(p.totals["games"] == 5 and [w["gw"] for w in p.recent] == [1, 2, 3, 4, 5] for p in i.players.values())
    assert R.CHIP_NAMES == ("wildcard", "freehit", "bboost", "3xc")
