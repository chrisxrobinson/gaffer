import "@fontsource-variable/familjen-grotesk";
import { useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Home, Summary } from "../../server/types.ts";
import { go, useHome, usePath } from "./api.ts";
import { SessionPage } from "./session.tsx";
import { Start } from "./start.tsx";
import { TeamPage } from "./team.tsx";
import "./style.css";

const STATE: Partial<Record<Summary["state"], string>> = { running: "Working", interrupted: "Interrupted", stopped: "Stopped", failed: "Didn't work" };

function App() {
  const path = usePath();
  const home = useHome(path);
  const [open, setOpen] = useState(false); // the session list, on a phone
  const id = path.match(/^\/s\/([\w-]+)$/)?.[1];
  const title = home?.sessions.find((s) => s.id === id)?.title ?? (path === "/team" ? "Your team" : undefined);
  useEffect(() => {
    setOpen(false);
    scrollTo(0, 0);
  }, [path]);
  useEffect(() => { document.title = title ? `${title} · Gaffer` : "Gaffer"; }, [title]);
  return (
    <>
      <header className={open ? "open" : ""}>
        <a href="/" className="name" onClick={follow}>Gaffer</a>
        <button className="link" aria-expanded={open} aria-controls="sessions" onClick={() => setOpen(!open)}>Sessions</button>
        <nav id="sessions" aria-label="Sessions">
          <Link to="/" path={path}>New session</Link>
          <ul>{home?.sessions.map((s) => <li key={s.id}><Link to={`/s/${s.id}`} path={path}><Entry session={s} home={home} /></Link></li>)}</ul>
          <Link to="/team" path={path}>Your team</Link>
        </nav>
      </header>
      <main>{id ? <SessionPage key={id} id={id} /> : path === "/team" ? <TeamPage home={home} /> : <Start />}</main>
    </>
  );
}

function follow(e: MouseEvent<HTMLAnchorElement>) {
  if (e.metaKey || e.ctrlKey || e.shiftKey) return;
  e.preventDefault();
  go(e.currentTarget.pathname);
}
const Link = ({ to, path, children }: { to: string; path: string; children: ReactNode }) => <a href={to} onClick={follow} aria-current={to === path ? "page" : undefined}>{children}</a>;

function Entry({ session, home }: { session: Summary; home: Home }) {
  const points = home.results.find((r) => r.session === session.id)?.points.recommended;
  const several = new Set(home.sessions.map((s) => s.team)).size > 1;
  const about = [...(several ? [session.name] : []), ...(points === undefined ? [] : [`${points} points`]), ...(STATE[session.state] ? [STATE[session.state]] : [])].join(", ");
  return <><span>{session.gameweek && `GW${session.gameweek}`}</span><span><span className="title">{session.title}</span>{about && <small>{about}</small>}</span></>;
}

createRoot(document.getElementById("root")!).render(<App />);
