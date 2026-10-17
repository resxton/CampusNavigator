"""
Golden-fixture parity tests for app.services.routing (no database).

Mirrors the iOS OfflineRoutingServiceTests: the graph is built from real
GET /mobile/offline/export responses and the result is compared with the real
POST /mobile/route response captured for the same endpoints. The fixtures are
copies of NavigatorPrototypeTests/Fixtures — if they drift from the dev DB,
re-capture both files of a pair before assuming the routing code broke.
"""
import json
from pathlib import Path

import pytest

from app.services import routing

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _build(exports: list[dict]):
    """Merge offline exports into one graph, the way a client with several structures does."""
    nodes: list[routing._Node] = []
    edges: list[routing._EdgeData] = []
    plan_meta: dict[int, routing._PlanMeta] = {}
    seen_nodes: set[int] = set()
    seen_edges: set[int] = set()
    entries: dict[int, list[int]] = {}

    for ex in exports:
        plans = {}
        for fl in ex["floors"]:
            plan = fl["plan"]
            if plan is None:
                continue
            plans[plan["id"]] = (fl, plan)
            plan_meta[plan["id"]] = routing._PlanMeta(
                photo_url=plan.get("photo_url"),
                image_pixel_width=plan.get("image_pixel_width"),
                image_pixel_height=plan.get("image_pixel_height"),
                real_width=plan.get("real_width"),
            )
        for n in ex["nav_nodes"]:
            if n["id"] in seen_nodes or n["plan_id"] not in plans:
                continue
            seen_nodes.add(n["id"])
            fl, plan = plans[n["plan_id"]]
            nodes.append(routing._Node(
                id=n["id"], plan_id=n["plan_id"], floor_id=fl["id"],
                x=n["x"], y=n["y"], name=n["name"], node_type=n["node_type"],
                floor_name=fl["name"], floor_sort_order=fl["sort_order"],
                structure_name=ex["structure_name"], building_name=ex["building_name"],
                plan_resolution=plan.get("resolution"), lat=n["lat"], lon=n["lon"],
            ))
        for e in ex["nav_edges"]:
            if e["id"] in seen_edges:
                continue
            seen_edges.add(e["id"])
            edges.append(routing._EdgeData(
                e["from_node_id"], e["to_node_id"], e["distance"], e["weight"], e["waypoints"]))
        for o in ex["objects"]:
            entries[o["id"]] = o["entry_node_ids"]

    return routing.build_graph(nodes, edges), plan_meta, entries


def _route(exports, *, from_node=None, from_object=None, to_node=None, to_object=None,
           avoid_stairs=False):
    (adjacency, nodes, edge_costs, edge_waypoints), plan_meta, entries = _build(exports)
    starts = [from_node] if from_node is not None else entries[from_object]
    ends = [to_node] if to_node is not None else entries[to_object]
    return routing._compute_route_on_graph(
        adjacency, nodes, edge_costs, edge_waypoints, starts, ends,
        avoid_stairs=avoid_stairs,
        plan_meta_fn=lambda ids: {i: plan_meta[i] for i in ids},
        from_object_id=from_object, to_object_id=to_object,
        from_node_id=from_node, to_node_id=to_node,
    )


CASES = [
    pytest.param(
        ["offline_export_structure5"], "live_route_5242_to_500",
        dict(from_node=5242, to_object=500), id="ulk_5242_to_500",
    ),
    pytest.param(
        ["offline_export_guk_structure1", "offline_export_guk_structure5"],
        "live_route_5773_to_37",
        dict(from_node=5773, to_object=37), id="guk_5773_to_37_outdoor_penalty",
    ),
]


@pytest.mark.parametrize("exports,live,endpoints", CASES)
def test_matches_live_route(exports, live, endpoints):
    expected = _load(live)
    route = _route([_load(e) for e in exports], **endpoints)

    assert route.total_distance == pytest.approx(expected["total_distance"], abs=0.05)
    assert route.from_node_id == expected["from_node_id"]
    assert route.to_node_id == expected["to_node_id"]
    assert route.from_object_id == expected["from_object_id"]
    assert route.to_object_id == expected["to_object_id"]

    assert len(route.steps) == len(expected["steps"])
    for got, exp in zip(route.steps, expected["steps"]):
        ctx = f"step {exp['step']}"
        assert got.step == exp["step"], ctx
        assert got.direction == exp["direction"], ctx
        assert got.instruction == exp["instruction"], ctx
        assert got.plan_id == exp["plan_id"], ctx
        assert got.node_id == exp["node_id"], ctx
        assert got.floor_name == exp["floor_name"], ctx
        assert got.distance_m == pytest.approx(exp["distance_m"], abs=0.05), ctx


@pytest.mark.parametrize("exports,live,endpoints", CASES)
def test_segments_match_live_route(exports, live, endpoints):
    expected = _load(live)["segments"]
    route = _route([_load(e) for e in exports], **endpoints)

    assert [s.plan_id for s in route.segments] == [s["plan_id"] for s in expected]
    for got, exp in zip(route.segments, expected):
        assert got.floor_id == exp["floor_id"]
        assert got.floor_name == exp["floor_name"]
        assert got.image_pixel_width == pytest.approx(exp["image_pixel_width"])
        assert got.image_pixel_height == pytest.approx(exp["image_pixel_height"])
        assert len(got.polyline) == len(exp["polyline"]), f"plan {exp['plan_id']} polyline length"
        for p, q in zip(got.polyline, exp["polyline"]):
            assert p["x"] == pytest.approx(q["x"], abs=1e-6)
            assert p["y"] == pytest.approx(q["y"], abs=1e-6)


def test_unknown_endpoint_raises():
    (adjacency, nodes, edge_costs, edge_waypoints), _, entries = _build(
        [_load("offline_export_structure5")])
    with pytest.raises(ValueError):
        routing._compute_route_on_graph(
            adjacency, nodes, edge_costs, edge_waypoints, [999_999], entries[500],
            avoid_stairs=False, plan_meta_fn=lambda ids: {},
        )


@pytest.mark.parametrize("exports,live,endpoints", CASES)
def test_segments_carry_the_real_plan_width_in_metres(exports, live, endpoints):
    """Клиент выбирает начальный зум по реальной ширине плана (метры), а не одним числом на все планы."""
    loaded = [_load(e) for e in exports]
    width_by_plan = {fl["plan"]["id"]: fl["plan"].get("real_width") for ex in loaded for fl in ex["floors"] if fl["plan"]}
    route = _route(loaded, **endpoints)
    assert route.segments and all(s.real_width == width_by_plan[s.plan_id] for s in route.segments)
    assert any(s.real_width for s in route.segments), "в фикстурах у планов должна быть ширина в метрах"
