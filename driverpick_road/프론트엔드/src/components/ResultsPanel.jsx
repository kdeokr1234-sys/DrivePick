import { useState } from "react";

const sceneryBg = (image) => `linear-gradient(0deg,rgba(10,25,19,.72),transparent 64%), url(${image})`;

// 경로를 바꾸면 대표 사진이 이전 사진에서 새 사진으로 부드럽게 넘어감 (이전 사진을 위에 겹쳐 두고 흐리게 사라지게 함)
function useCrossfade(image) {
  const [layers, setLayers] = useState({ cur: image, prev: null, n: 0 });
  if (layers.cur !== image) setLayers({ cur: image, prev: layers.cur, n: layers.n + 1 });
  return [layers, () => setLayers((l) => ({ ...l, prev: null }))];
}
import RouteList from "./RouteList";
import { assignScenery } from "../utils/scenery";
import { routeDescription } from "../utils/routeDescription";
import RouteScoreDetails from "./RouteScoreDetails";
import { LOOP_FLAGS, findPreference, formatMinutes, normalizeOptions } from "../config/driveOptions";
import { getRouteColor } from "../constants";
import { downloadGpx } from "../utils/exportRoute";
import RouteFeedback from "./RouteFeedback";
import RoadviewPreview from "./RoadviewPreview";
import TrafficMap from "./TrafficMap";
import UiIcon, { preferenceIcon } from "./UiIcon";

// 검색한 조건을 짧은 이름 목록으로 (요약 칩에 표시)
function conditionLabels(mode, options, durationMin, waypoint, loopOptions) {
  if (mode === "loop") {
    const labels = [`희망 ${formatMinutes(durationMin)}`, waypoint ? `${waypoint.name} 경유` : "경유지 알아서"];
    (loopOptions?.prefs ?? []).forEach((id) => labels.push(findPreference(id)?.label));
    LOOP_FLAGS.forEach((flag) => loopOptions?.[flag.id] && labels.push(flag.label));
    return labels.filter(Boolean);
  }
  const { prefs } = normalizeOptions(options);
  const labels = ["기본 경로"];
  prefs.forEach((id) => labels.push(findPreference(id).label));
  return labels;
}

// 순환 코스는 희망 시간과 비교 (예: "희망 30분보다 8분 길어요")
function compareWithWish(route, durationMin) {
  if (route.durationMin == null || !durationMin) return "출발지로 돌아오는 순환 코스예요.";
  const diff = Math.round(route.durationMin - durationMin);
  const wish = formatMinutes(durationMin);
  if (Math.abs(diff) <= 3) return `희망 ${wish}과 비슷한 순환 코스예요.`;
  return `희망 ${wish}보다 ${Math.abs(diff)}분 ${diff > 0 ? "길어요" : "짧아요"}.`;
}

// 순환 코스를 같은 경유지의 가장 빠른 왕복과 비교 (서버가 compare를 보낼 때)
function compareWithFastestLoop(route) {
  const fast = route.compare;
  if (!fast || fast.durationMin == null || route.durationMin == null) return null;
  const dMin = Math.round(route.durationMin - fast.durationMin);
  if (Math.abs(dMin) <= 2) return `${fast.label}과 시간이 비슷해요.`;
  return `${fast.label}(${Math.round(fast.durationMin)}분)보다 ${Math.abs(dMin)}분 ${dMin > 0 ? "더 걸려요" : "빨라요"}.`;
}

// 선택한 경로를 기본 경로와 비교한 문장 (예: "기본 경로보다 2.3km 길고 12분 빨라요")
function compareWithBase(route, base) {
  if (!base || route.id === base.id) return "다른 경로와 비교하는 기준 경로예요.";
  const dKm = route.distanceKm - base.distanceKm;
  const dMin = Math.round((route.durationMin ?? 0) - (base.durationMin ?? 0));
  const distText = Math.abs(dKm) < 0.05 ? "거리는 같고" : `${Math.abs(dKm).toFixed(1)}km ${dKm > 0 ? "길고" : "짧고"}`;
  const timeText = route.durationMin == null || base.durationMin == null || dMin === 0
    ? "시간은 비슷해요"
    : `${Math.abs(dMin)}분 ${dMin > 0 ? "더 걸려요" : "빨라요"}`;
  return `기본 경로보다 ${distText} ${timeText}.`;
}

export default function ResultsPanel({
  mode,
  start,
  end,
  options,
  durationMin,
  waypoint = null,
  loopOptions = null,
  preview = null, // 풍경 미리보기 { open, onToggle, viewpoints, active, onActive }
  routes,
  selectedId,
  onSelect,
  onHover,
  recommendedId,
  notices,
  onEdit,
  onShare,
  onToast,
  loading,
  feedback, // 별점·저장 (서버에 저장된 경로일 때만 보임)
  personalized, // 내 별점으로 학습한 RF가 추천했는지
  loggedIn,
  children, // 개인화 비교 패널처럼 결과 위에 끼워 넣을 내용
}) {
  const isMock = routes.some((route) => route.isMock);
  const selectedIndex = routes.findIndex((route) => route.id === selectedId);
  const selected = routes[selectedIndex];
  const sceneryByRoute = assignScenery(routes);
  const selectedScenery = selected ? sceneryByRoute.get(selected.id) : null;
  const [fade, clearFade] = useCrossfade(selectedScenery ?? null);
  const base = routes.find((route) => route.id === "fastest");
  const isLoop = mode === "loop";
  const [trafficOpen, setTrafficOpen] = useState(false); // 실시간 교통 보기
  const comparisonBase = isLoop ? selected?.compare : base;
  const fastestText = isLoop && selected ? compareWithFastestLoop(selected) : null;

  return (
    <div className="results">
      {/* 출발·도착 요약과 조건 수정 */}
      <div className="results-summary">
        <div className={`results-places ${isLoop?"":"places-inline"}`}>
          <div className="results-place">
            <span className="dot dot-start" />
            <span className="results-place-name">{start?.name}</span>
          </div>
          {isLoop && waypoint && (
            <div className="results-place">
              <span className="dot dot-waypoint" />
              <span className="results-place-name">{waypoint.name} (경유)</span>
            </div>
          )}
          <div className="results-place">
            <span className={`dot ${mode === "loop" ? "dot-start" : "dot-end"}`} />
            <span className="results-place-name">{mode === "loop" ? `${start?.name} (돌아오기)` : end?.name}</span>
          </div>
        </div>
        <div className="results-summary-actions">
          <button type="button" className="edit-button" onClick={onEdit}>
            조건 수정
          </button>
          {!loading && (
            <button type="button" className="edit-button share-button" onClick={onShare}>
              <UiIcon name="link" size={16} />링크 복사
            </button>
          )}
        </div>
      </div>

      <div className="results-conditions">
        {conditionLabels(mode, options, durationMin, waypoint, loopOptions).map((label) => (
          <span key={label} className="condition-chip">
            {label}
          </span>
        ))}
      </div>

      {/* Mock 데이터임을 분명히 표시 */}
      {isMock && (
        <div className="mock-banner">
          <b>저장 경로로 시연 중</b><span>현재 서버에 연결하지 않은 화면입니다.</span>
        </div>
      )}
      {notices.map((notice) => (
        <div key={notice} className="message notice">
          {notice}
        </div>
      ))}

      {/* 개인화 추천 안내 */}
      {!loading && personalized && (
        <div className="personal-banner">
          <b>내 취향 반영</b>
          <span>지금까지 준 별점을 학습해서, 예상 별점이 가장 높은 경로를 추천했어요.</span>
        </div>
      )}

      {/* 계산 중일 때 자리 표시 카드 */}
      {loading && (
        <div className="skeleton-list" aria-label="경로를 계산하는 중">
          <p className="skeleton-text">취향에 맞는 경로를 계산하고 있어요…</p>
          {[0, 1, 2].map((i) => (
            <div key={i} className="skeleton-card">
              <span className="skeleton-line wide" />
              <span className="skeleton-line" />
            </div>
          ))}
        </div>
      )}

      {/* 지도에서 선택된 경로 요약 */}
      {selected && (
        <div className="selected-summary" style={{ borderColor: getRouteColor(selectedIndex) }}>
          <div className="selected-scenery" style={selectedScenery ? { backgroundImage: sceneryBg(selectedScenery) } : undefined}>
          {fade.prev && <span key={fade.n} className="scenery-fade" style={{ backgroundImage: sceneryBg(fade.prev) }} onAnimationEnd={clearFade} aria-hidden="true" />}
          <div className="selected-summary-head">
            <span className="route-color" style={{ background: getRouteColor(selectedIndex) }} />
            <span className="selected-summary-label">지도에 표시 중</span>
            <span className="selected-summary-name">{selected.name}</span>
          </div>
          {selectedScenery && <span className="scenery-caption">대표 이미지</span>}</div>
          <div className="selected-summary-stats">
            <span>
              <small className="stat-label">예상 주행</small>
              <b>{selected.durationMin != null ? Math.round(selected.durationMin) : "미정"}</b>{selected.durationMin != null && <small className="stat-unit">분</small>}
            </span>
            <span>
              <small className="stat-label">주행 거리</small>
              <b>{selected.distanceKm}</b><small className="stat-unit">km</small>
            </span>
          </div>
          {selected.tags?.length > 0 && (
            <div className="route-tags">
              {selected.tags.map((tag) => (
                <span key={tag} className="route-tag">
                  #{tag}
                </span>
              ))}
            </div>
          )}
          <p className="selected-summary-compare">
            {isLoop ? compareWithWish(selected, durationMin) : compareWithBase(selected, base)}
            {fastestText && <span className="compare-sub"> {fastestText}</span>}
          </p>
          <p className="selected-route-description"><UiIcon name={preferenceIcon(selected.id)} size={21} />{routeDescription(selected, comparisonBase)}</p>
          <details className="selected-score-details" key={selected.id}>
            <summary>경로 상세 보기</summary>
            <RouteScoreDetails route={selected} base={comparisonBase} />
          </details>

          <div className="route-action-buttons">
            {preview && (
              <button
                type="button"
                className={`roadview-toggle ${preview.open ? "on" : ""}`}
                onClick={preview.onToggle}
                aria-expanded={preview.open}
              >
                <UiIcon name="camera" size={21} />{preview.open ? "풍경 닫기" : "풍경 미리보기"}
              </button>
            )}
            <button
              type="button"
              className={`traffic-toggle ${trafficOpen ? "on" : ""}`}
              onClick={() => setTrafficOpen((open) => !open)}
              aria-expanded={trafficOpen}
            >
              <UiIcon name="traffic" size={19} />{trafficOpen ? "교통 닫기" : "실시간 교통"}
            </button>
          </div>
          {preview?.open && <RoadviewPreview viewpoints={preview.viewpoints} active={preview.active} onActive={preview.onActive} />}
          {trafficOpen && <TrafficMap route={selected} />}

          {feedback && (
            <RouteFeedback
              stars={feedback.stars}
              saved={feedback.saved}
              busy={feedback.busy}
              onRate={feedback.onRate}
              onToggleSave={feedback.onToggleSave}
            />
          )}
          {feedback && selected.routeId != null && loggedIn && !personalized && (
            <p className="feedback-hint">별점이 20개 이상 쌓이면 내 취향에 맞춰 경로를 추천해 드려요.</p>
          )}

          {/* 이 경로를 밖으로 내보내기 */}
          <div className="export-actions">
            <button
              type="button"
              className="export-button primary"
              onClick={() => {
                downloadGpx(selected, {
                  startName: start?.name ?? "출발",
                  endName: mode === "loop" ? start?.name ?? "도착" : end?.name ?? "도착",
                });
                onToast?.("GPX 파일을 저장했어요.");
              }}
            >
              <UiIcon name="download" size={15} />GPX 다운로드
            </button>
            <a className="export-button" href="#" onClick={(e)=>{e.preventDefault();onToast?.("독립 시연에서는 외부 지도 연결을 사용하지 않아요.");}}>
              카카오맵
            </a>
            <a className="export-button" href="#" onClick={(e)=>{e.preventDefault();onToast?.("독립 시연에서는 외부 지도 연결을 사용하지 않아요.");}}>
              구글 지도
            </a>
          </div>
          <details className="export-note"><summary>GPX·외부 지도 이용 안내</summary><p>
            GPX는 경로를 그대로 담은 파일이에요(OsmAnd 등 GPX 지원 앱). 지도 앱 링크는 중간 지점 몇 곳을 경유지로 넣은
            비슷한 경로라 실제 안내는 조금 다를 수 있어요.</p></details>
        </div>
      )}

      {children}

      {routes.length > 0 && (
        <h3 className="results-title">
          {isLoop ? (
            <>
              <span className="wizard-num">04</span> 추천 코스
            </>
          ) : (
            "추천 경로"
          )}{" "}
          <span className="results-count">{routes.length}개</span>
        </h3>
      )}
      <RouteList
        key={routes.map((route) => route.id).join("|")}
        routes={routes}
        sceneryByRoute={sceneryByRoute}
        selectedId={selectedId}
        onSelect={onSelect}
        onHover={onHover}
        recommendedId={recommendedId}
        base={base}
      />
    </div>
  );
}
