import UiIcon from "./UiIcon";

export default function StopPopup({ place, icon, parking = false }) {
  const address = place.address;
  const forecast = parking && place.area === "서울" ? place.forecast : null;
  const distance = place.distance_from_route_m;
  const nearby = place.nearby_parking?.[0];
  return (
    <article className="stop-popup">
      <div className="stop-popup-heading">
        <span className={`stop-popup-icon ${parking ? "parking" : ""}`}><UiIcon name={icon} size={23} /></span>
        <div>
          <small className="stop-type">{parking ? "공영주차장" : place.kind || "주변 명소"}</small>
          <h3>{place.name}</h3>
        </div>
      </div>
      {address && <p className="stop-address">{address}</p>}
      {Number.isFinite(distance) && <div className="stop-distance"><UiIcon name="route" size={15} />경로에서 직선 {distance}m</div>}
      {parking && (
        <dl className="stop-facts">
          {place.capacity != null && <div><dt>주차 대수</dt><dd>{place.capacity}대</dd></div>}
          {(place.fee || place.base) && <div><dt>주차 요금</dt><dd>{[place.fee, place.base].filter(Boolean).join(" · ")}</dd></div>}
          {place.weekday && <div><dt>평일 운영</dt><dd>{place.weekday}</dd></div>}
        </dl>
      )}
      {forecast && (
        <div className="stop-forecast">
          <span className="forecast-kicker">{forecast.hour_kst}시대 · 예상 빈자리</span>
          <strong>{forecast.low}~{forecast.high}<small>면</small></strong>
          <span className="forecast-note">과거 통계 기준 · 현재 현황 미조회</span>
        </div>
      )}
      {parking && place.approx && <small className="stop-location-note">주소를 기반으로 추정한 위치예요.</small>}
      {!parking && nearby && (
        <div className="stop-nearby">
          <UiIcon name="parking" size={22} />
          <div><small>가까운 공영주차장</small><b>{nearby.name}</b><span>직선 {nearby.straight_m}m</span></div>
        </div>
      )}
    </article>
  );
}
