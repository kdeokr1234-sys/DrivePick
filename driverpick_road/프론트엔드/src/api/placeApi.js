// 장소 이름 검색
// - 카카오 REST API 키가 있으면 카카오 로컬 검색 (한국 장소에 정확)
// - 키가 없으면 OpenStreetMap(Nominatim) 검색 (키 없이 되지만 덜 정확)
// 키는 프로젝트 폴더의 .env.local 파일에 VITE_KAKAO_REST_KEY=키 형태로 넣어요.

const KAKAO_KEY = import.meta.env.VITE_KAKAO_REST_KEY;

// 서울 범위 (출발지·목적지 검색은 서울로 제한)
const SEOUL = { minLat: 37.4, maxLat: 38.0, minLng: 126.75, maxLng: 127.85 };
// 검색 범위: 처음에는 서울, 서버가 서울+경기 동부를 지원하면 routeApi가 setSearchArea로 넓힘
export const SEOUL_AREA = SEOUL;
let searchArea = SEOUL;
let searchAreaLabel = "서울·경기 동부";

export function setSearchArea(area, label) {
  searchArea = area;
  searchAreaLabel = label;
}

export function getSearchAreaLabel() {
  return searchAreaLabel;
}

export function isInServiceArea([lat, lng]) {
  return lat >= searchArea.minLat && lat <= searchArea.maxLat && lng >= searchArea.minLng && lng <= searchArea.maxLng;
}

export const PLACE_PROVIDER = "테스트 장소 데이터";

export function isInSeoul([lat, lng]) {
  return lat >= SEOUL.minLat && lat <= SEOUL.maxLat && lng >= SEOUL.minLng && lng <= SEOUL.maxLng;
}

/*
  결과 형식 (좌표는 [위도, 경도])
  [{ id, name, address, position: [lat, lng] }]
*/
export async function searchPlaces(query, area = searchArea) {
  const text = query.trim();
  if (!text) return [];
  const { localPlaces } = await import('../preview-data');
  return localPlaces.filter(p=>p.position && p.name.replaceAll(' ','').includes(text.replaceAll(' ','')) && p.position[0]>=area.minLat && p.position[0]<=area.maxLat && p.position[1]>=area.minLng && p.position[1]<=area.maxLng).filter((p,i,a)=>a.findIndex(q=>q.name===p.name)===i).slice(0,8);
}

