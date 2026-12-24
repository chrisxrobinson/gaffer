# Gaffer

Gaffer tells a Fantasy Premier League manager what to do each gameweek: transfers, captain, line-up and chip. You give it your team ID and ask. It projects every player, solves for the best plans over the next six weeks, and Claude chooses between them and explains why. You can ask follow-up questions.

It only reads FPL's public pages. It never logs in and never changes your team.

## Run it

You need [Node 26](https://nodejs.org), [uv](https://docs.astral.sh/uv/) 0.12 or later, Python 3 and a [Claude API key](https://platform.claude.com).

```bash
make setup
```

```bash
make password
```

Add your key to the `.env` file that made, on a line of its own:

```
ANTHROPIC_API_KEY=...
```

```bash
make start
```

Open http://localhost:8090 and log in. Your team ID is the number in the address of your team's Points page on the FPL site.

A recommendation takes about two minutes and costs about 25 US cents, most of it for reading team news. Asking again while the news is still fresh takes about a minute and costs a few cents.

## What it can and can't do

- **Ask it anything about your team.** "What if I keep Haaland?", "Play my Wildcard in gameweek 20", "Who is the best midfielder under £7m?"
- **Tell it what FPL doesn't show.** "I have two free transfers left", "I've already sold Saka for Palmer". It remembers for that gameweek.
- **Tell it what you always want.** "Never sell Salah from now on." You can see and change these on the "Your team" page.
- **It plans every chip,** and says whether each one is played, kept or let go.
- **It marks its own advice.** Once a gameweek is over, "Your team" compares its last advice before the deadline with your team and with doing nothing.
- **It reads team news** for the clubs that matter to your plans, and shows the quotation, date and link behind every change it makes to a player's expected minutes. If you know better, say so and it plans again.
- **Reading the news hasn't made its forecasts of minutes any better than FPL's own injury flags.** Over 11 past gameweeks, both were 14 minutes out on average for players with a report, and the difference between them was 0.0 minutes (95% interval: 0.7 worse to 0.6 better). What it adds is reports you can open and warnings about rest, which FPL doesn't flag. Some reports are wrong, so open the link before acting on one.

Projections are estimates. Plans within about two points of each other are level.

## Put it on Azure

This puts Gaffer on a private web address for you and a few friends, who share the password and type their own team IDs. It sleeps five minutes after the last visit, and the first visit after that takes longer while it wakes.

You need an [Azure](https://azure.microsoft.com) subscription, [`az`](https://learn.microsoft.com/cli/azure/install-azure-cli), signed in with `az login`, [Terraform](https://developer.hashicorp.com/terraform/install), and the same `.env` as above. A free trial allows only one Container Apps environment, so if something else uses it, move the subscription to pay-as-you-go first.

Every merge to `main` builds an image on GitHub. The first one is private: open it under Packages on your GitHub profile and make it public, once. It holds only what is in this repository.

```bash
make plan
```

```bash
make deploy
```

`make deploy` shows what it will create and asks first. Then `make open` opens the site, `make logs` and `make cost` say how it is doing, and `make backup` copies every session to `var/backup`. `make restore FROM=var/data` copies the sessions on this computer to Azure. `make destroy` takes a backup, then deletes everything after asking.

Terraform keeps its record of what it created in `~/.config/gaffer`. It holds the password hash and the API key, so don't share it, and don't lose it: without it, `make destroy` can't find anything.

## Settings

These go in `.env`. Only the first two are needed.

| | |
|---|---|
| `GAFFER_PASSWORD_HASH` | Written by `make password` |
| `ANTHROPIC_API_KEY` | Your Claude API key |
| `GAFFER_DAILY_USD` | The most Claude and its web searches may cost in a day, for everyone together. 2 by default |
| `GAFFER_MODEL` | `claude-sonnet-5-6` by default |
| `GAFFER_DATA_DIR` | Where sessions are kept. `var/data` by default |
| `GAFFER_STORAGE_URL` | An Azure Blob container to keep sessions in instead. `make deploy` sets it |
| `GAFFER_WORKERS` | Processors a solve may use. Up to 4 by default |
| `HOST`, `PORT` | `127.0.0.1` and 8090 by default |

## Work on it

```bash
make check
```

This runs every test, and checks that plans and projections are as good as before. It takes a minute or two, needs no API key, and is what CI runs. The first time, it downloads past seasons into `var/history`.

`make news` measures the reading of team news against the minutes players then played. It needs an API key and costs about 11 cents. After a gameweek, `make news-case GW=17` adds it to the cases, for about 30 cents.

Run `make` to see the other commands. [docs/architecture.md](docs/architecture.md) explains how it works.

To run it in a container, keeping its data in a volume:

```bash
make image
```

```bash
docker run --init --env-file .env -p 8090:8080 -v gaffer:/app/var/data gaffer
```
