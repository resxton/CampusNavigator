"""
Дифференциальный тест: сохранение графа по разности (save_plan_graph) против эталона — прежней
реализации с полным пересозданием (tests/reference/graph_v1.py:save_graph_v1). Один и тот же поток
случайных правок (seed фиксирован) применяется к двум одинаковым БД; после КАЖДОГО шага граф по
СОДЕРЖИМОМУ должен совпасть (id при этом различаются). На одноразовом PostgreSQL.
"""
import random
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_current_admin, get_db
from app.db.migrate import run_migrations
from app.main import app
from app.models import (Building, Campus, Floor, NavEdge, NavNode, Object, ObjectEntryNode, ObjectType, Plan,
                        Structure)
from app.schemas.graph import PlanGraphIn
from tests.reference.graph_v1 import save_graph_v1
from tests.test_pg_integration import _db_url, admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg

TYPES = ["room", "corridor", "door", "exit", "stairs", "elevator"]
GPS = [(55.7650, 37.6850), (55.7651, 37.6853), (55.7655, 37.6860)]


def _seed(make_db):
    name = make_db()
    eng = create_engine(_db_url(name))
    assert run_migrations(eng, attempts=2, delay=0.1) == "created"
    Session = sessionmaker(bind=eng)
    with Session() as db:
        campus = Campus(name="К")
        b = Building(campus=campus, name="А")
        db.add(campus)
        db.flush()
        st = Structure(building_id=b.id, name="S")
        db.add(st)
        db.flush()
        fl = Floor(structure_id=st.id, name="1", sort_order=1, level=1.0)
        db.add(fl)
        db.flush()
        plan = Plan(floor_id=fl.id, real_width=100, real_height=100, resolution=8)
        ot = ObjectType(name="Помещение")
        db.add_all([plan, ot])
        db.flush()
        for i in range(3):
            db.add(Object(plan_id=plan.id, object_type_id=ot.id, name=f"Объект-{i}"))
        db.commit()
        pid = plan.id
    return eng, Session, pid


def _state(Session, plan_id):
    """Содержимое графа плана без id."""
    with Session() as db:
        nodes = db.query(NavNode).filter(NavNode.plan_id == plan_id).all()
        by_id = {n.id: n for n in nodes}
        key = lambda n: (n.x, n.y, n.name, n.node_type, n.lat, n.lon, n.shaft_id, n.exit_zone)  # noqa: E731
        node_set = sorted(map(key, nodes), key=repr)
        edges = sorted(
            (tuple(sorted((key(by_id[e.from_node_id]), key(by_id[e.to_node_id])), key=repr)),
             e.distance, e.weight, repr(e.waypoints))
            for e in db.query(NavEdge).filter(NavEdge.from_node_id.in_(by_id), NavEdge.to_node_id.in_(by_id)).all()
        )
        objs = {o.id: o for o in db.query(Object).filter(Object.plan_id == plan_id).all()}
        entries = sorted(
            (objs[r.object_id].name, key(by_id[r.nav_node_id]))
            for r in db.query(ObjectEntryNode).filter(ObjectEntryNode.object_id.in_(objs)).all()
        )
        polys = sorted((o.name, repr(o.polygon_points), o.description) for o in objs.values())
        return node_set, edges, entries, polys


def _random_payload(rng: random.Random, graph: dict) -> dict:
    """Правка текущего состояния (как сделал бы редактор) → payload."""
    nodes = [{"client_id": str(n["id"]), **{k: n[k] for k in ("x", "y", "name", "node_type", "lat", "lon",
                                                                "shaft_id", "exit_zone")}}
             for n in graph["nav_nodes"]]
    edges = [{"from_client_id": str(e["from_node_id"]), "to_client_id": str(e["to_node_id"]),
              "weight": e["weight"], "waypoints": e["waypoints"]} for e in graph["nav_edges"]]
    for n in nodes:   # шахтные поля тут не нужны: в эталоне перенос эвристикой, в новой — по id
        n.pop("shaft_id")
    for _ in range(rng.randint(1, 4)):
        op = rng.choice(["move", "rename", "add", "delete", "edge+", "edge-", "wp", "weight", "retype", "gps"])
        if op == "add" or not nodes:
            t = rng.choice(TYPES)
            n = {"client_id": str(uuid.UUID(int=rng.getrandbits(128))), "x": rng.randint(0, 800) / 2,
                 "y": rng.randint(0, 800) / 2, "name": rng.choice([None, f"Т{rng.randint(0, 99)}"]), "node_type": t}
            if t == "exit":
                n["lat"], n["lon"] = rng.choice(GPS)
                n["exit_zone"] = rng.choice(["inside", "outside"])
            nodes.append(n)
        elif op == "move":
            n = rng.choice(nodes)
            n["x"], n["y"] = rng.randint(0, 800) / 2, rng.randint(0, 800) / 2
        elif op == "rename":
            rng.choice(nodes)["name"] = f"Имя{rng.randint(0, 99)}"
        elif op == "delete":
            gone = rng.choice(nodes)["client_id"]
            nodes = [n for n in nodes if n["client_id"] != gone]
            edges = [e for e in edges if gone not in (e["from_client_id"], e["to_client_id"])]
        elif op == "edge+" and len(nodes) > 1:
            a, b = rng.sample(nodes, 2)
            edges.append({"from_client_id": a["client_id"], "to_client_id": b["client_id"],
                          "weight": rng.choice([1.0, 1.5, 3.0]), "waypoints": None})
        elif op == "edge-" and edges:
            edges.pop(rng.randrange(len(edges)))
        elif op == "wp" and edges:
            e = rng.choice(edges)
            e["waypoints"] = rng.choice([None, [{"x": rng.randint(0, 300), "y": rng.randint(0, 300)}
                                                for _ in range(rng.randint(1, 3))]])
        elif op == "weight" and edges:
            rng.choice(edges)["weight"] = rng.choice([1.0, 2.0, 0.5])
        elif op == "retype":
            n = rng.choice(nodes)
            n["node_type"] = rng.choice(["room", "corridor", "door", "exit"])
            if n["node_type"] == "exit":
                n["lat"], n["lon"] = rng.choice(GPS)
                n["exit_zone"] = "outside"
        elif op == "gps":
            n = rng.choice(nodes)
            n["lat"], n["lon"] = rng.choice(GPS + [(None, None)])
    cids = [n["client_id"] for n in nodes]
    polygons, deleted = [], []
    for o in graph["objects"]:
        if rng.random() < 0.1:
            deleted.append(o["id"])   # редактор убрал объект: удаляется только явно названный
            continue
        pts = o["polygon_points"] or rng.choice([None, [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 10}]])
        entry = [c for c in cids if rng.random() < 0.15]
        polygons.append({"object_id": o["id"], "description": rng.choice([None, "д"]),
                         "polygon_points": pts, "nav_node_client_ids": entry})
    return {"nav_nodes": nodes, "nav_edges": edges, "object_polygons": polygons, "deleted_object_ids": deleted}


@pytest.mark.parametrize("seed", [20260101 + i for i in range(6)])
def test_diff_save_matches_full_recreate_reference(make_db, seed):
    eng_a, SessA, plan_a = _seed(make_db)
    eng_b, SessB, plan_b = _seed(make_db)
    assert plan_a == plan_b

    def override_db():
        db = SessA()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_admin] = lambda: object()
    client = TestClient(app)
    try:
        rng = random.Random(seed)
        graph = client.get(f"/admin/plans/{plan_a}/graph").json()
        for step in range(15):
            payload = _random_payload(rng, graph)
            r = client.put(f"/admin/plans/{plan_a}/graph", json=payload)
            assert r.status_code == 200, (step, r.text)
            graph = r.json()
            with SessB() as db:
                save_graph_v1(db, plan_b, PlanGraphIn.model_validate(payload))
            assert _state(SessA, plan_a) == _state(SessB, plan_b), f"seed {seed}, шаг {step}"
    finally:
        app.dependency_overrides.clear()
        eng_a.dispose()
        eng_b.dispose()
