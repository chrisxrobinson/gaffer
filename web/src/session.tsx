import { useEffect, useRef, useState } from "react";
import { findPlan, type Session, type Turn } from "../../server/types.ts";
import { Advice } from "./advice.tsx";
import { api, go, useAction, useSession } from "./api.ts";
import { Ask } from "./ask.tsx";
import { duration, when } from "./words.ts";

export function SessionPage({ id }: { id: string }) {
  const { session, said, gone } = useSession(id);
  const { error, busy, act } = useAction();
  const last = session?.turns.at(-1);
  const turns = session?.turns.length ?? 0;
  const shown = useRef(0);
  useEffect(() => {
    if (shown.current && turns > shown.current) document.querySelector("article:last-of-type")?.scrollIntoView();
    shown.current = turns;
  }, [turns]);
  if (gone) return <div className="page"><h1>There is no such session.</h1></div>;
  if (!session || !last) return <div className="page" aria-busy="true" />;

  const running = last.state === "running";
  const post = (path: string, body?: unknown) => act(() => api(`/api/sessions/${id}/${path}`, "POST", body));
  const remove = () => confirm("Delete this session?") && void act(async () => {
    await api(`/api/sessions/${id}`, "DELETE");
    go("/");
  });
  return (
    <>
      <div className="page">
        <h1 className="unseen">{session.name}{session.gameweek && `, gameweek ${session.gameweek}`}</h1>
        {session.turns.map((turn) => <TurnView key={turn.at} turn={turn} session={session} said={turn === last ? said : undefined} />)}
        {!running && last.state !== "done" && <p className="again"><button className="solid" onClick={() => post("again")} disabled={busy}>Run again</button></p>}
        <p role="alert">{error}</p>
        {!running && (
          <footer>
            {session.fetched_at && <>Prices and squad are from {when(session.fetched_at)}. Start a new session for the latest. </>}
            <button className="link" onClick={remove} disabled={busy}>Delete this session</button>
          </footer>
        )}
      </div>
      <p className="unseen" role="status">{running ? last.steps.at(-1) : last.state === "done" ? "Gaffer has answered" : ""}</p>
      <Ask onAsk={(ask) => post("ask", { ask })} onStop={running ? () => void post("stop") : undefined} busy={busy} />
    </>
  );
}

const ENDED: Partial<Record<Turn["state"], string>> = {
  interrupted: "Gaffer stopped while it was working on this, so there is no answer.",
  stopped: "You stopped this before it finished.",
  failed: "This didn't work.",
};

function TurnView({ turn, session, said }: { turn: Turn; session: Session; said?: string }) {
  const found = turn.recommendation && findPlan(session.turns, turn.recommendation.plan);
  const text = (said ?? turn.text).trim();
  const plans = turn.plans.reduce((sum, p) => sum + p.plans.length, 0);
  const steps = turn.steps.map((step, n) => <li key={n}>{step}</li>);
  return (
    <article aria-busy={turn.state === "running"}>
      <p className="me">{turn.ask}</p>
      {turn.state === "running" ? (
        <>
          <ol className="steps">{steps}</ol>
          <p className="dim"><Elapsed since={turn.at} />. You can close this page. The answer will be here when you come back.</p>
        </>
      ) : (
        <details>
          <summary>{turn.state !== "done" ? "How far it got" : `${plans ? `Compared ${plans} plan${plans === 1 ? "" : "s"}` : "Answered"} in ${duration(turn.seconds ?? 0)}`}</summary>
          <ol>{steps}</ol>
          {found && text && <p className="said">{text}</p>}
        </details>
      )}
      {!found && text && <Said text={text} />}
      {found && <Advice words={turn.recommendation!} {...found} />}
      {ENDED[turn.state] && <p className="warn">{ENDED[turn.state]} {turn.error}</p>}
    </article>
  );
}

/** Claude's words, with the bold it sometimes uses. */
const Said = ({ text }: { text: string }) => (
  <p className="said">{text.split(/\*\*(.+?)\*\*/).map((part, n) => (n % 2 ? <strong key={n}>{part}</strong> : part))}</p>
);

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return <>{duration(Math.max(0, Math.round((now - Date.parse(since)) / 1000)))} so far</>;
}
