"""
Generate the shared routing golden corpus (tests/golden/cases/*.json).

Each case: {name, exports: [offline export dicts], query: {from, to: {kind, id}},
avoid_stairs, expected_route}. expected_route is computed by app.services.routing (the
reference implementation) and is either a route summary or {"error": ...}. The same files are
run by pytest (tests/test_routing_corpus.py) and by iOS XCTest (GoldenCorpusTests.swift), so
any drift between the Python and Swift routers shows up as a failing case.

Usage (from backend/):
    python -m tools.gen_routing_golden [--mirror-ios | --ios-dir PATH]

By default the corpus is written ONLY to tests/golden/cases. The iOS mirror is opt-in:
--mirror-ios copies it to NavigatorPrototypeTests/Fixtures/golden in the sibling iOS project
(or --ios-dir PATH to any directory); stale case files there are removed. Do not mirror cases
the Swift router cannot pass yet (the shaft_* / random_shaft_* cases need the Swift port of
shaft grouping and Floor.level).
"""
import argparse
import json
import math
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.golden_support import expected_for  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent
CASES_DIR = BACKEND / "tests" / "golden" / "cases"
DEFAULT_IOS_DIR = (BACKEND.parent.parent / "NavigatorPrototype" / "NavigatorPrototypeTests"
                   / "Fixtures" / "golden")


class Structure:
    """Tiny builder for an offline-export dict. Plan id = plan_base + floor index."""

    def __init__(self, sid: int, name: str, building: str, floors: int = 1, plan_base: int = None,
                 floor_names: list[str] = None, levels: list = None):
        self.sid, self.name, self.building = sid, name, building
        self.plan_base = plan_base if plan_base is not None else sid * 10
        self.floor_names = floor_names or [f"{i + 1} этаж" for i in range(floors)]
        # Floor.level per floor index (None entries: level not set); omitted from export if absent
        self.levels = levels
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self.objects: list[dict] = []
        self.outdoor_links: list[dict] = []
        self._node_pos: dict[int, tuple[float, float]] = {}

    def node(self, nid, floor, x, y, ntype="corridor", name=None, lat=None, lon=None, shaft=None, zone=None):
        self.nodes.append(dict(id=nid, plan_id=self.plan_base + floor, x=float(x), y=float(y),
                               name=name, node_type=ntype, lat=lat, lon=lon))
        if zone is not None:   # additive: absent in the pre-zone corpus (means 'outside')
            self.nodes[-1]["exit_zone"] = zone
        if shaft is not None:
            self.nodes[-1]["shaft_id"] = shaft
        self._node_pos[nid] = (float(x), float(y))

    def edge(self, a, b, distance=None, weight=1.0):
        if distance is None:
            (ax, ay), (bx, by) = self._node_pos[a], self._node_pos[b]
            distance = round(math.hypot(ax - bx, ay - by) / 10, 3)
        self.edges.append(dict(id=self.sid * 100000 + len(self.edges) + 1, from_node_id=a,
                               to_node_id=b, distance=float(distance), weight=float(weight),
                               waypoints=None))

    def obj(self, oid, floor, name, entries):
        self.objects.append(dict(id=oid, plan_id=self.plan_base + floor, object_type_id=1,
                                 object_type_name="Помещение", name=name, description=None,
                                 polygon_points=None, entry_node_ids=list(entries)))

    def link(self, a, b, distance_m, path=None, blocked=False, duration_s=None):
        """Outdoor link (offline-export `outdoor_links`); list it in the export of BOTH structures."""
        self.outdoor_links.append(dict(from_node_id=min(a, b), to_node_id=max(a, b), distance_m=float(distance_m),
                                       duration_s=duration_s, blocked=blocked, path=path))

    def export(self) -> dict:
        floors = []
        for i, fname in enumerate(self.floor_names):
            pid = self.plan_base + i
            floors.append(dict(id=pid, name=fname, sort_order=i + 1, plan=dict(
                id=pid, floor_id=pid, photo_url=None, real_width=100.0, real_height=100.0,
                resolution=10.0, image_pixel_width=1000.0, image_pixel_height=1000.0)))
            if self.levels is not None and self.levels[i] is not None:
                floors[-1]["level"] = self.levels[i]
        ex = dict(version="synthetic", structure_id=self.sid, structure_name=self.name,
                  building_name=self.building, campus_name="Тест", floors=floors,
                  nav_nodes=self.nodes, nav_edges=self.edges, objects=self.objects)
        if self.outdoor_links:   # additive field: absent in the pre-outdoor corpus
            ex["outdoor_links"] = self.outdoor_links
        return ex


def ref(kind, id_):
    return {"kind": kind, "id": id_}


CASES: list[dict] = []


def case(name, structures, frm, to, avoid_stairs=False, exclude_stairs=False):
    CASES.append(dict(name=name, exports=[s.export() for s in structures],
                      query={"from": frm, "to": to}, avoid_stairs=avoid_stairs,
                      **({"exclude_stairs": True} if exclude_stairs else {})))


def corridor_structure(sid, name, building, floors=1):
    """Room 1 - corridor - corner - corridor - room, an L-shaped route on floor 0."""
    s = Structure(sid, name, building, floors)
    b = sid * 1000
    s.node(b + 1, 0, 0, 0, "room", "A")
    s.node(b + 2, 0, 100, 0)
    s.node(b + 3, 0, 200, 0)
    s.node(b + 4, 0, 200, 100)
    s.node(b + 5, 0, 200, 200, "room", "B")
    for x, y in [(1, 2), (2, 3), (3, 4), (4, 5)]:
        s.edge(b + x, b + y)
    s.obj(sid * 100 + 1, 0, "A", [b + 1])
    s.obj(sid * 100 + 2, 0, "B", [b + 5])
    return s


def two_floor_stairs_elevator():
    """Floor 0: start - hub - {stairs С1 (short), elevator Л1 (long)}; floor 1: same, then target."""
    s = Structure(1, "Корпус 1", "Здание 1", floors=2)
    s.node(1, 0, 0, 0, "room", "Старт")
    s.node(2, 0, 100, 0)
    s.node(3, 0, 100, 100, "stairs", "С1")
    s.node(4, 0, 300, 0, "elevator", "Л1")
    s.edge(1, 2); s.edge(2, 3); s.edge(2, 4)
    s.node(11, 1, 100, 100, "stairs", "С1")
    s.node(12, 1, 300, 0, "elevator", "Л1")
    s.node(13, 1, 200, 100)
    s.node(14, 1, 200, 200, "room", "Цель")
    s.edge(11, 13); s.edge(12, 13); s.edge(13, 14)
    s.obj(101, 0, "Старт", [1]); s.obj(102, 1, "Цель", [14])
    return s


def build_outdoor_link_cases(exits):
    """outdoor_link_*: saved pedestrian walks (outdoor_link) replace the straight-line fallback.
    NOT mirrored to iOS yet (the Swift port reads the links in a separate stage)."""
    path_13 = [dict(lat=55.7650, lon=37.6850), dict(lat=55.7655, lon=37.6860), dict(lat=55.7660, lon=37.6870)]

    def world(links_for):
        e1 = exits(1, "Здание 1", 55.7650, 37.6850, 1000)
        e2 = exits(2, "Здание 1", 55.7652, 37.6853, 2000)
        e3 = exits(3, "Здание 2", 55.7660, 37.6870, 3000)
        for s, args in links_for(e1, e2, e3):
            s.link(*args[0], **args[1])
        return e1, e2, e3

    # walk much longer than the straight line, with a path; both structures list the link
    def long_walk(e1, e2, e3):
        return [(s, ((1002, 3002), dict(distance_m=500.0, duration_s=360.0, path=path_13))) for s in (e1, e3)]
    e1, e2, e3 = world(long_walk)
    case("outdoor_link_instead_of_haversine", [e1, e3], ref("object", 101), ref("object", 301))
    case("outdoor_link_reverse_direction_reverses_path", [e1, e3], ref("object", 301), ref("object", 101))

    # manual edit: shorter than the straight line, no path
    def manual(e1, e2, e3):
        return [(s, ((1002, 3002), dict(distance_m=120.0))) for s in (e1, e3)]
    e1, e2, e3 = world(manual)
    case("outdoor_link_manual_override", [e1, e3], ref("object", 101), ref("object", 301))

    # blocked: no edge at all
    def blocked(e1, e2, e3):
        return [(s, ((1002, 3002), dict(distance_m=200.0, blocked=True))) for s in (e1, e3)]
    e1, e2, e3 = world(blocked)
    case("outdoor_link_blocked_no_route", [e1, e3], ref("object", 101), ref("object", 301))

    # blocked direct pair, detour through the third structure (e1-e2 same building: penalty)
    def blocked_detour(e1, e2, e3):
        return [(s, ((1002, 3002), dict(distance_m=200.0, blocked=True))) for s in (e1, e3)]
    e1, e2, e3 = world(blocked_detour)
    case("outdoor_link_blocked_detour_via_third", [e1, e2, e3], ref("object", 101), ref("object", 301))

    # a link for another pair only: this pair falls back to Haversine
    def other_pair(e1, e2, e3):
        return [(s, ((1002, 2002), dict(distance_m=60.0))) for s in (e1, e2)]
    e1, e2, e3 = world(other_pair)
    case("outdoor_link_missing_falls_back_to_haversine", [e1, e3], ref("object", 101), ref("object", 301))

    # same building: the indoor-preference penalty is added on top of the walk
    def same_building(e1, e2, e3):
        return [(s, ((1002, 2002), dict(distance_m=40.0, path=path_13[:2]))) for s in (e1, e2)]
    e1, e2, e3 = world(same_building)
    case("outdoor_link_same_building_keeps_penalty", [e1, e2], ref("object", 101), ref("object", 201))


def build_outdoor_zone_cases():
    """outdoor_zone_*: exits have a class (exit_zone: outside | inside); outdoor edges only join
    exits of the same class. NOT mirrored to iOS yet."""
    def ex(sid, building, base, zone, lat, lon):
        s = Structure(sid, f"Корпус {sid}", building)
        s.node(base + 1, 0, 0, 0, "room", "R")
        s.node(base + 2, 0, 100, 0, "exit", "Выход", lat=lat, lon=lon, zone=zone)
        s.edge(base + 1, base + 2, distance=10)
        s.obj(sid * 100 + 1, 0, "R", [base + 1])
        return s

    # outside pair by an ORS link
    a = ex(1, "Здание 1", 1000, "outside", 55.7650, 37.6850)
    b = ex(2, "Здание 2", 2000, "outside", 55.7660, 37.6870)
    path = [dict(lat=55.7650, lon=37.6850), dict(lat=55.7655, lon=37.6860), dict(lat=55.7660, lon=37.6870)]
    for s in (a, b):
        s.link(1002, 2002, distance_m=420.0, duration_s=300.0, path=path)
    case("outdoor_zone_outside_pair_by_ors_link", [a, b], ref("object", 101), ref("object", 201))

    # inside pair by a manual link; no GPS needed
    a = ex(1, "Здание 1", 1000, "inside", None, None)
    b = ex(2, "Здание 1", 2000, "inside", None, None)
    for s in (a, b):
        s.link(1002, 2002, distance_m=35.0)
    case("outdoor_zone_inside_pair_manual_link_no_gps", [a, b], ref("object", 101), ref("object", 201))

    # inside pair without a link: Haversine fallback (+ same-building penalty); without GPS: no edge
    a = ex(1, "Здание 1", 1000, "inside", 55.7650, 37.6850)
    b = ex(2, "Здание 1", 2000, "inside", 55.7651, 37.6851)
    case("outdoor_zone_inside_pair_without_link_falls_back", [a, b], ref("object", 101), ref("object", 201))
    a = ex(1, "Здание 1", 1000, "inside", None, None)
    b = ex(2, "Здание 1", 2000, "inside", None, None)
    case("outdoor_zone_inside_pair_without_link_or_gps_no_route", [a, b], ref("object", 101), ref("object", 201))

    # cross-class pair: no edge and no fallback, even with a link record for it
    a = ex(1, "Здание 1", 1000, "inside", 55.7650, 37.6850)
    b = ex(2, "Здание 1", 2000, "outside", 55.7651, 37.6851)
    case("outdoor_zone_cross_class_no_route", [a, b], ref("object", 101), ref("object", 201))
    a = ex(1, "Здание 1", 1000, "inside", 55.7650, 37.6850)
    b = ex(2, "Здание 1", 2000, "outside", 55.7651, 37.6851)
    for s in (a, b):
        s.link(1002, 2002, distance_m=10.0)
    case("outdoor_zone_cross_class_link_is_ignored", [a, b], ref("object", 101), ref("object", 201))

    # cross-class exits + an indoor passage in the same building: the route goes inside
    pa = Structure(1, "Корпус 1", "Здание 1")
    pa.node(1, 0, 0, 0, "room", "A"); pa.node(2, 0, 100, 0, "passage", "П")
    pa.node(3, 0, 100, 100, "exit", "Выход", lat=55.7650, lon=37.6850, zone="inside")
    pa.edge(1, 2, distance=10); pa.edge(1, 3, distance=10); pa.obj(101, 0, "A", [1])
    pb = Structure(2, "Корпус 2", "Здание 1")
    pb.node(11, 0, 0, 0, "passage", "П"); pb.node(12, 0, 100, 0, "room", "B")
    pb.node(13, 0, 100, 100, "exit", "Выход", lat=55.7650, lon=37.68501, zone="outside")
    pb.edge(11, 12, distance=10); pb.edge(13, 12, distance=10); pb.obj(201, 0, "B", [12])
    case("outdoor_zone_cross_class_goes_through_passage", [pa, pb], ref("object", 101), ref("object", 201))


def build_hand_cases():
    s = corridor_structure(1, "Корпус 1", "Здание 1")
    case("basic_corridor_turn", [s], ref("object", 101), ref("object", 102))
    case("basic_node_to_node", [s], ref("node", 1001), ref("node", 1005))

    st = two_floor_stairs_elevator()
    case("stairs_preferred_when_allowed", [st], ref("object", 101), ref("object", 102), False)
    case("avoid_stairs_uses_elevator", [st], ref("object", 101), ref("object", 102), True)

    # Stairs are the only vertical link: avoid_stairs must still produce a route (penalty, not ban).
    only = Structure(1, "Корпус 1", "Здание 1", floors=2)
    only.node(1, 0, 0, 0, "room", "Старт"); only.node(2, 0, 100, 0, "stairs", "С1")
    only.node(3, 1, 100, 0, "stairs", "С1"); only.node(4, 1, 200, 0, "room", "Цель")
    only.edge(1, 2); only.edge(3, 4)
    only.obj(101, 0, "Старт", [1]); only.obj(102, 1, "Цель", [4])
    case("avoid_stairs_only_stairs_available", [only], ref("object", 101), ref("object", 102), True)
    case("exclude_stairs_only_stairs_no_route", [only], ref("object", 101), ref("object", 102), exclude_stairs=True)
    case("exclude_stairs_uses_elevator", [st], ref("object", 101), ref("object", 102), exclude_stairs=True)
    case("exclude_stairs_start_is_stairs", [only], ref("node", 2), ref("node", 4), exclude_stairs=True)
    case("exclude_stairs_same_stair_endpoint", [only], ref("node", 2), ref("node", 2), exclude_stairs=True)


    # Three floors: elevator cost scales with the number of floors crossed.
    tall = Structure(1, "Корпус 1", "Здание 1", floors=3)
    tall.node(1, 0, 0, 0, "room", "Старт"); tall.node(2, 0, 100, 0, "elevator", "Л1")
    tall.node(3, 2, 100, 0, "elevator", "Л1"); tall.node(4, 2, 200, 0, "room", "Цель")
    tall.node(5, 1, 100, 0, "elevator", "Л1")
    tall.edge(1, 2); tall.edge(3, 4)
    tall.obj(101, 0, "Старт", [1]); tall.obj(102, 2, "Цель", [4])
    case("elevator_three_floors", [tall], ref("object", 101), ref("object", 102))

    # Passage between two structures of one building.
    a = Structure(1, "Корпус 1", "Здание 1")
    a.node(1, 0, 0, 0, "room", "A"); a.node(2, 0, 100, 0); a.node(3, 0, 200, 0, "passage", "Переход")
    a.edge(1, 2); a.edge(2, 3); a.obj(101, 0, "A", [1])
    b = Structure(2, "Корпус 2", "Здание 1")
    b.node(11, 0, 0, 0, "passage", "Переход"); b.node(12, 0, 100, 0); b.node(13, 0, 100, 100, "room", "B")
    b.edge(11, 12); b.edge(12, 13); b.obj(201, 0, "B", [13])
    case("passage_same_building", [a, b], ref("object", 101), ref("object", 201))
    case("passage_reverse_direction", [a, b], ref("object", 201), ref("object", 101))
    # Same passage name but different building: must NOT connect.
    c = Structure(3, "Корпус 3", "Здание 2")
    c.node(21, 0, 0, 0, "passage", "Переход"); c.node(22, 0, 100, 0, "room", "C")
    c.edge(21, 22); c.obj(301, 0, "C", [22])
    case("passage_other_building_not_linked", [a, c], ref("object", 101), ref("object", 301))
    # Only one of the two structures downloaded: destination unknown.
    case("passage_structure_not_downloaded", [a], ref("object", 101), ref("object", 201))

    # Outdoor exit <-> exit, same building (penalized) and different buildings.
    def exits(sid, building, lat, lon, base):
        s = Structure(sid, f"Корпус {sid}", building)
        s.node(base + 1, 0, 0, 0, "room", "R"); s.node(base + 2, 0, 100, 0, "exit", "Выход", lat=lat, lon=lon)
        s.edge(base + 1, base + 2); s.obj(sid * 100 + 1, 0, "R", [base + 1])
        return s
    e1 = exits(1, "Здание 1", 55.7650, 37.6850, 1000)
    e2 = exits(2, "Здание 1", 55.7652, 37.6853, 2000)
    e3 = exits(3, "Здание 2", 55.7660, 37.6870, 3000)
    case("outdoor_same_building", [e1, e2], ref("object", 101), ref("object", 201))
    case("outdoor_cross_building", [e1, e3], ref("object", 101), ref("object", 301))
    case("outdoor_three_structures_chain", [e1, e2, e3], ref("object", 101), ref("object", 301))
    # Exit without GPS never gets an outdoor edge.
    nogps = exits(4, "Здание 3", None, None, 4000)
    case("outdoor_exit_without_gps_unreachable", [e1, nogps], ref("object", 101), ref("object", 401))

    build_outdoor_link_cases(exits)

    # Same building: passage (5) beats outdoor (gps + 80 penalty).
    pa = Structure(1, "Корпус 1", "Здание 1")
    pa.node(1, 0, 0, 0, "room", "A"); pa.node(2, 0, 100, 0, "passage", "П")
    pa.node(3, 0, 100, 100, "exit", "Выход", lat=55.7650, lon=37.6850)
    pa.edge(1, 2, distance=10); pa.edge(1, 3, distance=10); pa.obj(101, 0, "A", [1])
    pb = Structure(2, "Корпус 2", "Здание 1")
    pb.node(11, 0, 0, 0, "passage", "П"); pb.node(12, 0, 100, 0, "room", "B")
    pb.node(13, 0, 100, 100, "exit", "Выход", lat=55.7650, lon=37.68501)
    pb.edge(11, 12, distance=10); pb.edge(13, 12, distance=10); pb.obj(201, 0, "B", [12])
    case("passage_beats_outdoor_same_building", [pa, pb], ref("object", 101), ref("object", 201))

    # Ties: diamond with two equal-cost routes (ids 2 and 3), and a mirrored one with reversed ids.
    d = Structure(1, "Корпус 1", "Здание 1")
    d.node(1, 0, 0, 100, "room", "S"); d.node(2, 0, 100, 0); d.node(3, 0, 100, 200)
    d.node(4, 0, 200, 100, "room", "T")
    d.edge(1, 2, 10); d.edge(1, 3, 10); d.edge(2, 4, 10); d.edge(3, 4, 10)
    d.obj(101, 0, "S", [1]); d.obj(102, 0, "T", [4])
    case("tie_diamond_equal_paths", [d], ref("object", 101), ref("object", 102))
    case("tie_diamond_reverse_query", [d], ref("object", 102), ref("object", 101))
    d2 = Structure(1, "Корпус 1", "Здание 1")
    d2.node(1, 0, 0, 100, "room", "S"); d2.node(7, 0, 100, 0); d2.node(3, 0, 100, 200)
    d2.node(4, 0, 200, 100, "room", "T")
    d2.edge(1, 7, 10); d2.edge(1, 3, 10); d2.edge(7, 4, 10); d2.edge(3, 4, 10)
    d2.obj(101, 0, "S", [1]); d2.obj(102, 0, "T", [4])
    case("tie_diamond_edges_listed_other_order", [d2], ref("object", 101), ref("object", 102))

    # Multi-entry destination: two entries at equal distance (best end chosen by (cost, id)).
    m = Structure(1, "Корпус 1", "Здание 1")
    m.node(1, 0, 0, 0, "room", "S"); m.node(2, 0, 100, 0)
    m.node(9, 0, 200, 0, "room", "T-восток"); m.node(5, 0, 100, 100, "room", "T-юг")
    m.edge(1, 2, 10); m.edge(2, 9, 10); m.edge(2, 5, 10)
    m.obj(101, 0, "S", [1]); m.obj(102, 0, "T", [9, 5])
    case("multi_entry_destination_equal", [m], ref("object", 101), ref("object", 102))
    # Multi-entry on both sides, different distances.
    m2 = Structure(1, "Корпус 1", "Здание 1")
    m2.node(1, 0, 0, 0, "room", "S1"); m2.node(2, 0, 0, 100, "room", "S2")
    m2.node(3, 0, 100, 0); m2.node(4, 0, 200, 0, "room", "T1"); m2.node(5, 0, 100, 100, "room", "T2")
    m2.edge(1, 3, 30); m2.edge(2, 3, 12); m2.edge(3, 4, 25); m2.edge(3, 5, 9); m2.edge(2, 5, 25)
    m2.obj(101, 0, "S", [1, 2]); m2.obj(102, 0, "T", [4, 5])
    case("multi_entry_both_sides", [m2], ref("object", 101), ref("object", 102))
    # Start entry is itself an end entry: single-node route.
    case("start_equals_end_entry", [m2], ref("object", 101), ref("node", 2))

    # Errors.
    u = Structure(1, "Корпус 1", "Здание 1")
    u.node(1, 0, 0, 0, "room", "A"); u.node(2, 0, 100, 0)
    u.node(3, 0, 500, 0); u.node(4, 0, 600, 0, "room", "B")
    u.edge(1, 2); u.edge(3, 4); u.obj(101, 0, "A", [1]); u.obj(102, 0, "B", [4])
    case("unreachable_disconnected", [u], ref("object", 101), ref("object", 102))
    case("unknown_start_node", [u], ref("node", 99999), ref("object", 102))
    case("unknown_destination_object", [u], ref("object", 101), ref("object", 99999))
    u.obj(103, 0, "Без входов", [])
    case("object_without_entries", [u], ref("object", 101), ref("object", 103))
    case("avoid_stairs_unreachable_still_error", [u], ref("object", 101), ref("object", 102), True)


def random_world(seed: int, use_shafts: bool = False):
    """Random multi-structure world on an integer lattice (small ints => many equal costs).

    use_shafts: vertical links get a shaft id, DIFFERENT names per floor, and Floor.level values
    (sometimes fractional / negative). The base stream of `rng` is untouched, so use_shafts=False
    reproduces the original corpus exactly."""
    rng = random.Random(seed)
    srng = random.Random(seed + 777)
    next_shaft = [0]
    nid = [0]

    def new_id():
        nid[0] += 1
        return nid[0]

    structures = []
    plan = [0]
    layout = [("Корпус 1", "Здание A"), ("Корпус 2", "Здание A"), ("Корпус 3", "Здание B")]
    shared_names = ["С1", "Л1"]
    for si, (sname, bname) in enumerate(layout, start=1):
        floors = rng.choice([1, 2, 3])
        s = Structure(si, sname, bname, floors, plan_base=si * 10)
        if use_shafts:
            lv, cur = [], srng.choice([-1.0, 1.0])
            for _ in range(floors):
                lv.append(cur)
                cur += srng.choice([1.0, 1.0, 0.5, 2.0])
            s.levels = lv
        by_floor = []
        for f in range(floors):
            ids = []
            n = rng.randint(4, 8)
            cells = rng.sample([(c, r) for c in range(4) for r in range(4)], n)
            for (c, r) in cells:
                t = rng.choices(["corridor", "room"], [3, 2])[0]
                i = new_id()
                s.node(i, f, c * 100, r * 100, t, f"к{i}" if t == "room" else None)
                ids.append(i)
            # random spanning tree + extras; integer distances 1..3 produce ties
            order = ids[:]
            rng.shuffle(order)
            for k in range(1, len(order)):
                s.edge(order[k], order[rng.randrange(k)], rng.randint(1, 3))
            for _ in range(rng.randint(0, 3)):
                a, b = rng.sample(ids, 2)
                s.edge(a, b, rng.randint(1, 3), rng.choice([1.0, 1.0, 2.0]))
            by_floor.append(ids)
        # vertical links: same name+type on several floors of this structure
        for name, ntype in zip(shared_names, ["stairs", "elevator"]):
            if floors > 1 and rng.random() < 0.8:
                next_shaft[0] += 1
                for f in range(floors):
                    i = new_id()
                    if use_shafts:
                        s.node(i, f, 450 + 10 * f, 50, ntype, f"{name}-{f}", shaft=next_shaft[0])
                    else:
                        s.node(i, f, 450 + 10 * f, 50, ntype, name)
                    s.edge(i, rng.choice(by_floor[f]), rng.randint(1, 3))
                    by_floor[f].append(i)
        # passage + exit on floor 0
        i = new_id()
        s.node(i, 0, 500, 500, "passage", "Переход")
        s.edge(i, rng.choice(by_floor[0]), rng.randint(1, 3))
        by_floor[0].append(i)
        if rng.random() < 0.9:
            i = new_id()
            lat = 55.76 + rng.randint(0, 3) * 0.0001
            lon = 37.68 + rng.randint(0, 3) * 0.0001
            s.node(i, 0, 520, 500, "exit", "Выход", lat=lat, lon=lon)
            s.edge(i, rng.choice(by_floor[0]), rng.randint(1, 3))
            by_floor[0].append(i)
        # objects: every room, sometimes with a second entry
        for f, ids in enumerate(by_floor):
            rooms = [n["id"] for n in s.nodes if n["plan_id"] == s.plan_base + f and n["node_type"] == "room"]
            for r in rooms:
                entries = [r]
                if rng.random() < 0.3:
                    entries.append(rng.choice(ids))
                s.obj(r + 100000, f, f"o{r}", sorted(set(entries)))
        structures.append(s)
        plan[0] += floors
    return structures


def build_random_cases(count=60, use_shafts=False, prefix="random"):
    for seed in range(count):
        structures = random_world(1000 + seed, use_shafts=use_shafts)
        rng = random.Random(5000 + seed)
        # Sometimes drop a structure: partial downloads.
        chosen = structures if rng.random() < 0.8 else rng.sample(structures, 2)
        objs = [o for s in chosen for o in s.objects]
        nodes = [n["id"] for s in chosen for n in s.nodes]
        if len(objs) < 2:
            continue
        frm = rng.choice(objs)
        to = rng.choice(objs)
        frm_ref = ref("object", frm["id"]) if rng.random() < 0.7 else ref("node", rng.choice(nodes))
        to_ref = ref("object", to["id"]) if rng.random() < 0.7 else ref("node", rng.choice(nodes))
        CASES.append(dict(name=f"{prefix}_{seed:03d}", exports=[s.export() for s in chosen],
                          query={"from": frm_ref, "to": to_ref}, avoid_stairs=rng.random() < 0.4))


def _vertical_structure(kind, floors, names=None, levels=None, shafts=True, stops=None, floor_names=None):
    """
    One vertical link (`kind`: stairs|elevator) over `floors` floors, one node per stop floor,
    each connected to a hall corridor node. Floor 0 also has the start room, the last stop
    floor the target room. names: per-floor node names (default: all "Л1"/"С1"); shafts: give
    the nodes shaft_id=1; stops: floor indexes that have a node (default all).
    """
    stops = list(range(floors)) if stops is None else stops
    s = Structure(1, "Корпус 1", "Здание 1", floors, floor_names=floor_names, levels=levels)
    ntype = kind
    default = "Л1" if kind == "elevator" else "С1"
    first, last = stops[0], stops[-1]
    s.node(1, first, 0, 0, "room", "Старт")
    s.node(2, first, 100, 0)
    s.edge(1, 2)
    s.node(3, last, 100, 0)
    s.node(4, last, 200, 0, "room", "Цель")
    s.edge(3, 4)
    for f in stops:
        nid = 100 + f
        s.node(nid, f, 100, 50, ntype, (names[f] if names else default), shaft=1 if shafts else None)
        if f == first:
            s.edge(nid, 2, 5)
        elif f == last:
            s.edge(nid, 3, 5)
    s.obj(101, first, "Старт", [1])
    s.obj(102, last, "Цель", [4])
    return s


def build_shaft_cases():
    """Cases for shaft-based vertical links and Floor.level (Python-only until the Swift port)."""
    # 9-floor lift, a node on every floor: 1→9 stays ONE step ("Поднимитесь на лифте на 9 этаж").
    nine = _vertical_structure("elevator", 9)
    case("shaft_elevator_nine_floors_one_step", [nine], ref("object", 101), ref("object", 102))
    nine_noshaft = _vertical_structure("elevator", 9, shafts=False)
    case("shaft_fallback_name_nine_floors", [nine_noshaft], ref("object", 101), ref("object", 102))
    # Lift that skips floor 3 (nodes on 0,1,3,4): 2→4 in floor numbers is a 2-floor hop.
    skip = _vertical_structure("elevator", 5, stops=[0, 1, 3, 4])
    case("shaft_elevator_skips_floor", [skip], ref("object", 101), ref("object", 102))
    # Stairs with DIFFERENT names on each floor, tied by one shaft: connected; without it: no route.
    names = ["Лест-А", "Лест-Б", "Лест-В"]
    case("shaft_stairs_different_names", [_vertical_structure("stairs", 3, names=names)],
         ref("object", 101), ref("object", 102))
    case("shaft_different_names_without_shaft_unreachable",
         [_vertical_structure("stairs", 3, names=names, shafts=False)], ref("object", 101), ref("object", 102))
    # Mezzanine: level 2.1 sits between floors 2 and 3; its name carries no parsable level.
    mezz = _vertical_structure("elevator", 4, floor_names=["1 этаж", "2 этаж", "Антресоль", "3 этаж"],
                               levels=[1, 2, 2.1, 3])
    case("shaft_mezzanine_between_2_and_3", [mezz], ref("object", 101), ref("object", 102))
    mezz_up = _vertical_structure("elevator", 3, floor_names=["2 этаж", "2.1 этаж", "3 этаж"],
                                  levels=[2, 2.1, 3])
    mezz_up.obj(103, 1, "Антресоль-зал", [100 + 1])
    case("shaft_mezzanine_numeric_name_goes_up", [mezz_up], ref("object", 101), ref("object", 103))
    # Basement: levels -1 and 1 are two floors apart (the name regexp would see 1 and 1).
    base = _vertical_structure("elevator", 2, floor_names=["-1 этаж", "1 этаж"], levels=[-1, 1])
    case("shaft_basement_level_cost", [base], ref("object", 101), ref("object", 102))
    # Half-filled levels: one floor lacks Floor.level, both fall back to the number in the name.
    half = _vertical_structure("elevator", 3, levels=[1, None, 3])
    case("shaft_partial_levels_fall_back_to_names", [half], ref("object", 101), ref("object", 102))
    # avoid_stairs: a stairs shaft and an elevator shaft side by side.
    both = _vertical_structure("stairs", 2, names=["Лест-А", "Лест-Б"])
    both.node(200, 0, 100, 80, "elevator", "Лифт-Х", shaft=2)
    both.node(201, 1, 100, 80, "elevator", "Лифт-Ю", shaft=2)
    both.edge(200, 2, 40)
    both.edge(201, 3, 40)
    case("shaft_avoid_stairs_uses_elevator_shaft", [both], ref("object", 101), ref("object", 102), True)
    case("shaft_prefers_stairs_when_allowed", [both], ref("object", 101), ref("object", 102), False)
    only = _vertical_structure("stairs", 2, names=["Лест-А", "Лест-Б"])
    case("shaft_avoid_stairs_only_stairs", [only], ref("object", 101), ref("object", 102), True)
    # A shafted node and a shaft-less node with the same name are NOT linked.
    mix = _vertical_structure("stairs", 2)
    mix.nodes[-1].pop("shaft_id")  # last node (floor 1 stairs) loses its shaft
    case("shaft_mixed_shaft_and_nameless_not_linked", [mix], ref("object", 101), ref("object", 102))


def _half_away_tenth(x: float) -> float:
    """What the old Swift `(x * 10).rounded() / 10` computes (round-half-away on x * 10)."""
    return math.floor(x * 10 + 0.5) / 10


def _straight(sid, a, b, c=None):
    """room - corridor - room (- corridor - room) on one line, so the middle runs are one segment."""
    s = Structure(sid, "Корпус 1", "Здание 1")
    dists = [a, b] + ([c] if c is not None else [])
    x = 0.0
    s.node(1, 0, x, 0, "room", "A")
    for i, d in enumerate(dists):
        x += 100
        last = i == len(dists) - 1
        s.node(i + 2, 0, x, 0, "room" if last else "corridor", "B" if last else None)
        s.edge(i + 1, i + 2, distance=d)
    s.obj(101, 0, "A", [1])
    s.obj(102, 0, "B", [len(dists) + 1])
    return s


def build_rounding_cases():
    """Distances on the 0.1 rounding boundary: Python round(x, 1) works on the exact binary
    value, while (x * 10).rounded() / 10 first rounds x * 10 to a double and can land on an
    exact .5 tie (0.15 -> 0.2 vs Python 0.1). Each case asserts it really diverges under the
    naive formula, so a future edit cannot silently turn it into a no-op."""
    ties = [n / 100 for n in range(5, 1000, 10) if round(n / 100, 1) != _half_away_tenth(n / 100)]
    # Step distance_m (a single edge) on a boundary value.
    for i, x in enumerate(ties[:6]):
        case(f"rounding_edge_{i}", [_straight(1, x, 1.0)], ref("object", 101), ref("object", 102))
    # total_distance on a boundary value that no single edge hits: search edge pairs a + b.
    found = []
    for a in (1.0, 2.0, 0.5, 0.3, 0.7):
        for n in range(5, 400, 10):
            t = n / 100
            b = round(t - a, 6)
            if b > 0 and round(a + b, 1) != _half_away_tenth(a + b) and round(b, 1) == _half_away_tenth(b) \
                    and round(a, 1) == _half_away_tenth(a):
                found.append((a, b))
    assert found, "no total-only rounding divergences found"
    for i, (a, b) in enumerate(found[:6]):
        case(f"rounding_total_{i}", [_straight(1, a, b)], ref("object", 101), ref("object", 102))
    # Merged corridor segment distance (sum of consecutive straight edges) on a boundary value.
    # The segment runs over edges 2..3 of the chain, so make *their* sum the boundary value.
    seg = [(a, b) for a in (0.05, 0.1, 0.2, 0.3, 0.4) for b in (0.1, 1.0, 2.0)
           if round(a + b, 1) != _half_away_tenth(a + b)]
    assert seg, "no segment rounding divergences found"
    for i, (a, b) in enumerate(seg[:4]):
        case(f"rounding_segment_{i}", [_straight(1, 1.0, a, b)], ref("object", 101), ref("object", 102))
    # Instruction text " ~Nм": Python round() is half-to-even (2.5 -> 2, 3.5 -> 4), not half-away.
    for i, (a, b) in enumerate([(1.25, 1.25), (1.5, 2.0), (2.0, 2.5), (3.0, 3.5)]):
        case(f"rounding_instruction_{i}", [_straight(1, 1.0, a, b)], ref("object", 101), ref("object", 102))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ios-dir", type=Path, default=None, help="also write the corpus to this directory")
    ap.add_argument("--mirror-ios", action="store_true",
                    help=f"also mirror the corpus to {DEFAULT_IOS_DIR} (off by default)")
    args = ap.parse_args()
    if args.mirror_ios and args.ios_dir is None:
        args.ios_dir = DEFAULT_IOS_DIR

    build_hand_cases()
    build_random_cases()
    build_rounding_cases()
    build_shaft_cases()
    build_outdoor_zone_cases()
    build_random_cases(30, use_shafts=True, prefix="random_shaft")
    names = [c["name"] for c in CASES]
    assert len(names) == len(set(names)), "duplicate case names"

    targets = [CASES_DIR] + ([args.ios_dir] if args.ios_dir else [])
    for t in targets:
        if t.exists():
            shutil.rmtree(t)
        t.mkdir(parents=True)
    errors = 0
    for c in CASES:
        c["expected_route"] = expected_for(c["exports"], c["query"], c["avoid_stairs"], c.get("exclude_stairs", False))
        errors += "error" in c["expected_route"]
        text = json.dumps(c, ensure_ascii=False, indent=1)
        for t in targets:
            (t / f"{c['name']}.json").write_text(text + "\n", encoding="utf-8")
    print(f"{len(CASES)} cases ({errors} expecting an error) -> " + ", ".join(str(t) for t in targets))


if __name__ == "__main__":
    main()
