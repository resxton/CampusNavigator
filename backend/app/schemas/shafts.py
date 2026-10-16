"""Schemas for /admin/shafts (vertical stairs/elevator connections)."""

from typing import Literal, Optional

from pydantic import BaseModel, field_validator

ShaftKind = Literal["stairs", "elevator"]


def _clean_name(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("name must not be empty")
    return v


class ShaftCreate(BaseModel):
    structure_id: int
    kind: ShaftKind
    name: str
    # Узлы, сразу привязываемые к шахте (должны быть той же структуры и kind == node_type)
    node_ids: list[int] = []

    _name = field_validator("name")(_clean_name)


class ShaftUpdate(BaseModel):
    name: str

    _name = field_validator("name")(_clean_name)


class ShaftNodeOut(BaseModel):
    node_id: int
    plan_id: int
    floor_id: int
    floor_name: str
    level: Optional[float] = None
    node_name: Optional[str] = None


class ShaftOut(BaseModel):
    id: int
    structure_id: int
    kind: str
    name: str
    nodes: list[ShaftNodeOut] = []
