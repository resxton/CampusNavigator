from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_admin, get_db
from app.models import Floor, Object, ObjectType, Plan, Structure
from app.schemas.admin import ObjectCreate, ObjectOut, ObjectTypeOut, ObjectUpdate
from app.services.structure_revision import bump_for_plan

router = APIRouter(prefix="/admin", tags=["admin-objects"], dependencies=[Depends(get_current_admin)])


def _name_key(name: str) -> str:
    """Как в «Проверке данных»: без учёта регистра и пробелов по краям."""
    return (name or "").strip().casefold()


def _ensure_name_free(db: Session, plan_id: int, name: str, exclude_id: int | None = None) -> None:
    """
    409 object_name_taken, если в СТРУКТУРЕ плана уже есть помещение с таким названием (на любом этаже): поиск по такому
    названию станет неоднозначным. Клиент может подтвердить дубль (allow_duplicate=true): например, «Туалет-1-м» на
    разных этажах повторяется намеренно.
    """
    key = _name_key(name)
    if not key:
        return
    structure_id = (
        db.query(Floor.structure_id).join(Plan, Plan.floor_id == Floor.id).filter(Plan.id == plan_id).scalar()
    )
    rows = (
        db.query(Object.id, Object.name, Floor.name, Structure.name)
        .join(Plan, Plan.id == Object.plan_id)
        .join(Floor, Floor.id == Plan.floor_id)
        .join(Structure, Structure.id == Floor.structure_id)
        .filter(Floor.structure_id == structure_id)
        .all()
    )
    taken = [r for r in rows if r[0] != exclude_id and _name_key(r[1]) == key]
    if taken:
        raise HTTPException(status_code=409, detail={
            "code": "object_name_taken",
            "message": f"Помещение «{name.strip()}» уже есть в этой структуре",
            "existing": [{"id": r[0], "floor_name": r[2], "structure_name": r[3]} for r in taken],
        })


@router.get("/floors/{floor_id}/objects", response_model=list[ObjectOut])
def list_objects_by_floor(floor_id: int, db: Session = Depends(get_db)):
    plan = db.query(Plan).filter(Plan.floor_id == floor_id).one_or_none()
    if not plan:
        return []

    objects = (
        db.query(Object)
        .filter(Object.plan_id == plan.id)
        .options(joinedload(Object.object_type))
        .order_by(Object.object_type_id, Object.name)
        .all()
    )
    # Pydantic can read relationships because of Config(from_attributes=True)
    return objects


@router.post("/objects", response_model=ObjectOut, status_code=status.HTTP_201_CREATED)
def create_object(payload: ObjectCreate, db: Session = Depends(get_db)):
    plan = db.query(Plan).filter(Plan.id == payload.plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    object_type = db.query(ObjectType).filter(ObjectType.id == payload.object_type_id).one_or_none()
    if not object_type:
        raise HTTPException(status_code=404, detail="Object type not found")

    if not payload.allow_duplicate:
        _ensure_name_free(db, payload.plan_id, payload.name)

    obj = Object(
        plan_id=payload.plan_id,
        object_type_id=payload.object_type_id,
        name=payload.name,
        description=payload.description,
    )
    db.add(obj)
    bump_for_plan(db, payload.plan_id)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail="Object already exists") from e
    obj = (
        db.query(Object)
        .options(joinedload(Object.object_type))
        .filter(Object.id == obj.id)
        .one()
    )
    return obj


@router.patch("/objects/{object_id}", response_model=ObjectOut)
def update_object(object_id: int, payload: ObjectUpdate, db: Session = Depends(get_db)):
    obj = db.query(Object).filter(Object.id == object_id).one_or_none()
    if not obj:
        raise HTTPException(status_code=404, detail="Object not found")

    object_type = db.query(ObjectType).filter(ObjectType.id == payload.object_type_id).one_or_none()
    if not object_type:
        raise HTTPException(status_code=404, detail="Object type not found")

    # Проверяем только смену названия: правка описания у уже продублированного помещения не должна упираться в 409
    if not payload.allow_duplicate and _name_key(payload.name) != _name_key(obj.name):
        _ensure_name_free(db, obj.plan_id, payload.name, exclude_id=obj.id)

    obj.object_type_id = payload.object_type_id
    obj.name = payload.name
    obj.description = payload.description
    bump_for_plan(db, obj.plan_id)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail="Object update conflict") from e
    obj = (
        db.query(Object)
        .options(joinedload(Object.object_type))
        .filter(Object.id == obj.id)
        .one()
    )
    return obj


@router.delete("/objects/{object_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_object(object_id: int, db: Session = Depends(get_db)):
    obj = db.query(Object).filter(Object.id == object_id).one_or_none()
    if not obj:
        raise HTTPException(status_code=404, detail="Object not found")
    bump_for_plan(db, obj.plan_id)
    db.delete(obj)
    db.commit()
    return None

