"""FastAPI entrypoint.

    uvicorn app.main:app --reload --port 8000      (from backend/)
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .api.routes import router
from .db import repository as repo
from .db.database import init_db, new_session


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if config.auto_seed() and config.sample_csv_path().exists():
        session = new_session()
        try:
            if repo.count_transactions(session) == 0:
                from .ingestion.service import IngestionService
                from .ingestion.sources import CsvSource

                p = config.sample_csv_path()
                IngestionService(session).ingest(CsvSource(p.read_bytes(), p.name), replace=True, filename=p.name)
        finally:
            session.close()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Personal Finance AI", version="1.0.0", lifespan=lifespan,
                  description="Personalised financial intelligence and anomaly detection. Flags *potentially* suspicious activity; never confirms fraud.")
    # Local development only: the Vite dev server runs on another port.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])
    app.include_router(router)

    dist = config.frontend_dist()
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            f = dist / full_path
            return FileResponse(f if f.is_file() else dist / "index.html")

    return app


app = create_app()
