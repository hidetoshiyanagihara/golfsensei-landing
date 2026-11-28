"""TikTok 公式 API（Login Kit OAuth + Content Posting API の Direct Post）。

公式ドキュメント（developers.tiktok.com）で確認した仕様:
- 認可: https://www.tiktok.com/v2/auth/authorize/  （scope: user.info.basic,video.publish）
- トークン: POST https://open.tiktokapis.com/v2/oauth/token/
- 投稿者情報: POST /v2/post/publish/creator_info/query/ → privacy_level_options など（投稿画面の表示ごとに必ず呼ぶ）
- 投稿初期化: POST /v2/post/publish/video/init/ （source=FILE_UPLOAD）→ publish_id, upload_url
- アップロード: PUT upload_url（Content-Range）
- 状態確認: POST /v2/post/publish/status/fetch/ → PUBLISH_COMPLETE / FAILED など

重要:
- 未審査（unaudited）のクライアントは SELF_ONLY（非公開）でしか投稿できない。
- PUBLISH_COMPLETE を確認するまで「公開済み」にしない。
- 非公式なブラウザ自動操作は実装しない。
"""
from __future__ import annotations

import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from app import config
from app.providers.base import NotConnected, ProviderError

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com"
SCOPES = "user.info.basic,video.publish"
MAX_SINGLE_CHUNK = 64 * 1024 * 1024


def ensure_configured() -> None:
    s = config.settings
    if not (s.tiktok_client_key and s.tiktok_client_secret and s.tiktok_redirect_uri):
        raise NotConnected("TikTok API 未接続（TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET / TIKTOK_REDIRECT_URI が未設定）")


def authorize_url(state: str) -> str:
    ensure_configured()
    s = config.settings
    q = {"client_key": s.tiktok_client_key, "scope": SCOPES, "response_type": "code",
         "redirect_uri": s.tiktok_redirect_uri, "state": state}
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


class TikTokClient:
    def __init__(self, access_token: str | None = None, client: httpx.Client | None = None) -> None:
        ensure_configured()
        self.token = access_token
        self.http = client or httpx.Client(timeout=60)

    # ---- OAuth ----
    def exchange_code(self, code: str) -> dict[str, Any]:
        s = config.settings
        r = self.http.post(f"{API}/v2/oauth/token/", headers={"Content-Type": "application/x-www-form-urlencoded"},
                           data={"client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret,
                                 "code": code, "grant_type": "authorization_code", "redirect_uri": s.tiktok_redirect_uri})
        data = r.json()
        if r.status_code >= 400 or "access_token" not in data:
            raise ProviderError(f"TikTok トークン取得失敗: {data.get('error_description') or data}")
        return data

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        s = config.settings
        r = self.http.post(f"{API}/v2/oauth/token/", headers={"Content-Type": "application/x-www-form-urlencoded"},
                           data={"client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret,
                                 "grant_type": "refresh_token", "refresh_token": refresh_token})
        data = r.json()
        if r.status_code >= 400 or "access_token" not in data:
            raise ProviderError(f"TikTok トークン更新失敗: {data.get('error_description') or data}")
        return data

    # ---- Content Posting ----
    def _post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.token:
            raise NotConnected("TikTok アカウントが未連携です（OAuth を完了してください）")
        r = self.http.post(f"{API}{path}", headers={"Authorization": f"Bearer {self.token}",
                                                    "Content-Type": "application/json; charset=UTF-8"},
                           json=body or {})
        data = r.json()
        err = data.get("error") or {}
        if r.status_code >= 400 or err.get("code") not in (None, "ok"):
            raise ProviderError(f"TikTok API エラー: {err.get('code')} {err.get('message')}",
                                retryable=r.status_code >= 500 or err.get("code") == "rate_limit_exceeded")
        return data.get("data") or {}

    def creator_info(self) -> dict[str, Any]:
        return self._post("/v2/post/publish/creator_info/query/")

    def init_direct_post(self, video: Path, title: str, privacy_level: str, is_aigc: bool,
                         disable_comment: bool = False) -> dict[str, Any]:
        size = video.stat().st_size
        if size > MAX_SINGLE_CHUNK:
            raise ProviderError("動画ファイルが大きすぎます（64MB以下にしてください）")
        body = {
            "post_info": {"title": title[:2200], "privacy_level": privacy_level, "disable_comment": disable_comment,
                          "disable_duet": False, "disable_stitch": False, "is_aigc": is_aigc},
            "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size, "total_chunk_count": 1},
        }
        return self._post("/v2/post/publish/video/init/", body)

    def upload(self, upload_url: str, video: Path) -> None:
        data = video.read_bytes()
        r = self.http.put(upload_url, content=data, headers={
            "Content-Type": "video/mp4", "Content-Length": str(len(data)),
            "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}"})
        if r.status_code >= 400:
            raise ProviderError(f"TikTok アップロード失敗({r.status_code})")

    def fetch_status(self, publish_id: str) -> dict[str, Any]:
        return self._post("/v2/post/publish/status/fetch/", {"publish_id": publish_id})

    def wait_status(self, publish_id: str, timeout_s: int = 300, interval_s: float = 5.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        while True:
            st = self.fetch_status(publish_id)
            if st.get("status") in ("PUBLISH_COMPLETE", "FAILED"):
                return st
            if time.monotonic() > deadline:
                return st
            time.sleep(interval_s)
