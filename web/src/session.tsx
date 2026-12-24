import { useEffect, useState, type FormEvent } from "react";
import { findPlan, type Session, type Turn } from "../../server/types.ts";
import { api, go, useAction, useSession } from "./api.ts";
import { Advice } from "./advice.tsx";

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export function SessionPage({ id }: { id: string }) {
  const { session, said, gone } = useSession(id);
  const { error, busy, act } = useAction();
  const [ask, setAsk] = useState("");
  const last = session?.turns.at(-1);
  if (gone) return <p>There is no such session.</p>;
  if (!session || !last) return <p>Loading…</p>;

  const running = last.state === "running";
  const post = (path: string, body?: unknown) => act(() => api(`/api/sessions/${id}/${path}`, "POST", body));
  const send = (e: FormEvent) => {
    e.preventDefault();
    void post("ask", { ask }).then(() => setAsk(""));
  };
  const remove = () => confirm("Delete this session?") && void act(async () => {
    await api(`/api/sessions/${id}`, "DELETE");
    go("/");
  });
  return (
    <>
      <header>
        <h1>{session.name}{session.gameweek && `, gameweek ${session.gameweek}`}</h1>
        {session.deadline && <small>Deadline {when(session.deadline)}. Data from {when(session.fetched_at!)}: start a new session for the latest.</small>}
      </header>
      {session.turns.map((turn) => <TurnView key={turn.at} turn={turn} session={session} said={turn === last ? said : undefined} />)}
      {running
        ? <button onClick={() => post("stop")} disabled={busy}>Stop</button>
        : <>
            {last.state !== "done" && <button onClick={() => post("again")} disabled={busy}>Run again</button>}
            <form onSubmit={send} className="stack">
              <label>Ask a follow-up <textarea value={ask} onChange={(e) => setAsk(e.target.value)} rows={2} required maxLength={2000} placeholder="What if I keep my Wildcard?" /></label>
              <button disabled={busy}>Ask</button>
            </form>
            <button className="link" onClick={remove} disabled={busy}>Delete this session</button>
          </>}
      <p role="alert">{error}</p>
    </>
  );
}

const ENDED: Partial<Record<Turn["state"], string>> = {
  interrupted: "Gaffer stopped while this was running, so there is no answer. You can run it again.",
  stopped: "You stopped this before it finished.",
  failed: "This didn't work.",
};

function TurnView({ turn, session, said }: { turn: Turn; session: Session; said?: string }) {
  const running = turn.state === "running";
  const found = turn.recommendation && findPlan(session.turns, turn.recommendation.plan);
  return (
    <article aria-busy={running}>
      <p className="ask">{turn.ask}</p>
      <details open={running}>
        <summary>{running ? <Elapsed since={turn.at} /> : `${turn.steps.length} steps, ${turn.seconds ?? 0} seconds, $${turn.usd.toFixed(3)}`}</summary>
        <ol>{turn.steps.map((step, n) => <li key={n}>{step}</li>)}</ol>
      </details>
      {(said || turn.text) && <p className="said">{(said ?? turn.text).trim()}</p>}
      {found && <Advice words={turn.recommendation!} {...found} />}
      {ENDED[turn.state] && <p className="ended">{ENDED[turn.state]} {turn.error}</p>}
    </article>
  );
}

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return <>Working, {Math.max(0, Math.round((now - Date.parse(since)) / 1000))} seconds</>;
}
