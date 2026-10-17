"""
Admin endpoints for the floor plan editor graph.

GET /admin/plans/{plan_id}/graph  — load full plan state into the editor
PUT /admin/plans/{plan_id}/graph  — save full plan state from the editor

The PUT saves nav_nodes/nav_edges as a DIFF against the stored plan: nodes keep their ids (the editor
sends client_id = str(db id) for loaded nodes, a UUID for new ones), edges are matched by endpoint pair.
Object polygon_points and nav_node_id are updated for each entry in
`object_polygons`; objects not listed are left untouched, and are deleted only when named in
`deleted_object_ids`.
"""

import math
import struct
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_admin, get_db
from app.models import (
    Building, Floor, NavEdge, NavNode, Object, ObjectEntryNode, OutdoorLink, Plan, Shaft, Structure, User,
)
from app.schemas.graph import (
    CrossFloorEdgeIn,
    CrossFloorEdgeOut,
    CrossFloorNodeInfo,
    NavEdgeOut,
    NavNodeOut,
    ObjectWithPolygonOut,
    PlanDimensionsIn,
    PlanGraphIn,
    PlanGraphOut,
    PlanSummary,
)
from app.services import outdoor_paths, routing
from app.services.minio_service import effective_photo_url
from app.services.structure_revision import bump_for_nodes, bump_for_plan

router = APIRouter(prefix="/admin", tags=["admin-graph"], dependencies=[Depends(get_current_admin)])


def _pixel_distance(x1: float, y1: float, x2: float, y2: float, resolution: float | None) -> float:
    """Euclidean distance in metres. Falls back to pixels if resolution is unset."""
    px = math.hypot(x2 - x1, y2 - y1)
    if resolution and resolution > 0:
        return round(px / resolution, 3)
    return round(px, 3)


def _display_name(user: User | None) -> str | None:
    """«Имя Ф.» из first_name/last_name, иначе email, иначе None."""
    if user is None:
        return None
    first, last = (user.first_name or "").strip(), (user.last_name or "").strip()
    if first and last:
        return f"{first} {last[0]}."
    return first or last or user.email or None


def _revision_meta(plan: Plan, db: Session) -> dict:
    by = db.get(User, plan.graph_updated_by_id) if plan.graph_updated_by_id else None
    return {
        "revision": plan.graph_revision or 0,
        "updated_at": plan.graph_updated_at.isoformat() if plan.graph_updated_at else None,
        "updated_by": _display_name(by),
    }


def _build_graph_out(plan: Plan, db: Session) -> PlanGraphOut:
    nodes = db.query(NavNode).filter(NavNode.plan_id == plan.id).order_by(NavNode.id).all()
    edges = (
        db.query(NavEdge)
        .join(NavEdge.from_node)
        .filter(NavNode.plan_id == plan.id)
        .order_by(NavEdge.id)
        .all()
    )
    objects = (
        db.query(Object)
        .filter(Object.plan_id == plan.id)
        .options(joinedload(Object.object_type))
        .order_by(Object.name)
        .all()
    )
    object_ids = [o.id for o in objects]
    entry_rows = (
        db.query(ObjectEntryNode)
        .filter(ObjectEntryNode.object_id.in_(object_ids))
        .all()
    ) if object_ids else []
    entry_map: dict[int, list[int]] = {}
    for row in entry_rows:
        entry_map.setdefault(row.object_id, []).append(row.nav_node_id)

    return PlanGraphOut(
        plan_id=plan.id,
        real_width=plan.real_width,
        real_height=plan.real_height,
        resolution=plan.resolution,
        editor_settings=plan.editor_settings,
        image_url=effective_photo_url(plan.photo_url, plan.minio_object_key),
        **_revision_meta(plan, db),
        nav_nodes=[
            NavNodeOut(id=n.id, x=n.x, y=n.y, name=n.name, node_type=n.node_type, lat=n.lat, lon=n.lon,
                       shaft_id=n.shaft_id, exit_zone=n.exit_zone)
            for n in nodes
        ],
        nav_edges=[
            NavEdgeOut(
                id=e.id,
                from_node_id=e.from_node_id,
                to_node_id=e.to_node_id,
                distance=e.distance,
                weight=e.weight,
                waypoints=e.waypoints,
            )
            for e in edges
        ],
        objects=[
            ObjectWithPolygonOut(
                id=o.id,
                name=o.name,
                description=o.description,
                object_type_id=o.object_type_id,
                object_type_name=o.object_type.name,
                polygon_points=o.polygon_points,
                nav_node_ids=entry_map.get(o.id, []),
            )
            for o in objects
        ],
    )


@router.patch("/plans/{plan_id}/dimensions", response_model=PlanGraphOut)
def patch_plan_dimensions(plan_id: int, payload: PlanDimensionsIn, db: Session = Depends(get_db)):
    """Update real_width / real_height / resolution without touching the nav graph."""
    plan = db.query(Plan).filter(Plan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    plan.real_width = payload.real_width
    plan.real_height = payload.real_height
    plan.resolution = payload.resolution
    bump_for_plan(db, plan_id)
    db.commit()
    db.refresh(plan)
    return _build_graph_out(plan, db)


# ── Cross-floor edge management ───────────────────────────────────────────────

TRANSITION_TYPES = {"stairs", "elevator", "passage"}


def _node_info(node: NavNode, db: Session) -> CrossFloorNodeInfo:
    plan = db.query(Plan).filter(Plan.id == node.plan_id).one()
    floor = db.query(Floor).filter(Floor.id == plan.floor_id).one()
    return CrossFloorNodeInfo(
        node_id=node.id,
        node_name=node.name,
        node_type=node.node_type,
        plan_id=node.plan_id,
        floor_id=floor.id,
        floor_name=floor.name,
        x=node.x,
        y=node.y,
    )


def _virtual_cross_floor_edges(db: Session) -> list[CrossFloorEdgeOut]:
    """
    Virtual cross-floor connections the router creates: stairs/elevator via the routing module's
    own grouping and cost (shaft, falling back to name), passages by (name, building).
    """
    PASSAGE_COST = 5.0

    rows = (
        db.query(NavNode, Floor.id, Floor.name, Floor.sort_order, Floor.level, Structure.name, Building.name)
        .join(Plan, NavNode.plan_id == Plan.id)
        .join(Floor, Plan.floor_id == Floor.id)
        .join(Structure, Floor.structure_id == Structure.id)
        .join(Building, Structure.building_id == Building.id)
        .filter(NavNode.node_type.in_(TRANSITION_TYPES))
        .all()
    )

    node_infos: dict[int, CrossFloorNodeInfo] = {}
    router_nodes: dict[int, routing._Node] = {}
    passages: dict[tuple, list[int]] = defaultdict(list)

    for nav_node, floor_id, floor_name, sort_order, level, structure_name, building_name in rows:
        node_infos[nav_node.id] = CrossFloorNodeInfo(
            node_id=nav_node.id, node_name=nav_node.name, node_type=nav_node.node_type,
            plan_id=nav_node.plan_id, floor_id=floor_id, floor_name=floor_name,
            x=nav_node.x, y=nav_node.y,
        )
        router_nodes[nav_node.id] = routing._Node(
            id=nav_node.id, plan_id=nav_node.plan_id, floor_id=floor_id, x=nav_node.x, y=nav_node.y,
            name=nav_node.name, node_type=nav_node.node_type, floor_name=floor_name,
            floor_sort_order=sort_order, structure_name=structure_name, building_name=building_name,
            shaft_id=nav_node.shaft_id, floor_level=level,
        )
        if nav_node.node_type == "passage" and nav_node.name:
            passages[(nav_node.name, building_name)].append(nav_node.id)

    result: list[CrossFloorEdgeOut] = []
    seen: set[tuple[int, int]] = set()
    virtual_id = -1

    def cost_of(a: int, b: int, is_passage: bool) -> float:
        return PASSAGE_COST if is_passage else routing.inter_floor_cost(router_nodes[a], router_nodes[b])

    for group, is_passage in [
        *[(g, False) for g in routing.vertical_groups(router_nodes)],
        *[(g, True) for g in passages.values()],
    ]:
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if node_infos[a].plan_id == node_infos[b].plan_id:
                    continue
                pair = (min(a, b), max(a, b))
                if pair in seen:
                    continue
                seen.add(pair)
                result.append(CrossFloorEdgeOut(
                    id=virtual_id, cost=cost_of(a, b, is_passage),
                    from_node=node_infos[a], to_node=node_infos[b],
                    is_virtual=True,
                ))
                virtual_id -= 1

    return result


@router.get("/cross-floor-edges", response_model=list[CrossFloorEdgeOut])
def list_cross_floor_edges(db: Session = Depends(get_db)):
    """Return explicit DB cross-floor edges plus virtual name-matched connections."""
    result: list[CrossFloorEdgeOut] = []

    for e in db.query(NavEdge).all():
        from_node = db.query(NavNode).filter(NavNode.id == e.from_node_id).one()
        to_node   = db.query(NavNode).filter(NavNode.id == e.to_node_id).one()
        if from_node.plan_id != to_node.plan_id:
            result.append(CrossFloorEdgeOut(
                id=e.id,
                cost=round(e.distance * e.weight, 2),
                from_node=_node_info(from_node, db),
                to_node=_node_info(to_node, db),
                is_virtual=False,
            ))

    result.extend(_virtual_cross_floor_edges(db))
    return result


@router.post("/cross-floor-edges", response_model=CrossFloorEdgeOut, status_code=201)
def create_cross_floor_edge(payload: CrossFloorEdgeIn, db: Session = Depends(get_db)):
    """Create an explicit cross-floor edge. Cost = distance × weight in Dijkstra."""
    from_node = db.query(NavNode).filter(NavNode.id == payload.from_node_id).one_or_none()
    to_node   = db.query(NavNode).filter(NavNode.id == payload.to_node_id).one_or_none()
    if not from_node:
        raise HTTPException(status_code=404, detail=f"Node {payload.from_node_id} not found")
    if not to_node:
        raise HTTPException(status_code=404, detail=f"Node {payload.to_node_id} not found")

    pair = (min(from_node.id, to_node.id), max(from_node.id, to_node.id))
    existing = db.query(NavEdge).filter(
        NavEdge.from_node_id == pair[0], NavEdge.to_node_id == pair[1]
    ).one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Edge already exists")

    edge = NavEdge(
        from_node_id=pair[0], to_node_id=pair[1],
        distance=payload.distance, weight=payload.weight,
    )
    db.add(edge)
    bump_for_nodes(db, [from_node.id, to_node.id])
    db.commit()
    db.refresh(edge)
    cost = round(edge.distance * edge.weight, 2)
    return CrossFloorEdgeOut(
        id=edge.id, cost=cost,
        from_node=_node_info(from_node, db),
        to_node=_node_info(to_node, db),
        is_virtual=False,
    )


@router.delete("/cross-floor-edges/{edge_id}", status_code=204)
def delete_cross_floor_edge(edge_id: int, db: Session = Depends(get_db)):
    edge = db.query(NavEdge).filter(NavEdge.id == edge_id).one_or_none()
    if not edge:
        raise HTTPException(status_code=404, detail="Edge not found")
    bump_for_nodes(db, [edge.from_node_id, edge.to_node_id])
    db.delete(edge)
    db.commit()


@router.get("/transition-plans", response_model=list[PlanSummary])
def list_plans_with_transitions(db: Session = Depends(get_db)):
    """
    Return all plans that have at least one stairs/elevator/passage node.
    Used by the editor to populate the cross-floor connection panel.
    """
    nodes = (
        db.query(NavNode)
        .filter(NavNode.node_type.in_(TRANSITION_TYPES))
        .order_by(NavNode.plan_id, NavNode.name)
        .all()
    )
    plan_ids = list({n.plan_id for n in nodes})
    plans = db.query(Plan).filter(Plan.id.in_(plan_ids)).all()

    result = []
    for plan in plans:
        floor = db.query(Floor).filter(Floor.id == plan.floor_id).one()
        plan_nodes = [n for n in nodes if n.plan_id == plan.id]
        result.append(PlanSummary(
            plan_id=plan.id,
            floor_id=floor.id,
            floor_name=floor.name,
            transition_nodes=[
                NavNodeOut(id=n.id, x=n.x, y=n.y, name=n.name, node_type=n.node_type, shaft_id=n.shaft_id)
                for n in plan_nodes
            ],
        ))
    return result


@router.get("/plans/{plan_id}/graph", response_model=PlanGraphOut)
def get_plan_graph(plan_id: int, db: Session = Depends(get_db)):
    plan = db.query(Plan).filter(Plan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    return _build_graph_out(plan, db)


def _carry_shaft_ids(old_nodes: list, new_nodes: list) -> dict[str, int]:
    """
    client_id нового узла → shaft_id старого. Сначала тот же тип и имя (ближайший по координатам),
    затем остаток — тот же тип в пределах MAX_SHIFT_PX (узел переименовали). Каждый старый узел — один раз.
    """
    max_shift_px = 40.0
    unused = list(old_nodes)
    result: dict[str, int] = {}

    def dist(o, n) -> float:
        return ((o.x - n.x) ** 2 + (o.y - n.y) ** 2) ** 0.5

    pending = []
    for n in new_nodes:
        cands = [o for o in unused if o.node_type == n.node_type and n.name and o.name == n.name]
        if cands:
            best = min(cands, key=lambda o: dist(o, n))
            unused.remove(best)
            result[n.client_id] = best.shaft_id
        else:
            pending.append(n)
    for n in pending:
        cands = [o for o in unused if o.node_type == n.node_type and dist(o, n) <= max_shift_px]
        if cands:
            best = min(cands, key=lambda o: dist(o, n))
            unused.remove(best)
            result[n.client_id] = best.shaft_id
    return result



def _existing_id(client_id: str) -> int | None:
    """Канонический десятичный client_id ('123', не '0123'/'+1'/' 1') → id узла; иначе None (UUID и т. п.)."""
    if client_id.isascii() and client_id.isdigit() and str(int(client_id)) == client_id:
        return int(client_id)
    return None


def _f4(v: float | None) -> float | None:
    """lat/lon хранятся как float4: сравниваем после такого же округления."""
    return None if v is None else struct.unpack("f", struct.pack("f", v))[0]


@router.put("/plans/{plan_id}/graph", response_model=PlanGraphOut)
def save_plan_graph(
    plan_id: int, payload: PlanGraphIn, db: Session = Depends(get_db), admin=Depends(get_current_admin),
):
    # Блокировка строки плана: параллельные PUT выстраиваются в очередь, второй видит уже новую ревизию
    plan = (
        db.query(Plan).filter(Plan.id == plan_id).with_for_update().populate_existing().one_or_none()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    if payload.base_revision is not None and not payload.force and payload.base_revision != plan.graph_revision:
        raise HTTPException(status_code=409, detail={
            "code": "graph_conflict",
            "message": "План уже изменён другим пользователем",
            "current_revision": plan.graph_revision,
            "updated_at": _revision_meta(plan, db)["updated_at"],
            "updated_by": _revision_meta(plan, db)["updated_by"],
        })

    # 1. Update plan metadata (only fields that were explicitly provided)
    if payload.real_width is not None:
        plan.real_width = payload.real_width
    if payload.real_height is not None:
        plan.real_height = payload.real_height
    if payload.resolution is not None:
        plan.resolution = payload.resolution
    if payload.editor_settings is not None:
        plan.editor_settings = payload.editor_settings

    # 1b. Validate shaft references before touching the graph: same structure, kind == node_type
    structure_id = db.query(Floor.structure_id).filter(Floor.id == plan.floor_id).scalar()
    shaft_ids = {n.shaft_id for n in payload.nav_nodes if n.shaft_id is not None}
    shafts = {sh.id: sh for sh in db.query(Shaft).filter(Shaft.id.in_(shaft_ids)).all()} if shaft_ids else {}
    for node_in in payload.nav_nodes:
        if node_in.shaft_id is None:
            continue
        shaft = shafts.get(node_in.shaft_id)
        if shaft is None:
            raise HTTPException(status_code=422, detail=f"Shaft {node_in.shaft_id} not found")
        if shaft.structure_id != structure_id:
            raise HTTPException(status_code=422, detail=f"Shaft {shaft.id} belongs to another structure")
        if shaft.kind != node_in.node_type:
            raise HTTPException(
                status_code=422,
                detail=f"Shaft {shaft.id} is {shaft.kind!r}, node {node_in.client_id!r} is {node_in.node_type!r}",
            )

    # 1c. Ссылки по client_id проверяем до изменений (ответ 422 — граф не тронут)
    all_cids = {n.client_id for n in payload.nav_nodes}
    # GET отдаёт и межпланные рёбра (ручные межэтажные) с from-концом на этом плане, редактор присылает
    # их обратно: ребро с концом-числовым id узла ДРУГОГО плана не принадлежит payload — пропускаем
    # (оно остаётся в БД как есть), а не отвечаем 422.
    foreign_cids: set[str] = set()
    maybe_foreign = {
        i for e in payload.nav_edges for c in (e.from_client_id, e.to_client_id)
        if c not in all_cids and (i := _existing_id(c)) is not None
    }
    if maybe_foreign:
        foreign_cids = {str(r[0]) for r in db.query(NavNode.id).filter(
            NavNode.id.in_(maybe_foreign), NavNode.plan_id != plan_id).all()}
    for edge_in in payload.nav_edges:
        ends = (edge_in.from_client_id, edge_in.to_client_id)
        if any(c in foreign_cids for c in ends) and all(c in all_cids or c in foreign_cids for c in ends):
            continue
        if edge_in.from_client_id not in all_cids or edge_in.to_client_id not in all_cids:
            raise HTTPException(
                status_code=422,
                detail=f"Edge references unknown client_id: "
                       f"{edge_in.from_client_id!r} → {edge_in.to_client_id!r}",
            )
    for op in payload.object_polygons:
        for client_id in op.nav_node_client_ids:
            if client_id not in all_cids:
                raise HTTPException(
                    status_code=422,
                    detail=f"nav_node_client_id {client_id!r} not found in this request's nodes",
                )

    # 2. Сохранение по разности. Идентичность узла — id: client_id, равный десятичному id СУЩЕСТВУЮЩЕГО
    # узла ЭТОГО плана (и не повторяющийся в payload), означает «тот же узел» → UPDATE с сохранением id.
    # Остальные (UUID, чужой/несуществующий/повторный числовой id) — новые узлы. Существующие узлы,
    # которых нет в payload, удаляются (рёбра, входы объектов, outdoor_link и межэтажные рёбра — каскадом).
    existing = {n.id: n for n in db.query(NavNode).filter(NavNode.plan_id == plan_id).all()}
    matched: dict[int, int] = {}   # индекс узла в payload → id существующего узла
    claimed: set[int] = set()
    for i, node_in in enumerate(payload.nav_nodes):
        nid = _existing_id(node_in.client_id)
        if nid is not None and nid in existing and nid not in claimed:
            matched[i] = nid
            claimed.add(nid)
    orphans = {nid: n for nid, n in existing.items() if nid not in claimed}
    fresh = [(i, n) for i, n in enumerate(payload.nav_nodes) if i not in matched]

    # Запасные эвристики (старые клиенты/скрипты без id): только «осиротевшие» старые узлы против
    # несопоставленных узлов payload — перенос shaft_id, exit_zone и уличных ссылок по имени+GPS.
    own_ids = set(existing)
    saved_links = outdoor_paths.snapshot_links(db, orphans)
    old_exits = {
        nid: (n.name, n.lat, n.lon, n.exit_zone) for nid, n in orphans.items() if n.node_type == "exit"
    }
    exit_match = outdoor_paths.match_points(
        {i: v[:3] for i, v in old_exits.items()},
        [(n.client_id, n.name, n.lat, n.lon) for _, n in fresh if n.node_type == "exit"],
    )
    carried_zone = {cid: old_exits[oid][3] for oid, cid in exit_match.items()}
    carried_shaft = _carry_shaft_ids(
        [n for n in orphans.values() if n.node_type in ("stairs", "elevator") and n.shaft_id is not None],
        [n for _, n in fresh if n.node_type in ("stairs", "elevator") and "shaft_id" not in n.model_fields_set],
    )

    # Что поменялось у сопоставленных узлов (нужно для bump соседей и проверки уличных ссылок)
    changed: set[int] = set()
    for i, nid in matched.items():
        n_in, old = payload.nav_nodes[i], existing[nid]
        if (n_in.x, n_in.y, n_in.name, n_in.node_type) != (old.x, old.y, old.name, old.node_type) \
                or _f4(n_in.lat) != _f4(old.lat) or _f4(n_in.lon) != _f4(old.lon) \
                or n_in.exit_zone not in (None, old.exit_zone) \
                or ("shaft_id" in n_in.model_fields_set and n_in.shaft_id != old.shaft_id):
            changed.add(nid)

    # Соседи через межпланные рёбра и уличные ссылки: у них меняется экспорт, если узел удалён/изменён
    touched = set(orphans) | changed
    if touched:
        neighbours = db.query(NavEdge.from_node_id, NavEdge.to_node_id).filter(
            NavEdge.from_node_id.in_(touched) | NavEdge.to_node_id.in_(touched)
        ).all()
        links = db.query(OutdoorLink.from_node_id, OutdoorLink.to_node_id).filter(
            OutdoorLink.from_node_id.in_(touched) | OutdoorLink.to_node_id.in_(touched)
        ).all()
        bump_for_nodes(db, {n for pair in (*neighbours, *links) for n in pair if n not in own_ids})

    if orphans:
        db.query(NavNode).filter(NavNode.id.in_(list(orphans))).delete(synchronize_session=False)
        for n in orphans.values():
            db.expunge(n)

    # 3. UPDATE сопоставленных и INSERT новых узлов; client_id → db id
    node_coords: dict[int, tuple[float, float]] = {}
    client_id_map: dict[str, int] = {}
    matched_cids: set[str] = set()
    new_ids: list[int] = []
    for i, node_in in enumerate(payload.nav_nodes):
        nid = matched.get(i)
        if nid is not None:
            node = existing[nid]
            node.x, node.y, node.name = node_in.x, node_in.y, node_in.name
            node.lat, node.lon = node_in.lat, node_in.lon
            if "shaft_id" in node_in.model_fields_set:
                node.shaft_id = node_in.shaft_id
            elif node_in.node_type not in ("stairs", "elevator") or node_in.node_type != node.node_type:
                node.shaft_id = None
            node.exit_zone = (
                (node_in.exit_zone or node.exit_zone or "outside") if node_in.node_type == "exit" else "outside"
            )
            node.node_type = node_in.node_type
            matched_cids.add(node_in.client_id)
        else:
            node = NavNode(
                plan_id=plan_id,
                x=node_in.x,
                y=node_in.y,
                name=node_in.name,
                node_type=node_in.node_type,
                lat=node_in.lat,
                lon=node_in.lon,
                shaft_id=(node_in.shaft_id if "shaft_id" in node_in.model_fields_set
                          else carried_shaft.get(node_in.client_id)),
                exit_zone=(node_in.exit_zone if node_in.node_type == "exit" else None)
                or carried_zone.get(node_in.client_id) or "outside",
            )
            db.add(node)
        db.flush()
        if node_in.client_id not in matched_cids or nid is not None:
            client_id_map[node_in.client_id] = node.id
        node_coords[node.id] = (node_in.x, node_in.y)
        if nid is None:
            new_ids.append(node.id)

    # 3b. Вернуть уличные ссылки осиротевших выходов на новые узлы; ссылки, концы которых оказались
    # в разных классах (сменили exit_zone / перестали быть выходом), снимаются.
    if saved_links:
        outdoor_paths.restore_links(
            db, saved_links, {oid: client_id_map[cid] for oid, cid in exit_match.items()}
        )
        db.flush()
    outdoor_paths.drop_cross_zone_links(db, [*new_ids, *changed])

    # 4. Рёбра по неупорядоченной паре концов: обновить / вставить / удалить. Рёбра на узлы других
    # планов (ручные межэтажные) в payload не входят и остаются.
    surviving = set(node_coords)
    old_edges = {}
    if surviving:
        for e in db.query(NavEdge).filter(
            NavEdge.from_node_id.in_(surviving), NavEdge.to_node_id.in_(surviving)
        ).all():
            old_edges[(e.from_node_id, e.to_node_id)] = e
    seen_pairs: set[tuple[int, int]] = set()
    for edge_in in payload.nav_edges:
        if edge_in.from_client_id in foreign_cids or edge_in.to_client_id in foreign_cids:
            continue
        from_id = client_id_map[edge_in.from_client_id]
        to_id = client_id_map[edge_in.to_client_id]
        pair = (min(from_id, to_id), max(from_id, to_id))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)

        x1, y1 = node_coords[pair[0]]
        x2, y2 = node_coords[pair[1]]
        wps = edge_in.waypoints or []
        # Compute length through waypoints (sum of consecutive segments).
        path = [(x1, y1), *((float(w["x"]), float(w["y"])) for w in wps), (x2, y2)]
        dist = sum(
            _pixel_distance(path[i][0], path[i][1], path[i + 1][0], path[i + 1][1], plan.resolution)
            for i in range(len(path) - 1)
        )

        edge = old_edges.get(pair)
        if edge is None:
            db.add(NavEdge(
                from_node_id=pair[0],
                to_node_id=pair[1],
                distance=dist,
                weight=edge_in.weight,
                waypoints=wps if wps else None,
            ))
        else:
            edge.distance = dist
            edge.weight = edge_in.weight
            edge.waypoints = wps if wps else None
    for pair, edge in old_edges.items():
        if pair not in seen_pairs:
            db.delete(edge)

    # 5. Входы объектов: у перечисленных в payload объектов записи соответствуют ему ровно; входы остальных
    # объектов (без полигона в редакторе) не трогаем — иначе объект остался бы без входов и пропал из маршрутов.
    if payload.object_polygons:
        object_ids = [op.object_id for op in payload.object_polygons]
        objects_by_id = {
            o.id: o
            for o in db.query(Object)
            .filter(Object.id.in_(object_ids), Object.plan_id == plan_id)
            .all()
        }
        db.query(ObjectEntryNode).filter(
            ObjectEntryNode.object_id.in_(object_ids)
        ).delete(synchronize_session=False)

        for op in payload.object_polygons:
            obj = objects_by_id.get(op.object_id)
            if obj is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Object {op.object_id} not found on plan {plan_id}",
                )
            if op.description is not None:
                obj.description = op.description
            obj.polygon_points = op.polygon_points
            seen_entry: set[int] = set()
            for client_id in op.nav_node_client_ids:
                db_node_id = client_id_map[client_id]
                if db_node_id not in seen_entry:
                    db.add(ObjectEntryNode(object_id=obj.id, nav_node_id=db_node_id))
                    seen_entry.add(db_node_id)

    # 6. Delete only the objects the editor explicitly removed (it saw them bound to a polygon and dropped it).
    # Never infer deletion from absence: the editor loads only objects with a polygon, so everything else on the
    # plan (no polygon yet, created through /admin/objects, created in another tab) must survive a save.
    listed_ids = {op.object_id for op in (payload.object_polygons or [])}
    to_delete = set(payload.deleted_object_ids or []) - listed_ids
    if to_delete:
        db.query(Object).filter(Object.plan_id == plan_id, Object.id.in_(to_delete)).delete(synchronize_session=False)

    bump_for_plan(db, plan_id)
    admin_id = getattr(admin, "id", None)
    plan.graph_revision = (plan.graph_revision or 0) + 1
    plan.graph_updated_at = func.now()
    plan.graph_updated_by_id = admin_id if isinstance(admin_id, int) else None
    db.commit()
    db.refresh(plan)
    return _build_graph_out(plan, db)
