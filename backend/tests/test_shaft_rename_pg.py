"""Переименование шахты переименовывает все её узлы (у них одно название по задумке) на реальном PostgreSQL."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.models import Floor, NavNode, Plan
from tests.test_graph_lock_pg import _graph_rev
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg


def _make_shaft_on_two_floors(client, Session, ids):
    """Шахта «Л1» из лестниц на двух этажах структуры S1 + посторонняя лестница с тем же названием без шахты."""
    s1 = ids["S1"]
    with Session() as db:
        floor1 = db.get(Plan, s1["plan"]).floor_id
        floor2 = Floor(structure_id=s1["structure"], name="2 этаж", sort_order=2, level=2.0)
        db.add(floor2)
        db.flush()
        plan2 = Plan(floor_id=floor2.id, real_width=100, real_height=100, resolution=10)
        db.add(plan2)
        db.flush()
        a = NavNode(plan_id=s1["plan"], x=5, y=5, name="Л1", node_type="stairs")
        b = NavNode(plan_id=plan2.id, x=5, y=5, name="Л1", node_type="stairs")
        loose = NavNode(plan_id=plan2.id, x=50, y=50, name="Л1", node_type="stairs")   # не в шахте
        db.add_all([a, b, loose])
        db.commit()
        nodes = dict(a=a.id, b=b.id, loose=loose.id, plan2=plan2.id)
    r = client.post("/admin/shafts", json={"structure_id": s1["structure"], "kind": "stairs", "name": "Л1",
                                           "node_ids": [nodes["a"], nodes["b"]]})
    assert r.status_code == 201, r.text
    return r.json()["id"], nodes


def _name(Session, node_id):
    with Session() as db:
        return db.get(NavNode, node_id).name


def _content_revision(Session, structure_id):
    with Session() as db:
        return db.execute(text("SELECT content_revision FROM structure WHERE id=:i"), {"i": structure_id}).scalar()


def test_rename_renames_every_node_of_the_shaft_only(env, ors):
    client, Session, ids = env
    shaft_id, n = _make_shaft_on_two_floors(client, Session, ids)
    r = client.patch(f"/admin/shafts/{shaft_id}", json={"name": "Лестница А"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Лестница А"
    assert _name(Session, n["a"]) == "Лестница А" and _name(Session, n["b"]) == "Лестница А"
    assert _name(Session, n["loose"]) == "Л1", "лестница вне шахты не затрагивается"


def test_rename_bumps_plans_of_changed_nodes_and_structure_revision(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    shaft_id, n = _make_shaft_on_two_floors(client, Session, ids)
    before = (_graph_rev(Session, s1["plan"]), _graph_rev(Session, n["plan2"]), _graph_rev(Session, s2["plan"]))
    content_before = _content_revision(Session, s1["structure"])
    assert client.patch(f"/admin/shafts/{shaft_id}", json={"name": "Лестница А"}).status_code == 200
    # открытый редактор любого из этих планов получит 409, а не вернёт старые имена при сохранении
    assert _graph_rev(Session, s1["plan"]) == before[0] + 1
    assert _graph_rev(Session, n["plan2"]) == before[1] + 1
    assert _graph_rev(Session, s2["plan"]) == before[2], "чужая структура не затрагивается"
    assert _content_revision(Session, s1["structure"]) > content_before   # офлайн-клиенты увидят обновление


def test_rename_to_same_name_does_not_bump_graph_revision(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    shaft_id, n = _make_shaft_on_two_floors(client, Session, ids)
    before = (_graph_rev(Session, s1["plan"]), _graph_rev(Session, n["plan2"]))
    assert client.patch(f"/admin/shafts/{shaft_id}", json={"name": "Л1"}).status_code == 200
    assert (_graph_rev(Session, s1["plan"]), _graph_rev(Session, n["plan2"])) == before


def test_rename_conflict_changes_nothing(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    shaft_id, n = _make_shaft_on_two_floors(client, Session, ids)
    other = client.post("/admin/shafts", json={"structure_id": s1["structure"], "kind": "stairs", "name": "Занято"})
    assert other.status_code == 201
    before = (_graph_rev(Session, s1["plan"]), _name(Session, n["a"]))
    assert client.patch(f"/admin/shafts/{shaft_id}", json={"name": "Занято"}).status_code == 409
    assert (_graph_rev(Session, s1["plan"]), _name(Session, n["a"])) == before, "откат: ни имён, ни ревизий"
