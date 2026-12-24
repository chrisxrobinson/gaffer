"""Team strength, minutes and expected points."""

import math
from datetime import datetime, timedelta

import numpy as np
import pytest
from conftest import saved
from hypothesis import given, settings
from hypothesis import strategies as st

from gaffer import minutes as M
from gaffer import points as P
from gaffer import rules as R
from gaffer import strength as S
from gaffer.state import PlayerData, inputs_from

GK, DEF, MID, FWD = 1, 2, 3, 4
SCORING = R.Scoring({
    "long_play": 2, "short_play": 1, "goals_scored": {"GKP": 10, "DEF": 6, "MID": 5, "FWD": 4}, "assists": 3, "clean_sheets": {"GKP": 4, "DEF": 4, "MID": 1, "FWD": 0},
    "goals_conceded": {"GKP": -1, "DEF": -1, "MID": 0, "FWD": 0}, "saves": 1, "bonus": 1, "defensive_contribution": {"GKP": 0, "DEF": 2, "MID": 2, "FWD": 2}},
    {GK: "GKP", DEF: "DEF", MID: "MID", FWD: "FWD"})


# --- Strength


def test_odds_become_probabilities_without_the_bookmakers_margin():
    assert S.devig([2.0, 4.0, 4.0]) == pytest.approx([0.5, 0.25, 0.25])
    assert sum(S.devig([1.8, 3.6, 4.5])) == pytest.approx(1)
    with pytest.raises(ValueError):
        S.devig([1.0, 2.0])


def test_score_grid_against_poisson_by_hand():
    p = S.grid_probs(S.score_grid(1.5, 1.0, max_goals=15))
    assert p["home_clean_sheet"] == pytest.approx(math.exp(-1.0)) and p["away_clean_sheet"] == pytest.approx(math.exp(-1.5))
    assert p["over25"] == pytest.approx(1 - math.exp(-2.5) * (1 + 2.5 + 3.125))


@settings(max_examples=30, deadline=None)
@given(st.floats(0.3, 3.5), st.floats(0.3, 3.5))
def test_goals_can_be_recovered_from_a_markets_prices(home, away):
    p = S.grid_probs(S.score_grid(home, away, S.DEFAULT_RHO))
    assert S.lambdas_from_probs(p["home"], p["away"], p["over25"]) == pytest.approx((home, away), rel=2e-3)


START = datetime(2026, 1, 1)


def league(rounds):
    """Matches between four teams of known strength, A the best and D the worst."""
    dice, strength = np.random.default_rng(1), {"A": 0.4, "B": 0.1, "C": -0.1, "D": -0.4}
    pairs = [(h, a) for _ in range(rounds) for h in strength for a in strength if h != a]
    return [S.Match(START + timedelta(days=n), h, a, int(dice.poisson(math.exp(0.35 + strength[h] - strength[a]))), int(dice.poisson(math.exp(0.1 + strength[a] - strength[h]))))
            for n, (h, a) in enumerate(pairs)]


def test_the_fit_finds_the_better_teams_and_ignores_later_matches():
    matches = league(12)
    s = S.fit_dixon_coles(matches, START + timedelta(days=1000))
    ranked = sorted(s.attack, key=s.attack.get)
    assert (ranked[0], ranked[-1]) == ("D", "A") and s.home_adv > 0
    early = S.fit_dixon_coles(matches, matches[30].date)
    changed = matches[:30] + [S.Match(m.date, m.home, m.away, 9, 0) for m in matches[30:]]
    assert S.fit_dixon_coles(changed, matches[30].date).attack == early.attack


def test_promoted_teams_start_as_strong_as_the_ones_they_replace():
    matches, asof = league(10), START + timedelta(days=500)
    fitted, priors = S.fit_dixon_coles(matches, asof), S.newcomer_priors(matches, {"A", "B", "C", "NEW"}, asof)
    assert priors == {"NEW": pytest.approx((fitted.attack["D"], fitted.defence["D"]))}


def test_odds_count_for_the_next_week_only():
    fixtures = [{"id": 1, "event": 6, "team_h": 1, "team_a": 2}, {"id": 2, "event": 7, "team_h": 2, "team_a": 1}]
    odds = [{"home": "Arsenal", "away": "Tottenham", "odds": {"AvgH": 1.6, "AvgD": 4.2, "AvgA": 5.5, "Avg>2.5": 1.7, "Avg<2.5": 2.15}}]
    model, names = S.TeamStrength(), {1: "Arsenal", 2: "Spurs"}  # each source has its own names
    now, later = S.fixture_lambdas(fixtures, [6, 7], names, model, odds)
    assert (now.source, later.source) == ("odds+dixon_coles", "dixon_coles")
    assert now.lam_home > model.lambdas("arsenal", "spurs")[0]


# --- Minutes


def record(*weeks, kind=MID, price=60):
    """A player's (minutes, started) in each recent week."""
    recent = [{"gw": n + 1, "games": 1, "minutes": m, "starts": s} for n, (m, s) in enumerate(weeks)]
    return PlayerData(1, 1, kind, price, totals={"games": len(weeks), "starts": sum(s for _, s in weeks)}, recent=recent)


def test_starters_substitutes_and_recent_weeks():
    regular, sub = M.baseline(record(*[(90, 1)] * 6)), M.baseline(record((20, 0), (0, 0), (25, 0), (0, 0), (15, 0), (0, 0)))
    assert regular.p_start == M.MAX_P_START and regular.xmins > 80
    assert sub.p_start < 0.05 and 5 < sub.xmins < 15
    lost, won = M.baseline(record(*[(90, 1)] * 4, (0, 0), (0, 0))), M.baseline(record((0, 0), (0, 0), *[(90, 1)] * 4))
    assert lost.p_start < 0.5 < won.p_start


@pytest.mark.parametrize("status, chance, weeks_on, available", [
    ("a", None, 0, 1), ("d", 75, 0, 0.75), ("d", 50, 1, 0.75), ("d", 50, 2, 1), ("i", 0, 0, 0), ("i", 0, 2, 0.5), ("i", None, 0, 0),
    ("s", 0, 1, 0.5), ("s", 0, 2, 1), ("n", 0, 0, 0), ("n", 0, 1, 1), ("u", None, 5, 0),
])
def test_availability(status, chance, weeks_on, available):
    assert M.availability(status, chance, weeks_on) == pytest.approx(available)


@given(st.lists(st.tuples(st.integers(0, 90), st.integers(0, 1)), max_size=6), st.floats(0, 1), st.one_of(st.none(), st.floats(0, 120)))
def test_minutes_always_make_sense(weeks, available, given_minutes):
    m = M.expected_minutes(M.baseline(record(*weeks)), available, given_minutes)
    assert -1e-9 <= m.p60 <= m.p_start + 1e-9 <= m.p_play + 2e-9 <= 1 + 3e-9 and 0 <= m.xmins <= 90 + 1e-6


def test_given_minutes_replace_the_record_and_the_flag():
    regular = M.baseline(record(*[(90, 1)] * 6))
    assert M.expected_minutes(regular, 0.0, 45).xmins == pytest.approx(45)
    assert M.expected_minutes(regular, 1.0, 0).xmins == 0
    assert M.expected_minutes(M.baseline(record(*[(20, 0)] * 6)), 1.0, 80).xmins == pytest.approx(80, abs=1)


# --- Points


@given(st.fixed_dictionaries({"minutes": st.integers(0, 90), "goals_scored": st.integers(0, 4), "assists": st.integers(0, 3), "clean_sheets": st.integers(0, 1),
                              "goals_conceded": st.integers(0, 7), "saves": st.integers(0, 12), "bonus": st.integers(0, 3), "defensive_contribution": st.integers(0, 25)}),
       st.sampled_from([GK, DEF, MID, FWD]))
def test_a_certain_stat_line_scores_what_fpl_gives_it(s, kind):
    threshold = R.DEFCON_THRESHOLD[SCORING.positions[kind]]
    expected = {"p_short": 0 < s["minutes"] < 60, "p_long": s["minutes"] >= 60, "goals": s["goals_scored"], "assists": s["assists"], "clean_sheet": s["clean_sheets"],
                "conceded_units": s["goals_conceded"] // 2, "save_units": s["saves"] // 3, "defcon": threshold is not None and s["defensive_contribution"] >= threshold, "bonus": s["bonus"]}
    assert sum(P.points_from_expectation(expected, kind, SCORING).values()) == SCORING.total(s, kind)


def test_a_defenders_match_by_hand():
    rates, full = {"xg": 0.1, "xa": 0.2, "saves": 0.0, "bonus": 0.3, "defcon": 9.0}, M.Minutes(1, 1, 1, 90, 90)
    e = P.fixture_expectation(rates, full, DEF, SCORING, lam_against=1.0, p_clean_sheet=0.37, attack_factor=1.2, assist_ratio=1.1)
    conceded, reaches_ten = P.expected_floor_div(1.0, 2), P.prob_at_least(9.0, 10)
    assert sum(P.points_from_expectation(e, DEF, SCORING).values()) == pytest.approx(2 + 6 * 0.12 + 3 * 0.264 + 4 * 0.37 - conceded + 2 * reaches_ten + 0.3)


def test_blank_and_double_gameweeks_injuries_and_given_minutes():
    s = saved()
    star = max(s["bootstrap"]["elements"], key=lambda e: float(e["expected_goals"]))
    base = P.project(inputs_from(s), 3)
    assert base.gws == [6, 7, 8]

    seventh = [f for f in s["fixtures"] if f["event"] == 7 and star["team"] in (f["team_h"], f["team_a"])]
    seventh[0]["event"] = 8  # now a blank and a double
    moved = P.project(inputs_from(s), 3)
    assert moved.xp[star["id"]][7] == 0 and moved.xp[star["id"]][8] > 1.5 * base.xp[star["id"]][8]

    star |= {"status": "i", "chance_of_playing_next_round": 0}
    hurt = P.project(inputs_from(s), 3)
    assert hurt.xp[star["id"]][6] == 0 < hurt.xp[star["id"]][8] < moved.xp[star["id"]][8]
    assert P.project(inputs_from(s), 3, {star["id"]: {6: 90}}).xp[star["id"]][6] > 0.95 * base.xp[star["id"]][6]


def test_the_projection_works_without_the_odds_site():
    s = saved()
    s["odds"] = {"season": 2026, "fetched_at": 0, "fixtures": [], "results": {"current": [], "previous": []}}
    assert max(x[6] for x in P.project(inputs_from(s), 1).xp.values()) > 4
