import { routeScoreRows } from "./prefScores";

const descriptions = {
  fastest: "짧은 주행 거리를 우선해요.",
  water: "강·호수 주변 길을 고려해요.",
  forest: "녹지와 숲을 고려해요.",
  curve: "굽이진 도로를 우선해요.",
  straight: "곧게 뻗은 도로를 우선해요.",
  leisure: "카페와 쉬어 갈 곳을 고려해요.",
  quiet: "한적한 도로 특성을 고려해요.",
  culture: "문화시설 주변 길을 고려해요.",
  loopA: "한강을 둘러오는 순환 코스예요.",
  loopB: "공원·녹지를 둘러오는 코스예요.",
  loopC: "가로수길을 둘러오는 코스예요.",
};

const improvedDescriptions = {
  water: "강변 풍경을 기대할 수 있는 길이에요.",
  forest: "녹지가 더 풍부한 경로예요.",
  curve: "굽이진 길을 따라 달리는 코스예요.",
  straight: "곧게 뻗은 길이 특징이에요.",
  leisure: "쉬어 갈 곳 주변의 특성이 더 잘 반영돼요.",
  quiet: "한적한 도로 특성이 더 잘 반영돼요.",
  culture: "문화시설 주변 특성이 더 잘 반영돼요.",
};

export function routeDescription(route, base) {
  if (!route) return "";
  // These two older examples use different underlying measures.
  if (route.isMock && route.id === "leisure" && route.features?.some(f => f.startsWith("가로수 점수"))) {
    return "가로수길 기반 예시 코스예요.";
  }
  if (route.isMock && route.id === "quiet" && route.features?.some(f => f.startsWith("정체 적음 점수"))) {
    return "정체 관련 지표로 고른 예시 경로예요.";
  }
  const ownScore = routeScoreRows(route, base).find(row => row.id === route.id);
  if (ownScore?.before != null && ownScore.current - ownScore.before >= 0.005 && improvedDescriptions[route.id]) {
    return improvedDescriptions[route.id];
  }
  return descriptions[route.id] ?? (route.legs ? "출발지로 돌아오는 순환 코스예요." : "선택한 조건을 고려한 추천 경로예요.");
}
