from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import budget, config, db, jobs
from app.pipeline.produce import estimate_video_cost
from app.providers import registry
from app.providers.base import CallContext, NotConnected, ProviderError
from app.routers.common import decode, owned
from app.security import Ctx, CtxDep, limiter
from app.services.analysis import feedback_for_planning

router = APIRouter(prefix="/api/ideas", tags=["ideas"])

IDEA_JSON = ("structure", "script", "details", "inputs", "score_breakdown")


class GenerateIn(BaseModel):
    account_id: str | None = None
    genre: Literal["ai_tech", "money", "business", "ai_drama", "what_if", "trivia", "mystery"] = "ai_tech"
    target: str = Field(default="20〜40代の会社員", max_length=200)
    duration_sec: int = Field(default=30, ge=10, le=180)
    mood: str = Field(default="テンポよく、落ち着いた信頼感", max_length=100)
    purpose: str = Field(default="フォロワー獲得", max_length=100)
    monetization: str = Field(default="プロフィールリンクから自社サービスへ誘導", max_length=200)
    planned_post_date: date | None = None
    count: int = Field(default=3, ge=1, le=5)


class IdeaPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    concept: str | None = Field(default=None, max_length=2000)
    hook: str | None = Field(default=None, max_length=200)
    target_audience: str | None = Field(default=None, max_length=300)
    status: Literal["proposed", "adopted", "rejected"] | None = None
    planned_post_date: date | None = None


def fingerprint(account_id: str | None, title: str) -> str:
    norm = re.sub(r"\s|（別案\d+）", "", title).lower()
    return hashlib.sha256(f"{account_id or '-'}|{norm}".encode()).hexdigest()


def _ctx_llm(ctx: Ctx):  # noqa: ANN202
    try:
        return registry.get_llm()
    except NotConnected as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/generate")
def generate(body: GenerateIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    limiter.check(f"gen:{ctx.org_id}", 20, 3600)
    with db.tx() as conn:
        if body.account_id:
            acc = owned(conn, "social_accounts", body.account_id, ctx.org_id)
            if acc["status"] != "active":
                raise HTTPException(409, "停止中のアカウントでは企画を生成できません")
        feedback = feedback_for_planning(conn, ctx.org_id, body.genre)
    llm = _ctx_llm(ctx)
    inputs = body.model_dump(mode="json")
    try:
        out = llm.generate_ideas(CallContext(ctx.org_id), inputs, body.count, feedback)
    except budget.BudgetExceeded as exc:
        raise HTTPException(402, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    created, skipped = [], []
    with db.tx() as conn:
        for idea in out.ideas:
            fp = fingerprint(body.account_id, idea.title)
            if db.row(conn, "SELECT id FROM content_ideas WHERE organization_id=:o AND fingerprint=:f", o=ctx.org_id, f=fp):
                skipped.append(idea.title)
                continue
            gs = idea.genre_scores.model_dump()
            r = {
                "id": db.new_id(), "organization_id": ctx.org_id, "account_id": body.account_id,
                "title": idea.title, "concept": idea.concept, "target_audience": idea.target_audience,
                "hook": idea.hook, "genre": body.genre, "structure": idea.structure, "script": None,
                "details": {"monetization_path": idea.monetization_path, "cta": idea.cta, "caption": idea.caption,
                            "hashtags": idea.hashtags, "rationale": idea.rationale},
                "inputs": inputs, "estimated_score": max(0, min(100, idea.predicted_score)),
                "score_breakdown": gs, "fingerprint": fp, "is_mock": int(llm.is_mock), "provider": llm.name,
                "status": "proposed", "planned_post_date": inputs.get("planned_post_date"), "created_at": db.now(),
            }
            db.insert(conn, "content_ideas", r)
            db.audit(conn, ctx.org_id, ctx.user_id, "generate", "content_ideas", r["id"])
            created.append(r["id"])
        items = [decode(db.row(conn, "SELECT * FROM content_ideas WHERE id=:id", id=i), *IDEA_JSON) for i in created]
    return {"created": items, "skipped_duplicates": skipped, "provider": llm.name, "is_mock": llm.is_mock,
            "feedback_used": bool(feedback)}


@router.get("")
def list_ideas(status: str | None = None, ctx: Ctx = CtxDep) -> list[dict]:
    sql = "SELECT * FROM content_ideas WHERE organization_id=:o"
    if status:
        sql += " AND status=:s"
    sql += " ORDER BY created_at DESC LIMIT 200"
    with db.tx() as conn:
        out = [decode(r, *IDEA_JSON) for r in db.rows(conn, sql, o=ctx.org_id, s=status)]
        for r in out:
            r["video_count"] = db.scalar(conn, "SELECT COUNT(*) FROM videos WHERE idea_id=:i", i=r["id"])
    return out


@router.get("/{idea_id}")
def get_idea(idea_id: str, ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        r = decode(owned(conn, "content_ideas", idea_id, ctx.org_id), *IDEA_JSON)
        r["videos"] = db.rows(conn, "SELECT id, status, created_at, quality_score FROM videos WHERE idea_id=:i ORDER BY created_at DESC", i=idea_id)
    return r


@router.patch("/{idea_id}")
def patch_idea(idea_id: str, body: IdeaPatch, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    data = body.model_dump(exclude_unset=True, mode="json")
    with db.tx() as conn:
        idea = owned(conn, "content_ideas", idea_id, ctx.org_id)
        if "title" in data:
            data["fingerprint"] = fingerprint(idea["account_id"], data["title"])
        db.update(conn, "content_ideas", {"id": idea_id}, data)
        db.audit(conn, ctx.org_id, ctx.user_id, "update", "content_ideas", idea_id, data)
    return get_idea(idea_id, ctx)


@router.post("/{idea_id}/script")
def generate_script(idea_id: str, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    limiter.check(f"gen:{ctx.org_id}", 20, 3600)
    with db.tx() as conn:
        idea = decode(owned(conn, "content_ideas", idea_id, ctx.org_id), *IDEA_JSON)
    if idea["status"] == "rejected":
        raise HTTPException(409, "却下された企画です")
    llm = _ctx_llm(ctx)
    idea_view = {k: idea[k] for k in ("title", "concept", "hook", "structure", "target_audience", "details")}
    try:
        script = llm.generate_script(CallContext(ctx.org_id), idea_view, idea["inputs"] or {})
    except budget.BudgetExceeded as exc:
        raise HTTPException(402, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    s = script.model_dump()
    # シーン番号を振り直し、尺を合計
    for i, sc in enumerate(s["scenes"], 1):
        sc["scene_number"] = i
    s["total_duration_sec"] = round(sum(sc["duration_sec"] for sc in s["scenes"]), 1)
    s["generated_by"] = llm.name
    with db.tx() as conn:
        db.update(conn, "content_ideas", {"id": idea_id}, {"script": s, "is_mock": int(llm.is_mock or idea["is_mock"])})
        db.audit(conn, ctx.org_id, ctx.user_id, "generate_script", "content_ideas", idea_id)
    return get_idea(idea_id, ctx)


class ScriptPatch(BaseModel):
    scenes: list[dict[str, Any]]
    caption: str | None = None
    hashtags: list[str] | None = None


@router.put("/{idea_id}/script")
def edit_script(idea_id: str, body: ScriptPatch, ctx: Ctx = CtxDep) -> dict:
    """人による台本修正（ナレーション・見出し・プロンプト）。"""
    ctx.require("editor")
    with db.tx() as conn:
        idea = decode(owned(conn, "content_ideas", idea_id, ctx.org_id), *IDEA_JSON)
        script = idea["script"] or {}
        allowed = {"narration", "subtitle", "on_screen_text", "visual_direction", "image_prompt", "video_prompt", "duration_sec"}
        scenes = []
        for i, sc in enumerate(body.scenes, 1):
            clean = {k: v for k, v in sc.items() if k in allowed}
            clean["scene_number"] = i
            clean["narration"] = str(clean.get("narration", ""))[:300]
            clean["subtitle"] = clean.get("subtitle") or clean["narration"]
            clean.setdefault("on_screen_text", "")
            clean.setdefault("visual_direction", "")
            clean.setdefault("image_prompt", "")
            clean.setdefault("video_prompt", "")
            clean["duration_sec"] = float(clean.get("duration_sec") or 5)
            scenes.append(clean)
        if not scenes:
            raise HTTPException(422, "シーンが空です")
        script.update({"scenes": scenes, "full_script": "\n".join(s["narration"] for s in scenes),
                       "total_duration_sec": round(sum(s["duration_sec"] for s in scenes), 1), "edited_by_human": True})
        if body.caption is not None:
            script["caption"] = body.caption[:2200]
        if body.hashtags is not None:
            script["hashtags"] = body.hashtags[:20]
        db.update(conn, "content_ideas", {"id": idea_id}, {"script": script})
        db.audit(conn, ctx.org_id, ctx.user_id, "edit_script", "content_ideas", idea_id)
    return get_idea(idea_id, ctx)


@router.get("/{idea_id}/estimate")
def estimate(idea_id: str, ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        idea = decode(owned(conn, "content_ideas", idea_id, ctx.org_id), *IDEA_JSON)
        st = budget.budget_status(conn, ctx.org_id)
    if not idea["script"]:
        raise HTTPException(409, "台本がまだありません")
    est = estimate_video_cost(idea["script"], config.settings.ai_video_scenes_per_video)
    return {**est, "budget": st, "can_start": (st["remaining_jpy"] >= est["total_jpy"]
                                              and est["total_jpy"] <= st["per_video_budget_jpy"]
                                              and st["generations_today"] < st["daily_generation_limit"])}


class ProduceIn(BaseModel):
    regenerate: bool = False


@router.post("/{idea_id}/produce")
def produce(idea_id: str, body: ProduceIn | None = None, ctx: Ctx = CtxDep) -> dict:
    """採用済み企画から動画制作ジョブを登録する（重複生成・予算超過・日次上限をここで止める）。"""
    ctx.require("editor")
    body = body or ProduceIn()
    with db.tx() as conn:
        idea = decode(owned(conn, "content_ideas", idea_id, ctx.org_id), *IDEA_JSON)
        if idea["status"] != "adopted":
            raise HTTPException(409, "企画を「採用」してから動画を制作してください")
        if not idea["script"]:
            raise HTTPException(409, "台本がまだありません。先に台本を生成してください")
        existing = db.rows(conn, "SELECT id, status FROM videos WHERE idea_id=:i", i=idea_id)
        active = [v for v in existing if v["status"] in ("queued", "generating", "editing", "quality_check", "regen_pending")]
        if active:
            raise HTTPException(409, "この企画の動画は生成中です（重複生成を防止）")
        done = [v for v in existing if v["status"] not in ("error", "budget_stopped")]
        if done and not body.regenerate:
            raise HTTPException(409, "この企画の動画は作成済みです。作り直す場合は「再生成」を使ってください")
        if len(existing) >= config.settings.max_regenerations_per_idea + 1:
            raise HTTPException(409, f"この企画の生成回数が上限（{config.settings.max_regenerations_per_idea + 1}回）に達しました")
        st = budget.budget_status(conn, ctx.org_id)
        if st["generations_today"] >= st["daily_generation_limit"]:
            raise HTTPException(429, f"本日の生成上限（{st['daily_generation_limit']}本）に達しました")
    try:
        est = estimate_video_cost(idea["script"], config.settings.ai_video_scenes_per_video)
    except NotConnected as exc:
        raise HTTPException(503, str(exc)) from exc
    with db.tx() as conn:
        try:
            budget.ensure_can_spend(conn, ctx.org_id, est["total_jpy"])
        except budget.BudgetExceeded as exc:
            raise HTTPException(402, str(exc)) from exc
        if est["total_jpy"] > st["per_video_budget_jpy"]:
            raise HTTPException(402, f"見積額 {est['total_jpy']:.0f}円 が1動画あたりの予算 {st['per_video_budget_jpy']:.0f}円 を超えています")
        vid = db.new_id()
        db.insert(conn, "videos", {
            "id": vid, "organization_id": ctx.org_id, "idea_id": idea_id, "account_id": idea["account_id"],
            "title": idea["script"].get("title") or idea["title"], "status": "queued", "progress": 0,
            "current_step": "待機中", "estimated_cost": est["total_jpy"], "is_mock": int(config.settings.is_mock or idea["is_mock"]),
            "attempt_no": len(existing) + 1, "created_at": db.now(), "updated_at": db.now(),
        })
        job_id = jobs.enqueue(conn, ctx.org_id, "produce_video", vid, config.settings.video_provider)
        db.audit(conn, ctx.org_id, ctx.user_id, "produce", "videos", vid, {"estimate": est})
    return {"video_id": vid, "job_id": job_id, "estimate": est}
