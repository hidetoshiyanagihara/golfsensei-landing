"""実測データの集計。推測値（is_estimate=1）は成績の集計に含めない。"""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Any

from sqlalchemy.engine import Connection

from app import db

MIN_SAMPLES = 3


def _rate(a: float | None, b: float | None) -> float | None:
    if a is None or not b:
        return None
    return a / b


def per_video_metrics(conn: Connection, org_id: str) -> list[dict[str, Any]]:
    """公開確認済みの投稿ごとに、最新の実測値と派生指標を返す。"""
    posts = db.rows(conn, """
        SELECT p.id AS post_id, p.video_id, p.account_id, p.published_at, p.method,
               v.title, v.duration, v.production_cost, v.quality_score, v.is_mock,
               i.genre, i.hook, i.details
        FROM posts p JOIN videos v ON v.id = p.video_id JOIN content_ideas i ON i.id = v.idea_id
        WHERE p.organization_id = :o AND p.status = 'published'""", o=org_id)
    out = []
    for p in posts:
        m = db.row(conn, """SELECT * FROM analytics WHERE post_id=:p AND is_estimate=0
                            ORDER BY measured_at DESC LIMIT 1""", p=p["post_id"])
        rev = db.scalar(conn, "SELECT SUM(amount) FROM revenues WHERE video_id=:v AND status='confirmed'", v=p["video_id"])
        details = db.loads(p.pop("details"), {}) or {}
        row = {**p, "cta": details.get("cta"), "has_data": m is not None, "confirmed_revenue": float(rev or 0)}
        if m:
            views = m["views"]
            row.update({k: m[k] for k in ("views", "likes", "comments", "shares", "saves", "average_watch_time",
                                          "completion_rate", "followers_gained", "profile_visits", "link_clicks",
                                          "source", "measured_at")})
            row["save_rate"] = _rate(m["saves"], views)
            row["follow_rate"] = _rate(m["followers_gained"], views)
            row["engagement_rate"] = _rate(sum(x or 0 for x in (m["likes"], m["comments"], m["shares"], m["saves"])), views)
            row["watch_ratio"] = _rate(m["average_watch_time"], p["duration"])
            row["cost_per_1k_views"] = (p["production_cost"] / views * 1000) if views else None
        if p["published_at"]:
            try:
                row["post_hour"] = datetime.fromisoformat(p["published_at"]).hour
            except ValueError:
                row["post_hour"] = None
        out.append(row)
    return out


def _bucket_duration(d: float | None) -> str:
    if d is None:
        return "不明"
    if d < 20:
        return "20秒未満"
    if d < 40:
        return "20〜40秒"
    if d <= 60:
        return "40〜60秒"
    return "60秒超"


def _bucket_cost(c: float | None) -> str:
    c = c or 0
    if c == 0:
        return "0円"
    if c < 100:
        return "100円未満"
    if c < 500:
        return "100〜500円"
    return "500円以上"


def _bucket_hour(h: int | None) -> str:
    if h is None:
        return "不明"
    return f"{(h // 3) * 3:02d}〜{(h // 3) * 3 + 3:02d}時"


def _avg(vals: list[float | None]) -> float | None:
    xs = [v for v in vals if v is not None]
    return round(statistics.fmean(xs), 4) if xs else None


def group_stats(items: list[dict], key: str, keyfn=None) -> list[dict]:  # noqa: ANN001
    groups: dict[str, list[dict]] = {}
    for it in items:
        k = keyfn(it) if keyfn else (it.get(key) or "不明")
        groups.setdefault(str(k), []).append(it)
    res = []
    for k, g in groups.items():
        views = [x.get("views") for x in g]
        total_views = sum(v or 0 for v in views)
        total_cost = sum(x.get("production_cost") or 0 for x in g)
        res.append({
            "group": k, "n": len(g), "insufficient": len(g) < MIN_SAMPLES,
            "avg_views": _avg(views), "avg_watch_time": _avg([x.get("average_watch_time") for x in g]),
            "avg_completion_rate": _avg([x.get("completion_rate") for x in g]),
            "avg_save_rate": _avg([x.get("save_rate") for x in g]),
            "avg_follow_rate": _avg([x.get("follow_rate") for x in g]),
            "total_cost": round(total_cost, 1), "total_revenue": round(sum(x.get("confirmed_revenue") or 0 for x in g), 1),
            "cost_per_1k_views": round(total_cost / total_views * 1000, 1) if total_views else None,
        })
    return sorted(res, key=lambda r: (r["insufficient"], -(r["avg_views"] or 0)))


def summary(conn: Connection, org_id: str) -> dict[str, Any]:
    items = per_video_metrics(conn, org_id)
    measured = [i for i in items if i["has_data"]]
    dims = {
        "genre": group_stats(measured, "genre"),
        "title": group_stats(measured, "title"),
        "hook": group_stats(measured, "hook", lambda x: (x.get("hook") or "不明")[:24]),
        "duration": group_stats(measured, "duration", lambda x: _bucket_duration(x.get("duration"))),
        "post_hour": group_stats(measured, "post_hour", lambda x: _bucket_hour(x.get("post_hour"))),
        "cta": group_stats(measured, "cta", lambda x: (x.get("cta") or "なし")[:30]),
        "cost": group_stats(measured, "production_cost", lambda x: _bucket_cost(x.get("production_cost"))),
    }
    top: list[dict] = []
    if len(measured) >= MIN_SAMPLES:
        rates = [m["save_rate"] for m in measured if m.get("save_rate") is not None]
        med = statistics.median(rates) if rates else None
        if med is not None:
            top = sorted([m for m in measured if (m.get("save_rate") or 0) > med],
                         key=lambda m: -(m["save_rate"] or 0))[:5]
    return {
        "sample_size": len(measured), "published_without_data": len(items) - len(measured),
        "min_samples": MIN_SAMPLES, "videos": items, "by": dims,
        "top_performers": [{"title": t["title"], "save_rate": t["save_rate"], "views": t["views"],
                            "completion_rate": t.get("completion_rate")} for t in top],
        "top_by_save_rate": ({"title": top[0]["title"], "save_rate": top[0]["save_rate"]} if top else None),
        "note": "実測値（is_estimate=0）のみを集計。サンプル数が3未満のグループは傾向を判断しません。",
    }


def feedback_for_planning(conn: Connection, org_id: str, genre: str | None) -> str:
    """企画生成に渡す実績要約。実測データが足りなければ空文字（成功事例を捏造しない）。"""
    s = summary(conn, org_id)
    if s["sample_size"] < MIN_SAMPLES:
        return ""
    lines = [f"実測データ {s['sample_size']} 本の集計:"]
    for g in s["by"]["genre"]:
        if not g["insufficient"]:
            lines.append(f"- ジャンル {g['group']}: 平均再生 {g['avg_views']}, 保存率 {g['avg_save_rate']}, 完了率 {g['avg_completion_rate']}")
    for g in s["by"]["duration"]:
        if not g["insufficient"]:
            lines.append(f"- 尺 {g['group']}: 平均再生 {g['avg_views']}, 完了率 {g['avg_completion_rate']}")
    for t in s["top_performers"][:3]:
        lines.append(f"- 保存率上位: 「{t['title']}」 保存率 {t['save_rate']:.2%}")
    return "\n".join(lines) if len(lines) > 1 else ""
