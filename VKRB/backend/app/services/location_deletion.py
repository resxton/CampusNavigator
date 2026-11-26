"""Preview and atomically delete a location with its descendants.

The confirmation token describes the actual rows, not just the counts. Locked rows are
re-read before deletion so edits made while the dialog was open require a fresh confirmation.
Storage cleanup runs only after commit and never removes keys still used by another entity.
"""
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import Building, Campus, Floor, NavEdge, NavNode, Object, ObjectEntryNode, OutdoorLink, Plan, Shaft, Structure
from app.services.minio_service import delete_object
from app.services.structure_revision import bump_for_nodes, bump_for_plans, bump_structure_revision

LocationKind = Literal["campus", "building", "structure", "floor"]
_MODELS = {"campus": Campus, "building": Building, "structure": Structure, "floor": Floor}
logger = logging.getLogger(__name__)


@dataclass
class Scope:
    kind: str
    root: object
    rows: dict
    external_objects: list
    external_nodes: list

    def preview(self) -> dict:
        signature = {
            key: [{c.key: getattr(row, c.key) for c in row.__table__.columns} for row in rows]
            for key, rows in self.rows.items()
        }
        for key, rows in (("external_objects", self.external_objects), ("external_nodes", self.external_nodes)):
            signature[key] = [{c.key: getattr(row, c.key) for c in row.__table__.columns} for row in rows]
        signature["root"] = {c.key: getattr(self.root, c.key) for c in self.root.__table__.columns}
        signature["kind"] = self.kind
        token = hashlib.sha256(json.dumps(signature, sort_keys=True, default=str).encode()).hexdigest()
        counts = {key: len(rows) for key, rows in self.rows.items() if key != "entries"}
        plural = {"campus": None, "building": "buildings", "structure": "structures", "floor": "floors"}[self.kind]
        if plural:
            counts[plural] -= 1  # the selected item is already named in the dialog
        return {"kind": self.kind, "id": self.root.id, "name": self.root.name,
                "counts": counts, "confirmation_token": token,
                "external_objects": len(self.external_objects), "external_nodes": len(self.external_nodes)}

    def image_keys(self) -> list[str]:
        entities = [self.root, *self.rows["buildings"], *self.rows["structures"], *self.rows["plans"]]
        return sorted({row.minio_object_key for row in entities if getattr(row, "minio_object_key", None)})


def load_scope(db: Session, kind: LocationKind, location_id: int, *, lock: bool = False) -> Scope:
    def read(model, predicate):
        query = db.query(model).filter(predicate).order_by(model.id)
        if lock:
            query = query.with_for_update().populate_existing()
        return query.all()

    roots = read(_MODELS[kind], _MODELS[kind].id == location_id)
    if not roots:
        raise HTTPException(404, detail="Элемент уже удалён или не найден.")
    root = roots[0]
    buildings = read(Building, Building.campus_id == root.id) if kind == "campus" else ([root] if kind == "building" else [])
    structures = read(Structure, Structure.building_id.in_([b.id for b in buildings])) if buildings else ([root] if kind == "structure" else [])
    floors = read(Floor, Floor.structure_id.in_([s.id for s in structures])) if structures else ([root] if kind == "floor" else [])
    plans = read(Plan, Plan.floor_id.in_([f.id for f in floors]))
    plan_ids = [p.id for p in plans]
    objects = read(Object, Object.plan_id.in_(plan_ids))
    nodes = read(NavNode, NavNode.plan_id.in_(plan_ids))
    node_ids = [n.id for n in nodes]
    edges = read(NavEdge, or_(NavEdge.from_node_id.in_(node_ids), NavEdge.to_node_id.in_(node_ids)))
    links = read(OutdoorLink, or_(OutdoorLink.from_node_id.in_(node_ids), OutdoorLink.to_node_id.in_(node_ids)))
    shafts = read(Shaft, Shaft.structure_id.in_([s.id for s in structures]))
    entries = read(ObjectEntryNode, or_(ObjectEntryNode.object_id.in_([o.id for o in objects]),
                                      ObjectEntryNode.nav_node_id.in_(node_ids)))
    external_object_ids = {e.object_id for e in entries} - {o.id for o in objects}
    external_objects = read(Object, or_(Object.id.in_(external_object_ids),
                                       Object.nav_node_id.in_(node_ids)) & ~Object.plan_id.in_(plan_ids))
    external_node_ids = {n for edge in [*edges, *links] for n in (edge.from_node_id, edge.to_node_id)} - set(node_ids)
    external_nodes = read(NavNode, or_(NavNode.id.in_(external_node_ids),
                                      NavNode.shaft_id.in_([s.id for s in shafts])) & ~NavNode.plan_id.in_(plan_ids))
    return Scope(kind, root, {"buildings": buildings, "structures": structures, "floors": floors,
                             "plans": plans, "objects": objects, "nodes": nodes, "edges": edges,
                             "outdoor_links": links, "shafts": shafts, "entries": entries},
                 external_objects, external_nodes)


def delete_scope(db: Session, kind: LocationKind, location_id: int, token: str) -> list[str]:
    scope = load_scope(db, kind, location_id, lock=True)
    if scope.preview()["confirmation_token"] != token:
        raise HTTPException(409, detail={"code": "deletion_changed", "message":
            "Данные изменились после открытия окна. Проверьте состав удаления ещё раз."})
    keys = scope.image_keys()
    bump_for_nodes(db, [n.id for n in scope.external_nodes])
    bump_for_plans(db, [o.plan_id for o in scope.external_objects])
    if kind == "floor":
        bump_structure_revision(db, scope.root.structure_id)
    # Object.plan_id is RESTRICT. Delete rooms explicitly before cascading plans/floors.
    object_ids = [o.id for o in scope.rows["objects"]]
    if object_ids:
        db.query(Object).filter(Object.id.in_(object_ids)).delete(synchronize_session=False)
    db.query(_MODELS[kind]).filter(_MODELS[kind].id == location_id).delete(synchronize_session=False)
    db.commit()
    return keys


def cleanup_images(database, keys: list[str]) -> None:
    for key in keys:
        try:
            with Session(database) as db:
                still_used = any(db.query(model.id).filter(model.minio_object_key == key).first()
                                 for model in (Campus, Building, Structure, Plan))
                if not still_used:
                    delete_object(key)
        except Exception:
            # The DB deletion succeeded; do not report it as a failed operation or delete before commit.
            logger.exception("Image cleanup after location deletion failed for key=%s", key)
