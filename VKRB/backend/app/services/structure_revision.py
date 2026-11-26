"""
Централизованный счётчик ревизий контента структуры (Structure.content_revision).

Любая мутация редактора, влияющая на офлайн-экспорт структуры (граф, объекты,
изображения и размеры планов, этажи, переименования), вызывает один из bump_*
ДО db.commit() — инкремент попадает в ту же транзакцию, что и сама правка.
Инкремент атомарный (UPDATE ... SET content_revision = content_revision + 1),
поэтому параллельные правки не теряют ревизии.
"""

from collections.abc import Iterable

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import Building, Floor, NavNode, Plan, Structure


def bump_structure_revision(db: Session, structure_id: int | Iterable[int] | None) -> None:
    """Увеличить content_revision у одной или нескольких структур (None/пусто — no-op)."""
    if structure_id is None:
        return
    ids = {structure_id} if isinstance(structure_id, int) else {i for i in structure_id if i is not None}
    if not ids:
        return
    db.execute(
        update(Structure)
        .where(Structure.id.in_(ids))
        .values(content_revision=Structure.content_revision + 1)
        .execution_options(synchronize_session=False)
    )


def bump_for_plans(db: Session, plan_ids: Iterable[int]) -> None:
    ids = {i for i in plan_ids if i is not None}
    if not ids:
        return
    rows = (
        db.query(Floor.structure_id)
        .join(Plan, Plan.floor_id == Floor.id)
        .filter(Plan.id.in_(ids))
        .distinct()
        .all()
    )
    bump_structure_revision(db, [r[0] for r in rows])


def bump_for_plan(db: Session, plan_id: int) -> None:
    bump_for_plans(db, [plan_id])


def bump_for_floor(db: Session, floor_id: int) -> None:
    row = db.query(Floor.structure_id).filter(Floor.id == floor_id).one_or_none()
    if row:
        bump_structure_revision(db, row[0])


def bump_for_nodes(db: Session, node_ids: Iterable[int]) -> None:
    ids = {i for i in node_ids if i is not None}
    if not ids:
        return
    plan_ids = [r[0] for r in db.query(NavNode.plan_id).filter(NavNode.id.in_(ids)).distinct().all()]
    bump_for_plans(db, plan_ids)


def bump_for_building(db: Session, building_id: int) -> None:
    """Переименование здания меняет building_name в экспорте всех его структур."""
    rows = db.query(Structure.id).filter(Structure.building_id == building_id).all()
    bump_structure_revision(db, [r[0] for r in rows])


def bump_for_campus(db: Session, campus_id: int) -> None:
    rows = (
        db.query(Structure.id)
        .join(Building, Structure.building_id == Building.id)
        .filter(Building.campus_id == campus_id)
        .all()
    )
    bump_structure_revision(db, [r[0] for r in rows])
