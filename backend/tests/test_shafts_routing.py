"""
Routing on shafts (NavNode.shaft_id) and Floor.level: explicit assertions on top of the
generated golden corpus (shaft_* / random_shaft_* cases run by test_routing_corpus.py), plus
a differential test: on data WITHOUT shafts/levels the new router must match the frozen
pre-shaft implementation (tests/reference/routing_v1.py) exactly.
"""
import importlib.util
import random
from pathlib import Path

import pytest

from app.services import routing
from tools import golden_support as gs
from tools.gen_routing_golden import (
    Structure,
    _vertical_structure,
    random_world,
    ref,
)

BACKEND = Path(__file__).resolve().parent.parent


def _step_vars(step):
    """Шаг без аддитивного поля outdoor_path (его нет в замороженном routing_v1)."""
    return {k: v for k, v in vars(step).items() if k != "outdoor_path"}


def _route(structures, frm=101, to=102, avoid_stairs=False):
    return gs.route([s.export() for s in structures], from_object=frm, to_object=to, avoid_stairs=avoid_stairs)


def _ride_direction(r):
    return next(s.direction for s in r.steps if s.direction.startswith(("elevator_", "stairs_")))


def _vertical_steps(r):
    return [s for s in r.steps if "лифте" in s.instruction or "лестнице" in s.instruction]


# ── single-step ride and costs ────────────────────────────────────────────────

def test_nine_floor_lift_is_one_step_with_old_cost():
    r = _route([_vertical_structure("elevator", 9)])
    ride = _vertical_steps(r)
    assert [s.instruction for s in ride] == ["Поднимитесь на лифте на 9 этаж"]
    assert ride[0].distance_m == 120.0  # 15 × 8 floors
    # no intermediate stops: exactly one lift node before and one after the ride
    assert [s.plan_id for s in r.steps if s.node_type == "elevator"] == [10, 18]  # departure + arrival only
    assert r.total_distance == 150.0


def test_shaft_matches_name_fallback_exactly():
    a = _route([_vertical_structure("elevator", 9, shafts=True)])
    b = _route([_vertical_structure("elevator", 9, shafts=False)])
    assert a.total_distance == b.total_distance
    assert [(s.instruction, s.direction, s.distance_m, s.node_id) for s in a.steps] == \
           [(s.instruction, s.direction, s.distance_m, s.node_id) for s in b.steps]


def test_lift_skipping_a_floor():
    s = _vertical_structure("elevator", 5, stops=[0, 1, 3, 4])   # no lift node on the 3rd floor
    _, _, costs, _ = gs.build([s.export()])[0]
    assert costs[(101, 103)] == 30.0   # "2 этаж" → "4 этаж": two floors, no stop in between
    r = _route([s])
    assert [x.instruction for x in _vertical_steps(r)] == ["Поднимитесь на лифте на 5 этаж"]
    assert [x.plan_id for x in r.steps if x.node_type == "elevator"] == [10, 14]
    assert r.total_distance == 90.0   # 10 + 5 + 15×4 + 5 + 10


def test_stairs_with_different_names_join_through_a_shaft():
    names = ["Лест-А", "Лест-Б", "Лест-В"]
    linked = _route([_vertical_structure("stairs", 3, names=names)])
    assert [s.instruction for s in _vertical_steps(linked)] == ["Поднимитесь по лестнице на 3 этаж"]
    assert "Выйдите из лестничной клетки" in [s.instruction for s in linked.steps]
    with pytest.raises(ValueError, match="No route"):
        _route([_vertical_structure("stairs", 3, names=names, shafts=False)])


def test_shafted_and_shaftless_nodes_with_one_name_are_not_linked():
    s = _vertical_structure("stairs", 2)
    s.nodes[-1].pop("shaft_id")
    with pytest.raises(ValueError, match="No route"):
        _route([s])


def test_two_shafts_with_same_name_do_not_mix():
    s = _vertical_structure("stairs", 2, names=["С1", "С1"])
    # a second shaft with the same node name on the same floors
    s.node(300, 0, 300, 300, "stairs", "С1", shaft=2)
    s.node(301, 1, 300, 300, "stairs", "С1", shaft=2)
    adjacency, nodes, _, _ = gs.build([s.export()])[0]
    assert any(v == 101 for v, _ in adjacency[100]) and not any(v in (300, 301) for v, _ in adjacency[100])
    assert any(v == 301 for v, _ in adjacency[300])


# ── levels: mezzanine, basement, partial ─────────────────────────────────────

def test_mezzanine_sits_between_two_and_three():
    s = _vertical_structure("elevator", 3, floor_names=["2 этаж", "Антресоль", "3 этаж"], levels=[2, 2.1, 3])
    adj, nodes, costs, _ = gs.build([s.export()])[0]
    cost = lambda a, b: costs[(min(a, b), max(a, b))]
    assert cost(100, 101) == 15.0   # 2 → 2.1 is less than a floor: minimum is one floor
    assert cost(101, 102) == 15.0   # 2.1 → 3
    assert cost(100, 102) == 15.0   # 2 → 3
    s.obj(103, 1, "На антресоли", [101])
    up = gs.route([s.export()], from_object=101, to_object=103)
    assert _ride_direction(up) == "elevator_up"   # name "Антресоль" alone would parse as floor 0
    down = gs.route([s.export()], from_object=102, to_object=103)
    assert _ride_direction(down) == "elevator_down"


def test_fractional_levels_compare_by_value_not_by_integer_part():
    # "2.1 этаж" parses as 2 by name, so by name 2 → 2.1 is not "up"; by level it is.
    names = ["2 этаж", "2.1 этаж", "3 этаж"]
    with_levels = _vertical_structure("elevator", 3, floor_names=names, levels=[2, 2.1, 3])
    without = _vertical_structure("elevator", 3, floor_names=names)
    for st, expected in ((with_levels, "elevator_up"), (without, "elevator_down")):
        st.obj(103, 1, "Антресоль", [101])
        assert _ride_direction(gs.route([st.export()], from_object=101, to_object=103)) == expected


def test_basement_levels_cost_two_floors():
    s = _vertical_structure("elevator", 2, floor_names=["-1 этаж", "1 этаж"], levels=[-1, 1])
    assert _vertical_steps(_route([s]))[0].distance_m == 30.0
    # without levels the name regexp reads 1 and 1 → minimum one floor
    s2 = _vertical_structure("elevator", 2, floor_names=["-1 этаж", "1 этаж"])
    assert _vertical_steps(_route([s2]))[0].distance_m == 15.0


def test_levels_are_used_only_when_both_floors_have_them():
    s = _vertical_structure("elevator", 3, levels=[10, None, 30])
    adj, nodes, costs, _ = gs.build([s.export()])[0]
    assert costs[(100, 101)] == 15.0           # one side has no level → names 1 and 2
    assert costs[(100, 102)] == 15.0 * 20      # both levels present
    assert costs[(101, 102)] == 15.0


# ── avoid_stairs ──────────────────────────────────────────────────────────────

def test_avoid_stairs_prefers_elevator_shaft_but_stairs_remain_a_fallback():
    both = _vertical_structure("stairs", 2, names=["Лест-А", "Лест-Б"])
    both.node(200, 0, 100, 80, "elevator", "Лифт-Х", shaft=2)
    both.node(201, 1, 100, 80, "elevator", "Лифт-Ю", shaft=2)
    both.edge(200, 2, 40)
    both.edge(201, 3, 40)
    assert [s.direction for s in _route([both], avoid_stairs=False).steps].count("stairs_up") == 1
    avoiding = _route([both], avoid_stairs=True)
    assert any(s.direction == "elevator_up" for s in avoiding.steps)
    assert not any(s.node_type == "stairs" for s in avoiding.steps)
    only = _vertical_structure("stairs", 2, names=["Лест-А", "Лест-Б"])
    assert any(s.direction == "stairs_up" for s in _route([only], avoid_stairs=True).steps)


# ── Floor.level parsing used by migration 0003 ───────────────────────────────

def _migration():
    path = BACKEND / "alembic" / "versions" / "0003_shafts_and_floor_levels.py"
    spec = importlib.util.spec_from_file_location("mig0003", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name,expected", [
    ("2 этаж", 2.0), ("2.1 этаж", 2.1), ("2,1 этаж", 2.1), ("-1 этаж", -1.0), ("9 этаж", 9.0),
    ("Подвал -1", -1.0), ("Этаж-2", 2.0), ("1-2 этаж", 1.0), ("Цоколь", None), ("", None), (None, None),
    ("0 этаж", 0.0), ("10 этаж", 10.0),
])
def test_parse_floor_level(name, expected):
    assert _migration().parse_floor_level(name) == expected


# ── differential: no shafts, no levels ⇒ identical to the pre-shaft router ───

def _reference_module():
    spec = importlib.util.spec_from_file_location("routing_v1", BACKEND / "tests" / "reference" / "routing_v1.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_old(old, exports):
    nodes, edges, entries, meta = [], [], {}, {}
    for ex in exports:
        plans = {fl["plan"]["id"]: fl for fl in ex["floors"] if fl["plan"]}
        for fl in plans.values():
            meta[fl["plan"]["id"]] = old._PlanMeta(None, None, None)
        for n in ex["nav_nodes"]:
            fl = plans[n["plan_id"]]
            nodes.append(old._Node(
                id=n["id"], plan_id=n["plan_id"], floor_id=fl["id"], x=n["x"], y=n["y"], name=n["name"],
                node_type=n["node_type"], floor_name=fl["name"], floor_sort_order=fl["sort_order"],
                structure_name=ex["structure_name"], building_name=ex["building_name"], lat=n["lat"], lon=n["lon"]))
        for e in ex["nav_edges"]:
            edges.append(old._EdgeData(e["from_node_id"], e["to_node_id"], e["distance"], e["weight"], e["waypoints"]))
        for o in ex["objects"]:
            entries[o["id"]] = o["entry_node_ids"]
    return old.build_graph(nodes, edges), entries, meta


def _route_shape(step):
    return (step.node_id, step.plan_id, step.node_type, step.distance_m)


@pytest.mark.parametrize("seed", range(25))
def test_new_router_equals_pre_shaft_router_without_shafts(seed):
    old = _reference_module()
    exports = [s.export() for s in random_world(1000 + seed)]
    (adj_o, nodes_o, costs_o, wp_o), entries, meta = _build_old(old, exports)
    rng = random.Random(seed)
    objs = sorted(entries)
    for avoid in (False, True):
        for _ in range(8):
            a, b = rng.choice(objs), rng.choice(objs)
            try:
                got = gs.route(exports, from_object=a, to_object=b, avoid_stairs=avoid)
            except ValueError as exc:
                got = str(exc)
            try:
                (adj, nodes, costs, wps), _, _ = _build_old(old, exports)
                want = old._compute_route_on_graph(
                    adj, nodes, costs, wps, entries[a], entries[b], avoid_stairs=avoid,
                    plan_meta_fn=lambda ids: {i: meta[i] for i in ids})
            except ValueError as exc:
                want = str(exc)
            if isinstance(want, str) or isinstance(got, str):
                assert got == want or (isinstance(got, str) and isinstance(want, str) and got.split(":")[0] == want.split(":")[0])
                continue
            assert got.total_distance == want.total_distance
            # Тексты и иконки шагов с тех пор намеренно менялись (старт/финиш на выходе, лестницы на пути);
            # здесь важно, что МАРШРУТ тот же: те же узлы, планы, типы и дистанции шагов.
            assert [_route_shape(s) for s in got.steps] == [_route_shape(s) for s in want.steps]
            assert [(s.plan_id, s.polyline) for s in got.segments] == [(s.plan_id, s.polyline) for s in want.segments]
