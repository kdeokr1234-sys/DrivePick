"""별점, 내 경로(저장), 공유 링크."""
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database import SCORE_COLUMNS, connect
from security import optional_user_id, require_user_id

router = APIRouter()


class RatingBody(BaseModel):
    routeId: int
    stars: int


class SaveBody(BaseModel):
    routeId: int
    memo: str | None = None


class ShareBody(BaseModel):
    routeId: int


def find_route(db, route_id):
    row = db.execute("SELECT * FROM routes WHERE route_id = ?", (route_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "경로를 찾을 수 없어요. 다시 검색해 주세요.")
    return row


def route_json(row):
    """DB의 경로 한 줄 → 프론트 경로 카드 형식"""
    card = json.loads(row["card_json"] or "{}")
    scores = {key: row[column] for key, column in SCORE_COLUMNS.items()}
    return {
        "id": row["route_key"],
        "routeId": row["route_id"],
        "name": row["name"],
        "distanceKm": round(row["distance_m"] / 1000, 2),
        "durationMin": row["duration_min"],
        "coords": json.loads(row["coords_json"]),
        "scores": scores,
        "isMock": False,
        **card,
    }


# ---------- 별점 ----------
@router.post("/api/ratings")
def rate(body: RatingBody, user_id: int = Depends(require_user_id)):
    if not 1 <= body.stars <= 5:
        raise HTTPException(400, "별점은 1~5 사이로 골라 주세요.")
    db = connect()
    try:
        find_route(db, body.routeId)
        with db:
            # 같은 경로를 다시 평가하면 덮어쓰기
            db.execute(
                """INSERT INTO ratings (user_id, route_id, stars) VALUES (?, ?, ?)
                   ON CONFLICT(user_id, route_id) DO UPDATE SET stars = excluded.stars, rated_at = datetime('now')""",
                (user_id, body.routeId, body.stars),
            )
    finally:
        db.close()
    return {"routeId": body.routeId, "stars": body.stars}


# ---------- 내 경로 ----------
@router.post("/api/me/routes")
def save_route(body: SaveBody, user_id: int = Depends(require_user_id)):
    memo = (body.memo or "").strip()[:100] or None
    db = connect()
    try:
        find_route(db, body.routeId)
        with db:
            db.execute(
                """INSERT INTO saved_routes (user_id, route_id, memo) VALUES (?, ?, ?)
                   ON CONFLICT(user_id, route_id) DO UPDATE SET memo = excluded.memo""",
                (user_id, body.routeId, memo),
            )
    finally:
        db.close()
    return {"routeId": body.routeId, "saved": True, "memo": memo}


@router.delete("/api/me/routes/{route_id}")
def unsave_route(route_id: int, user_id: int = Depends(require_user_id)):
    db = connect()
    try:
        with db:
            db.execute("DELETE FROM saved_routes WHERE user_id = ? AND route_id = ?", (user_id, route_id))
    finally:
        db.close()
    return {"routeId": route_id, "saved": False}


@router.get("/api/me/routes")
def my_routes(user_id: int = Depends(require_user_id)):
    """내가 저장했거나 별점을 준 경로 (최근 것부터)"""
    db = connect()
    try:
        rows = db.execute(
            """SELECT r.*, q.start_name, q.end_name, q.mode, q.duration_min AS requested_duration_min,
                      s.memo, s.saved_at, a.stars, a.rated_at,
                      (s.route_id IS NOT NULL) AS saved
               FROM routes r
               JOIN search_requests q ON q.request_id = r.request_id
               LEFT JOIN saved_routes s ON s.route_id = r.route_id AND s.user_id = ?
               LEFT JOIN ratings a ON a.route_id = r.route_id AND a.user_id = ?
               WHERE s.route_id IS NOT NULL OR a.route_id IS NOT NULL
               ORDER BY max(coalesce(s.saved_at, ''), coalesce(a.rated_at, '')) DESC, r.route_id DESC""",
            (user_id, user_id),
        ).fetchall()
    finally:
        db.close()
    return {
        "routes": [
            {
                **route_json(row),
                "startName": row["start_name"],
                "endName": row["end_name"],
                "mode": row["mode"],
                "requestedDurationMin": row["requested_duration_min"],
                "saved": bool(row["saved"]),
                "memo": row["memo"],
                "stars": row["stars"],
            }
            for row in rows
        ]
    }


# ---------- 공유 링크 ----------
@router.post("/api/shares")
def create_share(body: ShareBody, user_id: int | None = Depends(optional_user_id)):
    db = connect()
    try:
        route = find_route(db, body.routeId)
        with db:
            while True:  # 무작위 8자 코드 (겹치면 다시 뽑기)
                code = secrets.token_urlsafe(6)
                if not db.execute("SELECT 1 FROM shares WHERE share_code = ?", (code,)).fetchone():
                    break
            db.execute(
                "INSERT INTO shares (share_code, request_id, route_id, created_by) VALUES (?, ?, ?, ?)",
                (code, route["request_id"], body.routeId, user_id),
            )
    finally:
        db.close()
    return {"code": code, "path": f"/?share={code}"}


@router.get("/api/shares/{code}")
def open_share(code: str):
    db = connect()
    try:
        share = db.execute("SELECT * FROM shares WHERE share_code = ?", (code,)).fetchone()
        if share is None:
            raise HTTPException(404, "공유 링크를 찾을 수 없어요.")
        req = db.execute("SELECT * FROM search_requests WHERE request_id = ?", (share["request_id"],)).fetchone()
        routes = db.execute(
            "SELECT * FROM routes WHERE request_id = ? ORDER BY route_id", (share["request_id"],)
        ).fetchall()
    finally:
        db.close()
    selected = next((r["route_key"] for r in routes if r["route_id"] == share["route_id"]), None)
    end = None
    if req["end_lat"] is not None:
        end = {"name": req["end_name"], "position": [req["end_lat"], req["end_lng"]]}
    return {
        "code": code,
        "request": {
            "mode": req["mode"],
            "start": {"name": req["start_name"], "position": [req["start_lat"], req["start_lng"]]},
            "end": end,
            "options": json.loads(req["options_json"]),
            "durationMin": req["duration_min"],
        },
        "routes": [route_json(r) for r in routes],
        "selectedRouteId": selected,
    }
