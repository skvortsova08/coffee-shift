import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .db import database, rows, run

router = APIRouter()
attempts = defaultdict(deque)
attempts_lock = Lock()
SESSION_SECONDS = 8 * 60 * 60


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000)
    return salt + "$" + digest.hex()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)


@router.post("/login")
def login(data: Login, request: Request, response: Response, db=Depends(database, scope="function")):
    now = time.monotonic()
    with attempts_lock:
        for address in list(attempts):
            if now - attempts[address][-1] >= 60:
                del attempts[address]
        recent = attempts[request.client.host]
        while recent and now - recent[0] >= 60:
            recent.popleft()
        if len(recent) >= 10:
            raise HTTPException(429, "Слишком много попыток входа. Попробуйте через минуту")
        recent.append(now)

    users = rows(db, """
        SELECT u.id, u.full_name, r.code AS role, u.password_hash
        FROM users u JOIN roles r ON r.id = u.role_id
        WHERE u.login = :login AND u.is_active
    """, login=data.username.strip().lower())
    stored = users[0]["password_hash"] if users else ""
    salt = stored.split("$")[0] if stored else "00" * 16
    if not hmac.compare_digest(password_hash(data.password, salt), stored):
        raise HTTPException(401, "Неверный логин или пароль")

    token = secrets.token_urlsafe(32)
    run(db, "DELETE FROM sessions WHERE expires_at <= CURRENT_TIMESTAMP")
    run(db, """
        INSERT INTO sessions (token_hash, user_id, expires_at)
        VALUES (:token, :user, CURRENT_TIMESTAMP + INTERVAL '8 hours')
    """, token=token_hash(token), user=users[0]["id"])
    response.set_cookie("coffee_session", token, max_age=SESSION_SECONDS,
                        httponly=True, samesite="strict", secure=os.getenv("SECURE_COOKIE") == "1")
    return {"role": users[0]["role"], "full_name": users[0]["full_name"]}


def current_user(request: Request, db=Depends(database, scope="function")):
    token = request.cookies.get("coffee_session")
    if token:
        users = rows(db, """
            SELECT u.id, u.full_name, r.code AS role
            FROM sessions s JOIN users u ON u.id = s.user_id
            JOIN roles r ON r.id = u.role_id
            WHERE s.token_hash = :token AND s.expires_at > CURRENT_TIMESTAMP AND u.is_active
        """, token=token_hash(token))
        if users:
            return users[0]
    raise HTTPException(401, "Войдите в систему")


def allow(*roles):
    def check(user=Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, "У вашей роли нет доступа к этой операции")
        return user
    return check


@router.get("/me")
def me(user=Depends(current_user)):
    return user


@router.post("/logout")
def logout(request: Request, response: Response, db=Depends(database, scope="function")):
    token = request.cookies.get("coffee_session")
    if token:
        run(db, "DELETE FROM sessions WHERE token_hash = :token", token=token_hash(token))
    response.delete_cookie("coffee_session")
    return {"ok": True}

