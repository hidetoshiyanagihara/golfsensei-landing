"""外部APIアダプタの契約テスト（実APIは呼ばない。リクエスト形式・費用記録・エラー処理を確認）。"""
from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

from app import config, db
from app.pipeline import media
from app.providers.base import CallContext, NotConnected, ProviderError, SceneSpec
from tests.conftest import ALL_CHECKS, make_video, signup

# ---------------- Claude（ローカルのスタブサーバーに向ける） ----------------

IDEAS_JSON = {"ideas": [{
    "title": "スタブ企画", "concept": "c", "hook": "h", "structure": ["a", "b"], "target_audience": "t",
    "monetization_path": "m", "cta": "保存", "caption": "cap", "hashtags": ["#a"],
    "genre_scores": {"demand": 3, "competition": 3, "originality": 3, "production_cost": 3, "monetization": 3,
                     "sustainability": 3, "copyright_risk": 3},
    "predicted_score": 70, "rationale": "r"}]}


class _Stub(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Stub.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
        resp = {"id": "msg_stub", "type": "message", "role": "assistant", "model": body["model"],
                "content": [{"type": "text", "text": json.dumps(IDEAS_JSON, ensure_ascii=False)}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 2000}}
        data = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):  # noqa: ANN002
        pass


@pytest.fixture
def claude_stub(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(config.settings, "anthropic_api_key", "sk-test-dummy")
    monkeypatch.setattr(config.settings, "claude_base_url", f"http://127.0.0.1:{srv.server_port}")
    _Stub.requests.clear()
    yield _Stub
    srv.shutdown()


def test_claude_request_shape_cost_and_cache(client, claude_stub):
    from app.providers.llm_claude import ClaudeLLM
    u = signup(client, "Claude契約")
    llm = ClaudeLLM()
    out = llm.generate_ideas(CallContext(u["org_id"]), {"genre": "ai_tech"}, 1, "")
    assert out.ideas[0].title == "スタブ企画"
    req = claude_stub.requests[0]
    assert req["path"] == "/v1/messages?beta=true" or req["path"].startswith("/v1/messages")
    b = req["body"]
    assert b["model"] == "claude-opus-5-5"
    assert b["output_config"]["format"]["type"] == "json_schema"
    assert b["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert b["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req["headers"].get("anthropic-beta", "")
    # 費用：1000入力 × $4/M + 2000出力 × $20/M = $0.044 → 155円/$ で 6.82円
    with db.tx() as conn:
        r = db.row(conn, "SELECT cost, estimated_cost, status FROM api_usage WHERE organization_id=:o AND provider='claude'", o=u["org_id"])
    assert r["status"] == "success" and abs(r["cost"] - 6.82) < 0.01 and r["estimated_cost"] > 0
    # 同じ入力はキャッシュから返し、APIを呼ばない
    llm.generate_ideas(CallContext(u["org_id"]), {"genre": "ai_tech"}, 1, "")
    assert len(claude_stub.requests) == 1
    with db.tx() as conn:
        hit = db.row(conn, "SELECT cost FROM api_usage WHERE organization_id=:o AND cache_hit=1", o=u["org_id"])
    assert hit["cost"] == 0


def test_claude_budget_blocks_call(client, claude_stub):
    from app import budget
    from app.providers.llm_claude import ClaudeLLM
    u = signup(client, "Claude予算")
    client.patch("/api/settings", headers=u["headers"], json={"monthly_budget_jpy": 1})
    with pytest.raises(budget.BudgetExceeded):
        ClaudeLLM().generate_ideas(CallContext(u["org_id"]), {"genre": "money", "x": 1}, 1, "")
    assert claude_stub.requests == []


# ---------------- 本番モードでキー未設定 → 未接続と明示 ----------------

def test_production_mode_without_keys_reports_not_connected(client, monkeypatch):
    u = signup(client, "本番未接続")
    monkeypatch.setattr(config.settings, "app_mode", "production")
    monkeypatch.setattr(config.settings, "anthropic_api_key", "")
    r = client.post("/api/ideas/generate", headers=u["headers"], json={"count": 1})
    assert r.status_code == 503 and "未接続" in r.json()["detail"]
    st = client.get("/api/settings", headers=u["headers"]).json()
    llm = next(p for p in st["providers"] if p["key"] == "llm")
    assert llm["connected"] is False and "ANTHROPIC_API_KEY" in llm["message"]


# ---------------- Higgsfield（MockTransport） ----------------

@pytest.fixture
def tiny_mp4(tmp_path) -> bytes:
    p = tmp_path / "t.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=720x1280:d=2:r=24",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
    return p.read_bytes()


def _hf(monkeypatch, handler):
    from app.providers.video_higgsfield import HiggsfieldVideo
    monkeypatch.setattr(config.settings, "higgsfield_api_key_id", "kid")
    monkeypatch.setattr(config.settings, "higgsfield_api_key_secret", "ksec")
    monkeypatch.setattr(config.settings, "higgsfield_model_path", "vendor/model/text-to-video")
    monkeypatch.setattr(config.settings, "higgsfield_usd_per_second", 0.1)
    return HiggsfieldVideo(client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_higgsfield_generate_poll_download(monkeypatch, tmp_path, tiny_mp4):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.method == "POST" and req.url.path == "/vendor/model/text-to-video":
            assert req.headers["Authorization"] == "Key kid:ksec"
            assert "Idempotency-Key" in req.headers
            body = json.loads(req.content)
            assert body["prompt"] == "p" and body["duration"] == 4
            return httpx.Response(200, json={"status": "queued", "request_id": "r1",
                                             "status_url": "https://api.higgsfield.ai/requests/r1/status",
                                             "cancel_url": "https://api.higgsfield.ai/requests/r1/cancel"})
        if req.url.path == "/requests/r1/status":
            return httpx.Response(200, json={"status": "completed", "request_id": "r1",
                                             "video": {"url": "https://cdn.example.com/v.mp4"}})
        if req.url.host == "cdn.example.com":
            return httpx.Response(200, content=tiny_mp4)
        return httpx.Response(404)

    hf = _hf(monkeypatch, handler)
    assert hf.estimate_cost_jpy(4) == pytest.approx(4 * 0.1 * config.settings.usd_jpy)
    h = hf.generate_video(SceneSpec(1, 3, 4.0, "p", "t", "s"), tmp_path)
    h = hf.wait(h, interval_s=0)
    out = hf.download_video(h, tmp_path / "clip.mp4")
    info = media.probe(out)
    v = info["streams"][0]
    assert (v["width"], v["height"]) == (1080, 1920)
    assert abs(float(info["format"]["duration"]) - 4.0) < 0.2  # 短い素材は最終フレームで埋める


def test_higgsfield_nsfw_is_error_not_retry(monkeypatch, tmp_path):
    def handler(req):
        if req.method == "POST":
            return httpx.Response(200, json={"status": "queued", "request_id": "r2"})
        return httpx.Response(200, json={"status": "nsfw", "request_id": "r2"})

    hf = _hf(monkeypatch, handler)
    h = hf.wait(hf.generate_video(SceneSpec(1, 1, 3.0, "p", "t", "s"), tmp_path), interval_s=0)
    assert h.status == "nsfw"
    with pytest.raises(ProviderError):
        hf.download_video(h, tmp_path / "x.mp4")


def test_higgsfield_requires_pricing(monkeypatch):
    from app.providers.video_higgsfield import HiggsfieldVideo
    monkeypatch.setattr(config.settings, "higgsfield_api_key_id", "kid")
    monkeypatch.setattr(config.settings, "higgsfield_api_key_secret", "ksec")
    monkeypatch.setattr(config.settings, "higgsfield_model_path", "m")
    monkeypatch.setattr(config.settings, "higgsfield_usd_per_second", None)
    with pytest.raises(NotConnected, match="料金未設定"):
        HiggsfieldVideo()


# ---------------- TikTok ----------------

def _tt_config(monkeypatch, audited=False):
    monkeypatch.setattr(config.settings, "tiktok_client_key", "ck")
    monkeypatch.setattr(config.settings, "tiktok_client_secret", "cs")
    monkeypatch.setattr(config.settings, "tiktok_redirect_uri", "https://example.com/cb")
    monkeypatch.setattr(config.settings, "tiktok_direct_post_enabled", True)
    monkeypatch.setattr(config.settings, "tiktok_client_audited", audited)


def test_tiktok_client_flow(monkeypatch, tmp_path):
    from app.providers.tiktok import TikTokClient, authorize_url
    _tt_config(monkeypatch)
    assert "client_key=ck" in authorize_url("st") and "video.publish" in authorize_url("st")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0" * 1000)
    log = []

    def handler(req: httpx.Request) -> httpx.Response:
        log.append((req.method, req.url.path))
        if req.url.path == "/v2/post/publish/creator_info/query/":
            return httpx.Response(200, json={"data": {"privacy_level_options": ["SELF_ONLY"], "max_video_post_duration_sec": 600},
                                             "error": {"code": "ok"}})
        if req.url.path == "/v2/post/publish/video/init/":
            b = json.loads(req.content)
            assert b["source_info"] == {"source": "FILE_UPLOAD", "video_size": 1000, "chunk_size": 1000, "total_chunk_count": 1}
            assert b["post_info"]["is_aigc"] is True
            return httpx.Response(200, json={"data": {"publish_id": "p1", "upload_url": "https://upload.example.com/u"},
                                             "error": {"code": "ok"}})
        if req.url.host == "upload.example.com":
            assert req.headers["Content-Range"] == "bytes 0-999/1000"
            return httpx.Response(201)
        if req.url.path == "/v2/post/publish/status/fetch/":
            return httpx.Response(200, json={"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": []},
                                             "error": {"code": "ok"}})
        return httpx.Response(404)

    c = TikTokClient("tok", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert c.creator_info()["privacy_level_options"] == ["SELF_ONLY"]
    init = c.init_direct_post(video, "title", "SELF_ONLY", is_aigc=True)
    c.upload(init["upload_url"], video)
    assert c.wait_status("p1", interval_s=0)["status"] == "PUBLISH_COMPLETE"


def test_tiktok_publish_endpoint_rules(client, monkeypatch):
    """未審査アプリは SELF_ONLY 以外拒否／モック動画は投稿不可／PUBLISH_COMPLETE で初めて公開済み。"""
    from app import security
    from app.providers import tiktok as tiktok_mod

    _tt_config(monkeypatch, audited=False)
    u = signup(client, "TikTok投稿")
    h = u["headers"]
    acc, _, vid = make_video(client, u)
    client.post(f"/api/videos/{vid}/approve", headers=h, json={"checklist": ALL_CHECKS})
    p = client.post("/api/posts", headers=h, json={"video_id": vid}).json()
    client.post(f"/api/posts/{p['id']}/prepare", headers=h)
    with db.tx() as conn:
        db.insert(conn, "oauth_tokens", {"id": db.new_id(), "organization_id": u["org_id"], "account_id": acc,
                                         "provider": "tiktok", "access_token_enc": security.encrypt("tok"),
                                         "created_at": db.now()})
        raw = db.row(conn, "SELECT access_token_enc FROM oauth_tokens WHERE account_id=:a", a=acc)["access_token_enc"]
    assert raw != "tok"  # DBに平文で保存しない

    # モック動画は投稿不可
    r = client.post(f"/api/posts/{p['id']}/publish-tiktok", headers=h, json={"privacy_level": "SELF_ONLY"})
    assert r.status_code == 409 and "モック" in r.json()["detail"]

    with db.tx() as conn:
        db.update(conn, "videos", {"id": vid}, {"is_mock": 0})

    class FakeClient:
        def __init__(self, token, client=None):
            assert token == "tok"

        def creator_info(self):
            return {"privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"], "max_video_post_duration_sec": 600}

        def init_direct_post(self, video, title, privacy, is_aigc):
            assert is_aigc is True
            return {"publish_id": "pub1", "upload_url": "u"}

        def upload(self, url, video):
            pass

        def wait_status(self, pid, timeout_s=0):
            return {"status": "PROCESSING_UPLOAD"}

        def fetch_status(self, pid):
            return {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [123]}

    monkeypatch.setattr(tiktok_mod, "TikTokClient", FakeClient)
    r = client.post(f"/api/posts/{p['id']}/publish-tiktok", headers=h, json={"privacy_level": "PUBLIC_TO_EVERYONE"})
    assert r.status_code == 409 and "SELF_ONLY" in r.json()["detail"]
    r = client.post(f"/api/posts/{p['id']}/publish-tiktok", headers=h, json={"privacy_level": "SELF_ONLY"})
    assert r.status_code == 200 and r.json()["status"] == "processing"  # 完了確認前は公開済みにしない
    r = client.post(f"/api/posts/{p['id']}/sync-status", headers=h)
    assert r.json()["status"] == "published" and r.json()["platform_post_id"] == "123"
