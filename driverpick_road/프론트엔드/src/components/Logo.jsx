// DrivePick 로고: 출발점에서 굽은 길을 따라 도착 핀으로 가는 모양
export function LogoMark({ size = 41 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <path d="M3 24c8 0 9-15 19-15 3 0 6 1 7 3" fill="none" stroke="#00543c" strokeWidth="2.4" strokeLinecap="round" /><circle cx="3" cy="24" r="2.6" fill="#00543c"/><circle cx="29" cy="9" r="2.6" fill="#00543c"/></svg>
  );
}

export default function Logo({ onClick }) {
  return (
    <button type="button" className="logo" onClick={onClick} aria-label="DrivePick 처음 화면으로">
      <LogoMark />
      <span className="logo-text">DrivePick</span>
    </button>
  );
}
