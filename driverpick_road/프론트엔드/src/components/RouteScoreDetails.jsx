import { formatDelta, parseFeatureScore, routeScoreRows } from "../utils/prefScores";

export default function RouteScoreDetails({ route, base }) {
  const scores = routeScoreRows(route, base);
  const features = (route.features ?? []).filter(feature => !parseFeatureScore(feature));
  const roads = (route.roads ?? []).filter(name => name && name !== "(이름없음)");

  return (
    <div className="route-detail">
      {route.reason && <>
        <div className="route-detail-label">추천 이유</div>
        <p className="route-reason">{route.reason}</p>
      </>}
      <div className="route-detail-label">도로 특성 점수</div>
      {scores.length > 0 ? <>
        <p className="score-note">0~1 범위의 계산 지표{route.isMock ? " · 저장 경로 기준" : ""}</p>
        <table className="score-table">
          <thead><tr><th scope="col">특성</th><th scope="col">비교 기준</th><th scope="col">이 경로</th><th scope="col">변화</th></tr></thead>
          <tbody>{scores.map(score => {
            const delta = score.before == null ? null : score.current - score.before;
            return <tr key={score.id}>
              <th scope="row">{score.label}</th>
              <td>{score.before == null ? "—" : score.before.toFixed(2)}</td>
              <td>{score.current.toFixed(2)}</td>
              <td className={delta == null ? "" : delta >= 0.005 ? "score-up" : delta <= -0.005 ? "score-down" : ""}>{delta == null ? "—" : formatDelta(delta)}</td>
            </tr>;
          })}</tbody>
        </table>
        {scores.some(score => score.before == null) && <small className="score-note">— 비교할 기준 점수가 없는 항목</small>}
      </> : <p className="score-note">제공된 도로 특성 점수가 없어요.</p>}
      {route.estimatedStars != null && <p className="score-note">내 취향 예상 별점 {route.estimatedStars.toFixed(1)} / 5</p>}
      {features.length > 0 && <>
        <div className="route-detail-label">경로 특징</div>
        <ul className="route-features">{features.map(feature => <li key={feature}>{feature}</li>)}</ul>
      </>}
      {route.highlights?.length > 0 && <>
        <div className="route-detail-label">주요 특성</div>
        <ul className="route-features">{route.highlights.map(text => <li key={text}>{text}</li>)}</ul>
      </>}
      {roads.length > 0 && <>
        <div className="route-detail-label">주요 경유 도로</div>
        <p className="route-roads">{roads.slice(0, 8).join(" → ")}</p>
      </>}
    </div>
  );
}
