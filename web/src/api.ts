import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import type { Home, Session } from "../../server/types.ts";

const CHANGED = "gaffer-changed";
/** Calls back when the user comes back to the page or changes something. */
function onNews(refresh: () => void) {
  addEventListener(CHANGED, refresh);
  document.addEventListener("visibilitychange", refresh);
  return () => {
    removeEventListener(CHANGED, refresh);
    document.removeEventListener("visibilitychange", refresh);
  };
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(path, { method, ...(body !== undefined && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });
  if (response.status === 401) location.assign("/login");
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  if (method !== "GET") dispatchEvent(new Event(CHANGED));
  return result;
}

/** Runs something the user asked for, says whether it worked, and keeps what went wrong to show them. */
export function useAction() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    const worked = await work().then(() => true, (e: Error) => (setError(e.message), false));
    setBusy(false);
    return worked;
  };
  return { error, busy, act };
}

/** The sessions and results. Asks again only while something is running, so that a page left open lets the server sleep. */
export function useHome(path: string) {
  const [home, setHome] = useState<Home>();
  const load = useCallback(() => void (document.hidden || api<Home>("/api/home").then(setHome, () => {})), []);
  const running = home?.sessions.some((s) => s.state === "running");
  useEffect(load, [load, path]);
  useEffect(() => onNews(load), [load]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(load, 10_000);
    return () => clearInterval(timer);
  }, [load, running]);
  return home;
}

/** Follows a session for as long as it runs and the page is in view. The browser reconnects by itself, and gets the whole session again when it does. */
export function useSession(id: string) {
  const [state, setState] = useState<{ session?: Session; said?: string; gone?: boolean }>({});
  useEffect(() => {
    let events: EventSource | undefined;
    const follow = () => {
      events?.close();
      if (document.hidden) return;
      const mine = (events = new EventSource(`/api/sessions/${id}`));
      mine.onmessage = (e) => {
        const event = JSON.parse(e.data) as { session: Session } | { said: string };
        setState((old) => ("session" in event ? { session: event.session } : { ...old, said: event.said }));
        if ("session" in event && event.session.turns.at(-1)?.state !== "running") mine.close();
      };
      mine.onerror = () => mine.readyState === EventSource.CLOSED && setState({ gone: true });
    };
    follow();
    const leave = onNews(follow);
    return () => {
      leave();
      events?.close();
    };
  }, [id]);
  return state;
}

const subscribe = (changed: () => void) => {
  addEventListener("popstate", changed);
  return () => removeEventListener("popstate", changed);
};
export const usePath = () => useSyncExternalStore(subscribe, () => location.pathname);
export function go(path: string) {
  history.pushState(null, "", path);
  dispatchEvent(new PopStateEvent("popstate"));
}

const TEAM = "gaffer-team";
/** The team this browser asks about. */
export function useTeam() {
  const [team, setTeam] = useState(Number(localStorage.getItem(TEAM)) || undefined);
  const change = (id?: number) => {
    if (id) localStorage.setItem(TEAM, String(id));
    else localStorage.removeItem(TEAM);
    setTeam(id);
  };
  return [team, change] as const;
}
