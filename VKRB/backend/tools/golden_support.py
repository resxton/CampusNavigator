"""
Shared helpers for the routing golden corpus: build a graph from offline-export dicts and
run app.services.routing on it without a database. Used by gen_routing_golden.py (to compute
expected results) and by the pytest suites.
"""
import dataclasses
from typing import Optional

from app.services import routing

ERR_ENDPOINT = "endpoint_not_found"
ERR_NO_ROUTE = "no_route"


def collect_outdoor_links(exports: list[dict]) -> list[routing._OutdoorLinkData]:
    """Outdoor links of all exports (a pair is listed by both structures; dedupe by node pair)."""
    links: dict[tuple[int, int], routing._OutdoorLinkData] = {}
    for ex in exports:
        for l in ex.get("outdoor_links", []):
            key = (min(l["from_node_id"], l["to_node_id"]), max(l["from_node_id"], l["to_node_id"]))
            links.setdefault(key, routing._OutdoorLinkData(
                l["from_node_id"], l["to_node_id"], l["distance_m"], l.get("blocked", False), l.get("path")))
    return [links[k] for k in sorted(links)]


def build(exports: list[dict]):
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
                shaft_id=n.get("shaft_id"), floor_level=fl.get("level"),
                exit_zone=n.get("exit_zone", "outside"),
            ))
        for e in ex["nav_edges"]:
            if e["id"] in seen_edges:
                continue
            seen_edges.add(e["id"])
            edges.append(routing._EdgeData(
                e["from_node_id"], e["to_node_id"], e["distance"], e["weight"], e["waypoints"]))
        for o in ex["objects"]:
            entries[o["id"]] = o["entry_node_ids"]

    return routing.build_graph(nodes, edges, collect_outdoor_links(exports)), plan_meta, entries


def route(exports: list[dict], *, from_node: Optional[int] = None, from_object: Optional[int] = None,
          to_node: Optional[int] = None, to_object: Optional[int] = None,
          avoid_stairs: bool = False, exclude_stairs: bool = False) -> routing.RouteData:
    """Raises ValueError like compute_route; unknown objects/entry-less objects count as endpoint errors."""
    (adjacency, nodes, edge_costs, edge_waypoints), plan_meta, entries = build(exports)
    starts = [from_node] if from_node is not None else entries.get(from_object, [])
    ends = [to_node] if to_node is not None else entries.get(to_object, [])
    return routing._compute_route_on_graph(
        adjacency, nodes, edge_costs, edge_waypoints, starts, ends,
        avoid_stairs=avoid_stairs, exclude_stairs=exclude_stairs,
        outdoor_paths=routing.outdoor_path_map(collect_outdoor_links(exports)),
        plan_meta_fn=lambda ids: {i: plan_meta[i] for i in ids},
        from_object_id=from_object, to_object_id=to_object,
        from_node_id=from_node, to_node_id=to_node,
    )


def query_kwargs(query: dict) -> dict:
    kw = {}
    for side in ("from", "to"):
        q = query[side]
        kw[f"{side}_{q['kind']}"] = q["id"]
    return kw


def expected_for(exports: list[dict], query: dict, avoid_stairs: bool, exclude_stairs: bool = False) -> dict:
    """The corpus' expected_route: a route summary, or {"error": ...}."""
    try:
        r = route(exports, avoid_stairs=avoid_stairs, exclude_stairs=exclude_stairs, **query_kwargs(query))
    except ValueError as exc:
        return {"error": ERR_NO_ROUTE if "No route" in str(exc) else ERR_ENDPOINT}
    return {
        "total_distance": r.total_distance,
        "steps": [
            {"step": s.step, "direction": s.direction, "instruction": s.instruction,
             "plan_id": s.plan_id, "node_id": s.node_id, "distance_m": s.distance_m,
             **({"outdoor_path": s.outdoor_path} if s.outdoor_path else {})}
            for s in r.steps
        ],
        "segment_plan_ids": [s.plan_id for s in r.segments],
    }
