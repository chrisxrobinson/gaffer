import { serveStatic } from "@hono/node-server/serve-static";
import { Hono, type Context } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";
import { streamSSE } from "hono/streaming";
import type { Auth } from "./auth.ts";
import type { Gaffer } from "./gaffer.ts";
import { CHIPS, type Chip, type Team } from "./types.ts";

const COOKIE = "gaffer";
const ID = ":id{[0-9]{8}-[0-9]{9}-[0-9a-f]{6}}";
const TEAM = ":team{[1-9][0-9]{0,8}}";
const LOCAL = new Set(["localhost", "127.0.0.1", "[::1]"]);
const PING_MS = 20_000;

const loginPage = (message = "") => `<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Log in · Gaffer</title>
<style>
* { box-sizing: border-box; margin: 0; font: inherit }
:root { color-scheme: light dark; --ink: light-dark(#15191b, #eceeee); --paper: light-dark(#fff, #14181a) }
body { font: 17px/1.45 "Helvetica Neue", Arial, sans-serif; color: var(--ink); background: var(--paper); min-height: 100vh; display: grid; place-items: center }
form { width: min(20rem, 100vw - 2.5rem); display: grid; gap: 14px }
h1 { font-size: 34px; font-weight: 700; letter-spacing: -.03em }
label { display: grid; gap: 6px }
input, button { border: 1.5px solid var(--ink); border-radius: 0; background: none; color: inherit; padding: 12px }
button { background: var(--ink); color: var(--paper); font-weight: 600; cursor: pointer }
:focus-visible { outline: 2px solid var(--ink); outline-offset: 2px }
p { color: light-dark(#b3261e, #ff9c8f) }
</style>
<main><form method="post" action="/login">
<h1>Gaffer</h1>
<label>Password <input type="password" name="password" autocomplete="current-password" required autofocus></label>
<button>Log in</button>
<p role="alert">${message}</p>
</form></main></html>`;

const question = (value: unknown) => (typeof value === "string" && value.trim() && value.length <= 2000 ? value.trim() : undefined);
const texts = (value: unknown): value is string[] => Array.isArray(value) && value.length <= 15 && value.every((v) => typeof v === "string" && v.trim() && v.length <= 60);
const whole = (value: unknown, most: number): value is number => Number.isInteger(value) && (value as number) >= 0 && (value as number) <= most;

/** A manager's wishes and corrections from the page, or undefined if they make no sense. */
function wishes(body: Record<string, unknown>): Partial<Team> | undefined {
  const { keep, avoid, save, max_hits, correction } = body;
  if (!texts(keep) || !texts(avoid) || !texts(save) || !save.every((c) => c in CHIPS) || !(max_hits === undefined || whole(max_hits, 5))) return undefined;
  const team = { keep, avoid, save: save as Chip[], max_hits };
  if (correction === undefined) return { ...team, correction: undefined };
  const { gameweek, free_transfers, made } = correction as NonNullable<Team["correction"]>;
  if (!whole(gameweek, 38) || !(free_transfers === undefined || whole(free_transfers, 5)) || !Array.isArray(made) || !made.every((t) => texts([t?.out, t?.in]))) return undefined;
  return { ...team, correction: { gameweek, free_transfers, made: made.map((t) => ({ out: t.out, in: t.in })) } };
}

export function createApp(gaffer: Gaffer, auth: Auth, dist: string) {
  const app = new Hono();

  app.use(async (c, next) => {
    await next();
    c.header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'");
    c.header("X-Content-Type-Options", "nosniff");
    c.header("Referrer-Policy", "same-origin");
    c.header("X-Robots-Tag", "noindex");
    if (!c.res.headers.has("Cache-Control")) c.header("Cache-Control", "private, no-store");
  });

  app.get("/login", (c) => c.html(loginPage()));
  app.post("/login", async (c) => {
    const { password } = await c.req.parseBody();
    const result = typeof password === "string" ? auth.login(password) : "wrong";
    if (result === "wait") return c.html(loginPage("Too many attempts. Try again in 15 minutes."), 429);
    if (result === "wrong") return c.html(loginPage("Wrong password."), 401);
    setCookie(c, COOKIE, auth.issue(), { httpOnly: true, sameSite: "Lax", path: "/", maxAge: auth.maxAge, secure: !LOCAL.has(new URL(c.req.url).hostname) });
    return c.redirect("/", 303);
  });

  // Everything registered after this needs a login.
  app.use(async (c, next) => {
    if (auth.valid(getCookie(c, COOKIE))) return next();
    return c.req.path.startsWith("/api/") ? c.json({ error: "Log in first" }, 401) : c.redirect("/login");
  });

  app.post("/logout", (c) => {
    deleteCookie(c, COOKIE, { path: "/" });
    return c.redirect("/login", 303);
  });

  const json = (c: Context) => c.req.json().catch(() => ({})) as Promise<Record<string, unknown>>;
  const reply = (c: Context, result: string) =>
    result === "missing" ? c.json({ error: "There is no such session" }, 404) : result === "busy" ? c.json({ error: "That session is busy, or has nothing to run again" }, 409) : c.json({ ok: true });

  app.get("/api/home", async (c) => c.json(await gaffer.home()));

  app.post("/api/sessions", async (c) => {
    const { team, ask } = await json(c);
    if (!Number.isInteger(team) || !((team as number) > 0 && (team as number) < 1e9)) return c.json({ error: "Give your team ID, a number" }, 400);
    const asked = question(ask);
    return asked ? c.json({ id: await gaffer.start(team as number, asked) }, 201) : c.json({ error: "Ask something, in up to 2,000 characters" }, 400);
  });
  app.post(`/api/sessions/${ID}/ask`, async (c) => {
    const asked = question((await json(c)).ask);
    return asked ? reply(c, await gaffer.ask(c.req.param("id"), asked)) : c.json({ error: "Ask something, in up to 2,000 characters" }, 400);
  });
  app.post(`/api/sessions/${ID}/again`, async (c) => reply(c, await gaffer.again(c.req.param("id"))));
  app.post(`/api/sessions/${ID}/stop`, async (c) => {
    await gaffer.stop(c.req.param("id"));
    return c.json({ ok: true });
  });
  app.delete(`/api/sessions/${ID}`, async (c) => {
    await gaffer.remove(c.req.param("id"));
    return c.json({ ok: true });
  });

  /** The session now, then every change to it until the page goes away. */
  app.get(`/api/sessions/${ID}`, async (c) => {
    const id = c.req.param("id");
    if (!(await gaffer.session(id))) return reply(c, "missing");
    return streamSSE(c, async (stream) => {
      const leave = await gaffer.listen(id, (event) => void stream.writeSSE({ data: JSON.stringify(event) }));
      const ping = setInterval(() => void stream.write(": still here\n\n"), PING_MS);
      await new Promise<void>((done) => stream.onAbort(done));
      clearInterval(ping);
      leave();
    });
  });

  app.get(`/api/teams/${TEAM}`, async (c) => c.json(await gaffer.team(Number(c.req.param("team")))));
  app.get(`/api/teams/${TEAM}/coming`, async (c) => c.json((await gaffer.coming(Number(c.req.param("team")))) ?? null));
  app.put(`/api/teams/${TEAM}`, async (c) => {
    const changes = wishes(await json(c));
    if (!changes) return c.json({ error: "Those settings don't make sense" }, 400);
    await gaffer.saveTeam(Number(c.req.param("team")), changes);
    return c.json({ ok: true });
  });
  app.all("/api/*", (c) => c.json({ error: "Not found" }, 404));

  app.use("/assets/*", serveStatic({ root: dist }));
  app.get("/assets/*", (c) => c.notFound());
  app.get("*", serveStatic({ root: dist, path: "index.html" }));

  app.onError((error, c) => {
    console.error(error);
    return c.json({ error: "Something went wrong" }, 500);
  });
  return app;
}
