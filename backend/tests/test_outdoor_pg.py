"""
Уличные переходы на ОДНОРАЗОВОМ PostgreSQL (как test_pg_integration.py, тот же VKRB_TEST_PG_ADMIN_URL):
миграция 0004, recompute с мок-ORS, админ-API, маршрут из БД, офлайн-экспорт и главное —
сохранение графа плана (id узлов пересоздаются) не теряет outdoor_link. Сеть ORS подменена.
"""
import urllib.request

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_current_admin, get_db
from app.db.migrate import run_migrations
from app.main import app
from app.models import (Building, Campus, Floor, NavEdge, NavNode, Object, ObjectEntryNode, ObjectType,
                        OutdoorLink, Plan, Structure)
from app.services import outdoor_paths as op
from app.services import routing
from tests.test_pg_integration import _db_url, admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg

SECRET = "test-key-SECRET-0123456789"
EXITS = {  # structure -> (building, lat, lon, name)
    "S1": ("Здание А", 55.7650, 37.6850, "Выход А1"),
    "S2": ("Здание А", 55.7652, 37.6853, "Выход А2"),
    "S3": ("Здание Б", 55.7660, 37.6870, "Выход Б1"),
}


def _ors_body(distance, coords):
    import json
    return json.dumps({"features": [{
        "properties": {"summary": {"distance": distance, "duration": distance * 0.72}},
        "geometry": {"coordinates": [[c[1], c[0]] for c in coords]},
    }]}).encode()


class FakeOrs:
    """Мок HTTP: расстояние = 1000 + порядковый номер запроса, путь = две точки запроса."""
    def __init__(self):
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        import json
        coords = json.loads(body)["coordinates"]
        self.calls.append(coords)
        (lo1, la1), (lo2, la2) = coords
        return op.HttpResponse(200, _ors_body(1000.0 + len(self.calls), [(la1, lo1), (la2, lo2)]))


@pytest.fixture
def ors(monkeypatch):
    fake = FakeOrs()
    real = op.OrsClient
    monkeypatch.setattr(op, "OrsClient", lambda: real(SECRET, http_post=fake, min_interval_s=0, sleep=lambda s: None))
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    return fake


@pytest.fixture
def env(make_db):
    """Свежая БД из миграций + 3 структуры (2 в одном здании, 1 в другом) с GPS-выходами."""
    name = make_db()
    eng = create_engine(_db_url(name))
    assert run_migrations(eng, attempts=2, delay=0.1) == "created"
    Session = sessionmaker(bind=eng)
    ids = {}
    with Session() as db:
        campus = Campus(name="К")
        buildings = {n: Building(campus=campus, name=n) for n in ("Здание А", "Здание Б")}
        db.add(campus)
        db.flush()
        otype = ObjectType(name="Помещение")
        db.add(otype)
        for key, (bname, lat, lon, ename) in EXITS.items():
            st = Structure(building_id=buildings[bname].id, name=key)
            db.add(st)
            db.flush()
            fl = Floor(structure_id=st.id, name="1 этаж", sort_order=1, level=1.0)
            db.add(fl)
            db.flush()
            plan = Plan(floor_id=fl.id, real_width=100, real_height=100, resolution=10)
            db.add(plan)
            db.flush()
            room = NavNode(plan_id=plan.id, x=0, y=0, name=f"Комн-{key}", node_type="room")
            ex = NavNode(plan_id=plan.id, x=100, y=0, name=ename, node_type="exit", lat=lat, lon=lon)
            db.add_all([room, ex])
            db.flush()
            db.add(NavEdge(from_node_id=room.id, to_node_id=ex.id, distance=10, weight=1))
            obj = Object(plan_id=plan.id, object_type_id=otype.id, name=f"Комн-{key}")
            db.add(obj)
            db.flush()
            db.add(ObjectEntryNode(object_id=obj.id, nav_node_id=room.id))
            ids[key] = dict(structure=st.id, plan=plan.id, room=room.id, exit=ex.id, obj=obj.id)
        db.commit()

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_admin] = lambda: object()
    yield TestClient(app), Session, ids
    app.dependency_overrides.clear()
    eng.dispose()


def _rev(Session, sid):
    with Session() as db:
        return db.execute(text("SELECT content_revision FROM structure WHERE id=:i"), {"i": sid}).scalar()


def _links(Session):
    with Session() as db:
        return [(l.id, l.from_node_id, l.to_node_id, l.distance_m, l.source, l.blocked, l.path)
                for l in db.query(OutdoorLink).order_by(OutdoorLink.id)]


def test_recompute_without_key_is_503_with_clear_message(env, monkeypatch):
    client, _, _ = env
    monkeypatch.setattr(op.settings, "ors_api_key", "")
    r = client.post("/admin/outdoor-links/recompute", json={})
    assert r.status_code == 503 and r.json()["detail"] == "ORS_API_KEY не задан"


def test_recompute_creates_all_pairs_bumps_revisions_and_lists(env, ors):
    client, Session, ids = env
    revs = {k: _rev(Session, v["structure"]) for k, v in ids.items()}
    r = client.post("/admin/outdoor-links/recompute", json={})
    assert r.status_code == 200 and r.json() == {"computed": 3, "skipped": 0, "manual_only": 0, "errors": []}
    assert SECRET not in r.text and len(ors.calls) == 3
    assert all(_rev(Session, ids[k]["structure"]) > revs[k] for k in ids)

    rows = client.get("/admin/outdoor-links").json()
    assert len(rows) == 3 and SECRET not in str(rows)
    row = next(x for x in rows if {x["from_node"]["structure_name"], x["to_node"]["structure_name"]} == {"S1", "S3"})
    assert row["source"] == "ors" and row["blocked"] is False and row["has_path"] is True
    assert isinstance(row["path"], list) and len(row["path"]) >= 2 and set(row["path"][0]) == {"lat", "lon"}
    assert row["duration_s"] and row["straight_distance_m"] > 100
    assert row["from_node"]["node_id"] < row["to_node"]["node_id"]
    assert row["from_node"]["building_name"] and row["from_node"]["node_name"]


def test_recompute_pairs_subset_and_invalid_pair(env, ors):
    client, _, ids = env
    a, b = ids["S1"]["exit"], ids["S3"]["exit"]
    r = client.post("/admin/outdoor-links/recompute", json={"pairs": [[b, a], [a, ids["S1"]["room"]]]}).json()
    assert r["computed"] == 1 and len(r["errors"]) == 1 and len(ors.calls) == 1


def test_manual_edit_is_kept_by_recompute_unless_forced(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    link = client.get("/admin/outdoor-links").json()[0]
    sids = [ids[k]["structure"] for k in ids]
    before = [_rev(Session, s) for s in sids]
    patched = client.patch(f"/admin/outdoor-links/{link['id']}", json={"distance_m": 123.4, "blocked": True})
    assert patched.status_code == 200
    body = patched.json()
    assert body["distance_m"] == 123.4 and body["blocked"] is True and body["source"] == "manual"
    assert any(_rev(Session, s) > b for s, b in zip(sids, before))
    assert client.patch(f"/admin/outdoor-links/{link['id']}", json={"distance_m": 0}).status_code == 422

    again = client.post("/admin/outdoor-links/recompute", json={}).json()
    assert again["skipped"] == 1 and again["computed"] == 2
    kept = next(x for x in client.get("/admin/outdoor-links").json() if x["id"] == link["id"])
    assert kept["distance_m"] == 123.4

    forced = client.post("/admin/outdoor-links/recompute", json={"force": True}).json()
    assert forced["computed"] == 3 and forced["skipped"] == 0
    back = next(x for x in client.get("/admin/outdoor-links").json() if x["id"] == link["id"])
    assert back["source"] == "ors" and back["distance_m"] != 123.4 and back["blocked"] is True   # blocked сохраняется


def test_delete_link_bumps_and_404(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    link = client.get("/admin/outdoor-links").json()[0]
    sid = link["from_node"]["structure_id"]
    before = _rev(Session, sid)
    assert client.delete(f"/admin/outdoor-links/{link['id']}").status_code == 204
    assert _rev(Session, sid) > before and len(_links(Session)) == 2
    assert client.delete(f"/admin/outdoor-links/{link['id']}").status_code == 404
    assert client.patch(f"/admin/outdoor-links/{link['id']}", json={"blocked": True}).status_code == 404


def test_router_from_db_uses_saved_link_and_blocked(env, ors):
    client, Session, ids = env
    a, b = ids["S1"]["exit"], ids["S3"]["exit"]
    with Session() as db:
        straight = routing.compute_route(db, from_node_id=ids["S1"]["room"], to_node_id=ids["S3"]["room"]).total_distance
    client.post("/admin/outdoor-links/recompute", json={"pairs": [[a, b]]})
    link = client.get("/admin/outdoor-links").json()[0]
    client.patch(f"/admin/outdoor-links/{link['id']}", json={"distance_m": 100})
    with Session() as db:
        r = routing.compute_route(db, from_node_id=ids["S1"]["room"], to_node_id=ids["S3"]["room"])
    assert straight != r.total_distance and r.total_distance == 120.0
    step = next(s for s in r.steps if s.outdoor_path)
    assert step.distance_m == 100.0 and step.node_id == a and len(step.outdoor_path) == 2
    client.patch(f"/admin/outdoor-links/{link['id']}", json={"blocked": True})
    with Session() as db:   # закрытая пара не откатывается на Haversine: маршрут идёт в обход через S2
        r = routing.compute_route(db, from_node_id=ids["S1"]["room"], to_node_id=ids["S3"]["room"])
    assert r.total_distance > 120.0 and all(s.outdoor_path is None for s in r.steps)
    assert ids["S2"]["exit"] in [s.node_id for s in r.steps]


def test_offline_export_contains_links_and_version_changes(env, ors):
    client, Session, ids = env
    sid = ids["S1"]["structure"]
    v0 = client.get("/mobile/offline/export", params={"structure_id": sid}).json()
    assert v0["outdoor_links"] == []
    client.post("/admin/outdoor-links/recompute", json={})
    v1 = client.get("/mobile/offline/export", params={"structure_id": sid}).json()
    assert v1["version"] != v0["version"]
    # у S1 два exit-узла-пары: с S2 и с S3 (один конец всегда exit S1)
    assert len(v1["outdoor_links"]) == 2
    own = ids["S1"]["exit"]
    for l in v1["outdoor_links"]:
        assert own in (l["from_node_id"], l["to_node_id"]) and l["from_node_id"] < l["to_node_id"]
        assert set(l) == {"from_node_id", "to_node_id", "distance_m", "duration_s", "blocked", "path"}
    link = client.get("/admin/outdoor-links").json()[0]
    client.patch(f"/admin/outdoor-links/{link['id']}", json={"blocked": True})
    v2 = client.get("/mobile/offline/export", params={"structure_id": sid}).json()
    assert v2["version"] != v1["version"]


def _put_graph(client, plan_id, exit_node, room_name="Комн"):
    return client.put(f"/admin/plans/{plan_id}/graph", json={
        "nav_nodes": [{"client_id": "r", "x": 0, "y": 0, "name": room_name, "node_type": "room"},
                      {"client_id": "e", **exit_node}],
        "nav_edges": [{"from_client_id": "r", "to_client_id": "e"}],
        "object_polygons": [],
    })


def test_saving_plan_graph_does_not_lose_outdoor_links(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    link = next(x for x in client.get("/admin/outdoor-links").json()
                if {x["from_node"]["structure_name"], x["to_node"]["structure_name"]} == {"S1", "S3"})
    client.patch(f"/admin/outdoor-links/{link['id']}", json={"distance_m": 321.0})   # manual — должно сохраниться
    old_exit = ids["S1"]["exit"]
    before = {(l[1], l[2]): l for l in _links(Session)}
    old_link = next(l for k, l in before.items() if old_exit in k and ids["S3"]["exit"] in k)
    other_rev = _rev(Session, ids["S3"]["structure"])

    r = _put_graph(client, ids["S1"]["plan"], {"x": 130, "y": 5, "name": "Выход А1", "node_type": "exit",
                                               "lat": 55.7650, "lon": 37.6850})
    assert r.status_code == 200
    new_exit = next(n["id"] for n in r.json()["nav_nodes"] if n["node_type"] == "exit")
    assert new_exit != old_exit                                   # id действительно пересозданы

    after = {(l[1], l[2]): l for l in _links(Session)}
    assert len(after) == 3                                        # все три ссылки на месте
    moved = next(l for k, l in after.items() if new_exit in k and ids["S3"]["exit"] in k)
    assert moved[3] == 321.0 and moved[4] == "manual"             # расстояние и source сохранены
    assert moved[1] < moved[2]
    if moved[1] == ids["S3"]["exit"]:                             # порядок id сменился → путь развёрнут
        assert moved[6] == list(reversed(old_link[6]))
    assert _rev(Session, ids["S3"]["structure"]) > other_rev      # у второго конца поменялись id в экспорте

    # переименованный, но не сдвинутый выход тоже сохраняет ссылки
    r = _put_graph(client, ids["S1"]["plan"], {"x": 130, "y": 5, "name": "Главный вход", "node_type": "exit",
                                               "lat": 55.7650, "lon": 37.6850})
    assert len(_links(Session)) == 3


def test_saving_graph_drops_links_of_removed_or_moved_exit(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    far = _put_graph(client, ids["S1"]["plan"], {"x": 130, "y": 5, "name": "Выход А1", "node_type": "exit",
                                                 "lat": 55.7700, "lon": 37.6900})
    assert far.status_code == 200
    ends = {n for l in _links(Session) for n in (l[1], l[2])}
    new_exit = next(n["id"] for n in far.json()["nav_nodes"] if n["node_type"] == "exit")
    assert new_exit not in ends and len(_links(Session)) == 1     # осталась только пара S2-S3
    # выход удалён из плана совсем
    none = client.put(f"/admin/plans/{ids['S2']['plan']}/graph",
                      json={"nav_nodes": [], "nav_edges": [], "object_polygons": []})
    assert none.status_code == 200 and _links(Session) == []


def test_saving_a_plan_without_links_still_works_and_other_plan_untouched(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={"pairs": [[ids["S2"]["exit"], ids["S3"]["exit"]]]})
    r = _put_graph(client, ids["S1"]["plan"], {"x": 1, "y": 1, "name": "Выход А1", "node_type": "exit",
                                               "lat": 55.7650, "lon": 37.6850})
    assert r.status_code == 200 and len(_links(Session)) == 1


def test_deleting_a_node_cascades_the_link(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    with Session() as db:
        db.query(NavNode).filter(NavNode.id == ids["S3"]["exit"]).delete()
        db.commit()
    assert len(_links(Session)) == 1


def test_link_order_constraint_rejects_reversed_pair(env):
    _, Session, ids = env
    a, b = sorted([ids["S1"]["exit"], ids["S2"]["exit"]])
    with Session() as db:
        db.add(OutdoorLink(from_node_id=b, to_node_id=a, distance_m=1))
        with pytest.raises(Exception):
            db.commit()


# ── классы выходов (exit_zone) ───────────────────────────────────────────────

def _set_zone(Session, node_ids, zone):
    with Session() as db:
        db.query(NavNode).filter(NavNode.id.in_(node_ids)).update({"exit_zone": zone}, synchronize_session=False)
        db.commit()


def _zone_of(Session, node_id):
    with Session() as db:
        return db.get(NavNode, node_id).exit_zone


def test_default_zone_is_outside_and_exported(env):
    client, Session, ids = env
    assert _zone_of(Session, ids["S1"]["exit"]) == "outside"
    ex = client.get("/mobile/offline/export", params={"structure_id": ids["S1"]["structure"]}).json()
    assert {n["exit_zone"] for n in ex["nav_nodes"]} == {"outside"}
    g = client.get(f"/admin/plans/{ids['S1']['plan']}/graph").json()
    assert all(n["exit_zone"] == "outside" for n in g["nav_nodes"])


def test_recompute_skips_inside_pairs_and_reports_manual_only(env, ors):
    client, Session, ids = env
    _set_zone(Session, [ids["S1"]["exit"], ids["S2"]["exit"]], "inside")
    r = client.post("/admin/outdoor-links/recompute", json={}).json()
    assert r == {"computed": 0, "skipped": 0, "manual_only": 1, "errors": []} and ors.calls == []
    # explicit inside pair: not an error, counted as manual-only; cross-class pair: an error
    r = client.post("/admin/outdoor-links/recompute",
                    json={"pairs": [[ids["S1"]["exit"], ids["S2"]["exit"]], [ids["S1"]["exit"], ids["S3"]["exit"]]]}).json()
    assert r["manual_only"] == 1 and r["computed"] == 0 and len(r["errors"]) == 1 and ors.calls == []


def test_recompute_calls_ors_only_for_outside_pairs(env, ors):
    client, Session, ids = env
    _set_zone(Session, [ids["S2"]["exit"]], "inside")
    r = client.post("/admin/outdoor-links/recompute", json={}).json()
    assert r["computed"] == 1 and r["manual_only"] == 0 and len(ors.calls) == 1   # только S1—S3
    row = client.get("/admin/outdoor-links").json()[0]
    assert {row["from_node"]["structure_name"], row["to_node"]["structure_name"]} == {"S1", "S3"}
    assert row["zone"] == "outside" and row["needs_manual"] is False


def test_manual_create_validates_and_upserts(env, ors):
    client, Session, ids = env
    a, b, c = ids["S1"]["exit"], ids["S2"]["exit"], ids["S3"]["exit"]
    _set_zone(Session, [a, b], "inside")
    body = {"from_node_id": b, "to_node_id": a, "distance_m": 45.5, "duration_s": 40}
    sids = [v["structure"] for v in ids.values()]
    before = [_rev(Session, s) for s in sids]
    r = client.post("/admin/outdoor-links", json=body)
    assert r.status_code == 201
    j = r.json()
    assert j["source"] == "manual" and j["distance_m"] == 45.5 and j["zone"] == "inside" and j["needs_manual"] is False
    assert j["from_node"]["node_id"] < j["to_node"]["node_id"]               # пара нормализована
    assert j["from_node"]["exit_zone"] == "inside" and j["has_path"] is False
    assert _rev(Session, ids["S1"]["structure"]) > before[0] and _rev(Session, ids["S2"]["structure"]) > before[1]
    again = client.post("/admin/outdoor-links", json={**body, "distance_m": 50})
    assert again.status_code == 200 and again.json()["id"] == j["id"] and again.json()["distance_m"] == 50
    assert len(_links(Session)) == 1

    # валидация
    assert client.post("/admin/outdoor-links", json={**body, "to_node_id": c}).status_code == 422        # разные классы
    assert client.post("/admin/outdoor-links", json={**body, "to_node_id": ids["S1"]["room"]}).status_code == 422   # не exit
    assert client.post("/admin/outdoor-links", json={**body, "to_node_id": b}).status_code == 422        # тот же узел
    assert client.post("/admin/outdoor-links", json={**body, "to_node_id": 99999}).status_code == 404
    assert client.post("/admin/outdoor-links", json={**body, "distance_m": 0}).status_code == 422
    with Session() as db:   # второй выход на том же плане
        extra = NavNode(plan_id=ids["S1"]["plan"], x=5, y=5, name="Ещё", node_type="exit", lat=55.7651, lon=37.6851,
                        exit_zone="inside")
        db.add(extra)
        db.commit()
        extra_id = extra.id
    assert client.post("/admin/outdoor-links", json={**body, "from_node_id": extra_id, "to_node_id": a}).status_code == 422


def test_pairs_list_has_all_valid_pairs_and_marks_manual_needed(env, ors):
    client, Session, ids = env
    a, b, c = ids["S1"]["exit"], ids["S2"]["exit"], ids["S3"]["exit"]
    _set_zone(Session, [a, b], "inside")
    pairs = client.get("/admin/outdoor-links/pairs").json()
    keys = {(p["from_node"]["node_id"], p["to_node"]["node_id"]) for p in pairs}
    assert keys == {(a, b)}                                    # S3 другого класса: межклассовых пар нет
    assert pairs[0]["zone"] == "inside" and pairs[0]["needs_manual"] is True and pairs[0]["link_id"] is None
    client.post("/admin/outdoor-links", json={"from_node_id": a, "to_node_id": b, "distance_m": 30})
    done = client.get("/admin/outdoor-links/pairs").json()[0]
    assert done["needs_manual"] is False and done["distance_m"] == 30 and done["source"] == "manual"
    assert client.get("/admin/outdoor-links/pairs", params={"missing_only": True}).json() == []
    _set_zone(Session, [a, b], "outside")
    allp = client.get("/admin/outdoor-links/pairs").json()
    assert len(allp) == 3 and all(p["needs_manual"] is False for p in allp)
    assert len(client.get("/admin/outdoor-links/pairs", params={"missing_only": True}).json()) == 2


def test_router_never_joins_cross_class_and_inside_needs_no_gps(env, ors):
    client, Session, ids = env
    a, b, c = ids["S1"]["exit"], ids["S2"]["exit"], ids["S3"]["exit"]
    room = {k: v["room"] for k, v in ids.items()}
    _set_zone(Session, [a, b], "inside")
    with Session() as db:
        with pytest.raises(ValueError, match="No route"):
            routing.compute_route(db, from_node_id=room["S1"], to_node_id=room["S3"])   # внутр.→наруж.
        fallback = routing.compute_route(db, from_node_id=room["S1"], to_node_id=room["S2"])   # Haversine + штраф
    assert fallback.total_distance > 100
    with Session() as db:
        db.query(NavNode).filter(NavNode.id.in_([a, b])).update({"lat": None, "lon": None}, synchronize_session=False)
        db.commit()
    with Session() as db:
        with pytest.raises(ValueError, match="No route"):
            routing.compute_route(db, from_node_id=room["S1"], to_node_id=room["S2"])
    client.post("/admin/outdoor-links", json={"from_node_id": a, "to_node_id": b, "distance_m": 35})
    with Session() as db:   # внутренняя ручная ссылка работает без GPS; штраф одного здания остаётся
        r = routing.compute_route(db, from_node_id=room["S1"], to_node_id=room["S2"])
    assert r.total_distance == 20 + 35 + routing.SAME_BUILDING_OUTDOOR_PENALTY


def test_saving_graph_keeps_exit_zone_with_and_without_the_field(env, ors):
    client, Session, ids = env
    plan, old = ids["S1"]["plan"], ids["S1"]["exit"]
    _set_zone(Session, [old], "inside")
    node = {"x": 130, "y": 5, "name": "Выход А1", "node_type": "exit", "lat": 55.7650, "lon": 37.6850}

    r = _put_graph(client, plan, node)                                   # поля нет → переносится
    new = next(n for n in r.json()["nav_nodes"] if n["node_type"] == "exit")
    assert new["id"] != old and new["exit_zone"] == "inside"
    assert _zone_of(Session, new["id"]) == "inside"

    r = _put_graph(client, plan, {**node, "name": "Переименован"})       # переименован, не сдвинут
    assert next(n for n in r.json()["nav_nodes"] if n["node_type"] == "exit")["exit_zone"] == "inside"

    r = _put_graph(client, plan, {**node, "name": "Переименован", "exit_zone": "outside"})   # явное значение главнее
    assert next(n for n in r.json()["nav_nodes"] if n["node_type"] == "exit")["exit_zone"] == "outside"
    r = _put_graph(client, plan, {**node, "exit_zone": "inside"})
    assert next(n for n in r.json()["nav_nodes"] if n["node_type"] == "exit")["exit_zone"] == "inside"
    assert _put_graph(client, plan, {**node, "exit_zone": "weird"}).status_code == 422

    # новый выход без прежнего аналога — по умолчанию 'outside'
    r = _put_graph(client, plan, {**node, "name": "Другой", "lat": 55.7700, "lon": 37.6900})
    assert next(n for n in r.json()["nav_nodes"] if n["node_type"] == "exit")["exit_zone"] == "outside"


def test_saving_graph_keeps_zone_and_manual_link_of_gpsless_inside_exit(env, ors):
    client, Session, ids = env
    a, b = ids["S1"]["exit"], ids["S2"]["exit"]
    _set_zone(Session, [a, b], "inside")
    with Session() as db:
        db.query(NavNode).filter(NavNode.id.in_([a, b])).update({"lat": None, "lon": None}, synchronize_session=False)
        db.commit()
    client.post("/admin/outdoor-links", json={"from_node_id": a, "to_node_id": b, "distance_m": 35})
    r = _put_graph(client, ids["S1"]["plan"], {"x": 1, "y": 1, "name": "Выход А1", "node_type": "exit"})
    new = next(n for n in r.json()["nav_nodes"] if n["node_type"] == "exit")
    assert new["exit_zone"] == "inside"
    links = _links(Session)
    assert len(links) == 1 and links[0][3] == 35 and links[0][4] == "manual" and new["id"] in links[0][1:3]


def test_changing_zone_in_editor_drops_now_cross_class_links(env, ors):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    assert len(_links(Session)) == 3
    _put_graph(client, ids["S1"]["plan"], {"x": 130, "y": 5, "name": "Выход А1", "node_type": "exit",
                                           "lat": 55.7650, "lon": 37.6850, "exit_zone": "inside"})
    assert len(_links(Session)) == 1      # осталась только S2—S3
