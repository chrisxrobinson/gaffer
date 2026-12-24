"""What is known at one deadline: every player's record so far, the fixtures, and the manager's team.

`inputs_from` reads a snapshot. The season replay builds the same `Inputs` from past seasons, so live
advice and replays run the same model.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import rules as R
from .strength import Match, team_key

RECENT_GWS = 6
CHIP_LABELS = {"wildcard": "Wildcard", "freehit": "Free Hit", "bboost": "Bench Boost", "3xc": "Triple Captain"}


class UserError(ValueError):
    """Something the manager can put right, such as an unknown player. The message is shown to them."""


@dataclass
class PlayerData:
    id: int
    team: int
    element_type: int
    now_cost: int
    name: str = ""
    status: str = "a"
    chance: int | None = None  # of playing the next round, in percent
    news: str = ""
    selected: float = 0.0
    totals: dict = field(default_factory=dict)  # this season; `games` is his team's matches
    recent: list = field(default_factory=list)  # the last RECENT_GWS weeks, oldest first: {gw, games, minutes, starts}


@dataclass
class Inputs:
    next_gw: int
    deadline: datetime | None
    players: dict[int, PlayerData]
    team_names: dict[int, str]
    fixtures: list
    scoring: R.Scoring
    rules: R.Rules
    odds: list = field(default_factory=list)  # {home, away, odds} for upcoming matches
    matches: list = field(default_factory=list)  # every finished match we have, this season and last
    prev_matches: list = field(default_factory=list)
    last_gw: int = 38
    club_codes: dict[int, str] = field(default_factory=dict)

    def horizon(self, weeks: int) -> list[int]:
        return list(range(self.next_gw, min(self.next_gw + weeks, self.last_gw + 1)))


def number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def parse_time(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text).astimezone(timezone.utc).replace(tzinfo=None) if text else None


def matches_from_results(rows: Sequence[Mapping]) -> list[Match]:
    """football-data.co.uk results. Its dates are dd/mm/yyyy, with two-digit years in old files."""
    out = []
    for r in rows:
        if r.get("hg") is None or r.get("ag") is None:
            continue
        d, m, y = (int(x) for x in r["date"].split("/"))
        hh, mm = (int(x) for x in (r.get("time") or "12:00").split(":")[:2])
        when = datetime(y + 2000 if y < 100 else y, m, d, hh, mm)
        out.append(Match(when, team_key(r["home"]), team_key(r["away"]), int(r["hg"]), int(r["ag"]), r.get("hxg"), r.get("axg")))
    return out


def matches_from_fixtures(fixtures: Sequence[Mapping], team_names: Mapping[int, str], xg: Mapping[tuple, tuple]) -> list[Match]:
    out = []
    for f in fixtures:
        if f.get("finished") and f.get("team_h_score") is not None and f.get("kickoff_time"):
            pair = team_key(team_names[f["team_h"]]), team_key(team_names[f["team_a"]])
            out.append(Match(parse_time(f["kickoff_time"]), *pair, int(f["team_h_score"]), int(f["team_a_score"]), *xg.get(pair, (None, None))))
    return out


def next_event(bootstrap: Mapping) -> Mapping:
    event = next((e for e in bootstrap["events"] if e.get("is_next")), None)
    if event is None:
        raise UserError("There is no next gameweek: the season is over or hasn't opened yet.")
    return event


STATS = {"minutes": "minutes", "starts": "starts", "xg": "expected_goals", "xa": "expected_assists", "goals": "goals_scored",
         "assists": "assists", "saves": "saves", "bonus": "bonus", "defcon": "defensive_contribution"}


def inputs_from(snapshot: Mapping) -> Inputs:
    b, fixtures = snapshot["bootstrap"], snapshot["fixtures"]
    event = next_event(b)
    gw = event["id"]
    team_names = {t["id"]: t["name"] for t in b["teams"]}
    games = dict.fromkeys(team_names, 0)
    for f in fixtures:
        if f.get("finished") and f.get("event") and f["event"] < gw:
            games[f["team_h"]] += 1
            games[f["team_a"]] += 1

    players = {
        e["id"]: PlayerData(
            e["id"], e["team"], e["element_type"], e["now_cost"], e["web_name"], e["status"], e.get("chance_of_playing_next_round"),
            e.get("news") or "", number(e.get("selected_by_percent")), {"games": games[e["team"]], **{k: number(e.get(column)) for k, column in STATS.items()}},
        )
        for e in b["elements"]
    }
    for week in range(max(1, gw - RECENT_GWS), gw):
        live = snapshot["live"].get(str(week))
        if live is None:
            continue
        counts = R.fixture_counts(fixtures, week, team_names)
        for p in players.values():
            if counts[p.team]:
                minutes, starts = live.get(str(p.id), (0, 0))
                p.recent.append({"gw": week, "games": counts[p.team], "minutes": minutes, "starts": starts})

    # FPL has this season's scores and football-data.co.uk adds xG to them. Last season comes only from there.
    results = snapshot["odds"]["results"]
    this_season = {(team_key(r["home"]), team_key(r["away"])): (r.get("hxg"), r.get("axg")) for r in results["current"]}
    return Inputs(
        next_gw=gw, deadline=parse_time(event["deadline_time"]), players=players, team_names=team_names, fixtures=fixtures,
        scoring=R.Scoring.from_bootstrap(b), rules=R.Rules.from_bootstrap(b), odds=snapshot["odds"]["fixtures"],
        matches=matches_from_fixtures(fixtures, team_names, this_season), prev_matches=matches_from_results(results["previous"]),
        last_gw=max(e["id"] for e in b["events"]), club_codes={t["id"]: t["short_name"] for t in b["teams"]},
    )


# --- The manager's team. Neither free transfers nor selling prices are public, so both are worked out ---


@dataclass
class Team:
    squad: list[int]
    sell: dict[int, int]
    bank: int
    free_transfers: int
    gw: int
    chips_used: list = field(default_factory=list)  # {name, event}
    notes: list[str] = field(default_factory=list)


def free_transfers(rows: Sequence[Mapping], chips_used: Sequence[Mapping], rules: R.Rules) -> tuple[int, list[str]]:
    """Replays the manager's gameweeks. A week that cost points shows how many were really free, which corrects the count."""
    rows = sorted(rows, key=lambda r: r["event"])
    chips = {c["event"]: c["name"] for c in chips_used}
    free, previous, notes = 1, rows[0]["event"] if rows else 0, []
    for r in rows[1:]:
        gw, made, cost = r["event"], r["event_transfers"], r["event_transfers_cost"]
        for _ in range(previous + 1, gw):
            free = R.next_free_transfers(free, 0, None, rules)
        if cost != R.hit_cost(free, made, chips.get(gw), rules) and chips.get(gw) not in R.TRANSFER_CHIPS:
            really = made - cost // rules.hit_cost
            notes.append(f"Gameweek {gw} cost {cost} points for {made} transfers, so there were {really} free, not {free}.")
            free = really
        free, previous = R.next_free_transfers(free, made, chips.get(gw), rules), gw
    return free, notes


LETTERS = str.maketrans({"Ø": "O", "ø": "o", "ð": "d", "Ð": "D", "ł": "l", "Ł": "L", "ı": "i", "æ": "ae", "ß": "ss"})


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(LETTERS))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split()).casefold()


def find_player(name: str | int, bootstrap: Mapping, squad: Sequence[int] = ()) -> int:
    """A player's id from his id or name. If several share a name, one in `squad` wins."""
    elements = {e["id"]: e for e in bootstrap["elements"]}
    if re.fullmatch(r"\d+", str(name).strip()):
        if int(name) in elements:
            return int(name)
        raise UserError(f"There is no player with id {name}.")
    want = _plain(str(name))
    for key in (lambda e: e["web_name"], lambda e: f"{e['first_name']} {e['second_name']}", lambda e: e["second_name"]):
        found = [i for i, e in elements.items() if _plain(key(e)) == want]
        found = [i for i in found if i in squad] or found
        if len(found) == 1:
            return found[0]
        if found:
            clubs = {t["id"]: t["short_name"] for t in bootstrap["teams"]}
            raise UserError(f"More than one player is called {name}: " + ", ".join(f"{elements[i]['web_name']} of {clubs[elements[i]['team']]} (id {i})" for i in found))
    raise UserError(f"There is no player called {name}. Use the name FPL shows.")


def purchase_prices(squad: Sequence[int], transfers: Sequence[Mapping], elements: Mapping[int, Mapping], *, until: int, free_hits: set[int], started: int) -> dict[int, int | None]:
    """The price of the latest transfer in, ignoring Free Hit weeks. A player held since gameweek 1 cost his opening price."""
    bought = {t["element_in"]: t["element_in_cost"] for t in sorted(transfers, key=lambda t: (t["event"], t.get("time", "")))
              if t["event"] <= until and t["event"] not in free_hits}
    opening = {p: elements[p]["now_cost"] - elements[p].get("cost_change_start", 0) if started <= 1 else None for p in squad}
    return {p: bought.get(p, opening[p]) for p in squad}


def team_from(snapshot: Mapping, *, left: int | None = None, made: Sequence[Mapping] = ()) -> Team:
    """The squad, money and free transfers the next gameweek starts from.

    `made` are transfers already made this week, {out, in}. `left` is how many free transfers remain after
    those. FPL shows neither publicly.
    """
    b, history = snapshot["bootstrap"], snapshot["history"]
    rules, gw = R.Rules.from_bootstrap(b), next_event(b)["id"]
    elements = {e["id"]: e for e in b["elements"]}
    notes = []

    picks = snapshot.get("picks")
    if picks and picks.get("active_chip") == "freehit":
        picks = snapshot.get("picks_before_free_hit")
    if not picks:
        raise UserError("This team has no squad from a finished gameweek yet, so there is nothing to plan from.")
    squad = [p["element"] for p in sorted(picks["picks"], key=lambda p: p["position"])]
    bank, basis = picks["entry_history"]["bank"], picks["entry_history"]["event"]

    prices = purchase_prices(squad, snapshot["transfers"], elements, until=basis, started=snapshot["entry"].get("started_event") or 1,
                             free_hits={c["event"] for c in history["chips"] if c["name"] == "freehit"})
    sell = {p: elements[p]["now_cost"] if paid is None else R.selling_price(paid, elements[p]["now_cost"], rules) for p, paid in prices.items()}
    if unknown := [elements[p]["web_name"] for p, paid in prices.items() if paid is None]:
        notes.append(f"What you paid for {', '.join(unknown)} isn't known, because the team started late. Their current price is used.")

    free, corrections = free_transfers(history["current"], history["chips"], rules)
    notes += corrections
    for t in made:
        out, into = find_player(t["out"], b, squad), find_player(t["in"], b)
        if out not in squad:
            raise UserError(f"{elements[out]['web_name']} isn't in the squad.")
        if into in squad:
            raise UserError(f"{elements[into]['web_name']} is already in the squad.")
        if elements[out]["element_type"] != elements[into]["element_type"]:
            raise UserError(f"{elements[out]['web_name']} and {elements[into]['web_name']} play in different positions.")
        bank += sell.pop(out) - elements[into]["now_cost"]
        sell[into] = elements[into]["now_cost"]
        squad[squad.index(out)] = into
    if bank < 0:
        raise UserError(f"Those transfers cost £{-bank / 10:.1f}m more than there is.")
    if left is None:
        free = max(free - len(made), 0)
    elif 0 <= left <= rules.max_free_transfers:
        free = left
    else:
        raise UserError(f"There can be 0 to {rules.max_free_transfers} free transfers, not {left}.")
    return Team(squad, sell, bank, free, gw, list(history["chips"]), notes)
