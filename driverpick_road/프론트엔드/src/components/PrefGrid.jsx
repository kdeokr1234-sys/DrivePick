import { MAX_PREFS, PREF_CONFLICTS, PREFERENCES, findPreference } from "../config/driveOptions";
import UiIcon, { preferenceIcon } from "./UiIcon";

// 이 취향과 같이 고르면 안 되는 취향 (예: 직선길 ↔ 와인딩)
function conflictOf(id, picked) {
  for (const [a, b] of PREF_CONFLICTS) {
    if (id === a && picked.includes(b)) return b;
    if (id === b && picked.includes(a)) return a;
  }
  return null;
}

// 드라이브 취향 7개 카드 (목적지 모드·한 바퀴 돌기 공통)
// - 최대 MAX_PREFS개, PREF_CONFLICTS에 있는 조합은 같이 못 고름
// - realPrefs: 서버가 실제로 계산하는 취향. 목록에 없는 취향에는 "예시" 표시 (null이면 표시 안 함)
export default function PrefGrid({ picked, onChange, realPrefs = null, requireReal = false }) {
  function toggle(id) {
    onChange(picked.includes(id) ? picked.filter((item) => item !== id) : [...picked, id]);
  }

  // 왜 못 고르는지 안내 (2개를 이미 골랐거나, 같이 고르면 효과가 상쇄되는 조합)
  function blockedReason(id) {
    if (picked.includes(id)) return null; // 저장된 선택을 언제든 해제할 수 있음
    if (requireReal && !realPrefs) return "서버 지원 목록 확인 후 고를 수 있어요.";
    if (requireReal && !realPrefs.includes(id)) return "현재 서버가 지원하지 않는 취향이에요.";
    const conflict = conflictOf(id, picked);
    if (conflict) return `${findPreference(conflict).label}과 같이 고르면 효과가 서로 상쇄돼요.`;
    if (picked.length >= MAX_PREFS) return `취향은 최대 ${MAX_PREFS}개까지 고를 수 있어요.`;
    return null;
  }

  return (
    <>
      <div className="pref-grid">
        {PREFERENCES.map((pref) => {
          const on = picked.includes(pref.id);
          const reason = blockedReason(pref.id);
          return (
            <button
              key={pref.id}
              type="button"
              className={`pref-card ${on ? "on" : ""}`}
              onClick={() => toggle(pref.id)}
              disabled={Boolean(reason)}
              aria-pressed={on}
              title={reason ?? pref.hint}
            >
              <span className="pref-name">
                <UiIcon name={preferenceIcon(pref.id)} size={19} className="pref-glyph" />
                {on && <span className="chip-check">✓</span>}
                {pref.label}
                {realPrefs && !realPrefs.includes(pref.id) && (
                  <span className="pref-mock" title={requireReal ? "아직 서버가 계산하지 않는 취향이에요." : "아직 서버가 계산하지 않아 예시 경로를 보여줘요"}>
                    {requireReal ? "미지원" : "예시"}
                  </span>
                )}
              </span>
              <span className="pref-hint">{pref.hint}</span>
            </button>
          );
        })}
      </div>
    </>
  );
}
