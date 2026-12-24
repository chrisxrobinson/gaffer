# How Gaffer works

```
Browser ── app (one Node process)
            ├── agent    Pi SDK, three tools ── Claude API
            ├── engine   a Python command: JSON in, JSON out, keeps nothing ── FPL, football-data.co.uk
            └── storage  JSON files in one folder
```

| | |
|---|---|
| `engine/` | Fetching, FPL's rules, projections, solving, scoring |
| `server/` | The web API, sessions, and what Claude is told and can do |
| `web/` | The page |
| `evals/` | Whether plans and projections are still good |

## A recommendation

1. **Fetch.** `gaffer fetch` returns a snapshot: players, prices, fixtures, recent matches, bookmaker odds, and the manager's squad and history. It is saved with the session and never changes, so a follow-up is about the same facts.
2. **Plan.** `gaffer plan` projects every player and returns up to five plans over six weeks.
3. **Choose.** Claude gets the squad and the plans. It can plan again with changes (`replan`), look players up (`players`), and finish with `recommend`.
4. **Show.** `recommend` takes the id of a plan and Claude's reasons. The page draws every name and figure from the plan itself, so Claude has nothing to copy and can't get a transfer wrong. Its reasons are its own words, and could still misquote a number.

Claude has no shell, no files and no way to run code, so there is nothing to sandbox. The worst that planted text in player news could do is bad advice or an unwanted standing wish.

## The engine

`python -m gaffer fetch|plan|players|score` reads one JSON request on stdin and writes one JSON answer. A mistake the manager can put right comes back as `{"error": "..."}`. Money is in tenths of a million, as FPL has it.

`plan` takes a `snapshot` and, optionally:

| | |
|---|---|
| `minutes` | `[{player, gameweek?, minutes}]`, in place of the projection's own |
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
- Before each reply from Claude, the most it could cost is checked against what is left of the day's limit.
- Finished gameweeks are marked when someone opens the page.

`agent.ts` is the only file that knows about Pi. Its version is pinned, because its library changes often. Nothing from a Pi installation on the same machine is loaded.

| Stored | |
|---|---|
| `sessions/<id>/session.json` | Questions, steps, plans and answers, as the page shows them |
| `sessions/<id>/pi.jsonl` | The conversation as Claude had it |
| `snapshots/<session>.json` | The data a session is about |
| `teams/<team>.json` | Standing wishes, and corrections for one gameweek |
| `results/<team>/<gameweek>.json` | How the advice did |
| `spend/<day>.json` | What Claude cost |

There is one password for everyone. Its hash signs the login cookie, so changing it logs everyone out.

## Checks

`make check` runs the tests and `evals/check.py`, which fails if:

- any of 26 saved teams gets a plan that breaks a rule or scores half a point less than before,
- a team facing blank and double gameweeks doesn't use its chips on them, or
- projections follow real points less closely than before, in any of three past seasons.

After a change that moves these scores on purpose, `python evals/check.py --save` records the new ones.

The tests of the rules use real data: every player's points in 2025/26 and the start of 2026/27, 250 real line-ups with their automatic substitutions, and 50 managers' histories of free transfers.

None of this shows whether advice scores more points. `make season` replays three seasons from several starting squads, giving the engine only what was known before each deadline. Use it before changing projections or solving, and compare means against the spread: the starting squad alone moves a season by up to 100 points. The replay has no injury flags, and Claude takes no part.

`make chips` works out `chip_values.json` again. It uses the same three seasons, so a replay flatters chip planning a little.
