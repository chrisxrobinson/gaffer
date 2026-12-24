"""Are plans still as good as they were, and is the projection still as accurate? Part of make check.

    python evals/check.py           fails if anything got worse
    python evals/check.py --save    records today's scores as the ones to beat, after a change that moved them on purpose
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from cases import FOLDER, cases, snapshot
from season import SEASONS, Season

from gaffer.check import broken_rules
from gaffer.plan import Planner
from gaffer.points import project
from gaffer.solve import HORIZON, Limits, Unsolved, follow, score, solve
from gaffer.state import inputs_from, team_from

WORSE = 0.5  # points of plan score that count as worse
LESS_ACCURATE = 0.003
ACCURACY = FOLDER / "accuracy.json"


def case(c: dict) -> tuple[float | None, list[str]]:
    """The score of the best plan without chips, and anything wrong with it."""
    s = snapshot(c)
    inputs, team = inputs_from(s), team_from(s, left=c.get("free_transfers"))
    asked = c.get("limits", {})
    limits = Limits(keep=tuple(asked.get("keep", ())), max_hits=asked.get("max_hits"))
    proj = project(inputs, HORIZON)
    try:
        steps = solve(inputs, proj, team, limits=limits)
    except Unsolved as e:
        return None, [f"not solved: {e}"]
    wrong = broken_rules(steps, inputs, team)
    wrong += [f"sold {t['out']}, who was to be kept" for step in steps for t in step["transfers"] if t["out"] in limits.keep]
    if limits.max_hits is not None and any(week["hits"] > limits.max_hits for week in follow(steps, inputs, team)):
        wrong.append(f"more than {limits.max_hits} hits")
    return round(score(steps, inputs, proj, team), 2), wrong


def chips(c: dict, pool: ProcessPoolExecutor) -> tuple[None, list[str]]:
    """The best plan with chips. `chips` lists those that must be played, each with the weeks that make sense."""
    s = snapshot(c)
    inputs, team = inputs_from(s), team_from(s)
    planner = Planner(inputs, project(inputs, HORIZON), team, run=lambda tasks: [f.result() for f in [pool.submit(t) for t in tasks]])
    steps = planner.best()[0].steps
    played = {step["chip"]: step["gw"] for step in steps if step["chip"]}
    return None, broken_rules(steps, inputs, team) + [f"{name} should be played in {weeks}: {played}" for name, weeks in c["chips"].items() if played.get(name) not in weeks]


def accuracy(name: str) -> tuple[float, list[str]]:
    """How closely projections follow real points a week later, over players expected to score something."""
    season, expected, scored = Season(name), [], []
    for gw in season.gws[1::2]:
        xp, (points, _) = project(season.inputs_at(gw), 1).xp, season.actual(gw)
        ids = [p for p in xp if xp[p][gw] > 1.5]
        expected += [xp[p][gw] for p in ids]
        scored += [points.get(p, 0.0) for p in ids]
    return round(float(np.corrcoef(expected, scored)[0, 1]), 4), []


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--save", action="store_true")
    save = ask.parse_args().save
    all_cases, before = cases(), json.loads(ACCURACY.read_text()) if ACCURACY.exists() else {}
    jobs = [("accuracy " + name, accuracy, name, before.get(name), LESS_ACCURATE) for name in SEASONS]
    jobs += [(c["id"], case, c, c["score"], WORSE) for c in all_cases]
    failed, now = False, {}

    def report(name: str, value: float | None, wrong: list[str]) -> None:
        nonlocal failed
        now[name] = value
        failed |= bool(wrong)
        print(f"{'WRONG' if wrong else 'ok   '} {name:30} {'' if value is None else value}  {'; '.join(wrong)}", flush=True)

    with ProcessPoolExecutor(int(os.environ.get("GAFFER_WORKERS", os.cpu_count() or 1))) as pool:
        for c in all_cases:
            if "chips" in c:
                report("chips " + c["id"], *chips(c, pool))
        for (name, _, _, was, margin), result in zip(jobs, [pool.submit(work, what) for _, work, what, _, _ in jobs]):
            value, wrong = result.result()
            if not save and was is not None and value is not None and value < was - margin:
                wrong.append(f"was {was}")
            report(name, value, wrong)
    if save:
        ACCURACY.write_text(json.dumps({name: now["accuracy " + name] for name in SEASONS}, indent=1) + "\n")
        (FOLDER / "cases.json").write_text("[\n" + ",\n".join(json.dumps(c | {"score": now[c["id"]]}, ensure_ascii=False) for c in all_cases) + "\n]\n")
    sys.exit(failed)


if __name__ == "__main__":
    main()
