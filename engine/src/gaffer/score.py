"""What past advice really scored, once FPL has finished the gameweek."""

from __future__ import annotations

from collections.abc import Mapping

from . import rules as R
from .fetch import NotFound, Unavailable, fpl, trim
from .state import UserError


def lineup_total(lineup: Mapping, live: Mapping, types: Mapping[int, int], rules: R.Rules) -> int:
    """A line-up's points after automatic substitutions, the armband, its chip and any hits."""
    stats = {e["id"]: e["stats"] for e in live["elements"]}
    points = {p: s["total_points"] for p, s in stats.items()}
    played = lambda p: stats.get(p, {}).get("minutes", 0) > 0
    return R.lineup_points(lineup["xi"], lineup["bench"], lineup["captain"], lineup["vice"], lineup.get("chip"), points, played, types, rules,
                           lineup.get("hits", 0) * rules.hit_cost)["points"]


def score(request: Mapping) -> dict:
    """`lineups` maps a name to a line-up from a plan. FPL's own total for the team is added as `actual`."""
    gw = int(request["gameweek"])
    try:
        bootstrap = trim(fpl("bootstrap-static/"))
        event = next(e for e in bootstrap["events"] if e["id"] == gw)
        if not (event["finished"] and event["data_checked"]):
            return {"finished": False}
        live = fpl(f"event/{gw}/live/")
        week = fpl(f"entry/{int(request['team'])}/event/{gw}/picks/", own=True)["entry_history"]
    except NotFound:
        raise UserError(f"FPL has no gameweek {gw} for this team.") from None
    except Unavailable as e:
        raise UserError(f"FPL isn't answering: {e}.") from None
    rules, types = R.Rules.from_bootstrap(bootstrap), {e["id"]: e["element_type"] for e in bootstrap["elements"]}
    points = {name: lineup_total(lineup, live, types, rules) for name, lineup in request["lineups"].items()}
    return {"finished": True, "points": {**points, "actual": week["points"] - week["event_transfers_cost"]}}
