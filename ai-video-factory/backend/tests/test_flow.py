"""MVPの主要フローと安全装置のテスト（モックモード・実際にFFmpegでMP4を生成する）。"""
from __future__ import annotations

import io
import json
import zipfile

from app import db, jobs
from app.pipeline import media
from app.pipeline.produce import video_dir
from tests.conftest import ALL_CHECKS, make_video, signup


def test_login(client, user):
    r = client.post("/api/auth/login", json={"email": user["email"], "password": "password123"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"email": user["email"], "password": "wrong"}).status_code == 401
    me = client.get("/api/auth/me", headers=user["headers"]).json()
    assert me["role"] == "owner" and me["mode"] == "mock"
    assert client.get("/api/accounts").status_code == 401


def test_full_flow_idea_to_published(client, user):
    h = user["headers"]
    acc, idea, vid = make_video(client, user, duration=30)

    v = client.get(f"/api/videos/{vid}", headers=h).json()
    assert v["status"] == "review", v.get("error_message")
    rep = v["quality_report"]
    assert rep["required_passed"] and rep["score_kind"] == "rule_based"
    assert 0 < rep["score"] <= 100
    assert v["is_mock"] == 1
    assert len(v["scenes"]) >= 3 and all(s["status"] == "completed" for s in v["scenes"])

    # 実ファイルの検証（1080x1920 / H.264 / AAC）
    path = video_dir(user["org_id"], vid) / "final.mp4"
    info = media.probe(path)
    vs = next(s for s in info["streams"] if s["codec_type"] == "video")
    au = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (vs["width"], vs["height"], vs["codec_name"], au["codec_name"]) == (1080, 1920, "h264", "aac")

    # 署名付きURLで再生できる／トークンなしは不可
    tok = v["media_token"]
    r = client.get(f"/api/files/{vid}/final.mp4", params={"token": tok})
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and len(r.content) > 100_000
    assert client.get(f"/api/files/{vid}/final.mp4", params={"token": "bad"}).status_code == 401
    assert client.get(f"/api/files/{vid}/../../x", params={"token": tok}).status_code == 404

    # 未承認 → 投稿不可
    assert client.post("/api/posts", headers=h, json={"video_id": vid}).status_code == 409
    assert client.get(f"/api/videos/{vid}/package", headers=h).status_code == 409
    # 人の確認不足 → 承認不可
    assert client.post(f"/api/videos/{vid}/approve", headers=h, json={"checklist": {"copyright": True}}).status_code == 422
    r = client.post(f"/api/videos/{vid}/approve", headers=h, json={"checklist": ALL_CHECKS})
    assert r.status_code == 200 and r.json()["status"] == "approved"

    p = client.post("/api/posts", headers=h, json={"video_id": vid, "scheduled_at": "2026-12-01T12:00:00+09:00"}).json()
    assert p["status"] == "scheduled" and p["caption"]
    # 準備前は公開済みにできない
    url = "https://www.tiktok.com/@a/video/7441234567890123456"
    assert client.post(f"/api/posts/{p['id']}/confirm-manual", headers=h, json={"post_url": url}).status_code == 409
    assert client.post(f"/api/posts/{p['id']}/prepare", headers=h).json()["status"] == "ready"
    # TikTok直接投稿は無効設定
    assert client.post(f"/api/posts/{p['id']}/publish-tiktok", headers=h, json={"privacy_level": "SELF_ONLY"}).status_code == 409

    pkg = client.get(f"/api/videos/{vid}/package", headers=h)
    assert pkg.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(pkg.content)).namelist()
    assert {"video.mp4", "caption.txt", "subtitles.srt", "post_info.json"} <= set(names)

    # 公開前は成績登録不可
    m = {"post_id": p["id"], "views": 1000, "saves": 30, "followers_gained": 5, "average_watch_time": 9.5,
         "completion_rate": 0.4, "measured_at": "2026-11-28T12:00:00Z"}
    assert client.post("/api/analytics", headers=h, json=m).status_code == 409
    r = client.post(f"/api/posts/{p['id']}/confirm-manual", headers=h, json={"post_url": url})
    assert r.json()["status"] == "published" and r.json()["platform_post_id"] == "7441234567890123456"
    assert client.post("/api/analytics", headers=h, json=m).status_code == 200

    s = client.get("/api/analytics/summary", headers=h).json()
    assert s["sample_size"] == 1 and s["top_performers"] == []  # 実績が少ないうちは成功事例を作らない
    assert all(g["insufficient"] for g in s["by"]["genre"])
    ai = client.post("/api/analytics/ai-analysis", headers=h).json()
    assert ai["skipped"] is True

    # 収益：見込みは営業利益に入れない
    client.post("/api/finance/revenues", headers=h, json={"revenue_type": "creator_rewards", "amount": 500, "status": "estimated", "video_id": vid})
    client.post("/api/finance/revenues", headers=h, json={"revenue_type": "affiliate", "amount": 300, "status": "confirmed", "video_id": vid})
    fin = client.get("/api/finance/summary", headers=h).json()
    assert fin["month"]["confirmed_revenue"] == 300 and fin["month"]["estimated_revenue"] == 500
    assert fin["month"]["operating_profit"] == 300

    d = client.get("/api/dashboard", headers=h).json()
    assert d["kpi"]["month_views"] == 1000 and d["kpi"]["posts_total"] == 1
    assert d["kpi"]["month_actual_revenue"] == 300


def test_dashboard_shows_no_data_as_null(client):
    u = signup(client, "空の組織")
    k = client.get("/api/dashboard", headers=u["headers"]).json()["kpi"]
    assert k["month_views"] is None and k["avg_views_per_video"] is None and k["month_actual_revenue"] is None


def test_org_isolation(client, user):
    a = user
    acc, idea, vid = make_video(client, a)
    b = signup(client, "他社")
    hb = b["headers"]
    assert client.get(f"/api/videos/{vid}", headers=hb).status_code == 404
    assert client.get(f"/api/ideas/{idea}", headers=hb).status_code == 404
    assert client.patch(f"/api/accounts/{acc}", headers=hb, json={"status": "paused"}).status_code == 404
    assert client.post(f"/api/videos/{vid}/approve", headers=hb, json={"checklist": ALL_CHECKS}).status_code == 404
    assert all(x["id"] != vid for x in client.get("/api/videos", headers=hb).json())
    assert client.get("/api/accounts", headers=hb).json() == []
    # 他組織を X-Org-Id で指定しても入れない
    assert client.get("/api/accounts", headers={**hb, "X-Org-Id": a["org_id"]}).status_code == 403
    # Aの動画トークンでBの別動画は見られない
    tok = client.get(f"/api/videos/{vid}", headers=a["headers"]).json()["media_token"]
    _, _, vid_b = make_video(client, b)
    assert client.get(f"/api/files/{vid_b}/final.mp4", params={"token": tok}).status_code == 403


def test_duplicate_generation_blocked(client, user):
    h = user["headers"]
    _, idea, vid = make_video(client, user)
    assert client.post(f"/api/ideas/{idea}/produce", headers=h, json={}).status_code == 409
    r = client.post(f"/api/ideas/{idea}/produce", headers=h, json={"regenerate": True})
    assert r.status_code == 200
    # 生成中に再度押しても重複しない
    assert client.post(f"/api/ideas/{idea}/produce", headers=h, json={"regenerate": True}).status_code == 409
    while jobs.run_one():
        pass


def test_viewer_cannot_approve(client, user):
    _, _, vid = make_video(client, user)
    viewer = signup(client, "閲覧者の組織")
    with db.tx() as conn:
        db.insert(conn, "organization_members", {"organization_id": user["org_id"], "user_id":
                  db.row(conn, "SELECT id FROM users WHERE email=:e", e=viewer["email"])["id"], "role": "viewer"})
    hv = {**viewer["headers"], "X-Org-Id": user["org_id"]}
    assert client.get(f"/api/videos/{vid}", headers=hv).status_code == 200
    assert client.post(f"/api/videos/{vid}/approve", headers=hv, json={"checklist": ALL_CHECKS}).status_code == 403


def test_quality_failed_cannot_be_approved(client, user):
    _, _, vid = make_video(client, user)
    with db.tx() as conn:
        db.update(conn, "videos", {"id": vid}, {"status": "quality_failed"})
    r = client.post(f"/api/videos/{vid}/approve", headers=user["headers"], json={"checklist": ALL_CHECKS})
    assert r.status_code == 409


def test_rejecting_cancels_scheduled_posts(client, user):
    h = user["headers"]
    _, _, vid = make_video(client, user)
    client.post(f"/api/videos/{vid}/approve", headers=h, json={"checklist": ALL_CHECKS})
    p = client.post("/api/posts", headers=h, json={"video_id": vid}).json()
    client.post(f"/api/videos/{vid}/reject", headers=h, json={"comment": "やり直し"})
    posts = [x for x in client.get("/api/posts", headers=h).json() if x["id"] == p["id"]]
    assert posts[0]["status"] == "canceled"
    assert client.post(f"/api/posts/{p['id']}/prepare", headers=h).status_code == 409


def test_upload_validation(client, user):
    h = user["headers"]
    bad = client.post("/api/assets", headers=h, files={"file": ("x.png", b"not an image", "image/png")},
                      data={"license_info": "自作", "commercial_use": "true", "source": "自社撮影"})
    assert bad.status_code == 415
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    ok = client.post("/api/assets", headers=h, files={"file": ("x.png", png, "image/png")},
                     data={"license_info": "自社撮影・商用可", "commercial_use": "true", "source": "自社撮影"})
    assert ok.status_code == 200 and ok.json()["commercial_use"] == 1


def test_audit_log_records_approval(client, user):
    h = user["headers"]
    _, _, vid = make_video(client, user)
    client.post(f"/api/videos/{vid}/approve", headers=h, json={"checklist": ALL_CHECKS})
    logs = client.get("/api/audit-logs", headers=h).json()
    assert any(l["action"] == "approve" and l["entity_id"] == vid for l in logs)
    assert json.loads(next(l["detail"] for l in logs if l["action"] == "approve"))["copyright"] is True
