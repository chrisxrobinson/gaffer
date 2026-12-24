# How Gaffer works

```
Browser ── app (one Node process)
            ├── agent    Pi SDK, four tools ── Claude API
            ├── reporter two separate Claude calls ── Claude API and its web search
            ├── engine   a Python command: JSON in, JSON out, keeps nothing ── FPL, football-data.co.uk
            └── storage  JSON files in one folder
```

| | |
|---|---|
| `engine/` | Fetching, FPL's rules, projections, solving, scoring |
| `server/` | The web API, sessions, and what Claude is told and can do |
| `web/` | The page |
| `evals/` | Whether plans, projections and the reading of news are good |

## A recommendation

1. **Fetch.** `gaffer fetch` returns a snapshot: players, prices, fixtures, recent matches, bookmaker odds, and the manager's squad and history. It is saved with the session and never changes, so a follow-up is about the same facts.
2. **Plan.** `gaffer plan` projects every player and returns up to five plans over six weeks.
3. **Read the news.** Claude asks for `team_news` about the players who matter to those plans. What it finds changes expected minutes in every plan after that.
4. **Choose.** Claude gets the squad and the plans. It can plan again with changes (`replan`), look players up (`players`), and finish with `recommend`.
5. **Show.** `recommend` takes the id of a plan and Claude's reasons. The page draws every name and figure from the plan itself, so Claude has nothing to copy and can't get a transfer wrong. Its reasons are its own words, and could still misquote a number.

Claude has no shell, no files and no way to run code, so there is nothing to sandbox. The worst that planted text could do is bad advice or an unwanted standing wish.

## Team news

`reporter.ts` makes two calls for each club, and neither has any of Gaffer's tools:

1. **Find.** Claude searches the web once and may only return quotations, each with a player, a speaker, a page and a date. Code drops any whose player isn't at the club, whose page wasn't in the search results, that are over 25 words, or that are more than ten days old.
2. **Read.** A second call sees those quotations and never the pages. It may only return minutes and a reason, and only players with a report can change.

So a page can't give Claude orders, but it can be wrong. That is why every change shows its source.

`news.ts` keeps each club's news for a day, or four hours in the last two days before the deadline. Everyone shares it. Every sweep is kept beside FPL's flags at the time, and the minutes played are added once the gameweek is over. Nothing runs on a schedule: a week nobody opens Gaffer has no sweep.

News changes minutes by itself. The manager's own words replace it for that player, and Claude can plan without it (`ignore_news`) to see whether the advice depends on it. Claude can only pass on minutes from the manager by quoting them, which code checks against what they wrote.

## The engine

`python -m gaffer fetch|plan|players|clubs|score` reads one JSON request on stdin and writes one JSON answer. A mistake the manager can put right comes back as `{"error": "..."}`. Money is in tenths of a million, as FPL has it.

`plan` takes a `snapshot` and, optionally:

| | |
|---|---|
| `minutes` | `[{player, gameweek?, minutes}]`, in place of the projection's own |
| `news`, `ignore_news` | Minutes from team news, which `minutes` replaces, and players whose news to leave out |
| `keep`, `avoid` | Players not to sell, and not to buy |
| `play`, `save` | `[{chip, gameweek?}]` to play, and chips to leave alone |
| `max_hits` | In any one week |
| `free_transfers`, `made` | What FPL doesn't show: transfers left, and transfers already made |

**Fetching** (`fetch.py`) can reach a fixed list of pages on two sites, at two requests a second. FPL's cache can serve an old copy of a team, so anything over a minute old is refused and asked for again. While FPL is down for an update, the team's last snapshot is used and marked stale. In the last hour before a deadline a stale snapshot gets no transfer advice, because the team may have changed. Without the odds site, team strength comes from results alone.

**What FPL doesn't publish** (`state.py`) is worked out: free transfers from the history of transfers and hits, selling prices from what each player cost, and the squad to go back to after a Free Hit.

**Projections.** Team strength is a Dixon-Coles model of goals over this season and last, blended with bookmaker odds for the next gameweek (`strength.py`). Expected minutes come from who has started recently and FPL's injury flags (`minutes.py`). Points are built up from their parts, goals to defensive contributions, using the scoring values FPL publishes (`points.py`). Last season's player figures are not used: FPL's feed doesn't have them, and recent minutes counted for more once last season was left out.

**Solving** (`solve.py`) is one integer program for HiGHS over six weeks. Later weeks count less. Small values for free transfers in hand, money in the bank and the bench stop it from wasting them. The answer is within a quarter of a point of the best possible. A solve that runs out of time is tried once more with longer. If that fails too, the only plan is the best line-up of the current squad, marked as unsolved. HiGHS fixes its number of threads at a process's first solve, so every solve uses one, and several run side by side in processes.

**Chips** (`chips.py`) are planned together, because only one can be played a week.

1. The best plan is solved with no chips, and with a Wildcard in each sensible week.
2. For each of those, every way of placing the other chips is compared by adding what each would gain in its week.
3. The most promising schedules are solved exactly, and the best one wins.

A chip still unplayed at the end of the six weeks is worth something, or everything would be played at once. `chip_values.json` holds that value for every set of chips and every week. It is the most that set could still have gained by its expiry in replays of past seasons, and it falls as the expiry comes near. Chips that expire inside the six weeks are worth nothing afterwards, so they are used or knowingly dropped.

**Alternatives** differ from the best plan in a starter, the captain or a chip this week. A plan with no transfers is always solved for as well.

Every plan is checked against FPL's rules by separate code (`check.py`) before it leaves the engine.

## The app

`gaffer.ts` runs sessions. There is only ever one process, so it can hold what is running in memory:

- A session saved as "running" that isn't in memory was interrupted. The page says so and offers to run it again.
- Pi's conversation is saved when a turn is answered. A turn that didn't finish leaves nothing behind, so running it again starts cleanly.
- A solve uses every processor, so plans wait for each other and the page says when one is waiting. Fetching and Claude don't wait.
- Before each reply from Claude, and each search for news, the most it could cost is checked against what is left of the day's limit.
- Finished gameweeks are marked when someone opens the page.

`agent.ts` is the only file that knows about Pi, and `reporter.ts` the only one that uses Anthropic's SDK directly. Pi's version is pinned, because it changes often. Nothing from a Pi installation on the same machine is loaded.

| Stored | |
|---|---|
| `sessions/<id>/session.json` | Questions, steps, plans and answers, as the page shows them |
| `sessions/<id>/pi.jsonl` | The conversation as Claude had it |
| `snapshots/<session>.json` | The data a session is about |
| `teams/<team>.json` | Standing wishes, and corrections for one gameweek |
| `results/<team>/<gameweek>.json` | How the advice did |
| `news/<season>/<gameweek>/` | Every sweep of a club's news, and the minutes then played |
| `spend/<day>.json` | What Claude cost |

These are files in a folder, or blobs in Azure.

There is one password for everyone. Its hash signs the login cookie, so changing it logs everyone out.

## On Azure

`infra/` describes one container, which sleeps when nobody has used it for five minutes, and a private storage account that only it and you can read.

- There is never more than one copy of the container, because running sessions, the spending limit and the count of wrong passwords are in memory.
- The page asks the server for nothing unless something is running, so a tab left open lets it sleep.
- Closing the tab during a run is safe, because a run is shorter than those five minutes.
- The container signs in to storage as itself, so there is no storage key.
- Images come from GitHub's registry and are public. `.dockerignore` lists what may go in, and leaves out everything else.

## Checks

`make check` runs the tests and `evals/check.py`, which fails if:

- any of 26 saved teams gets a plan that breaks a rule or scores half a point less than before,
- a team facing blank and double gameweeks doesn't use its chips on them, or
- projections follow real points less closely than before, in any of three past seasons.

After a change that moves these scores on purpose, `python evals/check.py --save` records the new ones.

The tests of the rules use real data: every player's points in 2025/26 and the start of 2026/27, 250 real line-ups with their automatic substitutions, and 50 managers' histories of free transfers.

None of this shows whether advice scores more points. `make season` replays three seasons from several starting squads, giving the engine only what was known before each deadline. Use it before changing projections or solving, and compare means against the spread: the starting squad alone moves a season by up to 100 points. The replay has no injury flags, and Claude takes no part.

`make chips` works out `chip_values.json` again. It uses the same three seasons, so a replay flatters chip planning a little.

## Is reading the news any use?

Not that can be measured yet. `make news` takes 11 past gameweeks, with FPL's flags as they stood just before each deadline (from the Wayback Machine) and reports dated before the day of it. It compares expected minutes with the minutes played, for the 611 times a player had a report:

| Expected minutes from | Average error | Range by gameweek | Closer than the flags (95% interval) | Cost of reading |
|---|---|---|---|---|
| Recent matches alone | 25.9 | 19.0 to 36.7 | -12.2 (-14.0 to -10.5) | |
| and FPL's flags, no model | 13.7 | 7.6 to 18.6 | | |
| and Haiku 5.5, first run | 13.7 | 8.0 to 17.1 | 0.0 (-0.7 to 0.7) | $0.11 |
| and Haiku 5.5, second run | 13.8 | 8.8 to 17.3 | 0.0 (-0.7 to 0.6) | $0.11 |
| and Sonnet 5.6 | 13.9 | 9.0 to 17.2 | -0.1 (-0.8 to 0.5) | $1.34 |
| and Opus 5.6 | 13.8 | 9.3 to 16.8 | -0.1 (-0.8 to 0.6) | $2.37 |

Most reports only repeat a flag. Each model changed 70 to 90 players, about as often for the worse as for the better. The largest mistakes came from small sites that were wrong, such as one that ruled out for a month a player who then played 90 minutes.

The test is harder on the news than real use is. The flags are from hours before the deadline, but the reports stop the day before, because pages carry a date and no time, and a later one might give away the line-ups. When the deadline is on a Friday, that leaves out most press conferences. Only the next gameweek is measured, so warnings of rest over several weeks aren't.

**Sources.** Of 870 quotations, 747 were on pages that could be read. 699 of those (94%) were there word for word. The other 48 were reworded, stitched together, or no longer on the page.

**Finding.** On ten clubs in gameweek 16, for the 34 players that at least two of the searches had found:

| | Found | Cost for ten clubs |
|---|---|---|
| Haiku 5.5, one search a club | 33 | $0.14 |
| Haiku 5.5, two searches | 34 | $0.16 |
| Sonnet 5.6, two searches | 33 | $1.02 |
| Opus 5.6, two searches | 33 | $1.66 |

So Haiku does both jobs, with one search. The cases were collected with two. `make news MODELS="claude-haiku-5-5 claude-opus-5-6"` compares readers again, and `make news-case GW=17` adds a finished gameweek, using Gaffer's own sweeps where there were any.
