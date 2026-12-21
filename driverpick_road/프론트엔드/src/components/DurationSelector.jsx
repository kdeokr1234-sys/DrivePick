import { DURATION_CHOICES } from "../config/driveOptions";

// 한 바퀴 돌기 희망시간 선택 (같은 크기 버튼 4개)
export default function DurationSelector({ value, onChange }) {
  return (
    <div className="duration-grid">
      {DURATION_CHOICES.map((minutes) => (
        <button
          key={minutes}
          type="button"
          className={`chip duration-chip ${value === minutes ? "on" : ""}`}
          onClick={() => onChange(minutes)}
          aria-pressed={value === minutes}
        >
          {minutes}분
        </button>
      ))}
    </div>
  );
}
