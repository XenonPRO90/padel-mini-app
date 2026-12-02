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
    // Deliberately under the 'active-tournament' prefix. Every mutation in the
    // app already invalidates ['active-tournament'], and TanStack matches keys
    // element by element — so the list used to live at 'active-tournaments',
    // one letter off, and was never refreshed by anything. Created a second
    // tournament, and the switcher went on believing there was one (Liza,
    // 2026-12-02).
    queryKey: ['active-tournament', 'list'],
    queryFn: () => api('/api/tournaments/active/list'),
    refetchOnWindowFocus: true,
    // Two organisers on two phones: a tournament Katerina starts has to reach
    // Liza's switcher without either of them doing anything.
    refetchInterval: 20_000,
  });
}
