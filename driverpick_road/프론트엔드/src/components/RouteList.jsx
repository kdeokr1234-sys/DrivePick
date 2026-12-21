import { useState } from "react";
import { getRouteColor } from "../constants";
import { routeDescription } from "../utils/routeDescription";
import RouteScoreDetails from "./RouteScoreDetails";

// 경로 카드 목록
// - 처음에는 이름, 소요시간, 거리만 보여주고
// - 추천 이유, 점수, 경유 도로는 [상세 보기]를 눌러야 펼쳐짐
// - Mock 여부는 결과 화면 위쪽 안내 상자에서 한 번만 표시
export default function RouteList({ routes, sceneryByRoute, selectedId, onSelect, onHover, recommendedId, base }) {
  const [openIds, setOpenIds] = useState([]); // 상세 보기를 펼친 카드들

  function toggleDetail(event, id) {
    event.stopPropagation(); // 상세 보기만 누를 때는 카드 선택이 바뀌지 않게
    setOpenIds((ids) => (ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id]));
  }

  return (
    <div className="route-list">
      {routes.map((route, index) => {
        const color = getRouteColor(index);
        const isSelected = route.id === selectedId;
        const isOpen = openIds.includes(route.id);
        const scenery = sceneryByRoute.get(route.id);
        const comparisonBase = route.compare ?? base;

        return (
          <div
            key={route.id}
            className={`route-card ${isSelected ? "selected" : ""}`}
            style={{
              borderColor: isSelected ? color : undefined,
              background: isSelected ? `${color}12` : undefined, // 경로 색을 아주 옅게 깐 배경
            }}
            onClick={() => onSelect(route.id)}
            role="button" tabIndex={0} aria-pressed={isSelected} onKeyDown={(e)=>{if(e.target===e.currentTarget && (e.key==="Enter"||e.key===" ")){e.preventDefault();onSelect(route.id);}}}
            onMouseEnter={() => onHover?.(route.id)}
            onMouseLeave={() => onHover?.(null)}
          >
            <div className="route-card-main">
              {scenery ? <img className="route-thumbnail" src={scenery} alt="" loading="lazy" /> : <span className="route-thumbnail route-thumbnail-empty" aria-label="대표 이미지 없음" />}
              <span className="route-color-bar" style={{ background: color }} />

              <div className="route-card-body">
                <div className="route-title">
                  <span className="route-name">{route.name}</span>
                  {route.id === recommendedId && (
                    <span className="route-recommended">{route.personalizationApplied ? route.personalizationLabel ?? "내 취향 반영" : "추천"}</span>
                  )}
                </div>
                <p className="route-description">{routeDescription(route, comparisonBase)}</p>

                <div className="route-meta">
                  <span className="route-time">
                    {route.durationMin != null ? `${Math.round(route.durationMin)}분` : "시간 미정"}
                  </span>
                  <span className="route-distance">{route.distanceKm}km</span>
                  {(route.durationNote || route.durationIsExample) && (
                    <span className="route-time-note">{route.durationIsExample ? "예시 시간" : route.durationNote}</span>
                  )}
                </div>

                {route.tags?.length > 0 && (
                  <div className="route-tags">
                    {route.tags.map((tag) => (
                      <span key={tag} className="route-tag">
                        #{tag}
                      </span>
                    ))}
                  </div>
                )}

                <button type="button" className="detail-toggle" aria-expanded={isOpen} onClick={(e) => toggleDetail(e, route.id)}>
                  {isOpen ? "상세 접기 ▴" : "상세 보기 ▾"}
                </button>

              </div>
            </div>
            {isOpen && (
              <div className="route-card-expanded" onClick={event => event.stopPropagation()}>
                <RouteScoreDetails route={route} base={comparisonBase} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
