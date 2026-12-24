import { CHIPS, type Change, type ChipPlan, type Plan, type Plans, type Recommendation, type Week } from "../../server/types.ts";
import { PlayerShirt, TeamSheet } from "./kit.tsx";
import { list, million, sentence, when } from "./words.ts";

const FEW = 3;
const count = (n: number, thing: string) => `${n || "no"} ${thing}${n === 1 ? "" : "s"}`;

/** The recommendation. Every name and figure comes from the plan, and only the headline, reasons and warnings are Claude's. */
export function Advice({ words, answer, plan }: { words: Recommendation; answer: Plans; plan: Plan }) {
  const now = plan.weeks[0]!;
  const player = (id: number) => answer.players[id]!;
  const name = (id: number) => player(id).name;
  const news = new Set(now.transfers.map((t) => t.in));
  const moves = ({ transfers }: Week) => (transfers.length > FEW ? count(transfers.length, "change") : list(transfers.map((t) => `${name(t.out)} to ${name(t.in)}`)) || "No changes");
  const facts = [
    ...(now.chip ? [CHIPS[now.chip]] : []), count(now.transfers.length, "transfer"), ...(now.hits ? [`${now.hits * 4} points paid for extra transfers`] : []),
    `${name(now.captain)} captain`,
  ];
  return (
    <>
      <h2>{words.headline}</h2>
      <p className="lead">{sentence(facts.join(", "))}.</p>
      {!plan.solved && <p className="warn">The planner ran out of time, so this only picks a line-up from your squad.</p>}
      {answer.notes.map((note) => <p key={note} className="warn">{note}</p>)}

      {!!now.transfers.length && (
        <section className={`swap ${now.transfers.length > FEW ? "" : "few"}`}>
          <div className="out"><h3>Out</h3><ul className="players">{now.transfers.map((t) => <PlayerShirt key={t.out} player={player(t.out)} />)}</ul></div>
          <div><h3>In</h3><ul className="players">{now.transfers.map((t) => <PlayerShirt key={t.in} player={player(t.in)}>{million(player(t.in).price)}</PlayerShirt>)}</ul></div>
          <p>{million(now.bank)} left in the bank.</p>
        </section>
      )}

      <section>
        <h3>Line-up, {now.points} projected points</h3>
        <TeamSheet ids={now.xi} bench={now.bench} players={answer.players} draw={(id) => (
          <PlayerShirt key={id} player={player(id)} mark={id === now.captain ? "C" : id === now.vice ? "V" : undefined}>
            {player(id).points[now.gameweek]!.toFixed(1)}{news.has(id) && ", new"}{player(id).news && <em>, doubt</em>}
          </PlayerShirt>
        )} />
      </section>

      <section><h3>Why</h3><dl>{words.reasons.map((r, n) => <div key={n}><dt>{r.about}</dt><dd>{r.why}</dd></div>)}</dl></section>

      {!!answer.changes?.length && <section><h3>News that changed the plan</h3><ul className="plain">{answer.changes.map((c, n) => <News key={n} {...c} />)}</ul></section>}

      {!!words.watch.length && <section><h3>Before {when(answer.deadline)}</h3><ul>{words.watch.map((w) => <li key={w}>{w}</li>)}</ul></section>}

      <section>
        <h3>The next {plan.weeks.length} weeks, {Math.round(plan.total)} points</h3>
        <ol className="strip">
          {plan.weeks.map((w) => <li key={w.gameweek}><b>{w.gameweek}</b><strong>{w.chip && CHIPS[w.chip]}</strong><span>{w.points}</span>{name(w.captain)}</li>)}
        </ol>
        <table>
          <thead className="unseen"><tr><th>Gameweek</th><th>Plan</th><th>Points</th></tr></thead>
          <tbody>
            {plan.weeks.map((w) => (
              <tr key={w.gameweek}><th scope="row">GW{w.gameweek}</th><td>{w.chip && <strong>{CHIPS[w.chip]}. </strong>}{moves(w)}. {name(w.captain)} captain.</td><td>{w.points}</td></tr>
            ))}
          </tbody>
        </table>
        {plan.chips.filter((c) => c.action === "drop").map((c) => <p key={c.chip + c.until}>{dropped(c)}</p>)}
        {answer.plans.length > 1 && (
          <details>
            <summary>Other plans</summary>
            <ul>{answer.plans.filter((p) => p !== plan).map((p) => <li key={p.id}>{p.label}. {level(p.behind - plan.behind)}</li>)}</ul>
          </details>
        )}
      </section>
    </>
  );
}

const News = ({ player, minutes, before, why, reports, said }: Change) => {
  const weeks = Map.groupBy(Object.keys(minutes), (gw) => `${before ? `${before[gw]} to ` : ""}${minutes[gw]}`);
  const changes = [...weeks].map(([change, gws]) => `${change} ${gws[0] === "every week" ? gws[0] : `in gameweek${gws.length > 1 ? "s" : ""} ${list(gws)}`}`);
  return (
    <li>
      <strong>{player}</strong>, expected minutes {list(changes)}. {said ? <>You said “{said}”.</> : why}
      {reports?.map((r, n) => (
        <blockquote key={n}>“{r.quote}” <cite>{r.said_by !== r.source && `${r.said_by}, `}<a href={r.url} target="_blank" rel="noreferrer">{r.source}</a>, {new Date(r.date).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}</cite></blockquote>
      ))}
    </li>
  );
};

const level = (behind: number) => (Math.abs(behind) <= 2 ? "About level." : `${Math.abs(behind).toFixed(1)} points ${behind > 0 ? "worse" : "better"}.`);
const dropped = ({ chip, until }: ChipPlan) => `Your ${CHIPS[chip]} goes unused. It expires after gameweek ${until}, and nothing it could do is worth another chip's week.`;
