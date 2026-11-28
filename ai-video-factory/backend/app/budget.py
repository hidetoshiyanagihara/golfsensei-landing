"""予算管理：見積もり → 予算確認・予約 → 実費の記録。

有料APIは必ず `paid_call()` を通して呼ぶ。
- 呼ぶ前に見積額を「予約」として記録し、月間予算・1動画予算を超えるなら呼ばずに停止する
- 呼び出し後に実費で確定する（失敗時は 0 円、または課金された額）
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy.engine import Connection

from app import config, db


class BudgetExceeded(Exception):
    """予算超過。再試行しても解決しないので、ジョブは即停止する。"""


class PricingUnknown(Exception):
    """料金が未設定のため、本番課金を伴う処理を止めた。"""


def month_start(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


def day_start(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


def get_org_settings(conn: Connection, org_id: str) -> dict[str, Any]:
    s = db.row(conn, "SELECT * FROM org_settings WHERE organization_id = :o", o=org_id)
    if s:
        return s
    s = {
        "organization_id": org_id,
        "monthly_budget_jpy": config.settings.default_monthly_budget_jpy,
        "per_video_budget_jpy": config.settings.default_per_video_budget_jpy,
        "daily_generation_limit": config.settings.default_daily_generation_limit,
        "require_approval": 1,
        "notify_email": None,
        "notify_on_budget": 1,
        "notify_on_error": 1,
        "updated_at": db.now(),
    }
    db.insert(conn, "org_settings", s)
    return s


def usd_to_jpy(usd: float) -> float:
    return round(usd * config.settings.usd_jpy, 2)


def month_spent(conn: Connection, org_id: str) -> dict[str, float]:
    start = month_start()
    api_actual = db.scalar(conn, "SELECT COALESCE(SUM(cost),0) FROM api_usage WHERE organization_id=:o AND created_at>=:s AND status IN ('success','failed_charged')",
                           o=org_id, s=start) or 0
    reserved = db.scalar(conn, "SELECT COALESCE(SUM(estimated_cost),0) FROM api_usage WHERE organization_id=:o AND created_at>=:s AND status='reserved'",
                         o=org_id, s=start) or 0
    expenses = db.scalar(conn, "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE organization_id=:o AND recorded_at>=:s",
                         o=org_id, s=start) or 0
    return {"api": float(api_actual), "reserved": float(reserved), "expenses": float(expenses),
            "total": float(api_actual) + float(reserved) + float(expenses)}


def video_spent(conn: Connection, video_id: str) -> float:
    v = db.scalar(conn, "SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN estimated_cost ELSE cost END),0) FROM api_usage WHERE video_id=:v AND status IN ('success','failed_charged','reserved')",
                  v=video_id)
    return float(v or 0)


def budget_status(conn: Connection, org_id: str) -> dict[str, Any]:
    s = get_org_settings(conn, org_id)
    spent = month_spent(conn, org_id)
    limit = float(s["monthly_budget_jpy"])
    remaining = limit - spent["total"]
    return {
        "monthly_budget_jpy": limit,
        "spent_jpy": round(spent["total"], 2),
        "api_jpy": round(spent["api"], 2),
        "reserved_jpy": round(spent["reserved"], 2),
        "expenses_jpy": round(spent["expenses"], 2),
        "remaining_jpy": round(remaining, 2),
        "usage_ratio": round(spent["total"] / limit, 4) if limit > 0 else None,
        "per_video_budget_jpy": float(s["per_video_budget_jpy"]),
        "daily_generation_limit": int(s["daily_generation_limit"]),
        "generations_today": int(db.scalar(conn, "SELECT COUNT(*) FROM videos WHERE organization_id=:o AND created_at>=:d",
                                           o=org_id, d=day_start()) or 0),
        "stopped": remaining <= 0,
        "usd_jpy": config.settings.usd_jpy,
    }


def _notify_now(org_id: str, level: str, message: str) -> None:
    """呼び出し元のトランザクションが例外でロールバックされても通知が残るよう、別トランザクションで書く。"""
    with db.tx() as c2:
        db.notify(c2, org_id, level, message)


def ensure_can_spend(conn: Connection, org_id: str, estimate_jpy: float, video_id: str | None = None) -> None:
    st = budget_status(conn, org_id)
    if estimate_jpy <= 0:
        return
    if st["spent_jpy"] + estimate_jpy > st["monthly_budget_jpy"]:
        msg = (f"月間予算を超えるため停止しました（使用済み {st['spent_jpy']:.0f}円 + 見積 {estimate_jpy:.0f}円 > "
               f"上限 {st['monthly_budget_jpy']:.0f}円）")
        _notify_now(org_id, "error", msg)
        raise BudgetExceeded(msg)
    if video_id:
        spent_v = video_spent(conn, video_id)
        if spent_v + estimate_jpy > st["per_video_budget_jpy"]:
            msg = (f"1動画あたりの予算を超えるため停止しました（この動画 {spent_v:.0f}円 + 見積 {estimate_jpy:.0f}円 > "
                   f"上限 {st['per_video_budget_jpy']:.0f}円）")
            _notify_now(org_id, "error", msg)
            raise BudgetExceeded(msg)
    if st["usage_ratio"] is not None and (st["spent_jpy"] + estimate_jpy) / st["monthly_budget_jpy"] >= 0.8:
        recent = db.scalar(conn, "SELECT COUNT(*) FROM notifications WHERE organization_id=:o AND message LIKE :pat AND created_at>=:s",
                           o=org_id, s=day_start(), pat="予算の80%")
        if not recent:
            _notify_now(org_id, "warning", "予算の80%を超えました。生成の優先度を見直してください。")


class UsageRecorder:
    def __init__(self, usage_id: str) -> None:
        self.usage_id = usage_id
        self.cost_jpy: float | None = None
        self.units: float | None = None
        self.detail: dict[str, Any] = {}
        self.cache_hit = False

    def set_actual(self, cost_jpy: float, units: float | None = None, **detail: Any) -> None:
        self.cost_jpy = round(cost_jpy, 4)
        self.units = units
        self.detail.update(detail)


@contextmanager
def paid_call(org_id: str, provider: str, operation: str, estimate_jpy: float,
              video_id: str | None = None, unit_type: str | None = None) -> Iterator[UsageRecorder]:
    """有料（または無料）API呼び出しを記録する。見積が予算を超えるなら BudgetExceeded。"""
    usage_id = db.new_id()
    with db.tx() as conn:
        ensure_can_spend(conn, org_id, estimate_jpy, video_id)
        db.insert(conn, "api_usage", {
            "id": usage_id, "organization_id": org_id, "video_id": video_id, "provider": provider,
            "operation": operation, "unit_type": unit_type, "estimated_cost": round(estimate_jpy, 4),
            "cost": 0, "status": "reserved", "created_at": db.now(),
        })
    rec = UsageRecorder(usage_id)
    t0 = time.monotonic()
    try:
        yield rec
    except Exception as exc:
        with db.tx() as conn:
            charged = rec.cost_jpy or 0
            db.update(conn, "api_usage", {"id": usage_id}, {
                "status": "failed_charged" if charged > 0 else "failed", "cost": charged,
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "detail": {"error": str(exc)[:500], **rec.detail},
            })
        raise
    with db.tx() as conn:
        db.update(conn, "api_usage", {"id": usage_id}, {
            "status": "success", "cost": rec.cost_jpy if rec.cost_jpy is not None else estimate_jpy,
            "units": rec.units, "cache_hit": rec.cache_hit,
            "duration_ms": int((time.monotonic() - t0) * 1000), "detail": rec.detail or None,
        })
        if video_id:
            total = db.scalar(conn, "SELECT COALESCE(SUM(cost),0) FROM api_usage WHERE video_id=:v AND status IN ('success','failed_charged')",
                              v=video_id)
            db.update(conn, "videos", {"id": video_id}, {"production_cost": round(float(total or 0), 2)})
