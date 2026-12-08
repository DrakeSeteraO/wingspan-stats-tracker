import os
from collections import OrderedDict
from datetime import date, datetime, timedelta
from typing import Literal, Optional

import psycopg2
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

load_dotenv()
router = APIRouter()

SERVER = os.getenv("SERVER")
DATABASE = os.getenv("DATABASE", "wingspan_db")
USERNAME = os.getenv("API_USERNAME")
PASSWORD = os.getenv("API_PASSWORD")

# Global record allowlist: slug -> (column_name, display_label, unit)
GLOBAL_METRICS = {
    "total": ("total", "Total Points", "pts"),
    "bird": ("bird", "Bird Points", "pts"),
    "bonus_card": ("bonus_card", "Bonus Cards", "pts"),
    "end_of_round_goals": ("end_of_round_goals", "End of Round Goals", "pts"),
    "eggs": ("eggs", "Eggs", "pts"),
    "food": ("food_on_cards", "Food on Cards", "pts"),
    "food_on_cards": ("food_on_cards", "Food on Cards", "pts"),
    "tucked": ("tucked_cards", "Tucked Cards", "pts"),
    "tucked_cards": ("tucked_cards", "Tucked Cards", "pts"),
    "nectar": ("nectar", "Nectar", "pts"),
}

# Flock superlative metadata: slug -> (display_label, unit, direction, description)
SUPERLATIVE_META = {
    "heartbreak": (
        "The Heartbreak",
        "pts",
        "higher",
        "Highest score that still lost the game.",
    ),
    "biggest_blowout": (
        "Biggest Blowout",
        "pt margin",
        "higher",
        "Largest point gap between 1st and 2nd place.",
    ),
    "pacifist_victory": (
        "Pacifist Victory",
        "pts",
        "lower",
        "Lowest total score to successfully win a game.",
    ),
    "hyper_specialist": (
        "Hyper-Specialist",
        "% of total",
        "higher",
        "Highest percentage of points from a single category.",
    ),
    "all_rounder": (
        "The All-Rounder",
        "variance",
        "lower",
        "Most balanced scoring across all core categories (lower variance is better).",
    ),
    "skin_of_their_beak": (
        "Skin of Their Beak",
        "pts",
        "higher",
        "Highest-scoring victory won by a food tiebreaker (0 pt margin).",
    ),
    "traditionalist": (
        "The Traditionalist",
        "pts",
        "higher",
        "Highest score achieved with exactly 0 Nectar.",
    ),
    "egg_carton": (
        "The Egg Carton",
        "pts",
        "higher",
        "Highest-scoring victory achieved while having the lowest Bird Points at the table.",
    ),
}


class RecordHistoryRequest(BaseModel):
    metric: str
    interval: Literal["game", "day", "week", "month", "year", "all"] = "game"
    player: Optional[str] = None


def get_bucket(d: date, interval: str, game_id: str) -> tuple[str, str]:
    """Return (bucket_key, axis_label) for the chosen interval."""
    if interval == "game":
        return game_id, d.strftime("%b %d, %Y")
    if interval == "day":
        return d.isoformat(), d.strftime("%b %d, %Y")
    if interval == "week":
        week_start = d - timedelta(days=d.weekday())
        return week_start.isoformat(), f"Wk of {week_start.strftime('%b %d, %Y')}"
    if interval == "month":
        return d.strftime("%Y-%m"), d.strftime("%b %Y")
    if interval == "year":
        return d.strftime("%Y"), d.strftime("%Y")
    return "all", "All Time"


def build_progression(
    entries: list[dict],
    direction: Literal["higher", "lower"],
    interval: str,
) -> list[dict]:
    """
    Walk chronological game entries and keep every point where the record was strictly beaten.
    Each entry dict expects: game_id, date_obj, player, raw_value, display_score, detail (optional).
    """
    games: OrderedDict[str, dict] = OrderedDict()
    for e in entries:
        gid = e["game_id"]
        if gid not in games:
            games[gid] = {
                "date_obj": e["date_obj"],
                "exact_ts": e.get("exact_ts", f"{e['date_obj'].isoformat()}T00:00:00"),
                "items": [],
            }
        games[gid]["items"].append(e)

    current_best_raw = None
    current_best_display = None
    milestones = []

    for gid, info in games.items():
        items = info["items"]
        if direction == "higher":
            best_raw = max(item["raw_value"] for item in items)
            is_new_record = current_best_raw is None or best_raw > current_best_raw
        else:
            best_raw = min(item["raw_value"] for item in items)
            is_new_record = current_best_raw is None or best_raw < current_best_raw

        if is_new_record:
            winners = [item for item in items if item["raw_value"] == best_raw]
            holders = sorted({item["player"] for item in winners})
            details = sorted({item["detail"] for item in winners if item.get("detail")})
            display_score = winners[0]["display_score"]

            milestones.append(
                {
                    "game_id": gid,
                    "date_obj": info["date_obj"],
                    "exactDate": info["date_obj"].isoformat(),
                    "score": display_score,
                    "previousScore": current_best_display,
                    "player": ", ".join(holders),
                    "detail": ", ".join(details) if details else None,
                    "exactTimestamp": info["exact_ts"]
                }
            )
            current_best_raw = best_raw
            current_best_display = display_score

    # Group milestones by requested interval (later milestone in a bucket is strictly better)
    buckets: OrderedDict[str, dict] = OrderedDict()
    for m in milestones:
        bucket_key, axis_label = get_bucket(m["date_obj"], interval, m["game_id"])
        buckets[bucket_key] = {
            "label": axis_label,
            "exactDate": m["exactDate"],
            "score": m["score"],
            "previousScore": m["previousScore"],
            "player": m["player"],
            "detail": m["detail"],
            "exactTimestamp": m["exactTimestamp"]
        }

    return list(buckets.values())


def to_date(raw_date) -> date:
    return raw_date.date() if isinstance(raw_date, datetime) else raw_date

def to_iso_timestamp(raw_date) -> str:
    if isinstance(raw_date, datetime):
        return raw_date.strftime("%Y-%m-%dT%H:%M:%S")
    return f"{raw_date.isoformat()}T00:00:00"

@router.post("/api/record-history")
def get_record_history(req: RecordHistoryRequest):
    metric_key = req.metric.lower().strip()

    conn = psycopg2.connect(
        host=SERVER, dbname=DATABASE, user=USERNAME, password=PASSWORD
    )
    cursor = conn.cursor()

    try:
        entries: list[dict] = []
        direction: Literal["higher", "lower"] = "higher"
        unit = "pts"
        description = None

        # ------------------------------------------------------------------
        # 1. Personal Best Progression
        # ------------------------------------------------------------------
        if metric_key == "personal":
            if not req.player or not req.player.strip():
                raise HTTPException(
                    status_code=400, detail="A player name is required for personal records."
                )
            player_name = req.player.strip()
            label = f"{player_name} — Personal Best"
            description = f"Every time {player_name} set a new personal high score."

            cursor.execute(
                """
                SELECT g.game_id, g.date, p.name, s.total
                FROM game g
                JOIN player_game_stats s ON g.game_id = s.game_id
                JOIN player_info p ON s.player_id = p.player_id
                WHERE p.name = %s AND s.total IS NOT NULL
                ORDER BY g.date ASC, g.game_id ASC
                """,
                (player_name,),
            )
            for gid, raw_date, pname, score in cursor.fetchall():
                val = int(score)
                entries.append(
                    {
                        "game_id": gid,
                        "date_obj": to_date(raw_date),
                        "player": pname,
                        "raw_value": val,
                        "display_score": val,
                        "exact_ts": to_iso_timestamp(raw_date)
                    }
                )

        # ------------------------------------------------------------------
        # 2. Global Category Records
        # ------------------------------------------------------------------
        elif metric_key in GLOBAL_METRICS:
            column_name, label, unit = GLOBAL_METRICS[metric_key]
            description = f"Every milestone where the flock pushed the {label.lower()} record higher."

            cursor.execute(
                f"""
                SELECT g.game_id, g.date, p.name, s.{column_name}
                FROM game g
                JOIN player_game_stats s ON g.game_id = s.game_id
                JOIN player_info p ON s.player_id = p.player_id
                WHERE p.name != 'Unknown' AND s.{column_name} IS NOT NULL
                ORDER BY g.date ASC, g.game_id ASC
                """
            )
            for gid, raw_date, pname, score in cursor.fetchall():
                val = int(score)
                entries.append(
                    {
                        "game_id": gid,
                        "date_obj": to_date(raw_date),
                        "player": pname,
                        "raw_value": val,
                        "display_score": val,
                        "exact_ts": to_iso_timestamp(raw_date)
                    }
                )

        # ------------------------------------------------------------------
        # 3. Flock Superlatives
        # ------------------------------------------------------------------
        elif metric_key in SUPERLATIVE_META:
            label, unit, direction, description = SUPERLATIVE_META[metric_key]

            if metric_key == "heartbreak":
                cursor.execute(
                    """
                    SELECT g.game_id, g.date, p.name, s.total
                    FROM game g
                    JOIN player_game_stats s ON g.game_id = s.game_id
                    JOIN player_info p ON s.player_id = p.player_id
                    WHERE s.player_id != g.winner_id
                      AND p.name != 'Unknown'
                      AND s.total IS NOT NULL
                    ORDER BY g.date ASC, g.game_id ASC
                    """
                )
                for gid, raw_date, pname, score in cursor.fetchall():
                    val = int(score)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "biggest_blowout":
                cursor.execute(
                    """
                    WITH RankedScores AS (
                        SELECT g.game_id, g.date, p.name, s.total,
                               ROW_NUMBER() OVER(
                                   PARTITION BY g.game_id
                                   ORDER BY s.total DESC,
                                            CASE WHEN g.winner_id = s.player_id THEN 1 ELSE 2 END ASC
                               ) AS place
                        FROM game g
                        JOIN player_game_stats s ON g.game_id = s.game_id
                        JOIN player_info p ON s.player_id = p.player_id
                        WHERE p.name != 'Unknown' AND s.total IS NOT NULL
                    )
                    SELECT r1.game_id, r1.date, r1.name, (r1.total - r2.total) AS margin
                    FROM RankedScores r1
                    JOIN RankedScores r2 ON r1.game_id = r2.game_id AND r1.place = 1 AND r2.place = 2
                    ORDER BY r1.date ASC, r1.game_id ASC
                    """
                )
                for gid, raw_date, pname, margin in cursor.fetchall():
                    val = int(margin)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "pacifist_victory":
                cursor.execute(
                    """
                    SELECT g.game_id, g.date, p.name, s.total
                    FROM game g
                    JOIN player_game_stats s ON g.game_id = s.game_id
                    JOIN player_info p ON s.player_id = p.player_id
                    WHERE s.player_id = g.winner_id
                      AND p.name != 'Unknown'
                      AND s.total > 0
                    ORDER BY g.date ASC, g.game_id ASC
                    """
                )
                for gid, raw_date, pname, score in cursor.fetchall():
                    val = int(score)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "hyper_specialist":
                cursor.execute(
                    """
                    WITH PlayerCategories AS (
                        SELECT g.game_id, g.date, p.name, s.total,
                               cat.Category, cat.Score,
                               ROW_NUMBER() OVER(
                                   PARTITION BY g.game_id, p.name
                                   ORDER BY cat.Score DESC
                               ) AS cat_rn
                        FROM game g
                        JOIN player_game_stats s ON g.game_id = s.game_id
                        JOIN player_info p ON s.player_id = p.player_id
                        CROSS JOIN LATERAL (
                            VALUES
                                ('Bird Points', s.bird),
                                ('Bonus Cards', s.bonus_card),
                                ('End of Round Goals', s.end_of_round_goals),
                                ('Eggs', s.eggs),
                                ('Food on Cards', s.food_on_cards),
                                ('Tucked Cards', s.tucked_cards),
                                ('Nectar', s.nectar)
                        ) AS cat (Category, Score)
                        WHERE p.name != 'Unknown' AND s.total > 0 AND cat.Score IS NOT NULL
                    )
                    SELECT game_id, date, name, Category,
                           CAST(Score AS FLOAT) / total AS raw_ratio,
                           CAST(ROUND((CAST(Score AS NUMERIC) / total) * 100, 1) AS FLOAT) AS pct
                    FROM PlayerCategories
                    WHERE cat_rn = 1
                    ORDER BY date ASC, game_id ASC
                    """
                )
                for gid, raw_date, pname, category, raw_ratio, pct in cursor.fetchall():
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": float(raw_ratio),
                            "display_score": float(pct),
                            "detail": category,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "all_rounder":
                cursor.execute(
                    """
                    WITH CategoryStats AS (
                        SELECT g.game_id, g.date, p.name,
                               CAST(s.bird AS FLOAT) AS c1,
                               CAST(s.bonus_card AS FLOAT) AS c2,
                               CAST(s.end_of_round_goals AS FLOAT) AS c3,
                               CAST(s.eggs AS FLOAT) AS c4,
                               CAST(s.food_on_cards AS FLOAT) AS c5,
                               CAST(s.tucked_cards AS FLOAT) AS c6
                        FROM game g
                        JOIN player_game_stats s ON g.game_id = s.game_id
                        JOIN player_info p ON s.player_id = p.player_id
                        WHERE p.name != 'Unknown' AND s.total > 0
                          AND s.bird IS NOT NULL AND s.bonus_card IS NOT NULL
                          AND s.end_of_round_goals IS NOT NULL AND s.eggs IS NOT NULL
                          AND s.food_on_cards IS NOT NULL AND s.tucked_cards IS NOT NULL
                    ),
                    Means AS (
                        SELECT game_id, date, name,
                               (c1 + c2 + c3 + c4 + c5 + c6) / 6.0 AS mean,
                               c1, c2, c3, c4, c5, c6
                        FROM CategoryStats
                    )
                    SELECT game_id, date, name,
                           (POWER(c1 - mean, 2) + POWER(c2 - mean, 2) + POWER(c3 - mean, 2) +
                            POWER(c4 - mean, 2) + POWER(c5 - mean, 2) + POWER(c6 - mean, 2)) / 6.0 AS variance
                    FROM Means
                    ORDER BY date ASC, game_id ASC
                    """
                )
                for gid, raw_date, pname, variance in cursor.fetchall():
                    raw_var = float(variance)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": raw_var,
                            "display_score": round(raw_var, 2),
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "skin_of_their_beak":
                cursor.execute(
                    """
                    WITH RankedScores AS (
                        SELECT g.game_id, g.date, p.name, s.total,
                               ROW_NUMBER() OVER(
                                   PARTITION BY g.game_id
                                   ORDER BY s.total DESC,
                                            CASE WHEN g.winner_id = s.player_id THEN 1 ELSE 2 END ASC
                               ) AS place
                        FROM game g
                        JOIN player_game_stats s ON g.game_id = s.game_id
                        JOIN player_info p ON s.player_id = p.player_id
                        WHERE p.name != 'Unknown' AND s.total IS NOT NULL
                    )
                    SELECT r1.game_id, r1.date, r1.name, r1.total
                    FROM RankedScores r1
                    JOIN RankedScores r2 ON r1.game_id = r2.game_id AND r1.place = 1 AND r2.place = 2
                    WHERE r1.total = r2.total
                    ORDER BY r1.date ASC, r1.game_id ASC
                    """
                )
                for gid, raw_date, pname, score in cursor.fetchall():
                    val = int(score)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "traditionalist":
                cursor.execute(
                    """
                    SELECT g.game_id, g.date, p.name, s.total
                    FROM game g
                    JOIN player_game_stats s ON g.game_id = s.game_id
                    JOIN player_info p ON s.player_id = p.player_id
                    WHERE p.name != 'Unknown' AND s.nectar = 0 AND s.total > 0
                    ORDER BY g.date ASC, g.game_id ASC
                    """
                )
                for gid, raw_date, pname, score in cursor.fetchall():
                    val = int(score)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )

            elif metric_key == "egg_carton":
                cursor.execute(
                    """
                    WITH GameMinBirds AS (
                        SELECT game_id, MIN(bird) AS min_bird
                        FROM player_game_stats
                        GROUP BY game_id
                    )
                    SELECT g.game_id, g.date, p.name, s.total
                    FROM game g
                    JOIN player_game_stats s ON g.game_id = s.game_id
                    JOIN player_info p ON s.player_id = p.player_id
                    JOIN GameMinBirds gmb ON g.game_id = gmb.game_id
                    WHERE g.winner_id = s.player_id
                      AND s.bird = gmb.min_bird
                      AND p.name != 'Unknown'
                      AND s.total > 0
                    ORDER BY g.date ASC, g.game_id ASC
                    """
                )
                for gid, raw_date, pname, score in cursor.fetchall():
                    val = int(score)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                            "exact_ts": to_iso_timestamp(raw_date)
                        }
                    )
            elif metric_key in ("elo", "evo"):
                label = "Highest EVO"
                unit = "EVO"
                description = "Every milestone where a player reached a new all-time peak EVO rating."

                cursor.execute(
                    """
                    WITH EloProgression AS (
                        SELECT g.game_id, g.date, p.name,
                            COALESCE(s.elo_change, 0) AS elo_change,
                            1000.0 + SUM(COALESCE(s.elo_change, 0)) OVER (
                                PARTITION BY s.player_id
                                ORDER BY g.date ASC, g.game_id ASC
                                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                            ) AS rating
                        FROM game g
                        JOIN player_game_stats s ON g.game_id = s.game_id
                        JOIN player_info p ON s.player_id = p.player_id
                        WHERE p.name != 'Unknown'
                    )
                    SELECT game_id, date, name, ROUND(rating::numeric)::int AS evo
                    FROM EloProgression
                    WHERE elo_change != 0
                    ORDER BY date ASC, game_id ASC
                    """
                )
                for gid, raw_date, pname, evo in cursor.fetchall():
                    val = int(evo)
                    entries.append(
                        {
                            "game_id": gid,
                            "date_obj": to_date(raw_date),
                            "exact_ts": to_iso_timestamp(raw_date),
                            "player": pname,
                            "raw_value": val,
                            "display_score": val,
                        }
                    )
        else:
            raise HTTPException(status_code=400, detail=f"Unknown record metric: {req.metric}")

    finally:
        cursor.close()
        conn.close()

    history = build_progression(entries, direction, req.interval)

    return {
        "metric": metric_key,
        "label": label,
        "unit": unit,
        "direction": direction,
        "description": description,
        "history": history,
    }