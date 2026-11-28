from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app import config, db, jobs
from app.pipeline.produce import video_dir
from app.pipeline.quality import HUMAN_CHECKS
from app.routers.common import decode, owned
from app.security import Ctx, CtxDep, create_token, decode_token

router = APIRouter(tags=["videos"])

VIDEO_JSON = ("quality_report", "providers")
SERVABLE = {"final.mp4", "thumbnail.jpg", "subtitles.srt"}


def _video_out(conn, v: dict) -> dict:  # noqa: ANN001
    v = decode(v, *VIDEO_JSON)
    idea = decode(db.row(conn, "SELECT id, title, genre, hook, details, script, inputs FROM content_ideas WHERE id=:i",
                         i=v["idea_id"]), "details", "script", "inputs")
    v["idea"] = idea
    v["scenes"] = db.rows(conn, "SELECT * FROM video_scenes WHERE video_id=:v ORDER BY scene_number", v=v["id"])
    v["approvals"] = db.rows(conn, "SELECT a.*, u.email AS approver_email FROM approvals a LEFT JOIN users u ON u.id = a.approved_by "
                                   "WHERE a.video_id=:v ORDER BY a.approved_at DESC", v=v["id"])
    for a in v["approvals"]:
        a["checklist"] = db.loads(a["checklist"], {})
    v["posts"] = db.rows(conn, "SELECT * FROM posts WHERE video_id=:v ORDER BY created_at DESC", v=v["id"])
    v["usage"] = db.rows(conn, "SELECT provider, operation, cost, estimated_cost, status, cache_hit, created_at FROM api_usage "
                               "WHERE video_id=:v ORDER BY created_at", v=v["id"])
    v["assets"] = db.rows(conn, "SELECT * FROM assets WHERE video_id=:v", v=v["id"])
    v["job"] = db.row(conn, "SELECT id, status, attempts, max_attempts, error_message FROM ai_generation_jobs "
                            "WHERE target_id=:v ORDER BY created_at DESC LIMIT 1", v=v["id"])
    return v


@router.get("/api/videos")
def list_videos(status: str | None = None, ctx: Ctx = CtxDep) -> list[dict]:
    sql = ("SELECT id, idea_id, account_id, title, status, progress, current_step, duration, quality_score, "
           "production_cost, estimated_cost, is_mock, thumbnail_url, error_message, attempt_no, created_at, updated_at "
           "FROM videos WHERE organization_id=:o")
    if status:
        sql += " AND status=:s"
    with db.tx() as conn:
        out = db.rows(conn, sql + " ORDER BY created_at DESC LIMIT 200", o=ctx.org_id, s=status)
    for v in out:
        v["media_token"] = create_token(ctx.user_id, ttl_seconds=3600, purpose="media", org=ctx.org_id, vid=v["id"]) \
            if v["thumbnail_url"] else None
    return out


@router.get("/api/videos/{video_id}")
def get_video(video_id: str, ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        v = _video_out(conn, owned(conn, "videos", video_id, ctx.org_id))
    v["human_checks"] = HUMAN_CHECKS
    v["media_token"] = create_token(ctx.user_id, ttl_seconds=3600, purpose="media", org=ctx.org_id, vid=video_id) \
        if v.get("file_url") else None
    return v


@router.get("/api/files/{video_id}/{name}")
def serve_file(video_id: str, name: str, token: str) -> FileResponse:
    """<video> タグはヘッダーを付けられないため、1時間有効の署名付きトークンで配信する。"""
    if name not in SERVABLE:
        raise HTTPException(404, "見つかりません")
    p = decode_token(token, purpose="media")
    if p.get("vid") != video_id:
        raise HTTPException(403, "トークンが一致しません")
    with db.tx() as conn:
        v = owned(conn, "videos", video_id, p["org"])
    path = video_dir(v["organization_id"], video_id) / name
    if not path.exists():
        raise HTTPException(404, "ファイルがありません")
    media_type = {"mp4": "video/mp4", "jpg": "image/jpeg", "srt": "text/plain; charset=utf-8"}[name.rsplit(".", 1)[1]]
    return FileResponse(path, media_type=media_type)


class ApproveIn(BaseModel):
    checklist: dict[str, bool]
    comment: str | None = Field(default=None, max_length=2000)


class DecisionIn(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)


@router.post("/api/videos/{video_id}/approve")
def approve(video_id: str, body: ApproveIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("admin")
    with db.tx() as conn:
        v = decode(owned(conn, "videos", video_id, ctx.org_id), *VIDEO_JSON)
        if v["status"] != "review":
            raise HTTPException(409, "承認待ち（品質チェック合格済み）の動画だけ承認できます")
        report = v["quality_report"] or {}
        if not report.get("required_passed"):
            raise HTTPException(409, "必須の品質チェックに合格していません")
        missing = [c["label"] for c in HUMAN_CHECKS if not body.checklist.get(c["key"])]
        if missing:
            raise HTTPException(422, "人による確認が終わっていません：" + "／".join(missing))
        db.insert(conn, "approvals", {"id": db.new_id(), "organization_id": ctx.org_id, "video_id": video_id,
                                      "approved_by": ctx.user_id, "status": "approved", "comment": body.comment,
                                      "checklist": body.checklist, "approved_at": db.now()})
        db.update(conn, "videos", {"id": video_id}, {"status": "approved", "updated_at": db.now()})
        db.audit(conn, ctx.org_id, ctx.user_id, "approve", "videos", video_id, body.checklist)
        return _video_out(conn, owned(conn, "videos", video_id, ctx.org_id))


def _decide(video_id: str, status: str, body: DecisionIn, ctx: Ctx) -> dict:
    ctx.require("editor")
    with db.tx() as conn:
        v = owned(conn, "videos", video_id, ctx.org_id)
        if v["status"] in ("queued", "generating", "editing", "quality_check"):
            raise HTTPException(409, "生成中の動画には操作できません")
        if v["status"] == "published":
            raise HTTPException(409, "公開済みの動画です")
        db.insert(conn, "approvals", {"id": db.new_id(), "organization_id": ctx.org_id, "video_id": video_id,
                                      "approved_by": ctx.user_id, "status": status, "comment": body.comment,
                                      "checklist": None, "approved_at": db.now()})
        db.update(conn, "videos", {"id": video_id}, {"status": status, "updated_at": db.now()})
        # 承認を取り消した場合、未公開の投稿予定も止める
        db.execute(conn, "UPDATE posts SET status='canceled', error_message='動画の承認が取り消されました' "
                         "WHERE video_id=:v AND status IN ('draft','ready','scheduled')", v=video_id)
        db.audit(conn, ctx.org_id, ctx.user_id, status, "videos", video_id, {"comment": body.comment})
        return _video_out(conn, owned(conn, "videos", video_id, ctx.org_id))


@router.post("/api/videos/{video_id}/reject")
def reject(video_id: str, body: DecisionIn, ctx: Ctx = CtxDep) -> dict:
    return _decide(video_id, "rejected", body, ctx)


@router.post("/api/videos/{video_id}/request-revision")
def request_revision(video_id: str, body: DecisionIn, ctx: Ctx = CtxDep) -> dict:
    return _decide(video_id, "revision_requested", body, ctx)


@router.post("/api/videos/{video_id}/retry")
def retry(video_id: str, ctx: Ctx = CtxDep) -> dict:
    """エラーで止まった動画を、同じ動画として1回だけ手動で再実行する（上限あり）。"""
    ctx.require("editor")
    with db.tx() as conn:
        v = owned(conn, "videos", video_id, ctx.org_id)
        if v["status"] not in ("error", "budget_stopped", "quality_failed"):
            raise HTTPException(409, "エラー・予算停止・品質NGの動画だけ再実行できます")
        runs = db.scalar(conn, "SELECT COUNT(*) FROM ai_generation_jobs WHERE target_id=:v", v=video_id) or 0
        if runs >= config.settings.max_regenerations_per_idea:
            raise HTTPException(409, f"この動画の再実行は上限（{config.settings.max_regenerations_per_idea}回）に達しました。企画か台本を見直してください")
        db.update(conn, "videos", {"id": video_id}, {"status": "queued", "progress": 0, "current_step": "待機中（再実行）",
                                                     "error_message": None, "updated_at": db.now()})
        job_id = jobs.enqueue(conn, ctx.org_id, "produce_video", video_id, config.settings.video_provider)
        db.audit(conn, ctx.org_id, ctx.user_id, "retry", "videos", video_id)
    return {"video_id": video_id, "job_id": job_id}


def build_package(v: dict, idea: dict, post: dict | None) -> bytes:
    script = db.loads(idea.get("script"), {}) or {}
    caption = (post or {}).get("caption") or script.get("caption") or v["title"]
    hashtags = db.loads((post or {}).get("hashtags"), None) or script.get("hashtags") or []
    d = video_dir(v["organization_id"], v["id"])
    buf = io.BytesIO()
    info = {
        "title": v["title"], "duration_sec": v["duration"], "resolution": v["resolution"],
        "scheduled_at": (post or {}).get("scheduled_at"),
        "ai_generated_label": "投稿時に「AI生成コンテンツ」ラベルをオンにしてください" if v["ai_label_required"] else "不要",
        "is_mock": bool(v["is_mock"]), "approved": v["status"] in ("approved", "published"),
    }
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(d / "final.mp4", "video.mp4")
        if (d / "subtitles.srt").exists():
            z.write(d / "subtitles.srt", "subtitles.srt")
        if (d / "thumbnail.jpg").exists():
            z.write(d / "thumbnail.jpg", "thumbnail.jpg")
        z.writestr("caption.txt", caption + "\n\n" + " ".join(hashtags))
        z.writestr("hashtags.txt", " ".join(hashtags))
        z.writestr("post_info.json", json.dumps(info, ensure_ascii=False, indent=2))
        z.writestr("投稿手順.txt", "\n".join([
            "1. video.mp4 をスマホに保存する",
            "2. TikTokアプリで「+」→ アップロードから video.mp4 を選ぶ",
            "3. caption.txt の内容を説明文に貼り付ける",
            "4. 「詳細設定」→ AI生成コンテンツ のラベルをオン（post_info.json を参照）",
            "5. 投稿後、管理画面の投稿管理で「投稿完了を記録」に投稿URLを入力する",
        ]))
    return buf.getvalue()


@router.get("/api/videos/{video_id}/package")
def download_package(video_id: str, ctx: Ctx = CtxDep) -> StreamingResponse:
    with db.tx() as conn:
        v = owned(conn, "videos", video_id, ctx.org_id)
        if v["status"] not in ("approved", "published"):
            raise HTTPException(409, "承認されていない動画の投稿用ファイルは出力できません")
        idea = db.row(conn, "SELECT * FROM content_ideas WHERE id=:i", i=v["idea_id"])
        post = db.row(conn, "SELECT * FROM posts WHERE video_id=:v AND status != 'canceled' ORDER BY created_at DESC LIMIT 1", v=video_id)
    data = build_package(v, idea, post)
    return StreamingResponse(io.BytesIO(data), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="post_{video_id[:8]}.zip"'})


def file_path(v: dict, name: str) -> Path:
    return video_dir(v["organization_id"], v["id"]) / name
