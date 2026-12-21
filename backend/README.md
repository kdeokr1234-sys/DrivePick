# DrivePick Backend (seungjin)

## 이 브랜치의 범위

학교 PC에서 2026-12-21 운영 중인 통합 백엔드 소스의 검토용 원본을 기준으로 정리했습니다. 서울 및 경기 동부 경로 추천, 순환 경로, C++ 네이티브 경로 탐색, 개인화 RF 연동, FastAPI 인증/SQLite, POI 및 ITS 중계 소스입니다.

- 이번 패키지는 현재 운영 코드 소스 스냅샷으로, GitHub 병합과 Docker 구축을 위한 기반입니다.
- 기존 경로 탐색 알고리즘/가중치/API/DB 스키마는 변경하지 않았습니다. 사용자 PC에 종속된 도로 데이터 기본 경로 2곳만 상대 경로 및 환경변수 기반으로 변경했습니다.
- RF 및 POI 통합 코드는 실제 운영 API의 동작에 필요해 포함했습니다. 각 담당자 브랜치의 코드와 중복되는 부분은 PR에서 담당자와 함께 통합해야 합니다.
- 미적용 상태인 동시 경로 탐색 가속 실험과 ITS 스냅샷 수집 기능은 포함하지 않았습니다. 실서비스 배포 중인 중계 경량화/압축 코드는 유지합니다.
- 데모 계정 자동 생성 스크립트는 기본 비밀번호가 포함되어 있어 제외했습니다. 실제 사용자 DB, 키, 토큰, 학습 모델, 데이터, 실행 포인터, 가상환경 및 빌드한 바이너리도 제외했습니다.

## 디렉터리

```text
backend/
  engine/
    east_engine.py
    native.py
    native_search.cpp
    rf_east_features.py
  server/
    server.py
    east_entry.py
    ...
  requirements.txt
  requirements.host.txt
  build_native.sh
  smoke_test.py
  .env.example
```

## 별도 전달해야 하는 파일 (공개 GitHub에 포함하지 않음)

| 파일 | 경로 (로컬) | 용도 |
|---|---|---|
| total_segments.gpkg | backend/data/east/ | 실제 도로 구간 및 선호도 특성 |
| total_nodes.gpkg | backend/data/east/ | 도로 노드 |
| total_restrictions.csv | backend/data/east/ | 교차로 회전 제약 |
| places_plus.json | backend/server/poi_data/ | 명소 |
| parking.json | backend/server/poi_data/ | 주차장 |
| forecast.json | backend/server/poi_data/ | 주차 예측 정보 |

도로/POI 데이터는 팀원 간 별도 공유하고 라이선스 및 배포 권한을 확인합니다. 기존 학습된 개인 모델/실제 별점 DB는 전달하지 않고 새 DB에서 학습할 수 있습니다. 일부 독립 RF 예제 실행용 route_features_v2.csv도 제외했습니다.

## Linux에서 실행 준비 (Docker 구성 시 참고)

운영 서버의 Python 3.10 및 설치 패키지 목록을 기준으로 직접 의존성을 고정했습니다. requirements.host.txt는 전체 설치 버전 참고용이며 새 환경의 설치 검증이 완료된 잠금 파일은 아닙니다. g++, Python 3.10 및 패키지 다운로드 가능 환경 필요.

저장소 루트에서:

```bash
python3.10 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r backend/requirements.txt
bash backend/build_native.sh
python -B backend/smoke_test.py
```

smoke_test.py는 실제 데이터 없이 임시 DB, 인증, health(routing=false), ITS 무권한 요청 및 가상 C++ 그래프를 확인합니다. 실제 데이터 및 전체 경로 탐색 검증은 별도입니다.

데이터 파일을 위 경로에 준비한 뒤 저장소 루트에서:

```bash
ROOT=$(pwd)/backend
mkdir -p "$ROOT/var"
export DRIVEPICK_ENGINE="$ROOT/server/east_entry.py"
export DRIVEPICK_EAST_DATA="$ROOT/data/east"
export DRIVEPICK_DB="$ROOT/var/drivepick.sqlite3"
# 테스트 실행 시 새 임시 비밀키 사용. 실제 환경에서는 비밀관리 방식으로 별도 보관.
export DRIVEPICK_SECRET=$(python -c 'import secrets; print(secrets.token_hex(32))')
cd "$ROOT/server"
python -m uvicorn server:create_app --factory --host 127.0.0.1 --port 8767
```

별도 테스트 머신에서 실행합니다. 운영 중인 학교 PC의 8767 포트와 충돌하지 않도록 같은 머신에서 테스트할 경우 다른 포트(예: 8877)와 독립 DB를 사용합니다.

```bash
curl http://127.0.0.1:8767/api/health
curl http://127.0.0.1:8767/api/routes/options
```

실제 지도 데이터가 정상 로딩되면 health는 {"ok":true,"routing":true}를 반환해야 합니다.

ITS 중계는 기존 방식으로 실행 사용자의 ~/.config/drivepick/its-relay-token 에 0600 권한으로 설정된 토큰을 읽습니다. 실제 토큰과 ITS API 키는 팀 내 안전한 전달 방식으로만 관리하고 Git에 커밋하지 않습니다. Vercel은 기존 헤더 계약에 따라 토큰 및 API 키를 전달합니다. Docker에서는 컨테이너 사용자 홈 아래의 토큰 파일을 읽기 전용으로 마운트하고 소유자·권한 조건을 유지합니다.

## 팀 Docker 통합 시

- backend/server을 컨테이너 작업 디렉터리로 지정하고 server:create_app --factory 사용.
- C++ 네이티브 공유 라이브러리는 이미지 안에서 컴파일하고 Git으로 전달하지 않음.
- 도로 및 POI 데이터를 별도 볼륨으로 마운트. SQLite DB와 사용자별 모델은 쓰기 가능한 별도 볼륨으로 보존.
- DB를 쓰는 FastAPI 인스턴스는 우선 1개, Uvicorn worker 1개로 시작. Docker 네트워크 내부용으로 바인딩 주소 0.0.0.0 사용.
- 팀 main 통합 후 Dockerfile/compose.yaml을 작성하고 실제 데이터 및 프론트 연동을 검증 (이번 패키지에는 팀원에게 위임된 Dockerfile/Compose를 미리 추가하지 않음).
