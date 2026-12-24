"""Read queries used by the API.

We don't import from /home/ubuntu/padel-bot/db/queries.py directly because the
bot module loads BOT_TOKEN at import time, which would fail here. Instead we
mirror the queries we need."""
import re

from .db import conn, rows_to_list, row_to_dict


# ─── Tournaments ───────────────────────────────────────────

async def get_active_tournaments() -> list[dict]:
    """Every tournament that has not finished, newest first.

    The club started running two of them on the same evening, so "the active
    tournament" stopped being a single thing (Roman, 2026-12-01). Nothing in
    the data model ever forbade it — only this lookup, which took the newest
    and ignored the rest.
    """
    async with conn() as db:
        cur = await db.execute(
            """SELECT t.*,
                      (SELECT COUNT(*) FROM tournament_players tp
                        WHERE tp.tournament_id = t.id) AS players
                 FROM tournaments t
                WHERE t.status IN ('setup','active')
                ORDER BY t.id DESC""")
        return [row_to_dict(r) for r in await cur.fetchall()]


async def get_active_tournament(tid: int | None = None, for_tg: int | None = None):
    """The tournament a particular caller should be looking at.

    An explicit id wins. Otherwise, when a player is taking part in exactly one
    of the evening's tournaments, that is theirs — with two running at once, a
    player should not have to pick the right one out of a list. Everyone else
    gets the newest, which is what the app did when there was only ever one.
    """
    async with conn() as db:
        if tid is not None:
            cur = await db.execute(
                "SELECT * FROM tournaments WHERE id=? AND status IN ('setup','active')",
                (tid,))
            return row_to_dict(await cur.fetchone())
        if for_tg is not None:
            cur = await db.execute(
                """SELECT t.* FROM tournaments t
                     JOIN tournament_players tp ON tp.tournament_id = t.id
                     JOIN players p ON p.id = tp.player_id
                    WHERE p.telegram_id = ? AND t.status IN ('setup','active')
                    ORDER BY t.id DESC""", (for_tg,))
            mine = [row_to_dict(r) for r in await cur.fetchall()]
            if len(mine) == 1:
                return mine[0]
        cur = await db.execute(
            "SELECT * FROM tournaments WHERE status IN ('setup','active') ORDER BY id DESC LIMIT 1")
        return row_to_dict(await cur.fetchone())


async def get_tournament(tid: int):
    async with conn() as db:
        cur = await db.execute("SELECT * FROM tournaments WHERE id=?", (tid,))
        return row_to_dict(await cur.fetchone())


async def get_finished_tournaments():
    async with conn() as db:
        cur = await db.execute(
            """SELECT t.*,
                      (SELECT COUNT(*) FROM tournament_players WHERE tournament_id=t.id) AS players_count
               FROM tournaments t
               WHERE t.status='finished'
               ORDER BY t.created_at DESC"""
        )
        return rows_to_list(await cur.fetchall())


# Fixed-pair modes score one row per PAIR, so a place belongs to two people
# and their names are joined. Rotating scores individuals, so a shared place
# is simply two rows carrying the same number (Roman, 2026-09-06).
_PAIR_MODES = ("fixed", "americano", "groups8", "mexicano_fixed")

# Mexicano (Liza, 2026-12-24): a match is exactly 24 rallies, six serves each,
# so every court plays the same number and the points are comparable. A pair's
# points are the rallies it won; after each round the table re-seeds the courts.
# The organiser ends the tournament when they like. 12:12 is a legal result —
# a draw is stored as winner = 0, which is "played, nobody won".
_MEXICANO_MODES = ("mexicano", "mexicano_fixed")
MEXICANO_POINTS = 24

# Points for boards that add tournaments together. A Mexicano evening is worth
# about a hundred points where the other formats give ten or fifteen, so there
# it counts one point per win, the way Americano does.
_BOARD_POINTS = ("CASE WHEN t.mode IN ('mexicano','mexicano_fixed') "
                 "THEN s.wins ELSE s.points END")


async def get_tournament_winner_pair(tid: int):
    """Top-1 pair (fixed-mode) or top-1 player (rotating-mode)."""
    t = await get_tournament(tid)
    if not t:
        return None
    if t["mode"] in ("fixed", "mexicano_fixed"):
        async with conn() as db:
            cur = await db.execute(
                """SELECT p1.name AS name_a, p2.name AS name_b
                   FROM tournament_players tp1
                   JOIN tournament_players tp2 ON tp2.tournament_id=tp1.tournament_id AND tp2.position=tp1.position+1
                   JOIN players p1 ON p1.id=tp1.player_id
                   JOIN players p2 ON p2.id=tp2.player_id
                   LEFT JOIN scores s ON s.tournament_id=tp1.tournament_id AND s.player_id=tp1.player_id
                   WHERE tp1.tournament_id=? AND tp1.position % 2 = 1
                   ORDER BY COALESCE(s.points,0) DESC, COALESCE(s.wins,0) DESC
                   LIMIT 1""",
                (tid,),
            )
            r = await cur.fetchone()
            return f"{r['name_a']} & {r['name_b']}" if r else None
    else:
        async with conn() as db:
            cur = await db.execute(
                """SELECT p.name FROM scores s
                   JOIN players p ON p.id=s.player_id
                   WHERE s.tournament_id=?
                   ORDER BY s.points DESC, s.wins DESC
                   LIMIT 1""",
                (tid,),
            )
            r = await cur.fetchone()
            return r["name"] if r else None


# ─── Rounds & matches ─────────────────────────────────────

async def get_current_round(tid: int):
    async with conn() as db:
        cur = await db.execute(
            "SELECT * FROM rounds WHERE tournament_id=? AND status='active' ORDER BY round_num DESC LIMIT 1",
            (tid,),
        )
        return row_to_dict(await cur.fetchone())


async def get_round_matches(round_id: int):
    """Returns matches with player names and levels resolved, structured for UI."""
    async with conn() as db:
        cur = await db.execute(
            """SELECT m.id, m.court_num, m.winner, m.score1, m.score2, cp.label AS court_label,
                      m.p1, p1.name AS p1_name, p1.level AS p1_level, p1.side AS p1_side,
                      m.p2, p2.name AS p2_name, p2.level AS p2_level, p2.side AS p2_side,
                      m.p3, p3.name AS p3_name, p3.level AS p3_level, p3.side AS p3_side,
                      m.p4, p4.name AS p4_name, p4.level AS p4_level, p4.side AS p4_side
               FROM matches m
               JOIN rounds r ON r.id=m.round_id
               LEFT JOIN court_points cp ON cp.tournament_id=r.tournament_id AND cp.court_num=m.court_num
               JOIN players p1 ON p1.id=m.p1
               JOIN players p2 ON p2.id=m.p2
               JOIN players p3 ON p3.id=m.p3
               JOIN players p4 ON p4.id=m.p4
               WHERE m.round_id=?
               ORDER BY m.court_num""",
            (round_id,),
        )
        rows = await cur.fetchall()
    out = []
    for r in rows:
        out.append({
            "match_id": r["id"],
            "court_num": r["court_num"],
            "court_label": r["court_label"],
            "winner": r["winner"],
            "score1": r["score1"],
            "score2": r["score2"],
            "team1": [
                {"player_id": r["p1"], "name": r["p1_name"], "level": r["p1_level"], "side": r["p1_side"]},
                {"player_id": r["p2"], "name": r["p2_name"], "level": r["p2_level"], "side": r["p2_side"]},
            ],
            "team2": [
                {"player_id": r["p3"], "name": r["p3_name"], "level": r["p3_level"], "side": r["p3_side"]},
                {"player_id": r["p4"], "name": r["p4_name"], "level": r["p4_level"], "side": r["p4_side"]},
            ],
        })
    return out


async def get_court_points_map(tid: int) -> dict:
    async with conn() as db:
        cur = await db.execute(
            "SELECT court_num, points FROM court_points WHERE tournament_id=?",
            (tid,),
        )
        rows = await cur.fetchall()
        return {r["court_num"]: r["points"] for r in rows}


async def get_tournament_rounds(tid: int):
    async with conn() as db:
        cur = await db.execute(
            "SELECT * FROM rounds WHERE tournament_id=? ORDER BY round_num",
            (tid,),
        )
        return rows_to_list(await cur.fetchall())


# ─── Leaderboard ──────────────────────────────────────────

async def get_pair_leaderboard(tid: int):
    """Pair leaderboard for fixed-mode tournaments.
    Pairs are formed by adjacent positions (1+2, 3+4, ...). Since partners
    always play together in fixed mode, points/wins/losses are identical
    for both — we take them from the first player of each pair.
    Sorted by points DESC, wins DESC."""
    async with conn() as db:
        cur = await db.execute("SELECT status FROM tournaments WHERE id=?", (tid,))
        trow = await cur.fetchone()
        finished = bool(trow) and trow["status"] == "finished"
        # In a finished tournament every ranked pair has a scores row; teams left
        # unranked (e.g. skipped 7–8 place) have none → hide them from the board.
        unranked_filter = "AND s.player_id IS NOT NULL" if finished else ""
        cur = await db.execute(
            f"""SELECT
               tp1.player_id AS pid_a,
               tp2.player_id AS pid_b,
               p1.name AS name_a,
               p2.name AS name_b,
               COALESCE(s.points, 0) AS points,
               COALESCE(s.wins, 0)   AS wins,
               COALESCE(s.losses, 0) AS losses
               FROM tournament_players tp1
               JOIN tournament_players tp2
                 ON tp2.tournament_id = tp1.tournament_id
                 AND tp2.position = tp1.position + 1
               JOIN players p1 ON p1.id = tp1.player_id
               JOIN players p2 ON p2.id = tp2.player_id
               LEFT JOIN scores s
                 ON s.tournament_id = tp1.tournament_id
                 AND s.player_id = tp1.player_id
               WHERE tp1.tournament_id = ?
                 AND tp1.position % 2 = 1
                 {unranked_filter}
               ORDER BY points DESC, wins DESC""",
            (tid,),
        )
        return rows_to_list(await cur.fetchall())


async def get_leaderboard(tid: int):
    async with conn() as db:
        cur = await db.execute(
            """SELECT p.id AS player_id, p.name, p.level, p.side,
                      s.points, s.wins, COALESCE(s.losses, 0) AS losses
               FROM scores s
               JOIN players p ON p.id = s.player_id
               WHERE s.tournament_id=?
               ORDER BY s.points DESC, s.wins DESC""",
            (tid,),
        )
        return rows_to_list(await cur.fetchall())


async def get_tournament_player_ids(tid: int) -> list[int]:
    """Players currently sitting in the tournament roster."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT player_id FROM tournament_players WHERE tournament_id=? ORDER BY position",
            (tid,),
        )
        rows = await cur.fetchall()
        return [int(r["player_id"]) for r in rows]


async def replace_tournament_player(
    tid: int, old_player_id: int, new_player_id: int,
) -> None:
    """Swap a player slot. The new player inherits the old player's slot,
    scores, pair-history and match participation for this tournament —
    so the rotation algorithm and statistics stay coherent.

    Raises ValueError on any precondition failure (same id, old not in
    roster, new already in roster, new not in library).
    """
    if old_player_id == new_player_id:
        raise ValueError("Same player_id for old and new")

    async with conn() as db:
        cur = await db.execute(
            "SELECT 1 FROM players WHERE id=?", (new_player_id,)
        )
        if not await cur.fetchone():
            raise ValueError("New player not found in library")

        cur = await db.execute(
            "SELECT 1 FROM tournament_players WHERE tournament_id=? AND player_id=?",
            (tid, old_player_id),
        )
        if not await cur.fetchone():
            raise ValueError("Old player not in this tournament")

        cur = await db.execute(
            "SELECT 1 FROM tournament_players WHERE tournament_id=? AND player_id=?",
            (tid, new_player_id),
        )
        if await cur.fetchone():
            raise ValueError("New player already in this tournament")

        # Single transaction so a partial swap can never leave the roster
        # in an inconsistent state (e.g. tournament_players updated but
        # pair_history still naming the old player).
        await db.execute("BEGIN")
        try:
            # Roster slot
            await db.execute(
                "UPDATE tournament_players SET player_id=? "
                "WHERE tournament_id=? AND player_id=?",
                (new_player_id, tid, old_player_id),
            )
            # Score row (rare: there may be no row yet if no result was
            # recorded — UPDATE just touches 0 rows in that case)
            await db.execute(
                "UPDATE scores SET player_id=? "
                "WHERE tournament_id=? AND player_id=?",
                (new_player_id, tid, old_player_id),
            )
            # Pair history — old player as A or B
            await db.execute(
                "UPDATE pair_history SET player_a=? "
                "WHERE tournament_id=? AND player_a=?",
                (new_player_id, tid, old_player_id),
            )
            await db.execute(
                "UPDATE pair_history SET player_b=? "
                "WHERE tournament_id=? AND player_b=?",
                (new_player_id, tid, old_player_id),
            )
            # Past + current match participation
            for col in ("p1", "p2", "p3", "p4"):
                await db.execute(
                    f"UPDATE matches SET {col}=? "
                    f"WHERE {col}=? AND round_id IN "
                    f"  (SELECT id FROM rounds WHERE tournament_id=?)",
                    (new_player_id, old_player_id, tid),
                )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def get_monthly_leaderboard(year: int, month: int) -> tuple[list, int]:
    """Per-player totals aggregated across all FINISHED tournaments whose
    created_at falls in the given calendar month. Returns (rows, tournaments_count).

    Sorted by points DESC, wins DESC. Same dense-ranking is applied UI-side
    so ties share a place — matches Tournament Detail behaviour.
    """
    period = f"{year:04d}-{month:02d}"
    async with conn() as db:
        # Aggregate scores by player. Each tournament contributes its scores
        # for participants; player meta (name/level/side) taken from players.
        cur = await db.execute(
            f"""SELECT p.id AS player_id,
                      p.name, p.level, p.side,
                      COALESCE(SUM({_BOARD_POINTS}), 0) AS points,
                      COALESCE(SUM(s.wins),   0) AS wins,
                      COALESCE(SUM(s.losses), 0) AS losses,
                      COUNT(DISTINCT t.id)       AS tournaments
               FROM tournaments t
               JOIN scores s   ON s.tournament_id = t.id
               JOIN players p  ON p.id = s.player_id
               WHERE t.status = 'finished'
                 AND strftime('%Y-%m', t.created_at) = ?
                 AND p.rating_excluded = 0
               GROUP BY p.id
               ORDER BY points DESC, wins DESC""",
            (period,),
        )
        rows = rows_to_list(await cur.fetchall())

        # Total finished tournaments in the period (for the header summary)
        cur2 = await db.execute(
            """SELECT COUNT(*) AS c
               FROM tournaments
               WHERE status = 'finished'
                 AND strftime('%Y-%m', created_at) = ?""",
            (period,),
        )
        row = await cur2.fetchone()
        tournaments_count = int(row["c"]) if row else 0

    return rows, tournaments_count


# ─── Players ──────────────────────────────────────────────

async def get_all_players():
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, level, side, photo_url, racket FROM players ORDER BY name"
        )
        return rows_to_list(await cur.fetchall())


async def get_linked_players():
    """Only players linked to Telegram — selectable for casual games."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, level, side, photo_url FROM players "
            "WHERE telegram_id IS NOT NULL ORDER BY name"
        )
        return rows_to_list(await cur.fetchall())


async def get_player(pid: int):
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, level, side, telegram_id, username, photo_url, racket, "
            "elo, verified, linkedin, company, position, about, instagram, "
            "COALESCE(show_username, 0) AS show_username, "
            "COALESCE(fce_verified, 0) AS fce_verified, fce_email "
            "FROM players WHERE id=?",
            (pid,),
        )
        return row_to_dict(await cur.fetchone())


async def get_player_by_tg(tg_id: int):
    """The player row linked to a Telegram account, or None (identity)."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, level, side, telegram_id, username, photo_url, racket, "
            "linkedin, company, position, about, "
            "COALESCE(fce_verified, 0) AS fce_verified, fce_email "
            "FROM players WHERE telegram_id=?",
            (tg_id,),
        )
        return row_to_dict(await cur.fetchone())


async def get_join_status(tg_id: int):
    """Status of this tg's most recent join request (pending/approved/rejected) or None."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT status FROM join_requests WHERE tg_id=? ORDER BY id DESC LIMIT 1",
            (tg_id,),
        )
        row = await cur.fetchone()
        return row["status"] if row else None


async def mint_player_invite(player_id: int, created_by: int):
    """Create a one-time 7-day invite for a player and return its deep link.
    Supersedes any prior unused invite for that player. Errors if the player is
    already linked to a Telegram account (caller can unlink first)."""
    import secrets
    from datetime import datetime, timedelta
    from .config import BOT_USERNAME

    async with conn() as db:
        cur = await db.execute(
            "SELECT id, telegram_id FROM players WHERE id=?", (player_id,)
        )
        p = await cur.fetchone()
        if not p:
            raise ValueError("Player not found")
        if p["telegram_id"]:
            raise ValueError("Игрок уже привязан к Telegram")

        await db.execute(
            "DELETE FROM player_invites WHERE player_id=? AND used_at IS NULL", (player_id,)
        )
        token = secrets.token_urlsafe(16)
        now = datetime.utcnow()
        expires = (now + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        await db.execute(
            "INSERT INTO player_invites(token, player_id, created_by, created_at, expires_at) "
            "VALUES(?,?,?,?,?)",
            (token, player_id, created_by, now.strftime("%Y-%m-%d %H:%M:%S"), expires),
        )
        await db.commit()

    return {
        "token": token,
        "deep_link": f"https://t.me/{BOT_USERNAME}?start=bind_{token}",
        "expires_at": expires,
    }


async def unlink_player(player_id: int):
    """Clear a player's Telegram link (admin correction / re-invite)."""
    async with conn() as db:
        await db.execute(
            "UPDATE players SET telegram_id=NULL, username=NULL, photo_url=NULL WHERE id=?",
            (player_id,),
        )
        await db.commit()
    return {"ok": True}


# ─── Join requests (self-serve onboarding) ────────────────

async def create_join_request(tg_id: int, username, name: str, level: str):
    async with conn() as db:
        cur = await db.execute("SELECT id FROM players WHERE telegram_id=?", (tg_id,))
        if await cur.fetchone():
            raise ValueError("Ты уже в приложении")
        cur = await db.execute(
            "SELECT id FROM join_requests WHERE tg_id=? AND status='pending'", (tg_id,)
        )
        if await cur.fetchone():
            raise ValueError("Заявка уже на рассмотрении")
        await db.execute(
            "INSERT INTO join_requests(tg_id, username, name, level) VALUES(?,?,?,?)",
            (tg_id, username, (name or "").strip() or (username or "Игрок"), level or "C"),
        )
        await db.commit()
    return {"ok": True, "status": "pending"}


async def list_join_requests(status: str = "pending"):
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, tg_id, username, name, level, status, created_at "
            "FROM join_requests WHERE status=? ORDER BY id DESC",
            (status,),
        )
        return rows_to_list(await cur.fetchall())


async def count_pending_join_requests() -> int:
    async with conn() as db:
        cur = await db.execute("SELECT COUNT(*) AS c FROM join_requests WHERE status='pending'")
        return (await cur.fetchone())["c"]


async def approve_join_request(req_id: int, reviewed_by: int):
    """Approve: create a player linked to the requester's Telegram, mark approved."""
    async with conn() as db:
        cur = await db.execute("SELECT * FROM join_requests WHERE id=?", (req_id,))
        r = await cur.fetchone()
        if not r:
            raise ValueError("Заявка не найдена")
        if r["status"] != "pending":
            raise ValueError("Заявка уже обработана")
        cur = await db.execute("SELECT id FROM players WHERE telegram_id=?", (r["tg_id"],))
        if await cur.fetchone():
            await db.execute(
                "UPDATE join_requests SET status='approved', reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
                (reviewed_by, req_id),
            )
            await db.commit()
            raise ValueError("Этот Telegram уже привязан к игроку")
        # New players join WITHOUT a confirmed level: seed a provisional 'C' (so
        # pairing/balancing can place them) and verified=0. After a calibration
        # window (ELO_CAL_TOURNAMENTS tournaments) the admin gets a level suggestion.
        cur = await db.execute(
            "INSERT INTO players(name, level, side, telegram_id, username, verified, elo_seed) "
            "VALUES(?, 'C', 'both', ?, ?, 0, 3.5)",
            (r["name"], r["tg_id"], r["username"]),
        )
        pid = cur.lastrowid
        await db.execute(
            "UPDATE join_requests SET status='approved', reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
            (reviewed_by, req_id),
        )
        await db.commit()
    return {"ok": True, "player_id": pid}


async def reject_join_request(req_id: int, reviewed_by: int):
    async with conn() as db:
        await db.execute(
            "UPDATE join_requests SET status='rejected', reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
            (reviewed_by, req_id),
        )
        await db.commit()
    return {"ok": True}


# Social profile fields (FCE, 2026-09-07). Self-declared and optional: the
# instance doubles as a networking surface, so a player can say who they are
# and where they work. Only the player edits these — never an admin.
_SOCIAL_COLUMNS = ("linkedin TEXT", "company TEXT", "position TEXT", "about TEXT")


async def _ensure_social_columns(db):
    for col in _SOCIAL_COLUMNS:
        try:
            await db.execute(f"ALTER TABLE players ADD COLUMN {col}")
        except Exception:
            pass  # already there
    await db.commit()


def normalize_linkedin(raw: str | None) -> str | None:
    """Accept whatever a person pastes and store one canonical profile URL.

    Handles the full URL, the bare host, a leading /in/, or just the handle.
    Returns None for empty input, raises for a link that is not LinkedIn — a
    silently-dropped field would look like the app lost their data.
    """
    v = (raw or "").strip()
    if not v:
        return None
    v = v.split("?")[0].rstrip("/")
    low = v.lower()
    for prefix in ("https://", "http://"):
        if low.startswith(prefix):
            v, low = v[len(prefix):], low[len(prefix):]
    if low.startswith("www."):
        v, low = v[4:], low[4:]
    if low.startswith("linkedin.com/"):
        handle = v[len("linkedin.com/"):]
    elif low.startswith("in/"):
        handle = v
    elif "/" not in v and "." not in v:
        handle = f"in/{v}"          # bare handle
    else:
        raise ValueError("Это не похоже на ссылку LinkedIn")
    handle = handle.strip("/")
    if not handle.lower().startswith(("in/", "company/")):
        handle = f"in/{handle}"
    if len(handle) > 120:
        raise ValueError("Слишком длинная ссылка")
    return f"https://www.linkedin.com/{handle}"


def normalize_instagram(raw: str | None) -> str | None:
    """Accept @handle, a bare handle or a profile URL; store the bare handle.
    Raises for something that is not an Instagram username, so a typo is
    reported instead of silently dropped."""
    v = (raw or "").strip()
    if not v:
        return None
    v = v.split("?")[0].rstrip("/")
    low = v.lower()
    for prefix in ("https://", "http://"):
        if low.startswith(prefix):
            v, low = v[len(prefix):], low[len(prefix):]
    if low.startswith("www."):
        v, low = v[4:], low[4:]
    if low.startswith(("instagram.com/", "instagr.am/")):
        v = v.split("/", 1)[1]
    v = v.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", v):
        raise ValueError("Это не похоже на ник Instagram")
    return v


async def update_own_profile(tg_id: int, racket, linkedin=None, company=None,
                             position=None, about=None, social: bool = False,
                             instagram=None, set_instagram: bool = False,
                             show_username=None, set_show_username: bool = False):
    """Self-edit: a linked participant updates their own racket, and — where
    the instance enables it — their social profile. Instagram is only touched
    when the request carries it (set_instagram), so the older clients that send
    just the racket do not blank it."""
    async with conn() as db:
        cur = await db.execute("SELECT id FROM players WHERE telegram_id=?", (tg_id,))
        p = await cur.fetchone()
        if not p:
            raise ValueError("Профиль не привязан")
        # Each field is written only when the request actually carries it.
        # Racket used to be rewritten on every call, so a request that changed
        # some other field silently blanked it.
        if racket is not None:
            await db.execute(
                "UPDATE players SET racket=? WHERE id=?",
                ((racket or "").strip() or None, p["id"]),
            )
        if set_show_username:
            await db.execute("UPDATE players SET show_username=? WHERE id=?",
                             (1 if show_username else 0, p["id"]))
        if set_instagram:
            await db.execute("UPDATE players SET instagram=? WHERE id=?",
                             (normalize_instagram(instagram), p["id"]))
        if social:
            await _ensure_social_columns(db)
            await db.execute(
                "UPDATE players SET linkedin=?, company=?, position=?, about=? WHERE id=?",
                (normalize_linkedin(linkedin),
                 (company or "").strip()[:80] or None,
                 (position or "").strip()[:80] or None,
                 " ".join((about or "").split())[:400] or None,
                 p["id"]),
            )
        await db.commit()
    return {"ok": True}


async def set_player_photo(player_id: int, photo_url: str):
    async with conn() as db:
        await db.execute("UPDATE players SET photo_url=? WHERE id=?", (photo_url, player_id))
        await db.commit()


async def get_racket_stats():
    """Club racket popularity: players per racket (non-empty), most popular first."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT racket, COUNT(*) AS players FROM players "
            "WHERE racket IS NOT NULL AND TRIM(racket) <> '' "
            "GROUP BY racket ORDER BY players DESC, racket"
        )
        return rows_to_list(await cur.fetchall())


async def get_player_stats(pid: int):
    async with conn() as db:
        cur = await db.execute(
            f"""SELECT
                  COUNT(DISTINCT s.tournament_id) AS tournaments,
                  COALESCE(SUM(s.wins), 0)        AS total_wins,
                  COALESCE(SUM({_BOARD_POINTS}), 0) AS total_points,
                  COALESCE(SUM(s.losses), 0)      AS total_losses
               FROM scores s JOIN tournaments t ON t.id=s.tournament_id
               WHERE s.player_id=?""",
            (pid,),
        )
        return row_to_dict(await cur.fetchone()) or {
            "tournaments": 0, "total_wins": 0, "total_points": 0, "total_losses": 0
        }


# ─── Player profile (stats + placements + partners + achievements) ────────

async def _player_matches_derived(db, pid: int):
    """One pass over the player's completed matches → games played, current &
    longest win streak, and per-partner (teammate) games/wins."""
    cur = await db.execute(
        """SELECT m.winner, m.p1, m.p2, m.p3, m.p4
           FROM matches m
           JOIN rounds r ON r.id=m.round_id
           JOIN tournaments t ON t.id=r.tournament_id
           WHERE ? IN (m.p1, m.p2, m.p3, m.p4) AND m.winner IN (1, 2)
           ORDER BY t.created_at, t.id, r.round_num, m.court_num""",
        (pid,),
    )
    seq = []          # chronological win(True)/loss(False)
    partners = {}     # mate_id -> [games, wins]
    opponents = {}    # opp_id -> [meetings, player_wins_vs]
    won_opp_pairs = []  # opponent id-pairs for matches the player won (giant-killer)
    opp_pairs = []      # (opponent id-pair, won) for EVERY match (vs-stronger stats)
    for m in await cur.fetchall():
        if pid in (m["p1"], m["p2"]):
            mate = m["p2"] if m["p1"] == pid else m["p1"]
            won = m["winner"] == 1
            opps = (m["p3"], m["p4"])
        else:
            mate = m["p4"] if m["p3"] == pid else m["p3"]
            won = m["winner"] == 2
            opps = (m["p1"], m["p2"])
        seq.append(won)
        pm = partners.setdefault(mate, [0, 0]); pm[0] += 1; pm[1] += 1 if won else 0
        for o in opps:
            op = opponents.setdefault(o, [0, 0]); op[0] += 1; op[1] += 1 if won else 0
        if won:
            won_opp_pairs.append(opps)
        opp_pairs.append((opps, won))

    longest = cur_run = 0
    for w in seq:
        cur_run = cur_run + 1 if w else 0
        longest = max(longest, cur_run)
    current = 0
    for w in reversed(seq):
        if w: current += 1
        else: break

    # recent form — last up-to-5 results, newest first
    form = list(reversed([("W" if w else "L") for w in seq[-5:]]))

    return {
        "games": len(seq), "streak_best": longest, "streak_cur": current,
        "partners": partners, "opponents": opponents,
        "won_opp_pairs": won_opp_pairs, "opp_pairs": opp_pairs, "form": form,
    }


async def _player_placements(db, pid: int):
    """Per finished tournament the player was in: dense place (points DESC,
    wins DESC), with the player's points/wins/losses and tournament meta.
    Newest first. Place is computed from per-player `scores` (pair modes share
    identical scores, so per-player rank == per-pair place)."""
    cur = await db.execute(
        """SELECT s.tournament_id AS tid, s.points, s.wins, s.losses,
                  t.name, t.created_at, t.mode
           FROM scores s JOIN tournaments t ON t.id=s.tournament_id
           WHERE s.player_id=? AND t.status='finished'
           ORDER BY t.created_at DESC, t.id DESC""",
        (pid,),
    )
    mine = rows_to_list(await cur.fetchall())
    if not mine:
        return []
    tids = [m["tid"] for m in mine]
    qmarks = ",".join("?" * len(tids))
    cur = await db.execute(
        f"SELECT tournament_id AS tid, points, wins FROM scores WHERE tournament_id IN ({qmarks})",
        tids,
    )
    by_tid = {}
    for r in await cur.fetchall():
        by_tid.setdefault(r["tid"], set()).add((r["points"], r["wins"]))
    out = []
    for m in mine:
        # dense place = 1 + number of distinct (points,wins) strictly better
        better = sum(1 for (p, w) in by_tid.get(m["tid"], set())
                     if p > m["points"] or (p == m["points"] and w > m["wins"]))
        out.append({
            "tid": m["tid"], "name": m["name"], "created_at": m["created_at"],
            "mode": m["mode"], "place": better + 1,
            "points": m["points"], "wins": m["wins"], "losses": m["losses"],
        })
    return out


async def _player_club_rank(db, pid: int):
    """Rank by total career points among all players who have a score row.
    Dense-ish: rank = 1 + players with strictly more points. Returns {rank,total}."""
    cur = await db.execute(
        "SELECT player_id, COALESCE(SUM(points),0) AS pts FROM scores GROUP BY player_id"
    )
    rows = await cur.fetchall()
    if not rows:
        return None
    mine = next((r["pts"] for r in rows if r["player_id"] == pid), None)
    if mine is None:
        return None
    rank = 1 + sum(1 for r in rows if r["pts"] > mine)
    return {"rank": rank, "total": len(rows), "points": mine}


async def _player_recent_record(db, pid: int, days: int = 30):
    """Wins/losses over tournaments started in the last `days` days."""
    from datetime import datetime, timedelta
    since = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    cur = await db.execute(
        """SELECT COALESCE(SUM(s.wins),0) AS w, COALESCE(SUM(s.losses),0) AS l
           FROM scores s JOIN tournaments t ON t.id=s.tournament_id
           WHERE s.player_id=? AND t.created_at >= ?""",
        (pid, since),
    )
    r = await cur.fetchone()
    return {"wins": r["w"], "losses": r["l"]}


async def _player_court_distribution(db, pid: int):
    """Share of matches played on each court — King of the Court (rotating) only,
    where court number reflects skill tier. Returns [{court, games, pct}], most
    played first, or [] if no rotating games."""
    cur = await db.execute(
        """SELECT m.court_num AS court, COUNT(*) AS games
           FROM matches m
           JOIN rounds r ON r.id=m.round_id
           JOIN tournaments t ON t.id=r.tournament_id
           WHERE ? IN (m.p1, m.p2, m.p3, m.p4) AND m.winner IS NOT NULL AND t.mode='rotating'
           GROUP BY m.court_num""",
        (pid,),
    )
    rows = rows_to_list(await cur.fetchall())
    total = sum(r["games"] for r in rows)
    if not total:
        return []
    out = [{"court": r["court"], "games": r["games"], "pct": round(r["games"] / total * 100)}
           for r in rows]
    out.sort(key=lambda x: -x["games"])
    return out


async def get_player_profile(pid: int):
    from .pairing import level_value
    player = await get_player(pid)
    if not player:
        return None
    async with conn() as db:
        derived = await _player_matches_derived(db, pid)
        placements = await _player_placements(db, pid)
        recent_rec = await _player_recent_record(db, pid, 30)
        court_dist = await _player_court_distribution(db, pid)
        # resolve names + levels for partners AND opponents in one query
        ids = set(derived["partners"]) | set(derived["opponents"])
        names, levels = {}, {}
        if ids:
            qmarks = ",".join("?" * len(ids))
            cur = await db.execute(
                f"SELECT id, name, level FROM players WHERE id IN ({qmarks})", list(ids)
            )
            for r in await cur.fetchall():
                names[r["id"]] = r["name"]; levels[r["id"]] = r["level"]

    # Club rank from the ELO board, in the exact order Club → Рейтинг renders it
    # (players still on validation sink to the bottom), so the "#N в клубе" badge
    # always matches the row the player sees there. The coach and anyone without an
    # ELO are absent from that board and simply get no rank.
    elo_list = await get_elo_leaderboard()
    my_i = next((i for i, x in enumerate(elo_list) if x["player_id"] == pid), None)
    club_rank = {"rank": my_i + 1, "total": len(elo_list)} if my_i is not None else None

    # Totals from scores (authoritative, all tournaments) so games == W+L.
    base = await get_player_stats(pid)
    total_wins = base["total_wins"]
    total_losses = base["total_losses"]
    total_points = base["total_points"]
    tournaments_all = base["tournaments"]
    games = total_wins + total_losses
    win_rate = round(total_wins / games, 3) if games else 0.0
    champion = sum(1 for p in placements if p["place"] == 1)
    podium = sum(1 for p in placements if p["place"] <= 3)
    best_place = min((p["place"] for p in placements), default=None)
    n_placed = len(placements)
    podium_rate = round(podium / n_placed * 100) if n_placed else 0
    avg_finish = round(sum(p["place"] for p in placements) / n_placed, 1) if n_placed else None

    partners_sorted = sorted(
        ({"player_id": mid, "name": names.get(mid, "?"), "games": gw[0], "wins": gw[1]}
         for mid, gw in derived["partners"].items()),
        key=lambda x: (-x["games"], -x["wins"]),
    )
    eligible = [p for p in partners_sorted if p["games"] >= 3]
    best_partner = max(
        eligible, key=lambda x: (x["wins"] / x["games"], x["games"]), default=None
    )
    # "Not our duo (yet)" — gentle counterpart to best partner: the teammate with
    # the lowest win-rate. Only surface a sub-.500 pair, and never the same person
    # as the best partner (happens when there's a single eligible teammate).
    worst_partner = min(
        eligible, key=lambda x: (x["wins"] / x["games"], -x["games"]), default=None
    )
    if worst_partner and (
        worst_partner["wins"] / worst_partner["games"] >= 0.5
        or (best_partner and worst_partner["player_id"] == best_partner["player_id"])
    ):
        worst_partner = None

    # Head-to-head: nemesis (most losses to) & favourite victim (most wins vs),
    # min 3 meetings to be meaningful.
    opp = [
        {"player_id": oid, "name": names.get(oid, "?"),
         "meetings": mw[0], "wins": mw[1], "losses": mw[0] - mw[1]}
        for oid, mw in derived["opponents"].items() if mw[0] >= 3
    ]
    # nemesis = worst net record (they beat you), favourite = best net record.
    nemesis = max(opp, key=lambda x: (x["losses"] - x["wins"], x["meetings"]), default=None)
    if nemesis and nemesis["losses"] <= nemesis["wins"]:
        nemesis = None
    favorite_opp = max(opp, key=lambda x: (x["wins"] - x["losses"], x["meetings"]), default=None)
    if favorite_opp and favorite_opp["wins"] <= favorite_opp["losses"]:
        favorite_opp = None

    # Giant-killer: wins where an opponent is >=2 ladder steps above you.
    # Uniform ladder (C-strong sits between C- and C), so e.g. C- beating C
    # (2 steps via C-strong) or C-strong beating C+ counts; half-steps don't.
    GK_LADDER = {"D": 1, "C-": 2, "C- strong": 3, "C-strong": 3, "C": 4,
                 "C strong": 5, "Cstrong": 5, "C+": 6, "B-": 7, "B": 8,
                 "B+": 9, "A": 10, "A+": 11}
    def gk_step(lvl):
        return GK_LADDER.get(lvl, 4)  # default ~C
    my_step = gk_step(player["level"])
    def vs_stronger(opps):
        return max((gk_step(levels.get(o, "C")) for o in opps), default=0) - my_step >= 2
    giant_matches = sum(1 for opps, _won in derived["opp_pairs"] if vs_stronger(opps))
    giant_kills = sum(1 for opps, won in derived["opp_pairs"] if won and vs_stronger(opps))

    # Form / dynamics: last-30d win-rate vs lifetime.
    rg = recent_rec["wins"] + recent_rec["losses"]
    recent_win_rate = round(recent_rec["wins"] / rg, 3) if rg else None

    achievements = [
        {"id": "champion", "label": "Чемпион", "value": champion, "unit": "×"},
        {"id": "podium", "label": "Подиум", "value": podium, "unit": "×"},
        {"id": "tournaments", "label": "Турниров", "value": tournaments_all, "unit": ""},
        {"id": "games", "label": "Игр сыграно", "value": games, "unit": ""},
        {"id": "win_rate", "label": "Винрейт", "value": round(win_rate * 100), "unit": "%"},
        {"id": "podium_rate", "label": "% призовых", "value": podium_rate, "unit": "%"},
        {"id": "streak_best", "label": "Лучшая серия", "value": derived["streak_best"], "unit": ""},
        {"id": "giant_kills", "label": "Гроза старших", "value": giant_kills, "unit": "",
         "sub": (f"из {giant_matches} со старшими" if giant_matches else "не играл со старшими")},
        {"id": "total_points", "label": "Очков за карьеру", "value": total_points, "unit": ""},
    ]

    # Same rule as the club leaderboard: a level is trusted only after
    # ELO_VALID_TOURNAMENTS tournaments, regardless of the admin's verified flag.
    async with conn() as db:
        validating = await is_validating(db, pid)
        inactive = await is_inactive(db, pid)

    return {
        "player": player,
        "validating": validating,
        "inactive": inactive,
        "elo_level": (elo_to_level(player["elo"]) if player.get("elo") is not None else None),
        "stats": {
            "tournaments": tournaments_all,
            "games": games,
            "total_wins": total_wins,
            "total_losses": total_losses,
            "total_points": total_points,
            "win_rate": win_rate,
            "champion": champion,
            "podium": podium,
            "best_place": best_place,
            "streak_best": derived["streak_best"],
            "streak_cur": derived["streak_cur"],
            "podium_rate": podium_rate,
            "avg_finish": avg_finish,
            "giant_kills": giant_kills,
            "giant_matches": giant_matches,
            "club_rank": club_rank["rank"] if club_rank else None,
            "club_total": club_rank["total"] if club_rank else None,
            "recent_win_rate": recent_win_rate,
            "recent_games": rg,
            "form": derived["form"],
        },
        "recent": placements[:8],
        "partners": partners_sorted[:5],
        "best_partner": best_partner,
        "worst_partner": worst_partner,
        "nemesis": nemesis,
        "favorite_opponent": favorite_opp,
        "court_distribution": court_dist,
        "achievements": achievements,
    }


# ─── Club-wide aggregates (rating / pairs / records) ──────

async def _excluded_ids(db) -> set:
    """Players kept out of every club-wide ranking, record and duo list — the
    coaches (players.rating_excluded=1). Their matches are ignored the same way
    the ELO engine ignores them, so a coach neither wins club titles nor tilts
    anyone's stats. (Liza 2026-08-31.)"""
    cur = await db.execute("SELECT id FROM players WHERE rating_excluded = 1")
    return {r["id"] for r in await cur.fetchall()}


async def get_club_leaderboard(period: str = "all", by: str = "points"):
    """All-time or current-month club ranking. by=points|winrate|rating.
    winrate needs >=10 games; rating is the composite (all-time, ignores period).
    Returns ranked players with name/level/photo."""
    if by == "rating":
        return await get_club_rating()
    if by == "elo":
        return await get_elo_leaderboard()
    from datetime import datetime
    async with conn() as db:
        if period == "month":
            cur = await db.execute(
                f"""SELECT s.player_id AS pid, p.name, p.level, p.photo_url,
                          COALESCE(p.fce_verified,0) AS fce_verified,
                          SUM({_BOARD_POINTS}) AS pts, SUM(s.wins) AS w, SUM(s.losses) AS l,
                          COUNT(DISTINCT s.tournament_id) AS tours
                   FROM scores s JOIN tournaments t ON t.id=s.tournament_id
                   JOIN players p ON p.id=s.player_id
                   WHERE strftime('%Y-%m', t.created_at) = ?
                     AND p.rating_excluded = 0
                   GROUP BY s.player_id""",
                (datetime.utcnow().strftime("%Y-%m"),),
            )
        else:
            cur = await db.execute(
                f"""SELECT s.player_id AS pid, p.name, p.level, p.photo_url,
                          COALESCE(p.fce_verified,0) AS fce_verified,
                          SUM({_BOARD_POINTS}) AS pts, SUM(s.wins) AS w, SUM(s.losses) AS l,
                          COUNT(DISTINCT s.tournament_id) AS tours
                   FROM scores s JOIN tournaments t ON t.id=s.tournament_id
                   JOIN players p ON p.id=s.player_id
                   WHERE p.rating_excluded = 0
                   GROUP BY s.player_id"""
            )
        rows = await cur.fetchall()
    out = []
    for r in rows:
        g = r["w"] + r["l"]
        out.append({
            "player_id": r["pid"], "name": r["name"], "level": r["level"],
            "photo_url": r["photo_url"], "fce_verified": bool(r["fce_verified"]),
            "points": r["pts"], "wins": r["w"],
            "losses": r["l"], "games": g, "tournaments": r["tours"],
            "win_rate": round(r["w"] / g, 3) if g else 0.0,
        })
    if by == "winrate":
        out = [x for x in out if x["games"] >= 10]
        out.sort(key=lambda x: (-x["win_rate"], -x["games"]))
    else:
        out.sort(key=lambda x: (-x["points"], -x["wins"]))
    return out


_LAST_PLAYED = """date(COALESCE(
    (SELECT MAX(lt.created_at) FROM elo_history lh
       JOIN tournaments lt ON lt.id = lh.tournament_id
      WHERE lh.player_id = p.id), p.created_at))"""


async def get_elo_leaderboard():
    """Club ranking by live ELO. Excludes the coach (rating_excluded) and anyone
    who has not played for ELO_INACTIVE_AFTER. Returns name, level, elo, implied level (nearest), verified, games, win_rate."""
    async with conn() as db:
        cur = await db.execute(
            f"""SELECT p.id AS pid, p.name, p.level, p.photo_url, p.elo, p.verified,
                      p.elo_games, COALESCE(p.fce_verified, 0) AS fce_verified,
                      (SELECT COUNT(*) FROM elo_history h WHERE h.player_id = p.id) AS rated_t,
                      COALESCE(SUM(s.wins), 0) AS w, COALESCE(SUM(s.losses), 0) AS l
               FROM players p LEFT JOIN scores s ON s.player_id = p.id
               WHERE p.elo IS NOT NULL AND p.rating_excluded = 0
                 AND {_LAST_PLAYED} >= date('now', ?)
               GROUP BY p.id""", (ELO_INACTIVE_AFTER,))
        rows = await cur.fetchall()
    out = []
    for r in rows:
        g = r["w"] + r["l"]
        out.append({
            "player_id": r["pid"], "name": r["name"], "level": r["level"],
            "photo_url": r["photo_url"], "elo": round(r["elo"], 2),
            "fce_verified": bool(r["fce_verified"]),
            "elo_level": elo_to_level(r["elo"]), "verified": bool(r["verified"]),
            "elo_games": r["elo_games"], "tournaments": r["rated_t"],
            "validating": r["rated_t"] < ELO_VALID_TOURNAMENTS,
            "games": g, "win_rate": round(r["w"] / g, 3) if g else 0.0,
        })
    # players still on validation (too few rated games) sink to the bottom
    out.sort(key=lambda x: (x["validating"], -x["elo"]))
    return out


async def get_club_rating(min_games: int = 1):
    """Composite all-time club rating (0..1000), 'Balanced' profile.

        R = 1000 * (0.45*Q + 0.20*A + 0.20*V + 0.15*F)

    Q quality  — opponent-adjusted, shrunk win-rate (core skill signal).
    A titles   — achievements: champions/podiums in finished tournaments.
    V volume    — experience: log(games), so one great tournament can't top it.
    F form      — last-30d shrunk win-rate; neutral (0.5) if no recent games.

    Each component is normalised to 0..1, then weighted. Shrinkage pulls small
    samples toward 50% so e.g. a 7-0 newcomer doesn't outrank veterans."""
    import math
    from datetime import datetime, timedelta
    from .pairing import level_value

    wQ, wA, wV, wF = 0.45, 0.20, 0.20, 0.15
    K_Q, K_F, RECENT_DAYS = 8, 4, 30
    since = (datetime.utcnow() - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d %H:%M:%S")

    async with conn() as db:
        cur = await db.execute("SELECT id, name, level, photo_url FROM players")
        players = {r["id"]: row_to_dict(r) for r in await cur.fetchall()}
        # levels of ALL players (incl. coaches) still define opponent strength
        lvl = {pid: level_value(p["level"]) for pid, p in players.items()}
        excluded = await _excluded_ids(db)
        cur = await db.execute(
            """SELECT m.p1, m.p2, m.p3, m.p4, m.winner, t.created_at, t.mode
               FROM matches m JOIN rounds r ON r.id=m.round_id
               JOIN tournaments t ON t.id=r.tournament_id
               WHERE m.winner IN (1, 2)""")
        matches = await cur.fetchall()
        cur = await db.execute(
            """SELECT s.tournament_id AS tid, s.player_id AS pid, s.points, s.wins
               FROM scores s JOIN tournaments t ON t.id=s.tournament_id
               WHERE t.status='finished'""")
        score_rows = await cur.fetchall()

    DEF = level_value("C")
    # raw games/wins → display; wg/ww/opp_sum/rg/rw weighted (casual counts less).
    agg = {pid: {"games": 0, "wins": 0, "wg": 0.0, "ww": 0.0, "opp_sum": 0.0,
                 "rg": 0.0, "rw": 0.0} for pid in players}
    for m in matches:
        if excluded & {m["p1"], m["p2"], m["p3"], m["p4"]}:
            continue
        cr = m["created_at"]
        recent = bool(cr) and str(cr) >= since
        w = CASUAL_RATING_WEIGHT if m["mode"] == "casual" else 1.0
        t1, t2 = (m["p1"], m["p2"]), (m["p3"], m["p4"])
        for team, opp, won in ((t1, t2, m["winner"] == 1), (t2, t1, m["winner"] == 2)):
            opp_lvl = (lvl.get(opp[0], DEF) + lvl.get(opp[1], DEF)) / 2.0
            for pid in team:
                a = agg.get(pid)
                if a is None:
                    continue
                a["games"] += 1
                a["wg"] += w
                a["opp_sum"] += opp_lvl * w
                if won:
                    a["wins"] += 1
                    a["ww"] += w
                if recent:
                    a["rg"] += w
                    if won:
                        a["rw"] += w

    # placements → champions / podiums (dense rank by points,wins per tournament)
    champ = {pid: 0 for pid in players}
    pod = {pid: 0 for pid in players}
    tours = {pid: 0 for pid in players}
    by_tid = {}
    for r in score_rows:
        if r["pid"] in excluded:
            continue
        by_tid.setdefault(r["tid"], []).append((r["pid"], r["points"], r["wins"]))
    for rows in by_tid.values():
        distinct = sorted({(p, w) for (_, p, w) in rows}, reverse=True)
        rankmap = {key: i + 1 for i, key in enumerate(distinct)}
        for pid, p, w in rows:
            if pid not in players:
                continue
            tours[pid] += 1
            place = rankmap[(p, w)]
            if place == 1:
                champ[pid] += 1
            elif place <= 3:
                pod[pid] += 1

    # normalisers (weighted)
    all_wg = sum(a["wg"] for a in agg.values())
    club_opp_mean = (sum(a["opp_sum"] for a in agg.values()) / all_wg) if all_wg else DEF
    max_wg = max((a["wg"] for a in agg.values()), default=1) or 1
    A_raw = {pid: 3 * champ[pid] + pod[pid] for pid in players}
    pos = sorted(v for v in A_raw.values() if v > 0)
    A_norm = max(pos[int(0.95 * (len(pos) - 1))] if pos else 1, 1)  # p95, robust to outliers

    out = []
    for pid, p in players.items():
        if pid in excluded:
            continue
        a = agg[pid]
        g = a["games"]          # raw count (display + eligibility)
        gw = a["wg"]            # weighted (rating math)
        if g < min_games:
            continue
        shrunk = (a["ww"] + K_Q * 0.5) / (gw + K_Q) if gw else 0.5
        mean_opp = a["opp_sum"] / gw if gw else DEF
        opp_factor = min(1.20, max(0.85, mean_opp / club_opp_mean)) if club_opp_mean else 1.0
        Q = min(1.0, max(0.0, shrunk * opp_factor))
        A = min(1.0, A_raw[pid] / A_norm)
        V = math.log(1 + gw) / math.log(1 + max_wg)
        F = (a["rw"] + K_F * 0.5) / (a["rg"] + K_F) if a["rg"] > 0 else 0.5
        rating = round(1000 * (wQ * Q + wA * A + wV * V + wF * F))
        out.append({
            "player_id": pid, "name": p["name"], "level": p["level"],
            "photo_url": p["photo_url"], "rating": rating,
            "games": g, "wins": a["wins"], "losses": g - a["wins"],
            "win_rate": round(a["wins"] / g, 3) if g else 0.0,
            "champion": champ[pid], "podium": pod[pid], "tournaments": tours[pid],
            "recent_games": round(a["rg"]),
            "components": {"quality": round(Q, 3), "titles": round(A, 3),
                           "volume": round(V, 3), "form": round(F, 3)},
        })
    out.sort(key=lambda x: (-x["rating"], -x["wins"]))
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


async def get_club_pairs(min_games: int = 6, limit: int = 20):
    """Best duos club-wide by win-rate (teammates in any match), min games."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT m.p1, m.p2, m.p3, m.p4, m.winner FROM matches m WHERE m.winner IN (1, 2)"
        )
        rows = await cur.fetchall()
        excluded = await _excluded_ids(db)
        pairs = {}  # frozenset -> [games, wins, (a,b)]
        for m in rows:
            if excluded & {m["p1"], m["p2"], m["p3"], m["p4"]}:
                continue
            for team, won in (((m["p1"], m["p2"]), m["winner"] == 1),
                              ((m["p3"], m["p4"]), m["winner"] == 2)):
                k = frozenset(team)
                pr = pairs.setdefault(k, [0, 0, team]); pr[0] += 1; pr[1] += 1 if won else 0
        ids = {x for k in pairs for x in k}
        names = {}
        if ids:
            qmarks = ",".join("?" * len(ids))
            cur = await db.execute(f"SELECT id, name FROM players WHERE id IN ({qmarks})", list(ids))
            names = {r["id"]: r["name"] for r in await cur.fetchall()}
    out = [
        {"name_a": names.get(v[2][0], "?"), "name_b": names.get(v[2][1], "?"),
         "games": v[0], "wins": v[1], "win_rate": round(v[1] / v[0], 3)}
        for v in pairs.values() if v[0] >= min_games
    ]
    out.sort(key=lambda x: (-x["win_rate"], -x["games"]))
    return out[:limit]


async def get_club_records():
    """Headline club records + recent champions gallery."""
    from collections import defaultdict
    async with conn() as db:
        excluded = await _excluded_ids(db)
        cur = await db.execute(
            f"SELECT s.player_id AS pid, p.name, SUM({_BOARD_POINTS}) AS pts, SUM(s.wins) AS w "
            "FROM scores s JOIN tournaments t ON t.id=s.tournament_id "
            "JOIN players p ON p.id=s.player_id "
            "WHERE p.rating_excluded = 0 GROUP BY s.player_id"
        )
        agg = rows_to_list(await cur.fetchall())
        cur = await db.execute(
            "SELECT s.tournament_id AS tid, s.player_id AS pid, s.points, s.wins "
            "FROM scores s JOIN players p ON p.id=s.player_id "
            "JOIN tournaments t ON t.id=s.tournament_id "
            "WHERE t.status='finished' AND p.rating_excluded = 0"
        )
        srows = await cur.fetchall()
        cur = await db.execute("SELECT id, name FROM players")
        names = {r["id"]: r["name"] for r in await cur.fetchall()}
        cur = await db.execute(
            "SELECT m.p1, m.p2, m.p3, m.p4, m.winner FROM matches m "
            "JOIN rounds r ON r.id=m.round_id JOIN tournaments t ON t.id=r.tournament_id "
            "WHERE m.winner IN (1, 2) ORDER BY t.created_at, t.id, r.round_num, m.court_num"
        )
        mrows = await cur.fetchall()
        cur = await db.execute(
            "SELECT id, name, created_at FROM tournaments WHERE status='finished' "
            "ORDER BY created_at DESC, id DESC LIMIT 12"
        )
        recent_t = rows_to_list(await cur.fetchall())

    by_tid = defaultdict(list)
    for r in srows:
        by_tid[r["tid"]].append(r)
    titles = defaultdict(int)
    champ_ids = {}
    for tid, rs in by_tid.items():
        best = max(rs, key=lambda r: (r["points"], r["wins"]))
        winners = [r["pid"] for r in rs if r["points"] == best["points"] and r["wins"] == best["wins"]]
        champ_ids[tid] = winners
        for w in winners:
            titles[w] += 1

    run, best_streak = defaultdict(int), defaultdict(int)
    for m in mrows:
        if excluded & {m["p1"], m["p2"], m["p3"], m["p4"]}:
            continue
        win = (m["p1"], m["p2"]) if m["winner"] == 1 else (m["p3"], m["p4"])
        los = (m["p3"], m["p4"]) if m["winner"] == 1 else (m["p1"], m["p2"])
        for x in win:
            run[x] += 1; best_streak[x] = max(best_streak[x], run[x])
        for x in los:
            run[x] = 0

    most_points = max(agg, key=lambda r: (r["pts"], r["w"]), default=None)
    most_wins = max(agg, key=lambda r: (r["w"], r["pts"]), default=None)
    mt = max(titles, key=lambda k: titles[k], default=None)
    ls = max(best_streak, key=lambda k: best_streak[k], default=None)
    champions = [
        {"tid": t["id"], "name": t["name"], "created_at": t["created_at"],
         "champion": " & ".join(names.get(w, "?") for w in champ_ids.get(t["id"], [])) or "—"}
        for t in recent_t
    ]
    return {
        "most_points": {"name": most_points["name"], "value": most_points["pts"]} if most_points else None,
        "most_wins": {"name": most_wins["name"], "value": most_wins["w"]} if most_wins else None,
        "most_titles": {"name": names.get(mt), "value": titles[mt]} if mt else None,
        "longest_streak": {"name": names.get(ls), "value": best_streak[ls]} if ls else None,
        "champions": champions,
    }


# ─── Admins ───────────────────────────────────────────────

# Two admin tiers (Roman, 2026-09-06). People who run the Wednesday games get
# admin rights today, but they only need to run games — approving join
# requests, editing the roster and setting levels are not theirs to do.
ADMIN_FULL = "full"   # everything, including the roster and join requests
ADMIN_HOST = "host"   # can run tournaments, nothing else
_ADMIN_ROLES = (ADMIN_FULL, ADMIN_HOST)


async def _ensure_admin_role(db):
    """Add admins.role if missing. Existing admins default to 'full' so nobody
    silently loses access on deploy — hosts are demoted deliberately."""
    try:
        await db.execute(
            f"ALTER TABLE admins ADD COLUMN role TEXT NOT NULL DEFAULT '{ADMIN_FULL}'")
        await db.commit()
    except Exception:
        pass  # already there


async def get_admin_role(tg_id: int) -> str | None:
    """'full', 'host', or None when the user is not an admin at all."""
    async with conn() as db:
        await _ensure_admin_role(db)
        cur = await db.execute("SELECT role FROM admins WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
    if not row:
        return None
    role = (row["role"] or ADMIN_FULL).strip()
    return role if role in _ADMIN_ROLES else ADMIN_FULL


async def list_admins() -> list[dict]:
    """Admins with their role, resolved to a player where one is linked.
    An admin can exist without a player row — the roster and the admin list
    are separate things — so name/username may be None.
    """
    async with conn() as db:
        await _ensure_admin_role(db)
        cur = await db.execute(
            """SELECT a.tg_id, a.role, a.added_at,
                      p.id AS player_id, p.name, p.username, p.photo_url
               FROM admins a
               LEFT JOIN players p ON p.telegram_id = a.tg_id
               ORDER BY (a.role <> ?), COALESCE(p.name, CAST(a.tg_id AS TEXT))""",
            (ADMIN_FULL,),
        )
        rows = rows_to_list(await cur.fetchall())
    for r in rows:
        role = (r.get("role") or ADMIN_FULL).strip()
        r["role"] = role if role in _ADMIN_ROLES else ADMIN_FULL
    return rows


async def _count_full_admins(db, excluding: int | None = None) -> int:
    cur = await db.execute(
        "SELECT COUNT(*) AS n FROM admins WHERE role=? AND tg_id <> COALESCE(?, -1)",
        (ADMIN_FULL, excluding),
    )
    return (await cur.fetchone())["n"]


async def set_admin_role(tg_id: int, role: str, actor_tg_id: int) -> dict:
    """Change an admin's role. Refuses to strip the last full admin, and
    refuses to demote yourself — locking yourself out of the club would need
    someone with server access to undo."""
    if role not in _ADMIN_ROLES:
        raise ValueError("Неизвестная роль")
    async with conn() as db:
        await _ensure_admin_role(db)
        cur = await db.execute("SELECT role FROM admins WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
        if not row:
            raise ValueError("Такого администратора нет")
        if role != ADMIN_FULL:
            if tg_id == actor_tg_id:
                raise ValueError("Нельзя снять полные права с самого себя — попроси другого администратора")
            if await _count_full_admins(db, excluding=tg_id) == 0:
                raise ValueError("Это последний администратор с полными правами — сначала назначь другого")
        await db.execute("UPDATE admins SET role=? WHERE tg_id=?", (role, tg_id))
        await db.commit()
    return {"ok": True, "tg_id": tg_id, "role": role}


async def add_admin(player_id: int, role: str, _actor_tg_id: int) -> dict:
    """Grant admin rights to a linked player. Only linked players can be added
    from the app: without a Telegram id there is nothing to authorise."""
    if role not in _ADMIN_ROLES:
        raise ValueError("Неизвестная роль")
    async with conn() as db:
        await _ensure_admin_role(db)
        cur = await db.execute(
            "SELECT id, name, telegram_id FROM players WHERE id=?", (player_id,))
        p = await cur.fetchone()
        if not p:
            raise ValueError("Игрок не найден")
        if not p["telegram_id"]:
            raise ValueError(f"{p['name']} ещё не привязал Telegram — сначала пришли приглашение")
        cur = await db.execute("SELECT 1 FROM admins WHERE tg_id=?", (p["telegram_id"],))
        if await cur.fetchone():
            raise ValueError(f"{p['name']} уже администратор")
        await db.execute(
            "INSERT INTO admins(tg_id, role) VALUES(?,?)", (p["telegram_id"], role))
        await db.commit()
    return {"ok": True, "tg_id": p["telegram_id"], "role": role}


async def remove_admin(tg_id: int, actor_tg_id: int) -> dict:
    async with conn() as db:
        await _ensure_admin_role(db)
        cur = await db.execute("SELECT role FROM admins WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
        if not row:
            raise ValueError("Такого администратора нет")
        if tg_id == actor_tg_id:
            raise ValueError("Нельзя снять права с самого себя — попроси другого администратора")
        if (row["role"] or ADMIN_FULL) == ADMIN_FULL and await _count_full_admins(db, excluding=tg_id) == 0:
            raise ValueError("Это последний администратор с полными правами — сначала назначь другого")
        await db.execute("DELETE FROM admins WHERE tg_id=?", (tg_id,))
        await db.commit()
    return {"ok": True}


async def is_admin(tg_id: int) -> bool:
    return await get_admin_role(tg_id) is not None


async def is_full_admin(tg_id: int) -> bool:
    return await get_admin_role(tg_id) == ADMIN_FULL


# ─── Mutations ────────────────────────────────────────────

async def get_match(match_id: int):
    async with conn() as db:
        cur = await db.execute(
            """SELECT m.*, r.tournament_id, r.round_num
               FROM matches m JOIN rounds r ON r.id=m.round_id
               WHERE m.id=?""",
            (match_id,),
        )
        return row_to_dict(await cur.fetchone())


async def _recompute_scores(db, tid: int):
    """Rebuild the whole `scores` table for a tournament from its matches.

    Single source of truth used after any result/roster edit so points/wins/
    losses can never drift. Winners of a court get that court's points (or
    `initial_points` for rounds before `start_round`); losers get a loss.
    In Mexicano both sides get the rallies they won, and a draw is neither a
    win nor a loss.
    Operates inside the caller's open transaction (`db`)."""
    cur = await db.execute(
        "SELECT mode, start_round, initial_points FROM tournaments WHERE id=?", (tid,)
    )
    t = await cur.fetchone()
    start_round, initial_points = t["start_round"], t["initial_points"]

    cur = await db.execute(
        "SELECT court_num, points FROM court_points WHERE tournament_id=?", (tid,)
    )
    court_pts = {r["court_num"]: r["points"] for r in await cur.fetchall()}

    cur = await db.execute(
        """SELECT m.p1, m.p2, m.p3, m.p4, m.winner, m.score1, m.score2, m.court_num, r.round_num
           FROM matches m JOIN rounds r ON r.id=m.round_id
           WHERE r.tournament_id=?""",
        (tid,),
    )
    agg = {}  # player_id -> [points, wins, losses]
    for m in await cur.fetchall():
        if m["winner"] is None:
            continue
        if t["mode"] in _MEXICANO_MODES:
            for side, team, pts in ((1, (m["p1"], m["p2"]), m["score1"] or 0),
                                    (2, (m["p3"], m["p4"]), m["score2"] or 0)):
                for pid in team:
                    a = agg.setdefault(pid, [0, 0, 0])
                    a[0] += pts
                    if m["winner"]:
                        a[1 if m["winner"] == side else 2] += 1
            continue
        if m["round_num"] >= start_round:
            pts = court_pts.get(m["court_num"], initial_points)
        else:
            pts = initial_points
        winners = (m["p1"], m["p2"]) if m["winner"] == 1 else (m["p3"], m["p4"])
        losers  = (m["p3"], m["p4"]) if m["winner"] == 1 else (m["p1"], m["p2"])
        for pid in winners:
            a = agg.setdefault(pid, [0, 0, 0]); a[0] += pts; a[1] += 1
        for pid in losers:
            a = agg.setdefault(pid, [0, 0, 0]); a[2] += 1

    await db.execute("DELETE FROM scores WHERE tournament_id=?", (tid,))
    for pid, (pts, wins, losses) in agg.items():
        await db.execute(
            "INSERT INTO scores(tournament_id, player_id, points, wins, losses) VALUES(?,?,?,?,?)",
            (tid, pid, pts, wins, losses),
        )


async def _recompute_pair_history(db, tid: int):
    """Rebuild `pair_history` for a tournament from its matches (rotating mode
    only) so future-round pairing stays accurate after a roster swap. For each
    round a pair plays together, count++ and last_round = that round_num."""
    cur = await db.execute("SELECT mode FROM tournaments WHERE id=?", (tid,))
    mode = (await cur.fetchone())["mode"]
    await db.execute("DELETE FROM pair_history WHERE tournament_id=?", (tid,))
    if mode != "rotating":
        return
    cur = await db.execute(
        """SELECT m.p1, m.p2, m.p3, m.p4, r.round_num
           FROM matches m JOIN rounds r ON r.id=m.round_id
           WHERE r.tournament_id=? ORDER BY r.round_num""",
        (tid,),
    )
    hist = {}  # (a, b) -> [last_round, count]
    for m in await cur.fetchall():
        for x, y in ((m["p1"], m["p2"]), (m["p3"], m["p4"])):
            a, b = sorted((x, y))
            h = hist.setdefault((a, b), [0, 0]); h[0] = m["round_num"]; h[1] += 1
    for (a, b), (last_round, count) in hist.items():
        await db.execute(
            "INSERT INTO pair_history(tournament_id, player_a, player_b, last_round, count) VALUES(?,?,?,?,?)",
            (tid, a, b, last_round, count),
        )


async def record_match_winner(match_id: int, winner: int):
    """Set the winner of a match, then recompute the tournament's scores from
    scratch. Recompute makes re-records fully idempotent — flipping a winner in
    any round (live, past, or finished) lands the standings correctly."""
    if winner not in (1, 2):
        raise ValueError("winner must be 1 or 2")

    async with conn() as db:
        await db.execute("BEGIN")
        try:
            cur = await db.execute(
                """SELECT r.tournament_id, t.mode
                   FROM matches m JOIN rounds r ON r.id=m.round_id
                   JOIN tournaments t ON t.id=r.tournament_id
                   WHERE m.id=?""",
                (match_id,),
            )
            row = await cur.fetchone()
            if not row:
                raise ValueError("Match not found")
            if row["mode"] in _MEXICANO_MODES:
                raise ValueError("В мексикано нужен счёт, а не только победитель")
            tid = row["tournament_id"]

            await db.execute("UPDATE matches SET winner=? WHERE id=?", (winner, match_id))
            await _recompute_scores(db, tid)
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    return {"ok": True, "match_id": match_id, "winner": winner}


async def record_match_score(match_id: int, score1: int, score2: int):
    """Record a game score (score-based modes like groups8). Stores both scores,
    derives the winner from them, then recomputes the tournament's scores."""
    if score1 < 0 or score2 < 0:
        raise ValueError("Счёт не может быть отрицательным")
    winner = 1 if score1 > score2 else 2 if score2 > score1 else 0

    async with conn() as db:
        await db.execute("BEGIN")
        try:
            cur = await db.execute(
                """SELECT r.tournament_id, t.mode FROM matches m
                   JOIN rounds r ON r.id=m.round_id
                   JOIN tournaments t ON t.id=r.tournament_id
                   WHERE m.id=?""",
                (match_id,),
            )
            row = await cur.fetchone()
            if not row:
                raise ValueError("Match not found")
            if row["mode"] in _MEXICANO_MODES:
                if score1 + score2 != MEXICANO_POINTS:
                    raise ValueError(
                        f"Сумма очков должна быть {MEXICANO_POINTS}, сейчас {score1 + score2}")
            elif winner == 0:
                raise ValueError("Счёт не может быть равным — нужен победитель")
            tid = row["tournament_id"]
            await db.execute(
                "UPDATE matches SET score1=?, score2=?, winner=? WHERE id=?",
                (score1, score2, winner, match_id),
            )
            await _recompute_scores(db, tid)
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    return {"ok": True, "match_id": match_id, "winner": winner, "score1": score1, "score2": score2}


# Maps a 1-based slot index to its column. team1 = slots 1,2 / team2 = slots 3,4.
_SLOT_COL = {1: "p1", 2: "p2", 3: "p3", 4: "p4"}


async def swap_round_players(a_match_id: int, a_slot: int, b_match_id: int, b_slot: int):
    """Swap the players occupying two slots within the SAME round. Slots are
    (match_id, slot 1..4). Handles both cross-court moves and intra-court
    re-pairing. Because the round's set of players is preserved, every player
    still plays exactly once. Scores + pair_history are recomputed after."""
    if a_slot not in _SLOT_COL or b_slot not in _SLOT_COL:
        raise ValueError("slot must be 1..4")
    if a_match_id == b_match_id and a_slot == b_slot:
        raise ValueError("cannot swap a slot with itself")

    col_a, col_b = _SLOT_COL[a_slot], _SLOT_COL[b_slot]

    async with conn() as db:
        await db.execute("BEGIN")
        try:
            cur = await db.execute(
                """SELECT m.id, m.round_id, r.tournament_id, m.p1, m.p2, m.p3, m.p4
                   FROM matches m JOIN rounds r ON r.id=m.round_id
                   WHERE m.id IN (?, ?)""",
                (a_match_id, b_match_id),
            )
            rows = {r["id"]: r for r in await cur.fetchall()}
            ma, mb = rows.get(a_match_id), rows.get(b_match_id)
            if not ma or not mb:
                raise ValueError("Match not found")
            if ma["round_id"] != mb["round_id"]:
                raise ValueError("Both slots must be in the same round")

            tid = ma["tournament_id"]
            player_a = ma[col_a]
            player_b = mb[col_b]
            if player_a == player_b:
                raise ValueError("Both slots hold the same player")

            # a ← b's player, b ← a's player. Safe even when a_match_id ==
            # b_match_id (distinct columns; values captured before the writes).
            await db.execute(
                f"UPDATE matches SET {col_a}=? WHERE id=?", (player_b, a_match_id)
            )
            await db.execute(
                f"UPDATE matches SET {col_b}=? WHERE id=?", (player_a, b_match_id)
            )

            # In a fixed-pair format the pairs live in the roster — partners on
            # adjacent positions — and every later round is rebuilt from there.
            # A swap used to change only this round's matches, so a pair fixed
            # by hand held for one round and then fell apart: on 09.12 the
            # admins rearranged round 1 with 21 swaps, it was played correctly,
            # and round 2 came back with the pairs as originally mis-picked in
            # the wizard. The two players now trade roster places as well. Only
            # for the round being played — re-editing a past round must not
            # rewrite who partners whom from here on.
            cur = await db.execute(
                "SELECT t.mode, t.current_round, r.round_num FROM rounds r "
                "JOIN tournaments t ON t.id = r.tournament_id WHERE r.id=?",
                (ma["round_id"],))
            info = await cur.fetchone()
            if info and info["mode"] in _PAIR_MODES and info["round_num"] == info["current_round"]:
                cur = await db.execute(
                    "SELECT player_id, position, current_court FROM tournament_players "
                    "WHERE tournament_id=? AND player_id IN (?, ?)",
                    (tid, player_a, player_b))
                place = {r["player_id"]: (r["position"], r["current_court"])
                         for r in await cur.fetchall()}
                if player_a in place and player_b in place:
                    for me, other in ((player_a, player_b), (player_b, player_a)):
                        await db.execute(
                            "UPDATE tournament_players SET position=?, current_court=? "
                            "WHERE tournament_id=? AND player_id=?",
                            (place[other][0], place[other][1], tid, me))

            await _recompute_scores(db, tid)
            await _recompute_pair_history(db, tid)
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    return {"ok": True}


async def get_pair_history(tid: int) -> dict:
    async with conn() as db:
        cur = await db.execute(
            "SELECT player_a, player_b, count FROM pair_history WHERE tournament_id=?",
            (tid,),
        )
        rows = await cur.fetchall()
        return {(r["player_a"], r["player_b"]): r["count"] for r in rows}


async def get_previous_round_partners(tid: int) -> dict:
    async with conn() as db:
        cur = await db.execute(
            """SELECT m.p1, m.p2, m.p3, m.p4
               FROM matches m JOIN rounds r ON r.id=m.round_id
               WHERE r.tournament_id=?
               AND r.round_num=(SELECT MAX(round_num) FROM rounds WHERE tournament_id=?)""",
            (tid, tid),
        )
        rows = await cur.fetchall()
        partners = {}
        for r in rows:
            partners[r["p1"]] = r["p2"]; partners[r["p2"]] = r["p1"]
            partners[r["p3"]] = r["p4"]; partners[r["p4"]] = r["p3"]
        return partners


async def get_tournament_players(tid: int):
    async with conn() as db:
        cur = await db.execute(
            """SELECT tp.*, p.name, p.level, p.side, p.elo
               FROM tournament_players tp JOIN players p ON p.id=tp.player_id
               WHERE tp.tournament_id=? ORDER BY tp.position""",
            (tid,),
        )
        return rows_to_list(await cur.fetchall())


async def _mexicano_round_courts(tid: int, mode: str, seeded: bool) -> list[dict]:
    """Courts for the next Mexicano round, seeded from the table: points, then
    wins, then entry order. `seeded` is the opening round, which has no table
    yet and goes by the starting order."""
    from .pairing import mexicano_courts

    tp = await get_tournament_players(tid)
    table = {} if seeded else {
        r["player_id"]: (r["points"], r["wins"]) for r in await get_leaderboard(tid)}

    def key(p):
        pts, wins = table.get(p["player_id"], (0, 0))
        return (-pts, -wins, p["position"])

    if mode == "mexicano":
        partners = {} if seeded else await get_previous_round_partners(tid)
        return mexicano_courts(sorted(tp, key=key), partners)
    # Fixed pairs: partners sit on adjacent positions and share one score.
    pairs = sorted((tp[i:i + 2] for i in range(0, len(tp) - 1, 2)), key=lambda pr: key(pr[0]))
    return [{"court_num": i // 2 + 1, "team1": pairs[i], "team2": pairs[i + 1]}
            for i in range(0, len(pairs) - 1, 2)]


async def _advance_mexicano(t: dict, round_obj: dict) -> dict:
    tid = t["id"]
    courts_out = await _mexicano_round_courts(tid, t["mode"], seeded=False)
    new_round_num = round_obj["round_num"] + 1
    async with conn() as db:
        await db.execute("UPDATE rounds SET status='done' WHERE id=?", (round_obj["id"],))
        cur = await db.execute(
            "INSERT INTO rounds(tournament_id, round_num) VALUES(?,?)", (tid, new_round_num))
        rid = cur.lastrowid
        for c in courts_out:
            ids = [p["player_id"] for p in (*c["team1"], *c["team2"])]
            await db.execute(
                "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4) VALUES(?,?,?,?,?,?)",
                (rid, c["court_num"], *ids))
            for pid in ids:
                await db.execute(
                    "UPDATE tournament_players SET current_court=? "
                    "WHERE tournament_id=? AND player_id=?", (c["court_num"], tid, pid))
        await db.execute("UPDATE tournaments SET current_round=? WHERE id=?", (new_round_num, tid))
        await db.commit()
    return {"ok": True, "new_round_num": new_round_num}


async def advance_to_next_round(tid: int):
    """Validate all matches recorded → move players → create next round with
    pairing algorithm → return next round info. Mirrors padel-bot/handlers/game.py."""
    from .pairing import assign_courts, move_players_after_round

    async with conn() as db:
        # Find current active round
        cur = await db.execute(
            "SELECT * FROM rounds WHERE tournament_id=? AND status='active' ORDER BY round_num DESC LIMIT 1",
            (tid,),
        )
        round_obj = row_to_dict(await cur.fetchone())
        if not round_obj:
            raise ValueError("No active round to advance from")

        cur = await db.execute(
            "SELECT * FROM matches WHERE round_id=? ORDER BY court_num", (round_obj["id"],)
        )
        matches = rows_to_list(await cur.fetchall())
        if any(m["winner"] is None for m in matches):
            raise ValueError("Not all match results recorded yet")

        cur = await db.execute("SELECT * FROM tournaments WHERE id=?", (tid,))
        t = row_to_dict(await cur.fetchone())

        if t["mode"] in _MEXICANO_MODES:
            return await _advance_mexicano(t, round_obj)

        # Americano: schedule is a fixed round-robin, not result-driven. Reveal
        # the next pre-determined round (or finish once every pair has met).
        if t["mode"] == "americano":
            cur = await db.execute(
                "SELECT player_id FROM tournament_players WHERE tournament_id=? ORDER BY position",
                (tid,),
            )
            ordered_ids = [r["player_id"] for r in await cur.fetchall()]
            total = americano_total_rounds(len(ordered_ids))
            new_round_num = round_obj["round_num"] + 1

            await db.execute("UPDATE rounds SET status='done' WHERE id=?", (round_obj["id"],))

            if new_round_num > total:
                # All pairs have played each other — end the tournament.
                await db.execute("UPDATE tournaments SET status='finished' WHERE id=?", (tid,))
                await db.commit()
                return {"ok": True, "finished": True}

            cur = await db.execute(
                "INSERT INTO rounds(tournament_id, round_num) VALUES(?,?)", (tid, new_round_num)
            )
            new_round_id = cur.lastrowid
            for c in _americano_round_courts(ordered_ids, new_round_num):
                t1, t2 = c["team1"], c["team2"]
                await db.execute(
                    "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4) VALUES(?,?,?,?,?,?)",
                    (new_round_id, c["court_num"],
                     t1[0]["player_id"], t1[1]["player_id"], t2[0]["player_id"], t2[1]["player_id"]),
                )
            await db.execute("UPDATE tournaments SET current_round=? WHERE id=?", (new_round_num, tid))
            await db.commit()
            return {"ok": True, "new_round_num": new_round_num}

        # 8-team groups → playoff: group-stage rounds are pre-set; round 4 is
        # seeded from group standings; round 5 from round-4 results; then finish.
        if t["mode"] == "groups8":
            cur = await db.execute(
                "SELECT player_id FROM tournament_players WHERE tournament_id=? ORDER BY position",
                (tid,),
            )
            ordered_ids = [r["player_id"] for r in await cur.fetchall()]
            rn = round_obj["round_num"]
            await db.execute("UPDATE rounds SET status='done' WHERE id=?", (round_obj["id"],))

            if rn >= GROUPS8_ROUNDS:
                await _groups8_finish(db, tid)
                await db.commit()
                return {"ok": True, "finished": True}

            new_round_num = rn + 1
            if rn < 3:
                courts_out = _groups8_group_round_courts(ordered_ids, new_round_num)
            elif rn == 3:
                rankedA, rankedB = await _groups8_standings(db, tid, ordered_ids)
                courts_out = _groups8_semis(rankedA, rankedB)
            else:  # rn == 4 → finals
                courts_out = await _groups8_finals(db, tid)

            cur = await db.execute(
                "INSERT INTO rounds(tournament_id, round_num) VALUES(?,?)", (tid, new_round_num)
            )
            new_round_id = cur.lastrowid
            for c in courts_out:
                t1, t2 = c["team1"], c["team2"]
                await db.execute(
                    "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4) VALUES(?,?,?,?,?,?)",
                    (new_round_id, c["court_num"],
                     t1[0]["player_id"], t1[1]["player_id"], t2[0]["player_id"], t2[1]["player_id"]),
                )
            await db.execute("UPDATE tournaments SET current_round=? WHERE id=?", (new_round_num, tid))
            await db.commit()
            return {"ok": True, "new_round_num": new_round_num}

        # Move players up/down by their match outcome
        match_dicts = []
        for m in matches:
            t1 = [{"player_id": m["p1"]}, {"player_id": m["p2"]}]
            t2 = [{"player_id": m["p3"]}, {"player_id": m["p4"]}]
            match_dicts.append({"court_num": m["court_num"], "winner": m["winner"], "team1": t1, "team2": t2})
        new_courts = move_players_after_round(match_dicts, t["num_courts"])
        for pid, court in new_courts.items():
            await db.execute(
                "UPDATE tournament_players SET current_court=? WHERE tournament_id=? AND player_id=?",
                (court, tid, pid),
            )

        # Finish current round
        await db.execute("UPDATE rounds SET status='done' WHERE id=?", (round_obj["id"],))

        # Increment tournament round counter
        new_round_num = round_obj["round_num"] + 1
        await db.execute("UPDATE tournaments SET current_round=? WHERE id=?", (new_round_num, tid))
        await db.commit()

    # Re-fetch tournament state with new round_num committed
    tp = await get_tournament_players(tid)
    tp = [p for p in tp if not p.get("eliminated")]  # eliminated players sit out future rounds
    pair_hist = await get_pair_history(tid)
    last_partners = await get_previous_round_partners(tid)

    if t["mode"] == "fixed":
        # Fixed-pair mode: pair up by adjacent positions, keep them together
        sorted_players = sorted(
            tp, key=lambda x: (x["current_court"] or 999, x["position"])
        )
        courts_out = []
        for ci in range(t["num_courts"]):
            chunk = sorted_players[ci*4:ci*4+4]
            if len(chunk) < 4:
                break
            courts_out.append({
                "court_num": ci+1,
                "team1": [chunk[0], chunk[1]],
                "team2": [chunk[2], chunk[3]],
            })
    else:
        courts_out = assign_courts(tp, t["num_courts"], pair_hist, last_partners, t["pair_balance"])

    # Create the new round + matches
    async with conn() as db:
        cur = await db.execute(
            "INSERT INTO rounds(tournament_id, round_num) VALUES(?,?)",
            (tid, new_round_num),
        )
        new_round_id = cur.lastrowid

        for c in courts_out:
            t1, t2 = c["team1"], c["team2"]
            await db.execute(
                "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4) VALUES(?,?,?,?,?,?)",
                (new_round_id, c["court_num"],
                 t1[0]["player_id"], t1[1]["player_id"], t2[0]["player_id"], t2[1]["player_id"]),
            )
            if t["mode"] == "rotating":
                pa, pb = sorted([t1[0]["player_id"], t1[1]["player_id"]])
                pc, pd = sorted([t2[0]["player_id"], t2[1]["player_id"]])
                await db.execute(
                    """INSERT INTO pair_history(tournament_id, player_a, player_b, last_round, count)
                       VALUES(?,?,?,?,1)
                       ON CONFLICT(tournament_id, player_a, player_b)
                       DO UPDATE SET last_round=excluded.last_round, count=count+1""",
                    (tid, pa, pb, new_round_num),
                )
                await db.execute(
                    """INSERT INTO pair_history(tournament_id, player_a, player_b, last_round, count)
                       VALUES(?,?,?,?,1)
                       ON CONFLICT(tournament_id, player_a, player_b)
                       DO UPDATE SET last_round=excluded.last_round, count=count+1""",
                    (tid, pc, pd, new_round_num),
                )

        await db.commit()

    return {"ok": True, "new_round_num": new_round_num}


async def eliminate_and_advance(tid: int, eliminate_ids: list[int]):
    """KotC "вылет": mark the given players as eliminated, re-seed the remaining
    players by current standing onto a reduced court count, and create the next
    round. Used when a court frees up (e.g. one court only for 90 min) and the
    lowest-court losers drop out for the remaining rounds."""
    from .pairing import assign_courts

    elim = set(int(x) for x in (eliminate_ids or []))
    async with conn() as db:
        cur = await db.execute("SELECT * FROM tournaments WHERE id=?", (tid,))
        t = row_to_dict(await cur.fetchone())
        if not t:
            raise ValueError("Турнир не найден")
        if t["mode"] != "rotating":
            raise ValueError("Выбывание доступно только в King of the Court")

        cur = await db.execute(
            "SELECT * FROM rounds WHERE tournament_id=? AND status='active' ORDER BY round_num DESC LIMIT 1",
            (tid,),
        )
        round_obj = row_to_dict(await cur.fetchone())
        if not round_obj:
            raise ValueError("Нет активного раунда")
        cur = await db.execute(
            "SELECT * FROM matches WHERE round_id=?", (round_obj["id"],))
        matches = rows_to_list(await cur.fetchall())
        if any(m["winner"] is None for m in matches):
            raise ValueError("Сначала внесите все результаты раунда")
        if not elim:
            raise ValueError("Не выбран никто на выбывание")

        # remaining players (not already eliminated, not being eliminated now)
        cur = await db.execute(
            "SELECT player_id, position, current_court FROM tournament_players WHERE tournament_id=? AND eliminated=0",
            (tid,),
        )
        prow = {r["player_id"]: r for r in await cur.fetchall()}
        pos = {pid: r["position"] for pid, r in prow.items()}
        cc = {pid: (r["current_court"] or 999) for pid, r in prow.items()}
        remaining = [pid for pid in pos if pid not in elim]
        if len(remaining) < 4 or len(remaining) % 4 != 0:
            raise ValueError(
                f"После выбывания должно остаться кратно 4 игрока (сейчас {len(remaining)})")
        new_num = len(remaining) // 4
        rn = round_obj["round_num"]

        # Re-seed by the normal KotC ladder: winners move UP a court, losers move
        # DOWN — then drop the eliminated. So court-1 losers go down, bottom-court
        # survivors merge up, and the freed bottom court collapses. (Earlier this
        # kept everyone on their court, which is what Liza saw as "broken".)
        from .pairing import move_players_after_round
        match_dicts = [{
            "court_num": m["court_num"], "winner": m["winner"],
            "team1": [{"player_id": m["p1"]}, {"player_id": m["p2"]}],
            "team2": [{"player_id": m["p3"]}, {"player_id": m["p4"]}],
        } for m in matches]
        moved = move_players_after_round(match_dicts, t["num_courts"])
        remaining.sort(key=lambda pid: (moved.get(pid, cc[pid]), pos[pid]))

        # mark eliminated (with the round, so undo can reverse it)
        for pid in elim:
            await db.execute(
                "UPDATE tournament_players SET eliminated=1, eliminated_round=? WHERE tournament_id=? AND player_id=?",
                (rn, tid, pid))
        # re-seed remaining onto new courts (top of hierarchy → court 1, etc.)
        for i, pid in enumerate(remaining):
            await db.execute(
                "UPDATE tournament_players SET current_court=? WHERE tournament_id=? AND player_id=?",
                (i // 4 + 1, tid, pid))
        await db.execute("UPDATE tournaments SET num_courts=? WHERE id=?", (new_num, tid))
        await db.execute("UPDATE rounds SET status='done' WHERE id=?", (round_obj["id"],))
        new_round_num = round_obj["round_num"] + 1
        await db.execute("UPDATE tournaments SET current_round=? WHERE id=?", (new_round_num, tid))
        await db.commit()

    tp = [p for p in await get_tournament_players(tid) if not p.get("eliminated")]
    pair_hist = await get_pair_history(tid)
    last_partners = await get_previous_round_partners(tid)
    courts_out = assign_courts(tp, new_num, pair_hist, last_partners, t["pair_balance"])

    async with conn() as db:
        cur = await db.execute(
            "INSERT INTO rounds(tournament_id, round_num) VALUES(?,?)", (tid, new_round_num))
        new_round_id = cur.lastrowid
        for c in courts_out:
            t1, t2 = c["team1"], c["team2"]
            await db.execute(
                "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4) VALUES(?,?,?,?,?,?)",
                (new_round_id, c["court_num"],
                 t1[0]["player_id"], t1[1]["player_id"], t2[0]["player_id"], t2[1]["player_id"]))
            pa, pb = sorted([t1[0]["player_id"], t1[1]["player_id"]])
            pc, pd = sorted([t2[0]["player_id"], t2[1]["player_id"]])
            for (a, b) in ((pa, pb), (pc, pd)):
                await db.execute(
                    """INSERT INTO pair_history(tournament_id, player_a, player_b, last_round, count)
                       VALUES(?,?,?,?,1)
                       ON CONFLICT(tournament_id, player_a, player_b)
                       DO UPDATE SET last_round=excluded.last_round, count=count+1""",
                    (tid, a, b, new_round_num))
        await db.commit()

    return {"ok": True, "new_round_num": new_round_num,
            "eliminated": len(elim), "num_courts": new_num}


async def undo_last_round(tid: int):
    """Roll the tournament back to the previous round. Deletes the latest round
    (its matches + pair_history contributions) and re-activates the one before
    it, restoring each player's court to that round's placement. Use when a
    wrong result was entered and the next round was already generated: undo →
    fix the winner in the now-active previous round → advance again to
    regenerate the next round with the corrected standings.

    The latest round's recorded results (if any) are discarded — they'd be
    meaningless once pairings change, so the caller confirms before calling."""
    async with conn() as db:
        await db.execute("BEGIN")
        try:
            cur = await db.execute(
                "SELECT * FROM rounds WHERE tournament_id=? ORDER BY round_num DESC LIMIT 1",
                (tid,),
            )
            latest = await cur.fetchone()
            if not latest:
                raise ValueError("No rounds to undo")
            if latest["round_num"] <= 1:
                raise ValueError("Нельзя откатить первый раунд")

            prev_num = latest["round_num"] - 1
            cur = await db.execute(
                "SELECT * FROM rounds WHERE tournament_id=? AND round_num=?",
                (tid, prev_num),
            )
            prev = await cur.fetchone()
            if not prev:
                raise ValueError("Previous round not found")

            # Drop the latest round entirely.
            await db.execute("DELETE FROM matches WHERE round_id=?", (latest["id"],))
            await db.execute("DELETE FROM rounds WHERE id=?", (latest["id"],))

            # Re-activate the previous round and rewind the tournament pointer.
            # status -> 'active' also un-finishes a tournament if it was ended.
            await db.execute("UPDATE rounds SET status='active' WHERE id=?", (prev["id"],))
            await db.execute(
                "UPDATE tournaments SET current_round=?, status='active' WHERE id=?",
                (prev_num, tid),
            )

            # Restore each player's current_court to their court in the now-active
            # round (where they physically were before the rolled-back round).
            cur = await db.execute(
                "SELECT court_num, p1, p2, p3, p4 FROM matches WHERE round_id=?",
                (prev["id"],),
            )
            for m in await cur.fetchall():
                for pid in (m["p1"], m["p2"], m["p3"], m["p4"]):
                    await db.execute(
                        "UPDATE tournament_players SET current_court=? WHERE tournament_id=? AND player_id=?",
                        (m["court_num"], tid, pid),
                    )

            # If the undone round followed an elimination (players left after the
            # now-active round), reverse it: bring them back and restore courts.
            cur = await db.execute(
                "SELECT COUNT(*) AS c FROM tournament_players WHERE tournament_id=? AND eliminated_round=?",
                (tid, prev_num),
            )
            if (await cur.fetchone())["c"]:
                await db.execute(
                    "UPDATE tournament_players SET eliminated=0, eliminated_round=NULL "
                    "WHERE tournament_id=? AND eliminated_round=?",
                    (tid, prev_num),
                )
                cur = await db.execute(
                    "SELECT COUNT(*) AS c FROM tournament_players WHERE tournament_id=? AND eliminated=0",
                    (tid,),
                )
                active = (await cur.fetchone())["c"]
                await db.execute(
                    "UPDATE tournaments SET num_courts=? WHERE id=?", (max(1, active // 4), tid))

            await _recompute_pair_history(db, tid)
            await _recompute_scores(db, tid)
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    return {"ok": True, "active_round": prev_num}


async def finish_tournament(tid: int):
    """Mark tournament as finished. Doesn't delete data — history endpoints will see it."""
    async with conn() as db:
        await db.execute("UPDATE tournaments SET status='finished' WHERE id=?", (tid,))
        # Also close the active round if any
        await db.execute(
            "UPDATE rounds SET status='done' WHERE tournament_id=? AND status='active'",
            (tid,),
        )
        await db.commit()
    # Win & Get Free Game: the sponsor pays the winners' next game, so the
    # voucher is minted the moment the result is final rather than later by
    # hand. Issuing is idempotent, so finishing twice costs nothing.
    try:
        await fce_issue_vouchers(tid)
    except Exception:
        pass  # a sponsor perk must never block closing a tournament
    return {"ok": True}


async def delete_tournament(tid: int) -> dict:
    """Remove a tournament and everything hanging off it.

    The side tables are discovered from the schema rather than hard-coded, so a
    table added later can't be silently left behind holding orphan rows (dev and
    prod already differ here — `podium_sent` exists only on prod).
    """
    async with conn() as db:
        cur = await db.execute("SELECT name, status FROM tournaments WHERE id=?", (tid,))
        t = await cur.fetchone()
        if not t:
            raise ValueError("Турнир не найден")

        cur = await db.execute(
            """SELECT COUNT(*) AS n FROM matches m JOIN rounds r ON r.id=m.round_id
               WHERE r.tournament_id=? AND m.winner IS NOT NULL""",
            (tid,),
        )
        played = (await cur.fetchone())["n"]

        cur = await db.execute(
            """SELECT m.name FROM sqlite_master m, pragma_table_info(m.name) i
               WHERE m.type='table' AND i.name='tournament_id'"""
        )
        tables = [r["name"] for r in await cur.fetchall()]

        await db.execute("BEGIN")
        try:
            # Matches hang off rounds, not off the tournament directly.
            await db.execute(
                "DELETE FROM matches WHERE round_id IN "
                "(SELECT id FROM rounds WHERE tournament_id=?)",
                (tid,),
            )
            for tbl in tables:
                await db.execute(f"DELETE FROM {tbl} WHERE tournament_id=?", (tid,))
            await db.execute("DELETE FROM tournaments WHERE id=?", (tid,))
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    # Club ELO is derived from match history, so dropping played matches makes
    # every rating downstream of them stale. Recompute is deterministic.
    if played:
        await rebuild_elo()
    return {"ok": True, "name": t["name"], "played": played}


# ─── Player CRUD ───────────────────────────────────────────

VALID_LEVELS = {"A+", "A", "B+", "B", "B-", "C+", "C strong", "Cstrong", "C",
                "C- strong", "C-strong", "C-", "D"}
VALID_SIDES = {"right", "left", "both", "R", "L", "U"}


def _normalize_side(side: str) -> str:
    return {"R": "right", "L": "left", "U": "both"}.get(side, side)


def _normalize_level(level: str) -> str:
    if level == "C-strong":
        return "C- strong"
    if level == "Cstrong":
        return "C strong"
    return level


async def create_player(name: str, level: str, side: str) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("name required")
    level = _normalize_level(level)
    side = _normalize_side(side)
    if level not in VALID_LEVELS:
        raise ValueError(f"invalid level: {level}")
    if side not in {"right", "left", "both"}:
        raise ValueError(f"invalid side: {side}")
    async with conn() as db:
        # Freeze the ELO start-seed at the level the admin picked, exactly like the
        # join path does. Without it elo_seed stays NULL, recompute falls back to the
        # CURRENT level, and a later promote/demote would drag the anchor along.
        cur = await db.execute(
            "INSERT INTO players(name, level, side, verified, elo_seed) VALUES(?,?,?,1,?)",
            (name, level, side, elo_start_value(level)),
        )
        await db.commit()
        pid = cur.lastrowid
    return {"id": pid, "name": name, "level": level, "side": side}


async def update_player(pid: int, name: str, level: str, side: str) -> dict:
    """Admin edit. A manual level set counts as confirming the level (verified=1)
    and triggers an ELO recompute so the change takes effect immediately."""
    level = _normalize_level(level)
    side = _normalize_side(side)
    async with conn() as db:
        await db.execute(
            "UPDATE players SET name=?, side=? WHERE id=?", (name.strip(), side, pid))
        await _apply_level(db, pid, level)
        await recompute_club_elo(db)
        await db.commit()
    return {"id": pid, "name": name, "level": level, "side": side}


async def delete_player(pid: int):
    """Remove a player, refusing with a reason whenever their history makes it
    unsafe. Every refusal must arrive as a message: a bare DELETE used to hit
    a FOREIGN KEY error, which escaped as a 500 without CORS headers and
    reached the admin as an unexplained "Failed to fetch" (Liza, 2026-09-07).
    """
    async with conn() as db:
        cur = await db.execute(
            """SELECT t.name FROM tournament_players tp
               JOIN tournaments t ON t.id=tp.tournament_id
               WHERE tp.player_id=? AND t.status IN ('setup','active') LIMIT 1""",
            (pid,),
        )
        row = await cur.fetchone()
        if row:
            raise ValueError(f"Игрок участвует в идущем турнире «{row['name']}»")

        cur = await db.execute("SELECT COUNT(*) AS n FROM scores WHERE player_id=?", (pid,))
        if (await cur.fetchone())["n"]:
            raise ValueError(
                "У игрока есть результаты сыгранных турниров — удалить нельзя, "
                "иначе история клуба развалится."
            )

        # A match row holds exactly four players, so anyone standing in one
        # can't be removed even when that round was never played. The fix in
        # that case is to delete the abandoned tournament, not the player.
        cur = await db.execute(
            """SELECT t.name FROM matches m
               JOIN rounds r ON r.id=m.round_id
               JOIN tournaments t ON t.id=r.tournament_id
               WHERE ? IN (m.p1, m.p2, m.p3, m.p4) LIMIT 1""",
            (pid,),
        )
        row = await cur.fetchone()
        if row:
            raise ValueError(
                f"Игрок стоит в составе турнира «{row['name']}». "
                "Этот турнир не доигран — удалите сначала его."
            )

        # Nothing played: clear the harmless leftovers a mis-added player
        # collects, then remove them.
        for sql in (
            "DELETE FROM tournament_players WHERE player_id=?",
            "DELETE FROM pair_history WHERE player_a=? OR player_b=?",
            "DELETE FROM player_invites WHERE player_id=?",
            "DELETE FROM elo_history WHERE player_id=?",
            "DELETE FROM cards_sent WHERE player_id=?",
        ):
            await db.execute(sql, (pid, pid) if "player_a" in sql else (pid,))
        try:
            await db.execute("DELETE FROM players WHERE id=?", (pid,))
        except Exception as e:
            await db.rollback()
            # Safety net: a reference we didn't anticipate must still reach the
            # admin as a sentence, never as a 500.
            raise ValueError(f"Не удалось удалить игрока — на него ещё есть ссылки ({e})")
        await db.commit()
    return {"ok": True}


# ─── Team Americano (fixed-pair round-robin) ──────────────

def _round_robin_pairs(n: int) -> list[list[tuple[int, int]]]:
    """Circle-method round-robin over n teams (n even, >= 2). Returns n-1
    rounds, each a list of (teamA_idx, teamB_idx) with 0-based team indices —
    every team meets every other exactly once."""
    if n < 2 or n % 2 != 0:
        raise ValueError("round-robin needs an even number of teams >= 2")
    rot = list(range(1, n))
    rounds = []
    for _ in range(n - 1):
        order = [0] + rot
        rounds.append([(order[i], order[n - 1 - i]) for i in range(n // 2)])
        rot = [rot[-1]] + rot[:-1]  # rotate all but the fixed team 0
    return rounds


def americano_total_rounds(player_count: int) -> int:
    """Number of rounds in a fixed-pair americano with `player_count` players."""
    return max(0, (player_count // 2) - 1)


def _americano_round_courts(ordered_player_ids: list[int], round_num: int) -> list[dict]:
    """Courts for a 1-based round of a fixed-pair americano. Pairs are adjacent
    positions (p[0]&p[1], p[2]&p[3], ...); one match per court. Deterministic
    from the player order, so it can be regenerated on each advance."""
    n_pairs = len(ordered_player_ids) // 2
    schedule = _round_robin_pairs(n_pairs)
    if round_num < 1 or round_num > len(schedule):
        return []
    pairs = [(ordered_player_ids[2 * k], ordered_player_ids[2 * k + 1]) for k in range(n_pairs)]
    out = []
    for ci, (a, b) in enumerate(schedule[round_num - 1]):
        pa, pb = pairs[a], pairs[b]
        out.append({
            "court_num": ci + 1,
            "team1": [{"player_id": pa[0]}, {"player_id": pa[1]}],
            "team2": [{"player_id": pb[0]}, {"player_id": pb[1]}],
        })
    return out


# ─── 8-team groups + playoff (score-based) ────────────────
#
# 16 players = 8 fixed pairs. Pairs 0-3 = group A, 4-7 = group B (by entry
# order). Rounds 1-3: group round-robin (A on courts 1-2, B on courts 3-4).
# Round 4: semis A1-B2 / B1-A2 (courts 1-2) + placement A3-B4 / A4-B3 (3-4).
# Round 5: finals — 1st (c1), 3rd (c2), 5th (c3), 7th (c4) place matches.
# Results are entered as game scores; group order is wins, then game diff.

GROUPS8_ROUNDS = 5
_RR4 = [[(0, 3), (1, 2)], [(0, 2), (3, 1)], [(0, 1), (2, 3)]]  # round-robin of 4


def _groups8_pairs(ordered_player_ids: list[int]) -> list[tuple[int, int]]:
    return [(ordered_player_ids[2 * k], ordered_player_ids[2 * k + 1]) for k in range(8)]


def _court(out, court_num, ta, tb):
    out.append({
        "court_num": court_num,
        "team1": [{"player_id": ta[0]}, {"player_id": ta[1]}],
        "team2": [{"player_id": tb[0]}, {"player_id": tb[1]}],
    })


def _groups8_group_round_courts(ordered_player_ids: list[int], round_num: int) -> list[dict]:
    """Group-stage round (1..3): group A on courts 1-2, group B on courts 3-4."""
    pairs = _groups8_pairs(ordered_player_ids)
    A, B = pairs[0:4], pairs[4:8]
    out = []
    for ci, (a, b) in enumerate(_RR4[round_num - 1]):
        _court(out, ci + 1, A[a], A[b])
    for ci, (a, b) in enumerate(_RR4[round_num - 1]):
        _court(out, ci + 3, B[a], B[b])
    return out


def _winner_loser(m) -> tuple[tuple, tuple]:
    """(winning team, losing team) tuples from a match row with winner set."""
    t1, t2 = (m["p1"], m["p2"]), (m["p3"], m["p4"])
    return (t1, t2) if m["winner"] == 1 else (t2, t1)


async def _groups8_standings(db, tid: int, ordered_player_ids: list[int]):
    """Returns (rankedA, rankedB): each 4 team tuples best-first. Order (Liza
    2026-06-27): wins → head-to-head among teams tied on wins (личные встречи)
    → OVERALL game difference across all group games, losses included → overall
    games-for → entry order. A 3-way cycle is head-to-head-circular and falls
    through to game difference; a 2-way tie is decided by the direct result."""
    pairs = _groups8_pairs(ordered_player_ids)
    A, B = pairs[0:4], pairs[4:8]
    stats = {frozenset(p): {"team": p, "wins": 0, "gf": 0, "ga": 0, "order": i,
                            "beat": set()}
             for i, p in enumerate(pairs)}
    cur = await db.execute(
        """SELECT m.p1, m.p2, m.p3, m.p4, m.winner, m.score1, m.score2
           FROM matches m JOIN rounds r ON r.id=m.round_id
           WHERE r.tournament_id=? AND r.round_num<=3""",
        (tid,),
    )
    for m in await cur.fetchall():
        k1, k2 = frozenset((m["p1"], m["p2"])), frozenset((m["p3"], m["p4"]))
        s1, s2 = (m["score1"] or 0), (m["score2"] or 0)
        if k1 in stats:
            stats[k1]["gf"] += s1; stats[k1]["ga"] += s2
        if k2 in stats:
            stats[k2]["gf"] += s2; stats[k2]["ga"] += s1
        if m["winner"] == 1 and k1 in stats:
            stats[k1]["wins"] += 1
            stats[k1]["beat"].add(k2)
        elif m["winner"] == 2 and k2 in stats:
            stats[k2]["wins"] += 1
            stats[k2]["beat"].add(k1)

    def rank(group):
        items = [stats[frozenset(p)] for p in group]
        for s in items:
            # head-to-head wins among teams tied on total wins (личные встречи):
            # resolves a 2-way tie; a 3-way cycle stays tied → falls to game diff
            tied = [o for o in items if o is not s and o["wins"] == s["wins"]]
            s["h2h"] = sum(1 for o in tied if frozenset(o["team"]) in s["beat"])
        # wins → head-to-head → overall game difference → overall games-for → entry
        items.sort(key=lambda s: (
            -s["wins"], -s["h2h"], -(s["gf"] - s["ga"]), -s["gf"], s["order"]))
        return [s["team"] for s in items]

    return rank(A), rank(B)


def _groups8_semis(rankedA, rankedB) -> list[dict]:
    A1, A2, A3, A4 = rankedA
    B1, B2, B3, B4 = rankedB
    out = []
    _court(out, 1, A1, B2)   # SF1
    _court(out, 2, B1, A2)   # SF2
    _court(out, 3, A3, B4)   # placement semi 1
    _court(out, 4, A4, B3)   # placement semi 2
    return out


async def _groups8_finals(db, tid: int) -> list[dict]:
    """Round 5 from round-4 results: finals & placement deciders."""
    cur = await db.execute(
        """SELECT m.court_num, m.p1, m.p2, m.p3, m.p4, m.winner
           FROM matches m JOIN rounds r ON r.id=m.round_id
           WHERE r.tournament_id=? AND r.round_num=4 ORDER BY m.court_num""",
        (tid,),
    )
    by_court = {m["court_num"]: _winner_loser(m) for m in await cur.fetchall()}
    w1, l1 = by_court[1]; w2, l2 = by_court[2]   # championship semis
    w3, l3 = by_court[3]; w4, l4 = by_court[4]   # placement semis
    out = []
    _court(out, 1, w1, w2)   # 1st place
    _court(out, 2, l1, l2)   # 3rd place
    _court(out, 3, w3, w4)   # 5th place
    cur = await db.execute("SELECT skip_7_8 FROM tournaments WHERE id=?", (tid,))
    skip = bool((await cur.fetchone())["skip_7_8"])
    if not skip:
        _court(out, 4, l3, l4)   # 7th place (skipped when one court is short on time)
    return out


async def _groups8_finish(db, tid: int):
    """Compute final 1st-8th placement from rounds 4-5 and write it into scores
    (points = 9 - place so order is correct, with wins/losses across all rounds)."""
    cur = await db.execute(
        """SELECT m.court_num, m.p1, m.p2, m.p3, m.p4, m.winner
           FROM matches m JOIN rounds r ON r.id=m.round_id
           WHERE r.tournament_id=? AND r.round_num=5 ORDER BY m.court_num""",
        (tid,),
    )
    finals = {m["court_num"]: _winner_loser(m) for m in await cur.fetchall()}
    place_of_team = {}  # frozenset(team) -> place 1..8
    court_to_places = {1: (1, 2), 2: (3, 4), 3: (5, 6), 4: (7, 8)}
    for court, (winp, losep) in court_to_places.items():
        if court in finals:
            w, l = finals[court]
            place_of_team[frozenset(w)] = winp
            place_of_team[frozenset(l)] = losep
        # court 4 (7-8) skipped → those two teams stay unranked (no scores row,
        # so they won't appear in the final leaderboard).

    # Per-player wins/losses across every round.
    cur = await db.execute(
        """SELECT m.p1, m.p2, m.p3, m.p4, m.winner
           FROM matches m JOIN rounds r ON r.id=m.round_id
           WHERE r.tournament_id=? AND m.winner IS NOT NULL""",
        (tid,),
    )
    wl = {}  # player_id -> [wins, losses]
    for m in await cur.fetchall():
        win = (m["p1"], m["p2"]) if m["winner"] == 1 else (m["p3"], m["p4"])
        los = (m["p3"], m["p4"]) if m["winner"] == 1 else (m["p1"], m["p2"])
        for p in win:
            wl.setdefault(p, [0, 0])[0] += 1
        for p in los:
            wl.setdefault(p, [0, 0])[1] += 1

    await db.execute("DELETE FROM scores WHERE tournament_id=?", (tid,))
    for team_key, place in place_of_team.items():
        for pid in team_key:
            w, l = wl.get(pid, [0, 0])
            await db.execute(
                "INSERT INTO scores(tournament_id, player_id, points, wins, losses) VALUES(?,?,?,?,?)",
                (tid, pid, 9 - place, w, l),
            )
    await db.execute("UPDATE tournaments SET status='finished' WHERE id=?", (tid,))


# ─── Tournament create ────────────────────────────────────

async def _seeding_strength(player_ids: list[int]) -> dict[int, float]:
    """Playing strength per player for the smart round-1 seed.

    ELO where we have it (it is earned from results and separates players
    inside one level, which matters because most of the club is C and C+),
    the level's ELO value otherwise — a newcomer with no ELO still seeds at
    their declared level rather than at zero. Both live on the same scale
    (ELO_SCALE), so they are directly comparable.
    """
    if not player_ids:
        return {}
    qmarks = ",".join("?" * len(player_ids))
    async with conn() as db:
        cur = await db.execute(
            f"SELECT id, level, elo FROM players WHERE id IN ({qmarks})",
            tuple(player_ids))
        rows = await cur.fetchall()
    return {r["id"]: (r["elo"] if r["elo"] is not None else elo_level_value(r["level"]))
            for r in rows}



async def create_tournament(
    name: str,
    num_courts: int,
    mode: str,
    initial_order: str,
    initial_points: int,
    start_round: int,
    court_points: dict[int, int],
    player_ids: list[int],
    court_labels: dict[int, str] | None = None,
    skip_7_8: bool = False,
    pair_balance: str = "court",
) -> dict:
    """Create a new tournament with players, generate round 1, and activate it.

    `court_labels` optionally maps court_num -> display label (e.g. the real
    club court number). Internal court_num still drives ranking/movement."""
    from .pairing import assign_courts
    import random

    if mode not in ("rotating", "fixed", "americano", "groups8", *_MEXICANO_MODES):
        raise ValueError(f"unknown mode: {mode}")
    if pair_balance not in ("court", "pair"):
        raise ValueError("pair_balance must be 'court' or 'pair'")
    if initial_order not in ("keep", "random", "smart"):
        raise ValueError("initial_order must be 'keep', 'random' or 'smart'")
    if len(player_ids) % 4 != 0:
        raise ValueError("player count must be divisible by 4")

    if mode == "groups8":
        # 8 fixed pairs (16 players), 4 courts, score-based. Points are derived
        # from final placement on finish, so court points don't apply.
        if len(player_ids) != 16:
            raise ValueError("Турнир на 8 команд: нужно ровно 16 игроков (8 пар)")
        num_courts = 4
        court_points = {}
        initial_points = 1
        start_round = 10 ** 9
    elif mode in _MEXICANO_MODES:
        # Points are the rallies won, so court points don't apply either.
        num_courts = len(player_ids) // 4
        court_points = {}
        initial_points = 1
        start_round = 10 ** 9
        if len(player_ids) < (4 if mode == "mexicano" else 8):
            raise ValueError("Мало игроков для мексикано")
    elif mode == "americano":
        # Fixed-pair round-robin: pairs = players/2 (even), one match per court
        # each round, every pair meets every other once. Always 1 point per win,
        # so court points / start_round don't apply.
        num_courts = len(player_ids) // 4
        court_points = {}
        initial_points = 1
        start_round = 10 ** 9
        if num_courts < 1:
            raise ValueError("Need at least 4 players (2 pairs) for americano")
    else:
        if num_courts < 1 or num_courts > 8:
            raise ValueError("num_courts out of range")
        if len(player_ids) // 4 < num_courts:
            raise ValueError("Not enough players for the requested number of courts")

    # Apply ordering
    ordered = list(player_ids)
    if initial_order == "smart":
        # Seed by playing strength, strongest first, so court 1 gets the
        # strongest four (Roman, 2026-09-06). This order also becomes each
        # player's position and starting court, which is what rounds 2+ read.
        strength = await _seeding_strength(ordered)
        if mode in ("rotating", "mexicano"):
            ordered.sort(key=lambda pid: -strength[pid])
        else:
            # Fixed-pair modes: partners sit at adjacent positions and must stay
            # together, so rank whole pairs by their combined strength.
            pairs = [ordered[i:i + 2] for i in range(0, len(ordered) - len(ordered) % 2, 2)]
            rest = ordered[len(pairs) * 2:]
            pairs.sort(key=lambda pr: -sum(strength[p] for p in pr))
            if mode == "groups8":
                # Groups A (pairs 0-3) and B (4-7) come straight off this order,
                # so seeding them strongest-first would stack every strong pair
                # into A. Snake instead — A takes seeds 1,4,5,8 and B 2,3,6,7 —
                # so the two groups are of comparable strength.
                pairs = [pairs[i] for i in (0, 3, 4, 7, 1, 2, 5, 6)]
            ordered = [p for pr in pairs for p in pr] + rest
    elif initial_order == "random":
        if mode in ("rotating", "mexicano"):
            # KotC — individual seeding, shuffle players.
            random.shuffle(ordered)
        else:
            # Fixed-pair modes (fixed/americano/groups8): pairs are adjacent
            # positions and are FIXED. Shuffle whole pairs (keep partners
            # together) so they're randomly spread across groups/courts.
            pairs = [ordered[i:i + 2] for i in range(0, len(ordered) - len(ordered) % 2, 2)]
            random.shuffle(pairs)
            rest = ordered[len(pairs) * 2:]  # odd leftover (not expected here)
            ordered = [p for pr in pairs for p in pr] + rest

    async with conn() as db:
        await db.execute("BEGIN")
        try:
            cur = await db.execute(
                """INSERT INTO tournaments(name, num_courts, mode, initial_order, initial_points, start_round, status, current_round, skip_7_8, pair_balance)
                   VALUES(?,?,?,?,?,?,'active',1,?,?)""",
                (name.strip(), num_courts, mode, initial_order, initial_points, start_round,
                 1 if skip_7_8 else 0, pair_balance),
            )
            tid = cur.lastrowid

            # tournament_players
            for pos, pid in enumerate(ordered, start=1):
                court = ((pos - 1) // 4) + 1  # initial court by position
                if court > num_courts:
                    court = num_courts
                await db.execute(
                    "INSERT INTO tournament_players(tournament_id, player_id, position, current_court) VALUES(?,?,?,?)",
                    (tid, pid, pos, court),
                )

            # court points (+ optional display labels). Iterate over the actual
            # courts (1..num_courts) so labels are stored even for derived modes
            # (groups8/americano) where court_points is empty.
            labels = court_labels or {}
            for cn in range(1, num_courts + 1):
                pts = court_points.get(cn, 0)
                raw = labels.get(cn) if isinstance(labels, dict) else None
                label = (str(raw).strip() or None) if raw is not None else None
                # Don't store a label that's just the court's own number — the UI
                # falls back to court_num anyway, keeps data clean.
                if label == str(cn):
                    label = None
                if pts == 0 and label is None:
                    continue  # nothing to store for this court
                await db.execute(
                    "INSERT INTO court_points(tournament_id, court_num, points, label) VALUES(?,?,?,?)",
                    (tid, cn, pts, label),
                )

            # round 1
            cur = await db.execute(
                "INSERT INTO rounds(tournament_id, round_num) VALUES(?,1)", (tid,)
            )
            r1_id = cur.lastrowid

            await db.commit()
        except Exception:
            await db.rollback()
            raise

    # Build round-1 matches outside the transaction (assign_courts reads players)
    tp = await get_tournament_players(tid)
    if mode == "groups8":
        ordered_ids = [p["player_id"] for p in sorted(tp, key=lambda x: x["position"])]
        courts_out = _groups8_group_round_courts(ordered_ids, 1)
    elif mode == "americano":
        ordered_ids = [p["player_id"] for p in sorted(tp, key=lambda x: x["position"])]
        courts_out = _americano_round_courts(ordered_ids, 1)
    elif mode == "mexicano_fixed" or (mode == "mexicano" and initial_order != "keep"):
        courts_out = await _mexicano_round_courts(tid, mode, seeded=True)
    elif mode == "fixed":
        sorted_players = sorted(tp, key=lambda x: (x["current_court"] or 999, x["position"]))
        courts_out = []
        for ci in range(num_courts):
            chunk = sorted_players[ci*4:ci*4+4]
            if len(chunk) < 4:
                break
            courts_out.append({
                "court_num": ci + 1,
                "team1": [chunk[0], chunk[1]],
                "team2": [chunk[2], chunk[3]],
            })
    elif initial_order == "keep":
        # "By Entry": court members AND pairs strictly by entry order
        # (court1 = entries 1-4 as 1+2 vs 3+4, etc.). Balancing kicks in only
        # from round 2 onward via the KotC movement.
        sorted_players = sorted(tp, key=lambda x: (x["current_court"] or 999, x["position"]))
        courts_out = []
        for ci in range(num_courts):
            chunk = sorted_players[ci * 4:ci * 4 + 4]
            if len(chunk) < 4:
                break
            courts_out.append({
                "court_num": ci + 1,
                "team1": [chunk[0], chunk[1]],
                "team2": [chunk[2], chunk[3]],
            })
    else:
        courts_out = assign_courts(tp, num_courts, {}, None, pair_balance)

    async with conn() as db:
        for c in courts_out:
            t1, t2 = c["team1"], c["team2"]
            await db.execute(
                "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4) VALUES(?,?,?,?,?,?)",
                (r1_id, c["court_num"],
                 t1[0]["player_id"], t1[1]["player_id"], t2[0]["player_id"], t2[1]["player_id"]),
            )
            if mode == "rotating":
                pa, pb = sorted([t1[0]["player_id"], t1[1]["player_id"]])
                pc, pd = sorted([t2[0]["player_id"], t2[1]["player_id"]])
                for (a, b) in ((pa, pb), (pc, pd)):
                    await db.execute(
                        """INSERT INTO pair_history(tournament_id, player_a, player_b, last_round, count)
                           VALUES(?,?,?,1,1)
                           ON CONFLICT(tournament_id, player_a, player_b)
                           DO UPDATE SET last_round=excluded.last_round, count=count+1""",
                        (tid, a, b),
                    )
        await db.commit()

    return {"ok": True, "tournament_id": tid}


# ─── Share text ────────────────────────────────────────────

async def get_share_text(tid: int) -> str:
    """Build a forwardable text for sharing into a Telegram chat.

    For active tournaments — schedule of the current round (who plays whom).
    For finished tournaments — final standings table with medals. This is
    what the Mini App's "Share as text" button on the Finished screen wants;
    previously this endpoint always returned schedule which was wrong.
    """
    t = await get_tournament(tid)
    if not t:
        return "No tournament"
    if t.get("status") == "finished":
        return await _share_text_standings(t)
    return await _share_text_schedule(t)


async def _share_text_schedule(t: dict) -> str:
    """Schedule of the current (or last) round."""
    tid = t["id"]
    round_obj = await get_current_round(tid)
    target_round = round_obj
    if not target_round:
        rounds = await get_tournament_rounds(tid)
        target_round = rounds[-1] if rounds else None
    if not target_round:
        return f"📋 {t['name']}\nNo rounds yet."
    matches = await get_round_matches(target_round["id"])
    lines = [
        f"📋 Расписание · Раунд {target_round['round_num']}",
        f"*{t['name']}*",
        "",
    ]
    for m in matches:
        n1 = " & ".join(p["name"] for p in m["team1"])
        n2 = " & ".join(p["name"] for p in m["team2"])
        l1 = "/".join(p["level"] for p in m["team1"])
        l2 = "/".join(p["level"] for p in m["team2"])
        lines.append(f"🏟 КОРТ {m.get('court_label') or m['court_num']}")
        lines.append(f"  {n1}  ({l1})")
        lines.append(f"  vs")
        lines.append(f"  {n2}  ({l2})")
        if m["winner"] == 0:
            lines.append(f"  = {m['score1']}:{m['score2']}")
        elif m["winner"]:
            w = "TEAM 1" if m["winner"] == 1 else "TEAM 2"
            lines.append(f"  ✓ {w} won")
        lines.append("")
    return "\n".join(lines)




async def _ranked_standings(t: dict) -> list[dict]:
    """Final standings, dense-ranked by (points, wins) so ties share a place.

    Mirrors the Tournament Detail screen. Shared by the share-text table and
    the podium image, so the two can't drift apart.
    """
    tid = t["id"]
    if t.get("mode") in _PAIR_MODES:
        rows = await get_pair_leaderboard(tid)
        formatted = [
            {
                "name": f"{r['name_a']} & {r['name_b']}",
                "player_ids": [r["pid_a"], r["pid_b"]],
                "points": r["points"], "wins": r["wins"], "losses": r["losses"],
            }
            for r in rows
        ]
    else:
        rows = await get_leaderboard(tid)
        formatted = [
            {
                "name": r["name"],
                "player_ids": [r["player_id"]],
                "points": r["points"], "wins": r["wins"], "losses": r["losses"],
            }
            for r in rows
        ]

    last_pts: int | None = None
    last_wins: int | None = None
    place = 0
    for r in formatted:
        if r["points"] != last_pts or r["wins"] != last_wins:
            place += 1
            last_pts = r["points"]
            last_wins = r["wins"]
        r["place"] = place
    return formatted


async def get_round_schedule(tid: int, round_num: int) -> dict | None:
    """Who plays where in a given round — the payload behind the schedule
    image and the per-player "you are on court N" notification."""
    t = await get_tournament(tid)
    if not t:
        return None
    async with conn() as db:
        cur = await db.execute(
            "SELECT id FROM rounds WHERE tournament_id=? AND round_num=?", (tid, round_num))
        row = await cur.fetchone()
    if not row:
        return None
    courts = []
    for m in await get_round_matches(row["id"]):
        courts.append({
            "court_num": m["court_num"],
            "court_label": m["court_label"] or str(m["court_num"]),
            "team1": [{"player_id": p["player_id"], "name": p["name"], "level": p["level"]}
                      for p in m["team1"]],
            "team2": [{"player_id": p["player_id"], "name": p["name"], "level": p["level"]}
                      for p in m["team2"]],
        })
    return {"tournament": t["name"], "round_num": round_num, "courts": courts}


async def _ensure_round_notify_sent(db):
    await db.execute(
        """CREATE TABLE IF NOT EXISTS round_notify_sent (
               tournament_id INTEGER NOT NULL,
               round_num     INTEGER NOT NULL,
               player_id     INTEGER NOT NULL,
               sent_at       TEXT NOT NULL DEFAULT (datetime('now')),
               PRIMARY KEY (tournament_id, round_num, player_id)
           )""")


async def get_round_notified_player_ids(tid: int, round_num: int) -> set:
    async with conn() as db:
        await _ensure_round_notify_sent(db)
        cur = await db.execute(
            "SELECT player_id FROM round_notify_sent WHERE tournament_id=? AND round_num=?",
            (tid, round_num))
        return {r["player_id"] for r in await cur.fetchall()}


async def mark_round_notified(tid: int, round_num: int, player_id: int):
    async with conn() as db:
        await _ensure_round_notify_sent(db)
        await db.execute(
            "INSERT OR IGNORE INTO round_notify_sent (tournament_id, round_num, player_id) "
            "VALUES (?,?,?)", (tid, round_num, player_id))
        await db.commit()


async def get_round_recipients(tid: int, round_num: int) -> list[dict]:
    """Linked players taking part in this round, with the language to write in."""
    sched = await get_round_schedule(tid, round_num)
    if not sched:
        return []
    ids = [p["player_id"] for c in sched["courts"] for p in c["team1"] + c["team2"]]
    if not ids:
        return []
    qmarks = ",".join("?" * len(ids))
    async with conn() as db:
        cur = await db.execute(
            f"SELECT id, name, telegram_id, lang FROM players "
            f"WHERE id IN ({qmarks}) AND telegram_id IS NOT NULL", tuple(ids))
        rows = await cur.fetchall()
    return [{"player_id": r["id"], "name": r["name"],
             "telegram_id": r["telegram_id"], "lang": r["lang"]} for r in rows]


async def get_tournament_podium(tid: int, max_place: int = 3) -> dict | None:
    """Winners of a finished tournament — the payload behind the podium image."""
    t = await get_tournament(tid)
    if not t:
        return None
    rows = await _ranked_standings(t)
    cr = str(t.get("created_at") or "")
    return {
        "tournament": t["name"],
        "date": f"{cr[8:10]}.{cr[5:7]}" if len(cr) >= 10 else cr,
        "rows": [{"place": r["place"], "name": r["name"]}
                 for r in rows if r["place"] <= max_place],
    }


async def _share_text_standings(t: dict) -> str:
    """Final standings with medals — used when sharing a finished tournament."""
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [
        f"🏆 *{t['name']}* — итоги",
        "",
    ]
    for r in await _ranked_standings(t):
        prefix = medals.get(r["place"], f"{r['place']}.")
        lines.append(
            f"{prefix} {r['name']} — {r['points']} pts  (W{r['wins']} L{r['losses']})"
        )
    return "\n".join(lines)


# ─── Phase 4 — post-tournament cards (data) ──────────────────────────────

async def get_tournament_cards(tid: int):
    """Per-player card payload for a finished tournament: dense place, medal,
    partner (fixed mode), W/L line, recipient identity. Used by the send flow."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, mode, created_at, status FROM tournaments WHERE id=?", (tid,))
        t = row_to_dict(await cur.fetchone())
        if not t:
            return None
        cur = await db.execute(
            """SELECT s.player_id AS pid, s.points, s.wins, s.losses,
                      p.name, p.telegram_id, p.photo_url, p.lang
               FROM scores s JOIN players p ON p.id=s.player_id
               WHERE s.tournament_id=?""", (tid,))
        rows = rows_to_list(await cur.fetchall())
        cur = await db.execute(
            "SELECT player_id, position FROM tournament_players WHERE tournament_id=?", (tid,))
        pos = {r["player_id"]: r["position"] for r in await cur.fetchall()}

    names = {r["pid"]: r["name"] for r in rows}
    by_pos = {p: pid for pid, p in pos.items()}
    distinct = sorted({(r["points"], r["wins"]) for r in rows}, reverse=True)
    rank = {k: i + 1 for i, k in enumerate(distinct)}

    cr = str(t["created_at"])
    date = f"{cr[8:10]}.{cr[5:7]}" if len(cr) >= 10 else cr  # dd.mm

    cards = []
    for r in rows:
        place = rank[(r["points"], r["wins"])]
        partner = None
        if t["mode"] in ("fixed", "mexicano_fixed"):
            mp = pos.get(r["pid"])
            if mp:
                pp = mp + 1 if mp % 2 == 1 else mp - 1
                partner = names.get(by_pos.get(pp))
        initials = "".join(w[0] for w in r["name"].split()[:2]).upper() or "?"
        cards.append({
            "player_id": r["pid"], "name": r["name"], "telegram_id": r["telegram_id"],
            "photo_url": r["photo_url"], "initials": initials,
            "place": place, "medal": place if place in (1, 2, 3) else None,
            "partner": partner, "wins": r["wins"], "losses": r["losses"],
            "lang": "en" if (r["lang"] or "ru") == "en" else "ru",
            "tournament": t["name"], "date": date,
        })
    cards.sort(key=lambda c: c["place"])
    linked = [c for c in cards if c["telegram_id"]]
    return {"tournament": t, "cards": cards,
            "linked_count": len(linked), "total_count": len(cards)}


# A card is sent at most once per (tournament, player). The send endpoint is a
# plain admin POST with no idempotency of its own, so pressing "Send" twice used
# to DM every linked player twice. This table is the dedup ledger.
async def _ensure_cards_sent(db):
    await db.execute(
        """CREATE TABLE IF NOT EXISTS cards_sent (
               tournament_id INTEGER NOT NULL,
               player_id     INTEGER NOT NULL,
               sent_at       TEXT NOT NULL DEFAULT (datetime('now')),
               PRIMARY KEY (tournament_id, player_id)
           )""")


async def _ensure_podium_sent(db):
    await db.execute(
        """CREATE TABLE IF NOT EXISTS podium_sent (
               tournament_id INTEGER NOT NULL,
               player_id     INTEGER NOT NULL,
               sent_at       TEXT NOT NULL DEFAULT (datetime('now')),
               PRIMARY KEY (tournament_id, player_id)
           )""")


async def get_podium_sent_player_ids(tid: int) -> set:
    """Player ids that already got the tournament podium image. Tracked apart
    from cards_sent so a re-press retries only what actually failed."""
    async with conn() as db:
        await _ensure_podium_sent(db)
        cur = await db.execute(
            "SELECT player_id FROM podium_sent WHERE tournament_id=?", (tid,))
        return {r["player_id"] for r in await cur.fetchall()}


async def mark_podium_sent(tid: int, player_id: int):
    async with conn() as db:
        await _ensure_podium_sent(db)
        await db.execute(
            "INSERT OR IGNORE INTO podium_sent (tournament_id, player_id) VALUES (?,?)",
            (tid, player_id))
        await db.commit()


async def get_sent_card_player_ids(tid: int) -> set:
    """Player ids that already received a card for this tournament."""
    async with conn() as db:
        await _ensure_cards_sent(db)
        cur = await db.execute(
            "SELECT player_id FROM cards_sent WHERE tournament_id=?", (tid,))
        return {r["player_id"] for r in await cur.fetchall()}


async def mark_card_sent(tid: int, player_id: int):
    """Record a successful send so re-pressing 'Send' skips this player."""
    async with conn() as db:
        await _ensure_cards_sent(db)
        await db.execute(
            "INSERT OR IGNORE INTO cards_sent (tournament_id, player_id) VALUES (?,?)",
            (tid, player_id))
        await db.commit()


# ─── ELO rating (live, per Liza spec) ────────────────────────────────────
# Start = numeric value of the player's level; floor = "level − 1 step"; the
# expected result comes from the ELO gap between the two teams; games with a
# rating_excluded player (the coach) and casual games are ignored. Constants are
# tunable — being calibrated with Liza on dev.
# "C strong" sits between C and C+, and everything from C+ up moves half a
# step higher, so the climb out of C costs twice what it did (Liza, 2026-11-30).
ELO_SCALE = {"D": 1.0, "D+": 1.5, "D+strong": 2.0, "D+ strong": 2.0, "C-": 2.5,
             "C-strong": 3.0, "C- strong": 3.0, "C": 3.5, "C strong": 4.0,
             "Cstrong": 4.0, "C+": 5.0, "B-": 6.0, "B": 7.0, "B+": 8.5,
             "A": 10.0, "A+": 12.0}
_ELO_STEPS = sorted(set(ELO_SCALE.values()))
ELO_S = 1.0           # logistic scale: one level step (0.5) ≈ 76% expected.
                      # Lowered from 1.5 so who you beat matters more: a win
                      # over a level-stronger pair is now worth 3.2x one over a
                      # level-weaker pair, where it used to be 2.2x.
# Per-match step. Raised from 0.05 when the score term was corrected: both
# fixes shrink how far a single match can move a rating, and with 97% of the
# club's history holding no score, the whole ladder compressed — the top lost
# 0.25–0.45 and the spread the strong players had earned simply dissolved.
# 0.09 puts the club back roughly where it stood (average move 0.024 instead
# of 0.053) while keeping the corrected direction, so winning six of eight
# pays properly again (Roman, 2026-11-26).
ELO_K = 0.09
# A win must always move the rating up. Counting games played makes that false
# on its own — beat a much weaker pair 6:2 and you fall short of what the
# formula expected, so the rating drops. That happened on 18% of wins in the
# backtest, which is exactly the "я выиграл, а рейтинг упал" complaint waiting
# to happen (Roman, 2026-11-30). The winner's delta is floored here instead,
# symmetrically, so the exchange still nets to zero.
ELO_WIN_FLOOR = 0.001
# Share of games, not probability of winning. Those are different quantities
# and the engine was comparing one against the other: a pair that wins 72% of
# its MATCHES takes only 57% of its GAMES, so the match-odds curve demanded of
# a favourite a scoreline nobody produces and read every normal win as an
# underperformance. Measured over the club's first 142 scored matches:
#
#   gap in pair strength   games actually taken   match-odds curve expected
#   equal                          0.48                    0.51
#   +0.25…0.6                      0.57                    0.72
#   +0.6…1.0                       0.77                    0.84
#   above +1.0                     0.85                    0.93
#
# Hence a second, flatter scale for the score term (Roman, 2026-11-26). 142
# matches fix the direction, not the constant — recheck once there are
# thousands.
ELO_S_GAMES = 2.0
# What a match with no score is worth. Treating it as 1.0 : 0.0 says every win
# was a whitewash; across those same matches the winner took 0.724 of games on
# average and only one win in five was a rout. Using the real average also
# keeps the years before scores were entered on the same footing as the days
# after, so a player's chart has no seam at the date we switched it on.
ELO_NOSCORE_SHARE = 0.724
# Ceiling on what a single match can move a rating. Stretching the upper levels
# made rare wins over a much higher-labelled pair pay far more than before,
# which both re-inflated the player Liza wanted held back and let the leader
# pull away from the field. Beating a coach and beating a C+ are worth the same
# now (Liza, 2026-11-30). 0 disables it.
ELO_WIN_CAP = 0.0255
# Both are counted in TOURNAMENTS, not games (Liza, 2026-09-09): a tournament is
# usually ~7 rounds, so a games threshold of 6 was satisfied by a single
# evening. One row per (player, tournament) lands in elo_history, so that table
# is the count.
#
# How many before the club table gives a player a place. Raised from 3 for
# everyone, not only for newcomers (Liza, 2026-12-24).
ELO_VALID_TOURNAMENTS = 10
# How many before the admin is asked whether the level was right. Stays at 3 on
# purpose: a level typed wrong should not wait ten tournaments to be noticed,
# and until this check is settled the level still moves the rating's anchor —
# stretching that to ten would let a promotion hand out unearned rating.
ELO_CAL_TOURNAMENTS = 3
# No finished tournament for this long and a player leaves the club table. The
# rating is kept, and the first tournament back returns them (Liza, 2026-12-24).
ELO_INACTIVE_AFTER = "-3 months"
# Whoever wins a tournament never leaves the evening with less than this.
# Rating measures play against expectation, not placement, so a strong pair
# could win on points and still lose rating — Roman won 03.12 and dropped
# 0.006, one 2:4 loss to a pair half a level weaker outweighing five narrow
# wins. It happened on 9 of 186 winning evenings. A podium bonus was modelled
# and rejected: paid on every podium, it went to the same strong players week
# after week, widened the gap between the leader and the middle of the club
# from 1.65 to as much as 1.89, and still left winners in the red. This floor
# touches only the evenings that need it (Roman, 2026-12-03).
ELO_WINNER_FLOOR = 0.01


def _rally_to_games(share: float) -> float:
    """The share of GAMES a pair would take if it won this share of rallies.

    Mexicano is scored in rallies and everything else in games, and the two are
    not the same quantity: 14:10 is a comfortable win but only 58% of the
    points, which read as games would be a near-draw and leave favourites short
    of expectation every time. This is the standard probability of winning a
    game (with advantage) given the probability of winning a rally: 14:10 → 70%.
    """
    p, q = share, 1 - share
    if p <= 0 or q <= 0:
        return float(p > 0)
    return p ** 4 * (1 + 4 * q + 10 * q * q) + 20 * p ** 5 * q ** 3 / (1 - 2 * p * q)


def elo_level_value(level: str) -> float:
    return ELO_SCALE.get((level or "C").strip(), 3.5)


# Where a player is PUT when a level is first written on them, as opposed to
# what the level is worth on the ladder. The two used to be the same number.
# They came apart when the ladder was stretched: C+ moved from 4.0 to 5.0, but
# the club's existing C+ were left on 4.0 anchors, so a newly entered C+ would
# start a full level above people with three hundred matches behind them —
# Denis Korolev reached 4.909 off six games while Roman Erm sat at 4.893 off
# 306. Liza's rule: "записали как C+ — стартует с 4.00 и подтверждает свой
# рейтинг" (2026-11-25). Only C+ is affected; C and below never moved, and
# nobody in the club is at B or above, so those are left on the ladder value
# and should be revisited the first time someone is actually entered there.
ELO_START = {**ELO_SCALE, "C+": 4.0}


def elo_start_value(level: str) -> float:
    return ELO_START.get((level or "C").strip(), 3.5)


def elo_floor(value: float) -> float:
    below = [v for v in _ELO_STEPS if v < value]
    return max(below) if below else value


# Canonical level bands (name, threshold ELO). A player is "at" a level once
# their ELO reaches its threshold — C+ needs 4.0, C needs 3.5, etc. (Liza 2026-07-07).
_ELO_BANDS = [("D", 1.0), ("D+", 1.5), ("D+strong", 2.0), ("C-", 2.5),
              ("C-strong", 3.0), ("C", 3.5), ("C strong", 4.0), ("C+", 5.0),
              ("B-", 6.0), ("B", 7.0), ("B+", 8.5), ("A", 10.0), ("A+", 12.0)]


def elo_to_level(value: float) -> str:
    """The level band a player is IN: the highest level whose threshold the ELO
    has reached (NOT the nearest). 3.76 → C (C+ needs 4.0)."""
    name = _ELO_BANDS[0][0]
    for lvl, thr in _ELO_BANDS:
        if value >= thr - 1e-9:
            name = lvl
    return name


async def recompute_club_elo(db):
    """Deterministic full recompute of every player's ELO from match history.
    Writes players.elo/verified and per-tournament elo_history. Runs inside the
    caller's transaction (no commit here)."""
    cur = await db.execute(
        "SELECT id, level, rating_excluded, elo_seed, elo_min FROM players")
    prow = {r["id"]: r for r in await cur.fetchall()}
    # start from the FROZEN seed (set at creation, not the current level) so that
    # changing a player's level relabels them without re-inflating their earned
    # ELO. Floor still follows the current level. (Liza 2026-07-08.)
    # players.elo_min is an optional personal floor set by an admin — it lifts the
    # level floor for that one player and never lowers it. (Liza 2026-08-31.)
    flr = {pid: max(elo_floor(elo_level_value(p["level"])),
                    p["elo_min"] if p["elo_min"] is not None else float("-inf"))
           for pid, p in prow.items()}
    elo = {pid: max(p["elo_seed"] if p["elo_seed"] is not None else elo_level_value(p["level"]),
                    flr[pid])
           for pid, p in prow.items()}
    # A coach is rating-neutral, not invisible: his own number never moves, so
    # it is simply his level — no history to earn it from.
    for pid, p in prow.items():
        if p["rating_excluded"]:
            elo[pid] = elo_level_value(p["level"])
    games = {pid: 0 for pid in prow}
    excluded = {pid for pid, p in prow.items() if p["rating_excluded"]}

    cur = await db.execute(
        """SELECT m.p1, m.p2, m.p3, m.p4, m.winner, m.score1, m.score2, t.id AS tid, t.mode
           FROM matches m JOIN rounds r ON r.id=m.round_id
           JOIN tournaments t ON t.id=r.tournament_id
           WHERE t.status='finished' AND m.winner IS NOT NULL AND t.mode!='casual'
           ORDER BY t.created_at, t.id, r.round_num, m.court_num""")
    rows = await cur.fetchall()

    hist = []           # (pid, tid, elo_before_tournament, elo_after, games_after)
    # Winners of each tournament: everyone tied on the best (points, wins),
    # the same dense ranking the app shows — both partners in a pair format.
    cur = await db.execute("SELECT tournament_id, player_id, points, wins FROM scores")
    srows = await cur.fetchall()
    best = {}
    for r in srows:
        key = (r["points"] or 0, r["wins"] or 0)
        if key > best.get(r["tournament_id"], (-1, -1)):
            best[r["tournament_id"]] = key
    winners = {}
    for r in srows:
        if (r["points"] or 0, r["wins"] or 0) == best.get(r["tournament_id"]):
            winners.setdefault(r["tournament_id"], set()).add(r["player_id"])

    cur_tid = {}        # pid -> tournament currently accumulating
    start_elo = {}      # pid -> elo at the start of that tournament

    def touch(pid, tid):
        if cur_tid.get(pid) != tid:
            if pid in cur_tid:
                hist.append((pid, cur_tid[pid], start_elo[pid], elo[pid], games[pid]))
            cur_tid[pid] = tid
            start_elo[pid] = elo[pid]

    def settle(tid):
        # Tournaments are processed one after another, so when the next one
        # begins this one is complete and its winners are known.
        for pid in winners.get(tid, ()):
            if pid in excluded or cur_tid.get(pid) != tid:
                continue
            if elo[pid] - start_elo[pid] < ELO_WINNER_FLOOR:
                elo[pid] = start_elo[pid] + ELO_WINNER_FLOOR

    prev_tid = None
    for m in rows:
        if prev_tid is not None and m["tid"] != prev_tid:
            settle(prev_tid)
        prev_tid = m["tid"]
        ids = [m["p1"], m["p2"], m["p3"], m["p4"]]
        # A match with a coach on court used to be thrown away whole, which
        # also erased it for the other three players. For the top of the club
        # that was a third of their record (Andy: 109 of 323). The coach is
        # counted as an opponent of known strength instead — he moves nobody's
        # rating but his own stays put (Roman, 2026-11-30).
        tid = m["tid"]
        for pid in ids:
            if pid not in excluded:
                touch(pid, tid)
        A = [m["p1"], m["p2"]]; B = [m["p3"], m["p4"]]
        ea = (elo[A[0]] + elo[A[1]]) / 2
        eb = (elo[B[0]] + elo[B[1]]) / 2
        # Both sides of the comparison are shares of games, never a mix of a
        # share and a win probability — see ELO_S_GAMES.
        exp_a = 1 / (1 + 10 ** ((eb - ea) / ELO_S_GAMES))
        s1, s2 = m["score1"], m["score2"]
        if s1 is not None and s2 is not None and (s1 + s2) > 0:
            act_a = s1 / (s1 + s2)
            if m["mode"] in _MEXICANO_MODES:
                act_a = _rally_to_games(act_a)
        else:
            act_a = (ELO_NOSCORE_SHARE if m["winner"] == 1
                     else 1.0 - ELO_NOSCORE_SHARE)
        d = ELO_K * (act_a - exp_a)
        if ELO_WIN_CAP:
            d = max(-ELO_WIN_CAP, min(ELO_WIN_CAP, d))
        # A win always pays. Without this, counting games makes a comfortable
        # win over a much weaker pair read as an underperformance and the
        # rating falls (see ELO_WIN_FLOOR).
        if m["winner"] == 1 and d < ELO_WIN_FLOOR:
            d = ELO_WIN_FLOOR
        elif m["winner"] == 2 and -d < ELO_WIN_FLOOR:
            d = -ELO_WIN_FLOOR
        for pid in A:
            if pid in excluded: continue
            elo[pid] = max(elo[pid] + d, flr[pid]); games[pid] += 1
        for pid in B:
            if pid in excluded: continue
            elo[pid] = max(elo[pid] - d, flr[pid]); games[pid] += 1

    if prev_tid is not None:
        settle(prev_tid)
    for pid in cur_tid:
        hist.append((pid, cur_tid[pid], start_elo[pid], elo[pid], games[pid]))

    await db.execute("DELETE FROM elo_history")
    for pid, tid, bef, aft, g in hist:
        await db.execute(
            "INSERT INTO elo_history(player_id, tournament_id, elo_before, elo_after, games_after) "
            "VALUES(?,?,?,?,?)", (pid, tid, round(bef, 4), round(aft, 4), g))
    # verified (= admin-confirmed level) is NOT touched here — it is set by the
    # admin when they act on a level suggestion. Recompute only writes elo/games.
    for pid in prow:
        await db.execute(
            "UPDATE players SET elo=?, elo_games=? WHERE id=?",
            (round(elo[pid], 4), games[pid], pid))
    return {"players": len(prow), "rated_matches": len(rows), "history_rows": len(hist)}


async def rebuild_elo():
    """Public entrypoint: recompute ELO for the whole club and commit."""
    async with conn() as db:
        res = await recompute_club_elo(db)
        await db.commit()
    return res


ELO_PROMOTE_BUFFER = 0.05  # ELO must sit this far INTO the next band before suggesting promote
                           # (hysteresis so a borderline player doesn't flap in/out on recompute)


_CAL_LEVELS = ["D", "C-", "C- strong", "C", "C strong", "C+", "B-", "B", "B+", "A", "A+"]


def calibration_target(level: str, elo: float):
    """The level a calibrated rating points to, or None when it still points
    at the player's own.

    Measured against where each level STARTS, and by distance rather than by
    band. Bands begin at a level's own value, so a newcomer who starts on 3.50
    and loses a single match reads as the level below — 27 players looked
    "mislabelled" that way, most of them within 0.02 of their own value. By
    nearest start only six were, and half of those were the C+ players whose
    4.00 anchors Liza chose to keep: C+ and C strong share that start, so a
    C+ sitting near it is, correctly, not flagged.
    """
    if elo is None:
        return None
    dist = {lv: abs(elo - elo_start_value(lv)) for lv in _CAL_LEVELS}
    best = min(dist.values())
    nearest = [lv for lv, d in dist.items() if d - best < 1e-9]
    if _normalize_level((level or "").strip()) in nearest:
        return None
    return min(nearest, key=lambda lv: abs(elo - elo_level_value(lv)))


def _level_check_due(rated_t: int) -> int:
    """Which level check a player has reached: after 3 tournaments, after 10,
    or none yet (0). Every player gets both, whether or not the rating agrees
    with the level — a check that stayed silent when they agreed is why Liza
    never saw one (2026-12-24)."""
    return next((n for n in (ELO_VALID_TOURNAMENTS, ELO_CAL_TOURNAMENTS) if rated_t >= n), 0)


async def _settle_level_check(db, pid: int):
    due = _level_check_due(await _rated_tournaments(db, pid))
    await db.execute("UPDATE players SET level_check_seen=? WHERE id=?", (due, pid))


async def count_level_checks() -> int:
    """Checks waiting for an answer, for the requests badge. Ordinary
    promote/demote hints are left out: they cannot be dismissed, so one of them
    would keep the badge lit for good."""
    return sum(s["kind"] in ("assign", "calibrate") for s in await get_level_suggestions())


async def keep_calibrated_level(pid: int):
    """The admin looked at the post-calibration check and kept the level."""
    async with conn() as db:
        await db.execute("UPDATE players SET calibration_reviewed=1 WHERE id=?", (pid,))
        await _settle_level_check(db, pid)
        await db.commit()
    return {"ok": True, "player_id": pid}


async def get_level_suggestions():
    """Level changes to propose to the admin, derived from ELO. Excludes coach.
      - assign  : new player finished calibration (elo_games>=CAL) but level not
                  yet confirmed (verified=0) → propose their ELO-implied level.
      - promote : verified player whose ELO drifted a clear step above their level.
      - demote  : ... a clear step below."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, level, photo_url, elo, elo_games, verified, elo_seed, "
            "COALESCE(calibration_reviewed, 0) AS calibration_reviewed, level_check_seen, "
            "(SELECT COUNT(*) FROM elo_history h WHERE h.player_id = players.id) AS rated_t "
            "FROM players WHERE elo IS NOT NULL AND rating_excluded=0")
        rows = await cur.fetchall()
    out = []
    for r in rows:
        elo = r["elo"]; lvl = (r["level"] or "C").strip()
        implied = elo_to_level(elo)
        base = {"player_id": r["id"], "name": r["name"], "level": lvl,
                "photo_url": r["photo_url"], "elo": round(elo, 2),
                "elo_level": implied, "games": r["elo_games"],
                "tournaments": r["rated_t"]}
        if not r["verified"]:
            if r["rated_t"] >= ELO_CAL_TOURNAMENTS:
                # A player who joined through the bot has no confirmed level at
                # all, so the check always shows — proposing the nearest level,
                # which is often simply the one they already hold.
                out.append({**base, "kind": "assign",
                            "suggested": calibration_target(lvl, elo) or lvl})
            continue
        # The level check: once after 3 tournaments and once after 10. When the
        # rating agrees with the level it proposes that same level.
        due = _level_check_due(r["rated_t"])
        target = calibration_target(lvl, elo) if due else None
        if due > r["level_check_seen"] or (target and not r["calibration_reviewed"]):
            out.append({**base, "kind": "calibrate", "check": due, "suggested": target or lvl})
            continue
        # Band-based (Liza): promote once ELO reaches the NEXT level's threshold;
        # demote only when a player has clearly bottomed out — sitting at the floor
        # (a full step below their level) — so mild ELO drift doesn't nag the admin.
        cur_val = elo_level_value(lvl)
        band_val = elo_level_value(implied)
        floor_val = elo_floor(cur_val)
        # Lying on the floor means something only for a player who was once
        # above it. For C+ the start (4.00) IS the floor, so without this a
        # freshly entered C+ would be proposed for demotion the same day —
        # the rule would fight the admin who had just applied it. Suppressed
        # only for a level whose start sits on its floor, and only while the
        # player is still on the seed they were given. Someone whose anchor is
        # low because an earlier promotion froze it there is still flagged:
        # for them the floor really does say the level was never earned.
        start_val = elo_start_value(lvl)
        seed = r["elo_seed"]
        started_on_floor = (start_val <= floor_val + 1e-9 and seed is not None
                            and abs(seed - start_val) < 1e-9)
        if band_val > cur_val and elo >= band_val + ELO_PROMOTE_BUFFER:
            out.append({**base, "kind": "promote", "suggested": implied})
        elif elo <= floor_val + 0.02 and not started_on_floor:
            out.append({**base, "kind": "demote", "suggested": implied})
    rank = {"assign": 0, "calibrate": 0, "promote": 1, "demote": 2}
    out.sort(key=lambda x: (rank[x["kind"]], -abs(x["elo"] - elo_level_value(x["level"]))))
    return out


async def _rated_tournaments(db, pid: int) -> int:
    """How many finished tournaments have contributed to this player's ELO."""
    cur = await db.execute(
        "SELECT COUNT(*) AS n FROM elo_history WHERE player_id=?", (pid,))
    return (await cur.fetchone())["n"]


async def is_validating(db, pid: int) -> bool:
    """True while the player has not played enough tournaments for their rating
    — and therefore their level — to be trusted."""
    return await _rated_tournaments(db, pid) < ELO_VALID_TOURNAMENTS


async def is_inactive(db, pid: int) -> bool:
    """Off the club table: no rated tournament within ELO_INACTIVE_AFTER.
    Someone who never played is dated from the day they were added."""
    cur = await db.execute(
        f"SELECT p.rating_excluded = 0 AND {_LAST_PLAYED} < date('now', ?) AS gone "
        "FROM players p WHERE p.id=?",
        (ELO_INACTIVE_AFTER, pid))
    row = await cur.fetchone()
    return bool(row and row["gone"])


async def _apply_level(db, pid: int, level: str):
    """Set a level, moving the frozen ELO start-seed with it while the player
    is still validating, at the verdict that closes calibration, or whenever
    the new level is BELOW the seed.

    The seed normally stays put so that re-labelling someone doesn't inflate a
    rating they earned. But before validation there is nothing earned to
    protect, and the seed IS essentially the whole rating — so a level typed by
    mistake freezes forever. That is exactly what happened to Denis E, entered
    as B on 2026-09-01, corrected to C+, and left sitting first in the club on a
    B-sized anchor after ten games (Liza, 2026-09-09).
    """
    new_val = elo_start_value(level)
    rated_t = await _rated_tournaments(db, pid)
    validating = rated_t < ELO_CAL_TOURNAMENTS
    cur = await db.execute(
        "SELECT elo_seed, COALESCE(calibration_reviewed, 0) FROM players WHERE id=?", (pid,))
    row = await cur.fetchone()
    seed = row[0] if row is not None else None
    # Ten tournaments in, the rating is earned whether or not anyone answered
    # the first check, so the level no longer moves its anchor upwards.
    reviewed = bool(row[1]) or rated_t >= ELO_VALID_TOURNAMENTS if row is not None else True

    # The level settled at the end of calibration is where the player STARTS,
    # in either direction — the same thing the anchor does all through the
    # validation it closes. Only the downward half used to hold: Denis
    # Stolyarov was promoted to C strong by the post-calibration check, kept
    # his 3.50 anchor, and his profile showed a C strong player "0.20 short of
    # C strong". Liza: a C strong player starts from 4.00 (2026-12-07).
    # Setting a level before calibration ends does not settle the check —
    # the check is the point; one set after it does.
    if validating or not reviewed:
        await db.execute(
            "UPDATE players SET level=?, verified=1, elo_seed=?, calibration_reviewed=? WHERE id=?",
            (level, new_val, 0 if validating else 1, pid))
        return
    if seed is not None and new_val < seed:
        # A DEMOTION has to reach the numbers. Leaving the anchor above the new
        # level keeps the old, inflated rating alive: the player is relabelled
        # but still counted from where they never belonged, so the correction
        # does nothing. That is what happened to Aman M — C- strong (3.0) on a
        # 3.5 anchor, and the demotion never showed up in his rating until the
        # seed was pulled down by hand (Liza, 2026-11-23).
        #
        # A PROMOTION is deliberately left alone: there the frozen anchor is
        # what stops a new label from handing out rating nobody earned.
        await db.execute(
            "UPDATE players SET level=?, verified=1, elo_seed=? WHERE id=?",
            (level, new_val, pid))
    else:
        await db.execute(
            "UPDATE players SET level=?, verified=1 WHERE id=?", (level, pid))


async def set_player_level(pid: int, level: str):
    """Admin confirms/changes a player's level (from a suggestion or manually):
    set level + verified=1, then recompute ELO."""
    level = _normalize_level(level)
    async with conn() as db:
        await _apply_level(db, pid, level)
        await _settle_level_check(db, pid)
        await recompute_club_elo(db)
        await db.commit()
    return {"ok": True, "player_id": pid, "level": level}


async def set_player_lang(pid: int, lang: str):
    """Store the player's UI language (from Telegram language_code) for card localization."""
    lang = "en" if str(lang).lower().startswith("en") else "ru"
    async with conn() as db:
        await db.execute("UPDATE players SET lang=? WHERE id=?", (lang, pid))
        await db.commit()


# ─── Casual (friendly) games ──────────────────────────────
# Participants organise a session of games (≤4 players, rotating pairs, any
# number of games). All players must be linked. Opponents validate (no admin).
# On full confirmation, each game becomes a `matches` row in a hidden 'casual'
# container so it counts in match-derived stats; rating weights them lower.

CASUAL_RATING_WEIGHT = 0.5  # casual games count half toward the composite rating


async def _get_casual_container(db) -> int:
    cur = await db.execute("SELECT id FROM tournaments WHERE mode='casual' LIMIT 1")
    row = await cur.fetchone()
    if row:
        return row["id"]
    cur = await db.execute(
        "INSERT INTO tournaments(name, num_courts, mode, initial_order, initial_points, "
        "start_round, status, current_round) "
        "VALUES('Casual games', 1, 'casual', 'keep', 0, 1, 'casual', 0)")
    return cur.lastrowid


async def _materialize_casual(db, sid: int):
    container = await _get_casual_container(db)
    cur = await db.execute(
        "INSERT INTO rounds(tournament_id, round_num) "
        "VALUES(?, (SELECT COALESCE(MAX(round_num),0)+1 FROM rounds WHERE tournament_id=?))",
        (container, container))
    rid = cur.lastrowid
    cur = await db.execute("SELECT * FROM casual_games WHERE session_id=?", (sid,))
    for g in await cur.fetchall():
        winner = 1 if g["score1"] > g["score2"] else 2
        c = await db.execute(
            "INSERT INTO matches(round_id, court_num, p1, p2, p3, p4, winner, score1, score2) "
            "VALUES(?,1,?,?,?,?,?,?,?)",
            (rid, g["p1"], g["p2"], g["p3"], g["p4"], winner, g["score1"], g["score2"]))
        await db.execute("UPDATE casual_games SET match_id=? WHERE id=?", (c.lastrowid, g["id"]))
    await _recompute_scores(db, container)


async def _maybe_approve_casual(db, sid: int) -> bool:
    cur = await db.execute("SELECT confirmed FROM casual_confirm WHERE session_id=?", (sid,))
    confs = [r["confirmed"] for r in await cur.fetchall()]
    if any(c == -1 for c in confs):
        await db.execute("UPDATE casual_sessions SET status='disputed' WHERE id=?", (sid,))
        await db.commit()
        return False
    if confs and all(c == 1 for c in confs):
        await _materialize_casual(db, sid)
        await db.execute("UPDATE casual_sessions SET status='approved' WHERE id=?", (sid,))
        await db.commit()
        return True
    return False


async def create_casual_session(created_by: int, games: list, court_label=None, note=None):
    from datetime import datetime
    if not games:
        raise ValueError("Добавьте хотя бы один гейм")
    parts = set()
    for g in games:
        ids = [g["p1"], g["p2"], g["p3"], g["p4"]]
        if len(set(ids)) != 4:
            raise ValueError("В гейме все 4 игрока должны быть разными")
        if int(g["score1"]) == int(g["score2"]):
            raise ValueError("Счёт не может быть ничейным")
        parts.update(ids)
    if len(parts) > 4:
        raise ValueError("Максимум 4 игрока на сессию")
    if created_by not in parts:
        raise ValueError("Автор должен сам играть в сессии")
    async with conn() as db:
        qm = ",".join("?" * len(parts))
        cur = await db.execute(f"SELECT id, telegram_id FROM players WHERE id IN ({qm})", list(parts))
        prows = {r["id"]: r for r in await cur.fetchall()}
        for pid in parts:
            if pid not in prows or not prows[pid]["telegram_id"]:
                raise ValueError("Все игроки должны быть зарегистрированы и привязаны к Telegram")
        cur = await db.execute(
            "INSERT INTO casual_sessions(created_by, played_at, court_label, note) VALUES(?,?,?,?)",
            (created_by, datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), court_label, note))
        sid = cur.lastrowid
        for g in games:
            await db.execute(
                "INSERT INTO casual_games(session_id,p1,p2,p3,p4,score1,score2) VALUES(?,?,?,?,?,?,?)",
                (sid, g["p1"], g["p2"], g["p3"], g["p4"], int(g["score1"]), int(g["score2"])))
        for pid in parts:
            await db.execute(
                "INSERT INTO casual_confirm(session_id, player_id, confirmed) VALUES(?,?,?)",
                (sid, pid, 1 if pid == created_by else 0))
        await db.commit()
        await _maybe_approve_casual(db, sid)  # in case author is the only participant (n/a) 
    return {"ok": True, "session_id": sid}


async def confirm_casual(session_id: int, player_id: int, ok: bool):
    async with conn() as db:
        cur = await db.execute("SELECT status FROM casual_sessions WHERE id=?", (session_id,))
        s = await cur.fetchone()
        if not s:
            raise ValueError("Сессия не найдена")
        if s["status"] != "pending":
            raise ValueError("Сессия уже обработана")
        cur = await db.execute(
            "SELECT 1 FROM casual_confirm WHERE session_id=? AND player_id=?", (session_id, player_id))
        if not await cur.fetchone():
            raise ValueError("Вы не участник этой игры")
        await db.execute(
            "UPDATE casual_confirm SET confirmed=? WHERE session_id=? AND player_id=?",
            (1 if ok else -1, session_id, player_id))
        await db.commit()
        await _maybe_approve_casual(db, session_id)
    return {"ok": True}


async def _casual_games_with_names(db, sid: int):
    cur = await db.execute(
        """SELECT g.p1,g.p2,g.p3,g.p4,g.score1,g.score2,
                  a.name n1, b.name n2, c.name n3, d.name n4
           FROM casual_games g
           JOIN players a ON a.id=g.p1 JOIN players b ON b.id=g.p2
           JOIN players c ON c.id=g.p3 JOIN players d ON d.id=g.p4
           WHERE g.session_id=? ORDER BY g.id""", (sid,))
    out = []
    for g in await cur.fetchall():
        out.append({"team1": [g["n1"], g["n2"]], "team2": [g["n3"], g["n4"]],
                    "score1": g["score1"], "score2": g["score2"]})
    return out


async def get_casual_pending_for(player_id: int):
    """Sessions awaiting this player's confirmation."""
    async with conn() as db:
        cur = await db.execute(
            """SELECT s.id, s.created_by, s.played_at, s.court_label, p.name AS author
               FROM casual_sessions s
               JOIN casual_confirm c ON c.session_id=s.id AND c.player_id=? AND c.confirmed=0
               JOIN players p ON p.id=s.created_by
               WHERE s.status='pending' ORDER BY s.created_at DESC""", (player_id,))
        sessions = rows_to_list(await cur.fetchall())
        for s in sessions:
            s["games"] = await _casual_games_with_names(db, s["id"])
        return sessions


async def get_casual_my(player_id: int, limit: int = 10):
    """Recent sessions created by this player + their status/confirm progress."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, played_at, court_label, status FROM casual_sessions "
            "WHERE created_by=? ORDER BY created_at DESC LIMIT ?", (player_id, limit))
        sessions = rows_to_list(await cur.fetchall())
        for s in sessions:
            cur = await db.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN confirmed=1 THEN 1 ELSE 0 END) AS ok "
                "FROM casual_confirm WHERE session_id=?", (s["id"],))
            r = await cur.fetchone()
            s["confirmed"] = r["ok"] or 0
            s["participants"] = r["total"] or 0
            s["games"] = await _casual_games_with_names(db, s["id"])
        return sessions


# ─── Schema added after launch ───────────────────────────────────────────
# Run once at API startup, before anything selects these columns.
async def ensure_schema():
    async with conn() as db:
        try:
            await db.execute("ALTER TABLE players ADD COLUMN instagram TEXT")
        except Exception:
            pass  # already there
        # Telegram handle is published only when its owner asks for it.
        # Opt-in, so the default is off and nobody's @name appears because a
        # release shipped (Roman/Liza, 2026-11-30).
        try:
            await db.execute(
                "ALTER TABLE players ADD COLUMN show_username INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass  # already there
        # KotC pairing goal, chosen per tournament (Liza, 2026-12-24):
        # 'court' = equal teams, 'pair' = equal partners. See pairing.py.
        try:
            await db.execute(
                "ALTER TABLE tournaments ADD COLUMN pair_balance TEXT NOT NULL DEFAULT 'court'")
        except Exception:
            pass  # already there
        # The level check after the first three tournaments happens once. Until
        # now only players who joined through the bot ever got it — anyone an
        # admin added was marked verified on creation and passed calibration in
        # silence (Maxim Moris, three tournaments, never surfaced — Liza,
        # 2026-12-02). This records that the check was seen and settled.
        try:
            await db.execute(
                "ALTER TABLE players ADD COLUMN calibration_reviewed INTEGER NOT NULL DEFAULT 0")
            # Only on the run that adds the column: players long past
            # calibration are covered by the ordinary promote/demote rules, and
            # must not all arrive in Liza's queue on the morning this ships.
            await db.execute(
                """UPDATE players SET calibration_reviewed = 1
                    WHERE (SELECT COUNT(*) FROM elo_history h
                            WHERE h.player_id = players.id) > 5""")
        except Exception:
            pass  # already there

        # Last level check settled by an admin: 0, 3 or 10 tournaments. Checks
        # already behind a player when this shipped count as settled, so the
        # queue starts empty instead of with half the club.
        try:
            await db.execute(
                "ALTER TABLE players ADD COLUMN level_check_seen INTEGER NOT NULL DEFAULT 0")
            await db.execute(
                """UPDATE players SET level_check_seen =
                     (SELECT CASE WHEN COUNT(*) >= 10 THEN 10 WHEN COUNT(*) >= 3 THEN 3 ELSE 0 END
                        FROM elo_history h WHERE h.player_id = players.id)""")
        except Exception:
            pass  # already there

        # ─── FCE Activity (sponsor programme, Dec 2026 — Feb 2027) ───
        # A player self-declares the address they registered with on fce.global;
        # the daily export from FCE is matched against it. We deliberately do
        # NOT collect legal names: 49 of 187 linked players have no surname in
        # the app at all and 22 more have it cut to one letter, so name matching
        # would fail for a third of the club (Roman, 2026-11-25).
        for col, ddl in (
                ("fce_email",       "ALTER TABLE players ADD COLUMN fce_email TEXT"),
                ("fce_verified",    "ALTER TABLE players ADD COLUMN fce_verified "
                                    "INTEGER NOT NULL DEFAULT 0"),
                ("fce_verified_at", "ALTER TABLE players ADD COLUMN fce_verified_at TEXT")):
            try:
                await db.execute(ddl)
            except Exception:
                pass  # already there
        # Every row of every export we were given, kept verbatim. It makes a
        # re-import idempotent, and it is the audit trail for why a prize went
        # to a particular person — FCE compliance will ask.
        await db.execute(
            """CREATE TABLE IF NOT EXISTS fce_import_rows (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   raw TEXT NOT NULL,
                   email TEXT,
                   name TEXT,
                   fingerprint TEXT NOT NULL UNIQUE,
                   status TEXT NOT NULL DEFAULT 'pending',
                   player_id INTEGER,
                   decided_by INTEGER,
                   imported_at TEXT NOT NULL DEFAULT (datetime('now')),
                   decided_at TEXT)""")
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_fce_rows_status ON fce_import_rows(status)")

        # Win & Get Free Game. A voucher is issued the moment a tournament is
        # finished, to everyone who shares first place — in pair formats that is
        # both partners. It is issued even to a player who has not registered
        # with FCE yet, and simply cannot be spent until they do, so nobody
        # loses a prize for being slow with the paperwork (Roman, 2026-11-25).
        # UNIQUE keeps a re-finished tournament from minting a second one.
        await db.execute(
            """CREATE TABLE IF NOT EXISTS fce_vouchers (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   player_id INTEGER NOT NULL,
                   tournament_id INTEGER,
                   issued_at TEXT NOT NULL DEFAULT (datetime('now')),
                   expires_at TEXT NOT NULL,
                   redeemed_at TEXT,
                   redeemed_by INTEGER,
                   note TEXT)""")
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_fce_voucher_once "
            "ON fce_vouchers(player_id, tournament_id)")

        # The quarter the cup runs over, and every player's rating at the moment
        # it opened. The baseline is frozen deliberately: ELO is recomputed from
        # the whole match history, so touching the engine mid-quarter would
        # rewrite the starting point and could hand the iPhone to someone else
        # after the fact (Roman, 2026-11-25).
        await db.execute(
            """CREATE TABLE IF NOT EXISTS fce_quarters (
                   code TEXT PRIMARY KEY,
                   start_date TEXT NOT NULL,
                   end_date TEXT NOT NULL,
                   taken_at TEXT NOT NULL DEFAULT (datetime('now')))""")
        await db.execute(
            """CREATE TABLE IF NOT EXISTS fce_snapshots (
                   code TEXT NOT NULL,
                   player_id INTEGER NOT NULL,
                   elo REAL NOT NULL,
                   tournaments_before INTEGER NOT NULL,
                   PRIMARY KEY (code, player_id))""")

        # One row per (month, player) a recap went out to — makes the monthly
        # send idempotent across restarts and retries.
        await db.execute(
            """CREATE TABLE IF NOT EXISTS recap_sent (
                   month TEXT NOT NULL, player_id INTEGER NOT NULL,
                   sent_at TEXT NOT NULL DEFAULT (datetime('now')),
                   PRIMARY KEY (month, player_id))""")
        # Club ELO rank at the end of each month, so a recap can say "↑3".
        await db.execute(
            """CREATE TABLE IF NOT EXISTS rank_snapshots (
                   month TEXT NOT NULL, player_id INTEGER NOT NULL,
                   rank INTEGER NOT NULL, elo REAL NOT NULL,
                   PRIMARY KEY (month, player_id))""")
        await db.commit()


def elo_bands():
    return [{"level": lvl, "elo": thr} for lvl, thr in _ELO_BANDS]


def next_band(value: float):
    """The next level up and its threshold, or None at the top."""
    for lvl, thr in _ELO_BANDS:
        if thr > value + 1e-9:
            return {"level": lvl, "elo": thr}
    return None


# ─── ELO history (profile chart) ─────────────────────────────────────────
async def get_player_elo_history(pid: int):
    """Every rated tournament of a player, oldest first, with ELO before and
    after. `start` is the rating the history begins from (the seed)."""
    async with conn() as db:
        cur = await db.execute(
            """SELECT h.tournament_id AS tid, t.name, substr(t.created_at, 1, 10) AS date,
                      h.elo_before, h.elo_after
               FROM elo_history h JOIN tournaments t ON t.id = h.tournament_id
               WHERE h.player_id = ? ORDER BY t.created_at, t.id""", (pid,))
        rows = rows_to_list(await cur.fetchall())
        cur = await db.execute("SELECT elo, rating_excluded FROM players WHERE id=?", (pid,))
        p = await cur.fetchone()
    if not p or p["elo"] is None or p["rating_excluded"]:
        return {"points": [], "start": None, "elo": None, "next": None, "bands": elo_bands()}
    for r in rows:
        r["elo_before"] = round(r["elo_before"], 4)
        r["elo_after"] = round(r["elo_after"], 4)
    return {
        "points": rows,
        "start": rows[0]["elo_before"] if rows else None,
        "elo": round(p["elo"], 4),
        "level": elo_to_level(p["elo"]),
        "next": next_band(p["elo"]),
        "bands": elo_bands(),
    }


# ─── Monthly recap ───────────────────────────────────────────────────────
def month_bounds(month: str):
    """'2026-09' → ('2026-09-01', '2026-10-01')."""
    y, m = map(int, month.split("-"))
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}-01", f"{ny:04d}-{nm:02d}-01"


def prev_month(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{y - 1:04d}-12" if m == 1 else f"{y:04d}-{m - 1:02d}"


async def snapshot_ranks(month: str):
    """Store the current club ELO rank of every rated (non-calibrating)
    player under `month`. Called when that month's recap goes out."""
    board = [x for x in await get_elo_leaderboard() if not x["validating"]]
    async with conn() as db:
        await db.execute("DELETE FROM rank_snapshots WHERE month=?", (month,))
        for i, x in enumerate(board, 1):
            await db.execute(
                "INSERT INTO rank_snapshots(month, player_id, rank, elo) VALUES(?,?,?,?)",
                (month, x["player_id"], i, x["elo"]))
        await db.commit()


async def get_month_recaps(month: str):
    """One recap per linked, rated player who finished at least one
    tournament in `month`. Casual games and the coach are left out."""
    start, end = month_bounds(month)
    async with conn() as db:
        cur = await db.execute(
            """SELECT COUNT(*) FROM tournaments
               WHERE status='finished' AND mode!='casual' AND created_at>=? AND created_at<?""",
            (start, end))
        club_tournaments = (await cur.fetchone())[0]

        # dense place per player per tournament, same rule as _player_placements
        cur = await db.execute(
            """WITH r AS (
                 SELECT s.tournament_id AS tid, s.player_id AS pid, s.wins, s.losses,
                        DENSE_RANK() OVER (PARTITION BY s.tournament_id
                                           ORDER BY s.points DESC, s.wins DESC) AS place,
                        COUNT(*) OVER (PARTITION BY s.tournament_id) AS field,
                        substr(t.created_at, 1, 10) AS date, t.created_at
                 FROM scores s JOIN tournaments t ON t.id = s.tournament_id
                 WHERE t.status='finished' AND t.mode!='casual'
                   AND t.created_at>=? AND t.created_at<?)
               SELECT r.*, p.name, p.level, p.telegram_id, p.photo_url, p.instagram, p.lang, p.elo
               FROM r JOIN players p ON p.id = r.pid
               WHERE p.telegram_id IS NOT NULL AND p.rating_excluded = 0
               ORDER BY r.created_at, r.tid""", (start, end))
        rows = await cur.fetchall()

        cur = await db.execute(
            """SELECT h.player_id AS pid, substr(t.created_at, 1, 7) AS month,
                      SUM(h.elo_after - h.elo_before) AS delta
               FROM elo_history h JOIN tournaments t ON t.id = h.tournament_id
               GROUP BY h.player_id, month""")
        month_deltas: dict[int, dict[str, float]] = {}
        for r in await cur.fetchall():
            month_deltas.setdefault(r["pid"], {})[r["month"]] = r["delta"]

        cur = await db.execute(
            """SELECT h.player_id AS pid, h.elo_before, h.elo_after
               FROM elo_history h JOIN tournaments t ON t.id = h.tournament_id
               WHERE t.created_at>=? AND t.created_at<? ORDER BY t.created_at, t.id""",
            (start, end))
        elo_series: dict[int, list[float]] = {}
        for r in await cur.fetchall():
            ser = elo_series.setdefault(r["pid"], [r["elo_before"]])
            ser.append(r["elo_after"])

        cur = await db.execute(
            """SELECT m.p1, m.p2, m.p3, m.p4, m.winner
               FROM matches m JOIN rounds rd ON rd.id = m.round_id
               JOIN tournaments t ON t.id = rd.tournament_id
               WHERE t.status='finished' AND t.mode!='casual' AND m.winner IN (1, 2)
                 AND t.created_at>=? AND t.created_at<?""", (start, end))
        partner_stats: dict[int, dict[int, list[int]]] = {}
        for m in await cur.fetchall():
            for a, b, side in ((m["p1"], m["p2"], 1), (m["p2"], m["p1"], 1),
                               (m["p3"], m["p4"], 2), (m["p4"], m["p3"], 2)):
                st = partner_stats.setdefault(a, {}).setdefault(b, [0, 0])
                st[0] += 1 if m["winner"] == side else 0
                st[1] += 1

        cur = await db.execute("SELECT id, name FROM players")
        names = {r["id"]: r["name"] for r in await cur.fetchall()}
        cur = await db.execute("SELECT player_id FROM rank_snapshots WHERE month=? ORDER BY rank",
                               (prev_month(month),))
        prev_order = [r["player_id"] for r in await cur.fetchall()]

    by_player: dict[int, dict] = {}
    for r in rows:
        x = by_player.setdefault(r["pid"], {
            "player_id": r["pid"], "name": r["name"], "level": r["level"],
            "telegram_id": r["telegram_id"], "photo_url": r["photo_url"],
            "instagram": r["instagram"], "lang": r["lang"] or "ru", "elo": r["elo"],
            "tournaments": 0, "wins": 0, "losses": 0, "titles": 0, "best": None,
        })
        x["tournaments"] += 1
        x["wins"] += r["wins"]; x["losses"] += r["losses"]
        if r["place"] == 1:
            x["titles"] += 1
        if x["best"] is None or r["place"] < x["best"]["place"] or (
                r["place"] == x["best"]["place"] and r["field"] > x["best"]["field"]):
            x["best"] = {"place": r["place"], "field": r["field"], "date": r["date"]}

    board = [x for x in await get_elo_leaderboard() if not x["validating"]]
    cur_rank = {x["player_id"]: i for i, x in enumerate(board, 1)}
    # Last month's places are re-counted among the players still on the board.
    # People drop off it for not playing, and the threshold to be on it moved
    # from 3 to 10 tournaments — neither is a place anyone climbed.
    prev_rank = {pid: i for i, pid in enumerate((p for p in prev_order if p in cur_rank), 1)}

    out = []
    for pid, x in by_player.items():
        g = x["wins"] + x["losses"]
        x["win_rate"] = round(x["wins"] / g, 3) if g else 0.0
        x["club_tournaments"] = club_tournaments
        ser = elo_series.get(pid) or []
        x["elo_series"] = [round(v, 4) for v in ser]
        x["elo_delta"] = round(ser[-1] - ser[0], 4) if len(ser) > 1 else 0.0
        x["elo_end"] = round(ser[-1], 4) if ser else (round(x["elo"], 4) if x["elo"] else None)
        x["next"] = next_band(x["elo_end"]) if x["elo_end"] is not None else None
        # "best month since …": the latest earlier month that did at least as well
        x["best_since"] = None
        hist = month_deltas.get(pid, {})
        if x["elo_delta"] > 0:
            earlier = sorted((mo for mo in hist if mo < month), reverse=True)
            beat = next((mo for mo in earlier if hist[mo] >= x["elo_delta"] - 1e-9), None)
            if beat is None and len(earlier) >= 3:
                x["best_since"] = "ever"
            elif beat is not None and beat < prev_month(month):
                x["best_since"] = beat
        partners = partner_stats.get(pid, {})
        best = max(partners.items(), key=lambda kv: (kv[1][0], kv[1][0] / kv[1][1]), default=None)
        x["best_partner"] = ({"name": names.get(best[0], "?"), "wins": best[1][0], "games": best[1][1]}
                             if best and best[1][0] > 0 else None)
        x["rank"] = cur_rank.get(pid)
        x["rank_prev"] = prev_rank.get(pid)
        out.append(x)
    out.sort(key=lambda x: x["name"])
    return out


async def get_recap_sent_ids(month: str) -> set:
    async with conn() as db:
        cur = await db.execute("SELECT player_id FROM recap_sent WHERE month=?", (month,))
        return {r["player_id"] for r in await cur.fetchall()}


async def mark_recap_sent(month: str, player_id: int):
    async with conn() as db:
        await db.execute("INSERT OR IGNORE INTO recap_sent(month, player_id) VALUES(?,?)",
                         (month, player_id))
        await db.commit()


# ─── FCE Activity: verification by e-mail ────────────────────────────────
# The sponsor sends a daily export of everyone who finished KYC. A player
# tells us, inside the app, which address they used; matching is then exact.
# Anything the export carries that we could not match lands in a queue an
# admin resolves by hand — that is the fallback, not the main path.
import re as _re
import hashlib as _hashlib
from difflib import SequenceMatcher as _SeqMatcher

_FCE_HEADER_WORDS = {"email", "e", "mail", "name", "full", "first", "last",
                     "fio", "pochta", "imia", "imya", "date", "status", "kyc",
                     "user", "id", "registered", "verified"}
_FCE_EMAIL_RE = _re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_CYR2LAT = {
    "а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"e","ж":"zh","з":"z",
    "и":"i","й":"i","к":"k","л":"l","м":"m","н":"n","о":"o","п":"p","р":"r",
    "с":"s","т":"t","у":"u","ф":"f","х":"h","ц":"c","ч":"ch","ш":"sh","щ":"sch",
    "ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"}


def fce_norm_email(value: str | None) -> str:
    return (value or "").strip().lower()


def _fce_norm_name(value: str | None) -> str:
    """Lowercase, transliterate, drop everything that is not a letter or space.
    Emoji in a display name are common here ('Алексей🤵‍♂️')."""
    out = []
    for ch in (value or "").lower():
        if ch in _CYR2LAT:
            out.append(_CYR2LAT[ch])
        elif ch.isalpha() or ch.isspace():
            out.append(ch)
        else:
            out.append(" ")
    return " ".join("".join(out).split())


def fce_parse_export(text: str) -> list[dict]:
    """Pull (email, name) out of whatever the sponsor pasted: CSV, TSV, or a
    list copied out of a chat. One row per line; a line with no e-mail and no
    letters is skipped."""
    rows = []
    for line in (text or "").splitlines():
        line = line.strip().strip(",;")
        if not line:
            continue
        m = _FCE_EMAIL_RE.search(line)
        email = fce_norm_email(m.group(0)) if m else None
        rest = (line[:m.start()] + " " + line[m.end():]) if m else line
        name = " ".join(_re.split(r"[,;\t|]+", rest)).strip()
        name = " ".join(name.split())
        if not email and not _fce_norm_name(name):
            continue
        # a header line ("email,name") has no e-mail in it and only ever uses
        # these words, so it is safe to drop
        if not email and all(tok in _FCE_HEADER_WORDS
                             for tok in _fce_norm_name(name).split()):
            continue
        rows.append({"raw": line, "email": email, "name": name or None})
    return rows


def _fce_fingerprint(row: dict) -> str:
    key = row["email"] or _fce_norm_name(row["name"]) or row["raw"]
    return _hashlib.sha1(key.encode("utf-8")).hexdigest()


def _fce_candidates(name: str | None, players: list) -> list[dict]:
    """Best guesses for a row we could not match by e-mail, so the admin picks
    instead of searching. Scored on name similarity, with a bonus when the
    surname initial agrees — 'Igor D' and 'Igor W' are told apart only by it."""
    target = _fce_norm_name(name)
    if not target:
        return []
    t_tokens = target.split()
    out = []
    for p in players:
        cand = _fce_norm_name(p["name"])
        if not cand:
            continue
        c_tokens = cand.split()
        score = _SeqMatcher(None, target, cand).ratio()
        # The given name carries most of the signal, and a different one is
        # strong evidence against: a shared surname alone once put "Ilya Petrov"
        # above "Alexey P" for a row reading "ALEKSEY PETROV".
        first = _SeqMatcher(None, t_tokens[0], c_tokens[0]).ratio()
        score += 0.4 * first
        if first < 0.5:
            score -= 0.3
        if set(t_tokens[1:]) & set(c_tokens[1:]):
            score += 0.2
        if (len(c_tokens) > 1 and len(t_tokens) > 1
                and c_tokens[-1][:1] == t_tokens[-1][:1]):
            score += 0.1
        out.append({"id": p["id"], "name": p["name"], "level": p["level"],
                    "score": round(min(score, 2.0), 3)})
    out.sort(key=lambda x: -x["score"])
    return [c for c in out if c["score"] >= 0.45][:5]


async def set_own_fce_email(tg_id: int, email: str | None):
    """The player declares the address they used on fce.global. Clearing it
    also drops the badge: the claim it rested on is gone."""
    email = fce_norm_email(email) or None
    if email and not _FCE_EMAIL_RE.fullmatch(email):
        raise ValueError("Это не похоже на адрес почты")
    async with conn() as db:
        cur = await db.execute("SELECT id FROM players WHERE telegram_id=?", (tg_id,))
        row = await cur.fetchone()
        if not row:
            raise ValueError("Профиль не привязан к Telegram")
        pid = row[0]
        if email is None:
            await db.execute(
                "UPDATE players SET fce_email=NULL, fce_verified=0, "
                "fce_verified_at=NULL WHERE id=?", (pid,))
        else:
            cur = await db.execute(
                "SELECT id FROM players WHERE fce_email=? AND id<>?", (email, pid))
            if await cur.fetchone():
                raise ValueError("Эта почта уже указана другим игроком")
            await db.execute("UPDATE players SET fce_email=? WHERE id=?", (email, pid))
            # the address may already be sitting in an imported row
            cur = await db.execute(
                "SELECT id FROM fce_import_rows WHERE email=? AND status<>'rejected'",
                (email,))
            row = await cur.fetchone()
            if row:
                await db.execute(
                    "UPDATE players SET fce_verified=1, "
                    "fce_verified_at=datetime('now') WHERE id=?", (pid,))
                await db.execute(
                    "UPDATE fce_import_rows SET status='matched', player_id=?, "
                    "decided_at=datetime('now') WHERE id=?", (pid, row[0]))
        await db.commit()
    return {"ok": True, "email": email}


async def fce_import(text: str) -> dict:
    """Take an export, store every row verbatim, and settle what can be settled
    without a human: a row whose e-mail a player has already declared matches
    itself. Re-importing the same export is a no-op."""
    rows = fce_parse_export(text)
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, name, level, fce_email FROM players WHERE rating_excluded=0")
        players = await cur.fetchall()
        by_email = {fce_norm_email(p["fce_email"]): p for p in players if p["fce_email"]}

        added = matched = already = 0
        for r in rows:
            fp = _fce_fingerprint(r)
            cur = await db.execute(
                "SELECT id, status FROM fce_import_rows WHERE fingerprint=?", (fp,))
            if await cur.fetchone():
                already += 1
                continue
            hit = by_email.get(r["email"]) if r["email"] else None
            await db.execute(
                "INSERT INTO fce_import_rows(raw, email, name, fingerprint, status, "
                "player_id, decided_at) VALUES(?,?,?,?,?,?,"
                "CASE WHEN ? THEN datetime('now') END)",
                (r["raw"], r["email"], r["name"], fp,
                 "matched" if hit else "pending",
                 hit["id"] if hit else None, 1 if hit else 0))
            if hit:
                await db.execute(
                    "UPDATE players SET fce_verified=1, fce_verified_at=datetime('now') "
                    "WHERE id=?", (hit["id"],))
                matched += 1
            added += 1
        await db.commit()
    pending = await fce_pending()
    return {"строк в выгрузке": len(rows), "новых": added,
            "сошлись по почте": matched, "уже были": already,
            "ждут решения": len(pending)}


async def fce_pending() -> list[dict]:
    """Rows nobody has settled yet, each with the likeliest players under it."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, raw, email, name, imported_at FROM fce_import_rows "
            "WHERE status='pending' ORDER BY id")
        rows = await cur.fetchall()
        cur = await db.execute(
            "SELECT id, name, level FROM players "
            "WHERE rating_excluded=0 AND fce_verified=0")
        players = await cur.fetchall()
    return [{"row_id": r["id"], "raw": r["raw"], "email": r["email"],
             "name": r["name"], "imported_at": r["imported_at"],
             "candidates": _fce_candidates(r["name"], players)} for r in rows]


async def fce_resolve(row_id: int, player_id: int | None, admin_tg: int | None):
    """An admin either points a row at a player, or marks it as nobody's."""
    async with conn() as db:
        if player_id is None:
            await db.execute(
                "UPDATE fce_import_rows SET status='rejected', player_id=NULL, "
                "decided_by=?, decided_at=datetime('now') WHERE id=?",
                (admin_tg, row_id))
        else:
            cur = await db.execute(
                "SELECT email FROM fce_import_rows WHERE id=?", (row_id,))
            row = await cur.fetchone()
            await db.execute(
                "UPDATE fce_import_rows SET status='matched', player_id=?, "
                "decided_by=?, decided_at=datetime('now') WHERE id=?",
                (player_id, admin_tg, row_id))
            await db.execute(
                "UPDATE players SET fce_verified=1, fce_verified_at=datetime('now') "
                "WHERE id=?", (player_id,))
            if row and row["email"]:
                await db.execute(
                    "UPDATE players SET fce_email=COALESCE(fce_email, ?) WHERE id=?",
                    (row["email"], player_id))
        await db.commit()
    return {"ok": True}


async def fce_unverify(player_id: int, admin_tg: int | None):
    """FCE revoked the KYC, or the badge was put on the wrong person."""
    async with conn() as db:
        await db.execute(
            "UPDATE players SET fce_verified=0, fce_verified_at=NULL WHERE id=?",
            (player_id,))
        await db.execute(
            "UPDATE fce_import_rows SET status='rejected', decided_by=?, "
            "decided_at=datetime('now') WHERE player_id=? AND status='matched'",
            (admin_tg, player_id))
        await db.commit()
    return {"ok": True}


async def fce_stats() -> dict:
    async with conn() as db:
        cur = await db.execute(
            """SELECT
                 (SELECT COUNT(*) FROM players WHERE rating_excluded=0
                    AND telegram_id IS NOT NULL) AS linked,
                 (SELECT COUNT(*) FROM players WHERE fce_email IS NOT NULL) AS declared,
                 (SELECT COUNT(*) FROM players WHERE fce_verified=1) AS verified,
                 (SELECT COUNT(*) FROM fce_import_rows WHERE status='pending') AS pending,
                 (SELECT COUNT(*) FROM fce_import_rows) AS rows_total""")
        r = await cur.fetchone()
    return dict(r)


# ─── FCE Activity: the quarter standings ─────────────────────────────────
# Rules agreed with Roman on 2026-11-25, after backtesting three metrics on
# the club's own history:
#   * one club-wide table, no level brackets — per-tournament growth turned out
#     not to depend on strength (+0.0023 / +0.0028 / +0.0022 across thirds),
#     so brackets would have protected nobody;
#   * the metric is growth PER TOURNAMENT, not total — total growth tracks
#     attendance, which is flat per tournament (+0.0020 / +0.0011 / +0.0024);
#   * attendance is the gate instead: 10 tournaments in the quarter, and 3
#     before it opened, which also shuts out a rating still calibrating and the
#     "enter me a level lower" route to a prize.
# The club plays in Dubai while the server stamps UTC: a tournament set up the
# evening before is stored under the previous date. Every quarter and programme
# date is compared in club time.
FCE_LOCAL = "+4 hours"
FCE_MIN_TOURNAMENTS = 10      # in the quarter — roughly once a week
FCE_MIN_BEFORE = 3            # before it opened — the rating must be settled
FCE_PRIZES = [("iphone", 3), ("kit", 7)]   # places 1-3, then 4-10


async def fce_take_snapshot(code: str, start_date: str, end_date: str) -> dict:
    """Freeze every player's rating at the opening of a quarter. Re-running it
    replaces the snapshot, so a mistake before the start is fixable; once the
    quarter is running it should not be touched."""
    async with conn() as db:
        await db.execute(
            "INSERT INTO fce_quarters(code, start_date, end_date, taken_at) "
            "VALUES(?,?,?,datetime('now')) ON CONFLICT(code) DO UPDATE SET "
            "start_date=excluded.start_date, end_date=excluded.end_date, "
            "taken_at=excluded.taken_at", (code, start_date, end_date))
        await db.execute("DELETE FROM fce_snapshots WHERE code=?", (code,))
        await db.execute(
            """INSERT INTO fce_snapshots(code, player_id, elo, tournaments_before)
               SELECT ?, p.id, p.elo,
                      (SELECT COUNT(*) FROM elo_history h WHERE h.player_id = p.id)
               FROM players p
               WHERE p.elo IS NOT NULL AND p.rating_excluded = 0""", (code,))
        cur = await db.execute("SELECT COUNT(*) FROM fce_snapshots WHERE code=?", (code,))
        n = (await cur.fetchone())[0]
        await db.commit()
    return {"code": code, "start_date": start_date, "end_date": end_date, "players": n}


async def fce_quarter(code: str | None = None):
    async with conn() as db:
        if code:
            cur = await db.execute("SELECT * FROM fce_quarters WHERE code=?", (code,))
        else:
            cur = await db.execute(
                "SELECT * FROM fce_quarters ORDER BY start_date DESC LIMIT 1")
        return row_to_dict(await cur.fetchone())


async def fce_standings(code: str | None = None) -> dict:
    """The cup table. Everyone with a snapshot who played at least once in the
    quarter appears; `eligible` says whether they are actually in the running,
    and only eligible rows are ranked and given a prize."""
    q = await fce_quarter(code)
    if not q:
        return {"quarter": None, "rows": []}
    async with conn() as db:
        cur = await db.execute(
            """SELECT s.player_id AS pid, p.name, p.level, p.photo_url,
                      COALESCE(p.fce_verified, 0) AS fce_verified,
                      s.elo AS elo_start, s.tournaments_before AS before,
                      p.elo AS elo_now,
                      (SELECT COUNT(*) FROM elo_history h
                         JOIN tournaments t ON t.id = h.tournament_id
                        WHERE h.player_id = s.player_id
                          AND date(t.created_at, ?) >= date(?)
                          AND date(t.created_at, ?) <= date(?)) AS played
               FROM fce_snapshots s JOIN players p ON p.id = s.player_id
               WHERE s.code = ? AND p.rating_excluded = 0""",
            (FCE_LOCAL, q["start_date"], FCE_LOCAL, q["end_date"], q["code"]))
        rows = [row_to_dict(r) for r in await cur.fetchall()]

    out = []
    for r in rows:
        if not r["played"]:
            continue
        growth = (r["elo_now"] or r["elo_start"]) - r["elo_start"]
        out.append({
            "player_id": r["pid"], "name": r["name"], "level": r["level"],
            "photo_url": r["photo_url"], "fce_verified": bool(r["fce_verified"]),
            "elo_start": round(r["elo_start"], 3),
            "elo_now": round(r["elo_now"] or r["elo_start"], 3),
            "growth": round(growth, 3),
            "rate": round(growth / r["played"], 4),
            "played": r["played"], "before": r["before"],
            "eligible": r["played"] >= FCE_MIN_TOURNAMENTS and r["before"] >= FCE_MIN_BEFORE,
        })

    ranked = sorted([x for x in out if x["eligible"]],
                    key=lambda x: (-x["rate"], -x["played"], x["name"]))
    # Everyone who qualified is ranked and keeps their place, but the deck
    # pays only players who finished KYC. So an unverified leader still shows
    # up where they earned it — and the prize moves past them to the next one
    # who did register. Seeing yourself first with the prize out of reach is
    # the whole nudge (Roman, 2026-11-25).
    place = awarded = 0
    for x in ranked:
        place += 1
        x["place"] = place
        if x["fce_verified"]:
            awarded += 1
            x["prize"] = ("iphone" if awarded <= 3 else ("kit" if awarded <= 10 else None))
            x["prize_place"] = awarded
        else:
            x["prize"] = None
            x["prize_place"] = None
    rest = sorted([x for x in out if not x["eligible"]],
                  key=lambda x: (-x["played"], -x["rate"]))
    for x in rest:
        x["place"] = None
        x["prize"] = None
        x["prize_place"] = None
    return {"quarter": q, "min_tournaments": FCE_MIN_TOURNAMENTS,
            "min_before": FCE_MIN_BEFORE, "rows": ranked + rest}


# ─── FCE Activity: Win & Get Free Game ───────────────────────────────────
FCE_VOUCHER_MONTHS = 12       # a voucher lives a year (Liza/Roman, 2026-11-25)


async def fce_issue_vouchers(tid: int) -> dict:
    """Hand a free game to everyone who shares first place in a finished
    tournament. Safe to call again: the unique index means a tournament can
    only ever mint one voucher per player."""
    t = await get_tournament(tid)
    if not t or t.get("status") != "finished" or t.get("mode") == "casual":
        return {"issued": 0, "skipped": "не завершённый турнир"}
    from .config import FCE_VOUCHERS_FROM, FCE_CUP
    if not FCE_CUP:
        return {"issued": 0, "skipped": "кубок FCE выключен"}
    async with conn() as db:
        cur = await db.execute("SELECT date(created_at, ?) FROM tournaments WHERE id=?",
                               (FCE_LOCAL, tid))
        day = (await cur.fetchone())[0]
    if FCE_VOUCHERS_FROM and day < FCE_VOUCHERS_FROM:
        return {"issued": 0, "skipped": f"турнир до старта программы ({FCE_VOUCHERS_FROM})"}
    rows = await _ranked_standings(t)
    winners = [pid for r in rows if r.get("place") == 1
               for pid in (r.get("player_ids") or []) if pid]
    if not winners:
        return {"issued": 0}
    # A coach plays to make the evening work, not to collect the sponsor's
    # prizes — the same people excluded from the rating are excluded here.
    async with conn() as db:
        qmarks = ",".join("?" * len(winners))
        cur = await db.execute(
            f"SELECT id FROM players WHERE id IN ({qmarks}) AND rating_excluded=0",
            winners)
        winners = [r[0] for r in await cur.fetchall()]
    if not winners:
        return {"issued": 0, "skipped": "только тренеры"}
    issued = 0
    async with conn() as db:
        for pid in winners:
            cur = await db.execute(
                "INSERT OR IGNORE INTO fce_vouchers(player_id, tournament_id, expires_at) "
                "VALUES(?,?, date('now', ?))",
                (pid, tid, f"+{FCE_VOUCHER_MONTHS} months"))
            issued += cur.rowcount or 0
        await db.commit()
    return {"issued": issued, "winners": len(winners), "tournament_id": tid}


def _voucher_state(v: dict, verified: bool) -> str:
    """A voucher's state is derived, never stored: 'redeemed' once spent,
    'expired' past its date, 'locked' while its owner has not registered with
    FCE, otherwise 'active'. Deriving it means a player registering today
    unlocks every voucher they already hold, with nothing to migrate."""
    if v["redeemed_at"]:
        return "redeemed"
    from datetime import date
    if v["expires_at"] and v["expires_at"] < date.today().isoformat():
        return "expired"
    return "active" if verified else "locked"


async def fce_my_vouchers(tg_id: int) -> dict:
    async with conn() as db:
        cur = await db.execute(
            "SELECT id, COALESCE(fce_verified,0) AS v FROM players WHERE telegram_id=?",
            (tg_id,))
        me = await cur.fetchone()
        if not me:
            return {"vouchers": [], "active": 0}
        cur = await db.execute(
            """SELECT f.id, f.tournament_id, f.issued_at, f.expires_at, f.redeemed_at,
                      t.name AS tournament
                 FROM fce_vouchers f LEFT JOIN tournaments t ON t.id = f.tournament_id
                WHERE f.player_id = ? ORDER BY f.issued_at DESC""", (me["id"],))
        rows = [row_to_dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["state"] = _voucher_state(r, bool(me["v"]))
    return {"vouchers": rows, "active": sum(1 for r in rows if r["state"] == "active")}


async def fce_all_vouchers(state: str | None = None) -> dict:
    """Every voucher in the club, for the admin who pays for the games."""
    async with conn() as db:
        cur = await db.execute(
            """SELECT f.id, f.player_id, p.name, COALESCE(p.fce_verified,0) AS verified,
                      f.tournament_id, t.name AS tournament,
                      f.issued_at, f.expires_at, f.redeemed_at, f.redeemed_by
                 FROM fce_vouchers f
                 JOIN players p ON p.id = f.player_id
                 LEFT JOIN tournaments t ON t.id = f.tournament_id
                ORDER BY f.redeemed_at IS NOT NULL, f.issued_at DESC""")
        rows = [row_to_dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["state"] = _voucher_state(r, bool(r["verified"]))
    if state:
        rows = [r for r in rows if r["state"] == state]
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"vouchers": rows, "counts": counts}


async def fce_redeem_voucher(voucher_id: int, admin_tg: int | None, note: str | None = None):
    """Burn a voucher — the game has been paid for out of the sponsor's budget.
    Full admins only, and only once."""
    async with conn() as db:
        cur = await db.execute(
            """SELECT f.*, COALESCE(p.fce_verified,0) AS verified
                 FROM fce_vouchers f JOIN players p ON p.id=f.player_id
                WHERE f.id=?""", (voucher_id,))
        v = row_to_dict(await cur.fetchone())
        if not v:
            raise ValueError("Ваучер не найден")
        state = _voucher_state(v, bool(v["verified"]))
        if state != "active":
            raise ValueError({
                "redeemed": "Ваучер уже погашен",
                "expired": "Срок ваучера истёк",
                "locked": "Игрок ещё не зарегистрировался в FCE",
            }.get(state, "Ваучер недоступен"))
        await db.execute(
            "UPDATE fce_vouchers SET redeemed_at=datetime('now'), redeemed_by=?, "
            "note=COALESCE(?, note) WHERE id=?", (admin_tg, note, voucher_id))
        await db.commit()
    return {"ok": True, "voucher_id": voucher_id}


async def fce_backfill_vouchers(since: str | None = None) -> dict:
    """Issue vouchers for tournaments that finished before the feature existed
    — used once when the programme opens, and harmless to repeat."""
    async with conn() as db:
        cur = await db.execute(
            "SELECT id FROM tournaments WHERE status='finished' AND mode!='casual' "
            "AND (? IS NULL OR date(created_at) >= date(?)) ORDER BY id", (since, since))
        ids = [r[0] for r in await cur.fetchall()]
    total = 0
    for tid in ids:
        total += (await fce_issue_vouchers(tid)).get("issued", 0)
    return {"tournaments": len(ids), "issued": total}
