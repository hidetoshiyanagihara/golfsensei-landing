from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, HttpUrl

from app import config, db
from app.providers.base import NotConnected, ProviderError
from app.providers import tiktok
from app.routers.common import decode, owned
from app.routers.videos import file_path
from app.security import Ctx, CtxDep, decrypt, encrypt

router = APIRouter(tags=["posts"])


class PostIn(BaseModel):
    video_id: str
    account_id: str | None = None
    scheduled_at: datetime | None = None
    caption: str | None = Field(default=None, max_length=2200)
    hashtags: list[str] | None = None


class PostPatch(BaseModel):
    scheduled_at: datetime | None = None
    caption: str | None = Field(default=None, max_length=2200)
    hashtags: list[str] | None = None


class ManualConfirmIn(BaseModel):
    post_url: HttpUrl
    published_at: datetime | None = None


def _post_out(conn, p: dict) -> dict:  # noqa: ANN001
    p = decode(p, "hashtags")
    p["video"] = db.row(conn, "SELECT id, title, status, thumbnail_url, duration, is_mock, ai_label_required FROM videos WHERE id=:v",
                        v=p["video_id"])
    p["account"] = db.row(conn, "SELECT id, account_name, username, platform FROM social_accounts WHERE id=:a", a=p["account_id"]) \
        if p["account_id"] else None
    return p


def _require_approved(conn, video_id: str, org_id: str) -> dict:  # noqa: ANN001
    v = owned(conn, "videos", video_id, org_id)
    if v["status"] not in ("approved", "published"):
        raise HTTPException(409, "承認されていない動画は投稿処理に進めません")
    appr = db.row(conn, "SELECT id FROM approvals WHERE video_id=:v AND status='approved' ORDER BY approved_at DESC LIMIT 1", v=video_id)
    if not appr:
        raise HTTPException(409, "承認記録がありません")
    return v


@router.get("/api/posts")
def list_posts(ctx: Ctx = CtxDep) -> list[dict]:
    with db.tx() as conn:
        return [_post_out(conn, p) for p in db.rows(conn, "SELECT * FROM posts WHERE organization_id=:o "
                                                          "ORDER BY COALESCE(scheduled_at, created_at)", o=ctx.org_id)]


@router.post("/api/posts")
def create_post(body: PostIn, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    with db.tx() as conn:
        v = _require_approved(conn, body.video_id, ctx.org_id)
        account_id = body.account_id or v["account_id"]
        if account_id:
            owned(conn, "social_accounts", account_id, ctx.org_id)
        idea = db.row(conn, "SELECT script FROM content_ideas WHERE id=:i", i=v["idea_id"])
        script = db.loads(idea["script"], {}) or {}
        p = {"id": db.new_id(), "organization_id": ctx.org_id, "video_id": body.video_id, "account_id": account_id,
             "scheduled_at": body.scheduled_at.isoformat() if body.scheduled_at else None,
             "caption": body.caption if body.caption is not None else script.get("caption"),
             "hashtags": body.hashtags if body.hashtags is not None else script.get("hashtags", []),
             "method": "manual", "status": "scheduled" if body.scheduled_at else "draft", "created_at": db.now()}
        db.insert(conn, "posts", p)
        db.audit(conn, ctx.org_id, ctx.user_id, "create", "posts", p["id"])
        return _post_out(conn, owned(conn, "posts", p["id"], ctx.org_id))


@router.patch("/api/posts/{post_id}")
def patch_post(post_id: str, body: PostPatch, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    data = body.model_dump(exclude_unset=True, mode="json")
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        if p["status"] in ("published", "processing"):
            raise HTTPException(409, "公開済み・処理中の投稿は変更できません")
        db.update(conn, "posts", {"id": post_id}, data)
        return _post_out(conn, owned(conn, "posts", post_id, ctx.org_id))


@router.post("/api/posts/{post_id}/cancel")
def cancel_post(post_id: str, ctx: Ctx = CtxDep) -> dict:
    ctx.require("editor")
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        if p["status"] in ("published", "processing"):
            raise HTTPException(409, "公開済み・処理中の投稿は取り消せません")
        db.update(conn, "posts", {"id": post_id}, {"status": "canceled"})
        return _post_out(conn, owned(conn, "posts", post_id, ctx.org_id))


@router.post("/api/posts/{post_id}/prepare")
def prepare(post_id: str, ctx: Ctx = CtxDep) -> dict:
    """「投稿用データを準備」：承認済みであることを再確認し、ダウンロード可能な状態にする。"""
    ctx.require("editor")
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        if p["status"] == "canceled":
            raise HTTPException(409, "取り消された投稿です")
        _require_approved(conn, p["video_id"], ctx.org_id)
        if p["status"] in ("draft", "scheduled"):
            db.update(conn, "posts", {"id": post_id}, {"status": "ready", "error_message": None})
        db.audit(conn, ctx.org_id, ctx.user_id, "prepare", "posts", post_id)
        return _post_out(conn, owned(conn, "posts", post_id, ctx.org_id))


@router.post("/api/posts/{post_id}/confirm-manual")
def confirm_manual(post_id: str, body: ManualConfirmIn, ctx: Ctx = CtxDep) -> dict:
    """人がTikTokアプリで投稿した後、投稿URLを入力して「公開済み」を確定する。"""
    ctx.require("editor")
    url = str(body.post_url)
    if "tiktok.com" not in url:
        raise HTTPException(422, "TikTokの投稿URL（tiktok.com）を入力してください")
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        if p["status"] not in ("ready",):
            raise HTTPException(409, "「投稿用データを準備」した投稿だけ完了にできます")
        _require_approved(conn, p["video_id"], ctx.org_id)
        post_id_in_url = url.rstrip("/").split("/")[-1].split("?")[0]
        db.update(conn, "posts", {"id": post_id}, {
            "status": "published", "post_url": url, "platform_post_id": post_id_in_url if post_id_in_url.isdigit() else None,
            "published_at": (body.published_at or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "method": "manual", "error_message": None})
        db.update(conn, "videos", {"id": p["video_id"]}, {"status": "published", "updated_at": db.now()})
        db.audit(conn, ctx.org_id, ctx.user_id, "confirm_published", "posts", post_id, {"url": url})
        return _post_out(conn, owned(conn, "posts", post_id, ctx.org_id))


# ---------------- TikTok 公式API ----------------

def _token_for(conn, org_id: str, account_id: str | None) -> tuple[dict, str]:  # noqa: ANN001
    if not account_id:
        raise HTTPException(409, "投稿先アカウントが未指定です")
    t = db.row(conn, "SELECT * FROM oauth_tokens WHERE organization_id=:o AND account_id=:a AND provider='tiktok' "
                     "ORDER BY created_at DESC LIMIT 1", o=org_id, a=account_id)
    if not t:
        raise HTTPException(409, "このアカウントはTikTok連携（OAuth）が未完了です")
    return t, decrypt(t["access_token_enc"])


@router.get("/api/tiktok/oauth/start")
def oauth_start(account_id: str, ctx: Ctx = CtxDep) -> dict:
    ctx.require("admin")
    state = secrets.token_urlsafe(24)
    with db.tx() as conn:
        owned(conn, "social_accounts", account_id, ctx.org_id)
        try:
            url = tiktok.authorize_url(state)
        except NotConnected as exc:
            raise HTTPException(503, str(exc)) from exc
        db.insert(conn, "oauth_states", {"state": state, "organization_id": ctx.org_id, "account_id": account_id,
                                         "created_at": db.now()})
    return {"authorize_url": url}


@router.get("/api/tiktok/oauth/callback")
def oauth_callback(code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    front = (config.settings.cors_origins or ["http://localhost:3200"])[0]
    if error or not code:
        return RedirectResponse(f"{front}/settings?tiktok=error")
    with db.tx() as conn:
        st = db.row(conn, "SELECT * FROM oauth_states WHERE state=:s", s=state)
        if not st:
            return RedirectResponse(f"{front}/settings?tiktok=invalid_state")
        db.execute(conn, "DELETE FROM oauth_states WHERE state=:s", s=state)
    if datetime.fromisoformat(st["created_at"]) < datetime.now(timezone.utc) - timedelta(minutes=15):
        return RedirectResponse(f"{front}/settings?tiktok=expired")
    try:
        data = tiktok.TikTokClient().exchange_code(code)
    except (NotConnected, ProviderError):
        return RedirectResponse(f"{front}/settings?tiktok=token_error")
    with db.tx() as conn:
        db.insert(conn, "oauth_tokens", {
            "id": db.new_id(), "organization_id": st["organization_id"], "account_id": st["account_id"],
            "provider": "tiktok", "open_id": data.get("open_id"), "scope": data.get("scope"),
            "access_token_enc": encrypt(data["access_token"]),
            "refresh_token_enc": encrypt(data["refresh_token"]) if data.get("refresh_token") else None,
            "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 0)))).isoformat(),
            "created_at": db.now()})
        db.audit(conn, st["organization_id"], None, "tiktok_connected", "social_accounts", st["account_id"],
                 {"scope": data.get("scope")})
    return RedirectResponse(f"{front}/settings?tiktok=connected")


@router.get("/api/tiktok/creator-info")
def creator_info(account_id: str, ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        owned(conn, "social_accounts", account_id, ctx.org_id)
        _, token = _token_for(conn, ctx.org_id, account_id)
    try:
        info = tiktok.TikTokClient(token).creator_info()
    except (NotConnected, ProviderError) as exc:
        raise HTTPException(502, str(exc)) from exc
    return {**info, "client_audited": config.settings.tiktok_client_audited}


class DirectPostIn(BaseModel):
    privacy_level: str


@router.post("/api/posts/{post_id}/publish-tiktok")
def publish_tiktok(post_id: str, body: DirectPostIn, ctx: Ctx = CtxDep) -> dict:
    """TikTok 公式 Content Posting API で投稿。審査・権限・承認をすべて確認してから実行する。"""
    ctx.require("admin")
    s = config.settings
    if not s.tiktok_direct_post_enabled:
        raise HTTPException(409, "TikTok直接投稿は無効です（TIKTOK_DIRECT_POST_ENABLED=false）。投稿用データを使って手動で投稿してください")
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        if p["status"] != "ready":
            raise HTTPException(409, "「投稿用データを準備」済みの投稿だけ送信できます")
        v = _require_approved(conn, p["video_id"], ctx.org_id)
        if v["is_mock"]:
            raise HTTPException(409, "モックで生成した動画は投稿できません")
        _, token = _token_for(conn, ctx.org_id, p["account_id"])
    client = tiktok.TikTokClient(token)
    publish_id = None
    try:
        info = client.creator_info()
        options = info.get("privacy_level_options") or []
        if body.privacy_level not in options:
            raise HTTPException(422, f"選べる公開範囲は {options} です")
        if not s.tiktok_client_audited and body.privacy_level != "SELF_ONLY":
            raise HTTPException(409, "未審査のアプリは非公開（SELF_ONLY）でしか投稿できません")
        video = file_path(v, "final.mp4")
        dur = float(v["duration"] or 0)
        if info.get("max_video_post_duration_sec") and dur > info["max_video_post_duration_sec"]:
            raise HTTPException(422, f"このアカウントの投稿上限は {info['max_video_post_duration_sec']}秒です")
        caption = (p["caption"] or "") + " " + " ".join(db.loads(p["hashtags"], []) or [])
        init = client.init_direct_post(video, caption.strip(), body.privacy_level, is_aigc=bool(v["ai_label_required"]))
        publish_id = init["publish_id"]
        client.upload(init["upload_url"], video)
        with db.tx() as conn:
            db.update(conn, "posts", {"id": post_id}, {"status": "processing", "method": "tiktok_api",
                                                       "publish_id": init["publish_id"], "error_message": None})
        st = client.wait_status(init["publish_id"], timeout_s=120)
    except ProviderError as exc:
        with db.tx() as conn:
            # 送信済み（publish_id あり）なら結果不明のため「処理中」のまま。状態確認で確定させる
            db.update(conn, "posts", {"id": post_id}, {"status": "processing" if publish_id else "failed",
                                                       "publish_id": publish_id, "error_message": str(exc)})
        raise HTTPException(502, str(exc)) from exc
    return _apply_status(post_id, ctx, st)


def _apply_status(post_id: str, ctx: Ctx, st: dict) -> dict:
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        status = st.get("status")
        if status == "PUBLISH_COMPLETE":
            ids = st.get("publicaly_available_post_id") or []
            db.update(conn, "posts", {"id": post_id}, {
                "status": "published", "published_at": db.now(),
                "platform_post_id": str(ids[0]) if ids else None, "error_message": None if ids else
                "公開完了（非公開設定またはモデレーション中のため投稿IDは未取得）"})
            db.update(conn, "videos", {"id": p["video_id"]}, {"status": "published", "updated_at": db.now()})
        elif status == "FAILED":
            db.update(conn, "posts", {"id": post_id}, {"status": "failed", "error_message": st.get("fail_reason")})
        else:
            db.update(conn, "posts", {"id": post_id}, {"status": "processing", "error_message": f"TikTok処理中: {status}"})
        db.audit(conn, ctx.org_id, ctx.user_id, "tiktok_status", "posts", post_id, st)
        return _post_out(conn, owned(conn, "posts", post_id, ctx.org_id))


@router.post("/api/posts/{post_id}/sync-status")
def sync_status(post_id: str, ctx: Ctx = CtxDep) -> dict:
    with db.tx() as conn:
        p = owned(conn, "posts", post_id, ctx.org_id)
        if not p["publish_id"]:
            raise HTTPException(409, "TikTok API で送信した投稿ではありません")
        _, token = _token_for(conn, ctx.org_id, p["account_id"])
    try:
        st = tiktok.TikTokClient(token).fetch_status(p["publish_id"])
    except (NotConnected, ProviderError) as exc:
        raise HTTPException(502, str(exc)) from exc
    return _apply_status(post_id, ctx, st)
