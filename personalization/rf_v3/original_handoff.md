# DrivePick RF V3 × Current Routing Source (속도 개선 통합 준비본)

기준: 승진님 공유 `DrivePick_Current_Routing_Source.zip` (2026-12-20, 11개 소스).
**운영 서버에 바로 덮어쓰는 파일이 아닙니다.** 해당 소스에서 테스트 가능한 통합 후보를 분리했습니다.

## 이번 속도 개선 (2026-12-20)

- 기존 RF 모델(트리 120개, 입력 19개), 임계값, GroupKFold, 평균/중앙값 MAE 비교, 학습 시그니처를 유지합니다.
- `server/rf_trainer_v2.py`: 모델 파일별 잠금, 프로세스별 LRU 메모리 캐시 최대 16개, 백그라운드 작업 최대 2개 동시 실행/총 8개 대기 포함, 계정별 중복 학습 방지, 실패 시 5초 재시도 제한.
- `server/rf_server_v2.py`: 기존 동기 학습 대신 백그라운드 모델 준비 요청. 별점이 바뀌면 다음 경로/상태 요청에서 새 시그니처를 확인합니다. 별점 API 자체는 수정하지 않습니다. 신규/재학습/서버 재시작 후 초기 요청은 완료를 기다리지 않고 기존 비개인화 추천을 반환합니다. 새 모델 준비 후 다음 검색에 자동 반영됩니다. 검증을 통과하지 못한 모델 또는 변경 전 모델은 적용하지 않습니다.
- 응답 필드는 기존대로 유지하고 `cacheSource`를 추가합니다. `modelState=training`, `reason=training_pending`은 모델 준비 중, `busy/training_busy`는 작업 포화, `failed/training_failed`는 실패입니다. 준비 중에는 mlReady/validationPassed/recommendationApplied=false; trainingReady는 피드백 수량 조건입니다. 기존 캐시 파일의 시그니처가 같으면 디스크 재학습 없이 복원합니다.
- 모델/작업 제한은 서버 프로세스별입니다. 다중 Uvicorn worker 간 공유 캐시/작업 중복 방지는 제공하지 않습니다. 현 단계에서는 기존 서버의 프로세스 수를 바꾸지 말고 실제 CPU·RAM 및 동시 요청 성능을 측정하세요. DB 조회와 좌표 중복 검사는 매 요청 수행해 최신 피드백을 확인합니다.
- 최적화 파일은 위 두 RF 모듈만 바꿨습니다. 이미 이전 Current Routing Preview를 반영하고 별도 테스트 복사본에서 확인했다면 `rf_speed_only.diff`로 해당 두 모듈 차이를 확인할 수 있습니다. 전체 적용 시 기존 원본 11개 해시 검증 절차를 따르세요. 실제 운영 서버 코드 일치 확인 없이 전체 덮어쓰기 금지.

### 실행 테스트

압축을 새 폴더에 풀고, server / engine / tests가 보이는 폴더에서 CMD를 엽니다.

    python tests/test_current_rf.py
    python tests/test_rf_speed.py
    python tests/benchmark_rf_speed.py

첫 두 명령은 총 13개 테스트입니다. 세 번째 명령은 고정 시드 합성 별점 60개, 후보 3개, 반복 40회로 RF 부분만 측정합니다. 디스크 재사용 기준은 매 회 메모리 캐시를 비워 종전의 모델 파일 재로딩을 재현합니다. DB 읽기/경로 엔진/네트워크는 측정 제외입니다. 실제 도로망/운영 서버 지연 개선이 확정된 것은 아닙니다. 이번 측정 결과는 `benchmark_result.json` 및 `test_output.txt`에 있습니다.

## 기존 통합 변경 사항

- `engine/east_engine.py`: 기존 후보 탐색, C++ 경로 비용, 제한, 기존 점수 계산을 그대로 두고 실제 선택된 segment index 및 길이에서 RF 특성만 추가합니다. `engine/rf_east_features.py`가 계산합니다.
- `server/east_api.py`와 `server/drivepick_fastapi_rf.py`: 목적지·기본/확장 순환 카드에 RF 19개 특성과 스키마를 전달합니다. 기존 30~180분·10분 단위, 경유지, 복합 선호, 골목길 회피 요청·응답 계약 유지.
- `server/rf_east_integration.py`, 기존 RF V3 핵심 모듈: 검증된 로그인 ID와 공유 DB의 별점으로 학습. 20개 별점, 8개 이상 서로 다른 경로, 두 가지 이상 별점, 최소 4개 경로 그룹의 GroupKFold 검증. 평균/중앙값 기준 모델 모두 대비 MAE 0.05 이상 개선할 때에만 RF 추천 적용. 모든 후보의 예측이 준비되지 않거나 실패하면 기존 추천을 유지합니다.
- `GET /api/personalization/status`: 로그인 사용자 본인의 상태. routes 응답의 기존 `personalization.mlReady`, `personalizationApplied`, `personalizationInfo`, `recommendedRouteId`, `estimatedStars`를 유지하고 검증·학습 진행률을 추가합니다. routes의 mlReady는 추천 적용 여부, status의 mlReady는 검증 통과 여부입니다. trainingReady는 학습 자료 조건 충족 여부입니다.
- 신규 캐시 경로는 saved_models/east_rf19_v1 하위. 구버전 모델을 읽거나 덮어쓰지 않습니다.
- 공개 저장소에 올려도 되는 코드만 포함했습니다. 실제 계정, 데이터베이스, API 토큰/키, 도로 데이터, 모델 파일은 없음. ITS 중계 API/Vercel/프론트는 손대지 않았습니다.

## 도로 데이터와 학습 자료 주의

19개 입력 슬롯 = 서울·경기동부 거리 비율 2 + 서울 특성 7 + 경기동부 특성 10.
최신 공유 소스는 공통 점수 7개만 로드합니다. 통합 GPKG의 `region` 값이 정확히 `seoul`, `gg_east`인 경우에만 지역별 집계를 합니다. 이 이름은 종전 RF에서 사용하는 값으로 가정했으며 운영 GPKG에서 확인해야 합니다. `river_s/valley_s/forest2_s/cafe_s/rural_s` 열이 실제 있는 경우만 읽고 없으면 null로 유지합니다. 잘못된 지역 또는 해당 지역의 공통 관측값이 없으면 RF 특성을 생성하지 않습니다. 관측 구간의 길이 가중평균이며 관측되지 않은 값을 생성하지 않습니다. 19개 슬롯이 모두 관측됐다는 뜻은 아닙니다. 실제 열 이름/점수 정의는 용진님/승진님 데이터와 확인해야 합니다.

`rfFeatureSchema = east_rf19_v1` 표시가 붙은 새 서버측 경로 카드만 이번 모델 학습에 사용합니다. 이전 평가·경로는 삭제하지 않지만, 다른 점수 정의/스키마를 섞지 않기 위해 신규 스키마로 재계산 또는 재평가하기 전에는 학습 수에 포함하지 않습니다. **기존 사용자의 학습 진행률이 낮아질 수 있습니다.** 실제 평가 보존/이관은 최종 DB 확인 후 별도 결정해야 합니다. 기존 V3 캐시와 혼용하지 않습니다.

## 테스트 실행 (압축을 새 폴더에 풀고 CMD)

    python tests/test_current_rf.py

실제 API 라우터, 이전 공유본 DB/route_saver 기반 테스트 fixture, 로그인, 별점 저장, 실제 sklearn RF 검증/캐시를 사용합니다. 경로/도로 점수는 합성 fixture이며 실제 C++ 탐색, GPKG, 운영 DB는 사용하지 않습니다. 이전 DB 예시 파일은 tests/reference_db 아래에만 있습니다. 운영 서버에 설치하지 마세요.
최소 의존성: fastapi, httpx, PyJWT, numpy, pandas, scikit-learn(>=1.3), joblib. NetworkX 없는 최소 검증 환경은 테스트에서 사용하지 않는 legacy 검색 의존성만 stub 처리합니다. 운영 환경은 기존 엔진 의존성을 그대로 설치해야 합니다.

## 최종 통합 방법 (승진님 개발자용)

1. 최종 소스가 공유 ZIP과 동일한지 확인. 공유 ZIP을 별도 작업 폴더에 풀고, 이 패치 폴더에서:
   
       python apply_to_copy.py "원본_압축을_푼_별도_폴더"
       python apply_to_copy.py "원본_압축을_푼_별도_폴더" --apply

   11개 원본 SHA-256이 모두 일치하는 경우에만 수정합니다. 새 파일 6개 또는 기존 수정 파일이 겹치면 중단합니다. 최신 버전이 바뀌면 source_changes.diff, patch_manifest.json을 참고하여 재적용/검토해야 합니다. 교체 파일은 별도 백업합니다.
2. **최신 운영 `route_saver.py` 또는 경로 저장 로직의 화이트리스트에 `rfFeatures`와 `rfFeatureSchema` 두 키를 모두 추가**하여 routes.card_json에 그대로 기록해야 합니다. 예: 기존 `"rfFeatures", "prefScores"` → `"rfFeatures", "rfFeatureSchema", "prefScores"`. 운영 소스가 이번 ZIP에 없으므로 의도적으로 수정하지 않았습니다. 예제만 tests/reference_db/route_saver.py에 포함했습니다. 저장되는 키는 서버 생성 응답에서만 받아야 합니다.
3. DB가 이전 공유본과 같은지 스키마를 확인합니다. ratings(user_id, route_id, stars, rated_at), routes(route_id, request_id, card_json, coords_json), search_requests(request_id, start_lat, start_lng, end_lat, end_lng, mode) 필요. 최신 스키마가 다르면 rf_server_v2.training_rows만 맞추어 수정합니다. DB 실제 파일/비밀키 전송 불필요.
4. 로그인 라우터/별점 API/RouteSaver 등록이 있는 운영 app에서 create_routing_router(..., get_current_user_id=검증된 계정ID dependency)를 사용하는지 확인. 최신 app 진입점과 ITS 서버 로직은 교체하지 않습니다. /api/personalization/status가 기존 앱에 이미 있다면 중복 등록하지 말고 하나로 연결합니다.
5. 실제 데이터 region & column 목록을 확인하고, 두 모드로 경로 탐색 → routeId 및 rfFeatures/스키마 저장 → 실제 테스트 계정 별점 → 모델 검증 → 추천 적용 확인. 30/40/60/180분, 경유지·복합 취향, 로그인·저장·교통정보 회귀 테스트. 실패 시 기존 추천 유지 확인. 최종 배포 전에 모델 캐시(서버만 쓰기), DB 백업, 리소스/학습 응답 시간 확인.
6. 별점 20개가 단순히 채워지는 것과 추천 활성화는 다릅니다. 고유 경로·다양한 그룹·검증 통과 필요. 같은 출발/도착 방향 반전 그룹 및 동일 경로 좌표 중복을 보수적으로 묶습니다. 실제 사용자 정확도 보장은 아닙니다.

## 현재 범위 밖

경로 대표 풍경 위치 추출/사진, 실시간 교통 회피, Docker 운영 배포는 이 RF 전용 통합 준비본에서 추가하지 않았습니다. 기존 RF V3의 풍경 기능은 별도 코드에 보존되어 있으며 필요 시 새 엔진에 연결합니다.
