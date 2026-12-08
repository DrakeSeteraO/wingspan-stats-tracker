from fastapi import APIRouter, HTTPException
from typing import List
import psycopg2
from psycopg2.extras import RealDictCursor
import os
from dotenv import load_dotenv

from pi_backend.schema import TrendRequest, TrendRecord

router = APIRouter()

load_dotenv()

SERVER = os.getenv('SERVER')
DATABASE = os.getenv('DATABASE')
USERNAME = os.getenv('API_USERNAME')
PASSWORD = os.getenv('API_PASSWORD')


@router.post("/api/trend", response_model=List[TrendRecord], response_model_exclude_none=True)
def get_stats(request: TrendRequest):

    # Security Allowlists
    allowed_scores = {
        'total': 'total',
        'elo': 'elo',
        'evo': 'elo',
        'bird': 'bird',
        'bonus_card': 'bonus_card',
        'end_of_round_goals': 'end_of_round_goals',
        'eggs': 'eggs',
        'food': 'food_on_cards',
        'tucked': 'tucked_cards',
        'nectar': 'nectar',
        'wins': 'wins'
    }

    allowed_handlers = {
        'sum': 'SUM',
        'avg': 'AVG',
        'min': 'MIN',
        'max': 'MAX',
        'cumulative': 'SUM'
    }

    allowed_intervals = {
        'game': 'g.game_id',
        'day': 'CAST(g.date AS DATE)',
        'week': "CAST(DATE_TRUNC('week', g.date) AS DATE)",
        'month': "TO_CHAR(g.date, 'YYYY-MM')",
        'year': "TO_CHAR(g.date, 'YYYY')",
        'all': "'All-Time'"
    }

    # Validate Inputs
    req_score = request.score.lower()
    req_handler = request.handler.lower()
    req_interval = request.interval.lower()

    safe_score = allowed_scores.get(req_score, 'total')
    safe_handler = allowed_handlers.get(req_handler, 'SUM')
    safe_group_interval = allowed_intervals.get(req_interval, 'g.game_id')

    if not safe_score or not safe_handler or not safe_group_interval:
        raise HTTPException(status_code=400, detail="Invalid score, handler, or interval parameter.")

    # --- Generate the Sequential Numbering for Games ---
    if req_interval == 'game':
        safe_select_interval = "ROW_NUMBER() OVER(PARTITION BY p.username ORDER BY MAX(g.date), g.game_id)"
    else:
        safe_select_interval = safe_group_interval

    # --- Determine Table Source & Aggregation Expression ---
    where_conditions = []
    query_params = []

    if safe_score == 'wins':
        table_source = """(
            SELECT *,
                   CASE WHEN RANK() OVER(PARTITION BY game_id ORDER BY total DESC) = 1 THEN 1 ELSE 0 END AS wins
            FROM player_game_stats
        ) s"""
        score_expr = f"{safe_handler}(s.wins)"
    elif safe_score == 'elo':
        table_source = """(
            SELECT
                pgs.*,
                1000.0 + SUM(COALESCE(pgs.elo_change, 0)) OVER (
                    PARTITION BY pgs.player_id
                    ORDER BY gm.date ASC, gm.game_id ASC
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS elo
            FROM player_game_stats pgs
            JOIN game gm ON pgs.game_id = gm.game_id
        ) s"""
        # Exclude bot games (where every player had 0 elo_change) while keeping 0.0 middle placements
        where_conditions.append("p.name != 'Unknown'")
        where_conditions.append(
            "EXISTS (SELECT 1 FROM player_game_stats s2 WHERE s2.game_id = g.game_id AND s2.elo_change != 0)"
        )

        # For sum/cumulative, show end-of-period EVO rather than summing ~1000-pt ratings together
        if req_handler in ('sum', 'cumulative'):
            score_expr = "ROUND((ARRAY_AGG(s.elo ORDER BY g.date DESC, g.game_id DESC))[1]::numeric, 1)::float"
        else:
            score_expr = f"ROUND({safe_handler}(s.elo)::numeric, 1)::float"
    else:
        table_source = "player_game_stats s"
        score_expr = f"{safe_handler}(s.{safe_score})"

    if request.players:
        placeholders = ", ".join(["%s"] * len(request.players))
        where_conditions.append(f"p.name IN ({placeholders})")
        query_params.extend(request.players)

    where_clause = f"WHERE {' AND '.join(where_conditions)}" if where_conditions else ""

    if req_interval in ['all', 'all-time']:
        group_by_clause = "GROUP BY p.username, p.name"
        order_by_clause = "ORDER BY p.username"
    else:
        group_by_clause = f"GROUP BY {safe_group_interval}, p.username, p.name"
        order_by_clause = "ORDER BY time_interval"

    sql_query = f"""
        SELECT
            {safe_select_interval} AS time_interval,
            p.username,
            p.name,
            {score_expr} AS calculated_score
        FROM {table_source}
        JOIN game g ON s.game_id = g.game_id
        JOIN player_info p ON s.player_id = p.player_id
        {where_clause}
        {group_by_clause}
        {order_by_clause};
    """

    try:
        conn = psycopg2.connect(host=SERVER, user=USERNAME, password=PASSWORD, dbname=DATABASE)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        if query_params:
            cursor.execute(sql_query, tuple(query_params))
        else:
            cursor.execute(sql_query)

        results = cursor.fetchall()
        conn.close()

        # --- Reformat Data for Frontend Graph ---
        formatted_dict = {}

        if req_score == 'total':
            metric_key = 'totalPoints'
        elif safe_score == 'elo':
            metric_key = 'elo'
        else:
            metric_key = request.score

        # EVO is already cumulative in SQL; don't re-add ~1000-pt ratings in Python
        is_cumulative = req_handler == 'cumulative' and safe_score != 'elo'
        running_totals = {}

        for row in results:
            interval = row['time_interval']

            if interval not in formatted_dict:
                formatted_dict[interval] = {
                    "date": str(interval),
                    "winner": None,
                    "_max_score": -float('inf'),
                    "results": []
                }

            score = row['calculated_score'] if row['calculated_score'] is not None else 0
            player_name = row['name']

            if is_cumulative:
                running_totals[player_name] = running_totals.get(player_name, 0) + score
                display_score = running_totals[player_name]
            else:
                display_score = score

            formatted_dict[interval]["results"].append({
                "player": player_name,
                metric_key: display_score
            })

            if display_score > formatted_dict[interval]["_max_score"]:
                formatted_dict[interval]["_max_score"] = display_score
                formatted_dict[interval]["winner"] = player_name

        final_output = []

        for index, (_, data) in enumerate(formatted_dict.items(), start=1):
            del data["_max_score"]

            final_output.append({
                "id": index,
                **data
            })

        return final_output

    except Exception as e:
        print(f"Database Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))