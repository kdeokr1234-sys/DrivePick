"""DrivePick SQLite DB: 테이블 만들기와 연결.

DB 파일 하나를 승진님 경로 라우터와 같이 씁니다.
(user_preferences, route_comparisons 테이블은 승진님 drivepick_fastapi.py가 만듭니다.)
"""
import os
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = None  # configure()에서 정함

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    login_id      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    nickname      TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS search_requests (
    request_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER REFERENCES users(user_id),
    mode         TEXT NOT NULL CHECK (mode IN ('destination', 'loop')),
    start_name   TEXT NOT NULL,
    start_lat    REAL NOT NULL,
    start_lng    REAL NOT NULL,
    end_name     TEXT,
    end_lat      REAL,
    end_lng      REAL,
    options_json TEXT NOT NULL DEFAULT '{}',
    duration_min INTEGER,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS routes (
    route_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id     INTEGER NOT NULL REFERENCES search_requests(request_id) ON DELETE CASCADE,
    route_key      TEXT NOT NULL,
    name           TEXT NOT NULL,
    distance_m     REAL NOT NULL CHECK (distance_m > 0),
    duration_min   REAL,
    green_score    REAL CHECK (green_score    BETWEEN 0 AND 1),
    water_score    REAL CHECK (water_score    BETWEEN 0 AND 1),
    curve_score    REAL CHECK (curve_score    BETWEEN 0 AND 1),
    straight_score REAL CHECK (straight_score BETWEEN 0 AND 1),
    calm_score     REAL CHECK (calm_score     BETWEEN 0 AND 1),
    tree_score     REAL CHECK (tree_score     BETWEEN 0 AND 1),
    culture_score  REAL CHECK (culture_score  BETWEEN 0 AND 1),
    coords_json    TEXT NOT NULL,
    card_json      TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (request_id, route_key)
);

CREATE TABLE IF NOT EXISTS ratings (
    rating_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(user_id),
    route_id   INTEGER NOT NULL REFERENCES routes(route_id),
    stars      INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    rated_at   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, route_id)
);

CREATE TABLE IF NOT EXISTS saved_routes (
    user_id   INTEGER NOT NULL REFERENCES users(user_id),
    route_id  INTEGER NOT NULL REFERENCES routes(route_id),
    memo      TEXT,
    saved_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, route_id)
);

CREATE TABLE IF NOT EXISTS shares (
    share_code TEXT PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES search_requests(request_id),
    route_id   INTEGER NOT NULL REFERENCES routes(route_id),
    created_by INTEGER REFERENCES users(user_id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_requests_user ON search_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_routes_request ON routes(request_id);
CREATE INDEX IF NOT EXISTS idx_ratings_user ON ratings(user_id);
"""

# 엔진 점수 이름 → DB 컬럼 이름 (DB 초안 문서의 매핑표)
SCORE_COLUMNS = {
    "green": "green_score",
    "water": "water_score",
    "tree": "tree_score",
    "culture": "culture_score",
    "smooth": "calm_score",
    "curve": "curve_score",
    "straight": "straight_score",
}


def configure(db_path=None):
    """DB 파일 위치 정하기: 인자 > 환경변수 DRIVEPICK_DB > 이 폴더의 drivepick.sqlite3"""
    global DB_PATH
    DB_PATH = Path(db_path or os.environ.get("DRIVEPICK_DB", HERE / "drivepick.sqlite3")).resolve()
    return DB_PATH


def connect():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    db = connect()
    try:
        db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(search_requests)")}
            if "hidden" not in columns:
                db.execute("ALTER TABLE search_requests ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
    finally:
        db.close()
