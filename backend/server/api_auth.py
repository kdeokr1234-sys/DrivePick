"""회원가입, 로그인, 내 정보."""
import re
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database import connect
from security import hash_password, make_token, require_user_id, verify_password

router = APIRouter()

LOGIN_ID_RULE = re.compile(r"^[A-Za-z0-9_]{4,20}$")


class SignupBody(BaseModel):
    loginId: str
    password: str
    nickname: str


class LoginBody(BaseModel):
    loginId: str
    password: str


def user_json(row):
    return {"id": row["user_id"], "loginId": row["login_id"], "nickname": row["nickname"]}


@router.post("/api/auth/signup")
def signup(body: SignupBody):
    login_id = body.loginId.strip()
    nickname = body.nickname.strip()
    if not LOGIN_ID_RULE.match(login_id):
        raise HTTPException(400, "아이디는 영문·숫자·_ 4~20자로 정해 주세요.")
    if not 6 <= len(body.password) <= 64:
        raise HTTPException(400, "비밀번호는 6~64자로 정해 주세요.")
    if not 1 <= len(nickname) <= 20:
        raise HTTPException(400, "닉네임은 1~20자로 정해 주세요.")

    db = connect()
    try:
        with db:
            cur = db.execute(
                "INSERT INTO users (login_id, password_hash, nickname) VALUES (?, ?, ?)",
                (login_id, hash_password(body.password), nickname),
            )
        row = db.execute("SELECT * FROM users WHERE user_id = ?", (cur.lastrowid,)).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "이미 사용 중인 아이디예요.")
    finally:
        db.close()
    return {"token": make_token(row["user_id"]), "user": user_json(row)}


@router.post("/api/auth/login")
def login(body: LoginBody):
    db = connect()
    try:
        row = db.execute("SELECT * FROM users WHERE login_id = ?", (body.loginId.strip(),)).fetchone()
    finally:
        db.close()
    # 아이디가 없을 때와 비밀번호가 틀릴 때 같은 문구 (어느 쪽이 틀렸는지 알려주지 않음)
    if row is None or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않아요.")
    return {"token": make_token(row["user_id"]), "user": user_json(row)}


@router.get("/api/me")
def me(user_id: int = Depends(require_user_id)):
    db = connect()
    try:
        row = db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    finally:
        db.close()
    return {"user": user_json(row)}
