import { spawn } from "node:child_process";
import { resolve } from "node:path";

/** Something the manager can put right, in words meant for them. */
export class UserError extends Error {}

export type Command = "fetch" | "plan" | "players" | "clubs" | "score";
export type Engine = <T>(command: Command, request: object, signal?: AbortSignal, waiting?: () => void) => Promise<T>;

const LIMIT_MS = 5 * 60_000;
const running = new Set<number>();
// The solver starts processes of its own, so the whole group has to be stopped.
const stop = (pid: number) => {
  try {
    process.kill(-pid, "SIGKILL");
  } catch {} // already gone
};
process.on("exit", () => running.forEach(stop));

/** One command of the Python engine, in a process of its own. */
export function pythonEngine(python = resolve(import.meta.dirname, "../engine/.venv/bin/python")): Engine {
  const run = <T>(command: Command, request: object, signal?: AbortSignal) => new Promise<T>((done, fail) => {
    signal?.throwIfAborted();
    // The engine reads the web but has no use for the API key or the password.
    const env = { PATH: process.env.PATH, HOME: process.env.HOME, GAFFER_WORKERS: process.env.GAFFER_WORKERS };
    const child = spawn(python, ["-m", "gaffer", command], { env, detached: true });
    const pid = child.pid;
    if (pid) running.add(pid);
    const kill = () => pid && stop(pid);
    const timer = setTimeout(kill, LIMIT_MS);
    signal?.addEventListener("abort", kill, { once: true });
    let out = "";
    let problem = "";
    child.stdout.setEncoding("utf8").on("data", (text) => (out += text));
    child.stderr.setEncoding("utf8").on("data", (text) => (problem = (problem + text).slice(-4000)));
    child.stdin.on("error", () => {}); // it stopped before reading everything, which "close" reports
    child.stdin.end(JSON.stringify(request));
    child.on("error", fail);
    child.on("close", (code) => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", kill);
      if (pid) running.delete(pid);
      if (signal?.aborted) return fail(signal.reason);
      if (code !== 0) return fail(new Error(`The engine's ${command} command failed: ${problem.trim() || "it took too long"}`));
      const answer = JSON.parse(out);
      return answer.error ? fail(new UserError(answer.error)) : done(answer);
    });
  });
  return takeTurns(run);
}

/** A solve uses every processor, so plans wait for each other. So do the commands that read FPL's site, to be gentle with it. */
export function takeTurns(engine: Engine): Engine {
  const line = () => ({ last: Promise.resolve() as Promise<unknown>, ahead: 0 });
  const [solving, fetching] = [line(), line()];
  return <T>(command: Command, request: object, signal?: AbortSignal, waiting?: () => void) => {
    if (command === "players" || command === "clubs") return engine<T>(command, request, signal);
    const queue = command === "plan" ? solving : fetching;
    if (queue.ahead++) waiting?.();
    const mine = queue.last.then(() => {
      signal?.throwIfAborted();
      return engine<T>(command, request, signal);
    }).finally(() => queue.ahead--);
    queue.last = mine.catch(() => {});
    // Someone who stops while waiting shouldn't have to wait to be told so.
    const stopped = new Promise<never>((_, fail) => signal?.addEventListener("abort", () => fail(signal.reason), { once: true }));
    return Promise.race([mine, stopped]);
  };
}
