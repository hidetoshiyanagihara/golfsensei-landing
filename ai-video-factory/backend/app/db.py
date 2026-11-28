"""データベース層。

ローカルは SQLite、本番は Supabase(PostgreSQL) を想定（DATABASE_URL で切替）。
Supabase 用のスキーマと RLS は ../supabase/migrations/0001_init.sql にある。
アプリ側でも全クエリを organization_id で絞り込み、他組織のデータに触れないようにしている。
"""
from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS organizations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  plan TEXT NOT NULL DEFAULT 'internal',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS organization_members (
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  role TEXT NOT NULL DEFAULT 'editor',
  PRIMARY KEY (organization_id, user_id)
);
CREATE TABLE IF NOT EXISTS org_settings (
  organization_id TEXT PRIMARY KEY REFERENCES organizations(id),
  monthly_budget_jpy REAL NOT NULL,
  per_video_budget_jpy REAL NOT NULL,
  daily_generation_limit INTEGER NOT NULL,
  require_approval INTEGER NOT NULL DEFAULT 1,
  notify_email TEXT,
  notify_on_budget INTEGER NOT NULL DEFAULT 1,
  notify_on_error INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS social_accounts (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  platform TEXT NOT NULL DEFAULT 'tiktok',
  account_name TEXT NOT NULL,
  username TEXT NOT NULL,
  niche TEXT,
  target_audience TEXT,
  posting_frequency TEXT,
  account_url TEXT,
  monetization_status TEXT NOT NULL DEFAULT 'not_monetized',
  followers INTEGER,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS content_ideas (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  account_id TEXT REFERENCES social_accounts(id),
  title TEXT NOT NULL,
  concept TEXT,
  target_audience TEXT,
  hook TEXT,
  genre TEXT,
  structure TEXT,
  script TEXT,
  details TEXT,
  inputs TEXT,
  estimated_score REAL,
  score_breakdown TEXT,
  fingerprint TEXT NOT NULL,
  is_mock INTEGER NOT NULL DEFAULT 0,
  provider TEXT,
  status TEXT NOT NULL DEFAULT 'proposed',
  planned_post_date TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (organization_id, fingerprint)
);
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  idea_id TEXT NOT NULL REFERENCES content_ideas(id),
  account_id TEXT REFERENCES social_accounts(id),
  title TEXT NOT NULL,
  file_url TEXT,
  thumbnail_url TEXT,
  subtitle_url TEXT,
  duration REAL,
  resolution TEXT,
  production_cost REAL NOT NULL DEFAULT 0,
  estimated_cost REAL,
  quality_score REAL,
  quality_report TEXT,
  ai_label_required INTEGER NOT NULL DEFAULT 1,
  is_mock INTEGER NOT NULL DEFAULT 0,
  providers TEXT,
  status TEXT NOT NULL DEFAULT 'queued',
  progress INTEGER NOT NULL DEFAULT 0,
  current_step TEXT,
  error_message TEXT,
  attempt_no INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS video_scenes (
  id TEXT PRIMARY KEY,
  video_id TEXT NOT NULL REFERENCES videos(id),
  scene_number INTEGER NOT NULL,
  narration TEXT,
  subtitle TEXT,
  visual_direction TEXT,
  prompt TEXT,
  asset_url TEXT,
  audio_url TEXT,
  provider TEXT,
  duration REAL,
  status TEXT NOT NULL DEFAULT 'pending',
  error_message TEXT
);
CREATE TABLE IF NOT EXISTS assets (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  video_id TEXT,
  asset_type TEXT NOT NULL,
  file_url TEXT NOT NULL,
  source TEXT NOT NULL,
  license_info TEXT,
  commercial_use INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  video_id TEXT NOT NULL REFERENCES videos(id),
  approved_by TEXT REFERENCES users(id),
  status TEXT NOT NULL,
  comment TEXT,
  checklist TEXT,
  approved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  video_id TEXT NOT NULL REFERENCES videos(id),
  account_id TEXT REFERENCES social_accounts(id),
  scheduled_at TEXT,
  published_at TEXT,
  platform_post_id TEXT,
  post_url TEXT,
  caption TEXT,
  hashtags TEXT,
  method TEXT NOT NULL DEFAULT 'manual',
  publish_id TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  error_message TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  post_id TEXT NOT NULL REFERENCES posts(id),
  views INTEGER,
  likes INTEGER,
  comments INTEGER,
  shares INTEGER,
  saves INTEGER,
  average_watch_time REAL,
  completion_rate REAL,
  followers_gained INTEGER,
  profile_visits INTEGER,
  link_clicks INTEGER,
  is_estimate INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL,
  measured_at TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revenues (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  account_id TEXT,
  video_id TEXT,
  business_unit TEXT NOT NULL DEFAULT 'media',
  revenue_type TEXT NOT NULL,
  amount REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'estimated',
  source TEXT,
  note TEXT,
  recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS expenses (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  expense_type TEXT NOT NULL,
  amount REAL NOT NULL,
  related_video_id TEXT,
  note TEXT,
  recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_usage (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  video_id TEXT,
  provider TEXT NOT NULL,
  operation TEXT NOT NULL,
  units REAL,
  unit_type TEXT,
  estimated_cost REAL,
  cost REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  cache_hit INTEGER NOT NULL DEFAULT 0,
  duration_ms INTEGER,
  detail TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_generation_jobs (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  job_type TEXT NOT NULL,
  target_id TEXT,
  provider TEXT,
  status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  error_message TEXT,
  payload TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT
);
CREATE TABLE IF NOT EXISTS cache_entries (
  key TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  value TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_tokens (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  account_id TEXT REFERENCES social_accounts(id),
  provider TEXT NOT NULL,
  open_id TEXT,
  scope TEXT,
  access_token_enc TEXT NOT NULL,
  refresh_token_enc TEXT,
  expires_at TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_states (
  state TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL,
  account_id TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id),
  level TEXT NOT NULL,
  message TEXT NOT NULL,
  read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
  id TEXT PRIMARY KEY,
  organization_id TEXT,
  user_id TEXT,
  action TEXT NOT NULL,
  entity TEXT,
  entity_id TEXT,
  detail TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ideas_org ON content_ideas(organization_id);
CREATE INDEX IF NOT EXISTS idx_videos_org ON videos(organization_id);
CREATE INDEX IF NOT EXISTS idx_posts_org ON posts(organization_id);
CREATE INDEX IF NOT EXISTS idx_usage_org_created ON api_usage(organization_id, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON ai_generation_jobs(status);
"""

_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        url = config.settings.database_url
        kwargs: dict[str, Any] = {"future": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        _engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            @event.listens_for(_engine, "connect")
            def _pragma(dbapi_conn, _):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
    return _engine


def reset_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None


def init_db() -> None:
    engine = get_engine()
    if not engine.url.drivername.startswith("sqlite"):
        # PostgreSQL(Supabase) は supabase/migrations の SQL を適用して使う
        return
    with engine.begin() as conn:
        for stmt in SCHEMA.split(";"):
            if stmt.strip():
                conn.execute(text(stmt))


@contextmanager
def tx() -> Iterator[Connection]:
    with get_engine().begin() as conn:
        yield conn


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return str(uuid.uuid4())


def rows(conn: Connection, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in conn.execute(text(sql), params)]


def row(conn: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    r = conn.execute(text(sql), params).first()
    return dict(r._mapping) if r else None


def scalar(conn: Connection, sql: str, **params: Any) -> Any:
    return conn.execute(text(sql), params).scalar()


def execute(conn: Connection, sql: str, **params: Any) -> int:
    return conn.execute(text(sql), params).rowcount


def insert(conn: Connection, table: str, values: dict[str, Any]) -> dict[str, Any]:
    values = {k: _encode(v) for k, v in values.items()}
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    conn.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), values)
    return values


def update(conn: Connection, table: str, where: dict[str, Any], values: dict[str, Any]) -> int:
    if not values:
        return 0
    values = {k: _encode(v) for k, v in values.items()}
    sets = ", ".join(f"{k} = :v_{k}" for k in values)
    conds = " AND ".join(f"{k} = :w_{k}" for k in where)
    params = {f"v_{k}": v for k, v in values.items()} | {f"w_{k}": v for k, v in where.items()}
    res = conn.execute(text(f"UPDATE {table} SET {sets} WHERE {conds}"), params)
    return res.rowcount


def _encode(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, bool):
        return int(v)
    return v


def loads(v: Any, default: Any = None) -> Any:
    if v in (None, ""):
        return default
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def audit(conn: Connection, org_id: str | None, user_id: str | None, action: str,
          entity: str | None = None, entity_id: str | None = None, detail: Any = None) -> None:
    insert(conn, "audit_logs", {
        "id": new_id(), "organization_id": org_id, "user_id": user_id, "action": action,
        "entity": entity, "entity_id": entity_id, "detail": detail, "created_at": now(),
    })


def notify(conn: Connection, org_id: str, level: str, message: str) -> None:
    insert(conn, "notifications", {
        "id": new_id(), "organization_id": org_id, "level": level, "message": message,
        "read": 0, "created_at": now(),
    })
