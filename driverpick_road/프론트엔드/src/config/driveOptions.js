// 화면에 보이는 모드·옵션·장소 목록
// 옵션 이름이나 API ID가 바뀌면 이 파일만 고치면 돼요.

// 드라이브 모드
export const DRIVE_MODES = [
  {
    id: "destination",
    label: "목적지로 가기",
    description: "출발지와 목적지를 정하고, 취향에 맞는 경로들을 비교해요.",
    highlights: ["서울·경기 동부", "취향 7가지 비교"],
  },
  {
    id: "loop",
    label: "한 바퀴 돌기",
    description: "목적지 없이 드라이브하고 출발지로 돌아오는 코스를 추천해요.",
    highlights: ["30분~2시간", "순환 코스 여러 개", "경유지·길 취향 (준비 중)"],
  },
];

// 드라이브 취향 7개 — 승진님 서버(/api/routes/options)와 같은 id·이름
// - 서버는 고른 취향마다 경로 카드를 하나씩 줌 (카드 id = 취향 id, 기본 경로는 fastest)
// - legacy: 예전 서버(v1)·예시 데이터가 아는 옵션 (shape / scenery)
// - scoreKey: 서버 경로의 scores 중 이 취향과 같은 점수 (preferenceScores가 없을 때만 씀)
export const PREFERENCES = [
  { id: "curve", label: "곡선길", hint: "굽이진 길", legacy: { shape: "curve" }, scoreKey: "curve" },
  { id: "straight", label: "직선길", hint: "곧게 뻗은 길", legacy: { shape: "straight" }, scoreKey: "straight" },
  { id: "forest", label: "숲길", hint: "녹지·숲이 많은 길", legacy: { scenery: "green" }, scoreKey: "green" },
  { id: "water", label: "수변길", hint: "강·호수 가까운 길", legacy: { scenery: "water" }, scoreKey: "water" },
  { id: "leisure", label: "여유길", hint: "카페·쉴 곳이 많은 길", legacy: {}, scoreKey: null },
  { id: "quiet", label: "조용한길", hint: "교차로가 적고 한적한 길", legacy: {}, scoreKey: null },
  { id: "culture", label: "나들이", hint: "문화시설 근처 (경기 일부는 데이터 없음)", legacy: { scenery: "culture" }, scoreKey: "culture" },
];
export const MAX_PREFS = 3;
// 같이 고르면 안 되는 조합 (예전에는 직선길+곡선길을 반반 섞어서 막았지만, 지금은 경로가 따로 나와서 없음)
export const PREF_CONFLICTS = [];

export function findPreference(id) {
  return PREFERENCES.find((pref) => pref.id === id) ?? null;
}

// 취향 목록 → 예전 서버(v1)·예시 데이터가 아는 형식 { shape, scenery }
export function prefsToLegacy(prefs) {
  const scenery = [];
  let shape = null;
  for (const id of prefs) {
    const legacy = findPreference(id)?.legacy ?? {};
    if (legacy.shape) shape = legacy.shape;
    if (legacy.scenery) scenery.push(legacy.scenery);
  }
  return { shape, scenery };
}

// 예전 이름 → 지금 취향 id (예전 공유 링크·최근 검색·저장 기록을 열 때)
const PREF_ALIASES = { winding: "curve" };
const LEGACY_TO_PREF = { straight: "straight", curve: "curve", green: "forest", water: "water", culture: "culture", tree: "forest" };
export function legacyToPrefs(options = {}) {
  let ids;
  if (Array.isArray(options.prefs)) ids = options.prefs.map((id) => PREF_ALIASES[id] ?? id);
  else if (Array.isArray(options.preferences)) ids = [...options.preferences];
  else ids = [options.shape, ...(options.scenery ?? [])].map((id) => LEGACY_TO_PREF[id]);
  if (options.relaxed) ids.push("quiet"); // 예전 "여유로운 경로" = 지금 조용한길
  return [...new Set(ids.filter((id) => findPreference(id)))].slice(0, MAX_PREFS);
}

// 어떤 형식이 와도 { prefs, shape, scenery }가 다 들어 있는 옵션으로
export function normalizeOptions(options = {}) {
  const prefs = legacyToPrefs(options);
  return { prefs, ...prefsToLegacy(prefs) };
}

// 옵션 선택 상태의 처음 값
// prefs가 화면에서 고르는 값이고, shape·scenery는 prefs에서 자동으로 만들어지는 값 (예전 서버·예시 데이터용)
export const DEFAULT_OPTIONS = {
  prefs: [], // ["water", "forest"] 최대 3개
  shape: null, // "straight" | "curve" | null
  scenery: [], // ["green", "water", "culture"]
};

// 한 바퀴 돌기 희망시간 (분): 30분~3시간 슬라이더 + 빠른 선택 버튼
export const DURATION_CHOICES = [30, 60, 90, 120];
export const DURATION_RANGE = { min: 30, max: 180, step: 10 };
export const DEFAULT_DURATION = 60;

// 90 → "1시간 30분"
export function formatMinutes(minutes) {
  const m = Math.round(minutes);
  if (m < 60) return `${m}분`;
  const h = Math.floor(m / 60);
  return m % 60 === 0 ? `${h}시간` : `${h}시간 ${m % 60}분`;
}

// 한 바퀴 돌기 02단계: 어디를 둘러볼까요? (경유지)
// area: 지도 데이터 범위 표시용 (서버가 알려주는 데이터 범위 밖이면 "데이터 준비 중")
// 좌표는 그 장소에서 가장 가까운 큰길 근처로 잡음 (서버가 1.5km 안의 도로에 붙임)
export const AUTO_WAYPOINT = { id: "auto", name: "알아서 추천", hint: "취향에 맞는 방향으로", kind: "auto" };
export const LOOP_PLACES = [
  { id: "downtown", name: "서울 도심", hint: "광화문·청계천", kind: "city", position: [37.5759, 126.9768] },
  { id: "bugak", name: "북악스카이웨이", hint: "팔각정 산길", kind: "mountain", position: [37.6018, 126.981] },
  { id: "banpo", name: "반포 한강공원", hint: "한강 다리 야경", kind: "river", position: [37.51, 126.996] },
  { id: "namhansanseong", name: "남한산성", hint: "산성 와인딩", kind: "mountain", position: [37.4787, 127.1828] },
  { id: "paldang", name: "팔당·두물머리", hint: "한강 상류 강변", kind: "river", position: [37.5345, 127.3157] },
  { id: "namyangju", name: "남양주 북한강", hint: "물의정원 강변길", kind: "river", position: [37.5786, 127.3155] },
  { id: "gapyeong", name: "가평", hint: "북한강 따라 멀리", kind: "country", position: [37.8315, 127.5097] },
];

// 한 바퀴 돌기 03단계 옵션 (처음에는 둘 다 켬)
export const LOOP_FLAGS = [
  { id: "avoidAlleys", label: "복잡한 골목 피하기", hint: "주택가 좁은 길을 덜 지나요" },
  { id: "differentReturn", label: "돌아올 땐 다른 길로", hint: "갔던 길을 되도록 다시 안 지나요" },
];
export const DEFAULT_LOOP_OPTIONS = { prefs: [], avoidAlleys: true, differentReturn: true };

export function isInArea(position, area) {
  if (!area || !position) return true;
  const [lat, lng] = position;
  return lat >= area.minLat && lat <= area.maxLat && lng >= area.minLng && lng <= area.maxLng;
}

// 빠른 선택용 장소 (테스트용). 좌표 형식: [위도, 경도]
export const SAMPLE_PLACES = [
  { id: "yeouido", name: "여의도", position: [37.5257, 126.9246] },
  { id: "seoulforest", name: "서울숲", position: [37.5445, 127.0375] },
  { id: "konkuk", name: "건대입구역", position: [37.5404, 127.0702] },
  { id: "banpo", name: "반포한강공원", position: [37.51, 126.996] },
  { id: "cityhall", name: "서울시청", position: [37.5665, 126.978] },
  { id: "jamsil", name: "잠실역", position: [37.5133, 127.1001] },
];

export function findPlace(id) {
  return SAMPLE_PLACES.find((place) => place.id === id) ?? null;
}
