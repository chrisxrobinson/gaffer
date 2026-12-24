import { useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import type { Home, Result } from "../../server/types.ts";
import { api, go, useAction, useHome, usePath } from "./api.ts";
import { SessionPage } from "./session.tsx";
import { Wishes } from "./wishes.tsx";
import "./style.css";

const REMEMBERED = "gaffer-team";

function App() {
  const path = usePath();
  const home = useHome(path);
  const id = path.match(/^\/s\/([\w-]+)$/)?.[1];
  return (
    <>
      <nav aria-label="Sessions">
        <a href="/" onClick={(e) => { e.preventDefault(); go("/"); }} aria-current={path === "/" ? "page" : undefined}>New session</a>
        <ul>
          {home?.sessions.map((s) => (
            <li key={s.id}>
              <a href={`/s/${s.id}`} onClick={(e) => { e.preventDefault(); go(`/s/${s.id}`); }} aria-current={s.id === id ? "page" : undefined}>
                <small>{s.name}{s.gameweek && ` · GW${s.gameweek}`}{s.state !== "done" && ` · ${s.state}`}</small>
                {s.title}
              </a>
            </li>
          ))}
        </ul>
        {home && <small>Claude has cost ${home.spent.toFixed(2)} of ${home.limit.toFixed(2)} today</small>}
        <form method="post" action="/logout"><button className="link">Log out</button></form>
      </nav>
      <main>{id ? <SessionPage key={id} id={id} /> : <NewSession home={home} />}</main>
    </>
  );
}

function NewSession({ home }: { home?: Home }) {
  const [team, setTeam] = useState(localStorage.getItem(REMEMBERED) ?? "");
  const [ask, setAsk] = useState("What should I do this week?");
  const { error, busy, act } = useAction();
  const start = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => {
      const { id } = await api<{ id: string }>("/api/sessions", "POST", { team: Number(team), ask });
      localStorage.setItem(REMEMBERED, team);
      go(`/s/${id}`);
    });
  };
  return (
    <>
      <h1>Gaffer</h1>
      <form onSubmit={start} className="stack">
        <label>Team ID <input value={team} onChange={(e) => setTeam(e.target.value.trim())} inputMode="numeric" pattern="[1-9][0-9]*" required size={12} /></label>
        <small>The number in the address of your team's Points page on the FPL site.</small>
        <label>Question <textarea value={ask} onChange={(e) => setAsk(e.target.value)} rows={2} required maxLength={2000} /></label>
        <button disabled={busy}>Ask</button>
        <p role="alert">{error}</p>
      </form>
      {/^[1-9]\d*$/.test(team) && <Wishes key={team} team={Number(team)} />}
      {!!home?.results.length && <Results results={home.results} />}
    </>
  );
}

const Results = ({ results }: { results: Result[] }) => (
  <section>
    <h2>How the advice did</h2>
    <div className="wide">
      <table>
        <thead><tr><th>Gameweek</th><th>Advice</th><th>If followed</th><th>Your team</th><th>No changes</th></tr></thead>
        <tbody>
          {results.map((r) => (
            <tr key={`${r.team}-${r.gameweek}`}><td>{r.gameweek}</td><td>{r.headline}</td><td>{r.points.recommended}</td><td>{r.points.actual}</td><td>{r.points.unchanged}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  </section>
);

createRoot(document.getElementById("root")!).render(<App />);
