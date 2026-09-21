import hashlib
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_db, get_optional_user
from app.models import (
    Building,
    Campus,
    Floor,
    NavEdge,
    NavNode,
    Object,
    ObjectEntryNode,
    Plan,
    Structure,
    User,
)
from app.schemas.mobile import (
    MobileBuildingItem,
    MobileCampusItem,
    MobileFloorItem,
    MobileFloorPlanResponse,
    MobileFloorWithPlan,
    MobileObjectDetail,
    MobileObjectOnPlan,
    MobileObjectSearchResult,
    MobileObjectTypeShort,
    MobilePlanInfo,
    MobileStructureItem,
    OfflineExportResponse,
    OfflineFloorOut,
    OfflineNavEdgeOut,
    OfflineNavNodeOut,
    OfflineObjectOut,
    OfflinePlanOut,
    OfflineVersionResponse,
    PlanSegment,
    RouteRequest,
    RouteResponse,
    RouteStep,
)
from app.services.minio_service import effective_photo_url
from app.services.routing import compute_route

router = APIRouter(prefix="/mobile", tags=["mobile"])


def _floor_sort_key(fl: Floor) -> tuple[int, str]:
    """Sort floors so higher floors come first (Floor 9 → Floor 1). Falls back to name."""
    m = re.search(r"\d+", fl.name or "")
    return (-int(m.group()) if m else 0, fl.name or "")


@router.get("/tree", response_model=list[MobileCampusItem])
def get_tree(db: Session = Depends(get_db)):
    campuses = db.query(Campus).order_by(Campus.name).all()
    result = []
    for c in campuses:
        buildings_out = []
        for b in (
            db.query(Building)
            .filter(Building.campus_id == c.id)
            .order_by(Building.name)
            .all()
        ):
            structures_out = []
            for s in (
                db.query(Structure)
                .filter(Structure.building_id == b.id)
                .order_by(Structure.name)
                .all()
            ):
                floors_out = []
                floors_query = (
                    db.query(Floor)
                    .filter(Floor.structure_id == s.id)
                    .all()
                )
                # Sort by floor number extracted from name, descending (higher floor → top).
                floors_query.sort(key=_floor_sort_key)
                for f in floors_query:
                    plan = db.query(Plan).filter(Plan.floor_id == f.id).one_or_none()
                    floors_out.append(
                        MobileFloorItem(
                            id=f.id,
                            name=f.name,
                            sort_order=f.sort_order,
                            plan=MobilePlanInfo(
                                id=plan.id if plan else None,
                                photo_url=effective_photo_url(plan.photo_url, plan.minio_object_key)
                                if plan
                                else None,
                            ),
                        )
                    )
                structures_out.append(
                    MobileStructureItem(id=s.id, name=s.name, floors=floors_out)
                )
            buildings_out.append(
                MobileBuildingItem(id=b.id, name=b.name, structures=structures_out)
            )
        result.append(MobileCampusItem(id=c.id, name=c.name, buildings=buildings_out))
    return result


NAV_ONLY_TYPES = {"exit"}           # node types without Object representation
NODE_TYPE_LABELS = {
    "exit":     "Вход",
    "stairs":   "Лестница",
    "elevator": "Лифт",
    "toilet":   "Туалет",
    "room":     "Помещение",
    "corridor": "Коридор",
    "passage":  "Переход",
}


@router.get("/objects/search", response_model=list[MobileObjectSearchResult])
def search_objects(
    q: Optional[str] = None,
    type_id: Optional[int] = None,
    node_type: Optional[str] = None,
    db: Session = Depends(get_db),
):
    results: list[MobileObjectSearchResult] = []

    # 1. Object-based search (rooms, toilets — entries with polygons)
    include_objects = node_type is None or node_type not in NAV_ONLY_TYPES
    if include_objects:
        query = db.query(Object).options(
            joinedload(Object.object_type),
            joinedload(Object.plan)
            .joinedload(Plan.floor)
            .joinedload(Floor.structure)
            .joinedload(Structure.building)
            .joinedload(Building.campus),
        )
        if q:
            query = query.filter(Object.name.ilike(f"%{q}%"))
        if type_id is not None:
            query = query.filter(Object.object_type_id == type_id)
        if node_type is not None:
            # Subquery filter instead of JOIN+DISTINCT — keeps ORDER BY simple
            # (Postgres requires ORDER BY columns to be in SELECT list when DISTINCT is used).
            entry_subq = (
                db.query(ObjectEntryNode.object_id)
                .join(NavNode, NavNode.id == ObjectEntryNode.nav_node_id)
                .filter(NavNode.node_type == node_type)
                .subquery()
            )
            query = query.filter(Object.id.in_(entry_subq))
        if q:
            relevance = case(
                (Object.name.ilike(q), 0),
                (Object.name.ilike(f"{q}%"), 1),
                else_=2,
            )
            query = query.order_by(relevance, Object.name)
        else:
            query = query.order_by(Object.name)
        objects = query.limit(100).all()

        for o in objects:
            floor = o.plan.floor
            structure = floor.structure
            building = structure.building
            campus = building.campus
            # Best-effort: pick the first entry node's type for `node_type` display
            entry_type: Optional[str] = None
            entry = (
                db.query(NavNode.node_type)
                .join(ObjectEntryNode, ObjectEntryNode.nav_node_id == NavNode.id)
                .filter(ObjectEntryNode.object_id == o.id)
                .first()
            )
            if entry:
                entry_type = entry[0]
            results.append(
                MobileObjectSearchResult(
                    id=o.id,
                    kind="object",
                    name=o.name,
                    description=o.description,
                    object_type_id=o.object_type.id,
                    object_type_name=o.object_type.name,
                    node_type=entry_type,
                    floor_id=floor.id,
                    floor_name=floor.name,
                    structure_id=structure.id,
                    structure_name=structure.name,
                    building_id=building.id,
                    building_name=building.name,
                    campus_id=campus.id,
                    campus_name=campus.name,
                )
            )

    # 2. NavNode-based search for types without Objects (exits)
    include_nodes = node_type is None or node_type in NAV_ONLY_TYPES
    if include_nodes:
        wanted = {node_type} if node_type else NAV_ONLY_TYPES
        nav_q = (
            db.query(NavNode, Floor, Structure, Building, Campus)
            .join(Plan, NavNode.plan_id == Plan.id)
            .join(Floor, Plan.floor_id == Floor.id)
            .join(Structure, Floor.structure_id == Structure.id)
            .join(Building, Structure.building_id == Building.id)
            .join(Campus, Building.campus_id == Campus.id)
            .filter(NavNode.node_type.in_(wanted))
        )
        if q:
            nav_q = nav_q.filter(NavNode.name.ilike(f"%{q}%"))
            relevance = case(
                (NavNode.name.ilike(q), 0),
                (NavNode.name.ilike(f"{q}%"), 1),
                else_=2,
            )
            nav_q = nav_q.order_by(relevance, NavNode.name)
        else:
            nav_q = nav_q.order_by(NavNode.name)
        for n, floor, structure, building, campus in nav_q.limit(100).all():
            if not n.name:
                continue   # skip unnamed nodes — nothing to display
            results.append(
                MobileObjectSearchResult(
                    id=n.id,
                    kind="node",
                    name=n.name,
                    description=None,
                    object_type_id=None,
                    object_type_name=NODE_TYPE_LABELS.get(n.node_type, n.node_type),
                    node_type=n.node_type,
                    floor_id=floor.id,
                    floor_name=floor.name,
                    structure_id=structure.id,
                    structure_name=structure.name,
                    building_id=building.id,
                    building_name=building.name,
                    campus_id=campus.id,
                    campus_name=campus.name,
                )
            )

    return results


@router.get("/objects/{object_id}", response_model=MobileObjectDetail)
def get_object_detail(object_id: int, db: Session = Depends(get_db)):
    obj = (
        db.query(Object)
        .options(
            joinedload(Object.object_type),
            joinedload(Object.plan)
            .joinedload(Plan.floor)
            .joinedload(Floor.structure)
            .joinedload(Structure.building)
            .joinedload(Building.campus),
        )
        .filter(Object.id == object_id)
        .one_or_none()
    )
    if not obj:
        raise HTTPException(status_code=404, detail="Object not found")
    floor = obj.plan.floor
    structure = floor.structure
    building = structure.building
    campus = building.campus
    plan = obj.plan
    image_pixel_width: float | None = None
    image_pixel_height: float | None = None
    if plan.real_width is not None and plan.resolution is not None:
        image_pixel_width = plan.real_width * plan.resolution
    if plan.real_height is not None and plan.resolution is not None:
        image_pixel_height = plan.real_height * plan.resolution

    entry_node_ids = [
        r.nav_node_id for r in
        db.query(ObjectEntryNode).filter(ObjectEntryNode.object_id == obj.id).all()
    ]
    return MobileObjectDetail(
        id=obj.id,
        name=obj.name,
        description=obj.description,
        object_type_id=obj.object_type.id,
        object_type_name=obj.object_type.name,
        floor_id=floor.id,
        floor_name=floor.name,
        structure_id=structure.id,
        structure_name=structure.name,
        building_id=building.id,
        building_name=building.name,
        campus_id=campus.id,
        campus_name=campus.name,
        plan_id=plan.id,
        plan_photo_url=effective_photo_url(plan.photo_url, plan.minio_object_key),
        image_pixel_width=image_pixel_width,
        image_pixel_height=image_pixel_height,
        polygon_points=obj.polygon_points,
        nav_node_ids=entry_node_ids,
    )


@router.get("/structures/{structure_id}/floors", response_model=list[MobileFloorWithPlan])
def list_floors_for_structure(structure_id: int, db: Session = Depends(get_db)):
    structure = db.query(Structure).filter(Structure.id == structure_id).one_or_none()
    if not structure:
        raise HTTPException(status_code=404, detail="Structure not found")
    floors = (
        db.query(Floor)
        .filter(Floor.structure_id == structure_id)
        .order_by(Floor.sort_order, Floor.name)
        .all()
    )
    result = []
    for f in floors:
        plan = db.query(Plan).filter(Plan.floor_id == f.id).one_or_none()
        result.append(
            MobileFloorWithPlan(
                id=f.id,
                name=f.name,
                sort_order=f.sort_order,
                plan_id=plan.id if plan else None,
                plan_photo_url=effective_photo_url(plan.photo_url, plan.minio_object_key)
                if plan
                else None,
            )
        )
    return result


@router.get("/floors/{floor_id}/plan", response_model=MobileFloorPlanResponse)
def get_floor_plan(floor_id: int, db: Session = Depends(get_db)):
    floor = db.query(Floor).filter(Floor.id == floor_id).one_or_none()
    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")
    plan = db.query(Plan).filter(Plan.floor_id == floor_id).one_or_none()
    objects: list[MobileObjectOnPlan] = []
    if plan:
        objs = (
            db.query(Object)
            .filter(Object.plan_id == plan.id)
            .options(joinedload(Object.object_type))
            .order_by(Object.name)
            .all()
        )
        obj_ids = [o.id for o in objs]
        entry_rows = (
            db.query(ObjectEntryNode.object_id, ObjectEntryNode.nav_node_id, NavNode.node_type)
            .join(NavNode, NavNode.id == ObjectEntryNode.nav_node_id)
            .filter(ObjectEntryNode.object_id.in_(obj_ids))
            .all()
        ) if obj_ids else []
        entry_map: dict[int, list[int]] = {}
        type_map: dict[int, str] = {}
        for obj_id, nav_node_id, node_type in entry_rows:
            entry_map.setdefault(obj_id, []).append(nav_node_id)
            if obj_id not in type_map:
                type_map[obj_id] = node_type

        objects = [
            MobileObjectOnPlan(
                id=o.id,
                name=o.name,
                description=o.description,
                object_type=MobileObjectTypeShort(id=o.object_type.id, name=o.object_type.name),
                polygon_points=o.polygon_points,
                nav_node_ids=entry_map.get(o.id, []),
                entry_node_type=type_map.get(o.id),
            )
            for o in objs
        ]
    image_pixel_width: float | None = None
    image_pixel_height: float | None = None
    if plan and plan.real_width is not None and plan.resolution is not None:
        image_pixel_width = plan.real_width * plan.resolution
    if plan and plan.real_height is not None and plan.resolution is not None:
        image_pixel_height = plan.real_height * plan.resolution

    return MobileFloorPlanResponse(
        floor_id=floor.id,
        floor_name=floor.name,
        plan_id=plan.id if plan else None,
        plan_photo_url=effective_photo_url(plan.photo_url, plan.minio_object_key)
        if plan
        else None,
        image_pixel_width=image_pixel_width,
        image_pixel_height=image_pixel_height,
        objects=objects,
    )


# ── Offline export ───────────────────────────────────────────────────────────
# Bulk download for "save this structure for offline use" (see OFFLINE.md).
# Everything a client needs to browse plans and (eventually) route entirely
# on-device, in one round trip instead of one call per floor/object.

def _structure_or_404(db: Session, structure_id: int) -> Structure:
    structure = (
        db.query(Structure)
        .options(joinedload(Structure.building).joinedload(Building.campus))
        .filter(Structure.id == structure_id)
        .one_or_none()
    )
    if structure is None:
        raise HTTPException(status_code=404, detail=f"Structure {structure_id} not found")
    return structure


def _compute_version(db: Session, plan_ids: list[int]) -> str:
    """
    Cheap change-detection signature — NOT a content hash, just enough to answer
    "did anything change since I downloaded this?" without transferring the export.

    Plan/Object rows carry updated_at, so those roll in directly. NavNode/NavEdge
    don't (no migration for it yet) — but the graph editor always fully replaces a
    plan's nodes/edges on save (delete + reinsert, see admin/graph.py:save_plan_graph),
    so their fresh autoincrement ids change on every edit; max(id) doubles as a
    cheap edit signal.
    """
    if not plan_ids:
        return "empty"

    plan_agg = (
        db.query(func.max(Plan.updated_at), func.count(Plan.id))
        .filter(Plan.id.in_(plan_ids))
        .one()
    )
    object_agg = (
        db.query(func.max(Object.updated_at), func.count(Object.id))
        .filter(Object.plan_id.in_(plan_ids))
        .one()
    )
    node_agg = (
        db.query(func.max(NavNode.id), func.count(NavNode.id))
        .filter(NavNode.plan_id.in_(plan_ids))
        .one()
    )
    edge_agg = (
        db.query(func.max(NavEdge.id), func.count(NavEdge.id))
        .join(NavNode, NavEdge.from_node_id == NavNode.id)
        .filter(NavNode.plan_id.in_(plan_ids))
        .one()
    )
    raw = "|".join(str(part) for group in (plan_agg, object_agg, node_agg, edge_agg) for part in group)
    return hashlib.md5(raw.encode()).hexdigest()


@router.get("/offline/version", response_model=OfflineVersionResponse)
def get_offline_version(structure_id: int, db: Session = Depends(get_db)):
    structure = _structure_or_404(db, structure_id)
    plan_ids = [
        p.id for p in
        db.query(Plan.id).join(Floor, Plan.floor_id == Floor.id)
        .filter(Floor.structure_id == structure.id).all()
    ]
    return OfflineVersionResponse(version=_compute_version(db, plan_ids))


@router.get("/offline/export", response_model=OfflineExportResponse)
def export_offline_bundle(structure_id: int, db: Session = Depends(get_db)):
    structure = _structure_or_404(db, structure_id)
    building = structure.building
    campus = building.campus

    floors = (
        db.query(Floor)
        .filter(Floor.structure_id == structure.id)
        .order_by(Floor.sort_order)
        .all()
    )
    plans = {p.floor_id: p for p in db.query(Plan).filter(Plan.floor_id.in_([f.id for f in floors])).all()}
    plan_ids = [p.id for p in plans.values()]

    floors_out = []
    for f in floors:
        plan = plans.get(f.id)
        plan_out = None
        if plan is not None:
            w = plan.real_width * plan.resolution if plan.real_width and plan.resolution else None
            h = plan.real_height * plan.resolution if plan.real_height and plan.resolution else None
            plan_out = OfflinePlanOut(
                id=plan.id,
                floor_id=f.id,
                photo_url=effective_photo_url(plan.photo_url, plan.minio_object_key),
                real_width=plan.real_width,
                real_height=plan.real_height,
                resolution=plan.resolution,
                image_pixel_width=w,
                image_pixel_height=h,
            )
        floors_out.append(OfflineFloorOut(id=f.id, name=f.name, sort_order=f.sort_order, plan=plan_out))

    nav_nodes = db.query(NavNode).filter(NavNode.plan_id.in_(plan_ids)).all() if plan_ids else []
    nav_nodes_out = [
        OfflineNavNodeOut(
            id=n.id, plan_id=n.plan_id, x=n.x, y=n.y, name=n.name,
            node_type=n.node_type, lat=n.lat, lon=n.lon,
        )
        for n in nav_nodes
    ]

    nav_edges = (
        db.query(NavEdge)
        .join(NavNode, NavEdge.from_node_id == NavNode.id)
        .filter(NavNode.plan_id.in_(plan_ids))
        .all()
        if plan_ids else []
    )
    nav_edges_out = [
        OfflineNavEdgeOut(
            id=e.id, from_node_id=e.from_node_id, to_node_id=e.to_node_id,
            distance=e.distance, weight=e.weight, waypoints=e.waypoints,
        )
        for e in nav_edges
    ]

    objects = (
        db.query(Object)
        .options(joinedload(Object.object_type))
        .filter(Object.plan_id.in_(plan_ids))
        .all()
        if plan_ids else []
    )
    entry_nodes_by_object: dict[int, list[int]] = {}
    if objects:
        for object_id, nav_node_id in (
            db.query(ObjectEntryNode.object_id, ObjectEntryNode.nav_node_id)
            .filter(ObjectEntryNode.object_id.in_([o.id for o in objects]))
            .all()
        ):
            entry_nodes_by_object.setdefault(object_id, []).append(nav_node_id)

    objects_out = [
        OfflineObjectOut(
            id=o.id, plan_id=o.plan_id, object_type_id=o.object_type_id,
            object_type_name=o.object_type.name, name=o.name, description=o.description,
            polygon_points=o.polygon_points, entry_node_ids=entry_nodes_by_object.get(o.id, []),
        )
        for o in objects
    ]

    return OfflineExportResponse(
        version=_compute_version(db, plan_ids),
        structure_id=structure.id,
        structure_name=structure.name,
        building_name=building.name,
        campus_name=campus.name,
        floors=floors_out,
        nav_nodes=nav_nodes_out,
        nav_edges=nav_edges_out,
        objects=objects_out,
    )


@router.post("/route", response_model=RouteResponse)
def build_route(
    payload: RouteRequest,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    if (payload.from_object_id is None) == (payload.from_node_id is None):
        raise HTTPException(status_code=400, detail="Specify exactly one of from_object_id / from_node_id")
    if (payload.to_object_id is None) == (payload.to_node_id is None):
        raise HTTPException(status_code=400, detail="Specify exactly one of to_object_id / to_node_id")
    try:
        route = compute_route(
            db,
            from_object_id=payload.from_object_id,
            to_object_id=payload.to_object_id,
            from_node_id=payload.from_node_id,
            to_node_id=payload.to_node_id,
            avoid_stairs=bool(user and user.avoid_stairs),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return RouteResponse(
        from_object_id=route.from_object_id,
        to_object_id=route.to_object_id,
        from_node_id=route.from_node_id,
        to_node_id=route.to_node_id,
        total_distance=route.total_distance,
        steps=[
            RouteStep(
                step=s.step,
                instruction=s.instruction,
                direction=s.direction,
                distance_m=s.distance_m,
                node_id=s.node_id,
                node_type=s.node_type,
                node_name=s.node_name,
                plan_id=s.plan_id,
                floor_name=s.floor_name,
                x=s.x,
                y=s.y,
                lat=s.lat,
                lon=s.lon,
                building_name=s.building_name,
            )
            for s in route.steps
        ],
        segments=[
            PlanSegment(
                plan_id=seg.plan_id,
                floor_id=seg.floor_id,
                floor_name=seg.floor_name,
                plan_photo_url=seg.plan_photo_url,
                image_pixel_width=seg.image_pixel_width,
                image_pixel_height=seg.image_pixel_height,
                polyline=seg.polyline,
            )
            for seg in route.segments
        ],
    )
