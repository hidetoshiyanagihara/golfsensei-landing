from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="avf-test-"))
os.environ.update({
    "APP_MODE": "mock",
    "DATABASE_URL": f"sqlite:///{_TMP / 'test.db'}",
    "STORAGE_DIR": str(_TMP / "storage"),
    "RUN_WORKER": "false",
    "JWT_SECRET": "test-secret-test-secret-test-secret",
    "ALLOW_SIGNUP": "true",
    "FFMPEG_PRESET": "ultrafast",
})
for k in ("ANTHROPIC_API_KEY", "HF_API_KEY_ID", "HF_API_KEY_SECRET", "ELEVENLABS_API_KEY", "TIKTOK_CLIENT_KEY"):
    os.environ.pop(k, None)

from fastapi.testclient import TestClient  # noqa: E402

from app import config, db, security  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    security.limiter._hits.clear()
    yield


def signup(client, org: str = "組織") -> dict:
    import uuid
    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    r = client.post("/api/auth/signup", json={"email": email, "password": "password123", "organization_name": org})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    return {"headers": {"Authorization": f"Bearer {token}"}, "org_id": r.json()["organization_id"], "email": email}


@pytest.fixture
def user(client):
    return signup(client, "テスト組織")


def make_video(client, user, duration: int = 30) -> tuple[str, str, str]:
    """企画→台本→動画生成ジョブ実行まで行い (account_id, idea_id, video_id) を返す。"""
    from app import jobs

    h = user["headers"]
    acc = client.post("/api/accounts", headers=h, json={"account_name": "A", "username": "a"}).json()["id"]
    r = client.post("/api/ideas/generate", headers=h, json={"account_id": acc, "genre": "money", "duration_sec": duration, "count": 1})
    assert r.status_code == 200, r.text
    idea = r.json()["created"][0]["id"]
    assert client.patch(f"/api/ideas/{idea}", headers=h, json={"status": "adopted"}).status_code == 200
    assert client.post(f"/api/ideas/{idea}/script", headers=h).status_code == 200
    r = client.post(f"/api/ideas/{idea}/produce", headers=h, json={})
    assert r.status_code == 200, r.text
    vid = r.json()["video_id"]
    while jobs.run_one():
        pass
    return acc, idea, vid


ALL_CHECKS = {"copyright": True, "facts": True, "appropriate": True, "japanese": True, "ai_label": True}
