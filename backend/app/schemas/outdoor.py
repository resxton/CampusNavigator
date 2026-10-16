"""Schemas for /admin/outdoor-links (пешеходные уличные переходы между выходами)."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class OutdoorLinkNodeOut(BaseModel):
    node_id: int
    node_name: Optional[str] = None
    plan_id: int
    structure_id: int
    structure_name: str
    building_name: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    exit_zone: str = "outside"


class OutdoorLinkOut(BaseModel):
    id: int
    from_node: OutdoorLinkNodeOut
    to_node: OutdoorLinkNodeOut
    distance_m: float
    duration_s: Optional[float] = None
    # Прямая по GPS (Haversine) — для сравнения с пешеходным расстоянием
    straight_distance_m: Optional[float] = None
    source: str
    blocked: bool
    has_path: bool
    # Точки пути [{lat, lon}] от from_node к to_node (для схемы в редакторе); None — пути нет (ручная ссылка)
    path: Optional[list[dict]] = None
    updated_at: Optional[datetime] = None
    # Класс пары ('outside' | 'inside') и «нужно задать вручную»: внутренняя пара, у которой нет
    # ручного значения (ORS для внутренних неверен)
    zone: str = "outside"
    needs_manual: bool = False


class OutdoorPairOut(BaseModel):
    """Допустимая пара выходов (в т.ч. без ссылки): что уже заполнено и что осталось."""
    from_node: OutdoorLinkNodeOut
    to_node: OutdoorLinkNodeOut
    zone: str
    straight_distance_m: Optional[float] = None
    link_id: Optional[int] = None
    distance_m: Optional[float] = None
    duration_s: Optional[float] = None
    source: Optional[str] = None
    blocked: Optional[bool] = None
    needs_manual: bool = False


class OutdoorLinkCreate(BaseModel):
    from_node_id: int
    to_node_id: int
    distance_m: float = Field(gt=0)
    duration_s: Optional[float] = Field(default=None, ge=0)
    blocked: Optional[bool] = None


class OutdoorRecomputeIn(BaseModel):
    force: bool = False
    # Ограничить заданными парами id узлов; не задано — все пары выходов с GPS
    pairs: Optional[list[tuple[int, int]]] = None


class OutdoorRecomputeError(BaseModel):
    from_node_id: int
    to_node_id: int
    error: str


class OutdoorRecomputeOut(BaseModel):
    computed: int
    skipped: int
    manual_only: int = 0   # внутренние пары: ORS не вызывался, только вручную
    errors: list[OutdoorRecomputeError]


class OutdoorLinkUpdate(BaseModel):
    distance_m: Optional[float] = Field(default=None, gt=0)
    blocked: Optional[bool] = None
