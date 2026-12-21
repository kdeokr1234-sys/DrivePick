import { useEffect, useState } from "react";
import { LogoMark } from "./Logo";
import { login, signup } from "../api/userApi";

// 로그인 / 회원가입 창
export default function LoginModal({ reason, onClose, onLoggedIn }) {
  const [tab, setTab] = useState("login"); // "login" | "signup"
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [nickname, setNickname] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result =
        tab === "login" ? await login({ loginId, password }) : await signup({ loginId, password, nickname });
      onLoggedIn(result);
    } catch (err) {
      // 로그인 API가 없는 서버(경로 기능만 있는 서버)에 연결된 경우
      setError(err.message.includes("(404)") ? "로그인 서버가 아직 연결되지 않았어요." : err.message);
    } finally {
      setBusy(false);
    }
  }

  function switchTab(next) {
    setTab(next);
    setError("");
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal login-modal" role="dialog" aria-modal="true" aria-label="로그인" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="modal-close" onClick={onClose} aria-label="닫기">
          ×
        </button>
        <div className="modal-head">
          <LogoMark size={36} />
          <div>
            <h2>{tab === "login" ? "로그인" : "회원가입"}</h2>
            <p>{reason ?? "로그인하면 별점과 경로 저장으로 나에게 맞는 추천을 받아요."}</p>
          </div>
        </div>

        <div className="login-tabs">
          <button type="button" className={tab === "login" ? "on" : ""} onClick={() => switchTab("login")}>
            로그인
          </button>
          <button type="button" className={tab === "signup" ? "on" : ""} onClick={() => switchTab("signup")}>
            회원가입
          </button>
        </div>

        <form className="login-form" onSubmit={submit}>
          <label>
            아이디
            <input
              value={loginId}
              onChange={(e) => setLoginId(e.target.value)}
              autoComplete="username"
              placeholder="영문·숫자·_ 4~20자"
              required
              autoFocus
            />
          </label>
          <label>
            비밀번호
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={tab === "login" ? "current-password" : "new-password"}
              placeholder="6자 이상"
              required
            />
          </label>
          {tab === "signup" && (
            <label>
              닉네임
              <input value={nickname} onChange={(e) => setNickname(e.target.value)} placeholder="화면에 보일 이름" required />
            </label>
          )}
          {error && <div className="message error">{error}</div>}
          <button type="submit" className="search-button" disabled={busy}>
            {busy ? "잠시만요…" : tab === "login" ? "로그인" : "가입하고 시작하기"}
          </button>
        </form>
      </div>
    </div>
  );
}
