from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import budget, db
from app.providers import registry
from app.providers.base import CallContext, NotConnected, ProviderError
from app.routers.common import owned
from app.security import Ctx, CtxDep, limiter
from app.services import analysis

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


class AnalyticsIn(BaseModel):
    post_id: str
    views: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    shares: int | None = Field(default=None, ge=0)
    saves: int | None = Field(default=None, ge=0)
    average_watch_time: float | None = Field(default=None, ge=0)
    completion_rate: float | None = Field(default=None, ge=0, le=1)
    followers_gained: int | None = Field(default=None, ge=0)
    profile_visits: int | None = Field(default=None, ge=0)
    link_clicks: int | None = Field(default=None, ge=0)
    source: Literal["manual_tiktok_studio", "manual_other", "tiktok_api"] = "manual_tiktok_studio"
    is_estimate: bool = False
    measured_at: datetime


@router.post("")
def add(body: AnalyticsIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    with db.tx() as conn:
        p = owned(conn, "posts", body.post_id, ctx.org_id)
        if p["status"] != "published":
            raise HTTPException(409, "公開を確認済みの投稿にだけ成績を登録できます")
        r = {"id": db.new_id(), "organization_id": ctx.org_id, **body.model_dump(mode="json"), "created_at": db.now()}
        db.insert(conn, "analytics", r)
        db.audit(conn, ctx.org_id, ctx.user_id, "create", "analytics", r["id"])
    return r


@router.get("")
def list_rows(post_id: str | None = None, ctx: Ctx = CtxDep) -> list[dict]:
    sql = ("SELECT a.*, v.title FROM analytics a JOIN posts p ON p.id = a.post_id JOIN videos v ON v.id = p.video_id "
           "WHERE a.organization_id=:o")
    if post_id:
        sql += " AND a.post_id=:p"
    with db.tx() as conn:
        return db.rows(conn, sql + " ORDER BY a.measured_at DESC LIMIT 500", o=ctx.org_id, p=post_id)


@router.get("/summary")
def get_summary(ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        return analysis.summary(conn, ctx.org_id)


@router.post("/ai-analysis")
def ai_analysis(ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    limiter.check(f"analysis:{ctx.org_id}", 10, 3600)
    with db.tx() as conn:
        s = analysis.summary(conn, ctx.org_id)
    payload = {k: s[k] for k in ("sample_size", "min_samples", "by", "top_performers", "top_by_save_rate", "note")}
    if s["sample_size"] < s["min_samples"]:
        return {"summary": "実測データが不足しているため、AI分析はまだ実行していません（費用を使わないため）。",
                "insights": [], "recommendations": [f"公開済み動画の実測データを{s['min_samples']}件以上登録してください。"],
                "next_ideas": [], "caveats": [f"現在の実測データ：{s['sample_size']}件"], "provider": None, "skipped": True}
    try:
        llm = registry.get_llm()
        out = llm.analyze(CallContext(ctx.org_id), payload)
    except NotConnected as exc:
        raise HTTPException(503, str(exc)) from exc
    except budget.BudgetExceeded as exc:
        raise HTTPException(402, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {**out.model_dump(), "provider": llm.name, "is_mock": llm.is_mock, "skipped": False}
