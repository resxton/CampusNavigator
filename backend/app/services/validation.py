"""
Серверная валидация данных графа (только отчёт: сохранение она не блокирует).

Ядро чистое: validate(snapshot) работает на обычных датаклассах без Session, поэтому
тестируется без БД. load_snapshot(db) собирает снимок по одному запросу на таблицу.
Достижимость считается по тому же графу, что и маршрутизация (routing.build_graph):
реальные рёбра, шахты, переходы между корпусами и уличные ссылки.

Коды правил стабильны (на них опирается редактор); пороги — именованные константы ниже.
"""
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.models import (Building, Floor, NavEdge, NavNode, Object, ObjectEntryNode, OutdoorLink, Plan, Shaft,
                        Structure)
from app.services import routing

ERROR, WARNING, INFO = "error", "warning", "info"
SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}

# Ребро длиннее порога (метры по distance) — скорее всего пропущены промежуточные узлы
EDGE_LONG_M = 60.0
# Сколько узлов кладём в node_ids одного issue (острова, «за пределами холста» и т.п.)
NODE_LIST_LIMIT = 30
# Сколько названий помещений перечисляем в тексте про остров
ISLAND_NAMES_SHOWN = 5
# Допуск на выход узла за холст, px: размеры плана заданы вручную и округлены
CANVAS_TOLERANCE_PX = 10.0
# Полигон помещения: меньше точек — не фигура (пустой полигон допустим: виртуальные помещения-переходы)
POLYGON_MIN_POINTS = 3

NODE_TYPE_LABEL = {
    "room": "Комната", "stairs": "Лестница", "elevator": "Лифт", "exit": "Выход",
    "corridor": "Коридор", "door": "Дверь", "toilet": "Туалет", "passage": "Переход",
}
# Объекты, чьи входы только таких типов, дубликатами названий не считаются
SERVICE_ENTRY_TYPES = {"toilet", "stairs", "elevator"}
# Тестовые имена, забытые в данных: слово test / тест как отдельное слово
TEST_NAME_RE = re.compile(r"(?<![\w])(test|тест)(?![\w])", re.IGNORECASE)
SOURCE_MANUAL = "manual"
ZONE_INSIDE = "inside"


# ── Снимок данных ──────────────────────────────────────────────────────────────

@dataclass
class SnapStructure:
    id: int
    name: str
    building_name: str


@dataclass
class SnapFloor:
    id: int
    structure_id: int
    name: str
    sort_order: int = 0
    level: Optional[float] = None


@dataclass
class SnapPlan:
    id: int
    floor_id: int
    resolution: Optional[float] = None
    real_width: Optional[float] = None
    real_height: Optional[float] = None
    has_image: bool = True


@dataclass
class SnapNode:
    id: int
    plan_id: int
    x: float
    y: float
    name: Optional[str] = None
    node_type: str = "room"
    lat: Optional[float] = None
    lon: Optional[float] = None
    shaft_id: Optional[int] = None
    exit_zone: str = "outside"


@dataclass
class SnapEdge:
    from_node_id: int
    to_node_id: int
    distance: float = 1.0
    weight: float = 1.0
    id: int = 0


@dataclass
class SnapObject:
    id: int
    plan_id: int
    name: str
    polygon_points: Optional[list] = None
    entry_node_ids: list[int] = field(default_factory=list)


@dataclass
class SnapShaft:
    id: int
    structure_id: int
    kind: str
    name: str


@dataclass
class SnapLink:
    from_node_id: int
    to_node_id: int
    distance_m: float = 0.0
    blocked: bool = False
    source: str = "ors"


@dataclass
class Snapshot:
    structures: list[SnapStructure] = field(default_factory=list)
    floors: list[SnapFloor] = field(default_factory=list)
    plans: list[SnapPlan] = field(default_factory=list)
    nodes: list[SnapNode] = field(default_factory=list)
    edges: list[SnapEdge] = field(default_factory=list)
    objects: list[SnapObject] = field(default_factory=list)
    shafts: list[SnapShaft] = field(default_factory=list)
    links: list[SnapLink] = field(default_factory=list)


@dataclass
class Issue:
    code: str
    severity: str
    message: str
    hint: Optional[str] = None
    structure_id: Optional[int] = None
    structure_name: Optional[str] = None
    building_name: Optional[str] = None
    plan_id: Optional[int] = None
    floor_id: Optional[int] = None
    floor_name: Optional[str] = None
    node_ids: list[int] = field(default_factory=list)
    object_ids: list[int] = field(default_factory=list)
    x: Optional[float] = None
    y: Optional[float] = None
    # Все планы, которых касается проблема (в node_ids список может быть обрезан); в API не отдаётся
    plan_ids: frozenset = frozenset()


def load_snapshot(db: Session) -> Snapshot:
    """Один запрос на таблицу, без N+1."""
    structures = [
        SnapStructure(s.id, s.name, b_name)
        for s, b_name in db.query(Structure, Building.name).join(Building, Structure.building_id == Building.id)
        .order_by(Structure.id).all()
    ]
    floors = [SnapFloor(f.id, f.structure_id, f.name, f.sort_order, f.level)
              for f in db.query(Floor).order_by(Floor.id).all()]
    plans = [
        SnapPlan(p.id, p.floor_id, p.resolution, p.real_width, p.real_height,
                 has_image=bool(p.minio_object_key or p.photo_url))
        for p in db.query(Plan).order_by(Plan.id).all()
    ]
    nodes = [
        SnapNode(n.id, n.plan_id, n.x, n.y, n.name, n.node_type, n.lat, n.lon, n.shaft_id, n.exit_zone or "outside")
        for n in db.query(NavNode).order_by(NavNode.id).all()
    ]
    edges = [SnapEdge(e.from_node_id, e.to_node_id, e.distance, e.weight, e.id)
             for e in db.query(NavEdge).order_by(NavEdge.id).all()]
    entries: dict[int, list[int]] = defaultdict(list)
    for oe in db.query(ObjectEntryNode).order_by(ObjectEntryNode.id).all():
        entries[oe.object_id].append(oe.nav_node_id)
    objects = [
        SnapObject(o.id, o.plan_id, o.name, o.polygon_points, entries.get(o.id, []))
        for o in db.query(Object).order_by(Object.id).all()
    ]
    shafts = [SnapShaft(s.id, s.structure_id, s.kind, s.name) for s in db.query(Shaft).order_by(Shaft.id).all()]
    links = [SnapLink(l.from_node_id, l.to_node_id, l.distance_m, l.blocked, l.source)
             for l in db.query(OutdoorLink).order_by(OutdoorLink.id).all()]
    return Snapshot(structures, floors, plans, nodes, edges, objects, shafts, links)


# ── Контекст и вспомогательные функции ─────────────────────────────────────────

def _plural(n: int, forms: tuple[str, str, str]) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return forms[0]
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return forms[1]
    return forms[2]


def _quote_names(names: list[str], shown: int = ISLAND_NAMES_SHOWN) -> str:
    text = ", ".join(f"«{n}»" for n in names[:shown])
    return text + (f" и ещё {len(names) - shown}" if len(names) > shown else "")


def _node_label(n: SnapNode) -> str:
    kind = NODE_TYPE_LABEL.get(n.node_type, n.node_type)
    return f"{kind.lower()} «{n.name}»" if n.name else f"{kind.lower()} без названия"


def _floor_number(name: str) -> Optional[float]:
    m = re.search(r"\d+", name or "")
    return float(m.group()) if m else None


class _Ctx:
    def __init__(self, snap: Snapshot):
        self.snap = snap
        self.structures = {s.id: s for s in snap.structures}
        self.floors = {f.id: f for f in snap.floors}
        self.plans = {p.id: p for p in snap.plans}
        self.nodes = {n.id: n for n in snap.nodes}
        self.objects = {o.id: o for o in snap.objects}
        self.plan_by_floor = {p.floor_id: p for p in snap.plans}
        self.nodes_by_plan: dict[int, list[SnapNode]] = defaultdict(list)
        for n in snap.nodes:
            self.nodes_by_plan[n.plan_id].append(n)
        self.entry_node_ids = {nid for o in snap.objects for nid in o.entry_node_ids}
        self.issues: list[Issue] = []

    def plan_floor(self, plan_id: int) -> Optional[SnapFloor]:
        plan = self.plans.get(plan_id)
        return self.floors.get(plan.floor_id) if plan else None

    def plan_structure(self, plan_id: int) -> Optional[SnapStructure]:
        floor = self.plan_floor(plan_id)
        return self.structures.get(floor.structure_id) if floor else None

    def node_plan(self, node_id: int) -> Optional[int]:
        n = self.nodes.get(node_id)
        return n.plan_id if n else None

    def add(
        self, code: str, severity: str, message: str, hint: Optional[str] = None, *,
        plan_id: Optional[int] = None, floor_id: Optional[int] = None, structure_id: Optional[int] = None,
        node_ids: Iterable[int] = (), object_ids: Iterable[int] = (), x: Optional[float] = None,
        y: Optional[float] = None, shown_node_limit: int = NODE_LIST_LIMIT,
    ) -> Issue:
        node_ids, object_ids = list(node_ids), list(object_ids)
        floor = self.floors.get(floor_id) if floor_id is not None else None
        if plan_id is not None and floor is None:
            floor = self.plan_floor(plan_id)
        if floor is not None and plan_id is None:
            plan = self.plan_by_floor.get(floor.id)
            plan_id = plan.id if plan else None
        if structure_id is None and floor is not None:
            structure_id = floor.structure_id
        st = self.structures.get(structure_id) if structure_id is not None else None
        touched = {self.node_plan(i) for i in node_ids} | {
            self.objects[i].plan_id for i in object_ids if i in self.objects}
        if plan_id is not None:
            touched.add(plan_id)
        issue = Issue(
            code=code, severity=severity, message=message, hint=hint,
            structure_id=st.id if st else None, structure_name=st.name if st else None,
            building_name=st.building_name if st else None,
            plan_id=plan_id, floor_id=floor.id if floor else None, floor_name=floor.name if floor else None,
            node_ids=node_ids[:shown_node_limit], object_ids=object_ids, x=x, y=y,
            plan_ids=frozenset(p for p in touched if p is not None),
        )
        self.issues.append(issue)
        return issue

    def at_node(self, n: SnapNode) -> dict:
        return dict(plan_id=n.plan_id, x=n.x, y=n.y)


# ── Правила ────────────────────────────────────────────────────────────────────

def _check_objects(c: _Ctx) -> None:
    for o in c.snap.objects:
        centroid = _polygon_center(o.polygon_points)
        fx, fy = centroid if centroid else (None, None)
        if not o.entry_node_ids:
            c.add("object_without_entry", ERROR,
                  f"У помещения «{o.name}» нет входа: маршрут до него построить нельзя",
                  "Откройте помещение и укажите точку входа (узел графа).",
                  plan_id=o.plan_id, object_ids=[o.id], x=fx, y=fy)
        other = [i for i in o.entry_node_ids if i in c.nodes and c.nodes[i].plan_id != o.plan_id]
        if other:
            n = c.nodes[other[0]]
            c.add("entry_on_other_plan", ERROR,
                  f"Вход помещения «{o.name}» лежит на другом плане, чем само помещение",
                  "Выберите входной узел на том же плане (этаже), где нарисовано помещение.",
                  plan_id=o.plan_id, node_ids=other, object_ids=[o.id], x=fx, y=fy)
        pts = o.polygon_points or []
        if o.entry_node_ids and 0 < len(pts) < POLYGON_MIN_POINTS:
            c.add("polygon_too_small", WARNING,
                  f"Контур помещения «{o.name}» состоит из {len(pts)} точек — это не фигура",
                  f"Нарисуйте контур заново: нужно минимум {POLYGON_MIN_POINTS} точки.",
                  plan_id=o.plan_id, object_ids=[o.id], x=fx, y=fy)

    # Одинаковые названия помещений в пределах структуры: поиск неоднозначен
    groups: dict[tuple[int, str], list[SnapObject]] = defaultdict(list)
    for o in c.snap.objects:
        if _is_service_room(c, o):
            continue
        st = c.plan_structure(o.plan_id)
        key = " ".join(o.name.split()).casefold()
        if st and key:
            groups[(st.id, key)].append(o)
    for (st_id, _), objs in sorted(groups.items()):
        if len(objs) < 2:
            continue
        first = objs[0]
        centroid = _polygon_center(first.polygon_points)
        c.add("duplicate_object_name", WARNING,
              f"Название «{first.name}» встречается у {len(objs)} помещений этой структуры — поиск будет неоднозначным",
              "Дайте помещениям разные названия (например, добавьте корпус или этаж).",
              plan_id=first.plan_id, structure_id=st_id, object_ids=[o.id for o in objs],
              x=centroid[0] if centroid else None, y=centroid[1] if centroid else None)


def _is_service_room(c: _Ctx, o: SnapObject) -> bool:
    """Туалеты, лестницы и лифты по этажам законно называются одинаково: на дубликаты не ругаемся."""
    types = {c.nodes[i].node_type for i in o.entry_node_ids if i in c.nodes}
    return bool(types) and types <= SERVICE_ENTRY_TYPES


def _polygon_center(points: Optional[list]) -> Optional[tuple[float, float]]:
    pts = [p for p in (points or []) if isinstance(p, dict) and "x" in p and "y" in p]
    if not pts:
        return None
    return sum(p["x"] for p in pts) / len(pts), sum(p["y"] for p in pts) / len(pts)


def _check_edges(c: _Ctx) -> None:
    for e in c.snap.edges:
        a, b = c.nodes.get(e.from_node_id), c.nodes.get(e.to_node_id)
        if a is None or b is None:
            continue
        mid = dict(plan_id=a.plan_id, x=(a.x + b.x) / 2, y=(a.y + b.y) / 2) if a.plan_id == b.plan_id \
            else c.at_node(a)
        ids = [a.id, b.id] if a.id != b.id else [a.id]
        if e.from_node_id == e.to_node_id:
            c.add("edge_self_loop", ERROR, f"Ребро соединяет {_node_label(a)} с самим собой",
                  "Удалите это ребро.", node_ids=ids, **mid)
        elif e.distance <= 0 or e.weight <= 0:
            what = "длина" if e.distance <= 0 else "вес"
            c.add("edge_nonpositive_length", ERROR,
                  f"У ребра между {_node_label(a)} и {_node_label(b)} {what} не больше нуля",
                  "Пересохраните ребро или задайте положительное расстояние и вес: маршрут через него будет бесплатным.",
                  node_ids=ids, **mid)
        elif e.distance > EDGE_LONG_M:
            c.add("edge_very_long", WARNING,
                  f"Ребро между {_node_label(a)} и {_node_label(b)} длиной {e.distance:.0f} м (порог {EDGE_LONG_M:.0f} м)",
                  "Возможно, пропущены промежуточные узлы (повороты, двери). Если длина верна — можно игнорировать.",
                  node_ids=ids, **mid)


def _check_nodes(c: _Ctx) -> None:
    degree: dict[int, int] = defaultdict(int)
    for e in c.snap.edges:
        if e.from_node_id in c.nodes and e.to_node_id in c.nodes and e.from_node_id != e.to_node_id:
            degree[e.from_node_id] += 1
            degree[e.to_node_id] += 1
    for n in c.snap.nodes:
        if degree[n.id] == 0 and n.id not in c.entry_node_ids:
            c.add("isolated_node", WARNING, f"Точка: {_node_label(n)} ни с чем не соединена",
                  "Соедините её линией с соседней точкой или удалите, если она не нужна.",
                  node_ids=[n.id], **c.at_node(n))
        if n.node_type in ("stairs", "elevator") and n.shaft_id is None:
            code = "stairs_without_shaft" if n.node_type == "stairs" else "elevator_without_shaft"
            c.add(code, WARNING, f"У точки: {_node_label(n)} не указана шахта",
                  "Откройте точку и выберите или создайте шахту: иначе переход на другой этаж "
                  "определяется только по совпадению названий.",
                  node_ids=[n.id], **c.at_node(n))

    # Узлы за пределами холста: один issue на план
    for plan in c.snap.plans:
        if not _has_scale(plan):
            continue
        w, h = plan.real_width * plan.resolution, plan.real_height * plan.resolution
        out = [n for n in c.nodes_by_plan.get(plan.id, [])
               if n.x < -CANVAS_TOLERANCE_PX or n.y < -CANVAS_TOLERANCE_PX
               or n.x > w + CANVAS_TOLERANCE_PX or n.y > h + CANVAS_TOLERANCE_PX]
        if out:
            c.add("node_outside_canvas", WARNING,
                  f"{len(out)} {_plural(len(out), ('точка лежит', 'точки лежат', 'точек лежат'))} за пределами плана "
                  f"({w:.0f}×{h:.0f} px)",
                  "Передвиньте точки на план или проверьте размеры плана (real_width, real_height, resolution).",
                  plan_id=plan.id, node_ids=[n.id for n in out], x=out[0].x, y=out[0].y)


def _has_scale(plan: SnapPlan) -> bool:
    return all(v is not None and v > 0 for v in (plan.resolution, plan.real_width, plan.real_height))


def _check_test_names(c: _Ctx) -> None:
    def is_test(name: Optional[str]) -> bool:
        return bool(name and TEST_NAME_RE.search(name))

    hint = "Если это тестовые данные, переименуйте или удалите их, пока они не попали к пользователям."
    for n in c.snap.nodes:
        if is_test(n.name):
            c.add("test_name", INFO, f"Название точки «{n.name}» похоже на тестовое", hint,
                  node_ids=[n.id], **c.at_node(n))
    for o in c.snap.objects:
        if is_test(o.name):
            centre = _polygon_center(o.polygon_points)
            c.add("test_name", INFO, f"Название помещения «{o.name}» похоже на тестовое", hint,
                  plan_id=o.plan_id, object_ids=[o.id], x=centre[0] if centre else None,
                  y=centre[1] if centre else None)
    for sh in c.snap.shafts:
        if is_test(sh.name):
            c.add("test_name", INFO, f"Название шахты «{sh.name}» похоже на тестовое", hint, structure_id=sh.structure_id)
    for st in c.snap.structures:
        if is_test(st.name):
            c.add("test_name", INFO, f"Название структуры «{st.name}» похоже на тестовое", hint, structure_id=st.id)


def _check_plans(c: _Ctx) -> None:
    for plan in c.snap.plans:
        if not _has_scale(plan) and c.nodes_by_plan.get(plan.id):
            c.add("plan_without_scale", ERROR,
                  "У плана с точками не задан масштаб (разрешение и реальные размеры)",
                  "Откройте настройки плана и задайте разрешение (px/м), ширину и высоту в метрах: "
                  "без них длины рёбер посчитать нельзя.",
                  plan_id=plan.id)
        if not plan.has_image:
            c.add("plan_without_image", INFO, "У плана нет загруженного изображения",
                  "Загрузите картинку плана этажа.", plan_id=plan.id)


def _check_shafts(c: _Ctx) -> None:
    by_shaft: dict[int, list[SnapNode]] = defaultdict(list)
    for n in c.snap.nodes:
        if n.shaft_id is not None:
            by_shaft[n.shaft_id].append(n)
    for shaft in c.snap.shafts:
        nodes = by_shaft.get(shaft.id, [])
        kind = "лифта" if shaft.kind == "elevator" else "лестницы"
        if not nodes:
            c.add("shaft_empty", INFO, f"Шахта «{shaft.name}» ({kind}) не привязана ни к одной точке",
                  "Привяжите к ней точки на этажах или удалите шахту.", structure_id=shaft.structure_id)
        elif len(nodes) == 1:
            n = nodes[0]
            c.add("shaft_single_node", INFO,
                  f"У шахты «{shaft.name}» ({kind}) только одна точка — нет пары на другом этаже",
                  "Отметьте эту шахту у лестницы или лифта на соседнем этаже, иначе по ней нельзя перейти между этажами.",
                  node_ids=[n.id], structure_id=shaft.structure_id, **c.at_node(n))
        else:
            same = _same_level_nodes(c, nodes)
            if same:
                n = same[0]
                c.add("shaft_same_level_nodes", WARNING,
                      f"В шахте «{shaft.name}» ({kind}) есть точки на одном и том же уровне: "
                      f"между ними нельзя подняться",
                      "Проверьте, не привязаны ли точки одного этажа к одной шахте; "
                      "для другой лестницы на этаже создайте отдельную шахту.",
                      node_ids=[x.id for x in same], structure_id=shaft.structure_id, **c.at_node(n))


def _same_level_nodes(c: _Ctx, nodes: list[SnapNode]) -> list[SnapNode]:
    """Узлы шахты, у которых на их уровне есть другой узел той же шахты (тот же план или тот же level)."""
    def level(n: SnapNode) -> object:
        floor = c.plan_floor(n.plan_id)
        if floor is None:
            return ("plan", n.plan_id)
        if floor.level is not None:
            return ("level", floor.level)
        num = _floor_number(floor.name)
        return ("level", num) if num is not None else ("plan", n.plan_id)

    buckets: dict[object, list[SnapNode]] = defaultdict(list)
    for n in nodes:
        buckets[level(n)].append(n)
    return [n for b in buckets.values() if len(b) > 1 for n in b]


def _check_floors(c: _Ctx) -> None:
    by_structure: dict[int, list[SnapFloor]] = defaultdict(list)
    for f in c.snap.floors:
        by_structure[f.structure_id].append(f)
        if f.level is None and _floor_number(f.name) is None:
            c.add("floor_level_unknown", WARNING,
                  f"У этажа «{f.name}» не задан уровень, и из названия его не получить",
                  "Укажите числовой уровень этажа (например, 1, -1 для подвала): он нужен для расчёта переходов между этажами.",
                  floor_id=f.id)
    for st_id, floors in by_structure.items():
        seen: dict[float, list[SnapFloor]] = defaultdict(list)
        for f in floors:
            if f.level is not None:
                seen[f.level].append(f)
        for lvl, fl in sorted(seen.items()):
            if len(fl) > 1:
                names = ", ".join(f"«{f.name}»" for f in fl)
                c.add("floor_level_duplicate", WARNING,
                      f"У этажей {names} одинаковый уровень {lvl:g}",
                      "Задайте этажам разные уровни: иначе стоимость перехода между ними посчитается неверно.",
                      structure_id=st_id, floor_id=fl[0].id)
        # В проекте sort_order 1 = верхний этаж, т.е. порядок убывания уровня. На практике это не
        # поддерживается (порядок создания), поэтому правило только информирует.
        known = sorted((f for f in floors if f.level is not None), key=lambda f: (f.sort_order, f.id))
        if len(known) > 1 and any(a.level < b.level for a, b in zip(known, known[1:])):
            c.add("floor_order_mismatch", INFO,
                  "Порядок этажей (sort_order) не совпадает с убыванием уровня (сверху вниз: верхний этаж первый)",
                  "Расставьте этажи по порядку, если список этажей в приложении выглядит перепутанным.",
                  structure_id=st_id, floor_id=known[0].id)


def _check_passages(c: _Ctx) -> None:
    """Пара находится ровно так же, как в routing.build_graph: точное имя + здание, другой план."""
    def building(n: SnapNode) -> Optional[str]:
        st = c.plan_structure(n.plan_id)
        return st.building_name if st else None

    def norm(name: Optional[str]) -> str:
        return " ".join((name or "").split()).casefold()

    passages = [n for n in c.snap.nodes if n.node_type == "passage"]
    exact: dict[tuple[str, Optional[str]], list[SnapNode]] = defaultdict(list)
    loose: dict[tuple[str, Optional[str]], list[SnapNode]] = defaultdict(list)
    for n in passages:
        if n.name:
            exact[(n.name, building(n))].append(n)
            loose[(norm(n.name), building(n))].append(n)
    for n in passages:
        if n.name and any(o.plan_id != n.plan_id for o in exact[(n.name, building(n))]):
            continue
        near: list[SnapNode] = []
        if not n.name:
            what, reason = "без названия", "у перехода нет названия"
        else:
            what = f"«{n.name}»"
            near = [o for o in loose[(norm(n.name), building(n))] if o.plan_id != n.plan_id]
            reason = ("в другой структуре этого здания есть переход с похожим названием, но оно записано иначе "
                      f"(«{near[0].name}»): регистр и пробелы важны" if near
                      else "в другой структуре этого здания нет перехода с таким же названием")
        # Пара создаётся не одновременно: «ещё нет пары» — штатное промежуточное состояние (info);
        # без названия или с «почти таким же» названием — вероятная ошибка (warning).
        sev = WARNING if (not n.name or near) else INFO
        c.add("passage_unpaired", sev, f"Переход {what} без пары: {reason}",
              "Переходы соединяются по точному совпадению названия в пределах здания: "
              "создайте парный переход с тем же названием на плане соседней структуры.",
              node_ids=[n.id], **c.at_node(n))


def _check_outdoor(c: _Ctx) -> None:
    links = {(min(l.from_node_id, l.to_node_id), max(l.from_node_id, l.to_node_id)): l for l in c.snap.links}
    for key, l in sorted(links.items()):
        a, b = c.nodes.get(key[0]), c.nodes.get(key[1])
        if a is None or b is None:
            continue
        if a.exit_zone != b.exit_zone:
            c.add("outdoor_link_cross_class", ERROR,
                  f"Уличная ссылка соединяет выходы разных классов: «{a.name or a.id}» ({a.exit_zone}) и "
                  f"«{b.name or b.id}» ({b.exit_zone})",
                  "Удалите ссылку: наружный выход и дворовый между собой не соединяются; "
                  "или исправьте класс одного из выходов.",
                  node_ids=[a.id, b.id], **c.at_node(a))
        elif l.blocked:
            c.add("outdoor_blocked", INFO,
                  f"Уличный переход между «{a.name or a.id}» и «{b.name or b.id}» закрыт",
                  "Маршруты в обход этого прохода построены намеренно. Откройте переход, когда он снова станет доступен.",
                  node_ids=[a.id, b.id], **c.at_node(a))

    exits = sorted((n for n in c.snap.nodes if n.node_type == "exit"), key=lambda n: n.id)
    for i, a in enumerate(exits):
        for b in exits[i + 1:]:
            if a.plan_id == b.plan_id or a.exit_zone != b.exit_zone:
                continue
            link = links.get((a.id, b.id))
            ids = [a.id, b.id]
            pair = f"«{a.name or a.id}» — «{b.name or b.id}»"
            if a.exit_zone == ZONE_INSIDE:
                if link is None or (link.source != SOURCE_MANUAL and not link.blocked):
                    c.add("outdoor_link_needs_manual", WARNING,
                          f"Для внутренней пары выходов {pair} не задано расстояние вручную",
                          "Внутренние (дворовые) пары сервис не считает сам: задайте расстояние "
                          "в разделе уличных переходов, иначе маршрут пойдёт по прямой.",
                          node_ids=ids, **c.at_node(a))
            elif link is None and all(n.lat is not None and n.lon is not None for n in (a, b)):
                c.add("outdoor_link_missing", WARNING,
                      f"Для наружной пары выходов {pair} нет рассчитанного уличного перехода",
                      "Пересчитайте уличные переходы: пока маршрут использует прямую по GPS.",
                      node_ids=ids, **c.at_node(a))

    # Выход без GPS важен, только если есть с кем соединять (другой выход того же класса на другом плане)
    for n in exits:
        if n.lat is not None and n.lon is not None:
            continue
        if any(o.id != n.id and o.plan_id != n.plan_id and o.exit_zone == n.exit_zone for o in exits) \
                and not any(n.id in k for k in links):
            c.add("exit_without_gps", WARNING,
                  f"У выхода «{n.name or n.id}» нет координат GPS — он не участвует в уличных переходах",
                  "Откройте точку выхода и укажите широту и долготу.",
                  node_ids=[n.id], **c.at_node(n))

    # Структуры без выходов
    exits_by_structure: dict[int, int] = defaultdict(int)
    for n in exits:
        st = c.plan_structure(n.plan_id)
        if st:
            exits_by_structure[st.id] += 1
    # Переход в соседнюю структуру тоже считается входом: тогда отдельный выход не нужен
    nodes_by_structure: dict[int, list[SnapNode]] = defaultdict(list)
    for n in c.snap.nodes:
        st = c.plan_structure(n.plan_id)
        if st:
            nodes_by_structure[st.id].append(n)
    for st in c.snap.structures:
        ns = nodes_by_structure.get(st.id)
        if ns and not exits_by_structure.get(st.id) and not any(n.node_type == "passage" for n in ns):
            c.add("structure_without_exits", INFO, f"В структуре «{st.name}» нет ни одного выхода и перехода",
                  "Добавьте узел типа «выход» (или «переход» в соседнюю структуру): иначе в неё нельзя попасть.",
                  structure_id=st.id)


def _build_graph(c: _Ctx):
    snap = c.snap
    nodes = []
    for n in snap.nodes:
        floor, st = c.plan_floor(n.plan_id), c.plan_structure(n.plan_id)
        plan = c.plans.get(n.plan_id)
        nodes.append(routing._Node(
            id=n.id, plan_id=n.plan_id, floor_id=floor.id if floor else 0, x=n.x, y=n.y, name=n.name,
            node_type=n.node_type, floor_name=floor.name if floor else "", floor_sort_order=floor.sort_order if floor else 0,
            structure_name=st.name if st else "", building_name=st.building_name if st else "",
            plan_resolution=plan.resolution if plan else None, lat=n.lat, lon=n.lon, shaft_id=n.shaft_id,
            floor_level=floor.level if floor else None, exit_zone=n.exit_zone,
        ))
    edges = [routing._EdgeData(e.from_node_id, e.to_node_id, e.distance, e.weight) for e in snap.edges]
    links = [routing._OutdoorLinkData(l.from_node_id, l.to_node_id, l.distance_m, l.blocked) for l in snap.links]
    return routing.build_graph(nodes, edges, links)[0]


def _check_reachability(c: _Ctx) -> None:
    exit_ids = [n.id for n in c.snap.nodes if n.node_type == "exit"]
    if not exit_ids:
        return   # нет выходов — достижимость не определена
    adjacency = _build_graph(c)
    reachable = set(exit_ids)
    queue = deque(exit_ids)
    while queue:
        cur = queue.popleft()
        for nxt, _ in adjacency.get(cur, ()):
            if nxt not in reachable:
                reachable.add(nxt)
                queue.append(nxt)

    # Помещения, ни один вход которых не достижим, раскладываем по островам (компонентам связности)
    component: dict[int, int] = {}
    members: dict[int, list[int]] = {}
    unreachable_objects = [
        o for o in c.snap.objects
        if (entries := [i for i in o.entry_node_ids if i in c.nodes]) and not any(i in reachable for i in entries)
    ]
    for o in unreachable_objects:
        start = min(i for i in o.entry_node_ids if i in c.nodes)
        if start in component:
            continue
        comp = [start]
        component[start] = start
        queue = deque([start])
        while queue:
            cur = queue.popleft()
            for nxt, _ in adjacency.get(cur, ()):
                if nxt not in component:
                    component[nxt] = start
                    comp.append(nxt)
                    queue.append(nxt)
        members[start] = sorted(comp)

    islands: dict[int, list[SnapObject]] = defaultdict(list)
    for o in unreachable_objects:
        islands[component[min(i for i in o.entry_node_ids if i in c.nodes)]].append(o)

    for root in sorted(islands):
        objs = sorted(islands[root], key=lambda o: o.id)
        comp = members[root]
        comp_ids = set(comp)
        entry_ids = sorted({i for o in objs for i in o.entry_node_ids if i in comp_ids})
        shown = entry_ids + [i for i in comp if i not in set(entry_ids)]
        focus = c.nodes[entry_ids[0]]
        names = [o.name for o in objs]
        count = len(objs)
        issue = c.add("object_unreachable", ERROR,
              f"{count} {_plural(count, ('помещение недостижимо', 'помещения недостижимы', 'помещений недостижимы'))} "
              f"из выходов: {_quote_names(names)}. Они лежат в изолированной части графа из {len(comp)} "
              f"{_plural(len(comp), ('узла', 'узлов', 'узлов'))}",
              "Соедините эту часть графа с остальной: проведите ребро к ближайшему коридору, "
              "а если нужна лестница или лифт — привяжите её к шахте с парой на соседнем этаже.",
              object_ids=[o.id for o in objs], node_ids=shown, **c.at_node(focus))
        # В node_ids попадают не все узлы острова, а план-фильтр должен видеть все затронутые планы
        issue.plan_ids |= frozenset(c.nodes[i].plan_id for i in comp)


# ── Точки входа ────────────────────────────────────────────────────────────────

def validate(snapshot: Snapshot) -> list[Issue]:
    """Все проблемы снимка, отсортированные: error → warning → info, затем структура, этаж, код."""
    c = _Ctx(snapshot)
    _check_objects(c)
    _check_edges(c)
    _check_nodes(c)
    _check_plans(c)
    _check_test_names(c)
    _check_shafts(c)
    _check_floors(c)
    _check_passages(c)
    _check_outdoor(c)
    _check_reachability(c)

    def sort_key(i: Issue):
        floor = c.floors.get(i.floor_id) if i.floor_id is not None else None
        return (SEVERITY_ORDER[i.severity], i.structure_name or "￿", i.structure_id or 0,
                floor.sort_order if floor else 10**9, i.floor_id or 0, i.code,
                (i.node_ids or [0])[0], (i.object_ids or [0])[0])

    return sorted(c.issues, key=sort_key)


def summarize(issues: Iterable[Issue]) -> dict[str, int]:
    out = {ERROR: 0, WARNING: 0, INFO: 0}
    for i in issues:
        out[i.severity] += 1
    return out


def filter_issues(
    issues: list[Issue], *, structure_id: Optional[int] = None,
    severities: Optional[Iterable[str]] = None, code: Optional[str] = None,
) -> list[Issue]:
    sev = set(severities) if severities else None
    return [
        i for i in issues
        if (structure_id is None or i.structure_id == structure_id)
        and (sev is None or i.severity in sev)
        and (code is None or i.code == code)
    ]


def plan_issues(snapshot: Snapshot, issues: list[Issue], plan_id: int) -> list[Issue]:
    """Проблемы плана: свой plan_id или любой из узлов/объектов (в том числе остров, затрагивающий план)."""
    c_plan_nodes = {n.id for n in snapshot.nodes if n.plan_id == plan_id}
    c_plan_objects = {o.id for o in snapshot.objects if o.plan_id == plan_id}
    return [
        i for i in issues
        if i.plan_id == plan_id or plan_id in i.plan_ids
        or c_plan_nodes.intersection(i.node_ids) or c_plan_objects.intersection(i.object_ids)
    ]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
