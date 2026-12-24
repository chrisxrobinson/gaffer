"""Does reading the news bring expected minutes closer to the minutes then played than FPL's flags do? (make news)

    python evals/news.py             scores the readings that evals/news.ts has just made
    python evals/news.py --case 17   saves a finished gameweek as FPL showed it before its deadline

A case is `gw17.json.gz` (a snapshot, the clubs with FPL's flags, and what then happened) and `gw17.json` (the reports). The
flags come from the Wayback Machine, which copies FPL's data about twice a day.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import urllib.request
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import numpy as np
from season import BUDGET, popular_squad

from gaffer import rules as R
from gaffer.clubs import clubs
from gaffer.fetch import FIXTURE, FOOTBALL_DATA, fpl, get, only, read_csv, trim, trim_live
from gaffer.plan import plan
from gaffer.score import lineup_total
from gaffer.state import RECENT_GWS, inputs_from, team_key

FOLDER = Path(__file__).parent / "news"
READINGS = Path(__file__).resolve().parents[1] / "var" / "evals" / "readings.json"
WAYBACK = "http://web.archive.org"
COPY = "fantasy.premierleague.com/api/bootstrap-static/"
DRAWS = 4000


# --- Saving a gameweek


def wayback(path: str):
    with urllib.request.urlopen(urllib.request.Request(WAYBACK + path, headers={"User-Agent": "Gaffer/2.0 (personal FPL advisor)"}), timeout=90) as r:
        body = r.read()
    return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)


def save_case(gw: int) -> None:
    deadline = datetime.fromisoformat(next(e for e in fpl("bootstrap-static/")["events"] if e["id"] == gw)["deadline_time"])
    copies = wayback(f"/cdx/search/cdx?url={COPY}&from={deadline - timedelta(days=3):%Y%m%d}&to={deadline:%Y%m%d%H%M%S}&filter=statuscode:200&fl=timestamp&output=json")
    taken = copies[-1][0]
    before = trim(wayback(f"/web/{taken}id_/https://{COPY}"))
    if next(e for e in before["events"] if e["is_next"])["id"] != gw:
        sys.exit(f"The last copy before gameweek {gw}, from {taken}, is about another gameweek.")

    unplayed = {"finished": False, "team_h_score": None, "team_a_score": None}
    fixtures = [only(f, FIXTURE) for f in fpl("fixtures/")]
    fixtures = [f if f["event"] and f["event"] < gw else f | unplayed for f in fixtures]
    names = {t["id"]: team_key(t["name"]) for t in before["teams"]}
    pairs = lambda played: {(names[f["team_h"]], names[f["team_a"]]) for f in fixtures if f["finished"] == played and (played or f["event"] == gw)}
    season = deadline.year if deadline.month > 6 else deadline.year - 1
    rows = lambda y: read_csv(get(f"{FOOTBALL_DATA}mmz4281/{y % 100:02d}{(y + 1) % 100:02d}/E0.csv"))
    this, pair = rows(season), lambda r: (team_key(r["home"]), team_key(r["away"]))
    live = fpl(f"event/{gw}/live/")
    snapshot = {
        "bootstrap": before, "fixtures": fixtures, "live": {str(w): trim_live(fpl(f"event/{w}/live/")) for w in range(max(1, gw - RECENT_GWS), gw)},
        "odds": {"season": season, "fetched_at": 0, "fixtures": [r for r in this if pair(r) in pairs(False)],
                 "results": {"current": [r for r in this if pair(r) in pairs(True)], "previous": rows(season - 1)}},
        "transfers": [], "notes": [], "stale": None, "fetched_at": datetime.strptime(taken, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).isoformat(),
    }
    # The most-owned squad stands in for a manager's, so no one's team is published.
    inputs = inputs_from(snapshot)
    squad = popular_squad(inputs)
    week = {"event": gw - 1, "event_transfers": 0, "event_transfers_cost": 0, "bank": BUDGET - sum(inputs.players[p].now_cost for p in squad)}
    snapshot |= {"entry": {"id": 0, "name": "Most owned", "started_event": gw - 1}, "history": {"current": [week], "chips": []},
                 "picks": {"active_chip": None, "entry_history": week, "picks": [{"element": p, "position": n + 1} for n, p in enumerate(squad)]}}
    one_from_each = {p.team: str(p.id) for p in inputs.players.values()}
    played = [{"id": e["id"], "stats": only(e["stats"], ("minutes", "starts", "total_points"))} for e in live["elements"]]
    case = {**clubs({"snapshot": snapshot, "names": list(one_from_each.values())}), "deadline": deadline.isoformat(), "snapshot": snapshot, "played": played}
    FOLDER.mkdir(exist_ok=True)
    (FOLDER / f"gw{gw:02d}.json.gz").write_bytes(gzip.compress(json.dumps(case, ensure_ascii=False).encode(), mtime=0))
    print(f"gameweek {gw}: flags from {taken}, {sum(len(c['players']) for c in case['clubs'])} players")


# --- Scoring


def case(gw: int) -> dict:
    return json.loads(gzip.decompress((FOLDER / f"gw{gw:02d}.json.gz").read_bytes()))


def errors(gw: int, readings: dict) -> list[dict]:
    """One row for every player whose club had a match: what each source expected, and what he played."""
    c, reported = case(gw), {r["player"] for r in json.loads((FOLDER / f"gw{gw:02d}.json").read_text())}
    played, out = {e["id"]: e["stats"]["minutes"] for e in c["played"]}, []
    for club in c["clubs"]:
        matches = sum(m["gameweek"] == gw for m in club["matches"])
        for p in club["players"] if matches else []:
            flags = p["minutes"][str(gw)]
            read = {m: r.get(str(p["id"]), {}).get(str(gw), flags) for m, r in readings.items()}
            out.append({"gw": gw, "club": club["club"], "reported": p["id"] in reported, "played": played.get(p["id"], 0) / matches, "record": p["fit"], "flags": flags, **read})
    return out


def interval(rows: list[dict], better: str, worse: str) -> tuple[float, float, float]:
    """How many minutes closer `better` is than `worse` on average, and a 95% interval. Players of one club in one week share their
    news, so whole clubs are drawn again, not players."""
    groups = defaultdict(list)
    for r in rows:
        groups[r["gw"], r["club"]].append(abs(r[worse] - r["played"]) - abs(r[better] - r["played"]))
    sums, counts = np.array([sum(g) for g in groups.values()]), np.array([len(g) for g in groups.values()])
    picks = np.random.default_rng(0).integers(0, len(sums), (DRAWS, len(sums)))
    draws = sums[picks].sum(1) / counts[picks].sum(1)
    return sums.sum() / counts.sum(), *np.percentile(draws, [2.5, 97.5])


def points(gw: int, readings: dict[str, dict]) -> dict[str, int]:
    """What the best plan's line-up scored that week, planned from FPL's flags and from each reading."""
    c = case(gw)
    bootstrap = c["snapshot"]["bootstrap"]
    rules, types = R.Rules.from_bootstrap(bootstrap), {e["id"]: e["element_type"] for e in bootstrap["elements"]}
    out = {}
    for name, reading in {"flags": {}, **readings}.items():
        news = [{"player": p, "gameweek": int(w), "minutes": m} for p, weeks in reading.items() for w, m in weeks.items()]
        week = plan({"snapshot": c["snapshot"], "news": news, "save": list(R.CHIP_NAMES)})["plans"][0]["weeks"][0]
        out[name] = lineup_total(week, {"elements": c["played"]}, types, rules)
    return out


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--case", type=int)
    ask.add_argument("--no-points", action="store_true", help="leave out the plans, which take most of the time")
    args = ask.parse_args()
    if args.case:
        return save_case(args.case)

    readings: dict[str, dict[str, dict]] = json.loads(READINGS.read_text())  # {gameweek: {model: {player: {gameweek: minutes}}}}
    models = list(next(iter(readings.values())))
    rows = [r for gw, by_model in readings.items() for r in errors(int(gw), by_model)]
    reports = [r for gw in readings for r in json.loads((FOLDER / f"gw{int(gw):02d}.json").read_text())]
    told = [r for r in rows if r["reported"]]
    print(f"{len(readings)} gameweeks, {len(rows)} players, {len(told)} of them with a report. Average error in minutes, one week ahead:\n")
    print(f"{'':20}{'with a report':>15}{'everyone':>10}{'spread by gameweek':>22}   closer than the flags, with a report (95% interval)")
    for name in ["record", "flags", *models]:
        error = lambda some: np.mean([abs(r[name] - r["played"]) for r in some])  # noqa: B023
        weekly = [error([r for r in told if r["gw"] == int(gw)]) for gw in readings]
        gain = "" if name == "flags" else "{:+.1f} ({:+.1f} to {:+.1f})".format(*interval(told, name, "flags"))
        print(f"{name:20}{error(told):15.1f}{error(rows):10.1f}{min(weekly):15.1f} to {max(weekly):.1f}   {gain}")
    checked = [r["on_page"] for r in reports]
    print(f"\nSources: of {len(reports)} quotations, {checked.count(True)} are on the page they link to, {checked.count(False)} are not, and {checked.count(None)} pages couldn't be read.")
    if args.no_points:
        return
    with ProcessPoolExecutor(4) as pool:
        scored = list(pool.map(partial(_points, readings), readings))
    print("\nBackground only, as one gameweek's points are mostly luck. Points of the best plan for the most-owned squad, without chips:")
    for name in scored[0]:
        print(f"{name:20}" + "".join(f"{s[name]:5}" for s in scored) + f"   total {sum(s[name] for s in scored)}")


def _points(readings: dict, gw: str) -> dict[str, int]:
    return points(int(gw), readings[gw])


if __name__ == "__main__":
    main()
