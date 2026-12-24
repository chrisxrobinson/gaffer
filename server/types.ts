// What the engine returns, what a session holds and what the page draws.

export type Chip = "wildcard" | "freehit" | "bboost" | "3xc";
export const CHIPS: Record<Chip, string> = { wildcard: "Wildcard", freehit: "Free Hit", bboost: "Bench Boost", "3xc": "Triple Captain" };

export type Week = {
  gameweek: number; chip: Chip | null; transfers: { out: number; in: number }[]; xi: number[]; bench: number[]; captain: number; vice: number;
  free_transfers: number; hits: number; bank: number; points: number;
};
export type ChipPlan = { chip: Chip; from: number; until: number; action: "play" | "hold" | "drop"; gameweek?: number; gain?: number };
export type Plan = { id: string; label: string; solved: boolean; total: number; behind: number; chips: ChipPlan[]; weeks: Week[] };
export type Player = {
  name: string; club: string; position: string; price: number; owned_by: number; news: string; minutes: number;
  points: Record<string, number>; fixtures: Record<string, string[]>; parts?: Record<string, number>;
};
export type Lineup = Pick<Week, "xi" | "bench" | "captain" | "vice">;

/** Something said about whether a player will play. The words are copied from the page. */
export type Report = { said_by: string; quote: string; source: string; url: string; date: string };
/** One of a club's regulars, with what FPL says about him and what the news does. Minutes are for one match, by gameweek. */
export type Regular = {
  id: number; name: string; full_name: string; position: string; status: string; chance: number | null; flag: string; owned_by: number;
  /** What his record suggests when nothing is wrong, and that after FPL's flag. */
  fit: number; minutes: Record<string, number>;
  reports?: Report[];
  /** What the reports change, if anything: minutes in place of those above. */
  reading?: { minutes: Record<string, number>; why: string };
};
export type Match = { gameweek: number; kickoff: string | null; against: string; home: boolean };
export type Club = { club: string; name: string; matches: Match[]; players: Regular[] };
/** One sweep of one club's news, kept beside FPL's flags at the time. */
export type ClubNews = Club & { at: string; gameweek: number; deadline: string; models: string[]; usd: number };
/** A change of minutes behind a set of plans: from reports, or in the manager's own words. */
export type Change = { player: string; minutes: Record<string, number>; before?: Record<string, number>; why?: string; reports?: Report[]; said?: string };

/** One answer from the engine's `plan` command. Prices and money are in tenths of a million. */
export type Plans = {
  gameweek: number; deadline: string; free_transfers: number; bank: number; squad: number[]; unchanged: Lineup; notes: string[]; plans: Plan[]; players: Record<string, Player>;
  changes?: Change[];
};

/** What a manager has told Gaffer about their team. The last two are only true until that gameweek's deadline. */
export type Team = {
  name?: string; snapshot?: string; keep: string[]; avoid: string[]; save: Chip[]; max_hits?: number;
  correction?: { gameweek: number; free_transfers?: number; made: { out: string; in: string }[] };
};

export type Recommendation = { plan: string; headline: string; reasons: { about: string; why: string }[]; watch: string[] };
export type Turn = {
  ask: string; at: string; seconds?: number; usd: number;
  /** "interrupted" is never saved: it is a turn saved as "running" that isn't. */
  state: "running" | "done" | "stopped" | "failed" | "interrupted";
  steps: string[]; plans: Plans[]; text: string; recommendation?: Recommendation; error?: string;
};
export type Session = { id: string; team: number; name: string; gameweek?: number; deadline?: string; fetched_at?: string; news?: ClubNews[]; turns: Turn[] };
export type Summary = Pick<Session, "id" | "team" | "name" | "gameweek" | "deadline"> & { title: string; state: Turn["state"]; advised: boolean };
export type Result = { team: number; gameweek: number; headline: string; session?: string; points: { recommended: number; actual: number; unchanged: number } };
export type Home = { sessions: Summary[]; results: Result[]; spent: number; month: number; limit: number };
/** What is known about the coming gameweek before asking anything, from the last time this team was looked at. */
export type Coming = Pick<Plans, "gameweek" | "deadline" | "free_transfers" | "bank" | "squad" | "players"> & { chips: { chip: Chip; until: number }[] };

/** Plans are known as 1A, 1B, 2A and so on: which answer, then which plan in it. */
export function findPlan(turns: Turn[], id: string) {
  const answer = turns.flatMap((t) => t.plans)[parseInt(id, 10) - 1];
  const plan = answer?.plans.find((p) => p.id === id.replace(/^\d+/, ""));
  return answer && plan && { answer, plan };
}
