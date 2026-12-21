// POST /api/traffic  (Vercel 서버 함수 — 승진님 서버로 가지 않고 여기서 처리)
// 보내는 것: { routes: [{ id, coords: [[lat, lng], ...] }] }
// 받는 것:   { checkedAt, source, routes: { [id]: { checkedAt, source, segments: [{ from, to, level, speedKmh }] } } }
//
// ITS 인증키는 Vercel 환경변수 ITS_API_KEY에만 둠 (VITE_ 를 붙이지 않음 → 화면 코드에 안 들어감)
//
// ITS가 클라우드(Vercel) 접속을 막아서, 승진님 서버의 중계 API를 거칠 수 있게 함:
//   ITS_RELAY_URL   = 중계 주소 (예: https://…ts.net/api/its/trafficInfo)  — 있으면 중계 사용
//   ITS_RELAY_TOKEN = 중계 API 접근용 비밀 토큰
//   인증키·토큰은 HTTP 헤더로 (X-ITS-API-Key, X-DrivePick-Relay-Token), 좌표 범위 등은 URL 쿼리로
//   → 인증키가 URL(접속 로그)에 남지 않음
//
// 빠른 방식 (2026-12-21~): ITS_SNAPSHOT_URL 이 있으면 학교 PC(relay/its_snapshot.py)가 5분마다 받아 둔
//   서비스 지역 전체 속도(약 6.5만 링크, 압축 250KB)를 읽어 씀 → 탐색 요청이 ITS(2.5~4초)를 기다리지 않음
//   - 1분 안에 받은 스냅샷은 그대로, 그 뒤엔 가진 값으로 바로 답하고 새 값은 뒤에서 받음
//   - 동시에 여러 요청이 와도 학교 PC에는 한 번만 물음 (사용자 수와 관계없이 ITS 호출은 5분에 2번)
//   - 스냅샷을 못 받으면 아래의 예전 방식(경로 범위로 ITS 호출)으로 넘어감

import path from "node:path";
import { boundsOf, buildSegments, loadLinkIndexAsync, matchRoute, parseItsSpeeds } from "./_lib/trafficCore.js";

const SOURCE = "국가교통정보센터(ITS)";
const ITS_URLS = (process.env.ITS_API_URL || "https://openapi.its.go.kr:9443/trafficInfo,http://openapi.its.go.kr/trafficInfo")
  .split(",")
  .map((url) => url.trim())
  .filter(Boolean);
const RELAY_URL = (process.env.ITS_RELAY_URL || "").trim();
const RELAY_TOKEN = (process.env.ITS_RELAY_TOKEN || "").trim();
const CACHE_MS = 60_000; // 같은 범위는 1분 동안 다시 묻지 않음 (ITS는 5분 단위로 갱신)

let linkIndex = null;
let linkIndexLoading = null; // 동시에 켜진 요청들이 파일을 한 번만 읽게
function getIndex() {
  if (linkIndex) return linkIndex;
  if (!linkIndexLoading) {
    linkIndexLoading = loadLinkIndexAsync(path.join(process.cwd(), "api/_data/links.json.gz"))
      .then((idx) => (linkIndex = idx))
      .finally(() => (linkIndexLoading = null));
  }
  return linkIndexLoading;
}

const cache = new Map(); // bboxKey -> { at, speeds }
const pending = new Map(); // bboxKey -> 진행 중인 요청 (같은 범위 동시 요청은 한 번만 보냄)

// ── 스냅샷 방식 ─────────────────────────────────────────────
const SNAPSHOT_URL = (process.env.ITS_SNAPSHOT_URL || "").trim();
const SNAP_FRESH_MS = 60_000; // 이 안에 확인한 스냅샷은 학교 PC에 다시 묻지 않음
const SNAP_STALE_MS = 15 * 60_000; // ITS 기준 시각이 이 안이면 일단 그 값으로 답하고 새 값은 뒤에서 받음
const SNAP_MAX_MS = 30 * 60_000; // 새 값을 못 받을 때 이보다 오래된 값은 쓰지 않음
const SNAP_TIMEOUT_MS = 8_000;

// 응답을 보낸 뒤에도 뒤에서 받는 작업이 끝까지 돌게 (@vercel/functions 의 waitUntil 과 같은 방식, 패키지 없이)
function keepAlive(promise) {
  const ctx = globalThis[Symbol.for("@vercel/request-context")]?.get?.();
  ctx?.waitUntil?.(promise.catch(() => {}));
}

// 테스트에서 따로 만들 수 있게 상자 형태로 둠
export function createSnapshotStore({ url = SNAPSHOT_URL, token = RELAY_TOKEN, fetchImpl = fetch, now = Date.now } = {}) {
  let snap = null; // { speeds: Map, at(ms, ITS 기준), etag, checkedAt, fetchTiming }
  let inflight = null;

  async function download() {
    const t0 = performance.now();
    const res = await fetchImpl(url, {
      headers: { ...(token ? { "X-DrivePick-Relay-Token": token } : {}), ...(snap?.etag ? { "If-None-Match": snap.etag } : {}) },
      signal: AbortSignal.timeout(SNAP_TIMEOUT_MS),
    });
    const t1 = performance.now();
    if (res.status === 304 && snap) {
      snap = { ...snap, checkedAt: now(), fetchTiming: { upstreamWaitMs: Math.round(t1 - t0), notModified: true } };
      return snap;
    }
    if (!res.ok) {
      const reason = (await res.text().catch(() => "")).replace(/\s+/g, " ").slice(0, 80);
      throw new Error(`스냅샷 응답 ${res.status}${reason ? ` ${reason}` : ""}`);
    }
    const text = await res.text();
    const t2 = performance.now();
    const doc = JSON.parse(text);
    const at = Date.parse(doc.at);
    if (!doc.speeds || !Number.isFinite(at)) throw new Error("스냅샷 형식이 달라요");
    const speeds = new Map();
    for (const id in doc.speeds) speeds.set(id, Number(doc.speeds[id]));
    const t3 = performance.now();
    snap = {
      speeds,
      at,
      etag: res.headers.get("etag"),
      checkedAt: now(),
      fetchTiming: { upstreamWaitMs: Math.round(t1 - t0), downloadMs: Math.round(t2 - t1), parseMs: Math.round(t3 - t2), bytes: text.length },
    };
    return snap;
  }

  function refresh() {
    if (!inflight) inflight = download().finally(() => (inflight = null));
    return inflight;
  }

  return {
    enabled: Boolean(url),
    // 반환: { at, speeds, via, fetchTiming?, cached, waited, ageSec }
    async get() {
      const t = now();
      const pack = (s, waited) => ({
        at: s.at,
        speeds: s.speeds,
        via: "스냅샷",
        cached: !waited,
        waited,
        ageSec: Math.round((t - s.at) / 1000),
        ...(waited ? { fetchTiming: s.fetchTiming } : {}),
      });
      if (snap && t - snap.checkedAt < SNAP_FRESH_MS && t - snap.at < SNAP_STALE_MS) return pack(snap, false);
      if (snap && t - snap.at < SNAP_STALE_MS) {
        keepAlive(refresh()); // 기다리지 않음
        return pack(snap, false);
      }
      try {
        return pack(await refresh(), true); // 처음 켜졌거나 너무 오래됨 → 이번만 기다림
      } catch (error) {
        if (snap && t - snap.at < SNAP_MAX_MS) return pack(snap, false);
        throw error;
      }
    },
  };
}

const snapshotStore = createSnapshotStore();

// ITS 속도 조회 (중계 주소가 있으면 중계, 없으면 ITS 직접)
// relay: { url, token } — 테스트에서 바꿔 넣을 수 있게 인자로 받음
export async function fetchSpeeds(bounds, apiKey, fetchImpl, relay = { url: RELAY_URL, token: RELAY_TOKEN }) {
  const round = (v) => v.toFixed(3);
  const key = [bounds.minX, bounds.maxX, bounds.minY, bounds.maxY].map(round).join(",");
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < CACHE_MS) return { ...hit, cached: true };
  if (pending.has(key)) return { ...(await pending.get(key)), cached: true };
  const job = fetchSpeedsUncached(key, bounds, apiKey, fetchImpl, relay).finally(() => pending.delete(key));
  pending.set(key, job);
  return job;
}

async function fetchSpeedsUncached(key, bounds, apiKey, fetchImpl, relay) {
  const round = (v) => v.toFixed(3);

  const query = {
    type: "all",
    minX: round(bounds.minX),
    maxX: round(bounds.maxX),
    minY: round(bounds.minY),
    maxY: round(bounds.maxY),
    getType: "json",
  };
  // 중계(학교 서버)를 먼저, 실패하면 ITS 직접 호출로 한 번 더 (어느 한쪽이 막혀도 교통 정보가 나오게)
  const relayTargets = relay.url
    ? [{
        url: `${relay.url}?${new URLSearchParams(query)}`, // 인증키는 쿼리에 넣지 않음
        headers: { "X-ITS-API-Key": apiKey, ...(relay.token ? { "X-DrivePick-Relay-Token": relay.token } : {}) },
        name: "중계",
      }]
    : [];
  const targets = [
    ...relayTargets,
    // 중계가 있으면 직접 호출은 첫 주소 하나만 (둘 다 막힐 때 기다리는 시간을 줄이려고)
    ...(relayTargets.length ? ITS_URLS.slice(0, 1) : ITS_URLS).map((base) => ({
        url: `${base}?${new URLSearchParams({ apiKey, ...query })}`, // ITS 직접 호출은 쿼리 apiKey만 받음
        headers: {},
        name: base.replace(/^https?:\/\//, "").split("/")[0],
      })),
  ];

  const errors = [];
  const tStart = performance.now();
  for (const target of targets) {
    try {
      const controller = new AbortController();
      // 중계는 학교 서버를 한 번 더 거쳐 느릴 수 있어 20초, ITS 직접은 8초까지 기다림 (전체 30초 안)
      const timer = setTimeout(() => controller.abort(), target.name === "중계" ? 20_000 : 8_000);
      const t0 = performance.now();
      const res = await fetchImpl(target.url, { headers: target.headers, signal: controller.signal });
      const t1 = performance.now(); // 응답 머리(첫 바이트)까지 = 중계/ITS가 처리한 시간
      const text = await res.text();
      const t2 = performance.now(); // 본문을 다 받을 때까지
      clearTimeout(timer);
      if (!res.ok) {
        // 실패 이유를 짧게 남김 (중계 서버의 오류 문구 · 토큰을 보냈는지 여부만, 값은 남기지 않음)
        const reason = text.replace(/\s+/g, " ").slice(0, 120);
        const tokenInfo = target.name === "중계" ? (relay.token ? ", 토큰 보냄" : ", 토큰 없음(ITS_RELAY_TOKEN 미설정)") : "";
        throw new Error(`응답 ${res.status}${tokenInfo}${reason ? ` ${reason}` : ""}`);
      }
      const speeds = parseItsSpeeds(text);
      const t3 = performance.now();
      const fetchTiming = {
        upstreamWaitMs: Math.round(t1 - t0),
        downloadMs: Math.round(t2 - t1),
        parseMs: Math.round(t3 - t2),
        bytes: Buffer.byteLength(text),
        failedBeforeMs: Math.round(t0 - tStart), // 앞선 주소가 실패해서 기다린 시간
      };
      const entry = { at: Date.now(), speeds, via: target.name, fetchTiming };
      cache.set(key, entry);
      if (cache.size > 50) cache.delete(cache.keys().next().value);
      return entry;
    } catch (error) {
      if (error.its) throw error; // 키 문제 등은 다른 주소로 다시 해도 같음
      // 원인을 남겨 둠 (예: 연결 시간 초과, 인증서 문제) — 키는 메시지에 넣지 않음
      const cause = error.cause?.code || error.cause?.message || error.name;
      errors.push(`${target.name}: ${error.message}${cause && cause !== error.message ? ` [${cause}]` : ""}`);
    }
  }
  throw new Error(errors.join(" / ") || "ITS 요청 실패");
}

// 테스트에서도 쓰는 본체: { status, json }
export async function handleTraffic(body, { apiKey = process.env.ITS_API_KEY, fetchImpl = fetch, index, snapshot = snapshotStore } = {}) {
  const routes = Array.isArray(body?.routes) ? body.routes : [];
  const valid = routes
    .filter((r) => r && r.id != null && Array.isArray(r.coords) && r.coords.length >= 2)
    .slice(0, 6)
    .map((r) => ({
      id: String(r.id),
      coords: r.coords
        .slice(0, 20_000)
        .map((p) => (Array.isArray(p) ? [Number(p[0]), Number(p[1])] : [Number(p?.lat), Number(p?.lng)]))
        .filter(([lat, lng]) => Number.isFinite(lat) && Number.isFinite(lng)),
    }))
    .filter((r) => r.coords.length >= 2);
  if (!valid.length) return { status: 400, json: { error: "경로 좌표가 없어요." } };
  const useSnapshot = Boolean(snapshot?.enabled);
  if (!apiKey && !useSnapshot) return { status: 503, json: { error: "실시간 교통 인증키(ITS_API_KEY)가 아직 설정되지 않았어요.", code: "NO_KEY" } };

  // 구간별 걸린 시간을 응답에 같이 넣음 (어디가 느린지 확인용: 도로 위치 파일 읽기 / 중계·ITS / 경로 맞추기)
  const tBegin = performance.now();
  const bounds = boundsOf(valid.map((r) => r.coords));
  // 속도 요청을 먼저 보내 두고, 기다리는 동안 도로 위치 파일 읽기 + 경로 매칭을 끝냄 (둘 다 속도가 필요 없음)
  let snapshotError = null;
  const speedsPromise = useSnapshot
    ? snapshot.get().catch((error) => {
        snapshotError = error.message;
        if (!apiKey) throw error;
        return fetchSpeeds(bounds, apiKey, fetchImpl); // 스냅샷이 안 되면 예전 방식으로
      })
    : fetchSpeeds(bounds, apiKey, fetchImpl);
  speedsPromise.catch(() => {}); // 아래에서 처리
  const coldIndex = !index && !linkIndex;
  const tIndex = performance.now();
  const idx = index ?? (await getIndex());
  const indexMs = Math.round(performance.now() - tIndex);
  const tMatch = performance.now();
  const matchedAll = valid.map((route) => matchRoute(idx, route.coords));
  const matchMs = Math.round(performance.now() - tMatch);
  let entry;
  try {
    entry = await speedsPromise;
  } catch (error) {
    const msg = snapshotError && snapshotError !== error.message ? `${snapshotError} / ${error.message}` : error.message;
    return { status: 502, json: { error: `실시간 교통 정보를 받지 못했어요. (${msg})`, code: "ITS_FAIL" } };
  }
  const tFetched = performance.now();
  const checkedAt = new Date(entry.at).toISOString();
  const out = {};
  valid.forEach((route, i) => {
    out[route.id] = { checkedAt, source: SOURCE, segments: buildSegments(idx, route.coords, matchedAll[i], entry.speeds) };
  });
  const tDone = performance.now();
  const timing = {
    mode: entry.via === "스냅샷" ? "snapshot" : "bbox",
    cached: Boolean(entry.cached), // 저장본을 써서 이번 요청은 바깥에 묻지 않음
    ...(entry.ageSec != null ? { dataAgeSec: entry.ageSec } : {}), // ITS 기준 시각에서 몇 초 지난 값인지
    ...(snapshotError ? { snapshotError } : {}),
    coldIndex, // 서버 함수가 새로 켜져 도로 위치 파일을 처음 읽었는지
    indexMs,
    speedWaitMs: Math.round(tFetched - tBegin), // 도로 위치 파일 읽기·매칭과 겹쳐서 진행 (예전 itsTotalMs)
    ...(entry.cached ? {} : entry.fetchTiming),
    matchMs,
    buildMs: Math.round(tDone - tFetched),
    totalMs: Math.round(tDone - tBegin),
  };
  return { status: 200, json: { checkedAt, source: SOURCE, linkCount: entry.speeds.size, via: entry.via, timing, routes: out } };
}

export default async function handler(req, res) {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    return res.status(405).json({ error: "POST만 받아요." });
  }
  let body = req.body;
  if (typeof body === "string") {
    try {
      body = JSON.parse(body);
    } catch {
      body = null;
    }
  }
  const { status, json } = await handleTraffic(body);
  res.setHeader("Cache-Control", "no-store");
  const t = json.timing;
  if (t) {
    // 브라우저 개발자 도구 Network → Timing 탭에서 바로 보이게 (헤더는 영문만 가능)
    res.setHeader(
      "Server-Timing",
      [
        `index;dur=${t.indexMs};desc="link-index${t.coldIndex ? " (cold)" : ""}"`,
        `upstream;dur=${t.upstreamWaitMs ?? 0};desc="${json.via === "스냅샷" ? "snapshot" : json.via === "중계" ? "relay" : "its"} wait${t.cached ? " (cached)" : ""}"`,
        `download;dur=${t.downloadMs ?? 0}`,
        `parse;dur=${t.parseMs ?? 0}`,
        `match;dur=${t.matchMs}`,
        `total;dur=${t.totalMs}`,
      ].join(", ")
    );
  }
  return res.status(status).json(json);
}
