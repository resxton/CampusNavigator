"""
Стабильные id: PUT /admin/plans/{id}/graph сохраняет граф ПО РАЗНОСТИ (узлы сохраняют id, рёбра
сопоставляются по паре концов), а не пересоздаёт его. На ОДНОРАЗОВОМ PostgreSQL (fixture env из
test_outdoor_pg.py: 3 плана, у каждого комната+выход+ребро+объект со входом в комнату).
"""
import uuid

import pytest
from sqlalchemy import func, text

from app.models import NavEdge, NavNode, Object, ObjectEntryNode, OutdoorLink
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.pg


def _editor_payload(graph: dict) -> dict:
    """То же, что делает редактор: загруженный узел → client_id = str(id)."""
    return {
        "nav_nodes": [{"client_id": str(n["id"]), **{k: n[k] for k in ("x", "y", "name", "node_type", "lat", "lon",
                                                                        "shaft_id", "exit_zone")}}
                      for n in graph["nav_nodes"]],
        "nav_edges": [{"from_client_id": str(e["from_node_id"]), "to_client_id": str(e["to_node_id"]),
                       "weight": e["weight"], "waypoints": e["waypoints"]} for e in graph["nav_edges"]],
        "object_polygons": [{"object_id": o["id"], "description": o["description"],
                             "polygon_points": o["polygon_points"],
                             "nav_node_client_ids": [str(i) for i in o["nav_node_ids"]]}
                            for o in graph["objects"]],
    }


def _get(client, plan):
    r = client.get(f"/admin/plans/{plan}/graph")
    assert r.status_code == 200
    return r.json()


def _put(client, plan, payload):
    r = client.put(f"/admin/plans/{plan}/graph", json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def _max_ids(Session):
    with Session() as db:
        return db.query(func.max(NavNode.id)).scalar(), db.query(func.max(NavEdge.id)).scalar()


def _rev(Session, sid):
    with Session() as db:
        return db.execute(text("SELECT content_revision FROM structure WHERE id=:i"), {"i": sid}).scalar()


def _link_exits(client, ids):
    r = client.post("/admin/outdoor-links", json={
        "from_node_id": ids["S1"]["exit"], "to_node_id": ids["S2"]["exit"], "distance_m": 55.0})
    assert r.status_code in (200, 201), r.text


def test_resave_same_graph_keeps_all_ids(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    before = _get(client, plan)
    top = _max_ids(Session)
    for _ in range(3):
        after = _put(client, plan, _editor_payload(_get(client, plan)))
    assert after["nav_nodes"] == before["nav_nodes"]
    assert after["nav_edges"] == before["nav_edges"]
    assert after["objects"] == before["objects"]
    assert _max_ids(Session) == top


def test_move_and_rename_keep_id(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    p = _editor_payload(_get(client, plan))
    room = next(n for n in p["nav_nodes"] if n["client_id"] == str(ids["S1"]["room"]))
    room.update(x=33.5, y=44.5, name="Новое имя")
    p["nav_edges"][0]["weight"] = 2.5
    out = _put(client, plan, p)
    n = next(n for n in out["nav_nodes"] if n["id"] == ids["S1"]["room"])
    assert (n["x"], n["y"], n["name"]) == (33.5, 44.5, "Новое имя")
    e = out["nav_edges"][0]
    assert e["weight"] == 2.5 and e["distance"] == round(((100 - 33.5) ** 2 + 44.5 ** 2) ** 0.5 / 10, 3)


def test_new_uuid_node_gets_new_id_and_old_untouched(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    before = _get(client, plan)
    p = _editor_payload(before)
    new = str(uuid.uuid4())
    p["nav_nodes"].append({"client_id": new, "x": 5, "y": 5, "name": "Н", "node_type": "corridor"})
    p["nav_edges"].append({"from_client_id": new, "to_client_id": str(ids["S1"]["room"])})
    out = _put(client, plan, p)
    assert [n["id"] for n in out["nav_nodes"][:2]] == [n["id"] for n in before["nav_nodes"]]
    added = out["nav_nodes"][-1]
    assert added["id"] > max(n["id"] for n in before["nav_nodes"]) and added["name"] == "Н"
    assert len(out["nav_edges"]) == 2 and out["nav_edges"][0]["id"] == before["nav_edges"][0]["id"]


def test_delete_node_removes_its_dependents_only(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    _link_exits(client, ids)
    r = client.post("/admin/cross-floor-edges", json={"from_node_id": s1["room"], "to_node_id": s2["room"],
                                                      "distance": 7, "weight": 1})
    assert r.status_code == 201
    # сосед (exit S1) цел, комната удаляется
    p = _editor_payload(_get(client, s1["plan"]))
    p["nav_nodes"] = [n for n in p["nav_nodes"] if n["client_id"] != str(s1["room"])]
    p["nav_edges"] = []
    p["object_polygons"] = []
    rev2 = _rev(Session, s2["structure"])
    _put(client, s1["plan"], p)
    with Session() as db:
        assert db.get(NavNode, s1["room"]) is None and db.get(NavNode, s1["exit"]) is not None
        assert db.query(NavEdge).filter((NavEdge.from_node_id == s1["room"]) | (NavEdge.to_node_id == s1["room"])).count() == 0
        assert db.query(ObjectEntryNode).filter(ObjectEntryNode.nav_node_id == s1["room"]).count() == 0
        assert db.query(OutdoorLink).count() == 1                       # ссылка на выход цела
        assert db.query(NavEdge).filter(NavEdge.from_node_id == s2["room"]).count() == 1   # S2: только своё ребро
    assert _rev(Session, s2["structure"]) > rev2                       # у соседа по удалённому ребру бамп

    # теперь удаляем выход: уходит ссылка, S2 бампается
    rev2 = _rev(Session, s2["structure"])
    p = _editor_payload(_get(client, s1["plan"]))
    p["nav_nodes"] = []
    _put(client, s1["plan"], p)
    with Session() as db:
        assert db.query(OutdoorLink).count() == 0 and db.get(NavNode, s2["exit"]) is not None
    assert _rev(Session, s2["structure"]) > rev2


def test_manual_cross_floor_edge_survives_saves_of_both_plans(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    r = client.post("/admin/cross-floor-edges", json={"from_node_id": s1["room"], "to_node_id": s2["room"],
                                                      "distance": 9, "weight": 1.5})
    eid = r.json()["id"]
    for key in ("S1", "S2", "S1"):
        _put(client, ids[key]["plan"], _editor_payload(_get(client, ids[key]["plan"])))
    with Session() as db:
        e = db.get(NavEdge, eid)
        assert e is not None and (e.distance, e.weight) == (9, 1.5)
        assert {e.from_node_id, e.to_node_id} == {s1["room"], s2["room"]}


def test_shaft_zone_and_links_kept_by_id_even_without_fields(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    sh = client.post("/admin/shafts", json={"structure_id": s1["structure"], "kind": "stairs", "name": "Л"}).json()["id"]
    p = _editor_payload(_get(client, s1["plan"]))
    p["nav_nodes"].append({"client_id": "u", "x": 50, "y": 50, "name": "Лест", "node_type": "stairs", "shaft_id": sh})
    p["nav_nodes"][1].update(exit_zone="inside")   # exit внутри
    out = _put(client, s1["plan"], p)
    stairs = next(n for n in out["nav_nodes"] if n["node_type"] == "stairs")
    # S2 тоже inside, чтобы ссылка была допустима
    p2 = _editor_payload(_get(client, s2["plan"]))
    p2["nav_nodes"][1].update(exit_zone="inside")
    _put(client, s2["plan"], p2)
    _link_exits(client, ids)

    # переслать с теми же id, но БЕЗ shaft_id и exit_zone, и сдвинув/переименовав всё
    p = _editor_payload(_get(client, s1["plan"]))
    for n in p["nav_nodes"]:
        n.pop("shaft_id"), n.pop("exit_zone")
        n["x"] += 300
        n["name"] = (n["name"] or "") + "!"
    out = _put(client, s1["plan"], p)
    st = next(n for n in out["nav_nodes"] if n["id"] == stairs["id"])
    ex = next(n for n in out["nav_nodes"] if n["id"] == s1["exit"])
    assert st["shaft_id"] == sh and ex["exit_zone"] == "inside"
    with Session() as db:
        assert db.query(OutdoorLink).count() == 1

    # явный null открепляет
    p = _editor_payload(_get(client, s1["plan"]))
    next(n for n in p["nav_nodes"] if n["client_id"] == str(stairs["id"]))["shaft_id"] = None
    out = _put(client, s1["plan"], p)
    assert next(n for n in out["nav_nodes"] if n["id"] == stairs["id"])["shaft_id"] is None

    # смена exit_zone делает ссылку межклассовой → удаляется
    p = _editor_payload(_get(client, s1["plan"]))
    next(n for n in p["nav_nodes"] if n["client_id"] == str(s1["exit"]))["exit_zone"] = "outside"
    _put(client, s1["plan"], p)
    with Session() as db:
        assert db.query(OutdoorLink).count() == 0


def test_foreign_missing_and_duplicate_numeric_ids_become_new_nodes(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    p = _editor_payload(_get(client, s1["plan"]))
    p["nav_nodes"] += [
        {"client_id": str(s2["room"]), "x": 1, "y": 1, "name": "чужой", "node_type": "room"},      # id чужого плана
        {"client_id": "999999", "x": 2, "y": 2, "name": "нет такого", "node_type": "room"},       # не существует
        {"client_id": str(s1["room"]), "x": 3, "y": 3, "name": "дубль", "node_type": "room"},     # повтор
    ]
    out = _put(client, s1["plan"], p)
    names = {n["name"]: n["id"] for n in out["nav_nodes"]}
    assert names[f"Комн-S1"] == s1["room"]
    assert len({names["чужой"], names["нет такого"], names["дубль"]} | {s1["room"], s1["exit"]}) == 5
    with Session() as db:
        foreign = db.get(NavNode, s2["room"])
        assert foreign.plan_id == s2["plan"] and foreign.name == "Комн-S2"


def test_object_entries_follow_payload(env, ors):
    client, Session, ids = env
    s1 = ids["S1"]
    p = _editor_payload(_get(client, s1["plan"]))
    p["object_polygons"][0]["nav_node_client_ids"] = [str(s1["exit"])]
    out = _put(client, s1["plan"], p)
    assert out["objects"][0]["nav_node_ids"] == [s1["exit"]]
    p["object_polygons"][0]["nav_node_client_ids"] = []
    assert _put(client, s1["plan"], p)["objects"][0]["nav_node_ids"] == []
    # объект, которого нет в payload, сервер НЕ трогает: ни сам объект, ни его входы
    with Session() as db:
        db.add(ObjectEntryNode(object_id=s1["obj"], nav_node_id=s1["room"]))
        db.commit()
    p["object_polygons"] = []
    _put(client, s1["plan"], p)
    with Session() as db:
        assert db.get(Object, s1["obj"]) is not None
        assert db.query(ObjectEntryNode).filter(ObjectEntryNode.nav_node_id == s1["room"]).count() == 1
    # удаляется только объект, названный в deleted_object_ids; вместе с ним уходят и его входы
    p["deleted_object_ids"] = [s1["obj"]]
    _put(client, s1["plan"], p)
    with Session() as db:
        assert db.get(Object, s1["obj"]) is None
        assert db.query(ObjectEntryNode).filter(ObjectEntryNode.object_id == s1["obj"]).count() == 0


def test_save_never_deletes_objects_the_editor_does_not_know(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    with Session() as db:
        known = db.get(Object, s1["obj"])
        # без полигона (редактор его не загружает) и «созданный в другой вкладке» через /admin/objects
        bare = Object(plan_id=s1["plan"], object_type_id=known.object_type_id, name="без полигона")
        other_tab = Object(plan_id=s1["plan"], object_type_id=known.object_type_id, name="из другой вкладки")
        db.add_all([bare, other_tab])
        db.commit()
        bare_id, other_id = bare.id, other_tab.id
        foreign_id = db.query(Object).filter(Object.plan_id == s2["plan"]).first().id
    p = _editor_payload(_get(client, s1["plan"]))
    p["object_polygons"] = []                       # ни одного полигона — раньше это стирало ВСЕ объекты плана
    _put(client, s1["plan"], p)
    with Session() as db:
        assert {bare_id, other_id, s1["obj"]} <= {o.id for o in db.query(Object).filter(Object.plan_id == s1["plan"]).all()}
    # id чужого плана в deleted_object_ids игнорируется; объект, который есть и в списке, и в удалённых, остаётся
    p = _editor_payload(_get(client, s1["plan"]))
    p["deleted_object_ids"] = [foreign_id, s1["obj"]]
    _put(client, s1["plan"], p)
    with Session() as db:
        assert db.get(Object, foreign_id) is not None
        assert db.get(Object, s1["obj"]) is not None
        assert db.get(Object, bare_id) is not None


def test_bad_payload_changes_nothing(env, ors):
    client, Session, ids = env
    plan = ids["S1"]["plan"]
    before = _get(client, plan)
    p = _editor_payload(before)
    p["nav_nodes"][0]["x"] = 777
    p["nav_edges"].append({"from_client_id": "nope", "to_client_id": str(ids["S1"]["room"])})
    assert client.put(f"/admin/plans/{plan}/graph", json=p).status_code == 422
    p["nav_edges"].pop()
    p["object_polygons"][0]["nav_node_client_ids"] = ["nope"]
    assert client.put(f"/admin/plans/{plan}/graph", json=p).status_code == 422
    assert _get(client, plan) == before


def test_uuid_only_client_keeps_heuristic_behaviour(env, ors):
    client, Session, ids = env
    s1, s2 = ids["S1"], ids["S2"]
    _link_exits(client, ids)
    p = {"nav_nodes": [
        {"client_id": "a", "x": 0, "y": 0, "name": "Комн-S1", "node_type": "room"},
        {"client_id": "b", "x": 101, "y": 1, "name": "Выход А1", "node_type": "exit", "lat": 55.7650, "lon": 37.6850},
    ], "nav_edges": [{"from_client_id": "a", "to_client_id": "b"}], "object_polygons": []}
    out = _put(client, s1["plan"], p)
    new_exit = next(n for n in out["nav_nodes"] if n["node_type"] == "exit")
    assert new_exit["id"] != s1["exit"]                                  # без id — как раньше, пересоздание
    with Session() as db:
        l = db.query(OutdoorLink).one()
        assert {l.from_node_id, l.to_node_id} == {new_exit["id"], s2["exit"]}   # ссылка перенесена по имени+GPS
