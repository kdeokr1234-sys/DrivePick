"""Check an integrated server without creating accounts or adding ratings."""

import argparse
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


START = {"name": "여의도", "position": [37.5257, 126.9246]}
END = {"name": "서울숲", "position": [37.5445, 127.0375]}
SCORE_KEYS = ("green", "water", "curve", "straight", "smooth", "tree", "culture")


def call(base_url, path, body=None):
    if body is None:
        request = Request(base_url + path)
    else:
        request = Request(base_url + path, data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def check(data, label, loop=False):
    routes = data.get("routes", [])
    if not routes:
        raise SystemExit(f"{label} 결과가 비어 있습니다. {data.get('notices', [])}")
    for route in routes:
        if route.get("isMock") is not False or type(route.get("routeId")) is not int:
            raise SystemExit(f"{label}의 isMock 또는 routeId를 확인해 주세요.")
        scores = route.get("scores", {})
        missing = [key for key in SCORE_KEYS if type(scores.get(key)) not in (int, float)
                   or not 0 <= scores[key] <= 1]
        if missing:
            raise SystemExit(f"{label}의 {route['id']}에 유효한 점수가 없습니다. {', '.join(missing)}")
        coords = route.get("coords", [])
        if loop and (len(coords) < 3 or coords[0] != coords[-1] or not 25 <= route["durationMin"] <= 35):
            raise SystemExit("순환 결과의 출발·도착 좌표나 예상 시간을 확인해 주세요.")
        print(f"{label} {route['id']} | {route['distanceKm']}km | {route['durationMin']}분 | 점수 7개 확인")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8770")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    if call(base, "/api/health") != {"ok": True, "routing": True}:
        raise SystemExit("경로 엔진을 사용하는 통합 서버인지 확인해 주세요.")
    try:
        call(base, "/api/me/history")
    except HTTPError as error:
        if error.code != 401:
            raise SystemExit(f"최근 검색 API를 확인해 주세요. HTTP {error.code}") from error
    else:
        raise SystemExit("최근 검색에 로그인이 필요한지 확인해 주세요.")
    print("최근 검색 API 확인 | 비로그인 요청 HTTP 401")
    for shape in ("curve", "straight"):
        body = {"mode": "destination", "start": START, "end": END,
                "options": {"shape": shape, "scenery": ["green"]}}
        check(call(base, "/api/routes", body), f"목적지/{shape}")
    loop_request = {"mode": "loop", "start": START, "durationMin": 30}
    for _ in range(3):
        data = call(base, "/api/routes", loop_request)
        if data.get("routes"):
            break
    check(data, "30분 순환", loop=True)


if __name__ == "__main__":
    main()
