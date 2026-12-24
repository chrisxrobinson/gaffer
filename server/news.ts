import { readJson, writeJson, type Storage } from "./storage.ts";
import type { Found, Reading, Reporter } from "./reporter.ts";
import type { Change, Club, ClubNews, Regular } from "./types.ts";

const HOUR = 60 * 60_000;
const NOTICEABLE = 5; // minutes

/** Managers speak in the last two days, so news goes out of date faster then. */
const goodFor = (at: number, deadline: number) => (deadline - at < 48 * HOUR ? 4 * HOUR : 24 * HOUR);

export type Budget = { affordable: (usd: number) => boolean; spent: (usd: number) => void };
export type Sweep = { season: number; gameweek: number; deadline: string; clubs: Club[] };

/** Team news by club and gameweek. Everyone shares it, and every sweep is kept, to be marked against the minutes played. */
export class News {
  private readonly sweeping = new Map<string, Promise<ClubNews>>();
  private readonly storage: Storage;
  private readonly reporter: Reporter;

  constructor(storage: Storage, reporter: Reporter) {
    this.storage = storage;
    this.reporter = reporter;
  }

  /** The news of each club, or why there is none. Clubs not looked at lately are searched, all at once. */
  async of({ clubs, ...week }: Sweep, budget: Budget) {
    const known = await Promise.all(clubs.map((club) => this.sweeping.get(key(week, club)) ?? this.latest(week, club)));
    const asked = clubs.map((club, n) => {
      if (known[n]) return known[n];
      const waiting = clubs.slice(0, n + 1).filter((_, m) => !known[m]).length;
      if (!budget.affordable(waiting * this.reporter.most)) return Promise.reject(new Error("today's spending limit leaves no room for it"));
      const sweep = this.sweep(week, club, budget).finally(() => this.sweeping.delete(key(week, club)));
      this.sweeping.set(key(week, club), sweep);
      return sweep;
    });
    const answers = await Promise.allSettled(asked);
    return clubs.map(({ name }, n) => {
      const answer = answers[n]!;
      return answer.status === "fulfilled" ? { name, news: answer.value } : { name, problem: (answer.reason as Error).message };
    });
  }

  private async latest(week: Omit<Sweep, "clubs">, { club }: Club) {
    const last = (await this.storage.list(folder(week))).findLast((file) => file.endsWith(`-${club}.json`));
    const news = last && (await readJson<ClubNews>(this.storage, `${folder(week)}/${last}`));
    return news && Date.now() - Date.parse(news.at) < goodFor(Date.parse(news.at), Date.parse(week.deadline)) ? news : undefined;
  }

  private async sweep({ season, ...week }: Omit<Sweep, "clubs">, club: Club, budget: Budget): Promise<ClubNews> {
    const now = new Date();
    let usd = 0;
    const spent = (cost: number) => {
      usd += cost;
      budget.spent(cost);
    };
    const reported = withReports(club, await this.reporter.find(club, now, spent));
    const read = reported.players.some((p) => p.reports) ? withReadings(reported, await this.reporter.read(reported, now, spent)) : reported;
    const news = { ...read, ...week, at: now.toISOString(), models: this.reporter.models, usd };
    await writeJson(this.storage, `${folder({ season, ...week })}/${news.at.replace(/[-:.]/g, "")}-${club.club}.json`, news);
    return news;
  }

  /** Keeps the minutes played in any gameweek there was news for. `live` is {gameweek: {player: [minutes, starts]}}. */
  async played(season: number, live: Record<string, unknown>) {
    for (const [gameweek, minutes] of Object.entries(live)) {
      const files = await this.storage.list(folder({ season, gameweek: Number(gameweek) }));
      if (files.length && !files.includes("minutes.json")) await writeJson(this.storage, `${folder({ season, gameweek: Number(gameweek) })}/minutes.json`, minutes);
    }
  }
}

const folder = ({ season, gameweek }: { season: number; gameweek: number }) => `news/${season}/${gameweek}`;
const key = (week: { season: number; gameweek: number }, { club }: Club) => `${folder(week)}/${club}`;

export const withReports = (club: Club, found: Found[]): Club => ({
  ...club,
  players: club.players.map((p) => {
    const reports = found.filter((r) => r.player === p.id).map(({ player, ...report }) => report);
    return reports.length ? { ...p, reports } : p;
  }),
});

/** Only players with a report can change, and only in weeks that are being planned. */
export const withReadings = (club: Club, readings: Reading[]): Club => ({
  ...club,
  players: club.players.map((p) => {
    const reading = p.reports && readings.find((r) => r.player === p.id);
    const minutes = Object.entries(reading?.minutes ?? {}).filter(([gw, m]) => gw in p.minutes && Math.abs(m - p.minutes[gw]!) >= NOTICEABLE);
    return minutes.length ? { ...p, reading: { why: reading!.why, minutes: Object.fromEntries(minutes.map(([gw, m]) => [gw, Math.min(Math.max(m, 0), 90)])) } } : p;
  }),
});

export const change = (p: Regular): Change => ({
  player: p.name, minutes: p.reading!.minutes, why: p.reading!.why, reports: p.reports,
  before: Object.fromEntries(Object.keys(p.reading!.minutes).map((gw) => [gw, p.minutes[gw]!])),
});
