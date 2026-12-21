// 경로의 취향 점수를 기본 경로와 비교 (예: 수변길 +0.45 · 숲길 −0.17)
// - v2 서버: route.prefScores = { water, forest, straight, winding, leisure, quiet } (0~1, 길이 가중 평균)
// - v1 서버: route.scores = { green, water, curve, straight, culture, ... } 중 같은 점수 사용
// - 예시(Mock) 경로에는 점수가 없어서 표시하지 않음
import { findPreference, PREFERENCES } from "../config/driveOptions";

function scoreOf(route, pref) {
  const v2 = route?.prefScores?.[pref.id];
  if (Number.isFinite(v2)) return v2;
  const v1 = pref.scoreKey ? route?.scores?.[pref.scoreKey] : null;
  return Number.isFinite(v1) ? v1 : null;
}

export function prefScoreChanges(route, base, prefIds = []) {
  if (!route || !base || route.id === base.id) return [];
  return prefIds
    .map((id) => findPreference(id))
    .filter(Boolean)
    .map((pref) => {
      const now = scoreOf(route, pref);
      const before = scoreOf(base, pref);
      if (now == null || before == null) return null;
      return { id: pref.id, label: pref.label, delta: now - before };
    })
    .filter(Boolean);
}

// +0.45 / −0.17 / ±0.00
export function formatDelta(delta) {
  if (Math.abs(delta) < 0.005) return "±0.00";
  return `${delta > 0 ? "+" : "−"}${Math.abs(delta).toFixed(2)}`;
}

const featureMetrics = {
  "녹지": "forest",
  "숲길": "forest",
  "수변": "water",
  "수변길": "water",
  "곡선": "curve",
  "곡선길": "curve",
  "와인딩": "curve",
  "직선": "straight",
  "직선길": "straight",
  "볼거리": "culture",
  "문화": "culture",
  "나들이": "culture",
  "여유길": "leisure",
  "조용한길": "quiet",
};

// Older saved examples contain labels and scores as strings. Preserve their
// original metrics, including tree-lined streets and the traffic proxy.
export function parseFeatureScore(text) {
  if (typeof text !== "string") return null;
  const match = text.match(/^(.+?)\s+점수\s+([0-9]+(?:\.[0-9]+)?)(?:\s*→\s*([0-9]+(?:\.[0-9]+)?))?$/);
  if (!match) return null;
  const [, label, first, second] = match;
  return {
    id: featureMetrics[label] ?? "feature:" + label,
    label,
    before: second == null ? null : Number(first),
    current: Number(second ?? first),
  };
}

export function routeScoreRows(route, base) {
  if (!route) return [];
  const rows = new Map();
  // A raw fixture may include the exact before/after values for its own metric.
  for (const feature of route.features ?? []) {
    const score = parseFeatureScore(feature);
    if (score) rows.set(score.id, score);
  }
  for (const pref of PREFERENCES) {
    const current = scoreOf(route, pref);
    if (current == null || rows.has(pref.id)) continue;
    const before = base && route.id !== base.id ? scoreOf(base, pref) : null;
    rows.set(pref.id, { id: pref.id, label: pref.label, current, before });
  }
  return [...rows.values()];
}
