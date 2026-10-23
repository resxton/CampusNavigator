"""
Адаптер к Rust-ядру маршрутизации (модуль `navcore`, репозиторий navcore).

Ядро работает с данными, а не с БД: здесь строки БД превращаются в тот же JSON-формат структур, что отдаёт
`/mobile/offline/export`, и вызывается `navcore.Engine`. Тексты шагов, Дейкстра, сегменты — всё считает ядро;
Python-реализация (`routing.py`) остаётся эталоном для тестов и запасным вариантом.

Выбор движка: переменная окружения ROUTING_ENGINE = auto (по умолчанию: Rust, если модуль установлен) | rust | python.
"""

import json
import os
from collections import defaultdict
from typing import Optional

from sqlalchemy.orm import Session

from app.models import Building, Floor, NavEdge, NavNode, OutdoorLink, Plan, Structure
from app.services.minio_service import effective_photo_url

try:
    import navcore  # type: ignore
except ImportError:  # модуль не установлен (локальные тесты без сборки Rust)
    navcore = None


def engine_name() -> str:
    mode = os.getenv("ROUTING_ENGINE", "auto").lower()
    if mode == "python":
        return "python"
    if navcore is None:
        if mode == "rust":
            raise RuntimeError("ROUTING_ENGINE=rust, но модуль navcore не установлен")
        return "python"
    return "rust"


def build_exports(db: Session) -> list[dict]:
    """Все структуры из БД в формате экспорта (узлы/рёбра/этажи/планы/уличные ссылки)."""
    structures = {
        s.id: (s.name, b.name)
        for s, b in db.query(Structure, Building).join(Building, Structure.building_id == Building.id).all()
    }
    floors = db.query(Floor).all()
    plans = {p.floor_id: p for p in db.query(Plan).all()}
    plan_structure: dict[int, int] = {}
    exports: dict[int, dict] = {
        sid: {"structure_id": sid, "structure_name": names[0], "building_name": names[1], "floors": [],
              "nav_nodes": [], "nav_edges": [], "outdoor_links": []}
        for sid, names in structures.items()
    }
    for f in floors:
        plan = plans.get(f.id)
        if f.structure_id not in exports or plan is None:
            continue
        plan_structure[plan.id] = f.structure_id
        width = plan.real_width * plan.resolution if plan.real_width is not None and plan.resolution is not None else None
        height = plan.real_height * plan.resolution if plan.real_height is not None and plan.resolution is not None else None
        exports[f.structure_id]["floors"].append({
            "id": f.id, "name": f.name, "sort_order": f.sort_order, "level": f.level,
            "plan": {
                "id": plan.id,
                "photo_url": effective_photo_url(plan.photo_url, plan.minio_object_key),
                "real_width": plan.real_width,
                "image_pixel_width": width,
                "image_pixel_height": height,
            },
        })

    node_structure: dict[int, int] = {}
    for n in db.query(NavNode).all():
        sid = plan_structure.get(n.plan_id)
        if sid is None:
            continue
        node_structure[n.id] = sid
        exports[sid]["nav_nodes"].append({
            "id": n.id, "plan_id": n.plan_id, "x": n.x, "y": n.y, "name": n.name, "node_type": n.node_type,
            "lat": n.lat, "lon": n.lon, "shaft_id": n.shaft_id, "exit_zone": n.exit_zone or "outside",
        })
    for e in db.query(NavEdge).order_by(NavEdge.id).all():
        sid = node_structure.get(e.from_node_id)
        if sid is None:
            continue
        exports[sid]["nav_edges"].append({
            "id": e.id, "from_node_id": e.from_node_id, "to_node_id": e.to_node_id,
            "distance": e.distance, "weight": e.weight, "waypoints": e.waypoints,
        })
    links = db.query(OutdoorLink).order_by(OutdoorLink.id).all()
    if exports:
        first = next(iter(exports.values()))
        for l in links:
            first["outdoor_links"].append({
                "from_node_id": l.from_node_id, "to_node_id": l.to_node_id, "distance_m": l.distance_m,
                "blocked": bool(l.blocked), "path": l.path,
            })
    return list(exports.values())


def compute(db: Session, starts: list[int], ends: list[int], avoid_stairs: bool,
            from_object_id: Optional[int], to_object_id: Optional[int],
            from_node_id: Optional[int], to_node_id: Optional[int]):
    """Маршрут через Rust-ядро; возвращает routing.RouteData, ошибки — ValueError как у Python-версии."""
    from app.services import routing as py

    engine = navcore.Engine(json.dumps(build_exports(db)))
    query = {"from": {"kind": "nodes", "ids": starts}, "to": {"kind": "nodes", "ids": ends}, "avoid_stairs": avoid_stairs}
    try:
        data = json.loads(engine.route(json.dumps(query)))
    except navcore.RouteError as e:
        raise ValueError(e.args[1]) from None

    return py.RouteData(
        from_object_id=from_object_id, to_object_id=to_object_id,
        from_node_id=from_node_id, to_node_id=to_node_id,
        total_distance=data["total_distance"],
        steps=[py.RouteStepData(**s) for s in data["steps"]],
        segments=[py.PlanSegmentData(**s) for s in data["segments"]],
    )
