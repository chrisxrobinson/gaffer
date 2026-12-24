"""The planner on short horizons, its chip schedules, and the rule check. Full-size plans are checked in evals/check.py."""

from dataclasses import replace
from datetime import datetime

import pytest
from conftest import RULES, saved

from gaffer import chips as C
from gaffer import plan as P
from gaffer import rules as R
from gaffer import solve as V
from gaffer.check import broken_rules
from gaffer.clubs import clubs
from gaffer.points import project
from gaffer.state import UserError, inputs_from, team_from


@pytest.fixture(scope="module")
def world():
    s = saved("d")
    inputs = inputs_from(s)
    return inputs, project(inputs, 4), team_from(s)  # no transfers are planned in the last two weeks


# --- The solver


def test_a_plan_is_legal_and_beats_doing_nothing(world):
    steps = V.solve(*world)
    assert broken_rules(steps, world[0], world[2]) == []
    assert steps[0]["transfers"] and V.score(steps, *world) > V.score(V.hold(*world), *world)


def test_the_managers_limits_hold(world):
    inputs, proj, team = world
    free = V.solve(*world)
    sold, bought = free[0]["transfers"][0]["out"], free[0]["transfers"][0]["in"]
    steps = V.solve(*world, limits=V.Limits(keep=(sold,), avoid=(bought,), max_hits=0))
    moves = [t for s in steps for t in s["transfers"]]
    assert sold not in [t["out"] for t in moves] and bought not in [t["in"] for t in moves]
    assert all(state["hits"] == 0 for state in V.follow(steps, inputs, team))


@pytest.mark.parametrize("chip", ["wildcard", "freehit", "bboost", "3xc"])
def test_every_chip_can_be_planned(world, chip):
    inputs, proj, team = world
    team = replace(team, chips_used=[])
    steps = V.solve(inputs, proj, team, chips={6: chip})
    states = V.follow(steps, inputs, team)
    assert steps[0]["chip"] == chip and broken_rules(steps, inputs, team) == [] and (states[0]["hits"] == 0 or chip in ("bboost", "3xc"))
    if chip == "freehit":
        assert states[1]["start"] == team.squad
    assert V.score(steps, inputs, proj, team) > V.score(V.solve(*world), *world)


def test_an_alternative_has_a_different_starter(world):
    best = V.solve(*world)[0]
    assert set(V.solve(*world, unlike=best)[0]["xi"]) != set(best["xi"])


def test_a_solve_cut_short_is_never_a_result(world):
    with pytest.raises(V.Unsolved):
        V.solve(*world, limit=1e-6)


# --- Chip schedules


def chip(name, first, last):
    return R.ChipState(name, 1 if last <= 19 else 2, first, last, None, True)


def schedules(names, gws, gains, last=19):
    return C.schedules({None: 0.0}, [chip(n, 2, last) for n in names], {}, gws, lambda base, name, gw: gains[name][gws.index(gw)])


def test_chips_that_are_about_to_expire_each_get_their_own_week():
    best = schedules(["bboost", "3xc", "freehit"], [17, 18, 19], {"bboost": [9, 8, 1], "3xc": [9, 2, 2], "freehit": [3, 9, 8]})[0]
    assert best.by_week == {17: "3xc", 18: "bboost", 19: "freehit"} and best.value == 25


def test_the_least_useful_chip_is_dropped_when_weeks_run_out():
    best = schedules(["bboost", "3xc", "freehit"], [18, 19], {"bboost": [9, 8], "3xc": [2, 2], "freehit": [7, 7]})[0]
    assert set(best.by_week.values()) == {"bboost", "freehit"}


def test_a_chip_is_held_unless_this_is_a_good_week_for_it():
    worth = C.held_value(["bboost"], 12)
    poor, good = ([worth + d] * 6 for d in (-1, 1))
    assert schedules(["bboost"], list(range(6, 12)), {"bboost": poor})[0].chips == ()
    assert schedules(["bboost"], list(range(6, 12)), {"bboost": good})[0].chips != ()


def test_no_free_hits_in_consecutive_weeks():
    chips = [chip("freehit", 2, 19), chip("freehit", 20, 38)]
    ranked = C.schedules({None: 0.0}, chips, {}, [19, 20], lambda *_: 50.0)
    assert all(len(s.chips) < 2 for s in ranked)


def test_held_chips_lose_their_value_towards_the_end_of_each_half():
    for names in (["bboost"], ["bboost", "freehit", "wildcard", "3xc"]):
        for weeks in (range(1, 20), range(20, 39)):
            values = [C.held_value(names, g) for g in weeks]
            assert values == sorted(values, reverse=True) and values[-1] < values[0]
    assert C.held_value(["bboost"], 39) == C.held_value([], 10) == 0


# --- The rule check


@pytest.mark.parametrize("change, words", [
    (lambda s: s.update(captain=s["bench"][1]), "captain and vice-captain"),
    (lambda s: s.update(xi=s["xi"][:-1] + [s["bench"][0]], bench=[s["xi"][-1], *s["bench"][1:]]), "GKP in the XI"),
    (lambda s: s.update(bench=s["bench"][::-1]), "reserve goalkeeper"),
    (lambda s: s.update(xi=[*s["xi"][:-1], 99999]), "aren't the squad"),
    (lambda s: s.update(transfers=[{"out": 99999, "in": s["xi"][0]}]), "isn't possible"),
    (lambda s: s.update(gw=9), "has gameweek 9"),
])
def test_broken_plans_are_caught(world, change, words):
    inputs, proj, team = world
    inputs.players.setdefault(99999, inputs.players[team.squad[0]])
    steps = V.hold(*world)
    assert broken_rules(steps, inputs, team) == []
    change(steps[0])
    assert any(words in problem for problem in broken_rules(steps, inputs, team))
    del inputs.players[99999]


# --- The command


BEFORE = datetime(2026, 10, 1)


def test_when_nothing_can_be_solved_the_answer_says_so(monkeypatch):
    def never(*_, **__):
        raise V.Unsolved("Time limit reached")

    monkeypatch.setattr(P, "solve", never)
    monkeypatch.setattr(P, "ProcessPoolExecutor", Inline)
    answer = P.plan({"snapshot": saved("d")}, now=BEFORE)
    [only] = answer["plans"]
    assert not only["solved"] and all(w["transfers"] == [] for w in only["weeks"]) and "ran out of time" in answer["notes"][-1]


class Inline:
    """A process pool that runs in this process."""

    def __init__(self, _): ...
    def __enter__(self): return self
    def __exit__(self, *_): ...

    def submit(self, task):
        class Done:
            result = staticmethod(task)
        return Done


def test_old_data_in_the_last_hour_means_no_transfers():
    s = saved("d") | {"stale": "the game is being updated", "fetched_at": "2026-10-10T07:30:00+00:00"}
    answer = P.plan({"snapshot": s}, now=datetime(2026, 10, 10, 9, 30))
    assert [w["transfers"] for p in answer["plans"] for w in p["weeks"]] == [[]] * 6 and "no transfers are suggested" in answer["notes"][-1]


@pytest.mark.parametrize("ask, words", [
    ({"play": [{"chip": "wildcard", "gameweek": 20}]}, "Plans cover gameweeks 6 to 11"),
    ({"play": [{"chip": "wildcard"}, {"chip": "freehit"}]}, "already there"),
    ({"minutes": [{"player": "Nobody", "minutes": 0}]}, "no player called Nobody"),
])
def test_requests_that_cannot_be_met(ask, words):
    with pytest.raises(UserError, match=words):
        P.plan({"snapshot": saved("d"), **ask}, now=BEFORE)


def test_looking_players_up():
    named = P.players({"snapshot": saved("d"), "names": ["Haaland"]})["players"][0]
    assert named["name"] == "Haaland" and len(named["points"]) == 6 and named["parts"]["goals"] > 1
    cheap = P.players({"snapshot": saved("d"), "position": "DEF", "max_price": 4.5})["players"]
    assert len(cheap) == 10 and all(p["position"] == "DEF" and p["price"] <= 45 for p in cheap)
    assert RULES.max_free_transfers == 5


# --- News


def test_the_managers_minutes_replace_the_news_and_ignored_news_does_not_count():
    bootstrap = saved()["bootstrap"]
    news = [{"player": 1, "gameweek": 7, "minutes": 0}, {"player": 4, "gameweek": 7, "minutes": 20}, {"player": 5, "gameweek": 8, "minutes": 10}]
    asked = {"news": news, "minutes": [{"player": 4, "minutes": 60}], "ignore_news": ["5"]}
    assert P.overrides(asked, bootstrap) == {1: {7: 0.0}, 4: {None: 60.0}}


def test_clubs_lists_the_regulars_of_each_named_players_club():
    s = saved()
    player = next(e for e in s["bootstrap"]["elements"] if e["status"] == "a" and e["minutes"] == 450)
    player |= {"status": "i", "chance_of_playing_next_round": 0, "news": "Knee injury"}
    out = clubs({"snapshot": s, "names": [str(player["id"])]})
    (club,) = out["clubs"]
    found = next(p for p in club["players"] if p["id"] == player["id"])
    assert out["gameweek"] == 6 and len(club["players"]) >= 11 and len({m["gameweek"] for m in club["matches"]}) >= 5
    assert found["fit"] > 60 and found["minutes"][6] == 0 < found["minutes"][8] < found["fit"] and found["flag"] == "Knee injury"
