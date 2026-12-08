import re
import math
from collections import OrderedDict

STARTING_ELO = 1000.0
K_FACTOR = 64.0

# Add any custom bot display names/usernames you see in player_info here (lowercase)
BOT_EXACT_NAMES = {"unknown", "ai", "bot", "automa"}
BOT_WORD_RE = re.compile(r"\b(ai|bot|automa)\b", re.IGNORECASE)


def is_bot_player(name: str | None, username: str | None) -> bool:
    """Return True if a player_info entry represents a bot or unmapped player."""
    clean_name = (name or "").strip().lower()
    clean_user = (username or "").strip().lower()

    if not clean_name or clean_name in BOT_EXACT_NAMES:
        return True
    if BOT_WORD_RE.search(clean_name) or BOT_WORD_RE.search(clean_user):
        return True
    return False


def calculate_game_elo_deltas(
    participants: list[dict],
    current_ratings: dict[str, float],
    winner_id: str | None,
    player_count: int,
    k_factor: float = K_FACTOR,
) -> dict[str, float]:
    """
    Compute pairwise multiplayer Elo deltas for one game.
    participants: list of {"player_id", "name", "username", "total"}
    Returns {player_id: delta}. Returns 0.0 for everyone if any bot is present.
    """
    zero_deltas = {p["player_id"]: 0.0 for p in participants}

    # Skip games with bots, unmapped players, missing rows, or solo games
    if len(participants) < 2 or len(participants) < (player_count or 0):
        return zero_deltas
    if any(is_bot_player(p["name"], p["username"]) for p in participants):
        return zero_deltas
    if any(p["total"] is None for p in participants):
        return zero_deltas

    n = len(participants)
    scale = k_factor / math.sqrt(n - 1)
    deltas: dict[str, float] = {}

    for i, p_i in enumerate(participants):
        pid_i = p_i["player_id"]
        rating_i = current_ratings.get(pid_i, STARTING_ELO)
        score_i = p_i["total"]

        actual_sum = 0.0
        expected_sum = 0.0

        for j, p_j in enumerate(participants):
            if i == j:
                continue
            pid_j = p_j["player_id"]
            rating_j = current_ratings.get(pid_j, STARTING_ELO)
            score_j = p_j["total"]

            # Expected score of i vs j
            expected_sum += 1.0 / (1.0 + 10.0 ** ((rating_j - rating_i) / 400.0))

            # Actual score of i vs j (winner_id breaks 1st-place food tiebreakers)
            if score_i > score_j:
                actual_sum += 1.0
            elif score_i < score_j:
                actual_sum += 0.0
            else:
                if winner_id == pid_i and winner_id != pid_j:
                    actual_sum += 1.0
                elif winner_id == pid_j and winner_id != pid_i:
                    actual_sum += 0.0
                else:
                    actual_sum += 0.5

        deltas[pid_i] = scale * (actual_sum - expected_sum)

    return deltas


def recalculate_all_elo(cursor) -> dict[str, float]:
    """
    Replay every game in chronological order and update player_game_stats.elo_change.
    Returns the final {player_id: rating} dictionary.
    """
    cursor.execute(
        """
        SELECT g.game_id, g.date, g.player_count, g.winner_id,
               s.player_id, p.name, p.username, s.total
        FROM game g
        JOIN player_game_stats s ON g.game_id = s.game_id
        JOIN player_info p ON s.player_id = p.player_id
        ORDER BY g.date ASC, g.game_id ASC
        """
    )
    rows = cursor.fetchall()

    games: OrderedDict[str, dict] = OrderedDict()
    for game_id, game_date, player_count, winner_id, pid, name, username, total in rows:
        if game_id not in games:
            games[game_id] = {
                "player_count": player_count,
                "winner_id": winner_id,
                "participants": [],
            }
        games[game_id]["participants"].append(
            {
                "player_id": pid,
                "name": name,
                "username": username,
                "total": total,
            }
        )

    ratings: dict[str, float] = {}
    updates: list[tuple[float, str, str]] = []

    for game_id, g in games.items():
        deltas = calculate_game_elo_deltas(
            g["participants"], ratings, g["winner_id"], g["player_count"]
        )
        for pid, delta in deltas.items():
            ratings[pid] = ratings.get(pid, STARTING_ELO) + delta
            updates.append((delta, pid, game_id))

    if updates:
        cursor.executemany(
            """
            UPDATE player_game_stats
            SET elo_change = %s
            WHERE player_id = %s AND game_id = %s
            """,
            updates,
        )

    return ratings


def update_elo_after_insert(cursor, game_id: str) -> dict[str, float]:
    """
    Calculate and save elo_change for a newly inserted game.
    If the game is backdated before an existing game, recalculates full history automatically.
    """
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM game g_other
            JOIN game g_cur ON g_cur.game_id = %s
            WHERE g_other.game_id != g_cur.game_id
              AND (
                  g_other.date > g_cur.date
                  OR (g_other.date = g_cur.date AND g_other.game_id > g_cur.game_id)
              )
        )
        """,
        (game_id,),
    )
    is_backdated = cursor.fetchone()[0]

    if is_backdated:
        recalculate_all_elo(cursor)
        cursor.execute(
            "SELECT player_id, elo_change FROM player_game_stats WHERE game_id = %s",
            (game_id,),
        )
        return {pid: float(delta) for pid, delta in cursor.fetchall()}

    # Fast path for latest game: fetch participants & their pre-game ratings
    cursor.execute(
        """
        SELECT g.player_count, g.winner_id,
               s.player_id, p.name, p.username, s.total
        FROM game g
        JOIN player_game_stats s ON g.game_id = s.game_id
        JOIN player_info p ON s.player_id = p.player_id
        WHERE g.game_id = %s
        """,
        (game_id,),
    )
    rows = cursor.fetchall()
    if not rows:
        return {}

    player_count = rows[0][0]
    winner_id = rows[0][1]
    participants = [
        {
            "player_id": pid,
            "name": name,
            "username": username,
            "total": total,
        }
        for _, _, pid, name, username, total in rows
    ]

    pids = [p["player_id"] for p in participants]
    cursor.execute(
        """
        SELECT player_id, %s + COALESCE(SUM(elo_change), 0)
        FROM player_game_stats
        WHERE player_id = ANY(%s) AND game_id != %s
        GROUP BY player_id
        """,
        (STARTING_ELO, pids, game_id),
    )
    current_ratings = {pid: float(rating) for pid, rating in cursor.fetchall()}

    deltas = calculate_game_elo_deltas(
        participants, current_ratings, winner_id, player_count
    )
    for pid, delta in deltas.items():
        cursor.execute(
            """
            UPDATE player_game_stats
            SET elo_change = %s
            WHERE player_id = %s AND game_id = %s
            """,
            (delta, pid, game_id),
        )

    return deltas