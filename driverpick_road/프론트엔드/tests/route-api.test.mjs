// Node 내장 테스트만 사용: Vite 환경변수와 HTTP 서버 응답을 VM에서 주입.
// 실제 routeApi / http / driveOptions / mockApi 코드로 검사 (운영 서버·DB 접근 없음).
import { test } from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const prefs = ["curve", "straight", "forest", "water", "leisure", "quiet"];
const capability = {
  engine: "east-v2-cpp",
  preferences: prefs.map(id => ({ id })),
  outing: { id: "culture" },
  durationsMin: [30, 60, 90, 120],
  areas: ["서울", "구리", "남양주", "하남", "광주", "가평", "양평", "여주"],
};
const plain = value => JSON.parse(JSON.stringify(value));
const response = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const destination = (...prefs) => ({
  mode: "destination", start: { position: [37.5257, 126.9246] },
  end: { position: [37.5445, 127.0375] }, options: { prefs },
});
const routeResponse = (body) => ({
  routes: ["fastest", ...(body.options?.preferences ?? [])].map(id => ({
    id, isMock: false, distanceKm: 13.46, features: [], coords: [[37.52, 126.92], [37.54, 127.03]],
  })),
});
async function load(handler, enabled = true) {
  const calls = [];
  const modules = new Map();
  const store = new Map();
  const context = vm.createContext({
    console, AbortController, Response, Event,
    // 대기 간격만 축소, 네트워크 timeout은 그대로.
    setTimeout: (fn, ms) => setTimeout(fn, [300, 400, 800].includes(ms) ? 0 : ms),
    clearTimeout,
    localStorage: {
      getItem: key => store.get(key) ?? null,
      setItem: (key, val) => store.set(key, val),
      removeItem: key => store.delete(key),
    },
    window: { dispatchEvent() {} },
    fetch: async (url, options) => {
      const call = { url, method: options.method, body: options.body ? JSON.parse(options.body) : undefined, signal: options.signal };
      calls.push(call);
      return handler(call, calls);
    },
  });
  async function getModule(file) {
    if (modules.has(file)) return modules.get(file);
    const mod = new vm.SourceTextModule(await fs.readFile(file, "utf8"), {
      context, identifier: file,
      initializeImportMeta(meta) { meta.env = { VITE_USE_BACKEND: enabled ? "true" : "false" }; },
    });
    modules.set(file, mod);
    return mod;
  }
  const mod = await getModule(path.join(root, "src/api/routeApi.js"));
  await mod.link((specifier, parent) => {
    const file = path.resolve(path.dirname(parent.identifier), specifier);
    return getModule(file.endsWith(".js") ? file : file + ".js");
  });
  await mod.evaluate();
  return { api: mod.namespace, calls, modules };
}

test("v2: 7개 지원 목록, 실제 경로 4개 및 새 요청 포맷", async () => {
  const { api, calls } = await load(c => response(c.method === "GET" ? capability : routeResponse(c.body)));
  const result = await api.fetchRoutes(destination("water", "quiet", "culture"));
  assert.deepEqual(plain(api.getServerPrefs()), [...prefs, "culture"]);
  assert.equal(api.getServerInfo().status, "ready");
  assert.deepEqual(plain(calls[1].body.options), { preferences: ["water", "quiet", "culture"] });
  assert.deepEqual(plain(result.routes.map(r => r.id)), ["fastest", "water", "quiet", "culture"]);
  assert.ok(result.routes.every(r => r.isMock === false));
});

test("첫 GET 502, 재조회 성공: 구버전 조회 없이 실제 탐색", async () => {
  const { api, calls } = await load((c, all) => all.length === 1 ? response({}, 502) : response(c.method === "GET" ? capability : routeResponse(c.body)));
  const result = await api.fetchRoutes(destination("water"));
  assert.deepEqual(calls.map(c => c.url), ["/api/routes/options", "/api/routes/options", "/api/routes"]);
  assert.ok(result.routes.every(r => !r.isMock));
});

test("3회 조회 실패 후 오류, 이후 재시도 성공 및 구독 화면 상태 갱신", async () => {
  let down = true;
  const { api, calls } = await load(c => response(down ? {} : c.method === "GET" ? capability : routeResponse(c.body), down ? 502 : 200));
  const states = [];
  const unsub = api.subscribeServerInfo(info => states.push(info.status));
  await assert.rejects(api.fetchRoutes(destination("water")), /지원 목록을 확인하지 못했어요/);
  assert.equal(calls.length, 3);
  assert.equal(api.getServerInfo().kind, "unknown");
  assert.equal(api.getServerPrefs(), null);
  down = false;
  const result = await api.fetchRoutes(destination("water"));
  assert.equal(result.routes.length, 2);
  assert.deepEqual(states, ["loading", "error", "loading", "ready"]);
  unsub();
});

test("네트워크 실패와 잘못된 JSON도 Mock 없이 오류", async () => {
  const { api, calls } = await load((c, all) => {
    if (all.length === 1) throw new Error("network down");
    if (all.length === 2) return new Response("Bad Gateway", { status: 200 });
    return response({ preferences: ["invalid"] });
  });
  await assert.rejects(api.fetchRoutes(destination("quiet")), /지원 목록/);
  assert.equal(calls.length, 3);
  assert.ok(calls.every(c => c.method === "GET"));
});

test("v2 404일 때만 확인된 v1 사용, 별칭 매핑 유지", async () => {
  const { api, calls } = await load(c => c.url === "/api/routes/options" ? response({ detail: "Not Found" }, 404)
    : c.method === "GET" ? response({ prefs: ["winding", "leisure", "forest"] }) : response(routeResponse(c.body)));
  await api.fetchRoutes(destination("culture", "curve"));
  assert.equal(api.getServerInfo().kind, "v1");
  assert.deepEqual(plain(calls[2].body.options.prefs), ["leisure", "winding"]);
  assert.deepEqual(calls.map(c => c.url), ["/api/routes/options", "/api/route-prefs", "/api/routes"]);
});

test("지원 목록 API 둘 다 없음: 지원되지 않는 구버전으로 추정하지 않음", async () => {
  const { api, calls } = await load(() => response({ detail: "Not Found" }, 404));
  await assert.rejects(api.fetchRoutes(destination("forest")), /지원 목록/);
  assert.equal(api.getServerInfo().kind, "unknown");
  assert.equal(calls.length, 2);
});

test("지원되지 않는 목적지 취향 포함 시 전체 Mock 전환 금지", async () => {
  const { api, calls } = await load(() => response({ preferences: [{ id: "forest" }] }));
  await assert.rejects(api.fetchRoutes(destination("forest", "water")), /지원하지 않는 취향/);
  assert.equal(calls.length, 1);
});

test("목적지 POST 오류는 자동 재전송/Mock 없이 전달", async () => {
  const { api, calls } = await load(c => c.method === "GET" ? response(capability) : response({}, 502));
  await assert.rejects(api.fetchRoutes(destination("curve")), /502/);
  assert.equal(calls.filter(c => c.method === "POST").length, 1);
});

test("서버가 반환한 Mock 또는 실제 여부 불명 경로 거부", async () => {
  for (const isMock of [true, undefined]) {
    const { api } = await load(c => c.method === "GET" ? response(capability) : response({ routes: [{ id: "fastest", isMock }] }));
    await assert.rejects(api.fetchRoutes(destination("forest")), /실제 도로 경로를 확인하지 못했어요/);
  }
});

test("동시 조회 하나로 합치고 기본·숲길 비교 요청 호환", async () => {
  const { api, calls } = await load(c => response(c.method === "GET" ? capability : routeResponse(c.body)));
  const request = destination("forest");
  request.options.compare = true;
  await Promise.all([api.loadServerPrefs(), api.fetchRoutes(request)]);
  assert.equal(calls.filter(c => c.method === "GET").length, 1);
  assert.deepEqual(plain(calls[1].body.options), { shape: null, scenery: ["green"] });
});

test("명시적 오프라인 Mock 모드는 기존처럼 동작", async () => {
  const { api, calls } = await load(() => { throw new Error("Unexpected request"); }, false);
  const result = await api.fetchRoutes(destination("water"));
  assert.ok(result.routes.every(r => r.isMock));
  assert.equal(calls.length, 0);
});

test("순환 기본 탐색은 실제, 미구현 경유지/취향은 안내와 함께 예시 유지", async () => {
  const { api, calls } = await load(c => response(c.method === "GET" ? capability : { routes: [{ id: "loop-1", isMock: false }] }));
  const request = { mode: "loop", start: destination().start, durationMin: 60 };
  assert.equal((await api.fetchRoutes(request)).routes[0].isMock, false);
  const mock = await api.fetchRoutes({ ...request, loopOptions: { prefs: ["curve"] } });
  assert.ok(mock.routes.every(r => r.isMock));
  assert.ok(mock.notices.some(n => n.includes("예시")));
  assert.equal(calls.filter(c => c.method === "POST").length, 1);
});

test("헤더 수신 후 JSON 본문이 정체되어도 timeout이 작동", async () => {
  const { modules } = await load(c => ({
    ok: true, status: 200,
    json: () => new Promise((resolve, reject) => c.signal.addEventListener("abort", () => reject(new Error("aborted")), { once: true })),
  }));
  const http = modules.get(path.join(root, "src/api/http.js")).namespace;
  await assert.rejects(http.requestJson("GET", "/api/routes/options", undefined, { timeoutMs: 20 }), /응답이/);
});
