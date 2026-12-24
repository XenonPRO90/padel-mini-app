"""
King of the Court pairing algorithm.

Priority order for pairings (highest first):
0. Mandatory partner change — partner this round must differ from partner last
   round. No exceptions since 2026-12-24: the coach changes partner too (Liza).
1. B+ pairs with the weakest player on court they did not just play with — when
   last round's partner is still the weakest, the next weakest gets the coach.
2. Court side + level balance, weighed together (see SIDE_PENALTY).
   What "balance" means is the organiser's choice per tournament (pair_balance):
   'court' — the two teams are of equal strength (C+/C against C+/C);
   'pair'  — each team is made of equals (C+/C+ against C/C). For 'court':
   - Court side — avoid pairing two right-handers or two left-handers
     (pairs containing a B+ are exempt; 'both' = universal, never violates)
   - Level balance — both teams should have similar average level, prefer mixed
     pairs; ELO breaks ties between options that levels rated equally
     (see ELO_TIEBREAK_WEIGHT), which is the common case on a court of
     same-level players
   Side normally wins, but a clearly better balance outweighs it. Concretely,
   SIDE_PENALTY is tuned so that a side clash IS accepted when the alternative
   would otherwise be "strong pair vs weak pair" (e.g. C+/C+ against C/C, a
   balance gap of 2.0), and is NOT accepted for smaller balance gains.
3. Avoid repeated pairs across the whole tournament
   (pairs containing a B+ are exempt)

When a constraint is physically infeasible on a given court, the algorithm picks
the option with the fewest violations rather than failing.
"""

LEVEL_ORDER = {"A+": 8, "A": 7, "B+": 6, "B": 5, "B-": 4, "C+": 3,
               "C strong": 2.5, "Cstrong": 2.5, "C": 2, "C- strong": 1.5,
               "C-strong": 1.5, "C-": 1, "D": 0.5}

# Coach level: paired with the weakest player on court, and exempt from the side
# and repeat-pair rules. NOT exempt from the mandatory partner change any more
# (Liza, 2026-12-24).
COACH_LEVELS = {"B+"}

# Cost of one same-side pair, added to balance_score. With only 3 possible
# pairings per court the side rule and the balance rule can be mutually
# exclusive, so this number decides which one yields.
#
# It sat at 1.5 from 2026-09-06, which let side outweigh every balance gain
# short of 2.0 — and on 2026-09-18 that put the court's two strongest players
# together (Roman Erm + Sasha Shibanov) purely to avoid pairing two
# left-handers, when the even split was available. Lowered to 0.4: a balance
# gain of 0.5 (a level step between the teams) now wins, a gain of 0.25 does
# not. Measured over the last 20 tournaments (620 courts): courts pairing the
# two strongest fall from 26 to 18, same-side pairs rise from 5 to 14.
SIDE_PENALTY = 0.4

# Levels are coarse — most of the club is C or C+ — so on a court of same-level
# players every pairing scores identically on balance and the choice is
# effectively arbitrary. ELO breaks that tie (Roman, 2026-09-06).
#
# It must never outrank a real level difference. Level values move in steps of
# 0.5, so every level-based score (balance, and SIDE_PENALTY on top of it) is a
# multiple of 0.25; capping this term at 0.12 keeps it strictly below the
# smallest level-based gap. It therefore only ever separates options that were
# already exactly equal.
ELO_TIEBREAK_WEIGHT = 0.02
ELO_TIEBREAK_CAP = 0.12


def level_value(level: str) -> int:
    return LEVEL_ORDER.get(level, 2)


def balance_score(t1_levels, t2_levels) -> float:
    """Lower = more balanced. Compares team level spreads and difference between teams."""
    t1_vals = [level_value(l) for l in t1_levels]
    t2_vals = [level_value(l) for l in t2_levels]
    t1_avg = sum(t1_vals) / len(t1_vals)
    t2_avg = sum(t2_vals) / len(t2_vals)
    t1_spread = max(t1_vals) - min(t1_vals)
    t2_spread = max(t2_vals) - min(t2_vals)
    inter_diff = abs(t1_avg - t2_avg)
    # Reward mixed-level pairs: both teams must be mixed (use min spread)
    return inter_diff - 0.5 * (t1_spread + t2_spread)


def _elo_tiebreak(t1, t2) -> float:
    """Small penalty for the ELO gap between the two teams, used only to
    separate options that levels rated equally. Returns 0 unless every player
    on the court has an ELO, so a court with a newcomer behaves as before."""
    vals1 = [p.get("elo") for p in t1]
    vals2 = [p.get("elo") for p in t2]
    if any(v is None for v in vals1 + vals2):
        return 0.0
    gap = abs(sum(vals1) / len(vals1) - sum(vals2) / len(vals2))
    return min(gap * ELO_TIEBREAK_WEIGHT, ELO_TIEBREAK_CAP)


def pair_count(pair_history: dict, a: int, b: int) -> int:
    pa, pb = min(a, b), max(a, b)
    return pair_history.get((pa, pb), 0)


def _same_partner_violations(t1, t2, last_partners: dict) -> int:
    """Count pairs where both players were partnered last round."""
    v = 0
    for team in (t1, t2):
        a, b = team[0]["player_id"], team[1]["player_id"]
        if last_partners.get(a) == b:
            v += 1
    return v


def _coach_partner_excess(t1, t2) -> float:
    """How far above the weakest player on court each coach's partner stands.
    0 = the coach plays with the weakest. Graded rather than counted, so when
    the weakest is ruled out by the partner change, the next weakest wins."""
    everyone = t1 + t2
    if not any(p.get("level") in COACH_LEVELS for p in everyone):
        return 0
    weakest = min(level_value(p["level"]) for p in everyone)
    excess = 0
    for a, b in (t1, t2):
        if a.get("level") in COACH_LEVELS:
            excess += level_value(b["level"]) - weakest
        if b.get("level") in COACH_LEVELS:
            excess += level_value(a["level"]) - weakest
    return excess


def _pair_spread(t1, t2) -> float:
    """Lower = each pair is made of more equal players ('pair' balance). ELO
    separates same-level options exactly as it does for court balance."""
    spread = sum(abs(level_value(a["level"]) - level_value(b["level"])) for a, b in (t1, t2))
    if any(p.get("elo") is None for p in t1 + t2):
        return spread
    gap = sum(abs(a["elo"] - b["elo"]) for a, b in (t1, t2))
    return spread + min(gap * ELO_TIEBREAK_WEIGHT, ELO_TIEBREAK_CAP)


def _side_violations(t1, t2) -> int:
    """Count pairs where both players have the same fixed side ('right'+'right' or 'left'+'left').
    'both' (universal) never causes a violation.
    Pairs containing a B+ (or higher) player are exempt — Liza's rule."""
    v = 0
    for team in (t1, t2):
        if any(p.get("level") in COACH_LEVELS for p in team):
            continue
        s1 = team[0].get("side", "both")
        s2 = team[1].get("side", "both")
        if s1 in ("right", "left") and s1 == s2:
            v += 1
    return v


def best_pairing(players: list, pair_history: dict, last_partners: dict | None = None,
                 pair_balance: str = "court") -> tuple:
    """
    players: list of 4 dicts with keys: player_id, level, side (optional, defaults 'both')
    last_partners: {player_id: partner_id} from previous round
    Returns: (team1, team2) where team1 = [p1, p2], team2 = [p3, p4]
    """
    last_partners = last_partners or {}
    p = players
    # 3 possible pairings for 4 players: AB|CD, AC|BD, AD|BC
    options = [
        ([p[0], p[1]], [p[2], p[3]]),
        ([p[0], p[2]], [p[1], p[3]]),
        ([p[0], p[3]], [p[1], p[2]]),
    ]

    def option_score(opt):
        t1, t2 = opt
        coach = _coach_partner_excess(t1, t2)
        same_partner = _same_partner_violations(t1, t2, last_partners)
        side_viol = _side_violations(t1, t2)
        if pair_balance == "pair":
            bal = _pair_spread(t1, t2)
        else:
            bal = balance_score(
                [x["level"] for x in t1],
                [x["level"] for x in t2],
            ) + _elo_tiebreak(t1, t2)
        # Repeat penalty — pairs containing a B+ are exempt (Liza's rule)
        repeat_penalty = 0
        for team in (t1, t2):
            if any(p.get("level") in COACH_LEVELS for p in team):
                continue
            repeat_penalty += pair_count(pair_history, team[0]["player_id"], team[1]["player_id"])
        # Priority: must-change > coach with weakest > (side + balance) > repeat
        return (same_partner, coach, bal + SIDE_PENALTY * side_viol, repeat_penalty)

    best = min(options, key=option_score)
    return best[0], best[1]


def assign_courts(tournament_players: list, num_courts: int, pair_history: dict,
                  last_partners: dict | None = None, pair_balance: str = "court") -> list:
    """
    Assign players to courts for a new round.
    tournament_players: list of dicts {player_id, level, side, current_court}
                        sorted by court strength (court 1 = strongest)
    last_partners: {player_id: partner_id} from previous round (None for round 1)
    Returns: list of {court_num, team1: [p,p], team2: [p,p]}
    """
    sorted_players = sorted(
        tournament_players,
        key=lambda x: (x["current_court"] if x["current_court"] is not None else 999, x["position"])
    )

    courts = []
    for court_idx in range(num_courts):
        court_players = sorted_players[court_idx * 4: court_idx * 4 + 4]
        if len(court_players) < 4:
            break
        t1, t2 = best_pairing(court_players, pair_history, last_partners, pair_balance)
        courts.append({
            "court_num": court_idx + 1,
            "team1": t1,
            "team2": t2,
        })
    return courts


def mexicano_courts(ranked: list, last_partners: dict | None = None) -> list:
    """Mexicano round from the current table (best first): every four neighbours
    share a court, 1st + 4th against 2nd + 3rd. If that would repeat a pair
    from the previous round, 1st + 3rd against 2nd + 4th — partners rotate."""
    last_partners = last_partners or {}
    courts = []
    for i in range(0, len(ranked) - len(ranked) % 4, 4):
        a, b, c, d = ranked[i:i + 4]
        options = [([a, d], [b, c]), ([a, c], [b, d]), ([a, b], [c, d])]
        # min() keeps the first of equals, so the order above is the preference
        t1, t2 = min(options, key=lambda o: _same_partner_violations(*o, last_partners))
        courts.append({"court_num": i // 4 + 1, "team1": t1, "team2": t2})
    return courts


def move_players_after_round(matches: list, num_courts: int) -> dict:
    """
    Compute new court assignments after a round.
    matches: list of {court_num, winner, team1: [p], team2: [p]}
    Returns: {player_id: new_court_num}
    """
    court_results = {}
    for m in matches:
        if m["winner"] is None:
            continue
        winners = m["team1"] if m["winner"] == 1 else m["team2"]
        losers = m["team2"] if m["winner"] == 1 else m["team1"]
        court_results[m["court_num"]] = {
            "winners": [p["player_id"] for p in winners],
            "losers": [p["player_id"] for p in losers],
        }

    new_courts = {}
    for court_num in range(1, num_courts + 1):
        if court_num not in court_results:
            continue
        winners = court_results[court_num]["winners"]
        losers = court_results[court_num]["losers"]

        new_winner_court = max(1, court_num - 1)
        new_loser_court = min(num_courts, court_num + 1)

        for pid in winners:
            new_courts[pid] = new_winner_court
        for pid in losers:
            new_courts[pid] = new_loser_court

    return new_courts
