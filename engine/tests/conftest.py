import csv
import gzip
import json
from functools import cache
from pathlib import Path

import cases

from gaffer import rules

DATA = Path(__file__).parent / "data"


def load(name):
    """JSON, JSON lines or CSV, compressed or not."""
    opener = gzip.open if name.endswith(".gz") else open
    with opener(DATA / name, "rt", encoding="utf-8") as f:
        if ".csv" in name:
            return list(csv.DictReader(f))
        return [json.loads(line) for line in f] if ".jsonl" in name else json.load(f)


@cache
def _saved(team, base):
    return json.dumps(cases.snapshot({"id": "test", "data": base, "team": team}))


def saved(team="a", base="2026-27-gw6"):
    """A real snapshot from before gameweek 6 of 2026/27, free to change. Team "a" had just played its Free Hit."""
    return json.loads(_saved(team, base))


RULES = rules.Rules.from_bootstrap(saved()["bootstrap"])
