"""비밀번호 해시, 로그인 토큰(JWT), 로그인 사용자 확인."""
import hashlib
import hmac
import os
import secrets
import time

import jwt
from fastapi import Header, HTTPException

from database import connect

TOKEN_DAYS = 7
_SECRET = os.environ.get("DRIVEPICK_SECRET")
if not _SECRET:
    # 개발용: 서버를 껐다 켜면 기존 로그인이 풀립니다. 배포 서버에서는 DRIVEPICK_SECRET을 꼭 정하세요.
    _SECRET = secrets.token_hex(32)
    print("[DrivePick] DRIVEPICK_SECRET이 없어 임시 비밀키를 씁니다. 서버를 다시 켜면 다시 로그인해야 해요.")


# ---------- 비밀번호 ----------
# 비밀번호 원문은 저장하지 않고, scrypt로 해시한 값만 저장
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        method, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if method != "scrypt":
        return False
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
    return hmac.compare_digest(digest.hex(), digest_hex)


# ---------- 토큰 ----------
def make_token(user_id: int) -> str:
    now = int(time.time())
    payload = {"sub": str(user_id), "iat": now, "exp": now + TOKEN_DAYS * 24 * 3600}
    return jwt.encode(payload, _SECRET, algorithm="HS256")


def user_id_from_header(authorization):
    """'Bearer <토큰>'에서 user_id 꺼내기. 헤더가 없으면 None, 토큰이 잘못됐으면 401."""
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="로그인 정보가 올바르지 않아요. 다시 로그인해 주세요.")
    try:
        payload = jwt.decode(token, _SECRET, algorithms=["HS256"])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="로그인이 만료됐어요. 다시 로그인해 주세요.")
    db = connect()
    try:
        exists = db.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone()
    finally:
        db.close()
    if not exists:
        raise HTTPException(status_code=401, detail="계정을 찾을 수 없어요. 다시 로그인해 주세요.")
    return user_id


# ---------- FastAPI 의존성 ----------
def optional_user_id(authorization: str | None = Header(default=None)):
    """로그인했으면 user_id, 안 했으면 None (경로 검색처럼 로그인 없이도 되는 API용)"""
    return user_id_from_header(authorization)


def require_user_id(authorization: str | None = Header(default=None)):
    """로그인이 꼭 필요한 API용"""
    user_id = user_id_from_header(authorization)
    if user_id is None:
        raise HTTPException(status_code=401, detail="로그인이 필요해요.")
    return user_id
