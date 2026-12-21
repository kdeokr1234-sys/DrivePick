import { legacyToPrefs } from "../config/driveOptions";

// 검색 조건을 주소(URL)에 담아 공유하고, 그 주소로 들어오면 조건을 복원
// 예: ?m=destination&s=37.5257,126.9246,여의도&e=37.5445,127.0375,서울숲&o=water,forest
//     (예전 링크의 o=relaxed,winding / o=curve,green 같은 값도 읽어서 지금 취향으로 바꿔요)
//     ?m=loop&s=37.5404,127.0702,건대입구역&d=120&w=37.53450,127.31570,팔당·두물머리&lo=water,forest,avoidAlleys,differentReturn
//     (w가 없으면 경유지 알아서, lo에는 취향 id와 켠 옵션)

function placeToParam(place) {
  const [lat, lng] = place.position;
  return `${lat.toFixed(5)},${lng.toFixed(5)},${place.name}`;
}

function paramToPlace(text) {
  if (!text) return null;
  const [lat, lng, ...rest] = text.split(",");
  const position = [Number(lat), Number(lng)];
  if (!position.every(Number.isFinite)) return null;
  return { name: rest.join(",") || "공유된 위치", position };
}

const LOOP_FLAG_IDS = ["avoidAlleys", "differentReturn"];

export function buildShareUrl({ mode, start, end, options, durationMin, waypoint = null, loopOptions = null }) {
  const params = new URLSearchParams({ m: mode, s: placeToParam(start) });
  if (mode === "loop") {
    params.set("d", String(durationMin));
    if (waypoint) params.set("w", placeToParam(waypoint));
    const picked = [...(loopOptions?.prefs ?? []), ...LOOP_FLAG_IDS.filter((id) => loopOptions?.[id])];
    if (picked.length > 0) params.set("lo", picked.join(","));
  } else {
    params.set("e", placeToParam(end));
    const picked = [...(options.prefs ?? [])];
    if (picked.length > 0) params.set("o", picked.join(","));
  }
  return `${window.location.origin}${window.location.pathname}?${params}`;
}

// 주소에 공유된 조건이 있으면 꺼내기 (없으면 null)
export function readShareUrl() {
  const params = new URLSearchParams(window.location.search);
  const mode = params.get("m");
  if (mode !== "destination" && mode !== "loop") return null;
  const start = paramToPlace(params.get("s"));
  if (!start) return null;
  if (mode === "loop") {
    const durationMin = Number(params.get("d")) || 60;
    const waypoint = paramToPlace(params.get("w"));
    const picked = (params.get("lo") ?? "").split(",").filter(Boolean);
    // 예전 링크(lo 없음)는 옵션을 끈 채로
    const loopOptions = {
      prefs: legacyToPrefs({ prefs: picked }),
      avoidAlleys: picked.includes("avoidAlleys"),
      differentReturn: picked.includes("differentReturn"),
    };
    return { mode, start, end: null, durationMin, waypoint, loopOptions };
  }
  const end = paramToPlace(params.get("e"));
  if (!end) return null;
  const picked = (params.get("o") ?? "").split(",").filter(Boolean);
  const relaxed = picked.includes("relaxed");
  const ids = picked.filter((id) => id !== "relaxed");
  // 새 링크는 취향 id, 예전 링크는 shape·scenery id → App에서 normalizeOptions로 정리
  const isOld = ids.some((id) => id === "green" || id === "tree"); // 아주 예전 링크 (o=curve,green)
  const options = isOld
    ? {
        relaxed,
        shape: ids.find((id) => id === "straight" || id === "curve") ?? null,
        scenery: ids.filter((id) => ["green", "water", "tree", "culture"].includes(id)),
      }
    : { relaxed, prefs: ids };
  return { mode, start, end, options };
}

// 주소창의 공유 조건 지우기 (조건을 바꾸면 예전 주소가 남지 않도록)
export function clearShareUrl() {
  if (window.location.search) {
    window.history.replaceState(null, "", window.location.pathname);
  }
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // 클립보드 권한이 없을 때 대체 방법
    const area = document.createElement("textarea");
    area.value = text;
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  }
}

// 서버에 저장된 공유 코드 (?share=코드) — 서버가 있을 때 쓰는 짧은 공유 링크
export function readShareCode() {
  return new URLSearchParams(window.location.search).get("share");
}

export function shareCodeUrl(code) {
  return `${window.location.origin}${window.location.pathname}?share=${encodeURIComponent(code)}`;
}
