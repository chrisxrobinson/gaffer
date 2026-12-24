import type { ReactNode } from "react";
import type { Player } from "../../server/types.ts";

type Kit = { body: string; sleeves?: string; stripes?: string; collar?: string };
const RED = "#d3202c", WHITE = "#fff", BLACK = "#1a1a1a", SKY = "#8cc4ec";
/** Shirts in plain colours. A club that isn't here gets a grey one. */
const KITS: Record<string, Kit> = {
  ARS: { body: RED, sleeves: WHITE }, AVL: { body: "#6f1237", sleeves: SKY }, BOU: { body: RED, stripes: BLACK }, BRE: { body: WHITE, stripes: RED, sleeves: RED },
  BHA: { body: "#1459b8", stripes: WHITE }, CHE: { body: "#1e3fae", collar: WHITE }, COV: { body: SKY, collar: "#14305e" }, CRY: { body: "#1b458f", stripes: "#c4122e" },
  EVE: { body: "#1b3f94" }, FUL: { body: WHITE, collar: BLACK }, HUL: { body: "#f08a1d", stripes: BLACK }, IPS: { body: "#2b4fa8", sleeves: WHITE },
  LEE: { body: WHITE, collar: "#f2c400" }, LIV: { body: "#b8122a" }, MCI: { body: SKY }, MUN: { body: "#c4161c", collar: BLACK },
  NEW: { body: WHITE, stripes: BLACK, sleeves: BLACK }, NFO: { body: RED, collar: WHITE }, TOT: { body: WHITE, collar: "#14224d" }, SUN: { body: RED, stripes: WHITE },
};

function Shirt({ club }: { club: string }) {
  const { body, sleeves = body, stripes, collar } = KITS[club] ?? { body: "#9a9a9a" };
  return (
    <svg viewBox="0 0 48 46" aria-hidden="true">
      <path fill={sleeves} d="M13 5 2 15l6 8 5-4zM35 5l11 10-6 8-5-4z" />
      <path fill={body} d="M13 5l5-2q6 5 12 0l5 2v38H13z" />
      {stripes && <path fill={stripes} d="M17 5h4v38h-4zM27 5h4v38h-4z" />}
      {collar && <path fill={collar} d="M18 3q6 5 12 0l1.5.6q-7.5 7.4-15 0z" />}
      <path className="outline" d="M13 5l5-2q6 5 12 0l5 2 11 10-6 8-5-4v24H13V19l-5 4-6-8z" />
    </svg>
  );
}

/** A shirt, a name and one number. `mark` is C or V. */
export const PlayerShirt = ({ player, children, mark }: { player: Player; children?: ReactNode; mark?: "C" | "V" }) => (
  <li className="player">
    <Shirt club={player.club} />
    {mark && <><b aria-hidden="true">{mark}</b><i className="unseen">{mark === "C" ? "Captain" : "Vice-captain"} </i></>}
    {player.name}
    {children !== undefined && <span>{children}</span>}
  </li>
);

const ROWS = [["GKP", "Goal"], ["DEF", "Defence"], ["MID", "Midfield"], ["FWD", "Attack"]] as const;

/** Players in rows by position, as on a team sheet. */
export const TeamSheet = ({ ids, players, bench, draw }: { ids: number[]; players: Record<string, Player>; bench?: number[]; draw: (id: number) => ReactNode }) => (
  <div className="sheet">
    {ROWS.map(([position, title]) => <Row key={position} title={title} ids={ids.filter((id) => players[id]!.position === position)} draw={draw} />)}
    {bench && <Row title="Bench, in order" ids={bench} draw={draw} />}
  </div>
);
const Row = ({ title, ids, draw }: { title: string; ids: number[]; draw: (id: number) => ReactNode }) => (
  <><h4>{title}</h4><ul className="players">{ids.map(draw)}</ul></>
);
