"""Юнит-тесты серверной валидации графа: чистое ядро, без БД."""
import copy

import pytest

from app.services import validation as v
from app.services.validation import (
    CANVAS_TOLERANCE_PX, EDGE_LONG_M, ISLAND_NAMES_SHOWN, NODE_LIST_LIMIT, POLYGON_MIN_POINTS,
    SnapEdge, SnapFloor, SnapLink, SnapNode, SnapObject, SnapPlan, SnapShaft, SnapStructure, Snapshot,
)

SQUARE = [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 10}, {"x": 0, "y": 10}]


def clean_campus() -> Snapshot:
    """
    Эталонный кампус без единого замечания.
    Здание А: структура 1 (этажи 1 и 2, лестница-шахта, выход с GPS, переход «П-1»), структура 2
    (один этаж, переход «П-1», без выхода — достижима через переход). Здание Б: структура 3 с выходом;
    наружная пара выходов А–Б имеет ссылку.
    """
    s = Snapshot()
    s.structures = [SnapStructure(1, "С1", "А"), SnapStructure(2, "С2", "А"), SnapStructure(3, "С3", "Б")]
    s.floors = [SnapFloor(1, 1, "2 этаж", 1, 2.0), SnapFloor(2, 1, "1 этаж", 2, 1.0),
                SnapFloor(3, 2, "1 этаж", 1, 1.0), SnapFloor(4, 3, "1 этаж", 1, 1.0)]
    s.plans = [SnapPlan(i, i, resolution=10, real_width=100, real_height=100) for i in (1, 2, 3, 4)]
    s.shafts = [SnapShaft(1, 1, "stairs", "Л1")]
    s.nodes = [
        # план 1 (С1, 2 этаж)
        SnapNode(101, 1, 100, 100, "К2", "corridor"), SnapNode(102, 1, 200, 100, "Л1-2", "stairs", shaft_id=1),
        SnapNode(103, 1, 100, 200, "201", "room"),
        # план 2 (С1, 1 этаж)
        SnapNode(201, 2, 100, 100, "К1", "corridor"), SnapNode(202, 2, 200, 100, "Л1-1", "stairs", shaft_id=1),
        SnapNode(203, 2, 100, 200, "101", "room"), SnapNode(204, 2, 0, 100, "Вход А", "exit", lat=55.0, lon=37.0),
        SnapNode(205, 2, 300, 100, "П-1", "passage"),
        # план 3 (С2)
        SnapNode(301, 3, 100, 100, "К", "corridor"), SnapNode(302, 3, 0, 100, "П-1", "passage"),
        SnapNode(303, 3, 100, 200, "301", "room"),
        # план 4 (С3)
        SnapNode(401, 4, 100, 100, "К", "corridor"), SnapNode(402, 4, 0, 100, "Вход Б", "exit", lat=55.01, lon=37.01),
        SnapNode(403, 4, 100, 200, "401", "room"),
    ]
    pairs = [(101, 102), (101, 103), (201, 202), (201, 203), (201, 204), (202, 205), (301, 302), (301, 303),
             (401, 402), (401, 403)]
    s.edges = [SnapEdge(a, b, 10.0, 1.0, id=i) for i, (a, b) in enumerate(pairs, 1)]
    s.objects = [
        SnapObject(1, 1, "201", copy.deepcopy(SQUARE), [103]), SnapObject(2, 2, "101", copy.deepcopy(SQUARE), [203]),
        SnapObject(3, 3, "301", copy.deepcopy(SQUARE), [303]), SnapObject(4, 4, "401", copy.deepcopy(SQUARE), [403]),
    ]
    s.links = [SnapLink(204, 402, 500.0, False, "ors")]
    return s


def codes(issues, code=None):
    return [i for i in issues if code is None or i.code == code]


def run(snap):
    return v.validate(snap)


def node(snap, nid):
    return next(n for n in snap.nodes if n.id == nid)


def test_clean_campus_has_no_issues():
    assert run(clean_campus()) == []


# ── error ──────────────────────────────────────────────────────────────────────

def test_object_without_entry():
    s = clean_campus()
    s.objects[0].entry_node_ids = []
    (i,) = codes(run(s), "object_without_entry")
    assert i.severity == "error" and i.object_ids == [1] and i.plan_id == 1 and (i.x, i.y) == (5, 5)
    assert "201" in i.message and i.hint


def test_entry_on_other_plan():
    s = clean_campus()
    s.objects[0].entry_node_ids = [203]   # узел плана 2
    (i,) = codes(run(s), "entry_on_other_plan")
    assert i.severity == "error" and i.node_ids == [203] and i.plan_id == 1
    assert not codes(run(clean_campus()), "entry_on_other_plan")


def test_plan_without_scale():
    for field in ("resolution", "real_width", "real_height"):
        s = clean_campus()
        setattr(s.plans[0], field, None)
        (i,) = codes(run(s), "plan_without_scale")
        assert i.severity == "error" and i.plan_id == 1
    s = clean_campus()
    s.plans[0].resolution = 0
    assert codes(run(s), "plan_without_scale")


def test_plan_without_scale_ignored_when_plan_empty():
    s = clean_campus()
    s.plans.append(SnapPlan(9, 1, None, None, None))
    assert not codes(run(s), "plan_without_scale")


def test_edge_self_loop_and_nonpositive():
    s = clean_campus()
    s.edges.append(SnapEdge(101, 101, 5.0, 1.0, id=90))
    (i,) = codes(run(s), "edge_self_loop")
    assert i.severity == "error" and i.node_ids == [101]
    s = clean_campus()
    s.edges[0].distance = 0
    (i,) = codes(run(s), "edge_nonpositive_length")
    assert i.severity == "error" and set(i.node_ids) == {101, 102}
    s = clean_campus()
    s.edges[0].weight = 0
    assert codes(run(s), "edge_nonpositive_length")


def test_outdoor_link_cross_class():
    s = clean_campus()
    node(s, 402).exit_zone = "inside"
    (i,) = codes(run(s), "outdoor_link_cross_class")
    assert i.severity == "error" and set(i.node_ids) == {204, 402}


def test_object_unreachable_island_single_issue():
    s = clean_campus()
    # остров из двух комнат и коридора на плане 3, отрезанный от перехода
    s.edges = [e for e in s.edges if (e.from_node_id, e.to_node_id) != (301, 302)]
    s.nodes.append(SnapNode(304, 3, 300, 300, "302", "room"))
    s.edges.append(SnapEdge(301, 304, 5.0, 1.0, id=99))
    s.objects.append(SnapObject(5, 3, "302", SQUARE, [304]))
    issues = codes(run(s), "object_unreachable")
    assert len(issues) == 1                      # один issue на остров, а не на помещение
    i = issues[0]
    assert i.severity == "error" and i.object_ids == [3, 5]
    assert set(i.node_ids) == {301, 303, 304}
    assert "2 помещения" in i.message and "«301»" in i.message and "«302»" in i.message
    assert i.plan_id == 3 and i.node_ids[0] in (303, 304) and i.hint


def test_object_unreachable_two_islands_two_issues():
    s = clean_campus()
    s.edges = [e for e in s.edges if e.id not in (7, 9)]   # плана 3 и 4 отрезаны от выходов
    assert len(codes(run(s), "object_unreachable")) == 2


def test_object_unreachable_names_limited_and_nodes_capped():
    s = clean_campus()
    s.edges = [e for e in s.edges if e.id != 7]
    n = 40
    for k in range(n):
        s.nodes.append(SnapNode(1000 + k, 3, k, 0, f"к{k}", "room"))
        s.edges.append(SnapEdge(301, 1000 + k, 1.0, 1.0, id=1000 + k))
        s.objects.append(SnapObject(100 + k, 3, f"комн{k:02d}", SQUARE, [1000 + k]))
    (i,) = codes(run(s), "object_unreachable")
    assert len(i.node_ids) == NODE_LIST_LIMIT
    assert len(i.object_ids) == n + 1
    assert f"и ещё {n + 1 - ISLAND_NAMES_SHOWN}" in i.message
    assert i.message.count("«") == ISLAND_NAMES_SHOWN


def test_object_reachable_through_shaft():
    s = clean_campus()
    # план 1 (2 этаж) связан с выходом только через шахту
    assert not codes(run(s), "object_unreachable")
    for n in (node(s, 102), node(s, 202)):       # шахту убрали: имена различаются, пары нет
        n.shaft_id = None
    node(s, 102).name = "Другая"
    assert codes(run(s), "object_unreachable")


def test_object_reachable_through_passage_and_unreachable_without():
    s = clean_campus()
    assert not codes(run(s), "object_unreachable")        # С2 без выхода достижима через переход
    node(s, 302).name = "П-2"
    got = codes(run(s), "object_unreachable")
    assert len(got) == 1 and got[0].object_ids == [3]


def test_structure_losing_its_only_exit_becomes_unreachable():
    s = clean_campus()
    s.nodes = [n for n in s.nodes if n.id != 402]
    s.edges = [e for e in s.edges if e.id != 9]
    s.links = []
    (i,) = codes(run(s), "object_unreachable")
    assert i.object_ids == [4]


def test_no_exits_means_no_reachability_check():
    s = clean_campus()
    s.nodes = [n for n in s.nodes if n.node_type != "exit"]
    s.edges = [e for e in s.edges if e.id not in (5, 9)]
    s.links = []
    assert not codes(run(s), "object_unreachable")


def test_object_with_two_entries_reachable_if_any_entry_reachable():
    s = clean_campus()
    s.nodes.append(SnapNode(305, 3, 500, 500, "ост", "room"))
    s.objects[2].entry_node_ids = [303, 305]
    assert not codes(run(s), "object_unreachable")


# ── warning ────────────────────────────────────────────────────────────────────

def test_isolated_node_room_and_corridor():
    s = clean_campus()
    s.nodes += [SnapNode(500, 1, 50, 50, "Одинокая", "room"), SnapNode(501, 1, 60, 60, None, "corridor")]
    got = codes(run(s), "isolated_node")
    assert {tuple(i.node_ids) for i in got} == {(500,), (501,)} and all(i.severity == "warning" for i in got)


def test_isolated_entry_node_is_not_duplicated():
    s = clean_campus()
    s.nodes.append(SnapNode(500, 1, 50, 50, "Одинокая", "room"))
    s.objects.append(SnapObject(7, 1, "Остров", SQUARE, [500]))
    assert not codes(run(s), "isolated_node")
    assert len(codes(run(s), "object_unreachable")) == 1


def test_stairs_and_elevator_without_shaft():
    s = clean_campus()
    s.nodes += [SnapNode(510, 1, 5, 5, "Л", "stairs"), SnapNode(511, 1, 6, 6, "Лифт", "elevator")]
    s.edges += [SnapEdge(101, 510, 1, 1, id=80), SnapEdge(101, 511, 1, 1, id=81)]
    assert [i.node_ids for i in codes(run(s), "stairs_without_shaft")] == [[510]]
    assert [i.node_ids for i in codes(run(s), "elevator_without_shaft")] == [[511]]


def test_shaft_single_node_and_empty():
    s = clean_campus()
    node(s, 202).shaft_id = None
    node(s, 202).node_type = "corridor"
    (i,) = codes(run(s), "shaft_single_node")
    assert i.severity == "info" and i.node_ids == [102] and i.structure_id == 1   # пара создаётся не одновременно
    s = clean_campus()
    s.shafts.append(SnapShaft(2, 1, "elevator", "Пустая"))
    (i,) = codes(run(s), "shaft_empty")
    assert i.severity == "info"


def test_shaft_same_level_nodes_same_plan():
    s = clean_campus()
    s.nodes.append(SnapNode(520, 1, 5, 5, "Л1-2б", "stairs", shaft_id=1))
    s.edges.append(SnapEdge(101, 520, 1, 1, id=82))
    (i,) = codes(run(s), "shaft_same_level_nodes")
    assert i.severity == "warning" and set(i.node_ids) == {102, 520}


def test_shaft_same_level_nodes_other_plan_same_level():
    s = clean_campus()
    s.floors[0].level = 1.0   # оба этажа теперь на уровне 1
    (i,) = codes(run(s), "shaft_same_level_nodes")
    assert set(i.node_ids) == {102, 202}
    assert codes(run(s), "floor_level_duplicate")


def test_exit_without_gps():
    s = clean_campus()
    node(s, 402).lat = None
    s.links = []
    got = codes(run(s), "exit_without_gps")
    assert [i.node_ids for i in got] == [[402]]
    # одиночный выход без пары не ругаем
    s2 = clean_campus()
    s2.nodes = [n for n in s2.nodes if n.id != 402]
    s2.edges = [e for e in s2.edges if e.id != 9]
    s2.links = []
    node(s2, 204).lat = None
    s2.objects = s2.objects[:3]
    s2.nodes = [n for n in s2.nodes if n.plan_id != 4]
    assert not codes(run(s2), "exit_without_gps")


def test_outdoor_link_missing():
    s = clean_campus()
    s.links = []
    (i,) = codes(run(s), "outdoor_link_missing")
    assert i.severity == "warning" and set(i.node_ids) == {204, 402}


def test_outdoor_link_needs_manual_inside_pair():
    s = clean_campus()
    s.nodes += [SnapNode(210, 2, 5, 5, "Двор А", "exit", lat=1, lon=1, exit_zone="inside"),
                SnapNode(410, 4, 5, 5, "Двор Б", "exit", lat=1, lon=1, exit_zone="inside")]
    s.edges += [SnapEdge(201, 210, 1, 1, id=70), SnapEdge(401, 410, 1, 1, id=71)]
    (i,) = codes(run(s), "outdoor_link_needs_manual")
    assert i.severity == "warning" and set(i.node_ids) == {210, 410}
    s.links.append(SnapLink(210, 410, 40.0, False, "ors"))     # авто-значение — не ручное
    assert codes(run(s), "outdoor_link_needs_manual")
    s.links[-1].source = "manual"
    assert not codes(run(s), "outdoor_link_needs_manual")
    assert not codes(run(s), "outdoor_link_missing")            # внутренние пары не «пропущены»


def test_node_outside_canvas_and_tolerance():
    s = clean_campus()
    node(s, 101).x = 1000 + CANVAS_TOLERANCE_PX          # ровно на допуске — ок
    assert not codes(run(s), "node_outside_canvas")
    node(s, 101).x = 1000 + CANVAS_TOLERANCE_PX + 0.1
    node(s, 103).y = -CANVAS_TOLERANCE_PX - 1
    (i,) = codes(run(s), "node_outside_canvas")          # один issue на план
    assert i.severity == "warning" and set(i.node_ids) == {101, 103} and i.plan_id == 1


def test_edge_very_long_threshold():
    s = clean_campus()
    s.edges[0].distance = EDGE_LONG_M
    assert not codes(run(s), "edge_very_long")
    s.edges[0].distance = EDGE_LONG_M + 0.01
    (i,) = codes(run(s), "edge_very_long")
    assert i.severity == "warning" and set(i.node_ids) == {101, 102}


def test_passage_unpaired_and_case_mismatch():
    s = clean_campus()
    node(s, 302).name = "П-2"
    got = codes(run(s), "passage_unpaired")
    assert {i.node_ids[0] for i in got} == {205, 302}
    assert {i.severity for i in got} == {"info"}                  # «пары ещё нет» — штатное состояние
    node(s, 302).name = "п-1"                                     # ровно как в графе: регистр важен
    got = codes(run(s), "passage_unpaired")
    assert len(got) == 2 and all("похожим" in i.message for i in got)
    assert {i.severity for i in got} == {"warning"}               # похоже на опечатку
    node(s, 302).name = None
    assert any("нет названия" in i.message for i in codes(run(s), "passage_unpaired"))
    assert [i.severity for i in codes(run(s), "passage_unpaired") if "нет названия" in i.message] == ["warning"]


def test_passage_same_plan_pair_is_not_a_pair():
    s = clean_campus()
    s.nodes.append(SnapNode(206, 2, 10, 10, "П-1", "passage"))
    s.edges.append(SnapEdge(201, 206, 1, 1, id=60))
    s.nodes = [n for n in s.nodes if n.id != 302]
    s.edges = [e for e in s.edges if e.id != 7]
    assert {i.node_ids[0] for i in codes(run(s), "passage_unpaired")} == {205, 206}


def test_polygon_too_small_threshold():
    s = clean_campus()
    s.objects[0].polygon_points = SQUARE[:POLYGON_MIN_POINTS - 1]
    (i,) = codes(run(s), "polygon_too_small")
    assert i.severity == "warning" and i.object_ids == [1]
    s.objects[0].polygon_points = SQUARE[:POLYGON_MIN_POINTS]
    assert not codes(run(s), "polygon_too_small")
    s.objects[0].polygon_points = []          # виртуальное помещение (переход) — норма
    s.objects[1].polygon_points = None
    assert not codes(run(s), "polygon_too_small")


def test_duplicate_object_name():
    s = clean_campus()
    s.objects[1].name = "201"                  # то же имя на другом этаже той же структуры
    (i,) = codes(run(s), "duplicate_object_name")
    assert i.severity == "warning" and i.object_ids == [1, 2] and i.structure_id == 1
    s.objects[1].name = "  201 "               # пробелы и регистр не спасают
    assert codes(run(s), "duplicate_object_name")
    s = clean_campus()
    s.objects[2].name = "201"                  # другая структура — не дубликат
    assert not codes(run(s), "duplicate_object_name")


def test_duplicate_object_name_ignores_service_rooms():
    s = clean_campus()
    node(s, 103).node_type = "toilet"
    node(s, 203).node_type = "toilet"
    s.objects[0].name = s.objects[1].name = "Туалет"
    assert not codes(run(s), "duplicate_object_name")


def test_floor_level_duplicate_and_unknown():
    s = clean_campus()
    s.floors[1].level = 2.0
    (i,) = codes(run(s), "floor_level_duplicate")
    assert i.severity == "warning" and i.structure_id == 1
    s = clean_campus()
    s.floors[0].level = None
    s.floors[0].name = "Мезонин"
    (i,) = codes(run(s), "floor_level_unknown")
    assert i.severity == "warning" and i.floor_id == 1
    s.floors[0].name = "Антресоль 2"               # номер из названия разбирается — не ругаемся
    assert not codes(run(s), "floor_level_unknown")


def test_floor_order_mismatch_is_info_and_descending_is_ok():
    s = clean_campus()
    assert not codes(run(s), "floor_order_mismatch")
    s.floors[0].sort_order, s.floors[1].sort_order = 2, 1
    (i,) = codes(run(s), "floor_order_mismatch")
    assert i.severity == "info" and i.structure_id == 1
    s.floors[1].level = None                      # неизвестные уровни в сравнении не участвуют
    assert not codes(run(s), "floor_order_mismatch")


# ── info ───────────────────────────────────────────────────────────────────────

def test_plan_without_image():
    s = clean_campus()
    s.plans[0].has_image = False
    (i,) = codes(run(s), "plan_without_image")
    assert i.severity == "info" and i.plan_id == 1


def test_outdoor_blocked():
    s = clean_campus()
    s.links[0].blocked = True
    (i,) = codes(run(s), "outdoor_blocked")
    assert i.severity == "info" and set(i.node_ids) == {204, 402}
    assert not codes(run(s), "outdoor_link_missing")


def test_structure_without_exits():
    s = clean_campus()
    assert not codes(run(s), "structure_without_exits")      # С2 без выхода, но с переходом в С1
    s.nodes = [n for n in s.nodes if n.id != 302]
    s.edges = [e for e in s.edges if e.id != 7]
    (i,) = codes(run(s), "structure_without_exits")
    assert i.severity == "info" and i.structure_id == 2
    assert codes(run(s), "object_unreachable")                # и это же видно как недостижимость


def test_test_name():
    s = clean_campus()
    node(s, 204).name = "Вход с набережной test"
    s.objects[0].name = "Тест-комната"
    s.objects[1].name = "Testimony"                           # часть слова — не тестовое имя
    got = codes(run(s), "test_name")
    assert len(got) == 2 and all(i.severity == "info" for i in got)


# ── общие свойства ─────────────────────────────────────────────────────────────

def test_sorting_error_warning_info_then_structure_floor_code():
    s = clean_campus()
    s.plans[0].has_image = False                     # info
    s.objects[0].entry_node_ids = []                 # error
    s.edges[0].distance = EDGE_LONG_M + 1            # warning
    s.nodes.append(SnapNode(500, 3, 50, 50, "Одинокая", "room"))      # warning, структура 2
    got = run(s)
    assert [i.severity for i in got] == ["error", "warning", "warning", "info"]
    assert [i.code for i in got[1:3]] == ["edge_very_long", "isolated_node"]   # С1 раньше С2


def test_one_fact_one_issue():
    s = clean_campus()
    s.objects[0].entry_node_ids = []
    s.edges = [e for e in s.edges if e.id != 2]
    s.nodes.append(SnapNode(500, 1, 50, 50, "Одинокая", "room"))
    got = run(s)
    keys = [(i.code, tuple(i.node_ids), tuple(i.object_ids)) for i in got]
    assert len(keys) == len(set(keys))


def test_summarize_and_filters():
    s = clean_campus()
    s.plans[0].has_image = False
    s.objects[0].entry_node_ids = []
    s.edges[0].distance = EDGE_LONG_M + 1
    issues = run(s)
    assert v.summarize(issues) == {"error": 1, "warning": 1, "info": 1}
    assert [i.code for i in v.filter_issues(issues, severities=["error", "info"])] == \
        ["object_without_entry", "plan_without_image"]
    assert [i.code for i in v.filter_issues(issues, code="edge_very_long")] == ["edge_very_long"]
    assert {i.structure_id for i in v.filter_issues(issues, structure_id=1)} == {1}
    assert v.filter_issues(issues, structure_id=3) == []


def test_plan_issues_includes_islands_touching_the_plan():
    s = clean_campus()
    s.edges = [e for e in s.edges if e.id != 7]
    s.nodes.append(SnapNode(304, 3, 300, 300, "302", "room"))
    for k in range(40):                              # остров шире лимита node_ids
        s.nodes.append(SnapNode(2000 + k, 3, k, 0, None, "corridor"))
        s.edges.append(SnapEdge(301, 2000 + k, 1.0, 1.0, id=2000 + k))
    s.edges.append(SnapEdge(301, 304, 5.0, 1.0, id=99))
    s.objects.append(SnapObject(5, 3, "302", SQUARE, [304]))
    issues = run(s)
    assert [i.code for i in v.plan_issues(s, issues, 3)].count("object_unreachable") == 1
    assert not [i for i in v.plan_issues(s, issues, 1) if i.code == "object_unreachable"]
    s.plans[0].has_image = False
    assert [i.code for i in v.plan_issues(s, run(s), 1)] == ["plan_without_image"]


# ── CLI ────────────────────────────────────────────────────────────────────────

def test_cli_text_and_json(monkeypatch, capsys):
    import json
    from tools import validate_data

    s = clean_campus()
    s.objects[0].entry_node_ids = []
    s.plans[0].has_image = False
    issues = run(s)
    monkeypatch.setattr(validate_data, "build_report", lambda url, sev: (
        v.filter_issues(issues, severities=sev), v.summarize(v.filter_issues(issues, severities=sev))))
    assert validate_data.main([]) == 1                       # есть error -> код 1
    out = capsys.readouterr().out
    assert "object_without_entry" in out and "Как исправить" in out and "ошибок 1" in out
    assert validate_data.main(["--severity", "info", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"] == {"error": 0, "warning": 0, "info": 1} and data["issues"][0]["code"] == "plan_without_image"
    with pytest.raises(SystemExit):
        validate_data.main(["--severity", "fatal"])
