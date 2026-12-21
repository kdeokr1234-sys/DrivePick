# DrivePick 실시간 교통 — 최신 코드 (2026-12-21, 스냅샷 방식 추가)

인증키·토큰 값은 들어 있지 않습니다. (Vercel 환경변수 `ITS_SNAPSHOT_URL`, `ITS_RELAY_TOKEN`, 예전 방식용 `ITS_API_KEY`, `ITS_RELAY_URL`)

| 파일 | 역할 |
|---|---|
| `relay/its_snapshot.py` | **(새로) 학교 PC에서 실행.** 5분마다 ITS에서 서비스 지역 전체 속도를 받아 두고 `GET /snapshot`으로 제공 (파이썬 표준 라이브러리만) |
| `api/traffic.js` | Vercel 서버 함수 `POST /api/traffic`. 스냅샷을 읽어 구간별 원활/서행/정체를 돌려줌. 스냅샷이 없거나 실패하면 예전 방식(경로 범위로 중계→ITS 직접) |
| `api/_lib/trafficCore.js` | 표준노드링크 위치 색인(`api/_data/links.json.gz`, 9MB, 30.9만 링크) 로드, 경로-링크 매칭, ITS 응답 파싱, 등급 기준 |
| `src/api/trafficApi.js` | 화면에서 `/api/traffic` 호출 (40초 제한) |
| `src/utils/traffic.js` | 응답 → 지도 선 색·요약 계산 |
| `src/components/TrafficSummary.jsx` | 오른쪽 아래(휴대폰은 시트 위) 요약 상자 |
| `vercel.json` | 함수 리전 icn1(서울), maxDuration 45초, 링크 파일 포함 설정 |

## 왜 바꿨나 (2026-12-21 측정)
- ITS 한 번 호출이 작은 범위도 2.5초, 여의도→가평 범위는 3.7초(4.5MB). 학교 PC 중계 연결(TLS)만 1.2초 → 탐색마다 부르면 4~5초가 바닥
- 탐색할 때마다 ITS를 부르니 사용자 수만큼 호출 → 동시 탐색 시 지연, **월 호출 한도 초과(오류 4001)까지 발생**
- ITS는 5분마다 갱신 → 5분에 한 번만 받아 두고 모두가 같이 쓰면 됨

| (모의 지연 포함 측정) | 예전 방식 | 스냅샷 방식 |
|---|---|---|
| 함수가 새로 켜진 첫 요청 | 5초 이상 | 약 1.6초 |
| 평소 요청 | 5초 이상 (1분 안 같은 범위만 0.3초) | 0.02~0.2초 |
| 동시 10명 | 각각 5초 이상, ITS 호출 10번 | 최대 0.17초, 추가 호출 0번 |
| 월 ITS 호출 | 탐색 수만큼 | 약 17,300회로 고정 (2회 × 288회/일 × 30일) |

구간 결과(색)는 같은 속도 자료일 때 예전 방식과 똑같음을 확인했습니다.

## 설정 (한 번만)
**학교 PC (승진님)**
```
set ITS_API_KEY=발급받은키
set SNAPSHOT_TOKEN=Vercel의 ITS_RELAY_TOKEN과 같은 값
python relay/its_snapshot.py
tailscale funnel --bg --set-path /its-snapshot http://127.0.0.1:8790
```
- 상태 확인: `http://127.0.0.1:8790/health` (기준 시각, 링크 수, 최근 오류, 누적 호출 수)
- 새벽에 호출을 아끼려면 `set ACTIVE_HOURS=6-24` (월 약 13,000회)
- 껐다 켜도 20분 안의 저장본(`relay/its_snapshot.json.gz`)이 있으면 바로 제공

**Vercel 환경변수**
- `ITS_SNAPSHOT_URL` = `https://<기존 ts.net 주소>/its-snapshot/snapshot`
- `ITS_RELAY_TOKEN` = 위 `SNAPSHOT_TOKEN`과 같은 값 (기존 것 그대로)

## 처리 순서 (스냅샷 방식, `api/traffic.js` → `handleTraffic`)
1. 메모리에 1분 안에 확인한 스냅샷이 있으면 그대로 씀 (학교 PC에 묻지 않음)
2. 1분이 지났으면 가진 값으로 바로 답하고, 새 스냅샷은 뒤에서 받음 (ETag로 바뀐 게 없으면 304, 본문 안 받음)
3. 함수가 새로 켜졌거나 스냅샷이 15분 넘게 오래됐을 때만 받기를 기다림 (동시에 와도 한 번만 받음)
4. 기다리는 동안 링크 위치 색인을 읽고(파일 읽기·압축 풀기는 뒤에서 진행) 경로 매칭까지 끝내 둠
5. 속도를 붙여 등급 → 응답. 학교 PC가 30분 넘게 응답하지 않으면 예전 방식으로 넘어감

## 속도 측정용 정보
응답 JSON의 `timing`과 응답 헤더 `Server-Timing`에 구간별 시간이 들어갑니다. 개발자 도구 Network → `traffic` → Timing 탭에서 바로 보입니다.

| 항목 | 의미 |
|---|---|
| `mode` | `snapshot`(스냅샷) 또는 `bbox`(예전 방식) |
| `dataAgeSec` | ITS 기준 시각에서 몇 초 지난 값인지 (보통 2~7분) |
| `snapshotError` | 스냅샷을 못 받아 예전 방식으로 넘어간 이유 |
| `coldIndex`, `indexMs` | 함수가 새로 켜져 링크 색인을 처음 읽었는지, 걸린 시간 (속도 받기와 겹쳐서 진행) |
| `speedWaitMs` | 속도 자료가 준비될 때까지 (저장본이면 0에 가까움) |
| `upstreamWaitMs` | 학교 PC(또는 ITS)에 요청을 보내고 응답 첫 바이트가 올 때까지 |
| `downloadMs`, `bytes`, `parseMs` | 응답 본문 받기, 크기, 해석 |
| `matchMs`, `buildMs` | 경로-링크 매칭, 등급 붙이기 |
| `failedBeforeMs` | (예전 방식) 앞선 주소가 실패해서 기다린 시간 |
| `cached` | 이번 요청에서 바깥에 묻지 않고 저장본을 썼는지 |
| `totalMs` | 함수 안에서 걸린 전체 시간 (Vercel 함수 기동 시간은 제외) |
