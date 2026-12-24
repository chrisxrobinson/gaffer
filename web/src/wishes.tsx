import { useEffect, useState, type FormEvent } from "react";
import { CHIPS, type Chip, type Team } from "../../server/types.ts";
import { api, useAction } from "./api.ts";

const names = (text: string) => text.split(",").map((n) => n.trim()).filter(Boolean);

/** What Gaffer remembers about a team. Claude adds to it when told to, and it can be changed or cleared here. */
export function Wishes({ team }: { team: number }) {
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
    <details>
      <summary>Standing wishes for this team</summary>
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
        <button disabled={busy}>Save</button>
        <p role="status">{error || (done && "Saved")}</p>
      </form>
    </details>
  );
}
