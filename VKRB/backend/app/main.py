from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.db.migrate import run_migrations

# Импорт моделей регистрирует таблицы в metadata
import app.models  # noqa: F401

from app.api.admin.locations import router as locations_router
from app.api.admin.location_deletion import router as location_deletion_router
from app.api.admin.objects import router as objects_router
from app.api.admin.object_types import router as object_types_router
from app.api.admin.plans import router as plans_router
from app.api.admin.media import router as media_router
from app.api.admin.graph import router as graph_router
from app.api.admin.shafts import router as shafts_router
from app.api.admin.outdoor_links import router as outdoor_links_router
from app.api.admin.validation import router as validation_router
from app.api.auth import router as auth_router
from app.api.mobile import router as mobile_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.validate_security()
    run_migrations()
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
app.include_router(location_deletion_router)
app.include_router(objects_router)
app.include_router(object_types_router)
app.include_router(plans_router)
app.include_router(media_router)
app.include_router(graph_router)
app.include_router(shafts_router)
app.include_router(outdoor_links_router)
app.include_router(validation_router)
app.include_router(auth_router)
app.include_router(mobile_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
