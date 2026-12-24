import { randomBytes } from "node:crypto";
import type { Agent } from "./agent.ts";
import { UserError, type Engine } from "./engine.ts";
import { News } from "./news.ts";
import type { Reporter } from "./reporter.ts";
import { readJson, writeJson, type Storage } from "./storage.ts";
import type { Spend } from "./spend.ts";
import { brief, planCount, solve, SYSTEM, tools, type Work } from "./tools.ts";
import { findPlan, type Coming, type Home, type Result, type Session, type Summary, type Team, type Turn } from "./types.ts";

type Snapshot = { fetched_at: string; entry: { name: string }; bootstrap: { events: { id: number; is_next: boolean; deadline_time: string }[] }; live: Record<string, unknown>; odds: { season: number } };
type Listener = (event: { session: Session } | { said: string }) => void;
type Run = { session: Session; stop: AbortController; finished: Promise<void> };

const SCORE_AGAIN_MS = 60 * 60_000;

/** The sessions: running them, saving them and marking old advice. There is only ever one process, so it can hold what is running. */
export class Gaffer {
  private readonly runs = new Map<string, Run>();
  private readonly listeners = new Map<string, Set<Listener>>();
  private readonly summaries = new Map<string, Summary>();
  private readonly teams = new Map<number, Team>();
  private readonly tried = new Map<string, number>(); // when each gameweek without a result was last asked about
  private scoring?: Promise<void>;
  private readonly storage: Storage;
  private readonly engine: Engine;
  private readonly agent: Agent;
  private readonly spend: Spend;
  private readonly news: News;

  constructor(storage: Storage, engine: Engine, agent: Agent, reporter: Reporter, spend: Spend) {
    this.storage = storage;
    this.engine = engine;
    this.agent = agent;
    this.spend = spend;
    this.news = new News(storage, reporter);
  }

  // --- What the page reads

  async session(id: string): Promise<Session | undefined> {
    const running = this.runs.get(id);
    if (running) return running.session;
    const session = await readJson<Session>(this.storage, `sessions/${id}/session.json`);
    const last = session?.turns.at(-1);
    if (last?.state === "running") last.state = "interrupted";
    return session;
  }

  async home(): Promise<Home> {
    const ids = await this.storage.list("sessions");
    await Promise.all(ids.map((id) => this.summaries.has(id) || this.summarise(id)));
    const teams = await this.storage.list("results");
    const files = await Promise.all(teams.map(async (team) => (await this.storage.list(`results/${team}`)).map((file) => `results/${team}/${file}`)));
    const results = await Promise.all(files.flat().map(async (file) => (await readJson<Result>(this.storage, file))!));
    this.scoring ??= this.score(ids).catch(console.error).finally(() => (this.scoring = undefined));
    const sessions = ids.reverse().flatMap((id) => this.summaries.get(id) ?? []);
    return { sessions, results: results.sort((a, b) => b.gameweek - a.gameweek), spent: await this.spend.load(), month: this.spend.month, limit: this.spend.limit };
  }

  private async summarise(id: string) {
    const session = await this.session(id);
    if (!session?.turns.length) return;
    const { team, name, gameweek, deadline, turns } = session;
    const title = turns.findLast((t) => t.recommendation)?.recommendation?.headline ?? turns[0]!.ask;
    this.summaries.set(id, { id, team, name, gameweek, deadline, title, state: turns.at(-1)!.state, advised: !!lastAdvice(session) });
  }

  /** Calls back with the session as it is now, then with every change, until the returned function is called. */
  async listen(id: string, listener: Listener) {
    const all = this.listeners.get(id) ?? new Set();
    this.listeners.set(id, all.add(listener));
    const session = await this.session(id);
    if (session) listener({ session });
    return () => {
      all.delete(listener);
      if (!all.size) this.listeners.delete(id);
    };
  }

  private tell(id: string, event: Parameters<Listener>[0]) {
    for (const listener of this.listeners.get(id) ?? []) listener(event);
  }

  // --- Teams

  /** Every session of a team shares this object, so none undoes what another remembered. */
  async team(id: number) {
    const saved = (await readJson<Team>(this.storage, `teams/${id}.json`)) ?? { keep: [], avoid: [], save: [] };
    const team = this.teams.get(id) ?? saved;
    this.teams.set(id, team);
    return team;
  }

  async saveTeam(id: number, changes: Partial<Team> = {}) {
    await writeJson(this.storage, `teams/${id}.json`, Object.assign(await this.team(id), changes));
  }

  async coming(id: number): Promise<Coming | undefined> {
    const { snapshot } = await this.team(id);
    const first = snapshot && (await this.session(snapshot))?.turns.flatMap((t) => t.plans)[0];
    if (!first || Date.parse(first.deadline) < Date.now()) return undefined;
    const { gameweek, deadline, free_transfers, bank, squad, players } = first;
    const chips = first.plans[0]!.chips.filter((c) => c.from <= gameweek);
    return { gameweek, deadline, free_transfers, bank, squad, players: Object.fromEntries(squad.map((p) => [p, players[p]!])), chips: chips.map(({ chip, until }) => ({ chip, until })) };
  }

  // --- Running

  async start(team: number, ask: string) {
    const id = `${new Date().toISOString().replace(/[-:.Z]/g, "").replace("T", "-")}-${randomBytes(3).toString("hex")}`;
    await this.run({ id, team, name: (await this.team(team)).name ?? `Team ${team}`, turns: [] }, ask);
    return id;
  }

  async ask(id: string, ask: string) {
    const session = await this.session(id);
    if (!session) return "missing";
    if (this.runs.has(id)) return "busy";
    await this.run(session, ask);
    return "ok";
  }

  /** Asks the last question again, if it was never answered, forgetting how far it got. */
  async again(id: string) {
    const session = await this.session(id);
    if (!session) return "missing";
    if (this.runs.has(id) || session.turns.at(-1)!.state === "done") return "busy";
    await this.run(session, session.turns.pop()!.ask);
    return "ok";
  }

  async stop(id: string) {
    this.runs.get(id)?.stop.abort();
    await this.runs.get(id)?.finished;
  }

  async remove(id: string) {
    await this.stop(id);
    this.summaries.delete(id);
    await this.storage.remove(`sessions/${id}`);
    await this.storage.remove(`snapshots/${id}.json`);
  }

  private async run(session: Session, ask: string) {
    const { id } = session;
    const turn: Turn = { ask, at: new Date().toISOString(), usd: 0, state: "running", steps: [], plans: [], text: "" };
    session.turns.push(turn);
    const run: Run = { session, stop: new AbortController(), finished: Promise.resolve() };
    this.runs.set(id, run);
    // Saves follow each other, so an old one can't land on a newer one.
    let saving = Promise.resolve();
    const save = () => {
      this.tell(id, { session });
      return (saving = saving.then(() => writeJson(this.storage, `sessions/${id}/session.json`, session)));
    };
    try {
      await save();
    } catch (error) {
      this.runs.delete(id);
      throw error;
    }
    await this.summarise(id);
    run.finished = this.work(run, turn, save)
      .then(() => { turn.state = "done"; }, (error: Error) => {
        turn.state = run.stop.signal.aborted ? "stopped" : "failed";
        if (turn.state === "stopped") return;
        turn.error = error.message;
        if (!(error instanceof UserError)) console.error(error);
      })
      .then(async () => {
        turn.seconds = Math.round((Date.now() - Date.parse(turn.at)) / 1000);
        await save();
      })
      .catch(console.error)
      .finally(async () => {
        this.runs.delete(id);
        await this.summarise(id);
      });
  }

  private async work({ session, stop: { signal } }: Run, turn: Turn, save: () => Promise<void>) {
    const { id } = session;
    const step = async (text: string) => {
      turn.steps.push(text);
      await save();
    };
    const team = await this.team(session.team);
    // There is a conversation to carry on only once a turn has been answered.
    const history = await this.storage.read(`sessions/${id}/pi.jsonl`);
    if (!history) await this.fetch(session, step, signal);
    const snapshot = await readJson<Snapshot>(this.storage, `snapshots/${id}.json`);
    const affordable = (usd: number) => this.spend.allows(usd * this.runs.size); // everyone asking now could be about to spend as much
    const spent = (usd: number) => {
      turn.usd += usd;
      this.spend.add(usd);
    };
    const stopped = new Promise<never>((_, fail) => signal.addEventListener("abort", () => fail(signal.reason), { once: true }));
    stopped.catch(() => {});
    const work: Work = {
      session, turn, team, step, saveTeam: () => this.saveTeam(session.team),
      engine: (command, request) => this.engine(command, { snapshot, ...request }, signal, () => void step("Waiting for another plan to finish")),
      news: (sweep) => Promise.race([this.news.of(sweep, { affordable, spent }), stopped]), // a sweep goes on without whoever asked, as others may be waiting for it
    };
    let prompt = `It is now ${new Date().toISOString()}. The data is from ${session.fetched_at}.\n\n${turn.ask}`;
    if (!history) {
      await step("Projecting points and planning the next weeks");
      prompt = brief(await solve(work), planCount(session), team, prompt);
      await step("Reading the plans");
    }
    await this.spend.load();
    const conversation = await this.agent({
      system: SYSTEM, prompt, history, signal, tools: tools(work), affordable, spent,
      said: (text) => {
        turn.text += text;
        this.tell(id, { said: turn.text });
      },
    });
    turn.text = turn.text.trim();
    if (!turn.recommendation && !turn.text) throw new Error("Claude finished without an answer.");
    await this.storage.write(`sessions/${id}/pi.jsonl`, conversation);
  }

  private async fetch(session: Session, step: Work["step"], signal: AbortSignal) {
    await step("Fetching the latest from FPL");
    const last = (await this.team(session.team)).snapshot ?? (await this.storage.list("snapshots")).at(-1)?.replace(".json", "");
    const previous = last && (await readJson<Snapshot>(this.storage, `snapshots/${last}.json`));
    const snapshot = await this.engine<Snapshot>("fetch", { team: session.team, previous }, signal);
    await writeJson(this.storage, `snapshots/${session.id}.json`, snapshot);
    await this.news.played(snapshot.odds.season, snapshot.live);
    const next = snapshot.bootstrap.events.find((e) => e.is_next)!;
    Object.assign(session, { name: snapshot.entry.name, gameweek: next.id, deadline: next.deadline_time, fetched_at: snapshot.fetched_at });
    await this.saveTeam(session.team, { name: snapshot.entry.name, snapshot: session.id });
    await this.summarise(session.id);
  }

  // --- How advice did

  /** Marks the last advice given before each deadline, once FPL has finished the gameweek. */
  private async score(ids: string[]) {
    const waiting = ids.map((id) => this.summaries.get(id)).filter((s) => s?.advised && Date.parse(s.deadline!) < Date.now());
    const last = new Map(waiting.map((s) => [`${s!.team}/${s!.gameweek}`, s!])); // ids are in order of time
    for (const [key, { id, team, gameweek }] of last) {
      if (Date.now() - (this.tried.get(key) ?? 0) < SCORE_AGAIN_MS || (await this.storage.read(`results/${key}.json`))) continue;
      this.tried.set(key, Date.now());
      const session = (await this.session(id))!;
      const { plan: chosen, headline } = lastAdvice(session)!;
      const { answer, plan } = findPlan(session.turns, chosen)!;
      const lineups = { recommended: plan.weeks[0]!, unchanged: answer.unchanged };
      const scored = await this.engine<{ finished: boolean; points?: Result["points"] }>("score", { team, gameweek, lineups });
      if (scored.points) await writeJson(this.storage, `results/${key}.json`, { team, gameweek: gameweek!, headline, session: id, points: scored.points } satisfies Result);
    }
  }
}

const lastAdvice = (session: Session) => session.turns.findLast((t) => t.recommendation && t.at < (session.deadline ?? ""))?.recommendation;
