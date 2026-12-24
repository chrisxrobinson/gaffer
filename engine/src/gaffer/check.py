"""Does a plan break any of FPL's rules? Written apart from the solver, and run on every plan before it is shown."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from . import rules as R
from .state import Inputs, Team


def broken_rules(steps: Sequence[Mapping], inputs: Inputs, team: Team) -> list[str]:
    rules, pool = inputs.rules, inputs.players
    players = {i: R.Player(i, p.team, p.element_type) for i, p in pool.items()}
    keeper = next(t for t, n in rules.positions.items() if n == "GKP")
    squad, sell, bank, used = list(team.squad), dict(team.sell), team.bank, list(team.chips_used)
    out = []
    for n, s in enumerate(steps):
        gw, before = inputs.next_gw + n, (list(squad), dict(sell), bank)
        say = lambda text: out.append(f"Gameweek {gw}: {text}")  # noqa: B023
        if s["gw"] != gw:
            say(f"the plan has gameweek {s['gw']} here")
        for t in s["transfers"]:
            if t["out"] not in squad or t["in"] in squad or t["in"] not in pool:
                say(f"transfer {t['out']} to {t['in']} isn't possible")
                continue
            bank += sell.pop(t["out"]) - pool[t["in"]].now_cost
            sell[t["in"]] = pool[t["in"]].now_cost
            squad[squad.index(t["out"])] = t["in"]
        if bank < 0:
            say(f"£{-bank / 10:.1f}m over budget")
        for v in R.check_squad(squad, players, rules, before=before[0], team_names=inputs.team_names):
            say(v.message)
        if s["chip"]:
            for v in R.chip_violations([s["chip"]], gw, rules, used):
                say(v.message)
            used.append({"name": s["chip"], "event": gw})

        xi, bench = s["xi"], s["bench"]
        if sorted([*xi, *bench]) != sorted(squad):
            say("the line-up and bench aren't the squad")
        for v in R.formation_violations((pool[p].element_type for p in xi), rules):
            say(v.message)
        if pool[bench[0]].element_type != keeper:
            say("the reserve goalkeeper isn't first on the bench")
        if s["captain"] not in xi or s["vice_captain"] not in xi or s["captain"] == s["vice_captain"]:
            say("the captain and vice-captain must be two different starters")
        if s["chip"] == "freehit":
            squad, sell, bank = before
    return out
