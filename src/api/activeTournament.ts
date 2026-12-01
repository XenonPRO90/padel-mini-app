import { useQuery } from '@tanstack/react-query';
import { api } from './client';
import type { ActiveTournamentResponse } from '../lib/types';

export interface ActiveTournamentRow {
  id: number;
  name: string;
  status: string;
  mode: string;
  current_round: number;
  players: number;
}

/**
 * The tournament this screen should show.
 *
 * Passing an id pins it; passing nothing lets the server choose — which for a
 * player taking part in exactly one of the evening's tournaments means theirs,
 * so nobody has to pick the right one out of a list (Roman, 2026-12-01).
 */
export function useActiveTournament(tid?: number | null) {
  return useQuery<ActiveTournamentResponse>({
    queryKey: ['active-tournament', tid ?? 'auto'],
    queryFn: () => api(`/api/tournaments/active${tid ? `?tid=${tid}` : ''}`),
    refetchOnWindowFocus: true,
  });
}

/** Everything running right now — one row on an ordinary evening, two when the
 *  club splits the courts. Drives the switcher. */
export function useActiveTournaments() {
  return useQuery<{ items: ActiveTournamentRow[] }>({
    queryKey: ['active-tournaments'],
    queryFn: () => api('/api/tournaments/active/list'),
    refetchOnWindowFocus: true,
  });
}
