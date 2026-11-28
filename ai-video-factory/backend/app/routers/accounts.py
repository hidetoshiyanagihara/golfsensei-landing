from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, HttpUrl

from app import budget, db
from app.routers.common import owned
from app.security import Ctx, CtxDep

router = APIRouter(prefix="/api/accounts", tags=["accounts"])

Platform = Literal["tiktok", "youtube_shorts", "instagram_reels"]


class AccountIn(BaseModel):
    platform: Platform = "tiktok"
    account_name: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=1, max_length=100)
    niche: str | None = Field(default=None, max_length=100)
    target_audience: str | None = Field(default=None, max_length=300)
    posting_frequency: str | None = Field(default=None, max_length=100)
    account_url: HttpUrl | None = None
    monetization_status: Literal["not_monetized", "applying", "monetized"] = "not_monetized"
    followers: int | None = Field(default=None, ge=0)


class AccountPatch(BaseModel):
    account_name: str | None = Field(default=None, max_length=100)
    username: str | None = Field(default=None, max_length=100)
    niche: str | None = Field(default=None, max_length=100)
    target_audience: str | None = Field(default=None, max_length=300)
    posting_frequency: str | None = Field(default=None, max_length=100)
    account_url: HttpUrl | None = None
    monetization_status: Literal["not_monetized", "applying", "monetized"] | None = None
    followers: int | None = Field(default=None, ge=0)
    status: Literal["active", "paused", "stopped"] | None = None


def _with_stats(conn, acc: dict) -> dict:  # noqa: ANN001
    ms = budget.month_start()
    acc["post_count"] = db.scalar(conn, "SELECT COUNT(*) FROM posts WHERE account_id=:a AND status='published'", a=acc["id"]) or 0
    acc["monthly_views"] = db.scalar(conn, """
        SELECT SUM(views) FROM analytics an JOIN posts p ON p.id = an.post_id
        WHERE p.account_id = :a AND an.is_estimate = 0 AND an.measured_at >= :ms
          AND an.measured_at = (SELECT MAX(measured_at) FROM analytics x WHERE x.post_id = an.post_id AND x.is_estimate = 0)""",
        a=acc["id"], ms=ms)
    acc["monthly_revenue"] = db.scalar(conn, "SELECT SUM(amount) FROM revenues WHERE account_id=:a AND status='confirmed' AND recorded_at>=:ms",
                                       a=acc["id"], ms=ms)
    acc["has_tiktok_token"] = bool(db.scalar(conn, "SELECT COUNT(*) FROM oauth_tokens WHERE account_id=:a AND provider='tiktok'", a=acc["id"]))
    return acc


@router.get("")
def list_accounts(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        accs = db.rows(conn, "SELECT * FROM social_accounts WHERE organization_id=:o ORDER BY created_at", o=ctx.org_id)
        return [_with_stats(conn, a) for a in accs]


@router.post("")
def create_account(body: AccountIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    data = body.model_dump()
    data["account_url"] = str(data["account_url"]) if data["account_url"] else None
    acc = {"id": db.new_id(), "organization_id": ctx.org_id, **data, "status": "active", "created_at": db.now()}
    with db.tx() as conn:
        db.insert(conn, "social_accounts", acc)
        db.audit(conn, ctx.org_id, ctx.user_id, "create", "social_accounts", acc["id"], data)
    return acc


@router.patch("/{account_id}")
def update_account(account_id: str, body: AccountPatch, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items()}
    if "account_url" in data and data["account_url"] is not None:
        data["account_url"] = str(data["account_url"])
    with db.tx() as conn:
        owned(conn, "social_accounts", account_id, ctx.org_id)
        db.update(conn, "social_accounts", {"id": account_id}, data)
        db.audit(conn, ctx.org_id, ctx.user_id, "update", "social_accounts", account_id, data)
        return _with_stats(conn, owned(conn, "social_accounts", account_id, ctx.org_id))
