import time
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.db.base import Base
from app.db.session import engine

# Импорт моделей регистрирует таблицы в metadata
import app.models  # noqa: F401

from app.api.admin.locations import router as locations_router
from app.api.admin.objects import router as objects_router
from app.api.admin.object_types import router as object_types_router
from app.api.admin.plans import router as plans_router
from app.api.admin.media import router as media_router
from app.api.admin.graph import router as graph_router
from app.api.auth import router as auth_router
from app.api.mobile import router as mobile_router


def ensure_schema():
    for _ in range(30):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            Base.metadata.create_all(bind=engine)
            # create_all only adds missing tables, not columns on ones that
            # already exist (no Alembic in this project) — patch those in by hand.
            with engine.connect() as conn:
                conn.execute(text(
                    'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT false'
                ))
                conn.execute(text(
                    "ALTER TABLE structure ADD COLUMN IF NOT EXISTS content_revision INTEGER NOT NULL DEFAULT 0"
                ))
                conn.commit()
            return
        except OperationalError:
            time.sleep(2)
    raise RuntimeError("Database is not ready")


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_schema()
    yield


app = FastAPI(title="VKRB Navigator - Admin API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(locations_router)
app.include_router(objects_router)
app.include_router(object_types_router)
app.include_router(plans_router)
app.include_router(media_router)
app.include_router(graph_router)
app.include_router(auth_router)
app.include_router(mobile_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
