"""同じ入力に対する生成結果のキャッシュ（同一プロンプトで二重課金しない）。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from app import db


def make_key(kind: str, *parts: Any) -> str:
    raw = json.dumps([kind, *parts], ensure_ascii=False, sort_keys=True, default=str)
    return f"{kind}:{hashlib.sha256(raw.encode()).hexdigest()}"


def get(key: str) -> Any | None:
    with db.tx() as conn:
        r = db.row(conn, "SELECT value FROM cache_entries WHERE key = :k", k=key)
    return db.loads(r["value"]) if r else None


def put(key: str, kind: str, value: Any) -> None:
    with db.tx() as conn:
        db.execute(conn, "DELETE FROM cache_entries WHERE key = :k", k=key)
        db.insert(conn, "cache_entries", {"key": key, "kind": kind, "value": value, "created_at": db.now()})
