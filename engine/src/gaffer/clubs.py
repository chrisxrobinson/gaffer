"""Clubs as someone reading their team news needs them: the next matches, and who might play in them."""

from __future__ import annotations

from collections.abc import Mapping

from .minutes import availability, baseline, expected_minutes, position_defaults
from .solve import HORIZON
from .state import find_player, inputs_from

REGULAR = 10  # expected minutes, when fit, that make a player worth news


def clubs(request: Mapping) -> dict:
    """The clubs of the named players, and all their regulars. Minutes are for one match, before any news is added.

    `fit` is what a player's record alone suggests. `minutes` is that after FPL's flag. A long absence lowers both, so
    a flagged player is listed whatever they are.
    """
    snapshot = request["snapshot"]
    bootstrap, inputs = snapshot["bootstrap"], inputs_from(snapshot)
    gws, defaults = inputs.horizon(HORIZON), position_defaults(inputs.players)
    wanted = sorted({inputs.players[find_player(n, bootstrap)].team for n in request["names"]})
    full_name = {e["id"]: f"{e['first_name']} {e['second_name']}" for e in bootstrap["elements"]}

    def match(f: Mapping, team: int) -> dict:
        home = f["team_h"] == team
        return {"gameweek": f["event"], "kickoff": f["kickoff_time"], "against": inputs.team_names[f["team_a" if home else "team_h"]], "home": home}

    def player(pid: int) -> dict | None:
        p = inputs.players[pid]
        base = baseline(p, defaults)
        if p.status == "u" or (base.xmins < REGULAR and (p.status == "a" or not p.totals["minutes"])):
            return None
        minutes = {gw: round(expected_minutes(base, availability(p.status, p.chance, k)).xmins) for k, gw in enumerate(gws)}
        return {"id": pid, "name": p.name, "full_name": full_name[pid], "position": inputs.rules.positions[p.element_type], "status": p.status, "chance": p.chance,
                "flag": p.news, "owned_by": p.selected, "fit": round(base.xmins), "minutes": minutes}

    return {"season": snapshot["odds"]["season"], "gameweek": gws[0], "clubs": [{
        "club": inputs.club_codes[t], "name": inputs.team_names[t],
        "matches": [match(f, t) for f in sorted(inputs.fixtures, key=lambda f: f["kickoff_time"] or "") if f["event"] in gws and t in (f["team_h"], f["team_a"])],
        "players": [found for pid, p in inputs.players.items() if p.team == t and (found := player(pid))],
    } for t in wanted]}
