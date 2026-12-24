import { useEffect, useState } from "react";
import { CHIPS, type Coming } from "../../server/types.ts";
import { api, go, useAction, useTeam } from "./api.ts";
import { Ask } from "./ask.tsx";
import { PlayerShirt, TeamSheet } from "./kit.tsx";
import { list, million, when } from "./words.ts";

const QUESTIONS = ["What should I do this week?", "When should I play my chips?", "Who should be captain?"];

export function Start() {
  const [team, setTeam] = useTeam();
  const [coming, setComing] = useState<Coming | null>(null);
  const { error, busy, act } = useAction();
  useEffect(() => {
    setComing(null);
    if (team) void api<Coming | null>(`/api/teams/${team}/coming`).then(setComing, () => {});
  }, [team]);
  if (!team) return <WhichTeam onTeam={setTeam} />;

  const ask = (question: string) => act(async () => go(`/s/${(await api<{ id: string }>("/api/sessions", "POST", { team, ask: question })).id}`));
  return (
    <>
      <div className="page">
        <h1>{coming ? `Gameweek ${coming.gameweek} closes ${when(coming.deadline)}.` : "What do you want to know?"}</h1>
        {coming && <p className="lead">You have {coming.free_transfers} free transfer{coming.free_transfers === 1 ? "" : "s"} and {million(coming.bank)}. {expiring(coming)}</p>}
        <ul className="questions">{QUESTIONS.map((q) => <li key={q}><button onClick={() => ask(q)} disabled={busy}>{q}</button></li>)}</ul>
        <p role="alert">{error}</p>
        {coming && (
          <section>
            <h2>Your squad</h2>
            <TeamSheet ids={coming.squad} players={coming.players} draw={(id) => {
              const p = coming.players[id]!;
              return <PlayerShirt key={id} player={p}>{p.points[coming.gameweek]!.toFixed(1)}{p.news && <em>, doubt</em>}</PlayerShirt>;
            }} />
          </section>
        )}
      </div>
      <Ask onAsk={ask} busy={busy} />
    </>
  );
}

function expiring({ chips, gameweek }: Coming) {
  const soon = chips.filter((c) => c.until - gameweek < 6);
  return soon.length ? `Your ${list(soon.map((c) => CHIPS[c.chip]))} expire${soon.length === 1 ? "s" : ""} after gameweek ${soon[0]!.until}. You can play one chip a week.` : "";
}

export function WhichTeam({ onTeam }: { onTeam: (team: number) => void }) {
  return (
    <div className="page">
      <h1>Which team is yours?</h1>
      <p className="lead">On the FPL site, open your Points page. Your team ID is the number in its address.</p>
      <form className="line" onSubmit={(e) => { e.preventDefault(); onTeam(Number(new FormData(e.currentTarget).get("team"))); }}>
        <label>Team ID <input name="team" inputMode="numeric" pattern="[1-9][0-9]{0,8}" required /></label>
        <button className="solid">Continue</button>
      </form>
    </div>
  );
}
