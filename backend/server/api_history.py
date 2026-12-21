"""최근 검색 기록: 내가 검색했던 경로 다시 보기, 지우기.

로그인한 상태에서 검색하면 route_saver.py가 search_requests에 user_id와 함께 저장합니다.
기록을 지우면 화면에서만 사라지고(hidden = 1), 그 검색에서 준 별점은 RF 학습용으로 남습니다.
"""
import json

from fastapi import APIRouter, Depends, HTTPException

from api_my_routes import route_json
from database import connect
from security import require_user_id

router = APIRouter()
HISTORY_LIMIT = 30


@router.get("/api/me/history")
def history(user_id: int = Depends(require_user_id)):
    """최근 검색 30개 (최근 것부터). 좌표는 빼고 요약만"""
    db = connect()
    try:
        rows = db.execute(
            """SELECT q.*, count(r.route_id) AS route_count
               FROM search_requests q
               LEFT JOIN routes r ON r.request_id = q.request_id
               WHERE q.user_id = ? AND q.hidden = 0
               GROUP BY q.request_id
               HAVING route_count > 0
               ORDER BY q.request_id DESC
               LIMIT ?""",
            (user_id, HISTORY_LIMIT),
        ).fetchall()
    finally:
        db.close()
    return {
        "history": [
            {
                "requestId": row["request_id"],
                "mode": row["mode"],
                "startName": row["start_name"],
                "endName": row["end_name"],
                "options": json.loads(row["options_json"] or "{}"),
                "durationMin": row["duration_min"],
                "routeCount": row["route_count"],
                "searchedAt": row["created_at"],  # UTC, 'YYYY-MM-DD HH:MM:SS'
            }
            for row in rows
        ]
    }


def find_my_request(db, user_id, request_id):
    row = db.execute(
        "SELECT * FROM search_requests WHERE request_id = ? AND user_id = ? AND hidden = 0",
        (request_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "검색 기록을 찾을 수 없어요.")
    return row


@router.get("/api/me/history/{request_id}")
def open_history(request_id: int, user_id: int = Depends(require_user_id)):
    """검색 기록 하나를 다시 열기: 공유 링크(/api/shares/{code})와 같은 형식"""
    db = connect()
    try:
        req = find_my_request(db, user_id, request_id)
        routes = db.execute(
            "SELECT * FROM routes WHERE request_id = ? ORDER BY route_id", (request_id,)
        ).fetchall()
    finally:
        db.close()
    end = None
    if req["end_lat"] is not None:
        end = {"name": req["end_name"], "position": [req["end_lat"], req["end_lng"]]}
    return {
        "request": {
            "mode": req["mode"],
            "start": {"name": req["start_name"], "position": [req["start_lat"], req["start_lng"]]},
            "end": end,
            "options": json.loads(req["options_json"] or "{}"),
            "durationMin": req["duration_min"],
        },
        "routes": [route_json(r) for r in routes],
        "selectedRouteId": routes[0]["route_key"] if routes else None,
    }


@router.delete("/api/me/history/{request_id}")
def delete_history(request_id: int, user_id: int = Depends(require_user_id)):
    db = connect()
    try:
        find_my_request(db, user_id, request_id)
        with db:
            db.execute("UPDATE search_requests SET hidden = 1 WHERE request_id = ?", (request_id,))
    finally:
        db.close()
    return {"requestId": request_id, "deleted": True}


@router.delete("/api/me/history")
def clear_history(user_id: int = Depends(require_user_id)):
    db = connect()
    try:
        with db:
            cur = db.execute(
                "UPDATE search_requests SET hidden = 1 WHERE user_id = ? AND hidden = 0", (user_id,)
            )
    finally:
        db.close()
    return {"deleted": cur.rowcount}
