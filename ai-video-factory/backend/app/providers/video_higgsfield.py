"""Higgsfield API（AI映像生成）。

公式ドキュメント（docs.higgsfield.ai）で確認した仕様に沿って実装:
- 認証: `Authorization: Key {API_KEY_ID}:{API_KEY_SECRET}`（キーは console.higgsfield.ai で発行）
- 生成: POST {base}/{モデルのパス} → request_id, status_url, cancel_url
- 状態: status_url を取得。queued / in_progress / completed / failed / nsfw / canceled
- 結果: completed のとき video.url（ファイルは7日で削除されるので即ダウンロードする）
- 取消: cancel_url へ POST（queued の間のみ）
- 課金: failed / nsfw / 取消は課金されない

モデルごとに入力項目が違うため、パスと追加パラメータは環境変数で指定する:
  HIGGSFIELD_MODEL_PATH        例) Console のモデルページに表示されるパス
  HIGGSFIELD_EXTRA_PARAMS      例) {"aspect_ratio": "9:16"}（JSON）
  HIGGSFIELD_USD_PER_SECOND    料金（Console の見積もりで確認した値）。未設定なら課金を伴う生成はしない
注意: Higgsfield の Web サブスク（Starter 等）のクレジットとは別に、API はアカウント残高（USD）から引かれる。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import httpx

from app import budget, config
from app.pipeline import media
from app.providers.base import GenerationHandle, NotConnected, ProviderError, SceneSpec, VideoGenerator

TERMINAL = {"completed", "failed", "nsfw", "canceled"}


class HiggsfieldVideo(VideoGenerator):
    name = "higgsfield"
    is_paid = True

    def __init__(self, client: httpx.Client | None = None) -> None:
        s = config.settings
        if not (s.higgsfield_api_key_id and s.higgsfield_api_key_secret):
            raise NotConnected("Higgsfield API 未接続（HF_API_KEY_ID / HF_API_KEY_SECRET が未設定）")
        if not s.higgsfield_model_path:
            raise NotConnected("Higgsfield のモデル未設定（HIGGSFIELD_MODEL_PATH）")
        if s.higgsfield_usd_per_second is None:
            raise NotConnected("Higgsfield の料金未設定（HIGGSFIELD_USD_PER_SECOND）。料金不明のまま課金しないため停止")
        self.base = s.higgsfield_base_url.rstrip("/")
        self.headers = {
            "Authorization": f"Key {s.higgsfield_api_key_id}:{s.higgsfield_api_key_secret}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self.client = client or httpx.Client(timeout=60)
        self.extra = json.loads(os.environ.get("HIGGSFIELD_EXTRA_PARAMS", "") or "{}")

    def estimate_cost_jpy(self, duration: float) -> float:
        clip = min(duration, config.settings.higgsfield_max_clip_seconds)
        return budget.usd_to_jpy(clip * float(config.settings.higgsfield_usd_per_second or 0))

    def generate_video(self, spec: SceneSpec, work_dir: Path) -> GenerationHandle:
        duration = min(spec.duration, config.settings.higgsfield_max_clip_seconds)
        body = {"prompt": spec.prompt, "duration": int(round(duration)), **self.extra}
        try:
            r = self.client.post(f"{self.base}/{config.settings.higgsfield_model_path.strip('/')}",
                                 headers={**self.headers, "Idempotency-Key": str(uuid.uuid4())}, json=body)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Higgsfield に接続できません: {exc}", retryable=True) from exc
        if r.status_code >= 400:
            raise ProviderError(f"Higgsfield 生成リクエスト失敗({r.status_code}): {r.text[:300]}",
                                retryable=r.status_code >= 500 or r.status_code == 429)
        data = r.json()
        return GenerationHandle(provider=self.name, request_id=data["request_id"], status=data.get("status", "queued"),
                                meta={"status_url": data.get("status_url"), "cancel_url": data.get("cancel_url"),
                                      "duration": duration})

    def get_generation_status(self, handle: GenerationHandle) -> GenerationHandle:
        url = handle.meta.get("status_url") or f"{self.base}/requests/{handle.request_id}/status"
        try:
            r = self.client.get(url, headers=self.headers)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Higgsfield 状態取得に失敗: {exc}", retryable=True) from exc
        if r.status_code >= 400:
            raise ProviderError(f"Higgsfield 状態取得失敗({r.status_code}): {r.text[:300]}", retryable=r.status_code >= 500)
        data = r.json()
        handle.status = data.get("status", handle.status)
        if handle.status == "completed":
            video = data.get("video") or {}
            handle.output_url = video.get("url")
        elif handle.status in ("failed", "nsfw"):
            handle.error = str(data.get("error") or handle.status)
        return handle

    def wait(self, handle: GenerationHandle, timeout_s: int = 900, interval_s: float = 5.0) -> GenerationHandle:
        deadline = time.monotonic() + timeout_s
        while handle.status not in TERMINAL:
            if time.monotonic() > deadline:
                self.cancel_generation(handle)
                raise ProviderError("Higgsfield の生成がタイムアウトしました")
            time.sleep(interval_s)
            self.get_generation_status(handle)
        return handle

    def download_video(self, handle: GenerationHandle, dest: Path) -> Path:
        if handle.status != "completed" or not handle.output_url:
            raise ProviderError(f"Higgsfield の生成が完了していません（{handle.status}: {handle.error or ''}）")
        raw = dest.with_suffix(".raw.mp4")
        with self.client.stream("GET", handle.output_url) as r:
            if r.status_code >= 400:
                raise ProviderError(f"Higgsfield 映像のダウンロード失敗({r.status_code})", retryable=True)
            with raw.open("wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
        return media.normalize_clip(raw, dest, float(handle.meta.get("duration") or media.duration_of(raw)))

    def cancel_generation(self, handle: GenerationHandle) -> bool:
        url = handle.meta.get("cancel_url") or f"{self.base}/requests/{handle.request_id}/cancel"
        try:
            r = self.client.post(url, headers=self.headers)
        except httpx.HTTPError:
            return False
        return r.status_code == 202
