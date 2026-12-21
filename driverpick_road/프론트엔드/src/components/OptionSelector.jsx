import { MAX_PREFS, prefsToLegacy } from "../config/driveOptions";
import PrefGrid from "./PrefGrid";

// 선택 버튼 하나 (선택되면 파란 바탕 + 체크 표시)
function Chip({ on, onClick, disabled = false, fixed = false, title, children }) {
  return (
    <button
      type="button"
      className={`chip ${on ? "on" : ""} ${fixed ? "fixed" : ""}`}
      onClick={onClick}
      disabled={disabled || fixed}
      aria-pressed={on}
      title={title}
    >
      {on && <span className="chip-check">✓</span>}
      {children}
    </button>
  );
}

// 옵션 묶음: 제목 · 설명 · 버튼들
function OptionGroup({ title, desc, children }) {
  return (
    <div className="option-group">
      <div className="option-group-head">
        <span className="option-group-title">{title}</span>
        {desc && <span className="option-group-desc">{desc}</span>}
      </div>
      <div className="chips">{children}</div>
    </div>
  );
}

// 목적지 드라이브 옵션 선택
// value 형식: { prefs: [id...] 최대 3개 } (+ prefs에서 만든 shape·scenery)
export default function OptionSelector({ value, onChange, realPrefs = null, requireReal = false, supportStatus, supportError, onRetrySupport }) {
  const picked = value.prefs ?? [];

  return (
    <div className="option-selector">
      <OptionGroup title="비교 기준" desc="항상 함께 표시">
        <Chip on fixed>
          기본 경로
        </Chip>
      </OptionGroup>


      <div className="option-group">
        <div className="option-group-head">
          <span className="option-group-title">드라이브 취향</span>
          <span className="option-group-desc">최대 {MAX_PREFS}개 · 고른 취향마다 경로가 하나씩 나와요</span>
        </div>
        {requireReal && supportStatus !== "ready" && (
          supportStatus === "error" ? (
            <div className="message error error-retry" role="alert">
              <span>{supportError}</span>
              <button type="button" onClick={onRetrySupport}>다시 시도</button>
            </div>
          ) : (
            <p className="settings-desc" role="status">서버가 지원하는 취향을 확인하고 있어요…</p>
          )
        )}
        <PrefGrid
          requireReal={requireReal}
          picked={picked}
          realPrefs={realPrefs}
          onChange={(next) => onChange({ ...value, prefs: next, ...prefsToLegacy(next) })}
        />
      </div>
    </div>
  );
}
