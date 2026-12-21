import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from runpy import run_path
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from drivepick_preference import recommend_route, update_weights


HERE = Path(__file__).resolve().parent
COOKIE = "drivepick_profile"
MAX_BODY_BYTES = 16_384
ROUTE_IDS = ("fastest", "scenery")
SHAPE_LABELS = {"straight": "직선", "curve": "곡선"}
ROUTE_LABELS = {
    "fastest": ("기본 경로", "green", "거리가 가장 짧은 경로예요."),
    "scenery": ("녹지 경로", "green", "녹지 점수가 높은 도로를 우선했어요."),
    "straight": ("직선 위주 경로", "straight", "곧게 뻗은 도로를 우선했어요."),
    "curve": ("곡선 위주 경로", "curve", "굴곡 점수가 높은 도로를 우선했어요."),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY,
    green_weight REAL NOT NULL DEFAULT 0,
    distance_weight REAL NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS route_comparisons (
    comparison_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES user_preferences(user_id),
    a_distance_km REAL NOT NULL,
    a_green_score REAL NOT NULL,
    b_distance_km REAL NOT NULL,
    b_green_score REAL NOT NULL,
    selected_route_id TEXT CHECK (selected_route_id IN ('fastest', 'scenery'))
);
"""


def position(body, key):
    place = body.get(key)
    coords = place.get("position") if isinstance(place, dict) else None
    if not isinstance(coords, list) or len(coords) != 2:
        raise ValueError("출발지와 목적지의 좌표를 보내 주세요.")
    lat, lng = coords
    if type(lat) not in (int, float) or type(lng) not in (int, float):
        raise ValueError("좌표는 숫자로 보내 주세요.")
    if not (37.40 <= lat <= 37.72 and 126.75 <= lng <= 127.20):
        raise ValueError("서울 범위 안에서 출발지와 목적지를 선택해 주세요.")
    return lat, lng


def route_card(route, route_id, shape=None):
    name, score, reason = ROUTE_LABELS[route_id]
    label = SHAPE_LABELS.get(score, "녹지")
    card = {
        "id": route_id,
        "name": name,
        "distanceKm": route["distance_km"],
        "durationMin": route["duration_min"],
        "isMock": False,
        "coords": route["coords"],
        "roads": [road["name"] for road in route["roads"]],
        "features": [f"{label} 점수 {route['scores'][score]:.2f}"],
        "reason": reason,
    }
    if shape is not None:
        card["shapeScore"] = route["scores"][shape]
        if shape != score:
            card["features"].append(f"{SHAPE_LABELS[shape]} 점수 {card['shapeScore']:.2f}")
    return card


def is_better_route(candidate, base, score):
    return (candidate["coords"] != base["coords"]
            and candidate["scores"][score] > base["scores"][score])


async def read_json(request: Request):
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json" and not (media_type.startswith("application/") and media_type.endswith("+json")):
        return None
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="요청 데이터가 너무 큽니다.")
        data.extend(chunk)
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


def api_error(message, status_code=400):
    return JSONResponse({"error": message}, status_code=status_code)


def no_account():
    return None


def create_routing_router(engine_path=None, db_path=None, *, get_current_user_id=None):
    """Load the route engine and create a router with optional verified account IDs."""
    engine_path = Path(engine_path or os.environ.get("DRIVEPICK_ENGINE", HERE / "1.py")).resolve()
    db_path = Path(db_path or os.environ.get("DRIVEPICK_DB", HERE / "drivepick.sqlite3")).resolve()
    use_account_ids = get_current_user_id is not None
    resolve_account_id = get_current_user_id if use_account_ids else no_account
    required_files = (engine_path, *(engine_path.parent / name for name in (
        "seoul_segments_final.gpkg", "seoul_nodes.gpkg", "restrictions.csv",
    )))
    missing = [str(path) for path in required_files if not path.is_file()]
    if missing:
        raise FileNotFoundError("경로 엔진 또는 데이터 파일을 찾을 수 없습니다.\n" + "\n".join(missing))

    engine = run_path(str(engine_path))
    shape_presets = engine.get("SHAPE_PRESETS", {})
    supported_presets = engine.get("PRESETS", {})
    find_routes = engine.get("find_routes")
    if find_routes is None:
        find_route = engine["find_route"]
        nearest_node = engine["nearest_node"]

        def find_routes(lat1, lon1, lat2, lon2, presets):
            if nearest_node(lat1, lon1) == nearest_node(lat2, lon2):
                raise ValueError("출발지와 목적지가 너무 가까워요.")
            return {
                preset: find_route(lat1, lon1, lat2, lon2, preset=preset)
                for preset in presets
            }

    def connect():
        db = sqlite3.connect(db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    with closing(connect()) as db, db:
        db.executescript(SCHEMA)

    def profile_id(request, account_id):
        if not use_account_ids:
            return request.cookies.get(COOKIE)
        if account_id is None:
            return None
        if type(account_id) not in (str, int) or account_id == "":
            raise TypeError("get_current_user_id must return a nonempty string, integer, or None")
        return str(account_id)

    router = APIRouter()

    @router.post("/api/routes")
    def routes(request: Request, body=Depends(read_json), account_id=Depends(resolve_account_id)):
        if not isinstance(body, dict) or body.get("mode") != "destination":
            return api_error("목적지 드라이브 요청을 보내 주세요.")

        options = body.get("options", {})
        if not isinstance(options, dict):
            return api_error("경로 옵션을 확인해 주세요.")
        scenery = options.get("scenery", [])
        shape = options.get("shape")
        if options.get("relaxed") or shape not in (None, "straight", "curve") or scenery not in ([], ["green"]):
            return api_error("현재 이 API에서 기본·직선·곡선·녹지 경로를 지원해요.")

        presets = ["최단"]
        shape_preset = shape_presets.get(shape)
        if shape is not None:
            if shape_preset not in supported_presets:
                return api_error(f"도로 데이터에 {SHAPE_LABELS[shape]} 점수가 준비되지 않았어요.", 503)
            presets.append(shape_preset)
        if scenery:
            presets.append("공원길")

        try:
            start = position(body, "start")
            end = position(body, "end")
            candidates = find_routes(*start, *end, presets=presets)
        except ValueError as error:
            return api_error(str(error))

        base = candidates["최단"]
        cards = [route_card(base, "fastest", shape)]
        notices = []
        green = candidates.get("공원길")
        if green is not None and not is_better_route(green, base, "green"):
            green = None
            notices.append("이 구간에서는 기본 경로보다 녹지 점수가 높은 후보를 찾지 못했어요.")

        shaped = candidates.get(shape_preset)
        if shaped is not None:
            label = SHAPE_LABELS[shape]
            if not is_better_route(shaped, base, shape):
                notices.append(f"이 구간에서는 기본 경로보다 {label} 점수가 높은 후보를 찾지 못했어요.")
            elif green is not None and shaped["coords"] == green["coords"]:
                notices.append(f"{label} 위주 경로와 녹지 경로가 같아서 한 번만 표시해요.")
            else:
                cards.append(route_card(shaped, shape, shape))

        if green is None:
            return {"routes": cards, "notices": notices, "comparison": None, "recommendedRouteId": cards[-1]["id"]}

        cards.append(route_card(green, "scenery", shape))
        user_id = profile_id(request, account_id)
        if use_account_ids and user_id is None:
            return {"routes": cards, "notices": notices, "comparison": None, "recommendedRouteId": "fastest"}

        comparison_id = token_urlsafe(24)
        set_guest_cookie = False
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            profile = db.execute(
                "SELECT * FROM user_preferences WHERE user_id = ?", (user_id,)
            ).fetchone()
            if profile is None:
                if not use_account_ids:
                    user_id = token_urlsafe(24)
                    set_guest_cookie = True
                db.execute("INSERT INTO user_preferences (user_id) VALUES (?)", (user_id,))
                profile = db.execute(
                    "SELECT * FROM user_preferences WHERE user_id = ?", (user_id,)
                ).fetchone()
            db.execute(
                """INSERT INTO route_comparisons (
                    comparison_id, user_id, a_distance_km, a_green_score, b_distance_km, b_green_score
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (comparison_id, user_id, base["distance_km"], base["scores"]["green"],
                 green["distance_km"], green["scores"]["green"]),
            )

        recommendation = recommend_route(base, green, dict(profile))
        response = JSONResponse({
            "routes": cards,
            "notices": notices,
            "comparison": {"id": comparison_id, "routeIds": ROUTE_IDS},
            "recommendedRouteId": "fastest" if recommendation == "A" else "scenery",
        }, headers={"Cache-Control": "no-store"})
        if set_guest_cookie:
            response.set_cookie(COOKIE, user_id, max_age=365 * 24 * 60 * 60,
                                httponly=True, samesite="Lax", secure=request.url.scheme == "https")
        return response

    @router.post("/api/route-choices")
    def route_choices(request: Request, body=Depends(read_json), account_id=Depends(resolve_account_id)):
        if not isinstance(body, dict):
            return api_error("선호 요청 형식을 확인해 주세요.")
        comparison_id = body.get("comparisonId")
        route_id = body.get("selectedRouteId")
        if not isinstance(comparison_id, str) or not comparison_id or route_id not in ROUTE_IDS:
            return api_error("경로 비교와 선택한 후보를 확인해 주세요.")

        user_id = profile_id(request, account_id)
        if use_account_ids and user_id is None:
            return api_error("로그인한 뒤 선호 경로를 저장해 주세요.", 401)
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pair = db.execute(
                "SELECT * FROM route_comparisons WHERE comparison_id = ? AND user_id = ?",
                (comparison_id, user_id),
            ).fetchone()
            if pair is None:
                return api_error("경로를 다시 검색한 뒤 선호 경로를 골라 주세요.", 404)
            if pair["selected_route_id"] == route_id:
                return {"selectedRouteId": route_id}
            if pair["selected_route_id"] is not None:
                return api_error("이미 선호를 저장했어요. 다시 비교하려면 경로를 검색해 주세요.", 409)

            a = {"distance_km": pair["a_distance_km"], "scores": {"green": pair["a_green_score"]}}
            b = {"distance_km": pair["b_distance_km"], "scores": {"green": pair["b_green_score"]}}
            profile = db.execute(
                "SELECT * FROM user_preferences WHERE user_id = ?", (user_id,)
            ).fetchone()
            weights = update_weights(a, b, "A" if route_id == "fastest" else "B", dict(profile))
            db.execute(
                "UPDATE user_preferences SET green_weight = ?, distance_weight = ? WHERE user_id = ?",
                (weights["green_weight"], weights["distance_weight"], user_id),
            )
            db.execute(
                "UPDATE route_comparisons SET selected_route_id = ? WHERE comparison_id = ?",
                (route_id, comparison_id),
            )
        return {"selectedRouteId": route_id}

    return router


def create_app(engine_path=None, db_path=None, *, get_current_user_id=None):
    app = FastAPI(title="DrivePick Routing API")
    app.include_router(create_routing_router(engine_path, db_path, get_current_user_id=get_current_user_id))
    frontend = HERE.parent / "drivepick-frontend" / "dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
