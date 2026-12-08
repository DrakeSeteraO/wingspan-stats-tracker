import os
import psycopg2
from dotenv import load_dotenv
from elo_utils import recalculate_all_elo

load_dotenv()
SERVER = os.getenv("SERVER")
DATABASE = os.getenv("DATABASE", "wingspan_db")
USERNAME = os.getenv("UPLOAD_USERNAME")
PASSWORD = os.getenv("UPLOAD_PASSWORD")


def main():
    print("🔌 Connecting to PostgreSQL...")
    conn = psycopg2.connect(
        host=SERVER, dbname=DATABASE, user=USERNAME, password=PASSWORD
    )
    cursor = conn.cursor()

    try:
        print("🧮 Recalculating EVO across all historical games...")
        ratings = recalculate_all_elo(cursor)
        conn.commit()

        cursor.execute(
            "SELECT player_id, name FROM player_info WHERE name != 'Unknown'"
        )
        names = dict(cursor.fetchall())

        print("\n🏆 Current EVO Standings:")
        standings = sorted(
            [(names[pid], r) for pid, r in ratings.items() if pid in names],
            key=lambda x: x[1],
            reverse=True,
        )
        for rank, (name, rating) in enumerate(standings, 1):
            print(f"  {rank}. {name:<15} {round(rating)} ({rating:.2f})")

        print("\n✅ Database elo_change values updated!")
    except Exception as e:
        conn.rollback()
        print(f"❌ Failed to recalculate EVO: {e}")
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    main()
