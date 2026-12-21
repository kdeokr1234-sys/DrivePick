import { TRAFFIC_LEVELS, summarizeTraffic, trafficOf } from "../utils/traffic";

function timeText(iso) {
  const date = iso ? new Date(iso) : null;
  return date && !Number.isNaN(date.getTime())
    ? date.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" })
    : "";
}

// 막대 하나: 등급별 길이 비율대로 색을 이어 붙임
function TrafficBar({ summary }) {
  if (!summary.total) return <div className="tsum-bar empty" />;
  return (
    <div className="tsum-bar">
      {summary.parts.map((part, i) => (
        <span key={i} style={{ flex: part.km, background: TRAFFIC_LEVELS[part.level].color }} />
      ))}
    </div>
  );
}

// 지도 오른쪽 아래 작은 상자: 후보 경로마다 교통 막대 (선택한 경로는 진하게)
export default function TrafficSummary({ routes, selectedId, onSelect, onClose, loading = false, error = "", onRefresh }) {
  const rows = routes.map((route) => ({ route, traffic: trafficOf(route) }));
  const withData = rows.filter((row) => row.traffic);
  const first = withData[0]?.traffic;

  return (
    <div className="tsum" aria-label="실시간 교통 요약">
      <div className="tsum-head">
        <b>실시간 교통</b>
        {first && <span>{timeText(first.checkedAt)} 기준</span>}
        {first?.demo && <span className="tsum-demo">예시</span>}
        {onRefresh && (
          <button
            type="button"
            className="tsum-refresh"
            onClick={onRefresh}
            disabled={loading}
            aria-label="실시간 교통 새로 받기"
            title="새로 받기"
          >
            {loading ? "…" : "↻"}
          </button>
        )}
        <button type="button" className="tsum-close" onClick={onClose} aria-label="실시간 교통 끄기">
          ×
        </button>
      </div>
      {withData.length === 0 ? (
        <p className="tsum-empty">
          {loading ? "실시간 교통 정보를 받아 오는 중이에요." : error || "이 경로의 실시간 교통 정보가 없어요."}
        </p>
      ) : (
        rows.map(({ route, traffic }) => {
          const summary = summarizeTraffic(route, traffic);
          const on = route.id === selectedId;
          return (
            <button
              key={route.id}
              type="button"
              className={`tsum-row ${on ? "on" : ""}`}
              onClick={() => onSelect(route.id)}
            >
              <span className="tsum-name">{route.name}</span>
              <TrafficBar summary={summary} />
              <span className="tsum-text">
                {traffic
                  ? summary.km.jam >= 0.1
                    ? `정체 ${summary.km.jam.toFixed(1)}km`
                    : summary.km.slow >= 0.1
                      ? `서행 ${summary.km.slow.toFixed(1)}km`
                      : "원활"
                  : "정보 없음"}
              </span>
            </button>
          );
        })
      )}
      <div className="tsum-legend">
        {["smooth", "slow", "jam", "unknown"].map((level) => (
          <span key={level}>
            <i style={{ background: TRAFFIC_LEVELS[level].color }} />
            {TRAFFIC_LEVELS[level].label}
          </span>
        ))}
      </div>
      {first?.source && <p className="tsum-source">출처: {first.source}</p>}
    </div>
  );
}
