"""경로 검색 결과를 DB에 저장하고 경로마다 routeId를 붙이는 미들웨어.

승진님 경로 라우터(drivepick_fastapi.py)는 고치지 않고,
POST /api/routes 응답이 나갈 때 가로채서
  1) search_requests에 검색 조건 한 줄
  2) routes에 경로마다 한 줄 (점수 7개, 좌표 포함)
을 저장한 뒤, 응답의 각 경로에 "routeId"(정수)를, 응답 전체에 "requestId"를 붙입니다.
저장이 실패해도 검색 결과는 그대로 돌려줍니다.
"""
import json

from starlette.concurrency import run_in_threadpool

from database import SCORE_COLUMNS, connect
from security import user_id_from_header


def _score(value):
    if isinstance(value, (int, float)) and 0 <= value <= 1:
        return float(value)
    return None


def _place(body, key):
    place = body.get(key) if isinstance(body, dict) else None
    if not isinstance(place, dict):
        return None, None, None
    lat, lng = place.get("position") or (None, None)
    return place.get("name") or ("출발지" if key == "start" else "목적지"), lat, lng


def save_search(request_body, response_body, user_id):
    """검색 조건과 결과 경로를 저장하고, routeId가 붙은 응답을 돌려줌"""
    routes = response_body.get("routes") or []
    if not routes:
        return response_body
    mode = request_body.get("mode", "destination")
    start_name, start_lat, start_lng = _place(request_body, "start")
    end_name, end_lat, end_lng = (None, None, None) if mode == "loop" else _place(request_body, "end")
    duration = request_body.get("durationMin", 60) if mode == "loop" else request_body.get("durationMin")
    request_options = request_body.get("options", {})
    if mode == "loop":
        request_options = dict(request_options or request_body.get("loopOptions") or {})
        if request_body.get("waypoint") is not None:
            request_options["waypoint"] = request_body["waypoint"]
    db = connect()
    try:
        with db:
            cur = db.execute(
                """INSERT INTO search_requests (user_id, mode, start_name, start_lat, start_lng,
                       end_name, end_lat, end_lng, options_json, duration_min)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, mode, start_name, start_lat, start_lng,
                 end_name, end_lat, end_lng, json.dumps(request_options, ensure_ascii=False),
                 duration),
            )
            request_id = cur.lastrowid
            for route in routes:
                scores = route.get("scores") or {}
                columns = [SCORE_COLUMNS[k] for k in SCORE_COLUMNS]
                values = [_score(scores.get(k)) for k in SCORE_COLUMNS]
                # 화면에 다시 보여줄 때 필요한 나머지 정보 (특징 문구, 도로 이름, 추천 이유)
                card_fields = ("features", "roads", "reason", "shapeScore", "repeatedRoadPct", "durationIsExample",
                               "scoreCoverage", "observedScores", "preferenceScores", "rfReady", "rfFeatures", "rfFeatureSchema", "detourPct", "timeIncreasePct", "preferenceImprovement",
                               "legs", "waypoint", "loopOptions", "loopEvaluation", "tags", "requestedDurationMin",
                               "narrowMetresOutsideAccess", "alleyMetresOutsideAccess")
                card = {k: route[k] for k in card_fields if k in route}
                cur = db.execute(
                    f"""INSERT INTO routes (request_id, route_key, name, distance_m, duration_min,
                            {", ".join(columns)}, coords_json, card_json)
                        VALUES (?, ?, ?, ?, ?, {", ".join("?" * len(columns))}, ?, ?)""",
                    (request_id, route["id"], route.get("name", route["id"]),
                     float(route["distanceKm"]) * 1000, route.get("durationMin"),
                     *values, json.dumps(route.get("coords", [])), json.dumps(card, ensure_ascii=False)),
                )
                route["routeId"] = cur.lastrowid
    finally:
        db.close()
    response_body["requestId"] = request_id
    return response_body


class RouteSaver:
    """POST /api/routes 응답만 가로채는 ASGI 미들웨어"""

    def __init__(self, app, max_body_bytes):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/routes":
            await self.app(scope, receive, send)
            return

        request_bytes = bytearray()

        async def capture_request():
            nonlocal request_bytes
            message = await receive()
            if message["type"] == "http.request" and request_bytes is not None:
                chunk = message.get("body", b"")
                if len(request_bytes) + len(chunk) > self.max_body_bytes:
                    request_bytes = None
                else:
                    request_bytes.extend(chunk)
            return message

        # 2) 응답을 모아 두었다가 routeId를 붙여서 보냄
        start, parts = None, []

        async def capture(message):
            nonlocal start
            if message["type"] == "http.response.start":
                start = message
                return
            if message["type"] != "http.response.body":
                await send(message)
                return
            parts.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(parts)
            if start["status"] == 200 and request_bytes is not None:
                body = await run_in_threadpool(self.attach_ids, scope, request_bytes, body)
            headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, capture_request, capture)

    @staticmethod
    def attach_ids(scope, request_bytes, response_bytes):
        try:
            request_body = json.loads(request_bytes)
            response_body = json.loads(response_bytes)
            headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            user_id = user_id_from_header(headers.get("authorization"))
            response_body = save_search(request_body, response_body, user_id)
            return json.dumps(response_body, ensure_ascii=False).encode()
        except Exception as error:  # 저장에 실패해도 검색 결과는 그대로
            print(f"[DrivePick] 경로 저장 실패: {error!r}")
            return response_bytes
