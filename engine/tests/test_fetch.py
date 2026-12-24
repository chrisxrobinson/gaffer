"""Fetching, with a stand-in for the two sites."""

import io
import json
import urllib.error
from email.message import Message

import pytest
from conftest import saved

from gaffer import fetch as F
from gaffer import score as S
from gaffer.state import UserError, team_from

CSV = "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA\nE0,10/10/2026,12:30,Arsenal,Spurs,2,1,1.5,4.5,6.5\nE1,10/10/2026,12:30,Derby,Hull,0,0,2,3,4\n"


class Site:
    """Answers from `pages` (a path's end and its answer). A number is an error status."""

    def __init__(self, team="d"):
        s = saved(team)
        live = {"elements": [{"id": int(p), "stats": {"minutes": m, "starts": n, "total_points": 2}} for p, (m, n) in s["live"]["5"].items()]}
        b = {**s["bootstrap"], "events": [{**e, "is_next": e["id"] == 6} for e in s["bootstrap"]["events"]]}
        self.pages = {"bootstrap-static/": b, "fixtures/": s["fixtures"], "/live/": live, "/transfers/": s["transfers"], "/history/": s["history"],
                      "/picks/": {"automatic_subs": [], **s["picks"]}, "entry/78/": {"id": 78, "started_event": 1}, "entry/77/": {"id": 77, "name": "Eleven", "started_event": 1, "player_last_name": "Private"},
                      "fixtures.csv": CSV, "E0.csv": CSV}
        self.asked, self.age = [], 0

    def open(self, request, timeout):
        self.asked.append(request.full_url)
        path = request.full_url.split("?")[0]
        answer = next(v for k, v in self.pages.items() if path.endswith(k))
        if isinstance(answer, int):
            raise urllib.error.HTTPError(path, answer, "", Message(), io.BytesIO())
        reply = io.BytesIO((answer if isinstance(answer, str) else json.dumps(answer)).encode())
        reply.headers = {"age": self.age, "content-type": "text/html" if isinstance(answer, str) else "application/json"}
        return reply


@pytest.fixture
def site(monkeypatch):
    site = Site()
    monkeypatch.setattr(F, "_opener", site)
    monkeypatch.setattr(F.time, "sleep", lambda _: None)
    return site


def test_a_snapshot_can_be_planned_from_and_keeps_no_names_of_people(site):
    s = F.snapshot(77)
    assert team_from(s).squad == team_from(saved("d")).squad
    assert s["odds"]["fixtures"][0]["home"] == "Arsenal" and len(s["odds"]["results"]["current"]) == 1
    assert s["stale"] is None and "Private" not in json.dumps(s["entry"])
    assert all("_=" in url for url in site.asked if "/entry/" in url)  # past the cache


def test_the_next_snapshot_fetches_only_what_can_change(site):
    first = F.snapshot(77)
    site.asked.clear()
    assert F.snapshot(77, first)["live"] == first["live"]
    assert not [url for url in site.asked if "/live/" in url or "2526" in url]


@pytest.mark.parametrize("page, answer", [("bootstrap-static/", 503), ("/history/", "<html>The game is being updated</html>"), ("/picks/", 429)])
def test_when_fpl_is_down_the_last_snapshot_is_used_and_marked(site, page, answer):
    first = F.snapshot(77) | {}
    next(e for e in first["bootstrap"]["events"] if e["is_next"])["deadline_time"] = "2099-01-01T10:00:00Z"
    site.pages[page] = answer
    again = F.snapshot(77, first)
    assert again["stale"] and again["fetched_at"] == first["fetched_at"]
    with pytest.raises(UserError, match="isn't answering"):
        F.snapshot(77)
    with pytest.raises(UserError, match="isn't answering"):
        F.snapshot(78, first)  # another team's snapshot is no use


def test_an_old_copy_of_a_team_is_refused(site):
    site.age = 3600
    with pytest.raises(UserError, match="3600 seconds old"):
        F.snapshot(77)
    assert len([url for url in site.asked if "entry/77/?" in url]) == F.TRIES


def test_an_unknown_team(site):
    site.pages["entry/77/"] = 404
    with pytest.raises(UserError, match="no team 77"):
        F.snapshot(77)


def test_the_odds_site_can_be_down(site):
    first = F.snapshot(77)
    site.pages["fixtures.csv"] = site.pages["E0.csv"] = 500
    s = F.snapshot(77)
    assert s["odds"]["fixtures"] == [] and "no bookmaker odds" in s["notes"][0]
    assert F.snapshot(77, first)["odds"]["fixtures"] == first["odds"]["fixtures"]


@pytest.mark.parametrize("url", ["https://example.com/", F.FPL + "me/", F.FPL + "entry/1/../../login", F.FOOTBALL_DATA + "other.csv", "http://fantasy.premierleague.com/api/fixtures/"])
def test_no_other_page_can_be_read(site, url):
    with pytest.raises(ValueError):
        F.get(url)
    assert site.asked == []


def test_scoring_a_gameweek(site):
    week = {"xi": team_from(saved("d")).squad[:11], "bench": team_from(saved("d")).squad[11:], "captain": team_from(saved("d")).squad[5], "vice": team_from(saved("d")).squad[6]}
    answer = S.score({"team": 77, "gameweek": 5, "lineups": {"recommended": week, "with a hit": {**week, "hits": 1}}})
    points, own = answer["points"], saved("d")["picks"]["entry_history"]
    assert answer["finished"] and points["recommended"] - points["with a hit"] == 4 and points["actual"] == own["points"] - own["event_transfers_cost"]
    assert S.score({"team": 77, "gameweek": 6, "lineups": {}}) == {"finished": False}
