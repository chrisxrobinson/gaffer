import { useEffect, useState, type FormEvent } from "react";
import { CHIPS, type Chip, type Home, type Result, type Team } from "../../server/types.ts";
import { api, useAction, useTeam } from "./api.ts";
import { WhichTeam } from "./start.tsx";

/** The quiet page: what Gaffer remembers, how its advice did, and what it costs. */
export function TeamPage({ home }: { home?: Home }) {
  const [team, setTeam] = useTeam();
  if (!team) return <WhichTeam onTeam={setTeam} />;
  const results = home?.results.filter((r) => r.team === team) ?? [];
  return (
    <div className="page">
      <h1>Your team</h1>
      <p>Team ID {team}. <button className="link" onClick={() => setTeam(undefined)}>Use another team</button></p>
      <Wishes key={team} team={team} />
      {!!results.length && <Results results={results} />}
      {home && <section><h2>Cost</h2><p>Claude has cost ${home.month.toFixed(2)} this month, for everyone together. It may cost ${home.limit.toFixed(2)} a day, and has cost ${home.spent.toFixed(2)} today.</p></section>}
      <form method="post" action="/logout"><button className="link">Log out</button></form>
    </div>
  );
}

const Results = ({ results }: { results: Result[] }) => (
  <section>
    <h2>How the advice did</h2>
    <table>
      <thead><tr><th>Gameweek</th><th>Advice</th><th>Your team</th><th>No changes</th></tr></thead>
      <tbody>
        {results.map((r) => <tr key={r.gameweek}><th scope="row">{r.gameweek}</th><td>{r.points.recommended}</td><td>{r.points.actual}</td><td>{r.points.unchanged}</td></tr>)}
      </tbody>
    </table>
  </section>
);

const names = (text: string) => text.split(",").map((n) => n.trim()).filter(Boolean);

/** What Gaffer remembers about a team. Claude adds to it when told to, and it can be changed or cleared here. */
function Wishes({ team }: { team: number }) {
  const [saved, setSaved] = useState<Team>();
  const [done, setDone] = useState(false);
  const { error, busy, act } = useAction();
  const load = () => api<Team>(`/api/teams/${team}`).then(setSaved);
  useEffect(() => void load().catch(() => {}), [team]);
  if (!saved) return null;

  const save = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const hits = form.get("max_hits") as string;
    void act(async () => {
      await api(`/api/teams/${team}`, "PUT", {
        keep: names(form.get("keep") as string), avoid: names(form.get("avoid") as string), save: form.getAll("save"),
        max_hits: hits === "" ? undefined : Number(hits), correction: form.get("forget") ? undefined : saved.correction,
      });
      await load();
      setDone(true);
    });
  };
  const { correction } = saved;
  return (
    <section>
      <h2>What Gaffer remembers</h2>
      <p>It learns these when you tell it, such as “never sell Salah from now on”.</p>
      <form onSubmit={save} onChange={() => setDone(false)} className="stack" key={JSON.stringify(saved)}>
        <label>Never sell <input name="keep" defaultValue={saved.keep.join(", ")} placeholder="Names, with commas between" /></label>
        <label>Never buy <input name="avoid" defaultValue={saved.avoid.join(", ")} placeholder="Names, with commas between" /></label>
        <fieldset>
          <legend>Save for later</legend>
          {(Object.keys(CHIPS) as Chip[]).map((c) => <label key={c}><input type="checkbox" name="save" value={c} defaultChecked={saved.save.includes(c)} /> {CHIPS[c]}</label>)}
        </fieldset>
        <label>Most hits in a week <input name="max_hits" type="number" min={0} max={5} defaultValue={saved.max_hits} placeholder="Any" /></label>
        {correction && (
          <label>
            <input type="checkbox" name="forget" /> Forget what you said about gameweek {correction.gameweek}: {[
              ...(correction.free_transfers === undefined ? [] : [`${correction.free_transfers} free transfers left`]), ...correction.made.map((t) => `${t.out} already swapped for ${t.in}`),
            ].join(", ")}
          </label>
        )}
        <button className="solid" disabled={busy}>Save</button>
        <p role="status">{error || (done && "Saved")}</p>
      </form>
    </section>
  );
}
