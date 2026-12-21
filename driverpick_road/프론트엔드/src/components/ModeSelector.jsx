import { DRIVE_MODES } from "../config/driveOptions";
import UiIcon from "./UiIcon";

// 모드별 아이콘 (라이브러리 없이 SVG로 직접 그림)
function ModeIcon({ id }) {
  if (id === "loop") {
    // 출발지로 돌아오는 순환 화살표
    return (
      <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M20 12a8 8 0 1 1-2.34-5.66" />
        <path d="M20 4v5h-5" />
        <circle cx="12" cy="12" r="2" fill="currentColor" stroke="none" />
      </svg>
    );
  }
  // 출발점에서 도착 깃발까지 이어지는 경로
  return (
    <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="5" cy="18" r="2" />
      <path d="M7 18h5a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h6" />
      <path d="M17 3v7" />
      <path d="M17 3h4l-1.2 1.8L21 6.6h-4" fill="currentColor" />
    </svg>
  );
}

// 처음 화면: 드라이브 방식 고르기
export function ModeChooser({ onChange }) {
  return (
    <div className="mode-chooser">
      <h2 className="mode-chooser-title">오늘은 어떤 길로 떠나볼까요?</h2>
      <p className="mode-chooser-sub">같은 목적지, 다른 풍경.</p>

      <div className="mode-card-list">
        {DRIVE_MODES.map((mode) => (
          <button key={mode.id} type="button" className={`mode-card mode-photo-${mode.id}`} onClick={() => onChange(mode.id)}>
            <span className="mode-card-icon">
              <ModeIcon id={mode.id} />
            </span>
            <span className="mode-card-text">
              <span className="mode-card-title">{mode.label}</span>
              <span className="mode-card-desc">{mode.id === "loop" ? "30분~2시간 · 순환 코스" : "서울·경기 동부 · 7가지 취향"}</span>
              {mode.highlights && (
                <span className="mode-card-tags">
                  {mode.highlights.map((item) => (
                    <span key={item} className="mode-card-tag">
                      {item}
                    </span>
                  ))}
                </span>
              )}
            </span>
            <span className="mode-card-arrow" aria-hidden="true">
              <UiIcon name="arrow" size={24} />
            </span>
          </button>
        ))}
      </div>

      <p className="mode-chooser-note"><UiIcon name="mouse" size={21} />지도는 드래그로 이동하고, 휠로 확대·축소해요.</p>
    </div>
  );
}

// 모드를 고른 뒤: 위쪽 탭으로 전환
export function ModeTabs({ mode, onChange }) {
  return (
    <div className="mode-tabs">
      {DRIVE_MODES.map((item) => (
        <button type="button"
          key={item.id}
          className={`mode-tab ${item.id === mode ? "active" : ""}`}
          onClick={() => onChange(item.id)}
          aria-pressed={item.id === mode}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
