import { useActiveTournament, useActiveTournaments } from '../api/activeTournament';
import { T } from '../lib/tokens';

/**
 * Shown only when the club is running more than one tournament at once, which
 * is why it renders nothing on an ordinary evening — the switcher should not
 * cost a line of screen to people who will never need it.
 *
 * The highlight follows the tournament the server actually resolved rather
 * than the id we asked for: with nothing pinned the server picks, and for a
 * player that is the one they are playing in, not simply the newest.
 */
export function TournamentSwitcher({ tid, onPick }: {
  tid: number | null;
  onPick: (tid: number) => void;
}) {
  const { data } = useActiveTournaments();
  const { data: current } = useActiveTournament(tid);
  const items = data?.items ?? [];
  if (items.length < 2) return null;
  const activeId = current?.tournament?.id ?? tid ?? items[0].id;

  return (
    <div style={{
      display: 'flex', gap: 6, padding: '8px 16px 0', overflowX: 'auto',
    }}>
      {items.map((t) => {
        const on = t.id === activeId;
        return (
          <button
            key={t.id}
            onClick={() => onPick(t.id)}
            style={{
              flex: '1 1 0', minWidth: 0, padding: '7px 10px', borderRadius: 999,
              border: `1px solid ${on ? T.emerald : T.paperEdge}`,
              background: on ? T.emerald : 'transparent',
              color: on ? T.cream : T.muted, cursor: 'pointer',
              fontFamily: T.fontDisplay, fontSize: 12.5, fontWeight: on ? 700 : 500,
              whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
            }}
          >
            {shortName(t.name)}
            <span style={{ opacity: 0.7, fontWeight: 400 }}> · {t.players}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Two tournaments on one evening are usually named alike ("PADEL MASTERS ·
 *  04.12"), so the shared prefix is dropped and what differs is kept. */
function shortName(name: string): string {
  const tail = name.split('·').pop()?.trim();
  return tail && tail.length > 1 ? tail : name;
}
