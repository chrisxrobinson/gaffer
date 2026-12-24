"""Past seasons, week by week, as they looked before each deadline, and a replay of Gaffer's advice over them.

    python evals/season.py            points over three seasons from several starting squads (make season)
    python evals/season.py --chips    works out engine/src/gaffer/chip_values.json again

Nothing known only after a deadline is used. Three things the archive can't give: injury flags, FPL's own deadline
(taken as 90 minutes before the first kick-off), and the fixture list as it stood (later moves are already in it).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, linear_sum_assignment, milp

from gaffer import chips
from gaffer import rules as R
from gaffer.check import broken_rules
from gaffer.plan import Planner
from gaffer.points import project
from gaffer.solve import HORIZON, follow, stay
from gaffer.state import RECENT_GWS, STATS, Inputs, PlayerData, Team, matches_from_fixtures, matches_from_results, parse_time
from gaffer.strength import team_key

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "var" / "history"
SEASONS = ("2023-24", "2024-25", "2025-26")
BUDGET = 1000
POSITIONS = {"GK": 1, "GKP": 1, "DEF": 2, "MID": 3, "FWD": 4}
ODDS = ("AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5", "B365H", "B365D", "B365A", "B365>2.5", "B365<2.5")
# Every season is replayed under today's transfer and chip rules.
CHIPS = tuple(R.ChipDef(name, start, stop) for name in R.CHIP_NAMES for start, stop in ((1 if name in ("bboost", "3xc") else 2, 19), (20, 38)))
RULES = R.Rules(positions={1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}, squad_select={1: 2, 2: 5, 3: 5, 4: 3},
                min_play={1: 1, 2: 3, 3: 2, 4: 1}, max_play={1: 1, 2: 5, 3: 5, 4: 3}, chips=CHIPS)


def scoring(season: str) -> dict:
    """Defensive points began in 2025/26. A goalkeeper's goal was worth 6 before 2024/25."""
    start = int(season[:4])
    defensive = 2 if start >= 2025 else 0
    return {
        "long_play": 2, "short_play": 1, "goals_conceded": {"GKP": -1, "DEF": -1, "MID": 0, "FWD": 0}, "saves": 1,
        "goals_scored": {"GKP": 10 if start >= 2024 else 6, "DEF": 6, "MID": 5, "FWD": 4}, "assists": 3,
        "clean_sheets": {"GKP": 4, "DEF": 4, "MID": 1, "FWD": 0}, "bonus": 1,
        "defensive_contribution": {"GKP": 0, "DEF": defensive, "MID": defensive, "FWD": defensive},
        "own_goals": -2, "penalties_saved": 5, "penalties_missed": -2, "yellow_cards": -1, "red_cards": -3,
    }


def previous_season(season: str) -> str:
    y = int(season[:4]) - 1
    return f"{y}-{(y + 1) % 100:02d}"


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def results(path: Path) -> list[dict]:
    """A football-data.co.uk season in a snapshot's shape. Closing prices are left out: they come after the deadline."""
    if not path.is_file():
        return []
    return [{"date": r["Date"], "time": r["Time"] if isinstance(r.get("Time"), str) else None, "home": r["HomeTeam"], "away": r["AwayTeam"],
             "odds": {k: v for k in ODDS if (v := _num(r.get(k))) is not None},
             "hg": _num(r.get("FTHG")), "ag": _num(r.get("FTAG")), "hxg": _num(r.get("HxG")), "axg": _num(r.get("AxG"))}
            for r in pd.read_csv(path, encoding="utf-8-sig").to_dict("records") if isinstance(r.get("HomeTeam"), str)]


class Season:
    def __init__(self, season: str, history: Path = HISTORY):
        d = history / season
        if not (d / "merged_gw.csv").is_file():
            raise FileNotFoundError(f"There is no history for {season} in {history}. Run make history.")
        self.name = season
        raw = pd.read_csv(d / "players_raw.csv", usecols=["id", "code", "web_name", "first_name", "second_name"])
        self.names = {r["id"]: r for r in raw.to_dict("records")}
        self.teams = pd.read_csv(d / "teams.csv", usecols=["id", "code", "name", "short_name"]).to_dict("records")
        self.team_names = {t["id"]: t["name"] for t in self.teams}
        ids = {team_key(n): t for t, n in self.team_names.items()}

        m = pd.read_csv(d / "merged_gw.csv", low_memory=False)
        # The 2025/26 archive repeats ten rows.
        m = m[m["position"].isin(POSITIONS)].drop_duplicates(["element", "fixture"]).copy()
        for col in STATS.values():
            m[col] = pd.to_numeric(m[col], errors="coerce").fillna(0.0) if col in m else 0.0
        m["team_id"], m["type"] = m["team"].map(lambda n: ids[team_key(n)]), m["position"].map(POSITIONS)
        whole = lambda v: None if v != v else int(v)
        self.fixtures = [
            {"id": f["id"], "event": whole(f["event"]), "kickoff_time": f["kickoff_time"] if isinstance(f["kickoff_time"], str) else None, "team_h": f["team_h"],
             "team_a": f["team_a"], "finished": True, "team_h_score": whole(f["team_h_score"]), "team_a_score": whole(f["team_a_score"])}
            for f in pd.read_csv(d / "fixtures.csv").to_dict("records")
        ]
        self.kickoff = {f["id"]: parse_time(f["kickoff_time"]) for f in self.fixtures if f["kickoff_time"]}
        self.gws = sorted({f["event"] for f in self.fixtures if f["event"] is not None and f["id"] in self.kickoff})
        self.deadline = {g: min(self.kickoff[f["id"]] for f in self.fixtures if f["event"] == g and f["id"] in self.kickoff) - timedelta(minutes=90) for g in self.gws}

        g = m.groupby(["element", "GW"]).agg(
            games=("fixture", "count"), points=("total_points", "sum"), value=("value", "last"), selected=("selected", "last"),
            team=("team_id", "last"), type=("type", "last"), name=("name", "last"), **{k: (v, "sum") for k, v in STATS.items()})
        self.rows: dict[int, dict[int, dict]] = {}
        for (player, gw), r in zip(g.index, g.to_dict("records")):
            self.rows.setdefault(int(player), {})[int(gw)] = r
        self.xg: dict[int, dict[bool, float]] = {}
        for (fixture, home), v in m.groupby(["fixture", "was_home"])["expected_goals"].sum().items():
            self.xg.setdefault(int(fixture), {})[str(home) == "True"] = float(v)
        # The 2022/23 archive has no starts or xG before gameweek 16.
        starts = m.groupby("GW")["starts"].sum()
        self.stats_from = int(min(starts[starts > 0].index))

        self.results = results(d / "E0.csv")
        self.prev_results = results(history / previous_season(season) / "E0.csv")

    def totals(self, player: int, gw: int) -> dict:
        past = [r for g, r in self.rows[player].items() if self.stats_from <= g < gw]
        return {k: float(sum(r[k] for r in past)) for k in ("games", *STATS)}

    def pair(self, fixture: Mapping) -> tuple[str, str]:
        return team_key(self.team_names[fixture["team_h"]]), team_key(self.team_names[fixture["team_a"]])

    @staticmethod
    def key(result: Mapping) -> tuple[str, str]:
        return team_key(result["home"]), team_key(result["away"])

    def played(self, gw: int) -> set[int]:
        return {f for f, when in self.kickoff.items() if when < self.deadline[gw]}

    def fixtures_at(self, gw: int) -> list[dict]:
        played, hidden = self.played(gw), {"finished": False, "team_h_score": None, "team_a_score": None}
        return [f if f["id"] in played else {**f, **hidden} for f in self.fixtures]

    def inputs_at(self, gw: int) -> Inputs:
        recent = [g for g in self.gws if self.stats_from <= g < gw][-RECENT_GWS:]
        playing = {t for f in self.fixtures if f["event"] == gw for t in (f["team_h"], f["team_a"])}
        players = {}
        for pid, weeks in self.rows.items():
            seen = [g for g in weeks if g <= gw]
            if not seen:
                continue
            last = weeks[max(seen)]
            gone = gw not in weeks and last["team"] in playing
            players[pid] = PlayerData(
                pid, last["team"], last["type"], int(last["value"]), last["name"], "u" if gone else "a", None, "", float(last["selected"]), self.totals(pid, gw),
                [{"gw": g, **{k: weeks[g][k] for k in ("games", "minutes", "starts")}} for g in recent if g in weeks])
        fixtures, played = self.fixtures_at(gw), self.played(gw)
        xg = {self.pair(f): (x.get(True), x.get(False)) for f in self.fixtures if f["id"] in played and (x := self.xg.get(f["id"])) and any(x.values())}
        coming = {self.pair(f) for f in self.fixtures if f["event"] == gw}
        return Inputs(
            gw, self.deadline[gw], players, self.team_names, fixtures, R.Scoring(scoring(self.name), RULES.positions), RULES,
            odds=[r for r in self.results if self.key(r) in coming],
            matches=matches_from_fixtures(fixtures, self.team_names, xg), prev_matches=matches_from_results(self.prev_results), last_gw=self.gws[-1])

    def actual(self, gw: int) -> tuple[dict[int, float], dict[int, float]]:
        weeks = {p: w[gw] for p, w in self.rows.items() if gw in w}
        return {p: float(r["points"]) for p, r in weeks.items()}, {p: float(r["minutes"]) for p, r in weeks.items()}


# --- The replay


def popular_squad(inputs: Inputs, taste: Mapping[int, float] | None = None) -> list[int]:
    """The legal £100m squad with the most owners. `taste` multiplies a player's ownership, to make other squads."""
    pool = [p for p in inputs.players.values() if p.status != "u"]
    owners = np.array([p.selected * (taste or {}).get(p.id, 1.0) for p in pool])
    one = lambda values, low, high: LinearConstraint(np.array([values], float), low, high)
    limits = [one([p.now_cost for p in pool], 0, BUDGET)]
    limits += [one([p.element_type == t for p in pool], n, n) for t, n in RULES.squad_select.items()]
    limits += [one([p.team == t for p in pool], 0, RULES.team_limit) for t in inputs.team_names]
    found = milp(-owners / owners.max(), constraints=limits, integrality=np.ones(len(pool)), bounds=Bounds(0, 1))
    return sorted(p.id for p, on in zip(pool, found.x) if on > 0.5)


def starting_team(season: Season, squad: int) -> tuple[list[int], int]:
    """Squad 0 is the most-owned one. The others vary from it at random, the same way every time."""
    inputs, dice = season.inputs_at(season.gws[0]), random.Random(squad)
    players = popular_squad(inputs, {p: dice.uniform(0.3, 1.7) for p in inputs.players} if squad else None)
    return players, BUDGET - sum(inputs.players[p].now_cost for p in players)


def replay(name: str, squad: int, advice: str) -> dict:
    """One season's points. `advice` is "gaffer", "no chips", or "hold", which keeps the first squad and only picks the line-up."""
    season = Season(name)
    players, bank = starting_team(season, squad)
    paid = {p: season.rows[p][season.gws[0]]["value"] for p in players}
    free, used, total, gains = 1, [], 0.0, {}
    for gw in season.gws:
        inputs = season.inputs_at(gw)
        proj = project(inputs, HORIZON)
        sell = {p: R.selling_price(paid[p], inputs.players[p].now_cost, RULES) for p in players}
        team = Team(list(players), sell, bank, free, gw, used)
        step = stay(gw, players, inputs, proj)
        if gw > season.gws[0] and advice != "hold":
            planner = Planner(inputs, proj, team, saved=R.CHIP_NAMES if advice != "gaffer" else ())
            steps = planner.best()[0].steps
            if advice == "chip gains":
                gains[gw] = chip_gains(planner, steps)
            if problems := broken_rules(steps, inputs, team):
                raise RuntimeError(f"{name} gameweek {gw}: {problems}")
            step = steps[0]
        state = follow([step], inputs, team)[0]
        points, minutes = season.actual(gw)
        types = {p: inputs.players[p].element_type for p in state["squad"]}
        total += R.lineup_points(step["xi"], step["bench"], step["captain"], step["vice_captain"], step["chip"], points, lambda p: minutes.get(p, 0) > 0,  # noqa: B023
                                 types, RULES, state["hits"] * RULES.hit_cost)["points"]
        if step["chip"]:
            used = [*used, {"name": step["chip"], "event": gw}]
        if step["chip"] != "freehit":
            players, bank = state["squad"], state["bank"]
            paid = {p: paid.get(p, inputs.players[p].now_cost) for p in players}
        if gw > season.gws[0]:
            free = R.next_free_transfers(free, len(step["transfers"]), step["chip"], RULES)
    return {"season": name, "squad": squad, "advice": advice, "points": total, "chips": {c["name"] + str(c["event"]): c["event"] for c in used}, "gains": gains}


# --- What a chip held for later is worth


def chip_gains(planner: Planner, steps: list[dict]) -> dict[str, float]:
    """What each chip would add if played this week."""
    gw = planner.gws[0]
    rebuilt = planner.task({gw: "wildcard"})()
    if rebuilt:
        scale = chips.wildcard_scale(gw, planner.gws, planner.inputs.last_gw)
        planner.rebuilds[gw] = scale * (planner.score(rebuilt) - planner.score(steps))
    return {c: planner.gain(steps, gw, c) for c in R.CHIP_NAMES}


def chip_values(replays: Sequence[Mapping]) -> dict[str, list[float]]:
    """For every set of chips and week: the most the set could still have gained that season by its expiry, averaged over the replays."""
    out = {}
    for n in range(1, len(R.CHIP_NAMES) + 1):
        for names in combinations(sorted(R.CHIP_NAMES), n):
            out["+".join(names)] = [round(statistics.mean(_most(r["gains"], names, gw) for r in replays), 1) for gw in range(1, 39)]
    return out


def _most(gains: Mapping[int, Mapping[str, float]], names: Sequence[str], gw: int) -> float:
    table = np.array([[max(gains[g][n], 0.0) if g in gains else 0.0 for g in range(gw, (19 if gw <= 19 else 38) + 1)] for n in names])
    return float(table[linear_sum_assignment(table, maximize=True)].sum())


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--chips", action="store_true")
    ask.add_argument("--squads", type=int, default=2)
    ask.add_argument("--workers", type=int, default=4)
    args = ask.parse_args()
    kinds = ["chip gains"] if args.chips else ["gaffer", "no chips", "hold"]
    jobs = [(s, squad, kind) for kind in kinds for squad in range(args.squads) for s in SEASONS]
    with ProcessPoolExecutor(args.workers) as pool:
        done = list(pool.map(replay, *zip(*jobs)))
    if args.chips:
        out = ROOT / "engine" / "src" / "gaffer" / "chip_values.json"
        out.write_text("{\n" + ",\n".join(f'  "{k}": {json.dumps(v)}' for k, v in chip_values(done).items()) + "\n}\n")
        return
    for kind in kinds:
        points = [r["points"] for r in done if r["advice"] == kind]
        print(f"{kind:9} mean {statistics.mean(points):6.0f}   spread {statistics.stdev(points):4.0f}   " + "  ".join(f"{r['season']}/{r['squad']} {r['points']:.0f}" for r in done if r["advice"] == kind))


if __name__ == "__main__":
    main()
