"""
Оптимистичная блокировка графа: PUT /admin/plans/{id}/graph с base_revision / force, 409 graph_conflict,
гонка двух PUT на реальном PostgreSQL, что бампает plan.graph_revision, а что нет (fixture env из test_outdoor_pg.py).
"""
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_current_admin
from app.main import app
from app.models import NavNode, User
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401  (fixtures)
from tests.test_stable_ids_pg import _editor_payload, _get, _put

pytestmark = pytest.mark.pg


def _put_raw(client, plan, payload):
    return client.put(f"/admin/plans/{plan}/graph", json=payload)


def _graph_rev(Session, plan):
    with Session() as db:
        return db.execute(text("SELECT graph_revision FROM plan WHERE id=:i"), {"i": plan}).scalar()


def _as_admin(**attrs):
    app.dependency_overrides[get_current_admin] = lambda: SimpleNamespace(**attrs)


def test_get_exposes_revision_fields(env, ors):
    client, Session, ids = env
    g = _get(client, ids["S1"]["plan"])
    assert g["revision"] == 0 and g["updated_at"] is None and g["updated_by"] is None


def test_put_with_current_base_revision_bumps(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    p = {**_editor_payload(_get(client, plan)), "base_revision": 0}
    out = _put(client, plan, p)
    assert out["revision"] == 1 and out["updated_at"] is not None
    assert _get(client, plan)["revision"] == 1 and _graph_rev(Session, plan) == 1
    out = _put(client, plan, {**p, "base_revision": 1})
    assert out["revision"] == 2


def test_stale_base_revision_gives_409_and_changes_nothing(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    _as_admin(id=None, first_name="Иван", last_name="Петров", email="i@x.ru")
    _put(client, plan, {**_editor_payload(_get(client, plan)), "base_revision": 0})
    before = _get(client, plan)
    p = _editor_payload(before)
    p["nav_nodes"][0]["name"] = "Затирание"
    r = _put_raw(client, plan, {**p, "base_revision": 0})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "graph_conflict" and d["current_revision"] == 1
    assert d["message"] and d["updated_at"] == before["updated_at"]
    assert d["updated_by"] is None  # id=None у подменённого админа
    assert _get(client, plan) == before


def test_conflict_reports_author(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    with Session() as db:
        u = User(first_name="Иван", last_name="Петров", email="ivan@x.ru", hashed_password="x", is_admin=True)
        db.add(u)
        db.commit()
        uid = u.id
    _as_admin(id=uid)
    _put(client, plan, {**_editor_payload(_get(client, plan)), "base_revision": 0})
    assert _get(client, plan)["updated_by"] == "Иван П."
    r = _put_raw(client, plan, {**_editor_payload(_get(client, plan)), "base_revision": 0})
    assert r.status_code == 409 and r.json()["detail"]["updated_by"] == "Иван П."
    # пустые имена -> email
    with Session() as db:
        db.execute(text("UPDATE \"user\" SET first_name='', last_name='' WHERE id=:i"), {"i": uid})
        db.commit()
    assert _get(client, plan)["updated_by"] == "ivan@x.ru"


def test_put_without_base_revision_still_works(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    _put(client, plan, {**_editor_payload(_get(client, plan)), "base_revision": 0})
    out = _put(client, plan, _editor_payload(_get(client, plan)))
    assert out["revision"] == 2


def test_force_overrides_stale_revision(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    _put(client, plan, _editor_payload(_get(client, plan)))
    out = _put(client, plan, {**_editor_payload(_get(client, plan)), "base_revision": 0, "force": True})
    assert out["revision"] == 2


def test_missing_admin_attributes_do_not_crash(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]   # env подменяет админа на object() без атрибутов
    out = _put(client, plan, _editor_payload(_get(client, plan)))
    assert out["revision"] == 1 and out["updated_by"] is None


def test_race_exactly_one_wins(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    payload = {**_editor_payload(_get(client, plan)), "base_revision": 0}
    barrier = threading.Barrier(2)
    codes = []

    def worker():
        c = TestClient(app)
        barrier.wait()
        codes.append(_put_raw(c, plan, payload).status_code)

    ts = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 409]
    assert _graph_rev(Session, plan) == 1


def test_validation_error_does_not_bump(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    p = {**_editor_payload(_get(client, plan)), "base_revision": 0}
    p["nav_edges"][0]["to_client_id"] = "нет-такого"
    assert _put_raw(client, plan, p).status_code == 422
    assert _graph_rev(Session, plan) == 0


def test_shaft_with_node_ids_bumps_other_mutations_do_not(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    p = _editor_payload(_get(client, s1["plan"]))
    p["nav_nodes"].append({"client_id": "new1", "x": 5, "y": 5, "name": "Л1", "node_type": "stairs"})
    _put(client, s1["plan"], p)                      # revision S1 = 1
    with Session() as db:
        node = db.query(NavNode).filter(NavNode.plan_id == s1["plan"], NavNode.node_type == "stairs").one().id
    # без node_ids — не бампает
    r = client.post("/admin/shafts", json={"structure_id": s1["structure"], "kind": "stairs", "name": "Пустая"})
    assert r.status_code == 201
    assert _graph_rev(Session, s1["plan"]) == 1
    # с node_ids — бампает только затронутый план
    r = client.post("/admin/shafts", json={"structure_id": s1["structure"], "kind": "stairs", "name": "Ш1",
                                           "node_ids": [node]})
    assert r.status_code == 201
    assert _graph_rev(Session, s1["plan"]) == 2 and _graph_rev(Session, s2["plan"]) == 0
    # объекты, размеры, межэтажные рёбра — не бампают
    r = client.post("/admin/cross-floor-edges", json={"from_node_id": s1["room"], "to_node_id": s2["room"],
                                                      "distance": 7, "weight": 1})
    assert r.status_code == 201
    # отдельного эндпоинта размеров больше нет: размеры уходят вместе с графом
    assert client.patch(f"/admin/plans/{s2['plan']}/dimensions",
                        json={"real_width": 50, "real_height": 60, "resolution": 5}).status_code in (404, 405)
    with Session() as db:
        otype = db.execute(text("SELECT id FROM object_type LIMIT 1")).scalar()
    r = client.post("/admin/objects", json={"plan_id": s2["plan"], "object_type_id": otype, "name": "Новый"})
    assert r.status_code in (200, 201), r.text
    assert _graph_rev(Session, s1["plan"]) == 2 and _graph_rev(Session, s2["plan"]) == 0
