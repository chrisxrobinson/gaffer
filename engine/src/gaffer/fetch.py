"""Takes a snapshot of everything a recommendation needs. Reads FPL's public pages and football-data.co.uk, and writes to neither.

A snapshot is one JSON object. Pass the previous one to reuse what can't have changed, and to fall back on when FPL is down.
"""

from __future__ import annotations

import csv
import io
import json
import random
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone

from .state import RECENT_GWS, STATS, UserError, next_event, number, parse_time

FPL = "https://fantasy.premierleague.com/api/"
FOOTBALL_DATA = "https://football-data.co.uk/"
ALLOWED = re.compile(
    re.escape(FPL) + r"(bootstrap-static/|fixtures/|event/\d+/live/|entry/\d+/(|history/|transfers/|event/\d+/picks/))(\?_=\d+)?"
    + "|" + re.escape(FOOTBALL_DATA) + r"(fixtures|mmz4281/\d{4}/E0)\.csv")
USER_AGENT = "Gaffer/2.0 (personal non-commercial FPL advisor; read-only)"
TRIES = 4
MAX_AGE = 60  # seconds. FPL's cache can serve team pages that are days old
ODDS_KEPT = 48 * 3600
ODDS = ("AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5", "B365H", "B365D", "B365A", "B365>2.5", "B365<2.5")

ELEMENT = ("id", "web_name", "first_name", "second_name", "team", "element_type", "now_cost", "cost_change_start", "status",
           "chance_of_playing_next_round", "news", "selected_by_percent", *STATS.values())
KEPT = {
    "events": ("id", "deadline_time", "finished", "data_checked", "is_next"),
    "teams": ("id", "name", "short_name"),
    "elements": ELEMENT,
    "element_types": ("id", "singular_name_short", "squad_select", "squad_min_play", "squad_max_play"),
    "chips": ("name", "start_event", "stop_event"),
}
FIXTURE = ("id", "event", "kickoff_time", "team_h", "team_a", "team_h_score", "team_a_score", "finished")
WEEK = ("event", "points", "event_transfers", "event_transfers_cost", "bank", "value")
PICK = ("element", "position", "is_captain", "is_vice_captain", "element_type")


class Unavailable(RuntimeError):
    pass


class NotFound(RuntimeError):
    pass


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_opener = urllib.request.build_opener(_NoRedirects)
_last_request = 0.0


def get(url: str, *, own: bool = False) -> str:
    """One page, at most two requests a second. `own` pages belong to a team, so a stale copy from the cache is refused."""
    global _last_request
    if not ALLOWED.fullmatch(url):
        raise ValueError(f"Gaffer doesn't read {url}")
    problem = ""
    for attempt in range(TRIES):
        if attempt:
            time.sleep(random.uniform(0, min(8, 0.5 * 2 ** (attempt - 1))))
        time.sleep(max(0.0, _last_request + 0.5 - time.monotonic()))
        _last_request = time.monotonic()
        address = f"{url}?_={time.time_ns()}" if own else url
        try:
            with _opener.open(urllib.request.Request(address, headers={"User-Agent": USER_AGENT}), timeout=20) as r:
                body, age, kind = r.read().decode("utf-8-sig", "replace"), int(r.headers.get("age") or 0), r.headers.get("content-type", "")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(url) from None
            if e.code != 429 and e.code < 500:
                raise Unavailable(f"the site answered {e.code}") from None
            problem = "too many requests" if e.code == 429 else "the site is updating"
        except OSError as e:
            problem = f"the site couldn't be reached ({getattr(e, 'reason', e)})"
        else:
            if url.startswith(FPL) and "json" not in kind:
                problem = "the game is being updated"  # FPL serves a web page instead of data
            elif own and age > MAX_AGE:
                problem = f"the site only offered a copy {age} seconds old"
            else:
                return body
    raise Unavailable(problem)


def fpl(path: str, *, own: bool = False):
    return json.loads(get(FPL + path, own=own))


def only(row: Mapping, keys: Iterable[str]) -> dict:
    return {k: row[k] for k in keys if k in row}


def trim(bootstrap: Mapping) -> dict:
    out = {name: [only(row, keys) for row in bootstrap[name]] for name, keys in KEPT.items()}
    settings = ("squad_squadsize", "squad_squadplay", "squad_team_limit", "squad_total_spend", "transfers_sell_on_fee", "max_extra_free_transfers")
    return {**out, "game_settings": only(bootstrap["game_settings"], settings), "game_config": {"scoring": bootstrap["game_config"]["scoring"]}}


def trim_live(live: Mapping) -> dict:
    """{player: [minutes, starts]} for those who played."""
    return {str(e["id"]): [e["stats"]["minutes"], e["stats"].get("starts", 0)] for e in live["elements"] if e["stats"]["minutes"]}


def trim_picks(picks: Mapping) -> dict:
    return {"active_chip": picks["active_chip"], "automatic_subs": [only(s, ("element_in", "element_out")) for s in picks["automatic_subs"]],
            "entry_history": only(picks["entry_history"], WEEK), "picks": [only(p, PICK) for p in picks["picks"]]}


def trim_history(history: Mapping) -> dict:
    return {"current": [only(w, WEEK) for w in history["current"]], "chips": [only(c, ("name", "event")) for c in history["chips"]]}


# --- Odds and results


def read_csv(text: str) -> list[dict]:
    """Premier League rows of a football-data.co.uk file."""
    rows = list(csv.DictReader(io.StringIO(text)))
    if rows and "Div" not in rows[0]:
        raise Unavailable("the odds site sent something else")
    value = lambda r, k: number(r.get(k)) if r.get(k) else None
    return [{"date": r["Date"], "time": r.get("Time") or None, "home": r["HomeTeam"], "away": r["AwayTeam"], "hg": value(r, "FTHG"), "ag": value(r, "FTAG"),
             "hxg": value(r, "HxG"), "axg": value(r, "AxG"), "odds": {k: v for k in ODDS if (v := value(r, k)) and v > 1}} for r in rows if r["Div"] == "E0"]


def odds(season: int, previous: Mapping | None, notes: list[str]) -> dict:
    """Prices for the next round, and results this season and last. The advice still works without any of it."""
    now, old = time.time(), previous or {}
    code = lambda y: f"{y % 100:02d}{(y + 1) % 100:02d}"
    result = lambda y: [{k: v for k, v in r.items() if k != "odds"} for r in read_csv(get(f"{FOOTBALL_DATA}mmz4281/{code(y)}/E0.csv"))]
    kept = old.get("results", {}) if old.get("season") == season else {}

    def attempt(fetch: Callable[[], list], fallback: list) -> tuple[list, bool]:
        try:
            return fetch(), True
        except (Unavailable, NotFound, KeyError):
            return fallback, False

    fixtures, fresh = attempt(lambda: [only(r, ("date", "home", "away", "odds")) for r in read_csv(get(FOOTBALL_DATA + "fixtures.csv"))], [])
    fetched_at = now
    if not fresh and now - old.get("fetched_at", 0) < ODDS_KEPT:
        fixtures, fetched_at = old["fixtures"], old["fetched_at"]
    if not fixtures:
        notes.append("There are no bookmaker odds for the next gameweek yet, so team strength comes from past results alone.")
    current, _ = attempt(lambda: result(season), kept.get("current", []))
    last = kept.get("previous") or attempt(lambda: result(season - 1), [])[0]
    return {"season": season, "fetched_at": fetched_at, "fixtures": fixtures, "results": {"current": current, "previous": last}}


# --- The snapshot


def _fresh(team: int, previous: Mapping | None) -> dict:
    bootstrap = trim(fpl("bootstrap-static/"))
    fixtures = [only(f, FIXTURE) for f in fpl("fixtures/")]
    gw, season = next_event(bootstrap)["id"], parse_time(bootstrap["events"][0]["deadline_time"]).year
    try:
        entry = fpl(f"entry/{team}/", own=True)
    except NotFound:
        raise UserError(f"FPL has no team {team}. The number is in the address of your team's Points page.") from None
    history, transfers = trim_history(fpl(f"entry/{team}/history/", own=True)), fpl(f"entry/{team}/transfers/", own=True)

    def picks(week: int) -> dict | None:
        try:
            return trim_picks(fpl(f"entry/{team}/event/{week}/picks/", own=True))
        except NotFound:
            return None  # the team was made later

    now = picks(gw - 1) if gw > 1 else None
    same_season = previous if previous and previous["odds"]["season"] == season else {}
    live, seen = {}, same_season.get("live", {})
    done = [e["id"] for e in bootstrap["events"] if e["finished"] and e["data_checked"]][-RECENT_GWS:]
    for week in done:
        live[str(week)] = seen.get(str(week)) or trim_live(fpl(f"event/{week}/live/"))
    notes: list[str] = []
    return {
        "bootstrap": bootstrap, "fixtures": fixtures, "live": live, "entry": only(entry, ("id", "name", "started_event")), "history": history,
        "transfers": [only(t, ("element_in", "element_in_cost", "element_out", "event", "time")) for t in transfers], "picks": now,
        "picks_before_free_hit": picks(gw - 2) if now and now["active_chip"] == "freehit" else None,
        "odds": odds(season, same_season.get("odds"), notes), "notes": notes,
    }


def snapshot(team: int, previous: Mapping | None = None) -> dict:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        return {**_fresh(team, previous), "fetched_at": now, "stale": None}
    except Unavailable as e:
        reason = str(e)
    usable = previous and previous["entry"]["id"] == team and next_event(previous["bootstrap"])["deadline_time"] > now
    if not usable:
        raise UserError(f"FPL isn't answering: {reason}. There is no recent copy to use, so try again later.")
    return {**previous, "stale": reason}
