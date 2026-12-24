"""When to play each chip. All of them are decided together, because only one can be played a week.

A chip is worth its gain in the week it is played. One still unplayed when the plan ends is worth what chips held at that
point went on to gain in past seasons, which falls to nothing as they expire (`chip_values.json`, from `make season`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import combinations, permutations
from pathlib import Path

from . import rules as R
from .solve import DECAY, HORIZON

FAR = 3  # a Wildcard later than this many weeks ahead is only considered if it would otherwise expire


@cache
def _values() -> dict[str, list[float]]:
    return json.loads(Path(__file__).with_name("chip_values.json").read_text())


def held_value(names: Iterable[str], gw: int) -> float:
    """What this set of chips, all from one half of the season, is worth if still unplayed before `gw`."""
    key = "+".join(sorted(names))
    return _values()[key][gw - 1] if key and gw <= 38 else 0.0


def left(rules: R.Rules, used: Iterable[Mapping], gw: int) -> list[R.ChipState]:
    return [c for c in R.chip_status(rules, used, gw) if c.used_in is None and c.stop_event >= gw]


def wildcard_weeks(chips: Sequence[R.ChipState], gws: Sequence[int]) -> list[int]:
    chip = next((c for c in chips if c.name == "wildcard"), None)
    if chip is None:
        return []
    expires = chip.stop_event <= gws[-1]
    return [g for k, g in enumerate(gws) if chip.start_event <= g <= chip.stop_event and (expires or k <= FAR)]


def wildcard_scale(gw: int, gws: Sequence[int], last_gw: int) -> float:
    """A Wildcard late in the plan has few weeks left in which to show its gain. This scales the gain to a full run of weeks,
    seen from the day it is played."""
    seen = sum(DECAY**k for k, g in enumerate(gws) if g >= gw)
    return sum(DECAY**k for k in range(min(HORIZON, last_gw - gw + 1))) / seen


@dataclass(frozen=True)
class Schedule:
    chips: tuple[tuple[int, str], ...]  # (gameweek, chip), in order
    value: float

    @property
    def by_week(self) -> dict[int, str]:
        return dict(self.chips)


def unplayed_value(chips: Sequence[R.ChipState], played: Mapping[int, str], gws: Sequence[int]) -> float:
    """The worth, at the end of the plan, of every chip the plan could have played but didn't."""
    total = 0.0
    for half in {c.half for c in chips if c.start_event <= gws[-1]}:
        rest = {c.name for c in chips if c.half == half and c.stop_event > gws[-1] and not any(c.name == n and c.start_event <= g <= c.stop_event for g, n in played.items())}
        total += held_value(rest, gws[-1] + 1)
    return total


def _assign(chips: Sequence[R.ChipState], gws: Sequence[int]) -> Iterator[dict[int, str]]:
    """Every way to play some of the one-week chips in different weeks."""
    for n in range(len(chips) + 1):
        for some in combinations(chips, n):
            for weeks in permutations(gws, n):
                if all(c.start_event <= g <= c.stop_event for c, g in zip(some, weeks)):
                    yield {g: c.name for c, g in zip(some, weeks)}


def schedules(bases: Mapping[int | None, float], chips: Sequence[R.ChipState], fixed: Mapping[int, str], gws: Sequence[int],
              gain: Callable[[int | None, str, int], float]) -> list[Schedule]:
    """Every chip schedule, best first. `bases` holds the value of the plan for each Wildcard week (None for no Wildcard),
    and `gain(base, chip, gw)` is what a one-week chip adds to that plan."""
    out = []
    singles = [c for c in chips if c.name != "wildcard"]
    for base, value in bases.items():
        played = {**fixed, **({base: "wildcard"} if base else {})}
        for more in _assign(singles, [g for g in gws if g not in played]):
            plan = {**played, **more}
            hits = sorted(g for g, n in plan.items() if n == "freehit")
            if any(b - a == 1 for a, b in zip(hits, hits[1:])):
                continue
            total = value + sum(gain(base, n, g) for g, n in more.items()) + unplayed_value(chips, plan, gws)
            out.append(Schedule(tuple(sorted(plan.items())), total))
    return sorted(out, key=lambda s: (-s.value, len(s.chips), s.chips))
