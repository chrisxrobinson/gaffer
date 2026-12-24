import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import type { Home, Session } from "../../server/types.ts";

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(path, { method, ...(body !== undefined && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });
  if (response.status === 401) location.assign("/login");
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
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

export function useHome(path: string) {
  const [home, setHome] = useState<Home>();
  const load = useCallback(() => void api<Home>("/api/home").then(setHome, () => {}), []);
  useEffect(() => {
    load();
    const timer = setInterval(() => document.hidden || load(), 10_000);
    return () => clearInterval(timer);
  }, [load, path]);
  return home;
}

/** Follows a session as it runs. The browser reconnects by itself, and gets the whole session again when it does. */
export function useSession(id: string) {
  const [state, setState] = useState<{ session?: Session; said?: string; gone?: boolean }>({});
  useEffect(() => {
    const events = new EventSource(`/api/sessions/${id}`);
    events.onmessage = (e) => {
      const event = JSON.parse(e.data) as { session: Session } | { said: string };
      setState((old) => ("session" in event ? { session: event.session } : { ...old, said: event.said }));
    };
    events.onerror = () => events.readyState === EventSource.CLOSED && setState({ gone: true });
    return () => events.close();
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
