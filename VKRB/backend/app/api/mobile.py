import hashlib
import re
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_db, get_optional_user, get_routing_db, get_optional_routing_user
from app.models import (
    Building,
    Campus,
    Floor,
    NavEdge,
    NavNode,
    Object,
    ObjectEntryNode,
    OutdoorLink,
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
    OfflineCrossStructureEdgeOut,
    OfflineExportResponse,
    OfflineFloorOut,
    OfflineManifestImage,
    OfflineManifestStructure,
    OfflineNavEdgeOut,
    OfflineNavNodeOut,
    OfflineObjectOut,
    OfflineOutdoorLinkOut,
    OfflinePlanOut,
    OfflineVersionResponse,
    PlanSegment,
    RouteRequest,
    RouteResponse,
    RouteStep,
)
from app.services.minio_service import effective_photo_url, object_size, open_image
from minio.error import S3Error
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


# Версия ФОРМАТА экспорта (не контента). Растёт при изменении набора/смысла полей: клиенты с уже скачанными
# данными старого формата увидят «есть обновление» (версия структуры меняется) и скачают заново, а клиент,
# не знающий новый формат, откажется его принимать, а не молча будет работать на неполных данных.
#   1 — исходный (узлы/рёбра/объекты/этажи);
#   2 — + шахты (shaft_id, Floor.level), exit_zone, outdoor_links, cross_structure_edges, content_revision.
OFFLINE_SCHEMA_VERSION = 2


def _digest_version(plan_agg, object_agg, node_agg, edge_agg, content_revision: int, schema_version: int = 1) -> str:
    """
    Чистая функция свёртки агрегатов в version. Для content_revision == 0 и schema_version == 1 результат
    байт-в-байт совпадает с прежним (до введения content_revision и версии формата), поэтому добавки
    подмешиваются только когда они больше «нулевых». Версия формата входит в хэш, чтобы смена формата экспорта
    меняла version у ВСЕХ структур: иначе клиент получит 304 и останется на данных старого формата.
    """
    suffix = f"-s{schema_version}" if schema_version > 1 else ""
    if not plan_agg[1]:
        return ("empty" if content_revision <= 0 else f"empty-{content_revision}") + suffix
    raw = "|".join(str(part) for group in (plan_agg, object_agg, node_agg, edge_agg) for part in group)
    if content_revision > 0:
        raw += f"|r{content_revision}"
    if schema_version > 1:
        raw += f"|s{schema_version}"
    return hashlib.md5(raw.encode()).hexdigest()


def _compute_versions(db: Session, structures: list[Structure]) -> dict[int, str]:
    """
    Cheap change-detection signature per structure — NOT a content hash, just enough to
    answer "did anything change since I downloaded this?" without transferring the export.

    Plan/Object rows carry updated_at, so those roll in directly. NavNode/NavEdge
    don't — but the graph editor always fully replaces a plan's nodes/edges on save
    (delete + reinsert, see admin/graph.py:save_plan_graph), so fresh autoincrement ids
    change on every edit; max(id) doubles as an edit signal. On top of that
    Structure.content_revision is bumped by every editor mutation (renames, floors,
    objects, images, ...), see services/structure_revision.py.
    """
    if not structures:
        return {}
    ids = [s.id for s in structures]

    plan_aggs = {
        r[0]: (r[1], r[2])
        for r in db.query(Floor.structure_id, func.max(Plan.updated_at), func.count(Plan.id))
        .join(Plan, Plan.floor_id == Floor.id)
        .filter(Floor.structure_id.in_(ids))
        .group_by(Floor.structure_id).all()
    }
    object_aggs = {
        r[0]: (r[1], r[2])
        for r in db.query(Floor.structure_id, func.max(Object.updated_at), func.count(Object.id))
        .join(Plan, Plan.floor_id == Floor.id)
        .join(Object, Object.plan_id == Plan.id)
        .filter(Floor.structure_id.in_(ids))
        .group_by(Floor.structure_id).all()
    }
    node_aggs = {
        r[0]: (r[1], r[2])
        for r in db.query(Floor.structure_id, func.max(NavNode.id), func.count(NavNode.id))
        .join(Plan, Plan.floor_id == Floor.id)
        .join(NavNode, NavNode.plan_id == Plan.id)
        .filter(Floor.structure_id.in_(ids))
        .group_by(Floor.structure_id).all()
    }
    edge_aggs = {
        r[0]: (r[1], r[2])
        for r in db.query(Floor.structure_id, func.max(NavEdge.id), func.count(NavEdge.id))
        .join(Plan, Plan.floor_id == Floor.id)
        .join(NavNode, NavNode.plan_id == Plan.id)
        .join(NavEdge, NavEdge.from_node_id == NavNode.id)
        .filter(Floor.structure_id.in_(ids))
        .group_by(Floor.structure_id).all()
    }
    empty = (None, 0)
    return {
        s.id: _digest_version(
            plan_aggs.get(s.id, empty),
            object_aggs.get(s.id, empty),
            node_aggs.get(s.id, empty),
            edge_aggs.get(s.id, empty),
            s.content_revision or 0,
            OFFLINE_SCHEMA_VERSION,
        )
        for s in structures
    }


def _etag_for(version: str) -> str:
    return f'"{version}"'


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:]
        if candidate == etag:
            return True
    return False


_CACHE_HEADERS = {"Cache-Control": "private, no-cache"}


@router.get("/offline/version", response_model=OfflineVersionResponse)
def get_offline_version(
    structure_id: int,
    response: Response,
    if_none_match: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    structure = _structure_or_404(db, structure_id)
    version = _compute_versions(db, [structure])[structure.id]
    etag = _etag_for(version)
    if _etag_matches(if_none_match, etag):
        return Response(status_code=304, headers={"ETag": etag, **_CACHE_HEADERS})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = _CACHE_HEADERS["Cache-Control"]
    return OfflineVersionResponse(version=version, content_revision=structure.content_revision or 0)


@router.get("/offline/manifest", response_model=list[OfflineManifestStructure])
def get_offline_manifest(db: Session = Depends(get_db)):
    """
    Лёгкий каталог всех структур для экрана офлайн-карт: версии (для индикатора обновлений),
    число планов и список картинок с updated_at/size_bytes (для оценки размера и дельта-докачки).
    size_bytes берётся через MinIO stat с кэшем по (object_key, plan.updated_at); при
    недоступности MinIO — null (и в рамках вызова повторные stat не пробуем).
    """
    structures = (
        db.query(Structure)
        .options(joinedload(Structure.building).joinedload(Building.campus))
        .order_by(Structure.id)
        .all()
    )
    versions = _compute_versions(db, structures)

    plans_by_structure: dict[int, list[Plan]] = {}
    for structure_id, plan in (
        db.query(Floor.structure_id, Plan)
        .join(Plan, Plan.floor_id == Floor.id)
        .order_by(Plan.id)
        .all()
    ):
        plans_by_structure.setdefault(structure_id, []).append(plan)

    minio_ok = True
    out: list[OfflineManifestStructure] = []
    for s in structures:
        plans = plans_by_structure.get(s.id, [])
        images: list[OfflineManifestImage] = []
        for plan in plans:
            if not plan.minio_object_key:
                continue
            size = None
            if minio_ok:
                token = plan.updated_at.isoformat() if plan.updated_at else ""
                size = object_size(plan.minio_object_key, token)
                if size is None:
                    minio_ok = False
            images.append(OfflineManifestImage(plan_id=plan.id, updated_at=plan.updated_at, size_bytes=size))
        out.append(OfflineManifestStructure(
            structure_id=s.id,
            structure_name=s.name,
            building_id=s.building.id,
            building_name=s.building.name,
            campus_id=s.building.campus.id,
            campus_name=s.building.campus.name,
            version=versions[s.id],
            content_revision=s.content_revision or 0,
            plan_count=len(plans),
            images=images,
        ))
    return out


@router.get("/plans/{plan_id}/image")
def get_plan_image(plan_id: int, db: Session = Depends(get_db)):
    """Картинка через внутренний MinIO, без привязки к публичному IP."""
    plan = db.query(Plan).filter(Plan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan image not found")
    if not plan.minio_object_key:
        if plan.photo_url:
            return RedirectResponse(plan.photo_url, status_code=307, headers={"Cache-Control": "no-store"})
        raise HTTPException(status_code=404, detail="Plan image not found")
    try:
        image = open_image(plan.minio_object_key)
    except S3Error as exc:
        if exc.code in {"NoSuchKey", "NoSuchObject", "NoSuchBucket"}:
            raise HTTPException(status_code=404, detail="Plan image not found") from exc
        raise HTTPException(status_code=502, detail="Image storage unavailable") from exc

    def chunks():
        try:
            yield from image.stream(64 * 1024)
        finally:
            image.close()
            image.release_conn()

    return StreamingResponse(
        chunks(),
        media_type=plan.mime_type or "application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/offline/export", response_model=OfflineExportResponse)
def export_offline_bundle(
    structure_id: int,
    response: Response,
    if_none_match: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    structure = _structure_or_404(db, structure_id)
    building = structure.building
    campus = building.campus

    version = _compute_versions(db, [structure])[structure.id]
    etag = _etag_for(version)
    if _etag_matches(if_none_match, etag):
        return Response(status_code=304, headers={"ETag": etag, **_CACHE_HEADERS})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = _CACHE_HEADERS["Cache-Control"]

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
            has_image = bool(plan.minio_object_key or plan.photo_url)
            plan_out = OfflinePlanOut(
                id=plan.id,
                floor_id=f.id,
                photo_url=effective_photo_url(plan.photo_url, plan.minio_object_key),
                plan_image_path=f"/mobile/plans/{plan.id}/image" if has_image else None,
                real_width=plan.real_width,
                real_height=plan.real_height,
                resolution=plan.resolution,
                image_pixel_width=w,
                image_pixel_height=h,
            )
        floors_out.append(OfflineFloorOut(id=f.id, name=f.name, sort_order=f.sort_order, level=f.level, plan=plan_out))

    nav_nodes = db.query(NavNode).filter(NavNode.plan_id.in_(plan_ids)).all() if plan_ids else []
    nav_nodes_out = [
        OfflineNavNodeOut(
            id=n.id, plan_id=n.plan_id, x=n.x, y=n.y, name=n.name,
            node_type=n.node_type, lat=n.lat, lon=n.lon, shaft_id=n.shaft_id,
            exit_zone=n.exit_zone,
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

    # Рёбра через границу структуры. nav_edges выше берёт только рёбра с from_node в этой
    # структуре (to_node может быть снаружи — "висящий" конец); рёбра, у которых снаружи
    # from_node, в экспорт не попадали вовсе. Новые поля содержат оба случая и узлы
    # внешних концов; существующие поля не менялись.
    own_node_ids = {n.id for n in nav_nodes}
    cross_edges_out: list[OfflineCrossStructureEdgeOut] = []
    external_nodes_out: list[OfflineNavNodeOut] = []
    if own_node_ids:
        touching = (
            db.query(NavEdge)
            .filter(or_(NavEdge.from_node_id.in_(own_node_ids), NavEdge.to_node_id.in_(own_node_ids)))
            .all()
        )
        crossing = [
            e for e in touching
            if (e.from_node_id in own_node_ids) != (e.to_node_id in own_node_ids)
        ]
        if crossing:
            ext_ids = {
                e.to_node_id if e.from_node_id in own_node_ids else e.from_node_id for e in crossing
            }
            ext = {
                n.id: (n, sid)
                for n, sid in db.query(NavNode, Floor.structure_id)
                .join(Plan, NavNode.plan_id == Plan.id)
                .join(Floor, Plan.floor_id == Floor.id)
                .filter(NavNode.id.in_(ext_ids))
                .all()
            }
            plan_of_own = {n.id: n.plan_id for n in nav_nodes}

            def end_info(node_id: int) -> tuple[int, int]:
                if node_id in own_node_ids:
                    return plan_of_own[node_id], structure.id
                node, sid = ext[node_id]
                return node.plan_id, sid

            for e in crossing:
                from_plan, from_sid = end_info(e.from_node_id)
                to_plan, to_sid = end_info(e.to_node_id)
                cross_edges_out.append(OfflineCrossStructureEdgeOut(
                    id=e.id, from_node_id=e.from_node_id, to_node_id=e.to_node_id,
                    distance=e.distance, weight=e.weight, waypoints=e.waypoints,
                    from_plan_id=from_plan, to_plan_id=to_plan,
                    from_structure_id=from_sid, to_structure_id=to_sid,
                ))
            external_nodes_out = [
                OfflineNavNodeOut(
                    id=n.id, plan_id=n.plan_id, x=n.x, y=n.y, name=n.name,
                    node_type=n.node_type, lat=n.lat, lon=n.lon, shaft_id=n.shaft_id,
            exit_zone=n.exit_zone,
                )
                for n, _ in ext.values()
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

    outdoor_links_out: list[OfflineOutdoorLinkOut] = []
    exit_ids = [n.id for n in nav_nodes if n.node_type == "exit"]
    if exit_ids:
        links = (
            db.query(OutdoorLink)
            .filter(or_(OutdoorLink.from_node_id.in_(exit_ids), OutdoorLink.to_node_id.in_(exit_ids)))
            .order_by(OutdoorLink.id)
            .all()
        )
        outdoor_links_out = [
            OfflineOutdoorLinkOut(
                from_node_id=l.from_node_id, to_node_id=l.to_node_id, distance_m=l.distance_m,
                duration_s=l.duration_s, blocked=l.blocked, path=l.path,
            )
            for l in links
        ]

    return OfflineExportResponse(
        schema_version=OFFLINE_SCHEMA_VERSION,
        version=version,
        content_revision=structure.content_revision or 0,
        structure_id=structure.id,
        structure_name=structure.name,
        building_id=building.id,
        building_name=building.name,
        campus_id=campus.id,
        campus_name=campus.name,
        floors=floors_out,
        nav_nodes=nav_nodes_out,
        nav_edges=nav_edges_out,
        objects=objects_out,
        cross_structure_edges=cross_edges_out,
        external_nav_nodes=external_nodes_out,
        outdoor_links=outdoor_links_out,
    )


@router.post("/route", response_model=RouteResponse)
def build_route(
    payload: RouteRequest,
    db: Session = Depends(get_routing_db),
    user: User | None = Depends(get_optional_routing_user),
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
            avoid_stairs=payload.avoid_stairs if payload.avoid_stairs is not None else bool(user and user.avoid_stairs),
            exclude_stairs=payload.exclude_stairs,
            cache_graph=True,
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
                outdoor_path=s.outdoor_path,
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
                real_width=seg.real_width,
                polyline=seg.polyline,
            )
            for seg in route.segments
        ],
    )
