
from pathlib import Path
from contextlib import closing

import sqlite3
import json
import pandas as pd

from drivepick_rf_v2 import FEATURES, prepare_features

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "drivepick_feedback_v2.sqlite"

MIN_RATINGS = 20
MIN_ROUTES = 8


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS feedback_v2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                route_id TEXT NOT NULL,
                trip_group TEXT NOT NULL,
                preset TEXT NOT NULL,
                stars INTEGER NOT NULL
                    CHECK(stars BETWEEN 1 AND 5),
                features_json TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, route_id)
            )
        """)
        db.commit()


def save_rating(user_id, route_id, trip_group, preset,
                stars, features):

    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Invalid user_id")

    if type(stars) is not int or stars not in range(1, 6):
        raise ValueError("Invalid stars")

    if not route_id or not trip_group:
        raise ValueError("Route identity required")

    X = prepare_features(
        pd.DataFrame([features])
    ).iloc[0]

    values = {
        key: None if pd.isna(X[key])
        else float(X[key])
        for key in FEATURES
    }

    with closing(sqlite3.connect(DB_PATH)) as db:
        db.execute("""
            INSERT INTO feedback_v2
            (user_id, route_id, trip_group,
             preset, stars, features_json)
            VALUES (?, ?, ?, ?, ?, ?)

            ON CONFLICT(user_id, route_id)
            DO UPDATE SET
                stars = excluded.stars,
                features_json = excluded.features_json,
                updated_at = CURRENT_TIMESTAMP
        """, (
            user_id, route_id, trip_group,
            preset, stars,
            json.dumps(values, allow_nan=False)
        ))
        db.commit()


def training_rows(user_id):

    with closing(sqlite3.connect(DB_PATH)) as db:
        db.row_factory = sqlite3.Row

        rows = db.execute("""
            SELECT route_id, trip_group,
                   stars, features_json
            FROM feedback_v2
            WHERE user_id = ?
            ORDER BY route_id
        """, (user_id,)).fetchall()

    return [
        {
            "route_id": row["route_id"],
            "trip_group": row["trip_group"],
            "stars": row["stars"],
            "features": json.loads(
                row["features_json"]
            )
        }
        for row in rows
    ]


def data_status(user_id):

    rows = training_rows(user_id)

    status = {
        "rating_count": len(rows),
        "unique_routes": len({
            r["route_id"] for r in rows
        }),
        "different_ratings": len({
            r["stars"] for r in rows
        }),
        "trip_groups": len({
            r["trip_group"] for r in rows
        })
    }

    status["ml_ready"] = (
        status["rating_count"] >= MIN_RATINGS
        and status["unique_routes"] >= MIN_ROUTES
        and status["different_ratings"] >= 2
        and status["trip_groups"] >= 2
    )

    return status


if __name__ == "__main__":

    init_db()

    print("=== RF V2 Feedback Database ===")
    print("Database:", DB_PATH)
    print("User 1 status:", data_status(1))
    print("Database initialization completed")
