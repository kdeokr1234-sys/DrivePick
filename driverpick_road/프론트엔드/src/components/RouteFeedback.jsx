// 선택한 경로에 별점 주기 + 내 경로에 저장 (서버에 저장된 경로만)
import UiIcon from "./UiIcon";
export default function RouteFeedback({ stars, saved, busy, onRate, onToggleSave }) {
  return (
    <div className="route-feedback">
      <div className="star-row" role="radiogroup" aria-label="이 경로 별점">
        <span className="feedback-label">이 경로 어땠어요?</span>
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            role="radio"
            aria-checked={stars === n}
            aria-label={`${n}점`}
            className={`star ${stars != null && n <= stars ? "on" : ""}`}
            disabled={busy}
            onClick={() => onRate(n)}
          >
            ★
          </button>
        ))}
      </div>
      <button type="button" className={`save-button ${saved ? "on" : ""}`} disabled={busy} onClick={onToggleSave}>
        <UiIcon name="bookmark" size={15} />
        {saved ? "저장됨" : "내 경로에 저장"}
      </button>
    </div>
  );
}
