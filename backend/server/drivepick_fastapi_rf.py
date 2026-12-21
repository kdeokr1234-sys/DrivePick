import json
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from runpy import run_path
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from drivepick_loop import DURATIONS, LoopRouter
from drivepick_preference import recommend_route, update_weights
from drivepick_rf import ENGINE_KEYS, predict_routes

logger = logging.getLogger(__name__)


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


def position(body, key, missing_message="출발지와 목적지의 좌표를 보내 주세요."):
    place = body.get(key)
    coords = place.get("position") if isinstance(place, dict) else None
    if not isinstance(coords, list) or len(coords) != 2:
        raise ValueError(missing_message)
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
        "scores": card_scores(route),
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


def card_scores(route):
    scores = route["scores"]
    result = {}
    for key in ENGINE_KEYS:
        value = scores.get(key)
        result[key] = value if type(value) in (int, float) and 0 <= value <= 1 else None
    return result


def loop_payload(body, loop_router, position_parser=position):
    minutes = body.get("durationMin", 60)
    if type(minutes) is not int or minutes not in DURATIONS:
        raise ValueError("드라이브 시간은 30~180분 사이의 10분 단위 정수로 선택해 주세요.")
    start = position_parser(body, "start", "출발지 좌표를 보내 주세요.")
    notices = []
    if getattr(loop_router, "supports_extended", False):
        from east_loop_options import parse_options
        options = parse_options(body)
        waypoint = body.get("waypoint")
        if waypoint is not None:
            coords = position_parser(body, "waypoint", "경유지 좌표를 보내 주세요.")
            name = waypoint.get("name", "지정 경유지")
            if not isinstance(name, str) or len(name) > 150:
                raise ValueError("경유지 이름을 확인해 주세요.")
            waypoint = {"name": name, "position": coords}
        if waypoint is not None or options["prefs"] or options["avoidAlleys"] or options["differentReturn"]:
            candidates, notices = loop_router.find_extended(*start, minutes, options, waypoint)
        else:
            candidates = loop_router.find(*start, minutes)
    else:
        candidates = loop_router.find(*start, minutes)
    cards = []
    for index, route in enumerate(candidates, start=1):
        repeated = route["repeated_road_pct"]
        cards.append({
            "id": f"loop-{index}",
            "name": f"순환 코스 {index}",
            "distanceKm": round(route["distance_km"],2),
            "durationMin": round(route["duration_min"],1),
            "durationIsExample": False,
            "isMock": False,
            "coords": route["coords"],
            "roads": [road["name"] for road in route["roads"]],
            "scores": card_scores(route),
            "scoreCoverage": route.get("score_coverage", {}),
            "observedScores": route.get("observed_scores", {}),
            "preferenceScores": route.get("preference_scores", {}),
            "rfReady": all(value is not None for value in card_scores(route).values()),
            "features": [f"같은 도로를 다시 지나는 비율 {repeated:g}%"],
            "reason": "희망 드라이브 시간에 맞춰 출발지로 돌아오는 코스예요.",
            "repeatedRoadPct": repeated,
            "requestedDurationMin": minutes,
        })
        for key in ("rfFeatures", "rfFeatureSchema"):
            if key in route:
                cards[-1][key] = route[key]
        if "loop_options" in route:
            from east_api import PREFERENCES
            labels = {key:value[0] for key,value in PREFERENCES.items()}
            labels["culture"] = "나들이"
            cards[-1]["loopOptions"] = route["loop_options"]
            cards[-1]["loopEvaluation"] = route["loop_evaluation"]
            cards[-1]["tags"] = [labels[pref] for pref in route["loop_options"]["prefs"]]
            cards[-1]["legs"] = route["legs"]
            cards[-1]["narrowMetresOutsideAccess"] = route["narrow_metres_outside_access"]
            cards[-1]["alleyMetresOutsideAccess"] = route["alley_metres_outside_access"]
            if "waypoint" in route:
                cards[-1]["waypoint"] = route["waypoint"]
                cards[-1]["reason"] = "지정 경유지를 지나 희망 시간에 맞춰 출발지로 돌아오는 코스예요."
            if cards[-1]["tags"]:
                cards[-1]["reason"] += " 선택한 길 취향을 함께 고려했어요."
    return {
        "routes": cards,
        "notices": notices or ([] if cards else ["희망 시간에 맞는 순환 코스를 찾지 못했어요. 다시 시도하거나 출발지·시간을 바꿔 보세요."]),
        "comparison": None,
        "recommendedRouteId": cards[0]["id"] if cards else None,
    }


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
    required_files = (engine_path,) if engine_path.name == 'east_entry.py' else (engine_path, *(engine_path.parent / name for name in (
        "seoul_segments_final.gpkg", "seoul_nodes.gpkg", "restrictions.csv",
    )))
    missing = [str(path) for path in required_files if not path.is_file()]
    if missing:
        raise FileNotFoundError("경로 엔진 또는 데이터 파일을 찾을 수 없습니다.\n" + "\n".join(missing))

    engine = run_path(str(engine_path))
    east_engine = engine.get('EAST_ENGINE')
    loop_router = engine.get('LOOP_ROUTER') or LoopRouter.from_engine(engine)
    if east_engine is not None:
        from east_api import parse_position, support, destination
        position_parser = lambda body, key, missing_message='출발지와 목적지의 좌표를 보내 주세요.': parse_position(east_engine, body, key, missing_message)
    else:
        position_parser = position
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

    def with_rf(payload, account_id):
        # Cookie profiles are not verified login accounts.
        uid = account_id if use_account_ids and type(account_id) is int and account_id > 0 else None
        if east_engine is not None:
            from rf_east_integration import apply_personalization
            return apply_personalization(payload, db_path, uid)
        try:
            cards, status = predict_routes(db_path, uid, payload["routes"])
        except (sqlite3.Error, OSError, ValueError, RuntimeError):
            logger.exception("RF unavailable; preserving original recommendation")
            cards = [{**card, "estimatedStars": None} for card in payload["routes"]]
            status = {"ml_ready": False, "reason": "rf_unavailable"}
        payload["routes"] = cards
        applied = bool(cards) and all(card["estimatedStars"] is not None for card in cards)
        payload["personalization"] = {"mlReady": applied}
        payload["personalizationApplied"] = applied
        payload["personalizationInfo"] = {"modelReady":status["ml_ready"], "applied":applied,
            "reason":"rf_prediction" if applied else ("incomplete_features" if status["ml_ready"] else status.get("reason","insufficient_ratings")),
            "label":"내 취향 반영" if applied else None}
        # Preserve original recommendation if any candidate cannot be scored.
        if applied:
            payload["recommendedRouteId"] = max(cards, key=lambda card: card["estimatedStars"])["id"]
        for card in cards:
            active = applied and card["id"] == payload["recommendedRouteId"]
            card["personalizationApplied"] = active
            card["personalizationLabel"] = "내 취향 반영" if active else None
        return payload

    router = APIRouter()
    if east_engine is not None:
        @router.get('/api/personalization/status')
        def personalization_status(account_id=Depends(resolve_account_id)):
            from rf_east_integration import status_for_account
            uid = account_id if use_account_ids and type(account_id) is int and account_id > 0 else None
            return JSONResponse(status_for_account(db_path, uid), headers={"Cache-Control": "no-store"})

        @router.get('/api/routes/options')
        @router.get('/api/routes/support')
        def supported_options():
            return support(east_engine)

    @router.post("/api/routes")
    def routes(request: Request, body=Depends(read_json), account_id=Depends(resolve_account_id)):
        if isinstance(body, dict) and body.get("mode") == "loop":
            if loop_router is None:
                return api_error("한 바퀴 돌기를 지원하는 경로 엔진이 필요해요.", 503)
            try:
                payload = loop_payload(body, loop_router, position_parser)
            except ValueError as error:
                return api_error(str(error))
            return JSONResponse(with_rf(payload, account_id), headers={"Cache-Control": "no-store"})
        if not isinstance(body, dict) or body.get("mode") != "destination":
            return api_error("목적지 드라이브 요청을 보내 주세요.")
        if east_engine is not None:
            try:
                payload = destination(body, east_engine, find_routes, account_id, connect, recommend_route)
            except ValueError as error:
                return api_error(str(error))
            return JSONResponse(with_rf(payload, account_id), headers={"Cache-Control":"no-store"})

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
            return with_rf({"routes": cards, "notices": notices, "comparison": None, "recommendedRouteId": cards[-1]["id"]}, account_id)

        cards.append(route_card(green, "scenery", shape))
        user_id = profile_id(request, account_id)
        if use_account_ids and user_id is None:
            return with_rf({"routes": cards, "notices": notices, "comparison": None, "recommendedRouteId": "fastest"}, account_id)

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
        response = JSONResponse(with_rf({
            "routes": cards,
            "notices": notices,
            "comparison": {"id": comparison_id, "routeIds": ROUTE_IDS},
            "recommendedRouteId": "fastest" if recommendation == "A" else "scenery",
        }, account_id), headers={"Cache-Control": "no-store"})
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
