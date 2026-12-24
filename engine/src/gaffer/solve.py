"""The transfer plan over several weeks as one integer program, solved with HiGHS.

For every player and week it decides who is owned, who starts, and who has the armband, so as to maximise `score`.
Two approximations keep it small: bench places after the first share one weight, and a Free Hit week is left out of
the program and given its own best squad.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

import highspy
import numpy as np
from scipy.sparse import coo_matrix

from . import rules as R
from .points import Projection
from .state import Inputs, Team

HORIZON = 6
DECAY = 0.9  # a week counts this much of the one before it, because projections get worse with distance
# What each extra free transfer in hand is worth, in points. The first is index 1.
FREE_TRANSFER_VALUE = (0.0, 1.5, 2.0, 1.6, 1.3, 1.1)
BENCH_WEIGHTS = (0.03, 0.21, 0.06, 0.002)  # how often a bench place scores: goalkeeper, then first to third substitute
LATER_BENCH = 0.02
VICE_WEIGHT = 0.1
BANK_VALUE = 0.08  # per £1m
TRANSFER_COST = 0.2  # stops transfers that gain nothing
QUIET_WEEKS = 2  # no transfers in the last weeks of the horizon, where their benefit can't be seen
GAP = 0.25  # stop once this close to the best possible, in points
TIME_LIMIT = 20.0
# HiGHS fixes its number of threads the first time a process uses it, and a different number later fails.
THREADS = 1
INF = highspy.kHighsInf


class Unsolved(RuntimeError):
    """The solver didn't finish, so there is no plan to show."""


@dataclass(frozen=True)
class Limits:
    """What the manager asked for."""

    keep: tuple[int, ...] = ()
    avoid: tuple[int, ...] = ()
    max_hits: int | None = None  # a week


class Program:
    """Variables and constraints are added as numpy blocks. `terms` are (indices, coefficients) pairs."""

    def __init__(self):
        self.lower, self.upper, self.gain, self.integer = [], [], [], []
        self.rows, self.cols, self.coefs, self.row_lower, self.row_upper = [], [], [], [], []

    def add(self, n: int, *, upper=1.0, lower=0.0, gain=0.0, integer=False) -> np.ndarray:
        start = len(self.lower)
        for column, value in ((self.lower, lower), (self.upper, upper), (self.gain, gain), (self.integer, integer)):
            column.extend(np.broadcast_to(value, n).tolist())
        return np.arange(start, start + n)

    def total(self, terms, lower, upper) -> None:
        """One row: the sum over every index of every term."""
        for index, coef in terms:
            self.rows.extend([len(self.row_lower)] * len(index))
            self.cols.extend(index.tolist())
            self.coefs.extend(np.broadcast_to(coef, len(index)).tolist())
        self.row_lower.append(lower)
        self.row_upper.append(upper)

    def each(self, terms, lower, upper) -> None:
        """One row per position in the terms' index arrays."""
        n, start = len(terms[0][0]), len(self.row_lower)
        for index, coef in terms:
            self.rows.extend(range(start, start + n))
            self.cols.extend(index.tolist())
            self.coefs.extend(np.broadcast_to(coef, n).tolist())
        self.row_lower.extend(np.broadcast_to(lower, n).tolist())
        self.row_upper.extend(np.broadcast_to(upper, n).tolist())

    def solve(self, *, gap: float, limit: float) -> np.ndarray:
        """The best values, or Unsolved. A solve cut short is tried once more with three times as long."""
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = len(self.lower), len(self.row_lower)
        lp.sense_ = highspy.ObjSense.kMaximize
        lp.col_cost_, lp.col_lower_, lp.col_upper_ = np.array(self.gain, float), np.array(self.lower, float), np.array(self.upper, float)
        lp.row_lower_, lp.row_upper_ = np.array(self.row_lower, float), np.array(self.row_upper, float)
        matrix = coo_matrix((np.array(self.coefs, float), (self.rows, self.cols)), shape=(lp.num_row_, lp.num_col_)).tocsc()
        lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
        lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = matrix.indptr, matrix.indices, matrix.data
        lp.integrality_ = [highspy.HighsVarType.kInteger if i else highspy.HighsVarType.kContinuous for i in self.integer]
        for seconds in (limit, 3 * limit):
            h = highspy.Highs()
            for option, value in (("output_flag", False), ("threads", THREADS), ("mip_abs_gap", gap), ("time_limit", float(seconds))):
                h.setOptionValue(option, value)
            h.passModel(lp)
            h.run()
            status = h.getModelStatus()
            if status == highspy.HighsModelStatus.kOptimal:
                return np.array(h.getSolution().col_value)
            if status != highspy.HighsModelStatus.kTimeLimit:
                break
        raise Unsolved(h.modelStatusToString(status))


# --- Line-ups


def best_xi(squad: Collection[int], xp: Mapping[int, float], element_type: Mapping[int, int], rules: R.Rules) -> tuple[list[int], list[int]]:
    """The legal eleven with the most expected points, and the bench in order, goalkeeper first."""
    ranked = sorted(squad, key=lambda p: (-xp[p], p))
    xi: list[int] = []
    for t in rules.squad_select:
        xi += [p for p in ranked if element_type[p] == t][: rules.min_play[t]]
    for p in ranked:
        if len(xi) < rules.squad_play and p not in xi and sum(element_type[q] == element_type[p] for q in xi) < rules.max_play[element_type[p]]:
            xi.append(p)
    keeper = next(t for t, n in rules.positions.items() if n == "GKP")
    bench = sorted((p for p in ranked if p not in xi), key=lambda p: element_type[p] != keeper)
    return sorted(xi, key=lambda p: (element_type[p], -xp[p], p)), bench


def step(gw: int, before: Collection[int], after: Collection[int], chip: str | None, inputs: Inputs, proj: Projection) -> dict:
    """One week of a plan: the transfers between two squads and the best line-up of the second."""
    types = {p: inputs.players[p].element_type for p in {*before, *after}}
    xp = {p: proj.xp[p][gw] for p in after}
    xi, bench = best_xi(after, xp, types, inputs.rules)
    captain, vice = sorted(xi, key=lambda p: (-xp[p], p))[:2]
    order = lambda players: sorted(players, key=lambda p: (types[p], p))
    transfers = [{"out": o, "in": i} for o, i in zip(order(set(before) - set(after)), order(set(after) - set(before)), strict=True)]
    return {"gw": gw, "transfers": transfers, "chip": chip, "xi": xi, "bench": bench, "captain": captain, "vice_captain": vice}


def stay(gw: int, squad: Collection[int], inputs: Inputs, proj: Projection) -> dict:
    return step(gw, squad, squad, None, inputs, proj)


def follow(steps: Sequence[Mapping], inputs: Inputs, team: Team) -> list[dict]:
    """Each week's squad, bank, free transfers and hits, and what the squad could be sold for. A Free Hit is undone afterwards."""
    price = lambda p: inputs.players[p].now_cost
    squad, sell, bank, free = list(team.squad), dict(team.sell), team.bank, team.free_transfers
    out = []
    for s in steps:
        before, made = (squad, dict(sell), bank), len(s["transfers"])
        for t in s["transfers"]:
            bank += sell.pop(t["out"]) - price(t["in"])
            sell[t["in"]] = price(t["in"])
            squad = [t["in"] if p == t["out"] else p for p in squad]
        out.append({"start": before[0], "squad": squad, "bank": before[2] if s["chip"] == "freehit" else bank, "free": free, "hits": R.hits(free, made, s["chip"], inputs.rules),
                    "funds": before[2] + sum(before[1].values())})
        free = R.next_free_transfers(free, made, s["chip"], inputs.rules)
        if s["chip"] == "freehit":
            squad, sell, bank = before
    return out


def points(s: Mapping, proj: Projection) -> float:
    """Expected points of one week, before hits."""
    xp = lambda p: proj.xp[p][s["gw"]]
    players = s["xi"] + (s["bench"] if s["chip"] == "bboost" else [])
    return sum(map(xp, players)) + xp(s["captain"]) * (2 if s["chip"] == "3xc" else 1)


def score(steps: Sequence[Mapping], inputs: Inputs, proj: Projection, team: Team) -> float:
    """What a plan is worth: expected points with later weeks counting less, plus small values for the bench, the vice-captain,
    free transfers in hand and money in the bank."""
    total = held = 0.0
    for k, (s, state) in enumerate(zip(steps, follow(steps, inputs, team))):
        xp = lambda p: proj.xp[p][s["gw"]]  # noqa: B023
        value = points(s, proj) + VICE_WEIGHT * xp(s["vice_captain"]) - inputs.rules.hit_cost * state["hits"]
        if s["chip"] != "bboost":
            value += sum(w * xp(p) for w, p in zip(BENCH_WEIGHTS, s["bench"]))
        if s["chip"] not in R.TRANSFER_CHIPS:
            value -= TRANSFER_COST * len(s["transfers"])
        now = sum(FREE_TRANSFER_VALUE[: state["free"] + 1])
        total += DECAY**k * (value + now - held + BANK_VALUE * state["bank"] / 10)
        held = now
    return total


# --- The program


def candidates(inputs: Inputs, proj: Projection, gws: Sequence[int], squad: Collection[int], avoid: Collection[int]) -> list[int]:
    """The squad, the best few in each position at every price of money, from "no object" to "very tight", and the best of each week."""
    keep, out = set(squad), set(squad)
    worth = {i: sum(DECAY**k * proj.xp[i][g] for k, g in enumerate(gws)) for i in inputs.players}
    for t, places in inputs.rules.squad_select.items():
        ids = [i for i, p in inputs.players.items() if p.element_type == t and p.status != "u" and i not in keep and i not in avoid]
        for points_per_tenth in (0, 0.1, 0.2, 0.3, 0.45, 0.6):
            out |= set(sorted(ids, key=lambda i: (points_per_tenth * inputs.players[i].now_cost - worth[i], i))[: places + 4])
        for gw in gws:
            out |= set(sorted(ids, key=lambda i: (0.03 * inputs.players[i].now_cost - proj.xp[i][gw], i))[:places])  # noqa: B023
    return sorted(out)


def _squad_rules(m: Program, own: np.ndarray, start: np.ndarray, types: np.ndarray, clubs: np.ndarray, rules: R.Rules, *, everyone=False, already=None) -> None:
    """Position quotas, a legal formation and the club limit. A club already over the limit may stay there."""
    m.each([(start, 1), (own, -1)], -INF, 0)
    m.total([(start, 1)], *(2 * [rules.squad_size if everyone else rules.squad_play]))
    for t, n in rules.squad_select.items():
        m.total([(own[types == t], 1)], n, n)
        m.total([(start[types == t], 1)], rules.min_play[t], n if everyone else rules.max_play[t])
    for club in set(clubs.tolist()):
        limit = rules.team_limit if already is None else max(rules.team_limit, int(already[clubs == club].sum()))
        m.total([(own[clubs == club], 1)], -INF, limit)


def free_hit(gw: int, funds: int, inputs: Inputs, proj: Projection, limits: Limits = Limits()) -> list[int]:
    """The best squad for one week."""
    ids = [i for i, p in inputs.players.items() if p.status != "u" and i not in limits.avoid and (proj.xp[i][gw] > 0.3 or p.now_cost <= 45)]
    pool = [inputs.players[i] for i in ids]
    xp = np.array([proj.xp[i][gw] for i in ids])
    m = Program()
    own, start = m.add(len(ids), gain=0.05 * xp, integer=True), m.add(len(ids), gain=0.95 * xp, integer=True)
    captain = m.add(len(ids), gain=xp)
    _squad_rules(m, own, start, np.array([p.element_type for p in pool]), np.array([p.team for p in pool]), inputs.rules)
    m.total([(captain, 1)], 1, 1)
    m.each([(captain, 1), (start, -1)], -INF, 0)
    m.total([(own, np.array([p.now_cost for p in pool]))], 0, funds)
    z = m.solve(gap=0.02, limit=TIME_LIMIT)
    return [i for i, on in zip(ids, z[own]) if on > 0.5]


def solve(inputs: Inputs, proj: Projection, team: Team, *, chips: Mapping[int, str] | None = None, limits: Limits = Limits(),
          unlike: Mapping | None = None, no_transfers_now: bool = False, gap: float = GAP, limit: float = TIME_LIMIT) -> list[dict]:
    """The best plan with these chips played in these weeks. `unlike` is a first week to differ from in at least one starter."""
    chips, gws = chips or {}, proj.gws[:HORIZON]
    ids = candidates(inputs, proj, gws, team.squad, limits.avoid)
    pool, n = [inputs.players[i] for i in ids], len(ids)
    types, clubs = np.array([p.element_type for p in pool]), np.array([p.team for p in pool])
    owned = np.isin(ids, team.squad)
    price = np.array([p.now_cost for p in pool]) / 10
    sale = np.array([team.sell.get(i, p.now_cost) for i, p in zip(ids, pool)]) / 10
    kept = np.isin(ids, limits.keep)
    cuts_off = gws[-1] < inputs.last_gw  # false when the horizon reaches the end of the season

    m, squads = Program(), []
    before = None
    for k, gw in enumerate(gws):
        weight, chip = DECAY**k, chips.get(gw)
        free_hitting, boost, rebuild = chip == "freehit", chip == "bboost", chip == "wildcard"
        xp = np.zeros(n) if free_hitting else weight * np.array([proj.xp[i][gw] for i in ids])
        bench = np.where(types == 1, BENCH_WEIGHTS[0], LATER_BENCH)
        own = m.add(n, lower=kept, gain=0 if boost else bench * xp, integer=True)
        start = m.add(n, gain=xp if boost else (1 - bench) * xp, integer=True)
        captain, vice = m.add(n, gain=xp * (2 if chip == "3xc" else 1)), m.add(n, gain=VICE_WEIGHT * xp)
        first_sub = m.add(n, upper=types != 1, gain=0 if boost else (BENCH_WEIGHTS[1] - LATER_BENCH) * xp)
        quiet = free_hitting or (k == 0 and no_transfers_now) or (cuts_off and k >= len(gws) - QUIET_WEEKS and not rebuild)
        buy, sell = m.add(n, upper=not quiet), m.add(n, upper=not quiet)
        bank = m.add(1, upper=INF, gain=weight * BANK_VALUE)
        paid = m.add(1, upper=15 if limits.max_hits is None else limits.max_hits, gain=-weight * inputs.rules.hit_cost)
        made = m.add(1, upper=15, gain=0 if rebuild else -weight * TRANSFER_COST)
        free = m.add(1, upper=inputs.rules.max_free_transfers, integer=True)
        # The value of free transfers in hand counts when gained and is taken back when used.
        last = k == len(gws) - 1
        levels = m.add(inputs.rules.max_free_transfers, gain=np.array(FREE_TRANSFER_VALUE[1:]) * weight * (1 if last else 1 - DECAY))
        m.total([(free, 1), (levels, -1)], 0, 0)

        _squad_rules(m, own, start, types, clubs, inputs.rules, everyone=boost, already=owned)
        for armband in (captain, vice):
            m.total([(armband, 1)], 1, 1)
        m.total([(first_sub, 1)], 0, 1)
        m.each([(captain, 1), (vice, 1), (start, -1)], -INF, 0)
        m.each([(first_sub, 1), (start, 1), (own, -1)], -INF, 0)
        m.each([(buy, 1), (sell, 1)], -INF, 1)
        m.total([(made, 1)] if rebuild else [(made, 1), (buy, -1)], 0, 0)
        m.total([(paid, 1), (made, -1), (free, 1)], 0, INF)
        spent = [(bank, 1), (buy, price), (sell, -np.where(owned, sale, price))]
        if before is None:
            m.each([(own, 1), (buy, -1), (sell, 1)], owned, owned)
            m.total(spent, team.bank / 10, team.bank / 10)
            m.total([(free, 1)], team.free_transfers, team.free_transfers)
        else:
            m.each([(own, 1), (before["own"], -1), (buy, -1), (sell, 1)], 0, 0)
            m.total([*spent, (before["bank"], -1)], 0, 0)
            # More free transfers are never worse, so "at most last week's, less those used, plus one" is enough.
            m.total([(free, 1), (before["free"], -1), (before["made"], 1), (before["paid"], -1)], -INF, before["gained"])
        if k == 0 and unlike:
            # Either a starter has gone, or everyone stays and a new signing takes a place.
            stay = m.add(1, integer=True)
            m.total([(own[np.isin(ids, unlike["xi"])], 1), (stay, -1)], -INF, inputs.rules.squad_play - 1)
            m.total([(start[~np.isin(ids, [*unlike["xi"], *unlike["bench"]])], 1), (stay, -1)], 0, INF)
        before = {"own": own, "bank": bank, "free": free, "made": made, "paid": paid, "gained": 0 if chip in R.TRANSFER_CHIPS else 1}
        squads.append(own)

    z = m.solve(gap=gap, limit=limit)
    steps, squad = [], team.squad
    for gw, own in zip(gws, squads):
        after = [i for i, on in zip(ids, z[own]) if on > 0.5]
        if chips.get(gw) == "freehit":
            funds = follow([*steps, {"transfers": [], "chip": None}], inputs, team)[-1]["funds"]
            steps.append(step(gw, squad, free_hit(gw, funds, inputs, proj, limits), "freehit", inputs, proj))
        else:
            steps.append(step(gw, squad, after, chips.get(gw), inputs, proj))
            squad = after
    return steps


def hold(inputs: Inputs, proj: Projection, team: Team) -> list[dict]:
    """No transfers or chips at all, for when nothing could be solved."""
    return [stay(gw, team.squad, inputs, proj) for gw in proj.gws[:HORIZON]]
