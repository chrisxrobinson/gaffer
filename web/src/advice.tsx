import { CHIPS, type Change, type ChipPlan, type Plan, type Plans, type Recommendation } from "../../server/types.ts";

const million = (tenths: number) => `£${(tenths / 10).toFixed(1)}m`;

/** The recommendation. Every name and figure comes from the plan, and only the headline, reasons and warnings are Claude's. */
export function Advice({ words, answer, plan }: { words: Recommendation; answer: Plans; plan: Plan }) {
  const [now] = plan.weeks;
  const player = (id: number) => answer.players[id]!;
  const name = (id: number) => player(id).name;
  const row = (id: number, role = "") => {
    const p = player(id);
    return (
      <tr key={id}>
        <td>{p.name}{role && <strong> {role}</strong>}{p.news && <small> {p.news}</small>}</td><td>{p.position}</td><td>{p.club}</td><td>{p.fixtures[now!.gameweek]!.join(", ") || "No match"}</td>
        <td>{p.points[now!.gameweek]}</td>
      </tr>
    );
  };
  const changes = (w: Plan["weeks"][number]) => w.transfers.map((t) => `${name(t.out)} to ${name(t.in)}`).join(", ");
  return (
    <section className="advice">
      <h2>{words.headline}</h2>
      {now!.chip && <p><strong>Play your {CHIPS[now!.chip]}.</strong></p>}
      {now!.transfers.length ? (
        <ul>{now!.transfers.map((t) => <li key={t.out}>Out: {name(t.out)}. In: <strong>{name(t.in)}</strong> ({player(t.in).club}, {million(player(t.in).price)})</li>)}</ul>
      ) : <p>No transfers.</p>}
      <p>{now!.hits > 0 && `${now!.hits} hit${now!.hits > 1 ? "s" : ""}. `}{million(now!.bank)} left in the bank. {now!.points} projected points this week, {plan.total} over {plan.weeks.length} weeks.</p>
      {!plan.solved && <p className="ended">The solver ran out of time, so this only picks a line-up from the current squad.</p>}

      <h3>Why</h3>
      <dl>{words.reasons.map((r, n) => <div key={n}><dt>{r.about}</dt><dd>{r.why}</dd></div>)}</dl>
      {!!words.watch.length && <><h3>Before the deadline, watch</h3><ul>{words.watch.map((w) => <li key={w}>{w}</li>)}</ul></>}

      {!!answer.changes?.length && <><h3>News behind this</h3><ul>{answer.changes.map((c, n) => <li key={n}><News {...c} /></li>)}</ul></>}

      <h3>Line-up</h3>
      <div className="wide">
        <table>
          <thead><tr><th>Player</th><th>Position</th><th>Club</th><th>Match</th><th>Points</th></tr></thead>
          <tbody>{now!.xi.map((id) => row(id, id === now!.captain ? "captain" : id === now!.vice ? "vice-captain" : ""))}</tbody>
          <tbody><tr><th colSpan={5}>Bench, in order</th></tr>{now!.bench.map((id) => row(id))}</tbody>
        </table>
      </div>

      {!!plan.chips.length && <><h3>Chips</h3><ul>{plan.chips.map((c) => <li key={c.chip + c.until}>{chipLine(c)}</li>)}</ul></>}

      <h3>The weeks ahead</h3>
      <div className="wide">
        <table>
          <thead><tr><th>Gameweek</th><th>Transfers</th><th>Captain</th><th>Points</th></tr></thead>
          <tbody>
            {plan.weeks.map((w) => (
              <tr key={w.gameweek}><td>{w.gameweek}</td><td>{w.chip && <strong>{CHIPS[w.chip]}{w.transfers.length ? ": " : ""}</strong>}{changes(w) || (w.chip ? "" : "None")}</td><td>{name(w.captain)}</td><td>{w.points}</td></tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>The other plans</h3>
      <ul>
        {answer.plans.filter((p) => p !== plan).map((p) => {
          const [first] = p.weeks;
          return <li key={p.id}>{p.label}: {first!.chip && `${CHIPS[first!.chip]}, `}{changes(first!) || "no transfers"}. {level(p.behind - plan.behind)}</li>;
        })}
      </ul>
      {!!answer.notes.length && <><h3>Notes</h3><ul>{answer.notes.map((n) => <li key={n}>{n}</li>)}</ul></>}
    </section>
  );
}

const News = ({ player, minutes, before, why, reports, said }: Change) => (
  <>
    <strong>{player}</strong>: expected minutes {Object.entries(minutes).map(([gw, m]) => `${gw === "every week" ? gw : `GW${gw}`} ${before ? `${before[gw]} → ` : ""}${m}`).join(", ")}. {said ? <>You said: “{said}”</> : why}
    {!!reports?.length && <ul>{reports.map((r, n) => (
      <li key={n}>{r.said_by}: “{r.quote}” <a href={r.url} target="_blank" rel="noreferrer">{r.source}, {new Date(r.date).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}</a></li>
    ))}</ul>}
  </>
);

const level = (behind: number) => (Math.abs(behind) <= 2 ? "About level." : `${Math.abs(behind).toFixed(1)} points ${behind > 0 ? "worse" : "better"}.`);

function chipLine({ chip, from, until, action, gameweek, gain }: ChipPlan) {
  if (action === "play") return `${CHIPS[chip]}: play in gameweek ${gameweek}, worth about ${gain} points.`;
  if (action === "drop") return `${CHIPS[chip]}: let it go. It expires after gameweek ${until}, and nothing it could do is worth another chip's week.`;
  return `${CHIPS[chip]}: keep it. It can be played ${from > 19 ? `from gameweek ${from} ` : ""}until gameweek ${until}, and should be worth about ${gain} points.`;
}
