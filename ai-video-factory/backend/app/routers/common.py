from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy.engine import Connection

from app import db

ALLOWED_TABLES = {"social_accounts", "content_ideas", "videos", "posts", "analytics", "revenues", "expenses", "assets"}


def owned(conn: Connection, table: str, id_: str, org_id: str) -> dict[str, Any]:
    """組織に属するレコードだけを返す。他組織のIDなら存在しないものとして 404。"""
    assert table in ALLOWED_TABLES
    r = db.row(conn, f"SELECT * FROM {table} WHERE id = :id AND organization_id = :o", id=id_, o=org_id)
    if not r:
        raise HTTPException(404, "見つかりません")
    return r


def decode(r: dict[str, Any] | None, *json_fields: str) -> dict[str, Any] | None:
    if r is None:
        return None
    for f in json_fields:
        if f in r:
            r[f] = db.loads(r[f], None)
    return r
