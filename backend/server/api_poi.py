"""POI routes served by the existing FastAPI process. No Node / extra port."""
import json

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from poi_service import get_service

router = APIRouter()
MAX_BODY = 750_000


def error(message, status):
    return JSONResponse({"error": message}, status_code=status,
                        headers={"Cache-Control": "no-store"})


def recommend(body):
    # Data loading / search errors are isolated from the route engine.
    try:
        service = get_service()
    except (OSError, ValueError):
        return error("명소 데이터를 불러오지 못했어요.", 503)
    try:
        return service.recommend(body)
    except ValueError as exc:
        return error(str(exc), 400)


@router.post("/api/poi")
async def poi(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            return error("요청 용량이 너무 커요.", 413)
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (UnicodeError, ValueError):
        return error("올바른 JSON을 보내 주세요.", 400)
    return await run_in_threadpool(recommend, payload)


@router.get("/api/parking/live")
def parking_live(id: str = Query(..., min_length=1, max_length=64)):
    try:
        data = get_service().live(id)
    except (OSError, ValueError):
        return error("주차 데이터를 불러오지 못했어요.", 503)
    if data is None:
        return error("대상 주차장 없음", 404)
    return JSONResponse(data, headers={"Cache-Control": "no-store"})
