"""
ЭТАЛОН: прежняя реализация PUT /admin/plans/{id}/graph (полное пересоздание узлов и рёбер плана),
дословно из git (до перехода на сохранение по разности). Нужна только дифференциальному тесту
tests/test_graph_diff_pg.py: итоговый граф по содержимому новой реализации должен совпадать с эталоном.
"""
import math

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Floor, NavEdge, NavNode, Object, ObjectEntryNode, Plan, Shaft
from app.schemas.graph import PlanGraphIn
from app.services import outdoor_paths
from app.services.structure_revision import bump_for_nodes, bump_for_plan


def _pixel_distance(x1: float, y1: float, x2: float, y2: float, resolution: float | None) -> float:
    px = math.hypot(x2 - x1, y2 - y1)
    if resolution and resolution > 0:
        return round(px / resolution, 3)
    return round(px, 3)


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



def save_graph_v1(db: Session, plan_id: int, payload: PlanGraphIn) -> None:
    plan = db.query(Plan).filter(Plan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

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

    # 2. Full replace of nav graph: delete existing nodes (edges cascade-delete).
    # Cross-plan edges die with them, which also changes the OTHER end's export.
    own_node_ids = [r[0] for r in db.query(NavNode.id).filter(NavNode.plan_id == plan_id).all()]
    if own_node_ids:
        neighbours = db.query(NavEdge.from_node_id, NavEdge.to_node_id).filter(
            NavEdge.from_node_id.in_(own_node_ids) | NavEdge.to_node_id.in_(own_node_ids)
        ).all()
        own = set(own_node_ids)
        bump_for_nodes(db, {n for pair in neighbours for n in pair if n not in own})
    # Уличные переходы (outdoor_link) держатся за id узлов и каскадно удалились бы вместе с ними:
    # снимаем их до удаления, пересоздаём на новых exit-узлах ниже (шаг 3b); второй конец ссылки
    # лежит в другой структуре, id этого конца в её экспорте меняется — бампим и её.
    saved_links = outdoor_paths.snapshot_links(db, own_node_ids)
    # Выходы плана до пересоздания: сопоставляем с выходами из payload (имя + GPS), чтобы перенести
    # exit_zone (если редактор его не прислал) и ссылки на новые id.
    old_exits = {
        n.id: (n.name, n.lat, n.lon, n.exit_zone)
        for n in db.query(NavNode).filter(NavNode.plan_id == plan_id, NavNode.node_type == "exit").all()
    }
    exit_match = outdoor_paths.match_points(
        {i: v[:3] for i, v in old_exits.items()},
        [(n.client_id, n.name, n.lat, n.lon) for n in payload.nav_nodes if n.node_type == "exit"],
    )
    carried_zone = {cid: old_exits[oid][3] for oid, cid in exit_match.items()}
    # Шахты лестниц/лифтов: редактор их не присылает (поле отсутствует) — переносим со старых узлов,
    # иначе пересохранённый этаж потеряет связь с остальными этажами. Явный null = открепить.
    carried_shaft = _carry_shaft_ids(
        db.query(NavNode).filter(
            NavNode.plan_id == plan_id, NavNode.node_type.in_(("stairs", "elevator")),
            NavNode.shaft_id.isnot(None)).all(),
        [n for n in payload.nav_nodes
         if n.node_type in ("stairs", "elevator") and "shaft_id" not in n.model_fields_set],
    )
    bump_for_nodes(db, {
        n for l in saved_links for n in (l.from_node_id, l.to_node_id) if n not in l.own_keys
    })
    db.query(NavNode).filter(NavNode.plan_id == plan_id).delete(synchronize_session=False)

    # 3. Insert new nodes and build client_id → db_id mapping
    node_coords: dict[int, tuple[float, float]] = {}  # db_id → (x, y) for distance calc
    client_id_map: dict[str, int] = {}
    for node_in in payload.nav_nodes:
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
        client_id_map[node_in.client_id] = node.id
        node_coords[node.id] = (node_in.x, node_in.y)

    # 3b. Restore outdoor links onto the recreated exit nodes (matched by name + GPS); links whose
    # ends ended up in different classes (editor changed exit_zone) are dropped.
    if saved_links:
        outdoor_paths.restore_links(
            db, saved_links, {oid: client_id_map[cid] for oid, cid in exit_match.items()}
        )
        db.flush()
        outdoor_paths.drop_cross_zone_links(db, client_id_map.values())

    # 4. Insert edges, resolving client_ids → db ids
    seen_pairs: set[tuple[int, int]] = set()
    for edge_in in payload.nav_edges:
        from_id = client_id_map.get(edge_in.from_client_id)
        to_id = client_id_map.get(edge_in.to_client_id)
        if from_id is None or to_id is None:
            raise HTTPException(
                status_code=422,
                detail=f"Edge references unknown client_id: "
                       f"{edge_in.from_client_id!r} → {edge_in.to_client_id!r}",
            )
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

        db.add(NavEdge(
            from_node_id=pair[0],
            to_node_id=pair[1],
            distance=dist,
            weight=edge_in.weight,
            waypoints=wps if wps else None,
        ))

    # 5. Update polygon geometry and entry points for listed objects
    if payload.object_polygons:
        object_ids = [op.object_id for op in payload.object_polygons]
        objects_by_id = {
            o.id: o
            for o in db.query(Object)
            .filter(Object.id.in_(object_ids), Object.plan_id == plan_id)
            .all()
        }
        # Clear old entry nodes for affected objects in one shot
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
                db_node_id = client_id_map.get(client_id)
                if db_node_id is None:
                    raise HTTPException(
                        status_code=422,
                        detail=f"nav_node_client_id {client_id!r} not found in this request's nodes",
                    )
                if db_node_id not in seen_entry:
                    db.add(ObjectEntryNode(object_id=obj.id, nav_node_id=db_node_id))
                    seen_entry.add(db_node_id)

    # 6. Delete objects on this plan that are no longer bound to a polygon
    listed_ids = {op.object_id for op in (payload.object_polygons or [])}
    q = db.query(Object).filter(Object.plan_id == plan_id)
    if listed_ids:
        q = q.filter(~Object.id.in_(listed_ids))
    q.delete(synchronize_session=False)

    # Узлы пересоздаются заново, а у соседних структур могут быть межструктурные рёбра
    # на старые узлы (они каскадно удалены) — бампим и текущую структуру.
    bump_for_plan(db, plan_id)
    db.commit()
    db.refresh(plan)
