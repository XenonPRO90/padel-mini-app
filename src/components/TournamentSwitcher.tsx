import { useEffect } from 'react';
import { useActiveTournament, useActiveTournaments } from '../api/activeTournament';
import { useMe } from '../api/me';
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
export function TournamentSwitcher({ tid, onPick, onCreate }: {
  tid: number | null;
  onPick: (tid: number | null) => void;
  onCreate?: () => void;
}) {
  const { data } = useActiveTournaments();
  const { data: current } = useActiveTournament(tid);
  const { data: me } = useMe();
  const items = data?.items ?? [];
  const isAdmin = !!me?.is_admin;

  // A pinned tournament that has since finished must let go. Otherwise the
  // home screen asks for a tournament that is no longer active, gets nothing
  // back, and announces there is no tournament — while the other one is still
  // being played on the next courts.
  useEffect(() => {
    if (tid != null && data && !items.some((t) => t.id === tid)) onPick(null);
  }, [tid, data, items, onPick]);

  // "Let the server choose" may only ever be a first move, never a standing
  // state. Left unpinned, the screen re-asks for the newest tournament on every
  // refetch — and every recorded score triggers one. Liza would enter a score
  // in tournament 1 and be dropped into tournament 2. So the first resolved
  // answer is pinned and held. Only an id the list actually contains is
  // pinned: a cached answer naming a tournament that has since finished would
  // otherwise fight the release above.
  const resolved = current?.tournament?.id;
  useEffect(() => {
    if (tid == null && resolved != null && items.some((t) => t.id === resolved)) onPick(resolved);
  }, [tid, resolved, items, onPick]);

  // With nothing running, the empty home screen already offers the big call to
  // action — this row would only repeat it.
  if (items.length === 0) return null;
  // One tournament and an admin: no switching to do, but the way to start the
  // second one has to exist somewhere. The home screen hides its "start a
  // tournament" button the moment one is running, which left the club able to
  // switch between two tournaments it had no way to create (Liza, 2026-12-02).
  if (items.length === 1) {
    if (!isAdmin || !onCreate) return null;
    return (
      <div style={{ padding: '8px 16px 0', flexShrink: 0 }}>
        <button onClick={onCreate} style={{
          width: '100%', padding: '7px 10px', borderRadius: 999, cursor: 'pointer',
          border: `1px dashed ${T.paperEdge}`, background: 'transparent', color: T.muted,
          fontFamily: T.fontDisplay, fontSize: 12.5,
        }}>+ ещё один турнир параллельно</button>
      </div>
    );
  }
  // Players are handed the tournament they are playing in and never choose —
  // a second pill would only let them open one they are not part of.
  if (!isAdmin) return null;
  const activeId = current?.tournament?.id ?? tid ?? items[0].id;

  return (
    <div style={{
      display: 'flex', gap: 6, padding: '8px 16px 0', overflowX: 'auto',
      // The same flexbox trap that squashed the court cards in November. The
      // home screen below claims height: 100% of the pane, and overflow-x on
      // this row resets its automatic minimum height to zero — so the browser
      // shrank the switcher to a sliver and painted the home screen over it.
      // Liza saw two tournaments switch, then lose the way back (2026-12-02).
      flexShrink: 0,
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
      {isAdmin && onCreate && (
        <button onClick={onCreate} title="Ещё один турнир" style={{
          flex: '0 0 auto', padding: '7px 12px', borderRadius: 999, cursor: 'pointer',
          border: `1px dashed ${T.paperEdge}`, background: 'transparent', color: T.muted,
          fontFamily: T.fontDisplay, fontSize: 14, lineHeight: 1,
        }}>+</button>
      )}
    </div>
  );
}

/** Two tournaments on one evening are usually named alike ("PADEL MASTERS ·
 *  04.12"), so the shared prefix is dropped and what differs is kept. */
function shortName(name: string): string {
  const tail = name.split('·').pop()?.trim();
  return tail && tail.length > 1 ? tail : name;
}
