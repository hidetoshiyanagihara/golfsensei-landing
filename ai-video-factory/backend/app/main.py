"""AI VIDEO FACTORY API サーバー。

起動: uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import config, db
from app.jobs import Worker
from app.routers import accounts, analytics, auth, finance, ideas, posts, system, videos

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("factory")

worker = Worker()


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    db.init_db()
    log.info("AI VIDEO FACTORY 起動: mode=%s db=%s", config.settings.app_mode,
             config.settings.database_url.split("@")[-1])
    if config.settings.run_worker:
        worker.start()
    yield
    if config.settings.run_worker:
        await worker.stop()


app = FastAPI(title="AI VIDEO FACTORY API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.settings.cors_origins, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["Authorization", "Content-Type", "X-Org-Id"])


@app.middleware("http")
async def security_headers(request: Request, call_next):  # noqa: ANN001, ANN201
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "サーバー内部エラーが発生しました（ログを確認してください）"})


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "mode": config.settings.app_mode}


for r in (auth.router, accounts.router, ideas.router, videos.router, posts.router, analytics.router,
          finance.router, system.router):
    app.include_router(r)
