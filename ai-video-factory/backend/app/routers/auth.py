from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

from app import budget, config, db
from app.security import Ctx, CtxDep, create_token, hash_password, limiter, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    organization_name: str = Field(min_length=1, max_length=100)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


@router.post("/signup")
def signup(body: SignupIn, request: Request) -> dict:
    if not config.settings.allow_signup:
        raise HTTPException(403, "新規登録は無効です（管理者に招待を依頼してください）")
    limiter.check(f"signup:{request.client.host if request.client else '?'}", 5, 3600)
    with db.tx() as conn:
        if db.row(conn, "SELECT id FROM users WHERE email = :e", e=body.email.lower()):
            raise HTTPException(409, "このメールアドレスは登録済みです")
        uid, oid = db.new_id(), db.new_id()
        db.insert(conn, "users", {"id": uid, "email": body.email.lower(), "password_hash": hash_password(body.password),
                                  "role": "member", "created_at": db.now()})
        db.insert(conn, "organizations", {"id": oid, "name": body.organization_name, "plan": "internal", "created_at": db.now()})
        db.insert(conn, "organization_members", {"organization_id": oid, "user_id": uid, "role": "owner"})
        budget.get_org_settings(conn, oid)
        db.audit(conn, oid, uid, "signup", "users", uid)
    return {"token": create_token(uid), "organization_id": oid}


@router.post("/login")
def login(body: LoginIn, request: Request) -> dict:
    limiter.check(f"login:{request.client.host if request.client else '?'}", 10, 60)
    with db.tx() as conn:
        u = db.row(conn, "SELECT * FROM users WHERE email = :e", e=body.email.lower())
        if not u or not verify_password(body.password, u["password_hash"]):
            db.audit(conn, None, None, "login_failed", "users", None, {"email": body.email.lower()})
            raise HTTPException(401, "メールアドレスまたはパスワードが違います")
        db.audit(conn, None, u["id"], "login", "users", u["id"])
    return {"token": create_token(u["id"])}


@router.get("/me")
def me(ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        orgs = db.rows(conn, "SELECT o.id, o.name, o.plan, m.role FROM organizations o JOIN organization_members m "
                             "ON m.organization_id = o.id WHERE m.user_id = :u ORDER BY o.name", u=ctx.user_id)
    return {"user_id": ctx.user_id, "email": ctx.email, "organization_id": ctx.org_id, "role": ctx.role,
            "organizations": orgs, "mode": config.settings.app_mode}
