"""Одинаковое название помещения в структуре: 409 object_name_taken, подтверждение через allow_duplicate (fixture env из test_outdoor_pg.py)."""
import pytest
from sqlalchemy import text

from app.models import Floor, Object, Plan
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg


def _second_floor_plan(Session, structure_id):
    with Session() as db:
        floor = Floor(structure_id=structure_id, name="2 этаж", sort_order=2, level=2.0)
        db.add(floor)
        db.flush()
        plan = Plan(floor_id=floor.id, real_width=100, real_height=100, resolution=10)
        db.add(plan)
        db.commit()
        return plan.id


def _otype(Session):
    with Session() as db:
        return db.execute(text("SELECT id FROM object_type LIMIT 1")).scalar()


def _post(client, Session, plan, name, **extra):
    return client.post("/admin/objects", json={"plan_id": plan, "object_type_id": _otype(Session), "name": name, **extra})


def test_same_name_in_another_floor_of_the_structure_is_a_409_with_the_place(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    plan2 = _second_floor_plan(Session, s1["structure"])
    first = _post(client, Session, plan2, "235л")
    assert first.status_code == 201
    r = _post(client, Session, s1["plan"], "235л")            # то же название на другом этаже той же структуры
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "object_name_taken"
    assert [e["floor_name"] for e in d["existing"]] == ["2 этаж"] and d["existing"][0]["id"] == first.json()["id"]


def test_case_and_edge_spaces_do_not_make_a_name_different(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    assert _post(client, Session, s1["plan"], "Лекторий-А").status_code == 201
    assert _post(client, Session, s1["plan"], "  лекторий-а ").status_code == 409


def test_allow_duplicate_creates_it_on_purpose(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    plan2 = _second_floor_plan(Session, s1["structure"])
    assert _post(client, Session, s1["plan"], "Туалет-1-м").status_code == 201
    r = _post(client, Session, plan2, "Туалет-1-м", allow_duplicate=True)
    assert r.status_code == 201
    with Session() as db:
        assert db.query(Object).filter(Object.name == "Туалет-1-м").count() == 2


def test_another_structure_may_reuse_the_name(env, ors):
    client, Session, ids = env
    assert _post(client, Session, ids["S1"]["plan"], "Общее").status_code == 201
    assert _post(client, Session, ids["S2"]["plan"], "Общее").status_code == 201   # S2 — другая структура


def test_rename_to_a_taken_name_is_a_409_but_other_edits_are_not(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    a = _post(client, Session, s1["plan"], "Ауд-1").json()
    b = _post(client, Session, s1["plan"], "Ауд-2").json()
    otype = _otype(Session)
    # переименование в занятое
    r = client.patch(f"/admin/objects/{b['id']}", json={"object_type_id": otype, "name": "ауд-1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "object_name_taken"
    # осознанное
    assert client.patch(f"/admin/objects/{b['id']}", json={"object_type_id": otype, "name": "ауд-1", "allow_duplicate": True}).status_code == 200
    # теперь это дубль, но правка ОПИСАНИЯ (то же название) не должна упираться в 409
    r = client.patch(f"/admin/objects/{b['id']}", json={"object_type_id": otype, "name": "ауд-1", "description": "новое"})
    assert r.status_code == 200 and r.json()["description"] == "новое"
    # а у объекта без конфликта своё же название — не повод для 409
    assert client.patch(f"/admin/objects/{a['id']}", json={"object_type_id": otype, "name": "Ауд-1"}).status_code == 200
