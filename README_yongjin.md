# 홍용진 담당 파일 (yongjin 브랜치)

도로 데이터 생성, 길안내, 경로 주변 명소·주차장, 실시간 교통, 프론트 디자인 시안입니다.
폴더 구조는 원래 작업 폴더(`team_project`)와 같습니다. 코드 안의 상대 경로(`gg_east/data`, `공유1/...`)가 이 구조를 전제로 하기 때문입니다.

## 폴더별 내용

| 경로 | 내용 | 자세한 설명 |
|---|---|---|
| `final_total_in_seoul.py` | 서울 도로 데이터 생성 (OSM → 분할 엣지·점수·회전 제한) | 파일 맨 위 주석 |
| `final_total_in_gg_east.py` | 경기 동부 7개 시군 도로 데이터 생성 | 파일 맨 위 주석 |
| `total_navigation_project.py` | 서울 + 경기 동부를 경로 탐색용 하나로 합침 → `total_data/` | 파일 맨 위 주석 |
| `gg_east/` | 경기 동부 단계별 스크립트(`scripts/`), 검사 스크립트(`check_*.py`, `all_test.py`), 검토 기록 | `REVIEW_NOTES.md`, `DATA_CHECKLIST.md`, PDF 2개 |
| `공유파일/` | 공유 데이터 확인용 시험 코드, 컬럼 설명서 | `컬럼정리.pdf` |
| `NAV_project/` | 길안내 모듈 (`nav.js`, `/api/nav/*` 예제 서버, 포트 8789) | `NAV_project/README.md` |
| `POI_project/` | 경로 주변 명소 추천 (`poi.js`, 포트 8787), `parking_v2/` 공영주차장·빈자리 예측 | 각 폴더 `README.md` |
| `traffic_code/` | 실시간 교통 (Vercel 함수 `/api/traffic`, ITS 5분 스냅샷 중계) | `traffic_code/README.md` |
| `driverpick_road/프론트엔드/` | 프론트엔드 디자인 시안 (React + Vite, 운영 서버와 분리된 시연판) | 폴더 안 `README.md` |
| `발표정리/` | 데이터 정리 발표 자료 | |

## 깃에 올리지 않은 것

**대용량 도로 데이터.** GitHub 한 파일 한도(100MB)를 넘거나 다시 만들 수 있는 결과물이라 공유파일 폴더로 따로 전달합니다.

| 파일 | 둘 위치 | 크기 |
|---|---|---|
| `total_segments.gpkg`, `total_edges.gpkg`, `total_nodes.gpkg`, `total_restrictions.csv` | `공유1/` 또는 `total_data/` (경로 탐색·길안내·명소가 사용) | 약 400MB |
| `gg_segments_final.gpkg`, `gg_edges_final.gpkg`, `gg_nodes.gpkg`, `restrictions_gg.csv` | `gg_east/data/` | 약 220MB |
| `south-korea-261104.osm.pbf` | 저장소 맨 위 (데이터를 처음부터 다시 만들 때만) | 290MB |
| 경기 동부 원자료 (상가정보 zip 등) | `gg_east/raw/` | |

- 명소·주차 모듈의 `.gpkg` 출력은 빼고 같은 내용의 `.json`/`.geojson`만 넣었습니다.
- 교통 모듈의 표준노드링크 색인 `api/_data/links.json.gz`(9MB)는 따로 전달합니다.

**그 밖에 뺀 것:** API 키(모두 환경변수로 읽음, 값은 없음), 예전 QA·실험 스크립트(`회전제한_실험`, `길안내_보관`, 11월 QA 스크립트), 빌드 결과(`dist-*`), `node_modules`, 백업(`*.bak`), 엑셀·CSV 원자료.

## 알아 둘 점
- `final_total_in_seoul.py` 17번째 줄 `BASE`가 `C:\전전심설\hw3\team_project`로 고정돼 있습니다. 다른 PC나 Docker에서 돌릴 때는 이 경로를 바꿔야 합니다. 나머지 파일은 자기 위치 기준 상대 경로를 씁니다.
- 필요한 환경변수: `ITS_API_KEY`, `SNAPSHOT_TOKEN`(교통 중계), Vercel 쪽 `ITS_SNAPSHOT_URL`, `ITS_RELAY_TOKEN`, 프론트 `VITE_KAKAO_REST_KEY`, `VITE_KAKAO_JS_KEY`.
- Python 라이브러리: networkx, geopandas, shapely 2, pyogrio, pyproj, numpy, pandas, scipy, scikit-learn, osmium, pyrosm, rasterio, matplotlib. Node 18 이상(프론트는 64비트 Node 20 이상).
