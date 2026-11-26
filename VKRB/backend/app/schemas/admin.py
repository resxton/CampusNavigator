from typing import Optional

from pydantic import BaseModel, ConfigDict


class CampusCreate(BaseModel):
    name: str


class CampusUpdate(BaseModel):
    name: str


class CampusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    photo_url: Optional[str] = None


class BuildingCreate(BaseModel):
    campus_id: int
    name: str


class BuildingUpdate(BaseModel):
    name: str


class BuildingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    campus_id: int
    name: str
    photo_url: Optional[str] = None


class StructureCreate(BaseModel):
    building_id: int
    name: str


class StructureUpdate(BaseModel):
    name: str


class StructureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    building_id: int
    name: str
    photo_url: Optional[str] = None


class FloorCreate(BaseModel):
    structure_id: int
    name: str
    sort_order: int = 0
    # Числовой уровень этажа (-1 подвал, 2.1 антресоль); null — взять из названия
    level: Optional[float] = None


class FloorUpdate(BaseModel):
    name: Optional[str] = None
    # Явный null сбрасывает уровень; если поле не передано — не меняется
    level: Optional[float] = None


class FloorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    structure_id: int
    name: str
    sort_order: int
    level: Optional[float] = None
    plan_id: Optional[int] = None
    plan_photo_url: Optional[str] = None


class ObjectTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class ObjectCreate(BaseModel):
    plan_id: int
    object_type_id: int
    name: str
    description: Optional[str] = None
    # Название уже занято в структуре: по умолчанию 409 (object_name_taken); true — создать дубль осознанно
    allow_duplicate: bool = False


class ObjectUpdate(BaseModel):
    object_type_id: int
    name: str
    description: Optional[str] = None
    allow_duplicate: bool = False


class ObjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    plan_id: int
    object_type: ObjectTypeOut
    name: str
    description: Optional[str] = None

