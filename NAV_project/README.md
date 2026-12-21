# DrivePick 길안내 MVP

추천 경로 하나를 골라 길안내를 시작하고 끝내는 모듈입니다. GPS 위치를 받아 진행 거리, 남은 거리·시간, 다음 좌·우회전·직진, GPS 오차, 경로 이탈, 도착(순환 경로는 출발지 재도착)을 판정합니다.
기존 경로 추천(C++ 엔진), DB, 인증, 운영 주소는 건드리지 않고 경로 응답을 그대로 씁니다.

| 파일 | 역할 |
|---|---|
| `nav.js` | 길안내 본체. 의존성 없음. Node 18+는 `require('./nav.js')`, 브라우저는 일반 script로 로드 후 `createNav()` |
| `nav_segments.py` | (회전 안내용) 경로 응답의 `coords`에 도로명·등급을 붙이는 백엔드 도우미. `total_segments.gpkg` 사용 |
| `server.cjs` | `/api/nav/*` 연결 예제 서버 (`node server.cjs` → 127.0.0.1:8789) |
| `test.cjs`, `check_nav_segments.py`, `make_test_routes.py`, `data/` | 시험 코드와 시험 경로 |

## 연결 방법 (셋 중 필요한 만큼)

**1. 회전 안내 켜기: 경로 응답에 `segments` 붙이기 (백엔드, 3줄).** `/api/routes` 응답을 보내기 직전에 경로마다 붙입니다. 경로 계산 코드는 그대로 둡니다.
```python
from nav_segments import SegmentIndex
idx = SegmentIndex("공유1/total_segments.gpkg")            # 서버 시작 때 한 번 (수 초)
for r in response["routes"]:
    r["segments"] = idx.segments_for_coords(r["coords"])   # coords = [[위도, 경도], ...]
```
- C++ 엔진이 지나간 도로 조각(total_segments 행)을 이미 알고 있다면, 같은 형식으로 바로 만들어도 됩니다. 형식은 아래 "segments"를 보세요.
- `segments`를 붙이지 않아도 길안내는 됩니다. 이때 `turn_info: "unavailable"`이고 회전 안내만 빠집니다.

**2. 길안내 API (백엔드).** Node 백엔드라면 아래처럼 붙입니다. 다른 언어라면 `server.cjs`를 같은 서버에서 띄우고 `/api/nav/*`를 프록시합니다. Vercel의 `/api/*` 프록시를 그대로 탑니다.
```js
const nav = require('./nav.js')();                                            // 서버 시작 때 한 번
const ctx = req => ({ owner: req.user?.id ?? null });                         // 로그인 사용자 (본문 값 말고 인증에서)
app.post('/api/nav/start',  (req, res) => res.json(nav.start(req.body, ctx(req))));
app.post('/api/nav/update', (req, res) => res.json(nav.update(req.body, ctx(req))));
app.post('/api/nav/end',    (req, res) => res.json(nav.end(req.body, ctx(req))));
// 오류: e.status (400 입력 오류 / 404 세션 없음·남의 세션) + e.message. 그 밖의 오류는 500
```

**3. (선택) 서버 없이 브라우저에서.** `nav.js`는 브라우저에서도 똑같이 돕니다. 이 경우 세션은 그 탭 메모리에만 있습니다.
```js
const nav = createNav();
const { session_id } = nav.start({ route: selectedRoute });                   // 경로 카드(coords·durationMin·segments) 그대로
navigator.geolocation.watchPosition(p => show(nav.update({ session_id, lat: p.coords.latitude, lon: p.coords.longitude,
  accuracy_m: p.coords.accuracy, speed_mps: p.coords.speed, timestamp: p.timestamp })), null, { enableHighAccuracy: true });
```

## 입력: 추천 경로
`start` 본문에는 다음 중 하나를 넣습니다.
- `{route: 경로카드}`: `/api/routes` 응답의 경로 객체를 그대로 넣습니다.
- 필드를 따로 넣어도 됩니다.

| 필드 | 형식 | 설명 |
|---|---|---|
| `coords` | `[[위도, 경도], ...]` | 경로 API·프론트 형식. 2~10000점, 점 사이 5km 이하, 총 600km 이하 |
| `route` (배열) | `[[경도, 위도], ...]` | POI 모듈 형식. `coords` 대신 사용 |
| `segments` | 아래 참고 | 회전 안내에 필요 |
| `durationMin` / `duration_s` | 분 / 초 | 남은 시간 계산용 (`segments.duration_s`가 모두 있으면 그쪽을 우선 사용) |
| `mode` / `loop` | `"loop"` / `true` | 순환 경로. 생략하면 시작점과 끝점이 100m 안일 때 순환 |
| `id` | | 응답에 `route_id`로 되돌려줌 |

좌표 순서가 뒤집혀 오면 400 오류로 알립니다. 예를 들어 `coords`에 경도가 먼저 오면 "coords는 [위도, 경도] 순서"를 반환합니다.

**segments:** `[{from_index, to_index, road_name, highway, way_id, duration_s, matched}]`
- `from_index`·`to_index`는 `coords` 점 번호입니다. 첫 조각은 0부터 시작하고, 각 조각의 `from_index`는 앞 조각의 `to_index`와 같아야 하며, 마지막 조각이 경로 끝점까지 덮어야 합니다.
- `road_name`·`highway`·`way_id`는 total_segments의 같은 이름 칼럼이고, `way_id`는 `id`입니다. `duration_s`는 `length/(speed_est/3.6)`입니다.
- `matched: false`는 도로 정보를 모르는 구간입니다. 그 앞뒤에서는 회전 안내를 만들지 않고, 시간은 `durationMin` 비율로 계산합니다. `nav_segments.py`는 좌표 3m 안에 도로 선이 없을 때 이 값을 넣습니다.

## API (모두 POST, JSON)

### /api/nav/start
요청: 위 "입력" 참고.

응답:
```json
{"session_id":"…","route_id":"fastest","total_m":13980,"duration_s":2160,"loop":false,
 "turn_info":"road","unknown_road_share":0,
 "maneuvers":[{"type":"right","road_name":"마포대로","at_m":420,"angle_deg":88,"location":{"lat":37.53,"lon":126.94}}],
 "next":{"type":"right","road_name":"마포대로","distance_m":420,"location":{"lat":37.53,"lon":126.94},"text":"420m 앞 우회전 · 마포대로"}}
```
- 위치는 모두 `{lat, lon}` 객체로 줍니다. 좌표 순서를 헷갈릴 일이 없습니다.
- `turn_info`: `"road"`면 회전 안내 있음, `"unavailable"`이면 `segments`가 없어 회전 안내 없음.
- `unknown_road_share`: 도로 정보를 모르는 구간이 경로에서 차지하는 비율입니다.

### /api/nav/update (1~3초마다)
요청: `{session_id, lat, lon, accuracy_m?, speed_mps?, timestamp?}`. `timestamp`는 ms나 초 모두 받고, 없으면 서버 시각을 씁니다.

응답:
```json
{"session_id":"…","status":"on_route","loop":false,"progress_m":1520,"remaining_m":12460,"remaining_s":1925,
 "distance_from_route_m":6.2,"matched":{"lat":37.53,"lon":126.93},
 "next":{"type":"left","road_name":"원효로","distance_m":310,"location":{"lat":37.53,"lon":126.95},"text":"310m 앞 좌회전 · 원효로"},
 "reroute_suggested":false}
```

| status | 뜻 | 화면 |
|---|---|---|
| `on_route` | 경로 위. 이탈이 의심되면(1·2번째) `off_candidate`가 붙음 | `next.text` 안내 |
| `gps_weak` | 이번 위치를 무시함. 이유는 `gps` 필드에 나옴: `weak`(정확도 60m 초과), `jump`(초속 60m 넘게 튐), `stale`(같은 시각 중복이면 상태는 그대로 두고 `gps`만 붙음) | 직전 안내 유지 |
| `off_route` | 경로에서 max(40m, 정확도×1.5)(최대 100m)보다 먼 위치가 3번 연속 나옴. `next`는 `null`, `reroute_suggested`는 `true` | 기존 `/api/routes`로 재탐색 후 새로 `start` |
| `arrived` | 도착. 순환 경로는 출발지 재도착 | 종료 화면, `end` |

- `progress_m`는 경로를 따라 잰 진행 거리이고, 뒤로 줄지 않습니다.
  - 매칭은 마지막 진행 지점 근처(뒤 50m ~ 앞 300m 이상)에서만 찾습니다.
  - 그 안에서도 예상 위치에 가까운 쪽을 고릅니다. 그래서 왕복처럼 같은 길을 두 번 지나거나 램프에서 경로가 접혀도 앞으로 건너뛰지 않습니다.
  - 이탈 중이면 앞쪽 전체에서 다시 합류할 지점을 찾습니다.
- `remaining_s`는 계획 시간에서 지나온 만큼 뺀 값입니다. 실시간 교통은 반영하지 않습니다.
- 도착 조건은 끝점 반경 30m(정확도가 나쁘면 최대 50m) 안이면서 다음 중 하나를 만족하는 것입니다.
  - 경로상 남은 거리가 150m 이하
  - 경로를 벗어난 상태로 도착 (순환 경로는 이 경우 진행 거리나 실제 주행 거리가 절반 이상이어야 함. 출발 직후 출발지 근처에서 도착으로 판정하는 것을 막기 위해서)

### /api/nav/end
요청: `{session_id}`

응답: `{"session_id":"…","status":"ended","arrived":true,"loop":true,"progress_m":…,"total_m":…,"driven_m":…,"elapsed_s":…,"fixes":…,"rejected_fixes":…}`

다음 세션은 404를 반환합니다.
- 이미 끝낸 세션
- 12시간 동안 갱신이 없던 세션
- 다른 사용자(`owner`)의 세션

세션이 5,000개를 넘으면 가장 오래 쓰지 않은 세션부터 정리합니다. 이 수는 `createNav({maxSessions})`로 바꿀 수 있습니다.

## 회전 안내 규칙 (자료로 확인 못 하는 회전은 만들지 않음)
- `segments`에서 도로명+등급이 바뀌는 지점에서만 안내합니다. `way_id`는 쓰지 않습니다. OSM way는 같은 길 중간에서도 나뉘어서, 굽은 곳이 회전으로 잡히기 때문입니다.
- 앞뒤 30m 방향 차이로 종류를 정합니다.
  - 30° 미만이고 도로명이 바뀌면 `straight`
  - 30~150°면 `left`/`right`
  - 150° 넘으면 `uturn`
- 같은 이름의 길이 이어지면(등급만 바뀌는 곳, `백범교/백범로`처럼 이름이 여러 개인 다리 구간) 같은 길로 봅니다. 이런 곳은 60° 넘게 꺾을 때만 안내합니다.
- `(이름없음)`·`nan`·빈칸은 이름 없는 길로 처리합니다. 이름 없는 길로 들어설 때는 "우회전"처럼 이름 없이 안내합니다.
- 램프(`*_link`)는 나가는 쪽을 10m만 보고, 유턴 대신 좌·우로 안내합니다.
- A→B→A에서 B가 40m 미만이면 도로명이 잠깐 바뀐 것으로 보고 무시합니다. 20m 안에 안내가 둘이면 하나로 합칩니다.
- 경로 시작·끝처럼 앞뒤 길이가 5m 미만인 곳, 그리고 도로 정보를 모르는 구간의 앞뒤에서는 안내하지 않습니다.
- 이름 없는 같은 등급 길 안에서 꺾는 곳, 차로 안내, "오른쪽 방향" 같은 분기 안내는 만들지 않습니다.

## 시험 (`node test.cjs`, 회전 안내 비교용 자료는 `python check_nav_segments.py`로 다시 만들 수 있음)
- **주행 시험:** 시험 경로 97개를 GPS 오차 σ 8m, 시속 54km로 주행했습니다. 시험 경로는 잠실 왕복 편도 50개, 순환 25개, 프론트 시안 저장 경로 22개입니다.
  - 위치 190,022번을 처리했고, 이탈 오판 0번, 도착 전 도착 판정 0번이었습니다.
  - 진행 거리 오차는 99%가 20m 이내였습니다. 최대 83m는 여주 명품로의 고리형 램프에서 나왔고, 램프를 빠져나오면 바로 맞춰집니다.
- **좌표만으로 도로 정보 붙이기 (`nav_segments.py`, 공유1/total_segments.gpkg):**
  - 시험 경로 47,403쌍의 도로명이 원래 경로 조각 정보와 100% 일치했고, 그 정보로 만든 회전 안내도 100% 같았습니다.
  - 시안 경로 22개는 빠짐없이 붙었습니다.
- **이 밖에 시험한 것:**
  - 튀는 GPS, 나쁜 정확도, 같은 시각 중복 위치
  - 이탈 3번 연속 → `off_route`(`next` 없음) → 경로로 복귀
  - 왕복: 출발 직후에는 도착이 아님, 다른 길로 돌아와도 재도착
  - 인공 경로에서 좌·우·직진 방향과 도로명 깜빡임
  - `segments`나 시간 정보가 없을 때, 정보를 모르는 구간
  - 좌표 순서 뒤집힘, 다른 사용자의 세션 접근, 세션 수 상한, 잘못된 본문, HTTP 3개 API

## 운영 응답 확인 (2026-12-19, drivepick-frontend.vercel.app `/api/routes` 1회)
- 요청: 여의도 → 서울숲, 수변길. 응답 경로는 기본 경로와 수변길 2개였습니다.
- 응답 형식: `coords`는 [위도, 경도]이고 `durationMin`·`id`가 있으며 `segments`는 없습니다. 길안내 입력과 맞습니다.
- `nav_segments.py`로 좌표 635쌍을 모두 붙였고, 붙인 도로 순서가 응답의 `roads`와 같았습니다.
- 경로 카드를 그대로 `start`에 넣었을 때:
  - 거리 13,432m·16,021m (응답 13.46km·16.05km), 예상 시간 36분·25분 (응답 35.7분·25.2분)
  - GPS 오차를 넣은 주행: 이탈 오판 0번, 진행 오차 최대 25m, 끝점에서 도착
  - 회전 안내 15개·13개. 예: 우회전 · 도화길 → … → 좌회전 · 백범로 → 직진 · 이태원로 → 우회전 · 대사관로

## 한계
- 세션은 서버 메모리에 있습니다. 서버가 여러 대이거나 재시작하면 세션이 사라지고 404가 됩니다. 이때 프론트에서 `start`를 다시 부르면 됩니다. 저장소를 바꾸려면 `createNav({store})`에 Map처럼 동작하는 저장소를 넘깁니다.
- 재탐색은 이 모듈이 하지 않습니다. `off_route`이면 기존 `/api/routes`를 다시 부릅니다.
- 실제 휴대폰 GPS, 실제 운영 응답으로는 아직 시험하지 않았습니다. 시험은 저장 경로와 시뮬레이션 GPS로 했습니다.
