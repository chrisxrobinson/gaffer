"""Up to five plans for one team: the best, real alternatives to it, and making no transfers this week."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import partial

from . import chips as C
from . import rules as R
from .check import broken_rules
from .points import Projection, project
from .solve import DECAY, HORIZON, Limits, Unsolved, follow, free_hit, hold, points, score, solve, stay
from .state import CHIP_LABELS, Inputs, Team, UserError, find_player, inputs_from, parse_time, team_from

WORKERS = int(os.environ.get("GAFFER_WORKERS", min(4, os.cpu_count() or 1)))
TRIED = 3  # how many of the most promising chip schedules get an exact solve


@dataclass
class Plan:
    label: str
    steps: list[dict]
    value: float = 0.0  # only for comparing plans
    solved: bool = True


def attempt(*args, **options) -> list[dict] | None:
    try:
        return solve(*args, **options)
    except Unsolved:
        return None


@dataclass
class Planner:
    inputs: Inputs
    proj: Projection
    team: Team
    limits: Limits = Limits()
    fixed: Mapping[int, str] = field(default_factory=dict)  # chips the manager wants played, by week
    saved: Sequence[str] = ()  # chips the manager wants kept
    run: Callable[[list[Callable]], list] = lambda tasks: [task() for task in tasks]

    def __post_init__(self):
        self.gws = self.proj.gws[:HORIZON]
        self.left = C.left(self.inputs.rules, self.team.chips_used, self.inputs.next_gw)
        asked = lambda c: c.name in self.saved or any(n == c.name and c.start_event <= g <= c.stop_event for g, n in self.fixed.items())
        self.open = [c for c in self.left if not asked(c)]
        self.rebuilds: dict[int, float] = {}  # what a Wildcard in each week gains, once worked out
        self.best_weeks: dict[tuple[int, int], float] = {}  # points of the best Free Hit squad, by week and money

    def task(self, chips: Mapping[int, str], **options) -> Callable[[], list[dict] | None]:
        return partial(attempt, self.inputs, self.proj, self.team, chips=dict(chips), limits=self.limits, **options)

    def score(self, steps: Sequence[Mapping]) -> float:
        return score(steps, self.inputs, self.proj, self.team)

    def gain(self, steps: Sequence[Mapping], gw: int, chip: str) -> float:
        """What a chip adds in the week it is played, in points."""
        k = self.gws.index(gw)
        if chip == "wildcard":
            return self.rebuilds.get(gw, 0.0)
        if chip == "3xc":
            return self.proj.xp[steps[k]["captain"]][gw]
        if chip == "bboost":
            return sum(self.proj.xp[p][gw] for p in steps[k]["bench"])
        state = follow(steps[: k + 1], self.inputs, self.team)[k]
        week = lambda squad: points(stay(gw, squad, self.inputs, self.proj), self.proj)
        key = gw, state["funds"]
        if key not in self.best_weeks:
            self.best_weeks[key] = week(free_hit(*key, self.inputs, self.proj, self.limits))
        return self.best_weeks[key] - week(state["start"])

    def value(self, steps: Sequence[Mapping]) -> float:
        """A plan's score, plus the worth of chips it leaves for later. So that waiting isn't penalised, a chip counts in full
        however late it is played."""
        total = self.score(steps)
        played = {s["gw"]: s["chip"] for s in steps if s["chip"]}
        for gw, chip in played.items():
            now = DECAY ** self.gws.index(gw)
            if chip == "wildcard":
                now = 1 / C.wildcard_scale(gw, self.gws, self.inputs.last_gw)
            total += (1 - now) * self.gain(steps, gw, chip)
        return total + C.unplayed_value(self.open, played, self.gws)

    def plans(self) -> list[Plan]:
        ready = self.best()
        return [ready[0], *self.alternatives(ready[0], ready[1:])] if ready[0].solved else ready

    def best(self) -> list[Plan]:
        """The best plan, then the runners-up that differ only in when chips are played."""
        weeks = [g for g in C.wildcard_weeks(self.open, self.gws) if g not in self.fixed]
        solved = self.run([self.task(self.fixed), *(self.task({**self.fixed, g: "wildcard"}) for g in weeks)])
        bases = {g: steps for g, steps in zip([None, *weeks], solved) if steps}
        if None not in bases:
            return [Plan("No transfers", hold(self.inputs, self.proj, self.team), solved=False)]
        worth = {g: self.score(steps) for g, steps in bases.items()}
        self.rebuilds = {g: (w - worth[None]) * C.wildcard_scale(g, self.gws, self.inputs.last_gw) for g, w in worth.items() if g}

        values = {g: worth[None] + self.rebuilds.get(g, 0.0) for g in bases}
        ranked = C.schedules(values, self.open, self.fixed, self.gws, lambda base, chip, gw: self.gain(bases[base], gw, chip))
        first = lambda chips: chips.get(self.gws[0])
        tried = ranked[:TRIED] + [s for s in ranked if first(s.by_week) != first(ranked[0].by_week)][:1]
        ready = [Plan("Best", steps, self.value(steps)) for steps in self.run([self.task(s.by_week) for s in tried]) if steps]
        return sorted(ready or [Plan("Best", bases[None], self.value(bases[None]))], key=lambda p: -p.value)

    def alternatives(self, best: Plan, others: Sequence[Plan]) -> Iterator[Plan]:
        week, chips = best.steps[0], {s["gw"]: s["chip"] for s in best.steps if s["chip"]}
        rebuilding = week["chip"] in R.TRANSFER_CHIPS
        later = {g: c for g, c in chips.items() if not (rebuilding and g == week["gw"])}
        tasks = [self.task(later, no_transfers_now=True)]
        if week["chip"] != "freehit":
            tasks.append(self.task(chips, unlike=week))
        still, different = [*self.run(tasks), None][:2]

        shown = [week]
        choice = lambda s: (s["chip"], set(s["xi"]), s["captain"])
        candidates = [Plan(f"Play the {CHIP_LABELS[c]} now" if (c := p.steps[0]["chip"]) else "Keep the chips for later", p.steps, p.value) for p in others if p.steps[0]["chip"] != week["chip"]][:1]
        if different:
            candidates.append(Plan("Different players", different, self.value(different)))
        for plan in candidates:
            if all(choice(plan.steps[0]) != choice(s) for s in shown):
                shown.append(plan.steps[0])
                yield plan
        if still and (week["transfers"] or rebuilding):
            yield Plan("No transfers", still, self.value(still))


# --- The command


@contextmanager
def workers() -> Iterator[Callable[[list[Callable]], list]]:
    with ProcessPoolExecutor(WORKERS) as pool:
        yield lambda tasks: [f.result() for f in [pool.submit(t) for t in tasks]]


def overrides(request: Mapping, bootstrap: Mapping, squad: Sequence[int] = ()) -> dict[int, dict[int | None, float]]:
    """Expected minutes from the news, except for players the manager has given minutes for."""

    def read(rows: Sequence[Mapping]) -> dict[int, dict[int | None, float]]:
        out: dict[int, dict[int | None, float]] = {}
        for m in rows:
            out.setdefault(find_player(m["player"], bootstrap, squad), {})[m.get("gameweek")] = float(m["minutes"])
        return out

    ignored = {find_player(n, bootstrap, squad) for n in request.get("ignore_news") or []}
    return {p: m for p, m in read(request.get("news") or []).items() if p not in ignored} | read(request.get("minutes") or [])


def chips_asked(request: Mapping, planner_rules: R.Rules, team: Team, gws: Sequence[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    for ask in request.get("play") or []:
        gw = ask.get("gameweek") or gws[0]
        if gw not in gws:
            raise UserError(f"Plans cover gameweeks {gws[0]} to {gws[-1]}, so a chip can't be set for gameweek {gw}.")
        used = [*team.chips_used, *({"name": n, "event": g} for g, n in out.items())]
        if gw in out or (problems := R.chip_violations([ask["chip"]], gw, planner_rules, used)):
            raise UserError(f"The {CHIP_LABELS[ask['chip']]} can't be played in gameweek {gw}: " + (f"the {CHIP_LABELS[out[gw]]} is already there." if gw in out else problems[0].message))
        out[gw] = ask["chip"]
    return out


def plan(request: Mapping, now: datetime | None = None) -> dict:
    """`request` holds a snapshot and what the manager or the news has added to it. See docs/architecture.md."""
    snapshot = request["snapshot"]
    bootstrap, inputs = snapshot["bootstrap"], inputs_from(snapshot)
    team = team_from(snapshot, left=request.get("free_transfers"), made=request.get("made") or [])
    proj = project(inputs, HORIZON, overrides(request, bootstrap, team.squad))
    find = lambda key: tuple(find_player(p, bootstrap, team.squad) for p in request.get(key) or [])
    limits = Limits(find("keep"), find("avoid"), request.get("max_hits"))
    if strangers := [inputs.players[p].name for p in limits.keep if p not in team.squad]:
        raise UserError(f"{', '.join(strangers)} can't be kept: not in the squad.")
    fixed = chips_asked(request, inputs.rules, team, proj.gws)
    notes = [*team.notes, *snapshot["notes"]]
    planner = Planner(inputs, proj, team, limits, fixed, request.get("save") or [])

    left = inputs.deadline - (now or datetime.now(timezone.utc).replace(tzinfo=None))
    if snapshot["stale"]:
        notes.append(f"FPL isn't answering ({snapshot['stale']}), so this uses the data from {snapshot['fetched_at']}.")
    if snapshot["stale"] and left < timedelta(hours=1):
        notes.append("The deadline is less than an hour away and the team may have changed, so no transfers are suggested.")
        plans = [Plan("No transfers", hold(inputs, proj, team))]
    else:
        with workers() as run:
            planner.run = run
            plans = planner.plans()
    if not plans[0].solved:
        notes.append("The solver ran out of time, so there is no transfer advice: only the best line-up and captain from the current squad.")
    return describe(plans, planner, notes)


def describe(plans: Sequence[Plan], planner: Planner, notes: Sequence[str]) -> dict:
    inputs, proj, team = planner.inputs, planner.proj, planner.team
    out = []
    for letter, p in zip("ABCDE", plans):
        if problems := broken_rules(p.steps, inputs, team):
            raise RuntimeError(f"Plan {letter} breaks the rules: {'; '.join(problems)}")
        weeks = []
        for s, state in zip(p.steps, follow(p.steps, inputs, team)):
            cost = state["hits"] * inputs.rules.hit_cost
            weeks.append({"gameweek": s["gw"], **{k: s[k] for k in ("chip", "transfers", "xi", "bench", "captain")}, "vice": s["vice_captain"],
                          "free_transfers": state["free"], "hits": state["hits"], "bank": state["bank"], "points": round(points(s, proj) - cost, 1)})
        out.append({"id": letter, "label": p.label, "solved": p.solved, "total": round(sum(w["points"] for w in weeks), 1),
                    "behind": round(plans[0].value - p.value, 1), "chips": chip_plan(p, planner), "weeks": weeks})
    current = stay(inputs.next_gw, team.squad, inputs, proj)
    used = {p for plan in out for w in plan["weeks"] for p in [*w["xi"], *w["bench"], *(t["out"] for t in w["transfers"])]}
    return {"gameweek": inputs.next_gw, "deadline": inputs.deadline.isoformat() + "Z", "free_transfers": team.free_transfers, "bank": team.bank,
            "squad": team.squad, "unchanged": {"xi": current["xi"], "bench": current["bench"], "captain": current["captain"], "vice": current["vice_captain"]}, "notes": list(notes), "plans": out, "players": {p: card(p, inputs, proj) for p in sorted(used | set(team.squad))}}


def chip_plan(p: Plan, planner: Planner) -> list[dict]:
    """What happens to each chip that is left: played in a week, held for later, or let go."""
    played = {s["chip"]: s["gw"] for s in p.steps if s["chip"]}
    out = []
    for c in planner.left:
        entry = {"chip": c.name, "from": c.start_event, "until": c.stop_event}
        if c.start_event <= played.get(c.name, 0) <= c.stop_event:
            gw = played[c.name]
            out.append({**entry, "action": "play", "gameweek": gw, "gain": round(planner.gain(p.steps, gw, c.name), 1)})
        elif c.stop_event <= planner.gws[-1]:
            out.append({**entry, "action": "drop"})
        else:
            out.append({**entry, "action": "hold", "gain": round(C.held_value([c.name], max(planner.gws[-1] + 1, c.start_event)), 1)})
    return out


def card(pid: int, inputs: Inputs, proj: Projection) -> dict:
    p, names = inputs.players[pid], inputs.club_codes
    matches = {gw: [f"{names[f.away]} (H)" if f.home == p.team else f"{names[f.home]} (A)" for f in proj.fixtures if f.gw == gw and p.team in (f.home, f.away)] for gw in proj.gws}
    return {"name": p.name, "club": names[p.team], "position": inputs.rules.positions[p.element_type], "price": p.now_cost, "owned_by": p.selected, "news": p.news,
            "minutes": round(proj.minutes[pid][proj.gws[0]]), "points": {g: round(x, 1) for g, x in proj.xp[pid].items()}, "fixtures": matches}


def players(request: Mapping) -> dict:
    """The projection for named players, or the ten best in a position up to a price."""
    snapshot = request["snapshot"]
    bootstrap, inputs = snapshot["bootstrap"], inputs_from(snapshot)
    proj = project(inputs, HORIZON, overrides(request, bootstrap))
    if request.get("names"):
        ids = [find_player(n, bootstrap) for n in request["names"]]
    else:
        fits = lambda p: inputs.rules.positions[p.element_type] == request["position"] and p.now_cost <= 10 * request.get("max_price", 99) and p.status != "u"
        ids = sorted((i for i, p in inputs.players.items() if fits(p)), key=lambda i: -sum(proj.xp[i].values()))[:10]
    first = proj.gws[0]
    return {"gameweek": first, "players": [{**card(i, inputs, proj), "parts": {k: round(v, 2) for k, v in proj.parts[i][first].items() if round(v, 2)}} for i in ids]}
