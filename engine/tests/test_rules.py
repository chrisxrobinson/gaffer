"""FPL's rules, checked against real matches, real substitutions and real managers' histories."""

from collections import Counter

import pytest
from conftest import RULES, load, saved
from hypothesis import given
from hypothesis import strategies as st

from gaffer import rules as R

GK, DEF, MID, FWD = 1, 2, 3, 4


# --- Scoring


def scoring(season):
    config = load(f"scoring-{season}.json")
    return R.Scoring(config["scoring"], {t["id"]: t["singular_name_short"] for t in config["element_types"]})


def test_every_player_and_source_of_points_in_2026_27():
    s, rows = scoring("2026-27"), load("golden-2026-27.jsonl.gz")
    assert len(rows) > 3000
    for r in rows:
        got = Counter()
        for fixture in r["fixtures"]:
            got.update(s.points(fixture, r["element_type"]))
        assert {k: v for k, v in got.items() if v} == r["explain_points"], r
        assert sum(got.values()) == r["total_points"], r


def test_every_player_in_every_match_of_2025_26():
    s, rows = scoring("2025-26"), load("golden-2025-26.csv.gz")
    assert len(rows) == 29757
    kinds = {"GK": GK, "GKP": GK, "DEF": DEF, "MID": MID, "FWD": FWD}
    wrong = [r for r in rows if s.total({k: int(r[k]) for k in R.SCORING_STATS}, kinds[r["position"]]) != int(r["total_points"])]
    assert wrong == []


@pytest.mark.parametrize("kind, stats, points", [
    (MID, {"minutes": 0}, 0),
    (MID, {"minutes": 59}, 1),
    (MID, {"minutes": 60}, 2),
    (GK, {"minutes": 90, "goals_scored": 1}, 12),
    (DEF, {"minutes": 90, "goals_conceded": 3}, 1),
    (MID, {"minutes": 90, "goals_conceded": 4}, 2),
    (GK, {"minutes": 90, "saves": 5}, 3),
    (DEF, {"minutes": 90, "defensive_contribution": 9}, 2),
    (DEF, {"minutes": 90, "defensive_contribution": 25}, 4),
    (MID, {"minutes": 90, "defensive_contribution": 11}, 2),
    (FWD, {"minutes": 90, "defensive_contribution": 12}, 4),
    (GK, {"minutes": 90, "defensive_contribution": 30}, 2),
])
def test_scoring_thresholds(kind, stats, points):
    assert scoring("2026-27").total(stats, kind) == points


def test_scoring_values_come_from_fpl():
    config = load("scoring-2026-27.json")
    changed = R.Scoring({**config["scoring"], "long_play": 3}, {MID: "MID"})
    assert changed.total({"minutes": 90}, MID) == 3


# --- Squads


SLOTS = [GK] * 2 + [DEF] * 5 + [MID] * 5 + [FWD] * 3
SQUAD = list(range(1, 16))


def pool(clubs):
    return {p: R.Player(p, club, kind) for p, club, kind in zip(SQUAD, clubs, SLOTS)}


POOL = pool([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 1, 1]) | {99: R.Player(99, 1, DEF)}
codes = lambda violations: {v.code for v in violations}


@pytest.mark.parametrize("squad, broken", [
    (SQUAD, set()),
    (SQUAD[:14], {"SQUAD_SIZE", "POSITION_QUOTA"}),
    ([99 if p == 3 else p for p in SQUAD], {"CLUB_LIMIT"}),
    ([4 if p == 3 else p for p in SQUAD], {"DUPLICATE_PLAYER"}),
    ([12345 if p == 3 else p for p in SQUAD], {"UNKNOWN_PLAYER", "POSITION_QUOTA"}),
])
def test_squads(squad, broken):
    assert codes(R.check_squad(squad, POOL, RULES)) == broken


def test_budget():
    assert codes(R.check_squad(SQUAD, POOL, RULES, cost=1001, budget=1000)) == {"OVER_BUDGET"}


def test_a_fourth_player_from_a_club_is_fine_if_he_moved_there_but_not_if_he_was_bought():
    four = pool([1, 1, 1, 1, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
    assert R.check_squad(SQUAD, four, RULES, before=SQUAD) == []
    assert codes(R.check_squad(SQUAD, four, RULES, before=[p for p in SQUAD if p != 4])) == {"CLUB_LIMIT"}


@given(st.lists(st.integers(1, 20), min_size=15, max_size=15), st.integers(800, 1200), st.integers(800, 1200))
def test_a_squad_passes_exactly_when_its_clubs_and_cost_do(clubs, cost, budget):
    legal = max(Counter(clubs).values()) <= 3 and cost <= budget
    assert (R.check_squad(SQUAD, pool(clubs), RULES, cost=cost, budget=budget) == []) is legal


# --- Line-ups


@pytest.mark.parametrize("shape, legal", [
    ((1, 3, 5, 2), True), ((1, 5, 2, 3), True), ((1, 4, 5, 1), True), ((1, 2, 5, 3), False), ((1, 5, 5, 0), False), ((2, 3, 4, 2), False), ((1, 3, 4, 2), False),
])
def test_formations(shape, legal):
    assert R.valid_formation([kind for kind, n in zip((GK, DEF, MID, FWD), shape) for _ in range(n)], RULES) is legal


def test_every_real_automatic_substitution():
    """250 real line-ups, which made more than 20 substitutions between them."""
    records = load("autosubs.json.gz")
    assert sum(len(r["subs"]) for r in records) > 20
    for r in records:
        picks = [R.Pick(n, n + 1, kind) for n, kind in enumerate(r["types"])]
        assert [list(s) for s in R.automatic_subs(picks, lambda p: r["played"][p], RULES)] == r["subs"], r  # noqa: B023


XI, BENCH = list(range(1, 12)), [12, 13, 14, 15]
KIND = dict(zip(XI + BENCH, [GK, *[DEF] * 4, *[MID] * 4, *[FWD] * 2, GK, DEF, MID, FWD]))
POINTS = {**{p: p for p in XI}, 12: 20, 13: 3, 14: 4, 15: 5}  # the eleven make 66


@pytest.mark.parametrize("absent, chip, hits, total", [
    ((), None, 0, 66 + 10),
    ((), None, 8, 66 + 10 - 8),
    ((3,), None, 0, 66 - 3 + 3 + 10),  # the first substitute comes on
    ((1,), None, 0, 66 - 1 + 20 + 10),  # only a goalkeeper replaces a goalkeeper
    ((10,), None, 0, 66 - 10 + 3 + 11),  # the vice-captain takes over
    ((10, 11), None, 0, 66 - 21 + 3 + 5 + 0),  # nobody has the armband, and one forward must play
    ((), "bboost", 0, 66 + 32 + 10),
    ((3,), "bboost", 0, 66 - 3 + 32 + 10),  # the bench isn't counted twice
    ((), "3xc", 0, 66 + 20),
    ((10,), "3xc", 0, 66 - 10 + 3 + 22),
])
def test_a_gameweeks_points(absent, chip, hits, total):
    points = {p: 0 if p in absent else n for p, n in POINTS.items()}
    assert R.lineup_points(XI, BENCH, 10, 11, chip, points, lambda p: p not in absent, KIND, RULES, hits)["points"] == total


# --- Transfers and prices


@pytest.mark.parametrize("free, made, chip, cost, left", [
    (1, 0, None, 0, 2), (1, 1, None, 0, 1), (1, 3, None, 8, 1), (5, 0, None, 0, 5), (5, 5, None, 0, 1), (5, 6, None, 4, 1), (3, 2, None, 0, 2), (0, 1, None, 4, 1),
    (2, 10, "wildcard", 0, 2), (4, 10, "freehit", 0, 4), (2, 3, "bboost", 4, 1), (2, 3, "3xc", 4, 1),
])
def test_free_transfers(free, made, chip, cost, left):
    assert R.hit_cost(free, made, chip, RULES) == cost
    assert R.next_free_transfers(free, made, chip, RULES) == left


def test_the_limit_on_free_transfers_comes_from_fpl():
    bootstrap = saved()["bootstrap"]
    bootstrap["game_settings"]["max_extra_free_transfers"] = 3
    assert R.next_free_transfers(4, 0, None, R.Rules.from_bootstrap(bootstrap)) == 4


@pytest.mark.parametrize("paid, now, sale", [(50, 50, 50), (50, 51, 50), (50, 52, 51), (50, 55, 52), (50, 45, 45), (125, 131, 128)])
def test_selling_price(paid, now, sale):
    assert R.selling_price(paid, now, RULES) == sale


# --- Chips


@pytest.mark.parametrize("chips, gw, used, broken", [
    (["wildcard"], 1, [], {"CHIP_OUT_OF_WINDOW"}),
    (["bboost"], 1, [], set()),
    (["wildcard"], 19, [], set()),
    (["wildcard"], 20, [("wildcard", 5)], set()),
    (["wildcard"], 12, [("wildcard", 5)], {"CHIP_ALREADY_USED"}),
    (["wildcard", "bboost"], 8, [], {"CHIP_ONE_PER_GW"}),
    (["freehit"], 20, [("freehit", 19)], {"FH_CONSECUTIVE"}),
    (["freehit"], 21, [("freehit", 19)], set()),
])
def test_chip_rules(chips, gw, used, broken):
    assert codes(R.chip_violations(chips, gw, RULES, [{"name": n, "event": g} for n, g in used])) == broken


def test_matches_a_week():
    fixtures = [{"event": 30, "team_h": 1, "team_a": 3}, {"event": 30, "team_h": 4, "team_a": 1}, {"event": None, "team_h": 2, "team_a": 5}, {"event": 31, "team_h": 2, "team_a": 6}]
    assert R.fixture_counts(fixtures, 30, range(1, 6)) == {1: 2, 2: 0, 3: 1, 4: 1, 5: 0}
