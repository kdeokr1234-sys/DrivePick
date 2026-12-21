# DrivePick 경로 API 형식 (프론트엔드 제안안)

## 현행 운영 v2 서버 (서울·경기 동부)

지원 목록: `GET /api/routes/options`. `preferences[].id`와 `outing.id`를 합쳐 화면의 취향 지원 여부를 결정합니다. 목적지 요청에서는 아래 이전 형식 대신 `options.preferences`를 사용합니다.

```json
{ "mode": "destination", "start": { "position": [37.5257, 126.9246] }, "end": { "position": [37.5445, 127.0375] }, "options": { "preferences": ["water", "quiet", "culture"] } }
```

- 취향 ID: `curve`, `straight`, `forest`, `water`, `leisure`, `quiet`, `culture`. 선택 최대 3개, 기본 경로 항상 포함.
- 실제 목적지 응답은 각 경로의 `isMock: false`가 필요합니다. 지원 목록 실패 시 가짜 경로 대신 오류를 표시합니다.
- v2의 일반 순환 요청은 출발지와 `durationMin`(30/60/90/120)으로 계산합니다. 미지원 경유지·취향은 별도 예시로 표시합니다.
- 결과의 `personalizationApplied: true`일 때만 RF 개인화 표시. 동부 문화/가로수 점수 결측은 null 유지.
- Vercel의 동일 출처 `/api/*` 프록시 사용. 아래 내용은 구버전/기본·숲길 비교용 레거시 형식입니다.

## 이전 API 형식

프론트엔드가 백엔드에 보내는 요청과, 받으면 바로 화면에 그릴 수 있는 응답 형식입니다.
백엔드 상황에 맞게 바꿔도 되며, 형식이 달라지면 프론트엔드의 `src/api/routeApi.js` → `normalizeResponse`에서 변환하면 됩니다.

- 좌표는 모두 **[위도, 경도]** 순서 (WGS84, 예: [37.5257, 126.9246])
- 거리는 km, 시간은 분

## 1. 요청

`POST /api/routes` (주소는 백엔드에서 정해주세요), `Content-Type: application/json`

### 목적지 드라이브

```json
{
  "mode": "destination",
  "start": { "name": "여의도", "position": [37.5257, 126.9246] },
  "end":   { "name": "반포한강공원", "position": [37.51, 126.996] },
  "options": {
    "relaxed": true,
    "shape": "curve",
    "scenery": ["green", "water"]
  }
}
```

| 필드 | 값 | 의미 |
|---|---|---|
| options.relaxed | true / false | 여유로운 경로(신호등·교차로 적음) 추가 |
| options.shape | "straight" / "curve" / null | 직선 위주 또는 곡선 위주 경로 추가 (하나만) |
| options.scenery | ["green", "water", "tree", "culture"] 중 0개 이상 | 풍경 경로 1개 추가 (선택한 항목을 합쳐서 반영). green=녹지(green_s), water=수변(water_s), tree=가로수길(tree_s), culture=볼거리(culture_s) |

기본 경로(최단)는 옵션과 관계없이 항상 포함해 주세요.

### 한 바퀴 돌기

```json
{
  "mode": "loop",
  "start": { "name": "건대입구역", "position": [37.5404, 127.0702] },
  "durationMin": 60
}
```

- durationMin: 30 / 60 / 90 / 120
- 출발지로 돌아오는 순환 코스 후보를 **여러 개(예: 3개)** 응답해 주세요.

## 2. 응답

```json
{
  "routes": [
    {
      "id": "fastest",
      "name": "기본 경로",
      "distanceKm": 12.58,
      "durationMin": 30,
      "durationIsExample": false,
      "isMock": false,
      "features": [
        "가장 짧은 거리"
      ],
      "reason": "거리가 가장 짧은 경로예요.",
      "roads": [
        "여의대로",
        "마포대로",
        "새창로",
        "백범로"
      ],
      "coords": [
        [37.525523, 126.924531],
        [37.526207, 126.925582],
        [37.534678, 126.978374],
        [37.509297, 126.996344]
      ]
    },
    {
      "id": "scenery",
      "name": "풍경 경로 (녹지·수변)",
      "distanceKm": 15.46,
      "durationMin": 37,
      "durationIsExample": false,
      "isMock": false,
      "features": [
        "녹지 점수 0.51 → 0.73",
        "수변 점수 0.11 → 0.46",
        "최단 거리 대비 1.23배"
      ],
      "reason": "녹지·수변 점수가 높은 도로를 우선했어요.",
      "roads": [
        "여의대로",
        "노들로",
        "올림픽대로",
        "반포대로"
      ],
      "coords": [
        [37.525523, 126.924531],
        [37.526207, 126.925582],
        [37.509462, 126.998568],
        [37.509297, 126.996344]
      ]
    }
  ],
  "notices": []
}
```

| 필드 | 필수 | 설명 |
|---|---|---|
| id | O | 경로 고유 ID (같은 응답 안에서 겹치지 않게) |
| name | O | 카드에 보일 경로 이름 |
| coords | O | 경로 좌표 배열 [[위도, 경도], ...], 실제 도로를 따라가는 순서대로 |
| distanceKm | O | 전체 거리 (km) |
| durationMin | | 예상 소요시간 (분). 없으면 null → 화면에 "소요시간 미정" |
| durationIsExample | | 소요시간이 실제 계산값이 아니면 true → 화면에 "(예시)" 표시 |
| durationNote | | 소요시간 계산 기준 설명 (예: "평균 속도 기준", "실시간 교통 반영") → 화면에 괄호로 표시 |
| isMock | | 테스트 데이터면 true |
| features | | 경로 특징 문장 목록 (예: "수변 점수 0.11 → 0.46") |
| reason | | 추천 이유 한 문장 |
| roads | | 지나가는 주요 도로명 목록 |
| notices | | 화면 위에 띄울 안내 문구 목록 (예: "이 구간은 수변 도로가 적어 기본 경로와 비슷합니다.") |

### 개인화 추천 (세 번째 팀원 구현, 현재 기본·녹지 비교만)

`options.scenery`가 `["green"]`이고 다른 옵션이 없으면, 응답에 아래 두 필드가 추가됩니다.

```json
{
  "comparison": { "id": "서버가 만든 비교 ID", "routeIds": ["fastest", "scenery"] },
  "recommendedRouteId": "fastest"
}
```

사용자가 선호 경로를 고르면 `POST /api/route-choices`로 저장합니다. 브라우저는 서버가 준 쿠키(`drivepick_profile`)로 구분합니다.

```json
{ "comparisonId": "서버가 만든 비교 ID", "selectedRouteId": "scenery" }
```

응답은 `{ "selectedRouteId": "scenery" }`이고, 이미 다른 선택을 저장한 비교는 409, 비교를 찾을 수 없으면 404입니다.

## 3. 오류

```json
{ "error": "출발지와 도착지가 너무 가깝습니다." }
```

HTTP 상태 코드 400(잘못된 요청) 또는 500(서버 오류)과 함께 보내 주시면 화면에 그대로 표시합니다.

## 4. 그 밖에 맞출 것

- **CORS**: 프론트엔드 주소(http://127.0.0.1:4187, [운영 주소 제거])에서 호출할 수 있게 허용해 주세요.
- **서비스 범위**: 프론트엔드의 장소 검색은 서울(위도 37.40~37.72, 경도 126.75~127.20)로 제한되어 있습니다.
