import os
from collections import OrderedDict
from datetime import date, datetime, timedelta
from typing import Literal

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

# Allowlist mapping URL slugs -> safe PostgreSQL column names
METRIC_COLUMNS = {
    "total": ("total", "Total Score"),
    "bird": ("bird", "Bird Points"),
    "bonus_card": ("bonus_card", "Bonus Card Points"),
    "end_of_round_goals": ("end_of_round_goals", "End of Round Goals"),
    "eggs": ("eggs", "Eggs"),
    "food": ("food_on_cards", "Food on Cards"),
    "food_on_cards": ("food_on_cards", "Food on Cards"),
    "tucked": ("tucked_cards", "Tucked Cards"),
    "tucked_cards": ("tucked_cards", "Tucked Cards"),
    "nectar": ("nectar", "Nectar"),
}


class RecordHistoryRequest(BaseModel):
    metric: str
    interval: Literal["game", "day", "week", "month", "year", "all"] = "game"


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


@router.post("/api/record-history")
def get_record_history(req: RecordHistoryRequest):
    metric_key = req.metric.lower().strip()
    if metric_key not in METRIC_COLUMNS:
        raise HTTPException(status_code=400, detail=f"Unknown record metric: {req.metric}")

    column_name, label = METRIC_COLUMNS[metric_key]

    conn = psycopg2.connect(
        host=SERVER, dbname=DATABASE, user=USERNAME, password=PASSWORD
    )
    cursor = conn.cursor()

    try:
        # Fetch every game's player scores in chronological order
        cursor.execute(
            f"""
            SELECT g.game_id, g.date, p.name, COALESCE(s.{column_name}, 0) AS score
            FROM game g
            JOIN player_game_stats s ON g.game_id = s.game_id
            JOIN player_info p ON s.player_id = p.player_id
            WHERE p.name != 'Unknown'
            ORDER BY g.date ASC, g.game_id ASC
            """
        )
        rows = cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

    # Group rows by game so ties within the same match are handled together
    games: OrderedDict[str, dict] = OrderedDict()
    for game_id, raw_date, player_name, score in rows:
        game_day = raw_date.date() if isinstance(raw_date, datetime) else raw_date
        if game_id not in games:
            games[game_id] = {"date": game_day, "entries": []}
        games[game_id]["entries"].append((player_name, int(score)))

    # Walk chronologically and keep only times the record was strictly beaten
    current_best = 0
    milestones = []

    for game_id, info in games.items():
        game_max = max(score for _, score in info["entries"])
        if game_max > current_best:
            holders = sorted(
                {name for name, score in info["entries"] if score == game_max}
            )
            previous_best = current_best
            current_best = game_max
            milestones.append(
                {
                    "game_id": game_id,
                    "date_obj": info["date"],
                    "exactDate": info["date"].isoformat(),
                    "score": game_max,
                    "previousScore": previous_best,
                    "player": ", ".join(holders),
                }
            )

    # Group milestones by the requested interval (keeping the highest record per bucket)
    buckets: OrderedDict[str, dict] = OrderedDict()
    for m in milestones:
        bucket_key, axis_label = get_bucket(m["date_obj"], req.interval, m["game_id"])
        buckets[bucket_key] = {
            "label": axis_label,
            "exactDate": m["exactDate"],
            "score": m["score"],
            "previousScore": m["previousScore"],
            "player": m["player"],
        }

    return {
        "metric": metric_key,
        "label": label,
        "history": list(buckets.values()),
    }