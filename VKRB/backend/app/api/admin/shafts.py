"""
Admin endpoints for shafts — vertical stairs/elevator connections between floors.

GET    /admin/shafts?structure_id=  — shafts of a structure with their nodes
POST   /admin/shafts                — create a shaft (optionally attaching nodes)
PATCH  /admin/shafts/{id}           — rename
DELETE /admin/shafts/{id}           — delete; its nodes keep existing with shaft_id = NULL

Nodes are attached to a shaft through PUT /admin/plans/{id}/graph (NavNodeIn.shaft_id) or
via node_ids on creation. Every change bumps Structure.content_revision (offline export).
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_db
from app.models import Floor, NavNode, Plan, Shaft, Structure
from app.schemas.shafts import ShaftCreate, ShaftNodeOut, ShaftOut, ShaftUpdate
from app.services.structure_revision import bump_structure_revision

router = APIRouter(prefix="/admin", tags=["admin-shafts"], dependencies=[Depends(get_current_admin)])


def _shafts_out(db: Session, shafts: list[Shaft]) -> list[ShaftOut]:
    if not shafts:
        return []
    rows = (
        db.query(NavNode, Floor)
        .join(Plan, NavNode.plan_id == Plan.id)
        .join(Floor, Plan.floor_id == Floor.id)
        .filter(NavNode.shaft_id.in_([s.id for s in shafts]))
        .order_by(NavNode.id)
        .all()
    )
    by_shaft: dict[int, list[ShaftNodeOut]] = {}
    for node, floor in rows:
        by_shaft.setdefault(node.shaft_id, []).append(ShaftNodeOut(
            node_id=node.id, plan_id=node.plan_id, floor_id=floor.id, floor_name=floor.name,
            level=floor.level, node_name=node.name,
        ))
    return [
        ShaftOut(id=s.id, structure_id=s.structure_id, kind=s.kind, name=s.name, nodes=by_shaft.get(s.id, []))
        for s in shafts
    ]


def _get_shaft(db: Session, shaft_id: int) -> Shaft:
    shaft = db.query(Shaft).filter(Shaft.id == shaft_id).one_or_none()
    if shaft is None:
        raise HTTPException(status_code=404, detail="Shaft not found")
    return shaft


@router.get("/shafts", response_model=list[ShaftOut])
def list_shafts(structure_id: int, db: Session = Depends(get_db)):
    shafts = (
        db.query(Shaft).filter(Shaft.structure_id == structure_id).order_by(Shaft.kind, Shaft.name, Shaft.id).all()
    )
    return _shafts_out(db, shafts)


@router.post("/shafts", response_model=ShaftOut, status_code=201)
def create_shaft(payload: ShaftCreate, db: Session = Depends(get_db)):
    if db.query(Structure.id).filter(Structure.id == payload.structure_id).one_or_none() is None:
        raise HTTPException(status_code=404, detail="Structure not found")

    nodes: list[NavNode] = []
    if payload.node_ids:
        found = (
            db.query(NavNode, Floor.structure_id)
            .join(Plan, NavNode.plan_id == Plan.id)
            .join(Floor, Plan.floor_id == Floor.id)
            .filter(NavNode.id.in_(payload.node_ids))
            .all()
        )
        if len(found) != len(set(payload.node_ids)):
            raise HTTPException(status_code=422, detail="Some nodes were not found")
        for node, structure_id in found:
            if structure_id != payload.structure_id:
                raise HTTPException(status_code=422, detail=f"Node {node.id} belongs to another structure")
            if node.node_type != payload.kind:
                raise HTTPException(
                    status_code=422, detail=f"Node {node.id} is {node.node_type!r}, shaft is {payload.kind!r}"
                )
            nodes.append(node)

    shaft = Shaft(structure_id=payload.structure_id, kind=payload.kind, name=payload.name)
    db.add(shaft)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail="Shaft with this name and kind already exists") from e
    for node in nodes:
        node.shaft_id = shaft.id
    # правка узлов в обход PUT графа: редактор открытого плана должен увидеть конфликт, а не затереть шахту
    affected_plans = {n.plan_id for n in nodes}
    if affected_plans:
        db.execute(
            update(Plan).where(Plan.id.in_(affected_plans)).values(graph_revision=Plan.graph_revision + 1)
            .execution_options(synchronize_session=False)
        )
    bump_structure_revision(db, shaft.structure_id)
    db.commit()
    return _shafts_out(db, [shaft])[0]


@router.patch("/shafts/{shaft_id}", response_model=ShaftOut)
def rename_shaft(shaft_id: int, payload: ShaftUpdate, db: Session = Depends(get_db)):
    shaft = _get_shaft(db, shaft_id)
    shaft.name = payload.name
    try:   # уникальность (структура, тип, имя) проверяется здесь, на flush, до любых правок узлов
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail="Shaft with this name and kind already exists") from e
    # Узлы шахты называются так же, как она (так задумано): переименование шахты переименовывает все её узлы.
    stale = db.query(NavNode.id, NavNode.plan_id).filter(
        NavNode.shaft_id == shaft.id, NavNode.name.is_distinct_from(payload.name)
    ).all()
    if stale:
        db.execute(
            update(NavNode).where(NavNode.id.in_([r.id for r in stale])).values(name=payload.name)
            .execution_options(synchronize_session=False)
        )
        # правка узлов в обход PUT графа: редактор открытого плана должен увидеть конфликт, а не вернуть старые имена
        db.execute(
            update(Plan).where(Plan.id.in_({r.plan_id for r in stale})).values(graph_revision=Plan.graph_revision + 1)
            .execution_options(synchronize_session=False)
        )
    bump_structure_revision(db, shaft.structure_id)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail="Shaft with this name and kind already exists") from e
    return _shafts_out(db, [shaft])[0]


@router.delete("/shafts/{shaft_id}", status_code=204)
def delete_shaft(shaft_id: int, db: Session = Depends(get_db)):
    shaft = _get_shaft(db, shaft_id)
    db.execute(
        update(NavNode).where(NavNode.shaft_id == shaft.id).values(shaft_id=None)
        .execution_options(synchronize_session=False)
    )
    bump_structure_revision(db, shaft.structure_id)
    db.delete(shaft)
    db.commit()
