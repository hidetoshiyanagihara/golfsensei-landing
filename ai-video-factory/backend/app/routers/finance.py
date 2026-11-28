from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import budget, db
from app.routers.common import owned
from app.security import Ctx, CtxDep

router = APIRouter(prefix="/api/finance", tags=["finance"])

RevenueType = Literal["creator_rewards", "affiliate", "sponsorship", "own_product", "own_service", "other"]
REVENUE_LABELS = {"creator_rewards": "Creator Rewards", "affiliate": "アフィリエイト", "sponsorship": "企業案件",
                  "own_product": "自社商品", "own_service": "自社サービス", "other": "その他"}


class RevenueIn(BaseModel):
    revenue_type: RevenueType
    amount: float = Field(ge=0, le=100_000_000)
    status: Literal["estimated", "confirmed"] = "estimated"
    business_unit: Literal["media", "agency", "saas"] = "media"
    account_id: str | None = None
    video_id: str | None = None
    source: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)
    recorded_at: datetime | None = None


class RevenuePatch(BaseModel):
    status: Literal["estimated", "confirmed"] | None = None
    amount: float | None = Field(default=None, ge=0, le=100_000_000)
    note: str | None = Field(default=None, max_length=1000)


class ExpenseIn(BaseModel):
    expense_type: Literal["server", "database", "subscription", "ai_api", "outsourcing", "ads", "other"]
    amount: float = Field(ge=0, le=100_000_000)
    related_video_id: str | None = None
    note: str | None = Field(default=None, max_length=1000)
    recorded_at: datetime | None = None


@router.get("/revenues")
def list_revenues(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        return db.rows(conn, "SELECT r.*, v.title AS video_title, a.account_name FROM revenues r "
                             "LEFT JOIN videos v ON v.id = r.video_id LEFT JOIN social_accounts a ON a.id = r.account_id "
                             "WHERE r.organization_id=:o ORDER BY r.recorded_at DESC LIMIT 500", o=ctx.org_id)


@router.post("/revenues")
def add_revenue(body: RevenueIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    with db.tx() as conn:
        if body.account_id:
            owned(conn, "social_accounts", body.account_id, ctx.org_id)
        if body.video_id:
            owned(conn, "videos", body.video_id, ctx.org_id)
        r = {"id": db.new_id(), "organization_id": ctx.org_id, **body.model_dump(mode="json")}
        r["recorded_at"] = r["recorded_at"] or db.now()
        db.insert(conn, "revenues", r)
        db.audit(conn, ctx.org_id, ctx.user_id, "create", "revenues", r["id"], {"amount": r["amount"], "status": r["status"]})
    return r


@router.patch("/revenues/{rev_id}")
def patch_revenue(rev_id: str, body: RevenuePatch, ctx: Ctx = CtxDep) -> dict:
    ctx.require("admin")
    data = body.model_dump(exclude_unset=True)
    with db.tx() as conn:
        owned(conn, "revenues", rev_id, ctx.org_id)
        db.update(conn, "revenues", {"id": rev_id}, data)
        db.audit(conn, ctx.org_id, ctx.user_id, "update", "revenues", rev_id, data)
        return owned(conn, "revenues", rev_id, ctx.org_id)


@router.get("/expenses")
def list_expenses(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        return db.rows(conn, "SELECT * FROM expenses WHERE organization_id=:o ORDER BY recorded_at DESC LIMIT 500", o=ctx.org_id)


@router.post("/expenses")
def add_expense(body: ExpenseIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    with db.tx() as conn:
        if body.related_video_id:
            owned(conn, "videos", body.related_video_id, ctx.org_id)
        r = {"id": db.new_id(), "organization_id": ctx.org_id, **body.model_dump(mode="json")}
        r["recorded_at"] = r["recorded_at"] or db.now()
        db.insert(conn, "expenses", r)
        db.audit(conn, ctx.org_id, ctx.user_id, "create", "expenses", r["id"], {"amount": r["amount"]})
    return r


@router.get("/usage")
def usage(ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        by_provider = db.rows(conn, "SELECT provider, COUNT(*) AS calls, SUM(cost) AS cost, SUM(cache_hit) AS cache_hits, "
                                    "SUM(CASE WHEN status LIKE 'failed%' THEN 1 ELSE 0 END) AS failures, AVG(duration_ms) AS avg_ms "
                                    "FROM api_usage WHERE organization_id=:o AND created_at>=:ms GROUP BY provider",
                              o=ctx.org_id, ms=budget.month_start())
        recent = db.rows(conn, "SELECT * FROM api_usage WHERE organization_id=:o ORDER BY created_at DESC LIMIT 100", o=ctx.org_id)
        st = budget.budget_status(conn, ctx.org_id)
    return {"by_provider": by_provider, "recent": recent, "budget": st}


@router.get("/summary")
def summary(ctx: Ctx = CtxDep) -> dict:
    """動画・アカウント・事業単位の損益。売上は「確定」と「見込み」を分けて扱う。"""
    with db.tx() as conn:
        ms = budget.month_start()
        rev_by_type = db.rows(conn, "SELECT revenue_type, status, SUM(amount) AS amount FROM revenues WHERE organization_id=:o "
                                    "AND recorded_at>=:ms GROUP BY revenue_type, status", o=ctx.org_id, ms=ms)
        by_video = db.rows(conn, """
            SELECT v.id, v.title, v.production_cost,
                   COALESCE((SELECT SUM(amount) FROM revenues r WHERE r.video_id=v.id AND r.status='confirmed'),0) AS confirmed_revenue,
                   COALESCE((SELECT SUM(amount) FROM revenues r WHERE r.video_id=v.id AND r.status='estimated'),0) AS estimated_revenue,
                   COALESCE((SELECT SUM(amount) FROM expenses e WHERE e.related_video_id=v.id),0) AS other_cost
            FROM videos v WHERE v.organization_id=:o ORDER BY v.created_at DESC LIMIT 200""", o=ctx.org_id)
        for r in by_video:
            r["profit"] = round(r["confirmed_revenue"] - r["production_cost"] - r["other_cost"], 1)
        by_account = db.rows(conn, """
            SELECT a.id, a.account_name,
                   COALESCE((SELECT SUM(amount) FROM revenues r WHERE r.account_id=a.id AND r.status='confirmed'),0) AS confirmed_revenue,
                   COALESCE((SELECT SUM(amount) FROM revenues r WHERE r.account_id=a.id AND r.status='estimated'),0) AS estimated_revenue,
                   COALESCE((SELECT SUM(production_cost) FROM videos v WHERE v.account_id=a.id),0) AS production_cost
            FROM social_accounts a WHERE a.organization_id=:o""", o=ctx.org_id)
        for r in by_account:
            r["profit"] = round(r["confirmed_revenue"] - r["production_cost"], 1)
        by_unit = db.rows(conn, "SELECT business_unit, status, SUM(amount) AS amount FROM revenues WHERE organization_id=:o "
                                "GROUP BY business_unit, status", o=ctx.org_id)
        st = budget.budget_status(conn, ctx.org_id)
    confirmed = sum(r["amount"] for r in rev_by_type if r["status"] == "confirmed")
    estimated = sum(r["amount"] for r in rev_by_type if r["status"] == "estimated")
    return {"month": {"confirmed_revenue": confirmed, "estimated_revenue": estimated,
                      "api_cost": st["api_jpy"], "other_expenses": st["expenses_jpy"],
                      "operating_profit": round(confirmed - st["api_jpy"] - st["expenses_jpy"], 1)},
            "revenue_by_type": rev_by_type, "by_video": by_video, "by_account": by_account, "by_business_unit": by_unit,
            "labels": REVENUE_LABELS,
            "note": "営業利益は確定売上のみで計算（見込み売上は含めない）。Creator Rewards は TikTok の報酬画面で確定額を確認してから「確定」にしてください。"}
