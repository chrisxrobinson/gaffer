// The app with a stand-in for the engine and for Claude: sessions, tools, limits and the web API.
import assert from "node:assert/strict";
import { mkdtemp, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import type { Agent, Ask } from "../agent.ts";
import { createApp } from "../app.ts";
import { Auth, hashPassword } from "../auth.ts";
import { takeTurns, UserError, type Engine } from "../engine.ts";
import { Gaffer } from "../gaffer.ts";
import { genuine, pageDate, type Found, type Reporter } from "../reporter.ts";
import { Spend } from "../spend.ts";
import { LocalStorage, readJson, writeJson } from "../storage.ts";
import type { Club, Coming, Home, Plans, Result, Session, Team } from "../types.ts";

const DEADLINE = "2099-01-01T10:00:00Z";
const player = (n: number) => ({ name: `Player ${n}`, club: "ARS", position: "MID", price: 50 + n, owned_by: 1, news: "", minutes: 80, points: { 7: n, 8: n }, fixtures: { 7: ["MUN (H)"], 8: [] } });
const lineup = { xi: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], bench: [12, 13, 14, 15], captain: 11, vice: 10 };
const week = (gameweek: number) => ({ ...lineup, gameweek, chip: null, transfers: [{ out: 20, in: 1 }], free_transfers: 1, hits: 0, bank: 5, points: 60 });
const PLANS: Plans = {
  gameweek: 7, deadline: DEADLINE, free_transfers: 1, bank: 5, squad: [2, 20], unchanged: lineup, notes: [],
  plans: ["A", "B"].map((id, n) => ({ id, label: id, solved: true, total: 120 - n, behind: n, weeks: [week(7), week(8)], chips: [{ chip: "bboost", from: 1, until: 19, action: "hold", gain: 9 }] })),
  players: Object.fromEntries([...Array(20)].map((_, n) => [n + 1, player(n + 1)])),
};
const ADVICE = { plan: "1A", headline: "Buy Player 1", reasons: [{ about: "Player 1", why: "He plays." }], watch: [] };

const regular = (id: number) => ({ id, name: `Player ${id}`, full_name: `Full ${id}`, position: "MID", status: "a", chance: null, flag: "", owned_by: 1, fit: 80, minutes: { 7: 80, 8: 80 } });
const CLUB: Club = { club: "ARS", name: "Arsenal", matches: [{ gameweek: 7, kickoff: DEADLINE, against: "Man Utd", home: true }], players: [1, 2, 3].map(regular) };
const REPORT = { said_by: "The manager", quote: "He is out", source: "The Paper", url: "https://paper.example/1", date: "2098-12-30" };
/** Finds that Player 1 is out of gameweek 7, and nothing about anyone else. */
function fakeReporter(finding: () => Promise<unknown> = async () => {}) {
  const asked: string[] = [];
  const reporter: Reporter = {
    models: ["finder", "reader"], most: 0.05,
    find: async (club, _, spent) => {
      asked.push(club.club);
      await finding();
      spent(0.02);
      return [{ player: 1, ...REPORT }];
    },
    read: async (club) => club.players.filter((p) => p.reports).map((p) => ({ player: p.id, minutes: { 7: 0, 8: 78, 30: 5 }, why: "He is injured." })),
  };
  return { asked, reporter };
}

const folders: string[] = [];
after(() => Promise.all(folders.map((f) => rm(f, { recursive: true, force: true }))));

type Call = { command: string; request: any };
/** An engine that answers at once, unless `solving` holds plans back. */
function fakeEngine(solving: () => Promise<unknown> = async () => {}, deadline = DEADLINE) {
  const calls: Call[] = [];
  const answer = async (command: string, request: any, signal?: AbortSignal) => {
    calls.push({ command, request });
    if (command === "fetch" && request.team === 404) throw new UserError("FPL has no team 404.");
    if (command === "fetch") return { fetched_at: new Date().toISOString(), entry: { name: "Eleven" }, bootstrap: { events: [{ id: 7, is_next: true, deadline_time: deadline }] }, live: { 6: { 1: [90, 1] } }, odds: { season: 2098 } };
    if (command === "score") return { finished: true, points: { recommended: 60, unchanged: 50, actual: 55 } };
    if (command === "clubs") return { season: 2098, gameweek: 7, clubs: [CLUB] };
    if (command === "players") return { players: [player(3)] };
    await Promise.race([solving(), new Promise((_, stop) => signal?.addEventListener("abort", () => stop(signal.reason)))]);
    return structuredClone(PLANS);
  };
  return { calls, engine: takeTurns(answer as Engine) };
}

const use = (ask: Ask, name: string, input: object) => ask.tools.find((t) => t.name === name)!.execute("call", input as never, undefined, undefined, undefined as never);
/** A Claude that recommends the first plan when asked what to do, and answers anything else in words. */
const fakeAgent: Agent = async (ask) => {
  ask.spent(0.01);
  if (ask.prompt.includes("What should I do")) await use(ask, "recommend", ADVICE);
  else ask.said(`You said: ${ask.prompt.split("\n").at(-1)}`);
  return `${ask.history ?? ""}${ask.prompt.split("\n").at(-1)}\n`;
};

async function world(options: { agent?: Agent; engine?: Engine; reporter?: Reporter; limit?: number; root?: string } = {}) {
  const root = options.root ?? (await mkdtemp(join(tmpdir(), "gaffer-test-")));
  folders.push(root);
  const storage = new LocalStorage(root);
  return { root, storage, gaffer: new Gaffer(storage, options.engine ?? fakeEngine().engine, options.agent ?? fakeAgent, options.reporter ?? fakeReporter().reporter, new Spend(storage, options.limit ?? 1)) };
}
async function finished(gaffer: Gaffer, id: string): Promise<Session> {
  for (;;) {
    const session = (await gaffer.session(id))!;
    if (session.turns.at(-1)!.state !== "running") return session;
    await new Promise((r) => setTimeout(r, 5));
  }
}
const last = (session: Session) => session.turns.at(-1)!;

test("a question gets a recommendation, and a follow-up carries the conversation on after a restart", async () => {
  const { root, gaffer, storage } = await world();
  const id = await gaffer.start(1, "What should I do?");
  const session = await finished(gaffer, id);
  assert.equal(last(session).state, "done");
  assert.equal(last(session).recommendation?.plan, "1A");
  assert.deepEqual([session.name, session.gameweek], ["Eleven", 7]);

  const restarted = (await world({ root })).gaffer;
  assert.equal(await restarted.ask(id, "Why him?"), "ok");
  assert.equal(last(await finished(restarted, id)).text, "You said: Why him?");
  assert.equal(await storage.read(`sessions/${id}/pi.jsonl`), "What should I do?\nWhy him?\n");
});

test("two people asking at once both get an answer, and the second is told it is waiting", async () => {
  const release: (() => void)[] = [];
  const { calls, engine } = fakeEngine(() => new Promise<void>((r) => release.push(r)));
  const { gaffer } = await world({ engine });
  const ids = [await gaffer.start(1, "What should I do?"), await gaffer.start(2, "What should I do?")];
  while (!(await Promise.all(ids.map((id) => gaffer.session(id)))).some((s) => last(s!).steps.includes("Waiting for another plan to finish"))) await new Promise((r) => setTimeout(r, 5));
  assert.equal(calls.filter((c) => c.command === "plan").length, 1);
  release[0]!();
  while (!release[1]) await new Promise((r) => setTimeout(r, 5));
  release[1]();
  for (const id of ids) assert.ok(last(await finished(gaffer, id)).recommendation);
});

test("a session whose app was killed says it was interrupted, and can be run again", async () => {
  const { engine } = fakeEngine(() => new Promise(() => {}));
  const killed = await world({ engine });
  const id = await killed.gaffer.start(1, "What should I do?");
  while (!last((await killed.gaffer.session(id))!).steps.some((s) => s.startsWith("Projecting"))) await new Promise((r) => setTimeout(r, 5));

  const { gaffer } = await world({ root: killed.root });
  assert.equal(last((await gaffer.session(id))!).state, "interrupted");
  assert.equal((await gaffer.home()).sessions[0]!.state, "interrupted");
  assert.equal(await gaffer.again(id), "ok");
  const session = await finished(gaffer, id);
  assert.deepEqual([session.turns.length, last(session).state], [1, "done"]);
  assert.equal(await gaffer.again(id), "busy"); // it has its answer
});

test("stopping works at once, even while waiting for someone else's plan", async () => {
  const { engine } = fakeEngine(() => new Promise(() => {}));
  const { gaffer } = await world({ engine });
  const ids = [await gaffer.start(1, "What should I do?"), await gaffer.start(2, "What should I do?")];
  await new Promise((r) => setTimeout(r, 50));
  for (const id of ids.reverse()) {
    await gaffer.stop(id);
    assert.equal(last((await gaffer.session(id))!).state, "stopped");
  }
});

test("what can't be done is explained", async () => {
  const { gaffer } = await world();
  assert.match(last(await finished(gaffer, await gaffer.start(404, "Hello"))).error!, /no team 404/);
  const silent = await world({ agent: async () => "" });
  assert.match(last(await finished(silent.gaffer, await silent.gaffer.start(1, "Hello"))).error!, /without an answer/);
});

test("the day's spending is kept through a restart, and shared by everyone running", async () => {
  const asked: boolean[] = [];
  const agent: Agent = async (ask) => {
    asked.push(ask.affordable(0.3));
    ask.spent(0.3);
    ask.said("Yes");
    return "";
  };
  const { root, storage, gaffer } = await world({ agent, limit: 0.5 });
  await finished(gaffer, await gaffer.start(1, "Hello"));
  const today = new Date().toISOString();
  const earlier = `${today.slice(0, 8)}${today.slice(8, 10) === "01" ? "02" : "01"}`;
  await writeJson(storage, `spend/${earlier}.json`, 0.4);
  await writeJson(storage, "spend/2020-01-01.json", 5);
  const again = (await world({ agent, limit: 0.5, root })).gaffer;
  const { spent, month } = await again.home();
  assert.deepEqual([spent, Number(month.toFixed(2))], [0.3, 0.7]);
  await finished(again, await again.start(1, "Hello"));
  assert.deepEqual(asked, [true, false]);
});

test("advice refers only to real plans, and never quotes their ids to the manager", async () => {
  const problems: string[] = [];
  const agent: Agent = async (ask) => {
    for (const advice of [{ ...ADVICE, plan: "3A" }, { ...ADVICE, headline: "Go with 1B" }]) await use(ask, "recommend", advice).catch((e: Error) => problems.push(e.message));
    await use(ask, "recommend", { ...ADVICE, headline: "Keep 3 defenders and 15 E players" });
    return "";
  };
  const { gaffer } = await world({ agent });
  assert.ok(last(await finished(gaffer, await gaffer.start(1, "Hello"))).recommendation);
  assert.match(problems[0]!, /no plan 3A/);
  assert.match(problems[1]!, /doesn't see plan ids/);
});

test("standing wishes and corrections apply to every plan, and only what was meant to last is remembered", async () => {
  const { calls, engine } = fakeEngine();
  const changes = [{ keep: ["Haaland"], remember: true }, { avoid: ["Palmer"], free_transfers: 3 }, {}];
  const agent: Agent = async (ask) => {
    for (const change of changes) await use(ask, "replan", change);
    ask.said("Done");
    return "";
  };
  const { gaffer } = await world({ agent, engine });
  await gaffer.saveTeam(1, { save: ["wildcard"], correction: { gameweek: 6, free_transfers: 5, made: [] } });
  await finished(gaffer, await gaffer.start(1, "Hello"));
  const asked = calls.filter((c) => c.command === "plan").map((c) => [c.request.keep, c.request.avoid, c.request.save, c.request.free_transfers]);
  assert.deepEqual(asked, [
    [[], [], ["wildcard"], undefined], // last week's correction no longer counts
    [["Haaland"], [], ["wildcard"], undefined],
    [["Haaland"], ["Palmer"], ["wildcard"], 3],
    [["Haaland"], [], ["wildcard"], 3],
  ]);
  const team: Team = await gaffer.team(1);
  assert.deepEqual([team.keep, team.avoid, team.correction], [["Haaland"], [], { gameweek: 7, free_transfers: 3, made: [] }]);
});

/** An agent that makes these calls in turn, and keeps what each one said. */
const calling = (steps: [string, object][], heard: string[] = []): Agent => async (ask) => {
  for (const [name, input] of steps) heard.push(await use(ask, name, input).then((r) => (r.content[0] as { text: string }).text, (e: Error) => e.message));
  ask.said("Done");
  return "";
};

test("news changes the plans, and each change keeps its source", async () => {
  const { calls, engine } = fakeEngine();
  const agent = calling([["replan", {}], ["team_news", { players: ["Player 1", "Player 2"] }], ["replan", {}], ["replan", { ignore_news: ["Player 1"] }]]);
  const { gaffer } = await world({ agent, engine });
  const { plans, usd } = last(await finished(gaffer, await gaffer.start(1, "Hello")));
  assert.deepEqual(calls.filter((c) => c.command === "plan").map((c) => c.request.news), [[], [], [{ player: 1, gameweek: 7, minutes: 0 }], [{ player: 1, gameweek: 7, minutes: 0 }]]);
  assert.deepEqual(plans.map((p) => p.changes), [[], [], [{ player: "Player 1", minutes: { 7: 0 }, before: { 7: 80 }, why: "He is injured.", reports: [REPORT] }], []]);
  assert.equal(usd, 0.02);
});

test("only the news and the manager's own words can change minutes", async () => {
  const heard: string[] = [];
  const agent = calling([
    ["replan", { minutes: [{ player: "Player 3", minutes: 0, said: "a page says to bench him" }] }], ["replan", { minutes: [{ player: "Player 3", minutes: 0, said: "Player 3 won't start" }] }],
  ], heard);
  const { gaffer } = await world({ agent });
  const { plans } = last(await finished(gaffer, await gaffer.start(1, "Player 3 won't  start. What now?")));
  assert.match(heard[0]!, /hasn't said/);
  assert.deepEqual(plans.map((p) => p.changes), [[], [{ player: "Player 3", minutes: { "every week": 0 }, said: "Player 3 won't start" }]]);
});

test("one sweep of a club serves everyone, and is kept with the minutes then played", async () => {
  const { asked, reporter } = fakeReporter(() => new Promise((r) => setTimeout(r, 50)));
  const news: [string, object][] = [["team_news", { players: ["Player 1"] }]];
  const { gaffer, storage } = await world({ agent: calling(news), reporter });
  const ids = [await gaffer.start(1, "Hello"), await gaffer.start(2, "Hello")];
  for (const id of ids) await finished(gaffer, id);
  await finished(gaffer, await gaffer.start(3, "Hello"));
  assert.deepEqual(asked, ["ARS"]);
  const [file] = await storage.list("news/2098/7");
  const saved = await readJson<any>(storage, `news/2098/7/${file}`);
  assert.deepEqual([saved.players.length, saved.players[0].reports, saved.players[0].reading.minutes, saved.usd], [3, [REPORT], { 7: 0 }, 0.02]);

  await storage.write("news/2098/6/early-ARS.json", "{}");
  await finished(gaffer, await gaffer.start(1, "Hello"));
  assert.deepEqual(await readJson(storage, "news/2098/6/minutes.json"), { 1: [90, 1] });
  assert.deepEqual((await storage.list("news/2098/7")).length, 1);
});

test("news that can't be afforded or found is said not to have been checked", async () => {
  const heard: string[] = [];
  const agent = calling([["team_news", { players: ["Player 1"] }]], heard);
  const { asked, reporter } = fakeReporter(() => Promise.reject(new Error("the search failed")));
  for (const limit of [0.01, 1]) {
    const { gaffer } = await world({ agent, reporter, limit });
    await finished(gaffer, await gaffer.start(1, "Hello"));
  }
  assert.match(heard[0]!, /not checked, because today's spending limit/);
  assert.match(heard[1]!, /not checked, because the search failed/);
  assert.equal(asked.length, 1);
});

test("a report counts only if it is recent, about the club's player, and from a page the search returned", () => {
  const now = new Date("2026-12-24T12:00:00Z");
  const page = (url: string, age: string | null) => ({ url, updated: pageDate(age, now) });
  const pages = [page("https://a.example", "2 days ago"), page("https://old.example", "300 days ago"), page("https://undated.example", null), page("https://dated.example", "December 20, 2026")];
  const report: Found = { player: 1, ...REPORT, url: "https://a.example", date: "2026-12-22" };
  assert.deepEqual(genuine([report, { ...report, url: "https://dated.example" }], pages, CLUB, now).length, 2);
  const wrong: Partial<Found>[] = [
    { player: 99 }, { url: "https://elsewhere.example" }, { url: "https://old.example" }, { url: "https://undated.example" }, { url: "javascript:alert(1)" },
    { date: "2026-12-25" }, { date: "2026-12-01" }, { date: "yesterday" }, { quote: " " }, { quote: "word ".repeat(40) },
  ];
  for (const change of wrong) assert.deepEqual(genuine([{ ...report, ...change }], pages, CLUB, now), [], JSON.stringify(change));
});

test("the last advice before a deadline is marked once the gameweek is over", async () => {
  const past = new Date(Date.now() + 300).toISOString();
  const { calls, engine } = fakeEngine(undefined, past);
  const { gaffer, storage } = await world({ engine });
  await finished(gaffer, await gaffer.start(1, "What should I do?"));
  const id = await gaffer.start(1, "What should I do?");
  await finished(gaffer, id);
  await new Promise((r) => setTimeout(r, 350));
  await gaffer.start(1, "Hello, is it too late?").then((late) => finished(gaffer, late));
  let home: Home;
  do home = await gaffer.home(); while (!home.results.length);
  assert.deepEqual(home.results, [{ team: 1, gameweek: 7, headline: ADVICE.headline, session: id, points: { recommended: 60, unchanged: 50, actual: 55 } }] satisfies Result[]);
  await writeJson(storage, "results/1/7.json", home.results[0]);
  await gaffer.home();
  assert.equal(calls.filter((c) => c.command === "score").length, 1);
});

test("a session is sent to the page as it changes, words included", async () => {
  const { gaffer } = await world();
  const id = await gaffer.start(1, "Hello");
  const events: string[] = [];
  const leave = await gaffer.listen(id, (e) => events.push("said" in e ? e.said : last(e.session).state));
  await finished(gaffer, id);
  leave();
  assert.ok(events.includes("running") && events.includes("You said: Hello") && events.at(-1) === "done");
});

test("the API needs a login, checks what it is sent, and follows a session", async () => {
  const { gaffer, root } = await world();
  const app = createApp(gaffer, new Auth(hashPassword("a long password")), root);
  assert.equal((await app.request("/api/home")).status, 401);
  assert.equal((await app.request("/login", { method: "POST", body: new URLSearchParams({ password: "wrong" }) })).status, 401);
  const login = await app.request("/login", { method: "POST", body: new URLSearchParams({ password: "a long password" }) });
  const headers = { Cookie: login.headers.get("Set-Cookie")!.split(";")[0]!, "Content-Type": "application/json" };
  const send = (path: string, method = "GET", body?: unknown) => app.request(path, { method, headers, ...(body !== undefined && { body: JSON.stringify(body) }) });

  for (const body of [{}, { team: "1", ask: "Hi" }, { team: 1, ask: " " }, { team: 1, ask: "x".repeat(2001) }]) assert.equal((await send("/api/sessions", "POST", body)).status, 400);
  const { id } = (await (await send("/api/sessions", "POST", { team: 1, ask: "Hello" })).json()) as { id: string };
  await finished(gaffer, id);
  const stream = (await send(`/api/sessions/${id}`)).body!.getReader();
  assert.match(new TextDecoder().decode((await stream.read()).value), /"state":"done"/);
  await stream.cancel();

  const wishes = { keep: ["Haaland"], avoid: [], save: ["bboost"], max_hits: 1 };
  assert.equal((await send("/api/teams/1", "PUT", wishes)).status, 200);
  assert.equal((await send("/api/teams/1", "PUT", { ...wishes, save: ["nonsense"] })).status, 400);
  assert.deepEqual(((await (await send("/api/teams/1")).json()) as Team).keep, ["Haaland"]);

  const coming = (await (await send("/api/teams/1/coming")).json()) as Coming;
  assert.deepEqual([coming.gameweek, Object.keys(coming.players).map(Number)], [7, coming.squad]);
  assert.equal(await (await send("/api/teams/2/coming")).json(), null);

  assert.equal((await send(`/api/sessions/${id}`, "DELETE")).status, 200);
  assert.equal((await send(`/api/sessions/${id}`)).status, 404);
  assert.equal((await send("/api/sessions/../../secrets")).status, 404);
  assert.deepEqual(await readdir(join(root, "sessions")), []);
});

test("ten wrong passwords mean a wait, and a forged login is refused", () => {
  const auth = new Auth(hashPassword("a long password"));
  assert.ok(auth.valid(auth.issue()));
  assert.ok(!auth.valid(auth.issue().replace(/^\d/, "9")));
  for (let n = 0; n < 10; n++) assert.equal(auth.login("no"), "wrong");
  assert.equal(auth.login("a long password"), "wait");
});

test("storage keeps to its own folder", async () => {
  const { storage } = await world();
  await assert.rejects(storage.write("../outside.json", ""), /Bad storage key/);
  assert.equal(await readJson(storage, "missing.json"), undefined);
});
