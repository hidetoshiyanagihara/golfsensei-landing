"""非同期ジョブ処理。

- ジョブは ai_generation_jobs テーブルに保存（再起動しても状態が残る）
- 1ワーカーで順番に処理（API費用の急増と同時実行の事故を防ぐ）
- 再試行は「一時的なエラー」かつ max_attempts 未満のときだけ。予算超過・未接続・入力不備は再試行しない
"""
from __future__ import annotations

import asyncio
import logging
import threading
import traceback
from typing import Callable

from app import budget, config, db
from app.providers.base import NotConnected, ProviderError

log = logging.getLogger("factory.jobs")

HANDLERS: dict[str, Callable[[dict], None]] = {}


def handler(job_type: str):  # noqa: ANN201
    def deco(fn: Callable[[dict], None]) -> Callable[[dict], None]:
        HANDLERS[job_type] = fn
        return fn
    return deco


def enqueue(conn, org_id: str, job_type: str, target_id: str, provider: str | None = None,  # noqa: ANN001
            payload: dict | None = None) -> str:
    job_id = db.new_id()
    db.insert(conn, "ai_generation_jobs", {
        "id": job_id, "organization_id": org_id, "job_type": job_type, "target_id": target_id,
        "provider": provider, "status": "queued", "attempts": 0, "max_attempts": config.settings.job_max_attempts,
        "payload": payload or {}, "created_at": db.now(),
    })
    return job_id


def _fail_target(job: dict, status: str, message: str) -> None:
    if job["job_type"] == "produce_video":
        with db.tx() as conn:
            db.update(conn, "videos", {"id": job["target_id"]},
                      {"status": status, "error_message": message, "current_step": "停止", "updated_at": db.now()})
            if status in ("error", "budget_stopped"):
                db.notify(conn, job["organization_id"], "error", f"動画生成が停止しました：{message}")


def run_one() -> bool:
    """キューから1件取り出して実行。実行したら True。"""
    with db.tx() as conn:
        job = db.row(conn, "SELECT * FROM ai_generation_jobs WHERE status='queued' ORDER BY created_at LIMIT 1")
        if not job:
            return False
        claimed = db.execute(conn, "UPDATE ai_generation_jobs SET status='running', attempts=attempts+1, started_at=:t "
                                   "WHERE id=:id AND status='queued'", t=db.now(), id=job["id"])
        if not claimed:
            return True
        job["attempts"] += 1
    fn = HANDLERS.get(job["job_type"])
    try:
        if fn is None:
            raise NotConnected(f"未対応のジョブ種別: {job['job_type']}")
        fn(job)
    except budget.BudgetExceeded as exc:
        _finish(job, "budget_stopped", str(exc))
        _fail_target(job, "budget_stopped", str(exc))
    except (NotConnected, budget.PricingUnknown) as exc:
        _finish(job, "failed", str(exc))
        _fail_target(job, "error", str(exc))
    except Exception as exc:  # noqa: BLE001
        retryable = isinstance(exc, ProviderError) and exc.retryable
        msg = str(exc) or exc.__class__.__name__
        log.error("job %s failed (attempt %s): %s\n%s", job["id"], job["attempts"], msg, traceback.format_exc())
        if retryable and job["attempts"] < job["max_attempts"]:
            _finish(job, "queued", f"再試行待ち（{job['attempts']}/{job['max_attempts']}回目失敗）: {msg}")
            _fail_target(job, "regen_pending", f"一時エラーのため再試行します（{job['attempts']}/{job['max_attempts']}）: {msg}")
        else:
            reason = msg if not retryable else f"再試行上限（{job['max_attempts']}回）に達しました: {msg}"
            _finish(job, "failed", reason)
            _fail_target(job, "error", reason)
    else:
        _finish(job, "completed", None)
    return True


def _finish(job: dict, status: str, message: str | None) -> None:
    with db.tx() as conn:
        db.update(conn, "ai_generation_jobs", {"id": job["id"]}, {
            "status": status, "error_message": message,
            "completed_at": db.now() if status in ("completed", "failed", "budget_stopped") else None,
        })


def recover_stale() -> None:
    """前回起動時に実行中のまま落ちたジョブを、試行回数を消費した状態でキューに戻す。"""
    with db.tx() as conn:
        db.execute(conn, "UPDATE ai_generation_jobs SET status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END, "
                         "error_message = '前回の実行が中断されました' WHERE status='running'")


class Worker:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._task: asyncio.Task | None = None

    async def loop(self) -> None:
        while not self._stop.is_set():
            try:
                worked = await asyncio.to_thread(run_one)
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
                worked = False
            if not worked:
                await asyncio.sleep(1.0)

    def start(self) -> None:
        recover_stale()
        self._task = asyncio.get_event_loop().create_task(self.loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await asyncio.wait([self._task], timeout=5)


@handler("produce_video")
def _produce(job: dict) -> None:
    from app.pipeline.produce import produce_video
    produce_video(job["target_id"])
