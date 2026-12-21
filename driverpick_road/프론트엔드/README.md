# DrivePick 프론트엔드 디자인 시안

DrivePick 화면 시안 전체(React + Vite + Leaflet)입니다.
- 서버 없이 돌아가는 독립 시연입니다. 경로는 저장된 예시 경로(여의도 → 서울숲, 순환 코스 A·B·C)를 씁니다.
- 운영 프론트(drivepick-frontend)에 옮기는 방법은 4장에 있습니다.
- 배포된 시연 화면: https://drivepick-nav-demo.vercel.app (운영과 별개의 Vercel 프로젝트이고, 아래 0장의 차단 설정이 배포에도 걸려 있음)
- 길안내는 넣지 않았습니다 (팀 결정). 원래 시안에 있던 "길안내 시작"(진행도 시연)도 뺐습니다.

## 0. 운영 서버와 완전히 분리된 시안입니다
이 시안은 실행해도 현재 운영 중인 서버·DB·배포에 **아무 영향이 없도록** 운영 주소와 API 연결을 모두 뺀 상태로 만들었습니다.
여러 사람이 동시에 띄워도, 로그인·저장·경로 찾기를 눌러도 운영 서버로는 요청이 한 번도 가지 않습니다.

| 막아 둔 것 | 어떻게 |
|---|---|
| 백엔드 API (`/api/routes`, `/api/auth/*`, 저장·별점 등) | `vite.config.js`에서 `DRIVEPICK_ISOLATED=true`로 고정. 서버 요청 공통 코드(`src/api/http.js`)가 요청을 보내기 전에 막음. 경로 찾기는 저장된 예시 경로(`src/api/mockApi.js`)로 대신함 |
| 백엔드 사용 설정 | `VITE_USE_BACKEND`를 `false`로 고정. `.env` 파일을 읽지 않음(`envDir: false`) |
| 운영 주소·프록시 | Vercel 설정, 운영 `.env`, `/api` 프록시를 넣지 않음. 개발 서버는 127.0.0.1에서만 열림 |
| 카카오 키 (로드뷰·장소 검색·교통) | 키를 빈 값으로 고정해 호출하지 않음. 로드뷰·실시간 교통·주유소는 화면에서 꺼 둠 |
| 브라우저 보안 정책(CSP) | `connect-src 'self'`: 자기 자신(127.0.0.1) 말고는 요청할 수 없음. 지도 이미지는 OpenStreetMap 타일만 허용 |
| 로그인 | 시연용 가짜 계정만 만들고, 별점·저장은 브라우저 메모리에만 기록. 저장 이름도 운영과 다름(`drivepick_isolated_preview_session`)이라 운영 로그인과 섞이지 않음 |

- 외부로 나가는 것은 OpenStreetMap 지도 이미지뿐입니다.
- 화면에 있는 외부 링크(카카오맵·구글 지도·관광 정보 등)는 사용자가 눌렀을 때만 열립니다.

**운영 프론트에 옮길 때 주의:** 위의 막아 둔 설정(`vite.config.js`, `src/api/http.js`의 `DRIVEPICK_ISOLATED` 줄, `envDir: false`, CSP)은 **옮기지 마세요.**
- 운영 프론트는 자기 설정(운영 주소, `.env`, Vercel 프록시, 로그인)을 그대로 씁니다.
- 옮기는 것은 3장의 디자인 변경 부분뿐입니다.

## 1. 실행
Node 20 이상(**64비트**)이 필요합니다. 32비트 Node는 빌드 도구(rolldown)가 동작하지 않습니다.
```powershell
npm install
npm run dev          # http://127.0.0.1:4187
npm run build        # dist/ 에 빌드
npm run preview      # 빌드 결과를 4187에서 실행
```
- `vite.config.js`는 시연용 설정입니다.
  - 백엔드 연결(`VITE_USE_BACKEND`)과 카카오 키를 강제로 끕니다. `.env`를 읽지 않습니다.
  - 브라우저 보안 정책(CSP)으로 로컬 요청과 OpenStreetMap 지도 이미지만 허용합니다.
- 경로 API 정규화 시험: `node --experimental-vm-modules --test tests/route-api.test.mjs` (13개 통과)

## 2. 화면 사용법
1. "목적지로 가기" 또는 "한 바퀴 돌기"를 누릅니다.
2. 경로를 찾으면 결과 카드에서 경로를 고르고, 지도에서 경로·명소·주차장을 봅니다.
3. 모바일(폭 750px 이하)에서는 결과가 아래에서 끌어올리는 시트로 나옵니다.
   - 손잡이를 끌거나 탭하면 20%, 46%, 88% 높이로 바뀝니다.
   - 위로 튕기면 펼쳐지고, 아래로 튕기면 접힙니다.

## 3. 원래 시안에서 바뀐 것
| 바뀐 것 | 파일 |
|---|---|
| 검색 버튼 색을 파란색에서 서비스 초록색(`--green`)으로 맞춤 | `src/polished.css` |
| 글자 굵기 정리 (너무 두꺼운 굵기를 한 단계씩 낮춤, `b`·`strong`은 600) | `src/App.css`, `src/preview.css`, `src/polished.css` |
| 모바일 결과 화면을 끌어올리는 시트로 바꿈 | `src/utils/useBottomSheet.js`(새 파일), `src/App.jsx`, `src/polished.css` |
| 지도가 시트에 가려지지 않게 경로를 시트 위쪽에 맞추고, 지도 크기가 바뀌면 다시 그림 | `src/components/MapView.jsx` |
| 주차장 팝업 표기를 "주차 대수 N대"로 바꿈 | `src/components/StopPopup.jsx` |
| "길안내 시작" 버튼과 진행도 시연(`GuidancePreview`) 삭제 | `src/App.jsx`, `src/components/ResultsPanel.jsx`, `src/components/MapView.jsx` |
| 움직임 효과 (아래 표) | `src/components/MapView.jsx`(`DrawnPolyline`), `src/components/ResultsPanel.jsx`(`useCrossfade`), `src/polished.css` 맨 아래 |

움직임 효과: 과하지 않게, 조작에 반응하는 정도만 넣었습니다.
| 상황 | 효과 |
|---|---|
| 처음 화면 풍경 카드에 마우스를 올릴 때 | 사진이 약 3% 커짐 |
| 경로를 추천받거나 다른 경로를 고를 때 | 지도 위 경로 선이 출발지부터 그려짐 (약 0.9초, 순환 코스는 가는 길 → 오는 길 순서) |
| 경로를 바꿀 때 | 대표 사진이 이전 사진에서 새 사진으로 부드럽게 넘어감 |
| 명소·주차장·주유소 마커를 누를 때 | 정보창이 살짝 올라오며 나타남 |
| "경로 상세 보기", "GPX 안내"를 누를 때 | 아래로 부드럽게 펼쳐짐 (높이 애니메이션은 크롬·엣지 최신판, 다른 브라우저는 서서히 나타남) |
| 모바일 결과 화면 | 아래 시트가 손가락을 따라 움직이고, 놓으면 가까운 높이로 부드럽게 멈춤 |

- 기기에서 "동작 줄이기"를 켠 사용자에게는 움직임 효과를 모두 끕니다 (`prefers-reduced-motion`).

- 바뀐 줄 전체는 `디자인_변경사항.diff`에 있습니다.

## 4. 운영 프론트(drivepick-frontend)에 옮길 때

### AI에게 맡길 때 (그대로 붙여넣기)
```text
이 폴더(DrivePick 프론트 디자인 시안)의 디자인 변경을 운영 프론트엔드에 옮겨 줘. README.md 3장이 바뀐 목록이야.
- 디자인_변경사항.diff 와 src/utils/useBottomSheet.js(새 파일)를 기준으로 옮겨.
- 기존 API 호출·로그인·Vercel 설정·경로 데이터는 바꾸지 마.
- 이 시안은 운영 서버와 분리하려고 API·주소를 막아 둔 상태야(README 0장). vite.config.js, src/api/http.js의
  DRIVEPICK_ISOLATED 차단, envDir:false, CSP 같은 시안 전용 설정은 운영 프론트에 옮기지 마.
- 운영 프론트의 파일 구조가 다르면 diff를 그대로 적용하지 말고 같은 화면이 되게 맞춰 넣어.
- 운영 프론트에 "길안내 시작" 버튼이 있으면 빼는 게 팀 결정이야. GPX 다운로드는 그대로 둬.
- 끝나면 바꾼 파일 목록과, PC·모바일 폭에서 경로 찾기 → 결과 보기까지 확인한 결과를 알려 줘.
```

### 직접 옮길 때
1. `src/utils/useBottomSheet.js`를 복사합니다.
2. `디자인_변경사항.diff`대로 아래 파일을 고칩니다.
   - `App.jsx`: 시트 연결(`useBottomSheet`, `sheet-handle`), 길안내 버튼 삭제
   - `MapView.jsx`: 시트 높이만큼 경로 맞춤, 크기 변화 감지, 경로 선 그리기(`DrawnPolyline`)
   - `ResultsPanel.jsx`: 길안내 버튼 삭제, 대표 사진 전환(`useCrossfade`, `.scenery-fade`)
   - `StopPopup.jsx`: "주차 대수 N대"
   - `App.css`·`preview.css`·`polished.css`: 색, 굵기, 시트 스타일, 움직임 효과(`polished.css` 맨 아래)
3. 휴대폰 폭에서 시트를 끌어 올리고 내려 보고, 지도에서 경로가 시트에 가려지지 않는지 확인합니다.

## 5. 시연 범위 (원래 시안에서 이어짐)
- 명소·주차장 버튼은 시안에 넣어 둔 로컬 데이터(`src/data/preview-*.json`)를 씁니다.
- 로그인은 시연용 계정만 만들고, 별점·경로 저장은 브라우저 메모리에만 기록합니다.
- 로드뷰, 실시간 교통, 주유소, 외부 지도 앱 연결은 독립 시연에서 꺼 두었습니다.
- 사진은 생성한 대표 이미지이고, 실제 경로에서 찍은 사진이 아닙니다.
- 길안내는 팀 결정으로 넣지 않았습니다. 경로는 "GPX 다운로드"로 다른 앱에서 씁니다.
