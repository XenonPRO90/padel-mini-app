// Shared types — mirror what the API returns.

export type Side = 'right' | 'left' | 'both' | 'R' | 'L' | 'U';

export interface Player {
  id: number;
  player_id?: number;       // alias used in some endpoints
  name: string;
  level: string;
  side: Side;
  telegram_id?: number | null;  // set once linked to a Telegram account
  username?: string | null;
  photo_url?: string | null;
  racket?: string | null;
  elo?: number | null;
  verified?: number | boolean | null;
  linkedin?: string | null;
  company?: string | null;
  position?: string | null;
  about?: string | null;
  instagram?: string | null;
  // Opt-in: the Telegram handle is published only when its owner ticks it.
  show_username?: number | boolean | null;
  // FCE Activity: the address the player says they registered with on
  // fce.global, and whether the sponsor's export has confirmed their KYC.
  // The address is served to its owner and to full admins only.
  fce_email?: string | null;
  fce_verified?: number | boolean | null;
  // Set when the server handed over a handle its owner has NOT published,
  // because the viewer is a full admin. Mark it in the UI, never treat it as
  // public.
  username_private?: boolean | null;
}

export interface EloPoint {
  tid: number;
  name: string;
  date: string;          // YYYY-MM-DD
  elo_before: number;
  elo_after: number;
}

export interface EloBand { level: string; elo: number }

export interface EloHistory {
  points: EloPoint[];
  start: number | null;  // rating the history begins from (the seed)
  elo: number | null;
  level?: string;
  next: EloBand | null;  // next level up, null at the top
  bands: EloBand[];
}

export interface ScoredPlayer extends Player {
  player_id: number;
  points: number;
  wins: number;
  losses: number;
}

export interface MatchPlayer {
  player_id: number;
  name: string;
  level: string;
  side: Side;
}

export interface Match {
  match_id: number;
  court_num: number;
  court_label?: string | null;  // display label; falls back to court_num
  winner: 0 | 1 | 2 | null;  // 0 = draw (Mexicano only)
  score1?: number | null;  // games won by team 1 (score-based modes)
  score2?: number | null;
  team1: MatchPlayer[];
  team2: MatchPlayer[];
  points: number;
}

// Per-court tag for the 8-team groups+playoff bracket (round 1-5, court 1-4).
export function groups8CourtTag(roundNum: number, court: number): string | undefined {
  if (roundNum <= 3) return court <= 2 ? 'Группа A' : 'Группа B';
  if (roundNum === 4) return court <= 2 ? '½ финала' : 'Плей-офф 5–8';
  if (roundNum === 5) return ['Финал', 'За 3-е', 'За 5-е', 'За 7-е'][court - 1];
  return undefined;
}

// Court display: custom label if set, otherwise the internal number.
export function courtDisplay(m: { court_label?: string | null; court_num: number }): string {
  return (m.court_label ?? '').toString().trim() || String(m.court_num);
}

export interface Round {
  id: number;
  tournament_id: number;
  round_num: number;
  status: 'active' | 'done';
  matches?: Match[];
  matches_total?: number;
  matches_recorded?: number;
}

export type TournamentMode =
  'fixed' | 'rotating' | 'americano' | 'groups8' | 'mexicano' | 'mexicano_fixed';

export function modeLabel(mode: string): string {
  return mode === 'mexicano_fixed' ? 'mexicano fix' : mode;
}

export interface Tournament {
  id: number;
  name: string;
  num_courts: number;
  mode: TournamentMode;
  match_points?: number;  // Mexicano: rallies in every match (both sides add up to it)
  initial_order: 'keep' | 'random' | 'smart';
  initial_points: number;
  start_round: number;
  status: 'setup' | 'active' | 'finished';
  current_round: number;
  created_at: string;
  total_rounds?: number | null;  // known up-front for americano (round-robin)
}

export interface ScoredPair {
  name_a: string;
  name_b: string;
  points: number;
  wins: number;
  losses: number;
}

export interface ActiveTournamentResponse {
  tournament: Tournament | null;
  round?: Round & { matches: Match[]; matches_total: number; matches_recorded: number };
  leaderboard?: ScoredPlayer[];
  pair_leaderboard?: ScoredPair[];
}

export interface HistoryItem extends Tournament {
  players_count: number;
  winner: string | null;
}

export interface PlayerStats {
  tournaments: number;
  total_wins: number;
  total_points: number;
  total_losses: number;
}

export interface ProfilePlacement {
  tid: number;
  name: string;
  created_at: string;
  mode: string;
  place: number;
  points: number;
  wins: number;
  losses: number;
}

export interface ProfilePartner {
  player_id: number;
  name: string;
  games: number;
  wins: number;
}

export interface ProfileAchievement {
  id: string;
  label: string;
  value: number;
  unit: string;
  sub?: string;
}

export interface ProfileOpponent {
  player_id: number;
  name: string;
  meetings: number;
  wins: number;
  losses: number;
}

export interface ProfileCourt {
  court: number;
  games: number;
  pct: number;
}

export interface PlayerProfile {
  player: Player;
  elo_level?: string | null;
  // Level not yet trusted: fewer than ELO_VALID_TOURNAMENTS rated tournaments.
  validating?: boolean;
  // No tournament for three months: off the club table until the next one.
  inactive?: boolean;
  stats: {
    tournaments: number;
    games: number;
    total_wins: number;
    total_losses: number;
    total_points: number;
    win_rate: number;
    champion: number;
    podium: number;
    best_place: number | null;
    streak_best: number;
    streak_cur: number;
    podium_rate: number;
    avg_finish: number | null;
    giant_kills: number;
    giant_matches: number;
    club_rank: number | null;
    club_total: number | null;
    recent_win_rate: number | null;
    recent_games: number;
    form: string[];
  };
  recent: ProfilePlacement[];
  partners: ProfilePartner[];
  best_partner: ProfilePartner | null;
  worst_partner: ProfilePartner | null;
  nemesis: ProfileOpponent | null;
  favorite_opponent: ProfileOpponent | null;
  court_distribution: ProfileCourt[];
  achievements: ProfileAchievement[];
}

export interface MonthlyLeaderboardRow extends Player {
  player_id: number;
  points: number;
  wins: number;
  losses: number;
  tournaments: number;
}

export interface MonthlyLeaderboardResponse {
  year: number;
  month: number;
  tournaments_count: number;
  items: MonthlyLeaderboardRow[];
}
