# DrivePick 경로 주변 명소
demo.html을 브라우저에서 연다. API 키나 서버 없이 실행된다. 약도는 주요 도로와 일부 수계, 저장된 실제 경로를 보여준다. 배경은 생략된 구간이 있으며 안내용 지도는 아니다. 카카오맵과 서울관광 상세 링크는 인터넷이 필요하다.

## 팀 연결
브라우저에서 poi.js를 일반 script로 로드하고 places_plus.json을 한 번 읽어 createPOI(places)를 호출한다. 반환된 함수에 경로를 넘기면 된다. 또는 Node.js 18 이상에서 아래처럼 사용한다. 별도 npm 설치는 필요 없다.

```js
const recommend = require('./poi.js')(require('./data/places_plus.json'));
const {route} = require('./data/routes.json')[0];
const result = recommend({route, preferences:['water','forest'], radius_m:500, limit:5});
console.log(result.places);
```

로컬 HTTP는 node server.cjs 실행 후 POST http://127.0.0.1:8787/api/poi 로 위와 같은 객체를 JSON으로 전송한다. 로컬에서만 수신한다. 운영 연결 시 기존 백엔드에서 직접 호출하거나 같은 도메인에서 프록시한다. GET / 는 내장 데이터로 동작하는 예시 화면이다. 실제 사이트에는 아직 연결하지 않았다.

- route는 경로 순서대로 이어진 WGS84 [경도, 위도] 배열이다. Leaflet [위도, 경도]는 뒤집고 EPSG:5186은 좌표 변환한다. 주요 경유지만 연결하면 도로와 다른 선이 된다.
- 2~10000점, 연속한 두 점 최대 5km, 총 600km 이내. 범위 50~2000m, 결과 1~10개. 기본 반경 500m, 최대 5개.
- preferences는 water, forest, straight, curve, leisure, quiet 중 최대 2개다. 직선과 와인딩은 함께 선택할 수 없다. categories는 cafe, nature, view, culture 중 원하는 유형 배열이다.
- 결과의 distance_from_route_m는 장소 대표점과 경로 선분 사이의 근사 직선거리, along_route_m는 출발점부터 가까운 지점까지 누적거리다. 반경 내 후보 수는 candidate_count. 편도별로 호출하면 왕복 중복 지점의 모호성이 줄어든다.
- 주차 parking과 차량 접근 vehicle_access는 null이다. road_m은 비고속 일반 도로 형상까지의 거리다. 주차장·출입구·실제 차량 우회·영업을 보장하지 않는다. 향후 nearby_parking에 주변 공영주차장과 직선거리를 별도로 붙일 수 있다. 방문 경유지 재탐색은 외부 엔진의 역할이다.
- 1km 격자로 후보 검색 후 선분에 투영한다. 취향과 이름·분류의 일치, 직선거리, 일반 도로와의 거리, 유형 다양성, 주행 구간 분산을 적용하는 초기 규칙이다. 인기도 자료나 사용자 선호도 실측 결과는 없다. 같은 이름과 근접 장소는 추천 목록에서 억제한다.

## 데이터
- 기본 total_poi.gpkg / total_poi.geojson / places.json은 7,456곳이다. OSM south-korea-261104의 이름 있는 노드와 닫힌 way, 소상공인시장진흥공단 2026년 9월 경기 카페 자료를 사용한다. 서울권은 기존 서울 도로망 사각 범위이므로 인접 시군이 일부 포함된다. 경기 동부는 gg_region의 7개 시군이다. 동일 정규화 이름 100m 이내 중복과 일반도로 700m 초과 항목 등을 제외했다.
- 기본 실행용 poi_plus.gpkg / poi_plus.geojson / places_plus.json은 위 자료에 서울 42곳과 경기 13곳을 추가한 총 7,511곳이다. 세 형식은 동일 장소 목록이며 한 형식만 사용한다.
- 서울시 관광 문화 1,647행 중 한국어 344행을 사용했다. 서울 상가 자료의 구·도로명·건물번호 기준 건물관리번호가 하나인 249건에서 주제 키워드로 선별하고 동명을 제외했다. 건물 대표점은 추정값이다. 서울관광 URL은 제공 자료의 링크다. 경기도명소현황은 기준일 2021-03-05로 최신 영업 확인이 필요하다. 남한산성은 경기 CSV에 좌표가 없지만 별도 OSM 기록이 있다. 검토 내역은 data/review.csv에 있다.
- © OpenStreetMap contributors, ODbL 1.0. https://www.openstreetmap.org/copyright . 상가정보, 서울시 관광 문화, 경기도명소현황의 외부 배포 및 이용 조건은 공개 전 별도 확인한다. 외부 사이트 전송이나 배포는 하지 않았다.

## 시험과 재생성
node test.cjs 로 50개 경로 × 5개 취향 설정을 검증한다. 기본 반경에서 250건 모두 5개씩 반환했다. 반환 1,250개를 EPSG:5186에서 대조한 최대 직선거리 오차는 1.34m 이내였다. 화면 동작은 모의 DOM으로 검사했으며 실제 브라우저별 시각 검증은 남아 있다.
데이터 생성은 별도 사본에서만 실행한다. Python 환경에 osmium, geopandas, shapely 2, numpy, pandas, pyogrio, pyproj, scipy가 필요하다. python build_data.py "프로젝트 상위 경로" → python enrich.py "프로젝트 상위 경로" → node bundle.cjs 순서로 실행한다. 상위 경로는 team_project이고 생략하면 이 폴더의 부모다. 생성 과정은 이 모듈의 data와 demo.html만 갱신한다.
