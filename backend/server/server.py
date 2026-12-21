"""DrivePick 서버: 로그인·DB + 승진님 경로 라우터를 하나로 묶음.

실행:
    uvicorn server:create_app --factory --port 8000

환경변수:
    DRIVEPICK_ENGINE   경로 엔진 1.py 위치 (없으면 경로 API 없이 실행)
    DRIVEPICK_DB       SQLite 파일 위치 (기본: 이 폴더의 drivepick.sqlite3)
    DRIVEPICK_SECRET   로그인 토큰 비밀키 (배포 서버에서는 꼭 정하기)
"""
import os

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import api_auth
import api_history
import api_my_routes
import database
from route_saver import RouteSaver
from security import optional_user_id


def create_app(db_path=None, engine_path=None):
    db_file = database.configure(db_path)
    database.init_db()

    app = FastAPI(title="DrivePick Server")

    # 오류는 프론트가 읽는 {"error": "..."} 형식으로 통일 (승진님 라우터와 같은 형식)
    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def input_error(request, exc):
        return JSONResponse({"error": "입력값을 확인해 주세요."}, status_code=400)

    app.include_router(api_auth.router)
    app.include_router(api_my_routes.router)
    app.include_router(api_history.router)
    from api_poi import router as poi_router
    app.include_router(poi_router)
    from api_its import router as its_router, configure_access_log
    configure_access_log()
    app.include_router(its_router)

    engine = engine_path or os.environ.get("DRIVEPICK_ENGINE")
    routing = False
    if engine:
        # 승진님 경로 라우터 + 덕렬님 개인화 RF (drivepick_fastapi.py에 RF를 더한 버전)
        from drivepick_fastapi_rf import MAX_BODY_BYTES, create_routing_router

        app.include_router(create_routing_router(engine, db_file, get_current_user_id=optional_user_id))
        app.add_middleware(RouteSaver, max_body_bytes=MAX_BODY_BYTES)
        routing = True
    else:
        print("[DrivePick] DRIVEPICK_ENGINE이 없어 경로 API(/api/routes) 없이 실행합니다.")

    @app.get("/api/health")
    def health():
        return {"ok": True, "routing": routing}

    return app
