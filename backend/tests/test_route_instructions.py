"""
Тексты и иконки шагов маршрута (routing._build_steps) на ручных графах: старт/финиш на выходе, уличные
участки, лестницы/лифты (старт, транзит, «просто на пути»). Без БД; зеркало — OfflineRouteInstructionTests.
"""
from app.services import routing
from app.services.routing import _Node, _build_steps


def node(i, plan, ntype, name=None, floor="1 этаж", x=0.0, y=0.0, shaft=None, level=None):
    return _Node(
        id=i, plan_id=plan, floor_id=plan, x=x, y=y, name=name, node_type=ntype, floor_name=floor,
        floor_sort_order=plan, structure_name=f"Строение {plan}", building_name="Здание",
        shaft_id=shaft, floor_level=level,
    )


def steps(nodes_list, costs=None, outdoor=None):
    nodes = {n.id: n for n in nodes_list}
    path = [n.id for n in nodes_list]
    edge_costs = {}
    for a, b in zip(path, path[1:]):
        edge_costs[(min(a, b), max(a, b))] = (costs or {}).get((a, b), 10.0)
    return _build_steps(path, nodes, edge_costs, outdoor)


def texts(result):
    return [s.instruction for s in result]


def test_start_on_exit_going_inside_says_enter_not_leave():
    r = steps([node(1, 1, "exit", "Вход Север"), node(2, 1, "corridor", x=10), node(3, 1, "room", "101", x=20)])
    assert r[0].instruction == "Войдите в здание через Вход Север"


def test_start_on_exit_without_name():
    r = steps([node(1, 1, "exit"), node(2, 1, "room", "101", x=10)])
    assert r[0].instruction == "Войдите в здание"


def test_start_on_exit_continuing_by_street_walks_to_next_exit():
    r = steps([node(1, 1, "exit", "Вход Юг"), node(2, 2, "exit", "Выход-А"), node(3, 2, "room", "10", x=10)],
              outdoor={(1, 2): (155.8, [{"lat": 1.0, "lon": 2.0}])})
    assert r[0].instruction == "Идите по улице до «Выход-А» (~156 м)"
    assert r[0].distance_m == 155.8 and r[0].outdoor_path
    assert r[1].instruction == "Войдите в здание через Выход-А"


def test_start_in_room_is_unchanged():
    r = steps([node(1, 1, "room", "101"), node(2, 1, "corridor", x=10), node(3, 1, "room", "102", x=20)])
    assert r[0].instruction == "Выйдите из 101"


def test_mid_route_exit_leaving_the_building():
    r = steps([node(1, 1, "room", "101"), node(2, 1, "exit", "Выход", x=10), node(3, 2, "exit", "Вход", x=20),
               node(4, 2, "room", "5", x=30)])
    assert texts(r) == ["Выйдите из 101", "Выйдите на улицу через Выход", "Войдите в здание через Вход", "Войдите в 5"]


def test_walking_past_an_intermediate_exit_does_not_say_enter():
    r = steps([node(1, 1, "room", "1"), node(2, 1, "exit", "А", x=1), node(3, 2, "exit", "Б", x=2),
               node(4, 3, "exit", "В", x=3), node(5, 3, "room", "9", x=4)])
    assert r[2].instruction == "Продолжайте по улице мимо «Б»"
    assert r[3].instruction == "Войдите в здание через В"


def test_exit_used_as_a_vestibule_is_not_an_exit_to_the_street():
    r = steps([node(1, 1, "room", "1"), node(2, 1, "exit", "Тамбур", x=1), node(3, 1, "room", "2", x=2),
               node(4, 1, "room", "3", x=3)])
    assert r[1].instruction == "Пройдите через Тамбур" and r[1].direction == "straight"


def test_finish_on_exit_from_inside_and_via_street():
    inside = steps([node(1, 1, "room", "1"), node(2, 1, "corridor", x=5), node(3, 1, "exit", "Выход", x=9)])
    assert inside[-1].instruction == "Выйдите на улицу через Выход"
    street = steps([node(1, 1, "exit", "А"), node(2, 2, "exit", "Б", x=5)])
    assert street[-1].instruction == "Вы у цели: Б"


def test_finish_on_non_room_is_not_enter():
    r = steps([node(1, 1, "room", "1"), node(2, 1, "corridor", x=5), node(3, 1, "stairs", "С1", x=9)])
    assert r[-1].instruction == "Вы у цели: С1"
    r = steps([node(1, 1, "room", "1"), node(2, 1, "room", "2", x=5)])
    assert r[-1].instruction == "Войдите в 2"


def test_start_on_stairs_going_up_keeps_the_climb_step():
    r = steps([node(1, 1, "stairs", "С1", shaft=1, level=1), node(2, 2, "stairs", "С1", floor="2 этаж", shaft=1, level=2),
               node(3, 2, "room", "201", floor="2 этаж", x=5)])
    assert texts(r) == ["Поднимитесь по лестнице на 2 этаж", "Выйдите из лестничной клетки", "Войдите в 201"]
    assert r[0].direction == "stairs_up"


def test_start_on_elevator_going_down():
    r = steps([node(1, 2, "elevator", "Л", floor="2 этаж", shaft=5, level=2),
               node(2, 1, "elevator", "Л", shaft=5, level=1), node(3, 1, "room", "1", x=5)])
    assert r[0].instruction == "Спуститесь на лифте на 1 этаж" and r[0].direction == "elevator_down"


def test_multi_floor_chain_is_one_climb_to_the_final_floor():
    chain = [node(1, 1, "stairs", "С1", shaft=1, level=1), node(2, 2, "stairs", "С1", floor="2 этаж", shaft=1, level=2),
             node(3, 3, "stairs", "С1", floor="3 этаж", shaft=1, level=3)]
    r = steps([node(0, 1, "room", "1")] + chain + [node(4, 3, "room", "301", floor="3 этаж", x=5)])
    assert texts(r) == ["Выйдите из 1", "Поднимитесь по лестнице на 3 этаж", "Выйдите из лестничной клетки", "Войдите в 301"]
    assert r[1].distance_m == 20.0   # сумма рёбер цепочки, а не только первого


def test_stairs_lying_on_the_floor_path_are_not_a_climb():
    r = steps([node(1, 1, "room", "1"), node(2, 1, "stairs", "С1", x=3), node(3, 1, "room", "2", x=6)])
    assert r[1].instruction == "Пройдите через лестничную клетку С1" and r[1].direction == "straight"


def test_missing_floor_name_leaves_no_dangling_preposition():
    r = steps([node(1, 1, "stairs", "С1", floor="", shaft=1, level=1), node(2, 2, "stairs", "С1", floor="", shaft=1, level=2),
               node(3, 2, "room", "2", floor="", x=5)])
    assert r[0].instruction == "Поднимитесь по лестнице"
