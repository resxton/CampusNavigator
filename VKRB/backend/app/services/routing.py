"""
Routing service — builds a navigation graph from the DB and finds the shortest
path between two objects using Dijkstra's algorithm.

Inter-floor connections are handled automatically: nodes of type 'stairs' or
'elevator' that belong to the same shaft (NavNode.shaft_id) are treated as connected across
different plans with a travel-time penalty (INTER_FLOOR_COST metres per floor of level
difference). Nodes without a shaft fall back to the legacy rule: same name + type + structure.

Step collapsing rules:
- Consecutive corridor nodes on the same plan → single step with total distance
- Mid-path room nodes (not start/end) → skipped
- stairs/elevator → direction (up/down) derived from floor sort_order
- door/exit → individual steps
"""

import heapq
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import Building, Floor, NavEdge, NavNode, Object, ObjectEntryNode, OutdoorLink, Plan, Structure
from app.services.minio_service import effective_photo_url

# Virtual cost assigned to a floor transition via stairs/elevator (metres equivalent)
INTER_FLOOR_COST = 15.0
INTER_FLOOR_TYPES = {"stairs", "elevator"}
# horizontal cross-structure passage (same floor, adjacent building)
PASSAGE_COST = 5.0
# Extra cost added to an outdoor exit↔exit edge when both ends belong to the *same*
# building (different structures — e.g. ГУК корп. 1 ↔ корп. 4). That edge's weight is a
# straight-line GPS distance, which routinely undercuts the real walk and out-competes the
# building's own indoor passage/corridor route, even though cutting outside between two
# parts of one building is the less comfortable choice in practice. Cross-*building*
# outdoor edges (ГУК ↔ УЛК) are deliberately NOT penalized — there's no indoor alternative
# there, going outside is the only route.
# Применяется и к пешеходным расстояниям из outdoor_link (это предпочтение «лучше пройти внутри»,
# а не поправка на неточность прямой).
SAME_BUILDING_OUTDOOR_PENALTY = 80.0

# Direction values for mobile icons
DIR_START = "start"
DIR_DESTINATION = "destination"
DIR_STRAIGHT = "straight"
DIR_TURN_LEFT = "turn_left"
DIR_TURN_RIGHT = "turn_right"
DIR_STAIRS_UP = "stairs_up"
DIR_STAIRS_DOWN = "stairs_down"
DIR_ELEVATOR_UP = "elevator_up"
DIR_ELEVATOR_DOWN = "elevator_down"
DIR_EXIT = "exit"
DIR_TOILET = "toilet"
DIR_PASSAGE = "passage"


@dataclass
class _Node:
    id: int
    plan_id: int
    floor_id: int
    x: float
    y: float
    name: Optional[str]
    node_type: str
    floor_name: str
    floor_sort_order: int
    structure_name: str
    building_name: str
    # px/m, for pixel→metre conversion
    plan_resolution: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    # Шахта (stairs/elevator) и числовой уровень этажа (Floor.level); None — старые данные
    shaft_id: Optional[int] = None
    floor_level: Optional[float] = None
    # Класс выхода: 'outside' (на улицу) | 'inside' (дворовый); уличные рёбра — только в пределах класса
    exit_zone: str = "outside"


@dataclass
class RouteStepData:
    step: int
    instruction: str
    direction: str        # one of DIR_* constants
    # distance from this waypoint to the next step (0 for last)
    distance_m: float
    node_id: int
    node_type: str
    node_name: Optional[str]
    plan_id: int
    floor_name: str
    x: float
    y: float
    lat: Optional[float] = None
    lon: Optional[float] = None
    # Which building this step's node belongs to — lets the client tell "outdoor jump
    # between two structures of the same building" (e.g. ГУК корп.1 ↔ корп.4, a short
    # walk we handle in-app) apart from "outdoor jump between different buildings"
    # (ГУК ↔ УЛК, no indoor data for the gap — that's the one that should hand off to
    # an external maps app). See NavigatorViewModel.outdoorHandoff.
    building_name: str = ""
    # Пешеходный путь по улице (outdoor_link) от этого выхода-шага к следующему выходу:
    # [{"lat", "lon"}, ...]. Только у шага-выхода, после которого идёт уличный переход
    # по посчитанной ссылке; иначе None.
    outdoor_path: Optional[list[dict]] = None


@dataclass
class PlanSegmentData:
    plan_id: int
    floor_id: int
    floor_name: str
    plan_photo_url: Optional[str]
    image_pixel_width: Optional[float]
    image_pixel_height: Optional[float]
    polyline: list[dict]   # [{"x": float, "y": float}, ...]
    # Реальная ширина плана в метрах: клиент по ней выбирает начальный зум (показать ~50 м), а не одно число на все планы
    real_width: Optional[float] = None


@dataclass
class RouteData:
    from_object_id: Optional[int]
    to_object_id: Optional[int]
    from_node_id: Optional[int]
    to_node_id: Optional[int]
    total_distance: float
    steps: list[RouteStepData]
    segments: list[PlanSegmentData]


# ── Graph building ─────────────────────────────────────────────────────────────

def _load_outdoor_links(db: Session) -> list["_OutdoorLinkData"]:
    return [
        _OutdoorLinkData(l.from_node_id, l.to_node_id, l.distance_m, l.blocked, l.path)
        for l in db.query(OutdoorLink).order_by(OutdoorLink.id).all()
    ]


def _load_graph(
    db: Session,
    outdoor_links: Optional[list["_OutdoorLinkData"]] = None,
) -> tuple[
    dict[int, list[tuple[int, float]]],   # adjacency
    dict[int, _Node],                      # nodes
    # edge_costs: (min_id, max_id) → cost
    dict[tuple[int, int], float],
    # edge_waypoints: (from_id, to_id) as stored → list of {x, y}; reversed on opposite traversal
    dict[tuple[int, int], list[dict]],
]:
    if outdoor_links is None:
        outdoor_links = _load_outdoor_links(db)
    rows = (
        db.query(NavNode, Floor.id, Floor.name, Floor.sort_order,
                 Structure.name, Building.name, Plan.resolution, Floor.level)
        .join(Plan, NavNode.plan_id == Plan.id)
        .join(Floor, Plan.floor_id == Floor.id)
        .join(Structure, Floor.structure_id == Structure.id)
        .join(Building, Structure.building_id == Building.id)
        .all()
    )

    node_list = [
        _Node(
            id=nav_node.id,
            plan_id=nav_node.plan_id,
            floor_id=floor_id,
            x=nav_node.x,
            y=nav_node.y,
            name=nav_node.name,
            node_type=nav_node.node_type,
            floor_name=floor_name,
            floor_sort_order=floor_sort_order,
            structure_name=structure_name,
            building_name=building_name,
            plan_resolution=plan_resolution,
            lat=nav_node.lat,
            lon=nav_node.lon,
            shaft_id=nav_node.shaft_id,
            floor_level=floor_level,
            exit_zone=nav_node.exit_zone or "outside",
        )
        for (nav_node, floor_id, floor_name, floor_sort_order, structure_name, building_name,
             plan_resolution, floor_level) in rows
    ]
    edge_list = [
        _EdgeData(e.from_node_id, e.to_node_id, e.distance, e.weight, e.waypoints)
        for e in db.query(NavEdge).all()
    ]
    return build_graph(node_list, edge_list, outdoor_links)


@dataclass
class _EdgeData:
    from_node_id: int
    to_node_id: int
    distance: float
    weight: float
    waypoints: Optional[list[dict]] = None


@dataclass
class _OutdoorLinkData:
    """Пешеходный переход между двумя exit-узлами (см. models.OutdoorLink); пара неупорядоченная."""
    from_node_id: int
    to_node_id: int
    distance_m: float
    blocked: bool = False
    # [{"lat", "lon"}, ...] от from_node_id к to_node_id
    path: Optional[list[dict]] = None


def outdoor_path_map(links: Optional[list[_OutdoorLinkData]]) -> dict[tuple[int, int], tuple[float, list[dict]]]:
    """(from_id, to_id) → (distance_m, path) в обе стороны; только не закрытые ссылки. Для _build_steps."""
    result: dict[tuple[int, int], tuple[float, list[dict]]] = {}
    for l in links or []:
        if l.blocked:
            continue
        fwd = list(l.path) if l.path else []
        result[(l.from_node_id, l.to_node_id)] = (l.distance_m, fwd)
        result[(l.to_node_id, l.from_node_id)] = (l.distance_m, list(reversed(fwd)))
    return result


def vertical_groups(nodes: dict[int, _Node]) -> list[list[int]]:
    """
    Groups of stairs/elevator node ids (ascending) that are connected across floors: first one
    group per shaft (ordered by shaft_id), then legacy groups of shaft-less nodes keyed by
    (name, type, structure name) in key order. Shared by build_graph and the admin API.
    """
    by_shaft: dict[int, list[int]] = defaultdict(list)
    by_name: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for nid in sorted(nodes):
        node = nodes[nid]
        if node.node_type not in INTER_FLOOR_TYPES:
            continue
        if node.shaft_id is not None:
            by_shaft[node.shaft_id].append(nid)
        elif node.name:
            by_name[(node.name, node.node_type, node.structure_name)].append(nid)
    return [by_shaft[k] for k in sorted(by_shaft)] + [by_name[k] for k in sorted(by_name)]


def build_graph(
    node_list: list[_Node],
    edge_list: list[_EdgeData],
    outdoor_links: Optional[list[_OutdoorLinkData]] = None,
) -> tuple[
    dict[int, list[tuple[int, float]]],
    dict[int, _Node],
    dict[tuple[int, int], float],
    dict[tuple[int, int], list[dict]],
]:
    """
    Pure graph construction from plain data (no DB session). See _load_graph.

    outdoor_links: посчитанные пешеходные переходы между exit-узлами. Пара с ссылкой: blocked →
    ребра нет, иначе стоимость = distance_m; пара без ссылки → прямая (Haversine), как раньше.
    Уличные рёбра только между выходами одного exit_zone на разных планах (см. ниже).
    """
    nodes: dict[int, _Node] = {n.id: n for n in node_list}

    adjacency: dict[int, list[tuple[int, float]]] = {nid: [] for nid in nodes}
    edge_costs: dict[tuple[int, int], float] = {}
    edge_waypoints: dict[tuple[int, int], list[dict]] = {}

    # Parallel edges between the same pair keep the cheapest cost in edge_costs (matching what
    # Dijkstra sees via adjacency), so step distances do not depend on edge order.
    for edge in edge_list:
        cost = edge.distance * edge.weight
        if edge.from_node_id in adjacency and edge.to_node_id in adjacency:
            adjacency[edge.from_node_id].append((edge.to_node_id, cost))
            adjacency[edge.to_node_id].append((edge.from_node_id, cost))
            key = (min(edge.from_node_id, edge.to_node_id),
                   max(edge.from_node_id, edge.to_node_id))
            edge_costs[key] = min(cost, edge_costs.get(key, cost))
            if edge.waypoints:
                edge_waypoints[(edge.from_node_id, edge.to_node_id)] = edge.waypoints

    # Inter-floor virtual edges (stairs/elevator).
    # Determinism is part of the spec (the Swift port mirrors it): nodes are visited in id
    # order and groups are processed in key order, so edge order never depends on input order.
    # Nodes of one shaft are linked pairwise (NOT a chain: a 1→9 lift ride stays one step);
    # nodes without a shaft keep the legacy grouping by (name, type, structure name).
    groups = vertical_groups(nodes)
    for group in groups:
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if nodes[a].plan_id != nodes[b].plan_id:
                    cost = inter_floor_cost(nodes[a], nodes[b])
                    adjacency[a].append((b, cost))
                    adjacency[b].append((a, cost))
                    key = (min(a, b), max(a, b))
                    edge_costs[key] = min(cost, edge_costs.get(key, cost))

    # Cross-structure passage virtual edges (scoped to same building)
    passages: dict[tuple[str, str], list[int]] = defaultdict(list)
    for nid in sorted(nodes):
        node = nodes[nid]
        if node.node_type == "passage" and node.name:
            passages[(node.name, node.building_name)].append(nid)

    for key in sorted(passages):
        group = passages[key]
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if nodes[a].plan_id != nodes[b].plan_id:
                    adjacency[a].append((b, PASSAGE_COST))
                    adjacency[b].append((a, PASSAGE_COST))
                    key = (min(a, b), max(a, b))
                    edge_costs[key] = min(PASSAGE_COST, edge_costs.get(key, PASSAGE_COST))

    # Cross-building outdoor edges: connect exit nodes across different structures
    # using GPS distance as edge cost
    links_by_pair = {
        (min(l.from_node_id, l.to_node_id), max(l.from_node_id, l.to_node_id)): l
        for l in (outdoor_links or [])
    }
    # Выходы двух классов (exit_zone) никогда не соединяются между собой: из внутреннего двора на
    # улицу идут через здание (внутренние рёбра/переходы). Пара с ссылкой берёт её (GPS не нужен);
    # без ссылки — прямая по GPS, если координаты есть у обоих.
    exit_nodes = [nodes[nid] for nid in sorted(nodes) if nodes[nid].node_type == "exit"]
    for i in range(len(exit_nodes)):
        for j in range(i + 1, len(exit_nodes)):
            a, b = exit_nodes[i], exit_nodes[j]
            if a.plan_id == b.plan_id or a.exit_zone != b.exit_zone:
                continue
            link = links_by_pair.get((min(a.id, b.id), max(a.id, b.id)))
            if link is not None and link.blocked:
                continue
            if link is not None:
                cost = link.distance_m
            elif None not in (a.lat, a.lon, b.lat, b.lon):
                # Haversine distance in metres
                lat1, lon1 = math.radians(a.lat), math.radians(a.lon)
                lat2, lon2 = math.radians(b.lat), math.radians(b.lon)
                dlat, dlon = lat2 - lat1, lon2 - lon1
                ha = math.sin(dlat / 2) ** 2 + math.cos(lat1) * \
                    math.cos(lat2) * math.sin(dlon / 2) ** 2
                cost = 6_371_000 * 2 * math.asin(math.sqrt(ha))
            else:
                continue
            if a.building_name == b.building_name:
                cost += SAME_BUILDING_OUTDOOR_PENALTY
            adjacency[a.id].append((b.id, cost))
            adjacency[b.id].append((a.id, cost))
            key = (min(a.id, b.id), max(a.id, b.id))
            edge_costs[key] = min(cost, edge_costs.get(key, cost))

    return adjacency, nodes, edge_costs, edge_waypoints


# ── Dijkstra ──────────────────────────────────────────────────────────────────

def _dijkstra(
    adjacency: dict[int, list[tuple[int, float]]],
    starts: list[int],
    ends: list[int],
) -> tuple[float, list[int]]:
    """
    Multi-source, multi-destination Dijkstra.
    All start nodes are initialised at distance 0 (virtual common source).
    Returns the shortest (cost, path) over all (start, end) combinations.

    Deterministic: heap entries are (cost, node_id), so equal-cost nodes pop in id order, and
    the best end node is chosen by (cost, id). OfflineRoutingDijkstra.swift mirrors this.
    """
    dist: dict[int, float] = {}
    prev: dict[int, Optional[int]] = {}
    pq: list[tuple[float, int]] = []

    for s in starts:
        dist[s] = 0.0
        prev[s] = None
        heapq.heappush(pq, (0.0, s))

    end_set = set(ends)

    while pq:
        cost, u = heapq.heappop(pq)
        if cost > dist.get(u, float("inf")):
            continue
        if u in end_set:
            break
        for v, w in adjacency.get(u, []):
            new_cost = cost + w
            if new_cost < dist.get(v, float("inf")):
                dist[v] = new_cost
                prev[v] = u
                heapq.heappush(pq, (new_cost, v))

    reachable = [(dist[e], e) for e in ends if e in dist]
    if not reachable:
        return float("inf"), []

    best_cost, best_end = min(reachable)
    path: list[int] = []
    cur: Optional[int] = best_end
    while cur is not None:
        path.append(cur)
        cur = prev.get(cur)
    path.reverse()
    return best_cost, path


# ── Direction helpers ─────────────────────────────────────────────────────────

def _turn_direction(prev: _Node, cur: _Node, nxt: _Node) -> str:
    """
    Compute turn direction at cur: came from prev, going to nxt.
    Image coordinates have Y-axis pointing down, so positive cross product = right turn.
    """
    ax, ay = cur.x - prev.x, cur.y - prev.y
    bx, by = nxt.x - cur.x, nxt.y - cur.y

    la = math.hypot(ax, ay)
    lb = math.hypot(bx, by)
    if la < 1e-4 or lb < 1e-4:
        return DIR_STRAIGHT

    cos_a = max(-1.0, min(1.0, (ax * bx + ay * by) / (la * lb)))
    angle_deg = math.degrees(math.acos(cos_a))

    if angle_deg < 35:
        return DIR_STRAIGHT
    # Cross product z-component: positive = clockwise = right in image coords
    cross = ax * by - ay * bx
    return DIR_TURN_RIGHT if cross > 0 else DIR_TURN_LEFT


def _floor_number(floor_name: str) -> int:
    """Extract numeric floor level from a name like '9 этаж'. Returns 0 if unparseable."""
    import re
    m = re.search(r'\d+', floor_name)
    return int(m.group()) if m else 0


def _levels(a: _Node, b: _Node) -> tuple[float, float]:
    """
    Floor levels of two nodes. Floor.level is used only when BOTH floors have it; otherwise both
    fall back to the number parsed from the floor name, so a half-filled structure still compares
    like with like.
    """
    if a.floor_level is not None and b.floor_level is not None:
        return a.floor_level, b.floor_level
    return float(_floor_number(a.floor_name)), float(_floor_number(b.floor_name))


def inter_floor_cost(a: _Node, b: _Node) -> float:
    """Cost of a stairs/elevator hop: grows with the number of floors crossed (1→9 = 8×)."""
    la, lb = _levels(a, b)
    return INTER_FLOOR_COST * max(1.0, abs(la - lb))


def _vertical_direction(cur: _Node, nxt: _Node, is_elevator: bool) -> str:
    lc, ln = _levels(cur, nxt)
    going_up = ln > lc
    if is_elevator:
        return DIR_ELEVATOR_UP if going_up else DIR_ELEVATOR_DOWN
    return DIR_STAIRS_UP if going_up else DIR_STAIRS_DOWN


def _came_from_other_floor(node: _Node, prev_node: Optional[_Node]) -> bool:
    """True if we arrived at this node via a virtual inter-floor edge (shaft or same-name)."""
    return (
        prev_node is not None
        and prev_node.node_type == node.node_type
        and prev_node.plan_id != node.plan_id
        and node.node_type in INTER_FLOOR_TYPES
        and (
            (prev_node.shaft_id is not None and prev_node.shaft_id == node.shaft_id)
            or prev_node.name == node.name
        )
    )


def _street_hop(a: _Node, b: _Node) -> bool:
    """Уличный участок: соседние в маршруте выходы на РАЗНЫХ планах (уличные рёбра строятся только так)."""
    return a.node_type == "exit" and b.node_type == "exit" and a.plan_id != b.plan_id


def _vertical_run_end(pwc: list[tuple[_Node, float]], i: int) -> int:
    """Индекс последнего узла непрерывной цепочки лестница→лестница (лифт→лифт) через этажи, начиная с i."""
    j = i
    while j + 1 < len(pwc) and _came_from_other_floor(pwc[j + 1][0], pwc[j][0]):
        j += 1
    return j


def _on_floor(floor_name: str) -> str:
    return f" на {floor_name}" if floor_name else ""


def _look_ahead_direction(origin: _Node, rest: list[tuple["_Node", float]]) -> str:
    """
    Compute the turn direction from origin toward the next corridor group in rest.
    Uses _turn_direction(origin, first_corridor, first_non_corridor_after_group).
    Falls back to DIR_STRAIGHT if no corridor found.
    """
    first_corr_idx: Optional[int] = None
    for idx, (nd, _) in enumerate(rest):
        if nd.node_type == "corridor":
            first_corr_idx = idx
            break

    if first_corr_idx is None:
        return DIR_STRAIGHT

    first_corr = rest[first_corr_idx][0]

    # Skip to end of corridor group
    j = first_corr_idx
    while j < len(rest) and rest[j][0].node_type == "corridor":
        j += 1

    if j >= len(rest):
        return DIR_STRAIGHT

    after_corr = rest[j][0]
    return _turn_direction(origin, first_corr, after_corr)


# ── Step builder ──────────────────────────────────────────────────────────────

def _build_steps(
    path: list[int],
    nodes: dict[int, _Node],
    edge_costs: dict[tuple[int, int], float],
    outdoor_paths: Optional[dict[tuple[int, int], tuple[float, list[dict]]]] = None,
) -> list[RouteStepData]:
    """
    Convert raw node path → collapsed, meaningful navigation steps.

    - First node (room): "Выйдите из X", direction = look-ahead turn toward corridor
    - Last node: "Войдите в X"
    - Consecutive corridor nodes on same plan → single step, distance summed
    - Mid-path room nodes → "Пройдите через X"
    - stairs/elevator departure → "Поднимитесь/Спуститесь..."
    - stairs/elevator arrival (not transit) → "Выйдите из лестничной клетки/лифта",
      direction = look-ahead turn toward corridor
    - stairs/elevator arrival → "Выйдите из лестничной клетки/лифта"
    - door/exit → individual steps
    """

    def ecost(a: int, b: int) -> float:
        return edge_costs.get((min(a, b), max(a, b)), 0.0)

    # Pair each node with its cost to the NEXT node in path
    pwc: list[tuple[_Node, float]] = [
        (nodes[path[i]], ecost(path[i], path[i + 1])
         if i < len(path) - 1 else 0.0)
        for i in range(len(path))
    ]

    result: list[RouteStepData] = []
    step_num = 1
    i = 0
    n = len(pwc)

    while i < n:
        node, cost_forward = pwc[i]
        is_first = (i == 0)
        is_last = (i == n - 1)
        prev_node = pwc[i - 1][0] if i > 0 else None
        next_node = pwc[i + 1][0] if i < n - 1 else None

        # ── Start ──────────────────────────────────────────────────────────────
        # Старт на лестнице/лифте/переходе с продолжением на другой этаж/строение — обычная ветка типа
        # ("Поднимитесь…", "Перейдите…"), иначе пользователю не сказали бы ехать.
        start_departs = (is_first and node.node_type in (*INTER_FLOOR_TYPES, "passage")
                         and next_node is not None and next_node.plan_id != node.plan_id)
        if is_first and not start_departs:
            name = node.name or ""
            direction = _look_ahead_direction(node, pwc[i + 1:])
            step_dist = round(cost_forward, 1)
            step_path = None
            if node.node_type == "exit":
                # Старт на выходе: человек стоит у двери СНАРУЖИ — не «выйдите», а «войдите»
                # (или сразу идёт по улице к следующему выходу).
                if next_node is not None and _street_hop(node, next_node):
                    nxt = next_node.name
                    instr = f"Идите по улице до «{nxt}»" if nxt else "Идите по улице до следующего выхода"
                    outdoor = outdoor_paths.get((node.id, next_node.id)) if outdoor_paths else None
                    if outdoor is not None:
                        step_dist = round(outdoor[0], 1)   # реальная длина, без штрафа «лучше внутри»
                        step_path = outdoor[1] or None
                        instr += f" (~{round(outdoor[0])} м)"
                else:
                    instr = f"Войдите в здание через {name}" if name else "Войдите в здание"
            elif node.node_type == "room":
                instr = f"Выйдите из {name}" if name else "Начните маршрут"
            elif node.node_type == "stairs":
                instr = "Выйдите из лестничной клетки"
            elif node.node_type == "elevator":
                instr = "Выйдите из лифта"
            elif node.node_type == "toilet":
                instr = "Выйдите из туалета"
            else:
                instr = "Начните маршрут"
            result.append(RouteStepData(
                step=step_num,
                instruction=instr,
                direction=direction,
                distance_m=step_dist,
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
                outdoor_path=step_path,
            ))
            step_num += 1
            i += 1
            continue

        # ── End ────────────────────────────────────────────────────────────────
        if is_last:
            name = node.name or ""
            if node.node_type == "exit":
                # Финиш на выходе: пришли по улице — «вы у цели», изнутри — «выйдите на улицу».
                if prev_node is not None and _street_hop(prev_node, node):
                    last_instr = f"Вы у цели: {name}" if name else "Вы у цели"
                else:
                    last_instr = f"Выйдите на улицу через {name}" if name else "Выйдите на улицу"
            elif node.node_type == "room":
                last_instr = f"Войдите в {name}" if name else "Вы у цели"
            else:
                last_instr = f"Вы у цели: {name}" if name else "Вы у цели"
            result.append(RouteStepData(
                step=step_num,
                instruction=last_instr,
                direction=DIR_DESTINATION,
                distance_m=0.0,
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
            ))
            i += 1
            continue

        # ── Mid-path room → landmark hint ─────────────────────────────────────
        if node.node_type == "room":
            name = node.name or ""
            instr = f"Пройдите через {name}" if name else "Продолжайте движение"
            result.append(RouteStepData(
                step=step_num,
                instruction=instr,
                direction=DIR_STRAIGHT,
                distance_m=round(cost_forward, 1),
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
            ))
            step_num += 1
            i += 1
            continue

        # ── Collapse consecutive corridor nodes (same plan), split at turns ──────
        if node.node_type == "corridor":
            # Find the end of the corridor run on this plan
            run_end = i
            while (run_end < n - 1
                   and pwc[run_end][0].node_type == "corridor"
                   and pwc[run_end][0].plan_id == node.plan_id):
                run_end += 1
            # Corridor nodes are pwc[i..run_end-1]

            # Detect turn points at interior nodes: k where angle(k-1→k→k+1) > threshold
            turn_points: list[int] = []
            for k in range(i + 1, run_end - 1):
                if _turn_direction(pwc[k - 1][0], pwc[k][0], pwc[k + 1][0]) != DIR_STRAIGHT:
                    turn_points.append(k)

            # Split into sub-segments at each turn point
            seg_starts = [i] + turn_points
            seg_entry_prevs = [prev_node] + [pwc[k - 1][0]
                                             for k in turn_points]
            seg_ends = turn_points + [run_end]

            for (seg_s, seg_prev_nd), seg_e in zip(
                zip(seg_starts, seg_entry_prevs), seg_ends
            ):
                seg_dist = sum(pwc[k][1] for k in range(seg_s, seg_e))
                seg_first = pwc[seg_s][0]

                # Second node in sub-segment (or exit node) for direction look-ahead
                if seg_s + 1 < seg_e:
                    seg_second = pwc[seg_s + 1][0]
                elif run_end < n:
                    seg_second = pwc[run_end][0]
                else:
                    seg_second = None

                if seg_prev_nd and seg_second:
                    direction = _turn_direction(
                        seg_prev_nd, seg_first, seg_second)
                else:
                    direction = DIR_STRAIGHT

                dist_str = f" ~{round(seg_dist)}м" if seg_dist >= 2 else ""
                if direction == DIR_TURN_LEFT:
                    instr = f"Поверните налево и следуйте по коридору{dist_str}"
                elif direction == DIR_TURN_RIGHT:
                    instr = f"Поверните направо и следуйте по коридору{dist_str}"
                else:
                    instr = f"Следуйте прямо по коридору{dist_str}"

                result.append(RouteStepData(
                    step=step_num,
                    instruction=instr,
                    direction=direction,
                    distance_m=round(seg_dist, 1),
                    node_id=seg_first.id, node_type="corridor", node_name=seg_first.name,
                    plan_id=seg_first.plan_id, floor_name=seg_first.floor_name,
                    x=seg_first.x, y=seg_first.y, lat=seg_first.lat, lon=seg_first.lon,
                    building_name=seg_first.building_name,
                ))
                step_num += 1

            i = run_end
            continue

        # ── Stairs ────────────────────────────────────────────────────────────
        if node.node_type == "stairs":
            name = node.name or ""
            arrived_from_other_floor = _came_from_other_floor(node, prev_node)
            leaving_to_other_floor = next_node is not None and _came_from_other_floor(next_node, node)
            vert_dist = round(cost_forward, 1)

            if arrived_from_other_floor and leaving_to_other_floor:
                # Транзитный этаж цепочки: ничего не говорим, подъём описан одним шагом до конечного этажа.
                i += 1
                continue
            if arrived_from_other_floor:
                direction = _look_ahead_direction(node, pwc[i + 1:])
                instr = "Выйдите из лестничной клетки"
            elif leaving_to_other_floor:
                end = _vertical_run_end(pwc, i)
                target = pwc[end][0]
                direction = _vertical_direction(node, target, is_elevator=False)
                verb = "Поднимитесь" if direction == DIR_STAIRS_UP else "Спуститесь"
                instr = f"{verb} по лестнице{_on_floor(target.floor_name)}"
                vert_dist = round(sum(pwc[k][1] for k in range(i, end)), 1)
            else:
                # Лестничная клетка/лифт просто лежит на пути по этажу — не подъём.
                direction = DIR_STRAIGHT
                instr = f"Пройдите через лестничную клетку {name}".strip()

            result.append(RouteStepData(
                step=step_num,
                instruction=instr, direction=direction,
                distance_m=vert_dist,
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
            ))
            step_num += 1
            i += 1
            continue

        # ── Elevator ──────────────────────────────────────────────────────────
        if node.node_type == "elevator":
            name = node.name or ""
            arrived_from_other_floor = _came_from_other_floor(node, prev_node)
            leaving_to_other_floor = next_node is not None and _came_from_other_floor(next_node, node)
            vert_dist = round(cost_forward, 1)

            if arrived_from_other_floor and leaving_to_other_floor:
                # Транзитный этаж цепочки: ничего не говорим, подъём описан одним шагом до конечного этажа.
                i += 1
                continue
            if arrived_from_other_floor:
                direction = _look_ahead_direction(node, pwc[i + 1:])
                instr = "Выйдите из лифта"
            elif leaving_to_other_floor:
                end = _vertical_run_end(pwc, i)
                target = pwc[end][0]
                direction = _vertical_direction(node, target, is_elevator=True)
                verb = "Поднимитесь" if direction == DIR_ELEVATOR_UP else "Спуститесь"
                instr = f"{verb} на лифте{_on_floor(target.floor_name)}"
                vert_dist = round(sum(pwc[k][1] for k in range(i, end)), 1)
            else:
                # Лестничная клетка/лифт просто лежит на пути по этажу — не подъём.
                direction = DIR_STRAIGHT
                instr = f"Пройдите через лифт {name}".strip()

            result.append(RouteStepData(
                step=step_num,
                instruction=instr, direction=direction,
                distance_m=vert_dist,
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
            ))
            step_num += 1
            i += 1
            continue

        # ── Passage (cross-structure transition) ──────────────────────────────
        if node.node_type == "passage":
            name = node.name or ""
            arrived_from_other_plan = _came_from_other_floor(node, prev_node)
            leaving_to_other_plan = next_node is not None and next_node.plan_id != node.plan_id

            if arrived_from_other_plan and leaving_to_other_plan:
                i += 1
                continue

            if arrived_from_other_plan:
                direction = _look_ahead_direction(node, pwc[i + 1:])
                instr = f"Вы перешли в {node.structure_name}"
            elif leaving_to_other_plan:
                dest = next_node.structure_name
                instr = f"Перейдите через переход в {dest}"
                direction = DIR_PASSAGE
            else:
                direction = DIR_PASSAGE
                instr = f"Вы перешли в {node.structure_name}"

            result.append(RouteStepData(
                step=step_num,
                instruction=instr, direction=direction,
                distance_m=round(cost_forward, 1),
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
            ))
            step_num += 1
            i += 1
            continue

        # ── Toilet ────────────────────────────────────────────────────────────
        if node.node_type == "toilet":
            name = node.name or ""
            result.append(RouteStepData(
                step=step_num,
                instruction=f"Туалет {name}".strip(),
                direction=DIR_TOILET,
                distance_m=round(cost_forward, 1),
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
            ))
            step_num += 1
            i += 1
            continue

        # ── Exit ──────────────────────────────────────────────────────────────
        if node.node_type == "exit":
            name = node.name or ""
            hop_in = prev_node is not None and _street_hop(prev_node, node)
            hop_out = next_node is not None and _street_hop(node, next_node)
            direction = DIR_EXIT
            if hop_in and hop_out:
                instr = f"Продолжайте по улице мимо «{name}»" if name else "Продолжайте по улице"
            elif hop_in:
                instr = f"Войдите в здание через {name}" if name else "Войдите в здание"
            elif hop_out:
                instr = f"Выйдите на улицу через {name}" if name else "Выйдите на улицу"
            else:
                # Выход как тамбур: заходим и продолжаем внутри — это не выход на улицу и не вход.
                instr = f"Пройдите через {name}" if name else "Продолжайте движение"
                direction = DIR_STRAIGHT
            step_dist = round(cost_forward, 1)
            step_path = None
            outdoor = outdoor_paths.get((node.id, next_node.id)) if (outdoor_paths and hop_out) else None
            if outdoor is not None:
                # Реальная длина прогулки (без штрафа «лучше внутри», он только в стоимости ребра)
                step_dist = round(outdoor[0], 1)
                step_path = outdoor[1] or None
                instr += f" (~{round(outdoor[0])} м по улице)"
            result.append(RouteStepData(
                step=step_num,
                instruction=instr,
                direction=direction,
                distance_m=step_dist,
                node_id=node.id, node_type=node.node_type, node_name=node.name,
                plan_id=node.plan_id, floor_name=node.floor_name,
                x=node.x, y=node.y, lat=node.lat, lon=node.lon,
                building_name=node.building_name,
                outdoor_path=step_path,
            ))
            step_num += 1
            i += 1
            continue

        # ── Unknown type → skip ───────────────────────────────────────────────
        i += 1

    return result


# ── Plan metadata ─────────────────────────────────────────────────────────────

@dataclass
class _PlanMeta:
    photo_url: Optional[str]
    image_pixel_width: Optional[float]
    image_pixel_height: Optional[float]
    real_width: Optional[float] = None   # метры


def _plan_meta(db: Session, plan_ids: set[int]) -> dict[int, _PlanMeta]:
    plans = db.query(Plan).filter(Plan.id.in_(plan_ids)).all()
    result = {}
    for p in plans:
        w = p.real_width * \
            p.resolution if p.real_width is not None and p.resolution is not None else None
        h = p.real_height * \
            p.resolution if p.real_height is not None and p.resolution is not None else None
        result[p.id] = _PlanMeta(
            photo_url=effective_photo_url(p.photo_url, p.minio_object_key),
            image_pixel_width=w,
            image_pixel_height=h,
            real_width=p.real_width,
        )
    return result


# ── Public API ────────────────────────────────────────────────────────────────

STAIRS_AVOID_PENALTY = 100_000.0


def _resolve_endpoints(
    db: Session,
    object_id: Optional[int],
    node_id: Optional[int],
    label: str,
) -> list[int]:
    """Resolve an endpoint (object or bare node) to a list of candidate nav_node ids."""
    if node_id is not None:
        node = db.query(NavNode).filter(NavNode.id == node_id).one_or_none()
        if node is None:
            raise ValueError(f"Node {node_id} not found ({label})")
        return [node.id]
    if object_id is not None:
        if not db.query(Object).filter(Object.id == object_id).one_or_none():
            raise ValueError(f"Object {object_id} not found ({label})")
        entries = [r.nav_node_id for r in db.query(ObjectEntryNode)
                   .filter(ObjectEntryNode.object_id == object_id).all()]
        if not entries:
            raise ValueError(f"Object {object_id} has no entry nodes assigned ({label})")
        return entries
    raise ValueError(f"No endpoint specified for {label}")


def compute_route(
    db: Session,
    from_object_id: Optional[int] = None,
    to_object_id: Optional[int] = None,
    from_node_id: Optional[int] = None,
    to_node_id: Optional[int] = None,
    avoid_stairs: bool = False,
    exclude_stairs: bool = False,
    cache_graph: bool = False,
) -> RouteData:
    """
    Raises ValueError if endpoints or their nav_nodes are missing, or no path exists.

    Endpoints can be either an Object (with entry nodes) or a bare NavNode (e.g. an exit).
    avoid_stairs: when True, edges touching stairs nodes are heavily penalized,
    so Dijkstra prefers elevators / level transitions when an alternative exists.
    """
    starts = _resolve_endpoints(db, from_object_id, from_node_id, "from")
    ends   = _resolve_endpoints(db, to_object_id, to_node_id, "to")

    from app.services import routing_rust
    # Older installed bindings ignore unknown JSON fields. Never silently lose a strict restriction.
    if routing_rust.engine_name() == "rust" and (
        not exclude_stairs or getattr(routing_rust.navcore, "ENGINE_VERSION", 0) >= 2
    ):
        return routing_rust.compute(
            db, starts, ends, avoid_stairs,
            from_object_id, to_object_id, from_node_id, to_node_id,
            exclude_stairs=exclude_stairs, cache_graph=cache_graph,
        )

    outdoor_links = _load_outdoor_links(db)
    adjacency, nodes, edge_costs, edge_waypoints = _load_graph(db, outdoor_links)

    return _compute_route_on_graph(
        adjacency, nodes, edge_costs, edge_waypoints, starts, ends,
        avoid_stairs=avoid_stairs,
        exclude_stairs=exclude_stairs,
        outdoor_paths=outdoor_path_map(outdoor_links),
        plan_meta_fn=lambda plan_ids: _plan_meta(db, plan_ids),
        from_object_id=from_object_id, to_object_id=to_object_id,
        from_node_id=from_node_id, to_node_id=to_node_id,
    )


def _compute_route_on_graph(
    adjacency: dict[int, list[tuple[int, float]]],
    nodes: dict[int, _Node],
    edge_costs: dict[tuple[int, int], float],
    edge_waypoints: dict[tuple[int, int], list[dict]],
    starts: list[int],
    ends: list[int],
    *,
    avoid_stairs: bool,
    plan_meta_fn,
    exclude_stairs: bool = False,
    outdoor_paths: Optional[dict[tuple[int, int], tuple[float, list[dict]]]] = None,
    from_object_id: Optional[int] = None,
    to_object_id: Optional[int] = None,
    from_node_id: Optional[int] = None,
    to_node_id: Optional[int] = None,
) -> RouteData:
    """Pure core of compute_route: everything after the graph is loaded and endpoints resolved."""
    if avoid_stairs:
        stairs_ids = {nid for nid, n in nodes.items() if n.node_type == "stairs"}
        if stairs_ids:
            for nid, neighbors in adjacency.items():
                adjacency[nid] = [
                    (v, w + STAIRS_AVOID_PENALTY if (nid in stairs_ids or v in stairs_ids) else w)
                    for v, w in neighbors
                ]

    starts = [s for s in starts if s in nodes]
    ends = [e for e in ends if e in nodes]
    if not starts:
        raise ValueError("from: endpoints not found in graph")
    if not ends:
        raise ValueError("to: endpoints not found in graph")

    if exclude_stairs:
        stairs_ids = {nid for nid, n in nodes.items() if n.node_type == "stairs"}
        starts = [s for s in starts if s not in stairs_ids]
        ends = [e for e in ends if e not in stairs_ids]
        adjacency = {
            nid: [(v, w) for v, w in neighbors if v not in stairs_ids]
            for nid, neighbors in adjacency.items() if nid not in stairs_ids
        }
        if not starts or not ends:
            raise ValueError("No route found between the two objects")

    total_dist, path = _dijkstra(adjacency, starts, ends)

    if not path:
        raise ValueError("No route found between the two objects")

    if avoid_stairs:
        # Dijkstra's cost includes STAIRS_AVOID_PENALTY on every stairs edge; report the
        # real walking distance instead (same per-edge costs _build_steps uses).
        total_dist = sum(
            edge_costs.get((min(a, b), max(a, b)), 0.0) for a, b in zip(path, path[1:])
        )

    steps = _build_steps(path, nodes, edge_costs, outdoor_paths)

    # Build plan segments (consecutive nodes on the same plan → one polyline)
    plan_ids = {nodes[nid].plan_id for nid in path}
    metas = plan_meta_fn(plan_ids)

    def _segment_polyline(seg_nodes: list[_Node]) -> list[dict]:
        """Build a polyline through seg_nodes, inserting each edge's waypoints between adjacent pair."""
        if not seg_nodes:
            return []
        pts: list[dict] = [{"x": seg_nodes[0].x, "y": seg_nodes[0].y}]
        for i in range(1, len(seg_nodes)):
            a, b = seg_nodes[i - 1].id, seg_nodes[i].id
            wps = edge_waypoints.get((a, b))
            if wps is None:
                wps_rev = edge_waypoints.get((b, a))
                if wps_rev is not None:
                    wps = list(reversed(wps_rev))
            if wps:
                pts.extend({"x": float(w["x"]), "y": float(w["y"])} for w in wps)
            pts.append({"x": seg_nodes[i].x, "y": seg_nodes[i].y})
        return pts

    segments: list[PlanSegmentData] = []
    cur_plan_id = nodes[path[0]].plan_id
    cur_floor_id = nodes[path[0]].floor_id
    cur_floor = nodes[path[0]].floor_name
    cur_seg_nodes: list[_Node] = []

    for nid in path:
        node = nodes[nid]
        if node.plan_id != cur_plan_id:
            meta = metas.get(cur_plan_id, _PlanMeta(None, None, None))
            segments.append(PlanSegmentData(
                plan_id=cur_plan_id, floor_id=cur_floor_id, floor_name=cur_floor,
                plan_photo_url=meta.photo_url,
                image_pixel_width=meta.image_pixel_width,
                image_pixel_height=meta.image_pixel_height,
                polyline=_segment_polyline(cur_seg_nodes),
                real_width=meta.real_width,
            ))
            cur_plan_id = node.plan_id
            cur_floor_id = node.floor_id
            cur_floor = node.floor_name
            cur_seg_nodes = []
        cur_seg_nodes.append(node)

    meta = metas.get(cur_plan_id, _PlanMeta(None, None, None))
    segments.append(PlanSegmentData(
        plan_id=cur_plan_id, floor_id=cur_floor_id, floor_name=cur_floor,
        plan_photo_url=meta.photo_url,
        image_pixel_width=meta.image_pixel_width,
        image_pixel_height=meta.image_pixel_height,
        polyline=_segment_polyline(cur_seg_nodes),
        real_width=meta.real_width,
    ))

    return RouteData(
        from_object_id=from_object_id,
        to_object_id=to_object_id,
        from_node_id=from_node_id,
        to_node_id=to_node_id,
        total_distance=round(total_dist, 1),
        steps=steps,
        segments=segments,
    )
