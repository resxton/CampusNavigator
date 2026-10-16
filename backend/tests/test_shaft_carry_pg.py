"""
Сохранение графа плана пересоздаёт узлы; shaft_id лестниц/лифтов не должен теряться, если редактор его
не прислал (старый редактор о шахтах не знает). Без этого этаж отрезается от остальных (узел без
шахты не соединяется с узлами шахты). На ОДНОРАЗОВОМ PostgreSQL, как test_outdoor_pg.py.
"""
import pytest

from app.models import NavNode
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg


def _put(client, plan_id, stairs, extra_nodes=()):
    return client.put(f"/admin/plans/{plan_id}/graph", json={
        "nav_nodes": [{"client_id": "r", "x": 0, "y": 0, "name": "Комн", "node_type": "room"},
                      {"client_id": "s", **stairs}, *extra_nodes],
        "nav_edges": [{"from_client_id": "r", "to_client_id": "s"}],
        "object_polygons": [],
    })


def _stairs_nodes(Session, plan_id):
    with Session() as db:
        return {n.name: n.shaft_id for n in db.query(NavNode).filter(
            NavNode.plan_id == plan_id, NavNode.node_type == "stairs").all()}


def _shaft(client, structure_id, name="Лест-А"):
    r = client.post("/admin/shafts", json={"structure_id": structure_id, "kind": "stairs", "name": name})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_shaft_id_survives_a_save_that_does_not_send_it(env, ors):
    client, Session, ids = env
    plan, sid = ids["S1"]["plan"], ids["S1"]["structure"]
    shaft = _shaft(client, sid)
    node = {"x": 100, "y": 100, "name": "Лест-А", "node_type": "stairs"}

    assert _put(client, plan, {**node, "shaft_id": shaft}).status_code == 200     # явно прислан
    assert _stairs_nodes(Session, plan) == {"Лест-А": shaft}

    assert _put(client, plan, node).status_code == 200                            # поля нет → перенос
    assert _stairs_nodes(Session, plan) == {"Лест-А": shaft}

    assert _put(client, plan, {**node, "x": 160, "y": 90}).status_code == 200     # сдвинут → по имени
    assert _stairs_nodes(Session, plan) == {"Лест-А": shaft}

    assert _put(client, plan, {**node, "name": "Лест-Я", "x": 165, "y": 92}).status_code == 200   # переименован → по месту
    assert _stairs_nodes(Session, plan) == {"Лест-Я": shaft}


def test_explicit_null_detaches_the_node_from_its_shaft(env, ors):
    client, Session, ids = env
    plan, sid = ids["S1"]["plan"], ids["S1"]["structure"]
    shaft = _shaft(client, sid)
    node = {"x": 100, "y": 100, "name": "Лест-А", "node_type": "stairs"}
    _put(client, plan, {**node, "shaft_id": shaft})
    assert _put(client, plan, {**node, "shaft_id": None}).status_code == 200      # осознанно открепили
    assert _stairs_nodes(Session, plan) == {"Лест-А": None}


def test_new_unrelated_stairs_do_not_inherit_a_shaft(env, ors):
    client, Session, ids = env
    plan, sid = ids["S1"]["plan"], ids["S1"]["structure"]
    shaft = _shaft(client, sid)
    node = {"x": 100, "y": 100, "name": "Лест-А", "node_type": "stairs"}
    _put(client, plan, {**node, "shaft_id": shaft})
    far = {"client_id": "n", "x": 900, "y": 900, "name": "Другая", "node_type": "stairs"}
    assert _put(client, plan, node, [far]).status_code == 200
    assert _stairs_nodes(Session, plan) == {"Лест-А": shaft, "Другая": None}
