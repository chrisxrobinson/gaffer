"""The saved cases: snapshots of real and rebuilt teams at awkward moments, and what a good plan scored for each.

`cases.json` lists them. The 2026/27 ones come from Gaffer's own snapshots, stored beside it without team ids. The others
are rebuilt from the archive in var/history, which isn't ours to publish. Their team is the most-owned squad at the gameweek
it `started`, never changed since, with every chip left.
"""

from __future__ import annotations

import gzip
import json
from functools import cache
from pathlib import Path

from season import BUDGET, RULES, Season, popular_squad, scoring

from gaffer.state import RECENT_GWS, STATS

FOLDER = Path(__file__).parent / "cases"
MANAGERS = 12_000_000  # about how many play, to turn the archive's ownership counts into percentages


def cases() -> list[dict]:
    return json.loads((FOLDER / "cases.json").read_text())


@cache
def _season(name: str) -> Season:
    return Season(name)


def snapshot(case: dict) -> dict:
    out = _saved(case) if "data" in case else _rebuilt(case)
    if news := case.get("news"):
        player = next(e for e in out["bootstrap"]["elements"] if e["id"] == news["player"])
        player |= {"status": news["status"], "chance_of_playing_next_round": news["chance"], "news": news["text"]}
    return out


def _saved(case: dict) -> dict:
    with gzip.open(FOLDER / f"{case['data']}.json.gz") as f:
        data = json.load(f)
    team = data.pop("teams")[case["team"]]
    return {**data, **team, "entry": {"id": 0, "name": case["id"], **team["entry"]}}


def _rebuilt(case: dict) -> dict:
    s, gw, started = _season(case["season"]), case["gw"], case["started"]
    inputs, first = s.inputs_at(gw), s.inputs_at(started)
    elements = []
    for pid, p in sorted(inputs.players.items()):
        name = s.names.get(pid, {"web_name": p.name, "first_name": "", "second_name": p.name})
        weeks = s.rows[pid]
        elements.append({
            "id": pid, **{k: name[k] for k in ("web_name", "first_name", "second_name")}, "team": p.team, "element_type": p.element_type, "now_cost": p.now_cost,
            "cost_change_start": int(p.now_cost - weeks[min(weeks)]["value"]), "status": p.status, "chance_of_playing_next_round": None, "news": "",
            "selected_by_percent": round(100 * p.selected / MANAGERS, 1), **{column: p.totals[k] for k, column in STATS.items()}})
    bootstrap = {
        "events": [{"id": g, "deadline_time": s.deadline[g].strftime("%Y-%m-%dT%H:%M:%SZ"), "finished": g < gw, "data_checked": g < gw, "is_next": g == gw} for g in s.gws],
        "teams": s.teams, "elements": elements, "game_settings": {}, "game_config": {"scoring": scoring(case["season"])},
        "element_types": [{"id": t, "singular_name_short": n, "squad_select": RULES.squad_select[t], "squad_min_play": RULES.min_play[t],
                           "squad_max_play": RULES.max_play[t]} for t, n in RULES.positions.items()],
        "chips": [vars(c) for c in RULES.chips],
    }
    recent = [g for g in s.gws if s.stats_from <= g < gw][-RECENT_GWS:]
    squad = popular_squad(first)
    bank = BUDGET - sum(first.players[p].now_cost for p in squad)
    weeks = [{"event": g, "event_transfers": 0, "event_transfers_cost": 0, "bank": bank} for g in s.gws if started <= g < gw]
    known = {s.pair(f) for f in s.fixtures if f["id"] in s.played(gw)}
    coming = {s.pair(f) for f in s.fixtures if f["event"] == gw}
    return {
        "bootstrap": bootstrap, "fixtures": inputs.fixtures, "stale": None, "notes": [], "fetched_at": None, "transfers": [],
        "live": {str(g): {str(p): [w[g]["minutes"], w[g]["starts"]] for p, w in s.rows.items() if g in w and w[g]["minutes"]} for g in recent},
        "entry": {"id": 0, "name": case["id"], "started_event": started}, "history": {"current": weeks, "chips": []},
        "picks": {"active_chip": None, "entry_history": weeks[-1], "picks": [{"element": p, "position": n + 1} for n, p in enumerate(squad)]},
        "odds": {"season": int(case["season"][:4]), "fetched_at": 0, "fixtures": [r for r in s.results if s.key(r) in coming],
                 "results": {"current": [r for r in s.results if s.key(r) in known], "previous": s.prev_results}},
    }
