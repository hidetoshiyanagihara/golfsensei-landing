"""予算・再試行上限・キャッシュのテスト。"""
from __future__ import annotations

import pytest

from app import budget, db, jobs
from app.providers.base import ProviderError
from tests.conftest import signup


def test_paid_call_stops_when_monthly_budget_exceeded(client):
    u = signup(client, "予算テスト")
    client.patch("/api/settings", headers=u["headers"], json={"monthly_budget_jpy": 100})
    with budget.paid_call(u["org_id"], "test", "op", 60) as rec:
        rec.set_actual(60)
    with pytest.raises(budget.BudgetExceeded):
        with budget.paid_call(u["org_id"], "test", "op", 50):
            raise AssertionError("予算超過なのに呼ばれてはいけない")
    st = client.get("/api/settings", headers=u["headers"]).json()["budget"]
    assert st["spent_jpy"] == 60 and st["remaining_jpy"] == 40
    notes = client.get("/api/notifications", headers=u["headers"]).json()
    assert any("月間予算を超える" in n["message"] for n in notes)


def test_failed_call_is_not_charged_unless_provider_charged(client):
    u = signup(client, "失敗課金テスト")
    with pytest.raises(ProviderError):
        with budget.paid_call(u["org_id"], "test", "op", 30):
            raise ProviderError("boom")
    with db.tx() as conn:
        r = db.row(conn, "SELECT status, cost FROM api_usage WHERE organization_id=:o", o=u["org_id"])
    assert r["status"] == "failed" and r["cost"] == 0


def test_job_budget_stop_does_not_retry(client, monkeypatch):
    u = signup(client, "予算停止ジョブ")
    h = u["headers"]
    client.patch("/api/settings", headers=h, json={"monthly_budget_jpy": 1000, "per_video_budget_jpy": 1000})
    from app.pipeline import produce

    acc = client.post("/api/accounts", headers=h, json={"account_name": "A", "username": "a"}).json()["id"]
    idea = client.post("/api/ideas/generate", headers=h, json={"account_id": acc, "count": 1}).json()["created"][0]["id"]
    client.patch(f"/api/ideas/{idea}", headers=h, json={"status": "adopted"})
    client.post(f"/api/ideas/{idea}/script", headers=h)
    vid = client.post(f"/api/ideas/{idea}/produce", headers=h, json={}).json()["video_id"]
    # 登録後に他の支出で予算が埋まった想定
    client.post("/api/finance/expenses", headers=h, json={"expense_type": "server", "amount": 990})
    monkeypatch.setattr(produce, "estimate_video_cost", lambda script, n: {"total_jpy": 50.0, "lines": []})
    assert jobs.run_one()
    v = client.get(f"/api/videos/{vid}", headers=h).json()
    assert v["status"] == "budget_stopped" and "月間予算" in v["error_message"]
    assert v["job"]["attempts"] == 1 and v["job"]["status"] == "budget_stopped"
    assert jobs.run_one() is False  # キューに戻っていない


def test_produce_rejected_when_estimate_exceeds_per_video_budget(client, monkeypatch):
    u = signup(client, "1本予算")
    h = u["headers"]
    client.patch("/api/settings", headers=h, json={"per_video_budget_jpy": 10})
    from app.routers import ideas as ideas_router

    monkeypatch.setattr(ideas_router, "estimate_video_cost", lambda script, n: {"total_jpy": 500.0, "lines": []})
    idea = client.post("/api/ideas/generate", headers=h, json={"count": 1}).json()["created"][0]["id"]
    client.patch(f"/api/ideas/{idea}", headers=h, json={"status": "adopted"})
    client.post(f"/api/ideas/{idea}/script", headers=h)
    r = client.post(f"/api/ideas/{idea}/produce", headers=h, json={})
    assert r.status_code == 402 and "1動画あたり" in r.json()["detail"]


def test_daily_generation_limit(client):
    u = signup(client, "日次上限")
    h = u["headers"]
    client.patch("/api/settings", headers=h, json={"daily_generation_limit": 0})
    idea = client.post("/api/ideas/generate", headers=h, json={"count": 1}).json()["created"][0]["id"]
    client.patch(f"/api/ideas/{idea}", headers=h, json={"status": "adopted"})
    client.post(f"/api/ideas/{idea}/script", headers=h)
    assert client.post(f"/api/ideas/{idea}/produce", headers=h, json={}).status_code == 429


def test_retry_is_capped(client):
    u = signup(client, "再試行")
    calls = {"n": 0}

    @jobs.handler("flaky_test")
    def _flaky(job):
        calls["n"] += 1
        raise ProviderError("一時的な障害", retryable=True)

    with db.tx() as conn:
        jid = jobs.enqueue(conn, u["org_id"], "flaky_test", "x")
    for _ in range(10):
        jobs.run_one()
    with db.tx() as conn:
        j = db.row(conn, "SELECT * FROM ai_generation_jobs WHERE id=:i", i=jid)
    assert calls["n"] == 3 and j["status"] == "failed" and j["attempts"] == 3
    assert "再試行上限" in j["error_message"]


def test_non_retryable_error_fails_immediately(client):
    u = signup(client, "即失敗")

    @jobs.handler("bad_input_test")
    def _bad(job):
        raise ProviderError("入力が不正", retryable=False)

    with db.tx() as conn:
        jid = jobs.enqueue(conn, u["org_id"], "bad_input_test", "x")
    jobs.run_one()
    with db.tx() as conn:
        j = db.row(conn, "SELECT * FROM ai_generation_jobs WHERE id=:i", i=jid)
    assert j["status"] == "failed" and j["attempts"] == 1


def test_tts_cache_reused_on_regeneration(client):
    from tests.conftest import make_video
    u = signup(client, "キャッシュ")
    h = u["headers"]
    _, idea, _ = make_video(client, u)
    client.post(f"/api/ideas/{idea}/produce", headers=h, json={"regenerate": True})
    while jobs.run_one():
        pass
    with db.tx() as conn:
        hits = db.scalar(conn, "SELECT COUNT(*) FROM api_usage WHERE organization_id=:o AND operation='tts' AND cache_hit=1", o=u["org_id"])
    assert hits >= 3
