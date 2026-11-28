"""設定・ダッシュボード・通知・ジョブ・素材アップロード。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field

from app import budget, config, db
from app.providers import registry
from app.security import Ctx, CtxDep

router = APIRouter(tags=["system"])


class SettingsPatch(BaseModel):
    monthly_budget_jpy: float | None = Field(default=None, ge=0, le=10_000_000)
    per_video_budget_jpy: float | None = Field(default=None, ge=0, le=1_000_000)
    daily_generation_limit: int | None = Field(default=None, ge=0, le=200)
    notify_email: EmailStr | None = None
    notify_on_budget: bool | None = None
    notify_on_error: bool | None = None


@router.get("/api/settings")
def get_settings(ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        s = budget.get_org_settings(conn, ctx.org_id)
        st = budget.budget_status(conn, ctx.org_id)
    cfg = config.settings
    return {
        "organization_settings": s, "budget": st, **registry.provider_status(),
        "runtime": {"claude_model": cfg.claude_model, "claude_effort": cfg.claude_effort, "video_provider": cfg.video_provider,
                    "tts_provider": cfg.tts_provider, "ai_video_scenes_per_video": cfg.ai_video_scenes_per_video,
                    "job_max_attempts": cfg.job_max_attempts, "max_regenerations_per_idea": cfg.max_regenerations_per_idea,
                    "usd_jpy": cfg.usd_jpy, "require_approval": True,
                    "secrets_note": "APIキーはサーバーの環境変数（backend/.env）でのみ設定します。画面やブラウザには送信・表示しません。"},
    }


@router.patch("/api/settings")
def patch_settings(body: SettingsPatch, ctx: Ctx = CtxDep) -> dict:
    ctx.require("admin")
    data = body.model_dump(exclude_unset=True)
    with db.tx() as conn:
        budget.get_org_settings(conn, ctx.org_id)
        db.update(conn, "org_settings", {"organization_id": ctx.org_id}, {**data, "updated_at": db.now()})
        db.audit(conn, ctx.org_id, ctx.user_id, "update", "org_settings", ctx.org_id, data)
    return get_settings(ctx)


@router.get("/api/notifications")
def notifications(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        return db.rows(conn, "SELECT * FROM notifications WHERE organization_id=:o ORDER BY created_at DESC LIMIT 50", o=ctx.org_id)


@router.post("/api/notifications/read-all")
def read_all(ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        n = db.execute(conn, "UPDATE notifications SET read=1 WHERE organization_id=:o AND read=0", o=ctx.org_id)
    return {"updated": n}


@router.get("/api/jobs")
def list_jobs(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        return db.rows(conn, "SELECT * FROM ai_generation_jobs WHERE organization_id=:o ORDER BY created_at DESC LIMIT 100", o=ctx.org_id)


@router.get("/api/audit-logs")
def audit_logs(ctx: Ctx = CtxDep) -> list[dict]:
    ctx.require("admin")
    with db.tx() as conn:
        return db.rows(conn, "SELECT * FROM audit_logs WHERE organization_id=:o ORDER BY created_at DESC LIMIT 200", o=ctx.org_id)


# ---------------- 素材アップロード（権利情報つき） ----------------

MAGIC = {
    b"\x89PNG\r\n\x1a\n": ("image", "png"),
    b"\xff\xd8\xff": ("image", "jpg"),
}
MAX_UPLOAD = 200 * 1024 * 1024


def _sniff(head: bytes) -> tuple[str, str] | None:
    for sig, kind in MAGIC.items():
        if head.startswith(sig):
            return kind
    if head[4:8] == b"ftyp":
        return ("video", "mp4")
    return None


@router.post("/api/assets")
async def upload_asset(file: UploadFile = File(...), license_info: str = Form(..., min_length=2, max_length=500),
                       commercial_use: bool = Form(...), source: str = Form(..., min_length=1, max_length=200),
                       ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    head = await file.read(16)
    kind = _sniff(head)
    if not kind:
        raise HTTPException(415, "PNG / JPEG / MP4 のみアップロードできます")
    asset_id = db.new_id()
    d = config.settings.storage_dir / ctx.org_id / "assets"
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{asset_id}.{kind[1]}"
    size = len(head)
    with dest.open("wb") as f:
        f.write(head)
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD:
                f.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, "ファイルが大きすぎます（200MBまで）")
            f.write(chunk)
    r = {"id": asset_id, "organization_id": ctx.org_id, "video_id": None, "asset_type": kind[0],
         "file_url": dest.name, "source": source, "license_info": license_info, "commercial_use": int(commercial_use),
         "created_at": db.now()}
    with db.tx() as conn:
        db.insert(conn, "assets", r)
        db.audit(conn, ctx.org_id, ctx.user_id, "upload", "assets", asset_id, {"size": size})
    return r


@router.get("/api/assets")
def list_assets(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        return db.rows(conn, "SELECT a.*, v.title AS video_title FROM assets a LEFT JOIN videos v ON v.id=a.video_id "
                             "WHERE a.organization_id=:o ORDER BY a.created_at DESC LIMIT 200", o=ctx.org_id)


# ---------------- ダッシュボード ----------------

def _latest_views_sql() -> str:
    return """SELECT an.post_id, an.views, an.followers_gained, an.measured_at, p.account_id, i.genre
              FROM analytics an JOIN posts p ON p.id = an.post_id JOIN videos v ON v.id = p.video_id
              JOIN content_ideas i ON i.id = v.idea_id
              WHERE an.organization_id = :o AND an.is_estimate = 0"""


@router.get("/api/dashboard")
def dashboard(ctx: Ctx = CtxDep) -> dict:
    now = datetime.now(timezone.utc)
    ms = budget.month_start(now)
    ds = budget.day_start(now)
    with db.tx() as conn:
        o = ctx.org_id
        accounts = db.scalar(conn, "SELECT COUNT(*) FROM social_accounts WHERE organization_id=:o AND status='active'", o=o)
        posts_total = db.scalar(conn, "SELECT COUNT(*) FROM posts WHERE organization_id=:o AND status='published'", o=o)
        posts_today = db.scalar(conn, "SELECT COUNT(*) FROM posts WHERE organization_id=:o AND status='published' AND published_at>=:d", o=o, d=ds)
        meas = db.rows(conn, _latest_views_sql(), o=o)
        # 投稿ごとに「最新の実測値」と「月初時点の値」の差分で今月の再生数を出す
        by_post: dict[str, list[dict]] = {}
        for m in meas:
            by_post.setdefault(m["post_id"], []).append(m)
        month_views = month_followers = None
        daily: dict[str, int] = {}
        acc_views: dict[str, int] = {}
        genre_views: dict[str, int] = {}
        for pid, ms_list in by_post.items():
            ms_list.sort(key=lambda r: r["measured_at"])
            latest = ms_list[-1]
            before = [r for r in ms_list if r["measured_at"] < ms]
            base_v = (before[-1]["views"] or 0) if before else 0
            base_f = (before[-1]["followers_gained"] or 0) if before else 0
            if latest["measured_at"] >= ms:
                month_views = (month_views or 0) + max(0, (latest["views"] or 0) - base_v)
                month_followers = (month_followers or 0) + max(0, (latest["followers_gained"] or 0) - base_f)
            prev = 0
            for r in ms_list:
                day = r["measured_at"][:10]
                inc = max(0, (r["views"] or 0) - prev)
                prev = r["views"] or 0
                daily[day] = daily.get(day, 0) + inc
            acc_views[latest["account_id"] or "未設定"] = acc_views.get(latest["account_id"] or "未設定", 0) + (latest["views"] or 0)
            genre_views[latest["genre"] or "不明"] = genre_views.get(latest["genre"] or "不明", 0) + (latest["views"] or 0)
        est_rev = db.scalar(conn, "SELECT SUM(amount) FROM revenues WHERE organization_id=:o AND status='estimated' AND recorded_at>=:m", o=o, m=ms)
        act_rev = db.scalar(conn, "SELECT SUM(amount) FROM revenues WHERE organization_id=:o AND status='confirmed' AND recorded_at>=:m", o=o, m=ms)
        st = budget.budget_status(conn, o)
        videos_made = db.scalar(conn, "SELECT COUNT(*) FROM videos WHERE organization_id=:o AND file_url IS NOT NULL AND created_at>=:m", o=o, m=ms)
        prod_cost = db.scalar(conn, "SELECT SUM(production_cost) FROM videos WHERE organization_id=:o AND created_at>=:m", o=o, m=ms)
        avg_views = None
        if by_post:
            avg_views = round(sum((v[-1]["views"] or 0) for v in by_post.values()) / len(by_post), 1)
        rev_series = db.rows(conn, "SELECT substr(recorded_at,1,10) AS day, status, SUM(amount) AS amount FROM revenues "
                                   "WHERE organization_id=:o AND recorded_at>=:s GROUP BY day, status ORDER BY day",
                             o=o, s=(now - timedelta(days=90)).isoformat())
        cost_series = db.rows(conn, "SELECT substr(created_at,1,10) AS day, SUM(cost) AS amount FROM api_usage "
                                    "WHERE organization_id=:o AND created_at>=:s AND status IN ('success','failed_charged') "
                                    "GROUP BY day ORDER BY day", o=o, s=(now - timedelta(days=90)).isoformat())
        acc_names = {a["id"]: a["account_name"] for a in db.rows(conn, "SELECT id, account_name FROM social_accounts WHERE organization_id=:o", o=o)}
        pipeline = db.rows(conn, "SELECT status, COUNT(*) AS n FROM videos WHERE organization_id=:o GROUP BY status", o=o)
        unread = db.scalar(conn, "SELECT COUNT(*) FROM notifications WHERE organization_id=:o AND read=0", o=o)

    def weekly(d: dict[str, int]) -> list[dict]:
        out: dict[str, int] = {}
        for day, v in d.items():
            dt = datetime.fromisoformat(day)
            wk = (dt - timedelta(days=dt.weekday())).date().isoformat()
            out[wk] = out.get(wk, 0) + v
        return [{"week": k, "views": v} for k, v in sorted(out.items())]

    def monthly(d: dict[str, int]) -> list[dict]:
        out: dict[str, int] = {}
        for day, v in d.items():
            out[day[:7]] = out.get(day[:7], 0) + v
        return [{"month": k, "views": v} for k, v in sorted(out.items())]

    api_cost = st["api_jpy"]
    profit = None if act_rev is None and api_cost == 0 and st["expenses_jpy"] == 0 else \
        round((act_rev or 0) - api_cost - st["expenses_jpy"], 1)
    return {
        "kpi": {
            "accounts": accounts, "posts_total": posts_total, "posts_today": posts_today,
            "month_views": month_views, "month_followers": month_followers,
            "month_estimated_revenue": est_rev, "month_actual_revenue": act_rev,
            "month_api_cost": api_cost, "month_production_cost": prod_cost,
            "operating_profit": profit,
            "cost_per_video": round(prod_cost / videos_made, 1) if videos_made and prod_cost is not None else None,
            "avg_views_per_video": avg_views,
        },
        "series": {
            "daily_views": [{"day": k, "views": v} for k, v in sorted(daily.items())],
            "weekly_views": weekly(daily), "monthly_views": monthly(daily),
            "by_account": [{"name": acc_names.get(k, k), "views": v} for k, v in acc_views.items()],
            "by_genre": [{"name": k, "views": v} for k, v in genre_views.items()],
            "revenue": rev_series, "cost": cost_series,
        },
        "budget": st, "pipeline": pipeline, "unread_notifications": unread, "mode": config.settings.app_mode,
        "note": "再生数などは実測値（手入力またはAPI）のみ。データが無い項目は「データなし」と表示します。",
    }
