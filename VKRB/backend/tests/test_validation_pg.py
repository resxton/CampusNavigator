"""
Эндпоинты серверной валидации на ОДНОРАЗОВОМ PostgreSQL (fixture env из test_outdoor_pg.py: 3 плана,
у каждого комната+выход+ребро+объект со входом в комнату; пары выходов без уличных ссылок).
"""
import pytest

from app.api.deps import get_current_admin
from app.main import app
from app.models import NavEdge, NavNode, Object, ObjectEntryNode, ObjectType, OutdoorLink, Plan
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg


def _report(client, **params):
    r = client.get("/admin/validation", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _codes(report):
    return [i["code"] for i in report["issues"]]


def _add_orphan_object(Session, ids):
    """Помещение без входа на плане S1 и остров из комнаты с помещением на плане S2."""
    with Session() as db:
        otype = db.query(ObjectType).one()
        orphan = Object(plan_id=ids["S1"]["plan"], object_type_id=otype.id, name="Без входа")
        lone = NavNode(plan_id=ids["S2"]["plan"], x=500, y=500, name="Остров", node_type="room")
        db.add_all([orphan, lone])
        db.flush()
        island = Object(plan_id=ids["S2"]["plan"], object_type_id=otype.id, name="Недостижимая")
        db.add(island)
        db.flush()
        db.add(ObjectEntryNode(object_id=island.id, nav_node_id=lone.id))
        db.commit()
        return orphan.id, island.id, lone.id


def test_report_shape_and_sorting(env):
    client, Session, ids = env
    orphan, island, lone = _add_orphan_object(Session, ids)
    rep = _report(client)
    assert set(rep) == {"generated_at", "summary", "issues"}
    assert rep["summary"]["error"] == 2 and rep["summary"]["warning"] == 3 and rep["summary"]["info"] == 3
    assert _codes(rep).count("plan_without_image") == 3
    assert sum(rep["summary"].values()) == len(rep["issues"])
    sev = [i["severity"] for i in rep["issues"]]
    assert sev == sorted(sev, key={"error": 0, "warning": 1, "info": 2}.get)
    assert set(rep["issues"][0]) == {
        "code", "severity", "message", "hint", "structure_id", "structure_name", "building_name", "plan_id",
        "floor_id", "floor_name", "node_ids", "object_ids", "x", "y"}
    by = {i["code"]: i for i in rep["issues"] if i["severity"] == "error"}
    assert by["object_without_entry"]["object_ids"] == [orphan]
    assert by["object_without_entry"]["structure_id"] == ids["S1"]["structure"]
    assert by["object_without_entry"]["building_name"] == "Здание А" and by["object_without_entry"]["floor_name"] == "1 этаж"
    assert by["object_unreachable"]["object_ids"] == [island] and by["object_unreachable"]["node_ids"] == [lone]
    assert (by["object_unreachable"]["x"], by["object_unreachable"]["y"]) == (500, 500)
    assert _codes(rep).count("outdoor_link_missing") == 3


def test_clean_env_only_has_missing_links_then_none(env):
    client, Session, ids = env
    with Session() as db:
        db.query(Plan).update({Plan.photo_url: "http://img/plan.png"})
        db.commit()
    rep = _report(client)
    assert set(_codes(rep)) == {"outdoor_link_missing"} and rep["summary"]["warning"] == 3
    with Session() as db:
        a, b, c = (ids[k]["exit"] for k in ("S1", "S2", "S3"))
        for x, y in ((a, b), (a, c), (b, c)):
            db.add(OutdoorLink(from_node_id=min(x, y), to_node_id=max(x, y), distance_m=50, source="manual"))
        db.commit()
    rep = _report(client)
    assert rep["issues"] == [] and rep["summary"] == {"error": 0, "warning": 0, "info": 0}


def test_filters(env):
    client, Session, ids = env
    _add_orphan_object(Session, ids)
    assert {i["severity"] for i in _report(client, severity="error")["issues"]} == {"error"}
    both = _report(client, severity=["error", "warning"])
    assert {i["severity"] for i in both["issues"]} == {"error", "warning"}
    assert _report(client, code="object_without_entry")["summary"] == {"error": 1, "warning": 0, "info": 0}
    s1 = ids["S1"]["structure"]
    got = _report(client, structure_id=s1)["issues"]
    assert got and all(i["structure_id"] == s1 for i in got)
    assert _report(client, structure_id=s1, code="object_unreachable")["issues"] == []
    assert _report(client, structure_id=999999)["issues"] == []
    assert client.get("/admin/validation", params={"severity": "fatal"}).status_code == 422


def test_plan_validation(env):
    client, Session, ids = env
    orphan, island, lone = _add_orphan_object(Session, ids)
    r = client.get(f"/admin/plans/{ids['S1']['plan']}/validation")
    assert r.status_code == 200
    codes1 = _codes(r.json())
    assert "object_without_entry" in codes1 and "object_unreachable" not in codes1
    codes2 = _codes(client.get(f"/admin/plans/{ids['S2']['plan']}/validation").json())
    assert "object_unreachable" in codes2 and "object_without_entry" not in codes2
    # проблема-пара (outdoor_link_missing) затрагивает планы своих узлов, даже если plan_id у неё другой
    p3 = _codes(client.get(f"/admin/plans/{ids['S3']['plan']}/validation").json())
    assert p3.count("outdoor_link_missing") == 2
    assert client.get("/admin/plans/999999/validation").status_code == 404


def test_plan_without_scale_reported(env):
    client, Session, ids = env
    with Session() as db:
        db.get(Plan, ids["S3"]["plan"]).resolution = None
        db.commit()
    got = [i for i in _report(client)["issues"] if i["code"] == "plan_without_scale"]
    assert len(got) == 1 and got[0]["plan_id"] == ids["S3"]["plan"] and got[0]["severity"] == "error"


def test_requires_admin(env):
    client, _, ids = env
    app.dependency_overrides.pop(get_current_admin)
    try:
        assert client.get("/admin/validation").status_code == 401
        assert client.get(f"/admin/plans/{ids['S1']['plan']}/validation").status_code == 401
    finally:
        app.dependency_overrides[get_current_admin] = lambda: object()


def test_validation_is_read_only(env):
    client, Session, ids = env
    from sqlalchemy import text
    with Session() as db:
        before = db.execute(text("SELECT sum(content_revision) FROM structure")).scalar()
    _report(client)
    client.get(f"/admin/plans/{ids['S1']['plan']}/validation")
    with Session() as db:
        assert db.execute(text("SELECT sum(content_revision) FROM structure")).scalar() == before


def test_load_snapshot_uses_constant_number_of_queries(env):
    from sqlalchemy import event
    from app.services import validation
    _, Session, _ = env
    with Session() as db:
        count = []
        event.listen(db.get_bind(), "before_cursor_execute", lambda *a: count.append(1))
        validation.load_snapshot(db)
        assert len(count) == 9
