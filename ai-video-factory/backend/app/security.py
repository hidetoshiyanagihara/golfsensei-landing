"""認証・暗号化・レート制限。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Header, HTTPException, Request

from app import config, db

ROLE_LEVEL = {"viewer": 0, "editor": 1, "admin": 2, "owner": 3}

# ---------- パスワード ----------

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return "pbkdf2_sha256$310000$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


# ---------- JWT ----------

def create_token(user_id: str, ttl_seconds: int = 60 * 60 * 12, purpose: str = "access", **extra: Any) -> str:
    payload = {"sub": user_id, "purpose": purpose, "exp": int(time.time()) + ttl_seconds, **extra}
    return jwt.encode(payload, config.settings.jwt_secret, algorithm="HS256")


def decode_token(token: str, purpose: str = "access") -> dict[str, Any]:
    try:
        payload = jwt.decode(token, config.settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "認証の有効期限が切れたか、トークンが不正です") from exc
    if payload.get("purpose") != purpose:
        raise HTTPException(401, "トークンの用途が違います")
    return payload


# ---------- 暗号化（外部APIトークンをDBに平文で保存しない） ----------

def _fernet() -> Fernet:
    key = config.settings.encryption_key
    if not key:
        if not config.settings.is_mock:
            raise HTTPException(500, "APP_ENCRYPTION_KEY が未設定です（本番では必須）")
        # 開発用：JWT_SECRET から派生（本番では APP_ENCRYPTION_KEY を必ず設定）
        key = base64.urlsafe_b64encode(hashlib.sha256(config.settings.jwt_secret.encode()).digest()).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(500, "保存済みトークンを復号できません（暗号鍵が変わった可能性）") from exc


# ---------- レート制限（プロセス内・簡易） ----------

class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_seconds:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(429, "リクエストが多すぎます。しばらく待ってから再実行してください")
            q.append(now)


limiter = RateLimiter()


# ---------- リクエストの利用者・組織 ----------

@dataclass
class Ctx:
    user_id: str
    email: str
    org_id: str
    role: str

    def require(self, role: str) -> None:
        if ROLE_LEVEL.get(self.role, -1) < ROLE_LEVEL[role]:
            raise HTTPException(403, f"この操作には {role} 以上の権限が必要です")


def get_ctx(
    request: Request,
    authorization: str = Header(default=""),
    x_org_id: str = Header(default=""),
) -> Ctx:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "ログインが必要です")
    payload = decode_token(authorization[7:].strip())
    user_id = payload["sub"]
    with db.tx() as conn:
        user = db.row(conn, "SELECT id, email FROM users WHERE id = :id", id=user_id)
        if not user:
            raise HTTPException(401, "ユーザーが存在しません")
        if x_org_id:
            m = db.row(conn, "SELECT organization_id, role FROM organization_members WHERE user_id = :u AND organization_id = :o",
                       u=user_id, o=x_org_id)
        else:
            m = db.row(conn, "SELECT organization_id, role FROM organization_members WHERE user_id = :u ORDER BY organization_id LIMIT 1",
                       u=user_id)
        if not m:
            raise HTTPException(403, "この組織へのアクセス権がありません")
    # 一般APIの簡易レート制限：1ユーザー 300リクエスト/分
    limiter.check(f"api:{user_id}", 300, 60)
    return Ctx(user_id=user_id, email=user["email"], org_id=m["organization_id"], role=m["role"])


CtxDep = Depends(get_ctx)
