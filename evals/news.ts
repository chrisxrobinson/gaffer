// Claude's side of `make news`: evals/news.py scores what this writes.
//
//   node evals/news.ts [model...]     each model turns every case's reports into minutes
//   node evals/news.ts --find 17      collects a past gameweek's reports, and looks for each quotation on its page
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { gunzipSync } from "node:zlib";
import { prices } from "../server/agent.ts";
import { withReadings, withReports } from "../server/news.ts";
import { claudeReporter, FINDER, READER, type Found } from "../server/reporter.ts";
import type { Club, ClubNews } from "../server/types.ts";

/** `on_page` is null if the page couldn't be read. */
type Checked = Found & { name?: string; on_page: boolean | null };
type Case = { season: number; gameweek: number; deadline: string; clubs: Club[] };

const FOLDER = resolve(import.meta.dirname, "news");
const DATA = resolve(import.meta.dirname, "..", process.env.GAFFER_DATA_DIR || "var/data", "news");
const OUT = resolve(import.meta.dirname, "../var/evals");
const AT_ONCE = 10;

const file = (gameweek: number) => `${FOLDER}/gw${String(gameweek).padStart(2, "0")}`;
const load = (gameweek: number) => JSON.parse(gunzipSync(readFileSync(`${file(gameweek)}.json.gz`)).toString()) as Case;
const reporter = async (finder: string, reader: string) =>
  claudeReporter(process.env.ANTHROPIC_API_KEY!, { id: finder, prices: await prices(finder) }, { id: reader, prices: await prices(reader) });

let usd = 0;
const spent = (cost: number) => void (usd += cost);

async function each<T, R>(items: T[], work: (item: T) => Promise<R>) {
  const results: R[] = [];
  const queue = items.entries();
  await Promise.all(Array.from({ length: AT_ONCE }, async () => {
    for (const [n, item] of queue) results[n] = await work(item);
  }));
  return results;
}

const letters = (words: string) => words.normalize("NFKD").toLowerCase().replace(/&#?\w+;|[^\p{L}\p{N}]/gu, "");
async function onPage({ url, quote }: Found) {
  try {
    const page = await fetch(url, { headers: { "User-Agent": "Mozilla/5.0 (compatible; Gaffer/2.0; checks quotations)" }, signal: AbortSignal.timeout(15_000) });
    if (!page.ok) return null;
    const text = letters((await page.text()).replace(/<[^>]*>/g, ""));
    return quote.split(/\.\.\.|…|\[[^\]]*\]/).every((part) => text.includes(letters(part)));
  } catch {
    return null;
  }
}

/** The reports Gaffer read at the time, if it was used that week, and otherwise what a search finds now, dated before the deadline. */
async function find(gameweek: number) {
  const { season, deadline, clubs } = load(gameweek);
  const folder = `${DATA}/${season}/${gameweek}`;
  const swept = existsSync(folder) ? readdirSync(folder).filter((f) => f !== "minutes.json").sort() : [];
  const stored = new Map(swept.map((f) => JSON.parse(readFileSync(`${folder}/${f}`, "utf8")) as ClubNews).map((news) => [news.club, news]));
  const { find: search } = await reporter(FINDER, READER);
  const found = await each(clubs, async (club) => {
    const news = stored.get(club.club);
    if (news) return news.players.flatMap((p) => (p.reports ?? []).map((r) => ({ player: p.id, ...r })));
    return search(club, new Date(deadline), spent).catch((e: Error) => {
      console.error(`${club.name}: ${e.message}`);
      return [];
    });
  });
  const names = new Map(clubs.flatMap((c) => c.players.map((p) => [p.id, p.name])));
  const reports = await each(found.flat(), async (r): Promise<Checked> => ({ name: names.get(r.player), ...r, on_page: await onPage(r) }));
  writeFileSync(`${file(gameweek)}.json`, `[\n${reports.map((r) => JSON.stringify(r)).join(",\n")}\n]\n`);
  console.log(`gameweek ${gameweek}: ${reports.length} reports, ${stored.size} clubs from Gaffer's own sweeps, $${usd.toFixed(2)} so far`);
}

async function read(models: string[]) {
  const cases = readdirSync(FOLDER).filter((f) => f.endsWith(".json")).sort().map((f) => load(Number(f.slice(2, 4))));
  const readings: Record<string, Record<string, Record<string, object>>> = Object.fromEntries(cases.map((c) => [c.gameweek, {}]));
  for (const model of models) {
    const { read: work } = await reporter(model, model);
    const before = usd;
    const jobs = cases.flatMap(({ gameweek, deadline, clubs }) => {
      const reports = JSON.parse(readFileSync(`${file(gameweek)}.json`, "utf8")) as Found[];
      readings[gameweek]![model] = {};
      return clubs.map((club) => ({ gameweek, deadline, club: withReports(club, reports) })).filter(({ club }) => club.players.some((p) => p.reports));
    });
    await each(jobs, async ({ gameweek, deadline, club }) => {
      for (const p of withReadings(club, await work(club, new Date(deadline), spent)).players) if (p.reading) readings[gameweek]![model]![p.id] = p.reading.minutes;
    });
    console.log(`${model}: read ${jobs.length} clubs' news for $${(usd - before).toFixed(3)}`);
  }
  mkdirSync(OUT, { recursive: true });
  writeFileSync(`${OUT}/readings.json`, JSON.stringify(readings));
}

const [first, ...rest] = process.argv.slice(2);
if (first === "--find") for (const gameweek of rest) await find(Number(gameweek));
else await read(first ? [first, ...rest] : [READER]);
