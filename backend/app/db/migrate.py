"""
Применение миграций Alembic при старте приложения.

- пустая БД                                   → `upgrade head` (baseline строит схему целиком);
- БД есть, alembic_version нет, но есть
  таблица structure (боевая БД до Alembic)   → подгонка старой схемы, `stamp 0001`, `upgrade head`;
- иначе                                       → `upgrade head` (no-op, если ревизия уже head).
"""
import logging
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError

from app.db.session import engine as default_engine

log = logging.getLogger(__name__)

BASELINE_REVISION = "0001"
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
# Произвольная константа для pg_advisory_lock: два процесса не мигрируют одновременно.
_LOCK_KEY = 74_001_001

# Таблицы, входящие в baseline; их отсутствие в «старой» БД автоматически не чиним.
BASELINE_TABLES = {
    "campus", "building", "structure", "floor", "plan", "object_type", "nav_node", "nav_edge",
    "object", "object_entry_node", "user", "schedule_class",
}


def _alembic_config(connection: Connection) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["connection"] = connection
    return cfg


def _wait_for_db(engine: Engine, attempts: int, delay: float) -> None:
    for _ in range(attempts):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError:
            time.sleep(delay)
    raise RuntimeError("Database is not ready")


def _reconcile_legacy_schema(conn: Connection, tables: set[str]) -> None:
    """
    Доводит БД, созданную до Alembic, до схемы baseline. Это ровно то, что раньше делал
    ensure_schema() (идемпотентные ADD COLUMN IF NOT EXISTS).
    """
    missing = BASELINE_TABLES - tables
    if missing:
        raise RuntimeError(
            f"Legacy database lacks tables {sorted(missing)}; cannot stamp baseline automatically. "
            "Restore a recent backup or create them manually (see backend/README.md)."
        )
    conn.execute(text('ALTER TABLE "user" ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT false'))
    conn.execute(text(
        "ALTER TABLE structure ADD COLUMN IF NOT EXISTS content_revision INTEGER NOT NULL DEFAULT 0"
    ))


def run_migrations(engine: Engine | None = None, *, attempts: int = 30, delay: float = 2.0) -> str:
    """
    Ждёт БД и доводит схему до head. Возвращает выполненное действие:
    "created" (пустая БД), "stamped" (боевая БД поставлена на baseline и обновлена), "upgraded".
    """
    engine = engine or default_engine
    _wait_for_db(engine, attempts, delay)

    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK_KEY})
        try:
            conn.commit()  # закрыть неявную транзакцию SELECT; блокировка — сессионная
            tables = set(inspect(conn).get_table_names())
            cfg = _alembic_config(conn)
            if "alembic_version" in tables:
                action = "upgraded"
            elif "structure" in tables:
                _reconcile_legacy_schema(conn, tables)
                command.stamp(cfg, BASELINE_REVISION)
                action = "stamped"
            else:
                action = "created"
            command.upgrade(cfg, "head")
            conn.commit()
        finally:
            conn.rollback()
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
            conn.commit()
    log.info("migrations: %s", action)
    return action
