"""Expected minutes: how likely a player is to start and for how long, from his recent weeks, scaled by FPL's
injury and suspension flags or replaced by a number the manager or the news gives.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .state import PlayerData

# Chosen on three past seasons: more weight on recent weeks helps the next week and slightly hurts later ones.
RECENCY = 0.5  # weight of a week relative to the one after it
PRIOR_GAMES = 1.5  # how many matches the season-long start rate counts for against recent ones
MAX_P_START = 0.95  # nobody is certain to start: knocks, rotation, late illness
LONG_PLAY = 60
# Used until the pool has enough recent rows to measure them (per position: GKP, DEF, MID, FWD).
FALLBACK = {1: (90.0, 0.99, 0.02, 30.0), 2: (86.0, 0.93, 0.15, 20.0), 3: (79.0, 0.85, 0.35, 20.0), 4: (78.0, 0.83, 0.40, 20.0)}


@dataclass(frozen=True)
class Baseline:
    """A player's minutes pattern before availability is applied."""

    p_start: float
    mins_start: float
    p60_start: float
    p_sub: float  # P(comes on | doesn't start)
    mins_sub: float

    @property
    def xmins(self) -> float:
        return self.p_start * self.mins_start + (1 - self.p_start) * self.p_sub * self.mins_sub


@dataclass(frozen=True)
class Minutes:
    """One player in one fixture."""

    p_start: float
    p_play: float  # P(minutes > 0)
    p60: float  # P(minutes >= 60)
    xmins: float
    mins_start: float

    @property
    def p_short(self) -> float:
        return max(self.p_play - self.p60, 0.0)


ZERO = Minutes(0.0, 0.0, 0.0, 0.0, 0.0)


def start_rate_from_price(now_cost: int) -> float:
    """For a player with no matches yet, his price is the only signal: 8% at £4.0m, 48% at £5.0m, 90% from £6.1m."""
    return min(0.9, max(0.05, (now_cost - 38) / 25))


def position_defaults(players: Mapping[int, PlayerData]) -> dict[int, tuple[float, float, float, float]]:
    """(minutes if starting, P(60+ if starting), P(comes on if not), minutes as a sub) per position, from recent weeks."""
    acc: dict[int, list[float]] = {}
    for p in players.values():
        a = acc.setdefault(p.element_type, [0.0] * 7)
        for r in p.recent:
            if r["games"] != 1:
                continue
            if r["starts"] >= 1:
                a[0] += 1
                a[1] += r["minutes"]
                a[2] += r["minutes"] >= LONG_PLAY
            else:
                a[3] += 1
                if r["minutes"] > 0:
                    a[4] += 1
                    a[5] += r["minutes"]
    out = dict(FALLBACK)
    for t, a in acc.items():
        fb = FALLBACK.get(t, FALLBACK[3])
        if a[0] >= 50 and a[3] >= 50:
            out[t] = (a[1] / a[0], a[2] / a[0], a[4] / a[3], a[5] / a[4] if a[4] >= 20 else fb[3])
    return out


def baseline(p: PlayerData, defaults: Mapping[int, tuple[float, float, float, float]] | None = None) -> Baseline:
    d = (defaults or FALLBACK).get(p.element_type, FALLBACK[3])
    games = p.totals.get("games", 0)
    s0 = min(p.totals.get("starts", 0) / games, 1.0) if games else start_rate_from_price(p.now_cost)

    w_games = w_starts = 0.0
    st_n = st_min = st_long = sub_n = sub_on = sub_min = 0.0
    for age, r in enumerate(reversed(p.recent)):
        w = RECENCY**age
        w_games += w * r["games"]
        w_starts += w * min(r["starts"], r["games"])
        if r["games"] != 1:
            continue  # a double GW's minutes can't be split between its fixtures
        if r["starts"] >= 1:
            st_n += w
            st_min += w * min(r["minutes"], 90)
            st_long += w * (r["minutes"] >= LONG_PLAY)
        else:
            sub_n += w
            if r["minutes"] > 0:
                sub_on += w
                sub_min += w * r["minutes"]
    k = PRIOR_GAMES
    return Baseline(
        p_start=min((w_starts + k * s0) / (w_games + k), MAX_P_START),
        mins_start=(st_min + k * d[0]) / (st_n + k),
        p60_start=(st_long + k * d[1]) / (st_n + k),
        p_sub=(sub_on + k * d[2]) / (sub_n + k),
        mins_sub=(sub_min + k * d[3]) / (sub_on + k),
    )


def availability(status: str, chance: int | None, k: int) -> float:
    """The chance a player is available `k` weeks after the next gameweek.

    FPL only gives a chance for the next one. After that a doubt clears in two weeks and an injury in four, a
    suspension may last a second week, and `n` (can't face his parent club) is for one match.
    """
    if status == "u":
        return 0.0
    if chance is None:
        a0 = 1.0 if status == "a" else 0.5 if status == "d" else 0.0
    else:
        a0 = min(max(chance / 100.0, 0.0), 1.0)
    if k <= 0:
        return a0
    if status == "a" or status == "n":
        return 1.0
    if status == "d":
        return a0 + (1 - a0) * min(1.0, k / 2)
    if status == "s":
        return 1.0 if k >= 2 else a0 + (1 - a0) * 0.5
    return a0 + (1 - a0) * min(1.0, k / 4)  # injured


def expected_minutes(base: Baseline, avail: float = 1.0, override: float | None = None) -> Minutes:
    """Minutes in one fixture. `override` replaces what the player's record and flags imply."""
    if override is not None:
        target = min(max(float(override), 0.0), 90.0)
        if base.xmins <= 0:
            return ZERO
        if target <= base.xmins:
            avail = target / base.xmins
        else:
            # More minutes than recent form implies: raise P(start) until the expectation matches.
            per_start = base.mins_start - base.p_sub * base.mins_sub
            s = min(1.0, (target - base.p_sub * base.mins_sub) / per_start) if per_start > 0 else 1.0
            base = Baseline(max(s, base.p_start), base.mins_start, base.p60_start, base.p_sub, base.mins_sub)
            avail = 1.0
    s = base.p_start
    return Minutes(
        p_start=avail * s,
        p_play=avail * (s + (1 - s) * base.p_sub),
        p60=avail * s * base.p60_start,
        xmins=avail * base.xmins,
        mins_start=base.mins_start,
    )
