"""Expected points: a player's expected goals, assists, saves and so on in each fixture, scored with FPL's own table.

His rates per 90 minutes are pulled towards what players of his position and price usually manage, more so the
less he has played. Cards, own goals and penalty saves and misses are left out.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np

from . import rules as R
from .minutes import Minutes, availability, baseline, expected_minutes, position_defaults
from .state import Inputs, PlayerData
from .strength import FixtureLambda, TeamStrength, fit_dixon_coles, fixture_lambdas, newcomer_priors, team_key

RATE_STATS = ("xg", "xa", "saves", "bonus", "defcon")
PRIOR_90S = 6.0  # 90s of prior behind each per-90 rate
MIN_POOL_90S = 3.0  # a player needs this many 90s to inform the position prior
SHORT_PLAY_MINUTES = 30.0  # typical minutes of an appearance under 60
MAX_FIXTURE_XP = 15.0
FIXTURE_FACTOR_RANGE = (0.4, 2.5)


def poisson_pmf(mu: float, kmax: int = 40) -> np.ndarray:
    k = np.arange(kmax + 1)
    if mu <= 0:
        out = np.zeros(kmax + 1)
        out[0] = 1.0
        return out
    logp = -mu + k * math.log(mu) - np.array([math.lgamma(i + 1) for i in k])
    return np.exp(logp)


def expected_floor_div(mu: float, n: int) -> float:
    """E[floor(X / n)] for X ~ Poisson(mu): the points units for "every n saves / goals conceded"."""
    p = poisson_pmf(mu)
    return float(np.sum((np.arange(len(p)) // n) * p))


def prob_at_least(mu: float, threshold: int) -> float:
    """P(X >= threshold) for X ~ Poisson(mu)."""
    if threshold <= 0:
        return 1.0
    return float(max(0.0, 1.0 - poisson_pmf(mu)[:threshold].sum()))


# --- Scoring an expected stat line


def points_from_expectation(exp: Mapping[str, float], element_type: int, scoring: R.Scoring) -> dict[str, float]:
    """Points by source for an expected stat line. With certain, whole-number stats this equals `Scoring.points`."""
    pos = scoring.positions[element_type]
    g = lambda k: float(exp.get(k, 0.0) or 0.0)
    has_defcon = R.DEFCON_THRESHOLD.get(pos) is not None
    return {
        "appearance": g("p_short") * scoring.value("short_play", pos) + g("p_long") * scoring.value("long_play", pos),
        "goals": g("goals") * scoring.value("goals_scored", pos),
        "assists": g("assists") * scoring.value("assists", pos),
        "clean_sheet": g("clean_sheet") * scoring.value("clean_sheets", pos),
        "conceded": g("conceded_units") * scoring.value("goals_conceded", pos),
        "saves": g("save_units") * scoring.value("saves", pos),
        "defcon": g("defcon") * scoring.value("defensive_contribution", pos) if has_defcon else 0.0,
        "bonus": g("bonus") * scoring.value("bonus", pos),
    }


# --- Per-90 rates


@dataclass(frozen=True)
class RatePriors:
    """What a position and price usually manage per 90: a + b x price. `assist_ratio` is FPL assists per xA."""

    coef: dict  # (element_type, stat) → (a, b)
    assist_ratio: float = 1.0

    def prior(self, element_type: int, stat: str, now_cost: int) -> float:
        a, b = self.coef.get((element_type, stat), (0.0, 0.0))
        return max(0.0, a + b * now_cost)


def fit_rate_priors(players: Mapping[int, PlayerData]) -> RatePriors:
    coef = {}
    by_type: dict[int, list[PlayerData]] = {}
    for p in players.values():
        if p.totals.get("minutes", 0.0) / 90.0 >= MIN_POOL_90S:
            by_type.setdefault(p.element_type, []).append(p)
    for t, pool in by_type.items():
        w = np.array([p.totals.get("minutes", 0.0) / 90.0 for p in pool])
        x = np.array([p.now_cost for p in pool], dtype=float)
        for stat in RATE_STATS:
            y = np.array([p.totals.get(stat, 0.0) for p in pool]) / w
            mean = float(np.sum(w * y) / np.sum(w))
            a, b = mean, 0.0
            if len(pool) >= 8 and np.ptp(x) > 0:
                xm = float(np.sum(w * x) / np.sum(w))
                var = float(np.sum(w * (x - xm) ** 2))
                if var > 0:
                    b = float(np.sum(w * (x - xm) * (y - mean)) / var)
                    a = mean - b * xm
            coef[(t, stat)] = (a, b)
    xa = sum(p.totals.get("xa", 0.0) for pool in by_type.values() for p in pool)
    assists = sum(p.totals.get("assists", 0.0) for pool in by_type.values() for p in pool)
    return RatePriors(coef, assists / xa if xa >= 20 else 1.0)


def player_rates(p: PlayerData, priors: RatePriors) -> dict[str, float]:
    n90 = p.totals.get("minutes", 0.0) / 90.0
    return {s: (p.totals.get(s, 0.0) + PRIOR_90S * priors.prior(p.element_type, s, p.now_cost)) / (n90 + PRIOR_90S) for s in RATE_STATS}


# --- One player in one fixture


def fixture_expectation(
    rates: Mapping[str, float], mins: Minutes, element_type: int, scoring: R.Scoring, *,
    lam_against: float, p_clean_sheet: float, attack_factor: float = 1.0, save_factor: float = 1.0, assist_ratio: float = 1.0,
) -> dict[str, float]:
    pos = scoring.positions[element_type]
    share = mins.xmins / 90.0
    threshold = R.DEFCON_THRESHOLD.get(pos)
    concedes = scoring.value("goals_conceded", pos) != 0
    saves = scoring.value("saves", pos) != 0 and pos == "GKP"
    return {
        "p_short": mins.p_short,
        "p_long": mins.p60,
        "goals": rates["xg"] * share * attack_factor,
        "assists": rates["xa"] * share * attack_factor * assist_ratio,
        "clean_sheet": mins.p60 * p_clean_sheet,
        "conceded_units": (
            mins.p60 * expected_floor_div(lam_against, R.GOALS_CONCEDED_PER_POINT)
            + mins.p_short * expected_floor_div(lam_against * SHORT_PLAY_MINUTES / 90.0, R.GOALS_CONCEDED_PER_POINT)
        ) if concedes else 0.0,
        "save_units": mins.p_start * expected_floor_div(rates["saves"] * save_factor * mins.mins_start / 90.0, R.SAVES_PER_POINT) if saves else 0.0,
        "defcon": mins.p_start * prob_at_least(rates["defcon"] * mins.mins_start / 90.0, threshold) if threshold is not None else 0.0,
        "bonus": rates["bonus"] * share,
    }


# --- The projection


@dataclass
class Projection:
    """Per player and gameweek. A double gameweek sums both matches."""

    gws: list[int]
    xp: dict[int, dict[int, float]] = field(default_factory=dict)
    minutes: dict[int, dict[int, float]] = field(default_factory=dict)
    p_play: dict[int, dict[int, float]] = field(default_factory=dict)
    parts: dict[int, dict[int, dict[str, float]]] = field(default_factory=dict)
    fixtures: list[FixtureLambda] = field(default_factory=list)


def team_strength(inputs: Inputs) -> TeamStrength:
    asof = inputs.deadline or max((m.date for m in inputs.matches + inputs.prev_matches), default=None)
    if asof is None:
        return TeamStrength()
    current = {team_key(n) for n in inputs.team_names.values()}
    return fit_dixon_coles(inputs.prev_matches + inputs.matches, asof, priors=newcomer_priors(inputs.prev_matches, current, asof))


def project(inputs: Inputs, weeks: int, overrides: Mapping[int, Mapping[int | None, float]] | None = None, *,
            strength: TeamStrength | None = None) -> Projection:
    """`overrides` are expected minutes, {player: {gameweek: minutes}}, where gameweek None means every week."""
    gws = inputs.horizon(weeks)
    model = strength or team_strength(inputs)
    fixtures = fixture_lambdas(inputs.fixtures, gws, inputs.team_names, model, inputs.odds, odds_gw=inputs.next_gw)
    by_team: dict[tuple[int, int], list[FixtureLambda]] = {}
    for f in fixtures:
        by_team.setdefault((f.home, f.gw), []).append(f)
        by_team.setdefault((f.away, f.gw), []).append(f)
    league_goals = float(np.mean([x for f in fixtures for x in (f.lam_home, f.lam_away)])) if fixtures else 1.4
    typical = {tid: model.typical(team_key(name)) for tid, name in inputs.team_names.items()}
    clean = {(f.fixture, t): f.clean_sheet(t) for f in fixtures for t in (f.home, f.away)}
    clip = lambda x: min(max(x, FIXTURE_FACTOR_RANGE[0]), FIXTURE_FACTOR_RANGE[1])

    priors, defaults = fit_rate_priors(inputs.players), position_defaults(inputs.players)
    out = Projection(gws, fixtures=fixtures)
    for pid, p in inputs.players.items():
        rates, base, given = player_rates(p, priors), baseline(p, defaults), (overrides or {}).get(pid, {})
        for table in (out.xp, out.minutes, out.p_play, out.parts):
            table[pid] = {}
        for k, gw in enumerate(gws):
            mins = expected_minutes(base, availability(p.status, p.chance, k), given.get(gw, given.get(None)))
            total, parts, matches = 0.0, {}, by_team.get((p.team, gw), [])
            for f in matches:
                lam_for, lam_against = f.for_team(p.team)
                expected = fixture_expectation(
                    rates, mins, p.element_type, inputs.scoring, lam_against=lam_against, p_clean_sheet=clean[f.fixture, p.team],
                    attack_factor=clip(lam_for / max(typical[p.team][0], 1e-6)), save_factor=clip(lam_against / league_goals), assist_ratio=priors.assist_ratio,
                )
                points = points_from_expectation(expected, p.element_type, inputs.scoring)
                total += min(max(sum(points.values()), 0.0), MAX_FIXTURE_XP)
                for name, v in points.items():
                    parts[name] = parts.get(name, 0.0) + v
            out.xp[pid][gw], out.parts[pid][gw], out.minutes[pid][gw] = total, parts, mins.xmins * len(matches)
            out.p_play[pid][gw] = 1.0 - (1.0 - mins.p_play) ** len(matches)
    return out
