"""
Уличные переходы (outdoor_link): чистое ядро маршрутизатора и клиент ORS без сети и БД.
DB-сценарии (recompute, админ-API, сохранение графа, экспорт) — tests/test_outdoor_pg.py.
Сеть ORS подменена: любой реальный urlopen в этих тестах роняет тест.
"""
import json
import urllib.request

import pytest

from app.services import outdoor_paths as op
from app.services import routing
from tools import golden_support as gs
from tools.gen_routing_golden import Structure, ref

SECRET = "test-key-SECRET-0123456789"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("real network call in a unit test")
    monkeypatch.setattr(urllib.request, "urlopen", boom)


# ── роутер: ссылки вместо Haversine ──────────────────────────────────────────

PATH = [dict(lat=55.7650, lon=37.6850), dict(lat=55.7655, lon=37.6860), dict(lat=55.7660, lon=37.6870)]


def _exit_struct(sid, building, lat, lon, base):
    s = Structure(sid, f"Корпус {sid}", building)
    s.node(base + 1, 0, 0, 0, "room", "R")
    s.node(base + 2, 0, 100, 0, "exit", "Выход", lat=lat, lon=lon)
    s.edge(base + 1, base + 2, distance=10)
    s.obj(sid * 100 + 1, 0, "R", [base + 1])
    return s


def _world(links=(), same_building=False):
    a = _exit_struct(1, "Здание 1", 55.7650, 37.6850, 1000)
    b = _exit_struct(2, "Здание 1" if same_building else "Здание 2", 55.7660, 37.6870, 2000)
    for kw in links:
        for s in (a, b):
            s.link(1002, 2002, **kw)
    return [a.export(), b.export()]


def _route(exports, frm=101, to=201):
    return gs.route(exports, from_object=frm, to_object=to)


def _straight():
    return routing_straight(55.7650, 37.6850, 55.7660, 37.6870)


def routing_straight(lat1, lon1, lat2, lon2):
    return op.haversine_m(lat1, lon1, lat2, lon2)


def test_without_link_haversine_fallback_is_unchanged():
    r = _route(_world())
    assert r.total_distance == pytest.approx(20 + _straight(), abs=0.1)
    assert all(s.outdoor_path is None for s in r.steps)


def test_link_replaces_haversine():
    r = _route(_world([dict(distance_m=500.0, path=PATH)]))
    assert r.total_distance == 520.0


def test_manual_link_shorter_than_straight_line_is_used():
    assert _straight() > 120
    r = _route(_world([dict(distance_m=120.0)]))
    assert r.total_distance == 140.0


def test_blocked_link_removes_the_edge_and_does_not_fall_back():
    with pytest.raises(ValueError, match="No route"):
        _route(_world([dict(distance_m=100.0, blocked=True)]))


def test_same_building_keeps_the_indoor_preference_penalty():
    r = _route(_world([dict(distance_m=40.0)], same_building=True))
    assert r.total_distance == 20 + 40 + routing.SAME_BUILDING_OUTDOOR_PENALTY
    exit_step = next(s for s in r.steps if s.direction == "exit")
    assert exit_step.distance_m == 40.0   # реальная прогулка, без штрафа


def test_cross_building_has_no_penalty():
    assert _route(_world([dict(distance_m=40.0)])).total_distance == 60.0


def test_exit_step_carries_path_and_real_length():
    r = _route(_world([dict(distance_m=500.0, path=PATH)]))
    outdoor = [s for s in r.steps if s.outdoor_path]
    assert len(outdoor) == 1
    s = outdoor[0]
    assert s.outdoor_path == PATH and s.distance_m == 500.0
    assert s.instruction == "Выйдите на улицу через Выход (~500 м по улице)"


def test_route_starting_at_an_exit_node_also_carries_the_outdoor_path():
    # Типичный случай приложения: маршрут «от входа до аудитории» начинается прямо с выхода.
    r = gs.route(_world([dict(distance_m=500.0, path=PATH)]), from_node=1002, to_object=201)
    first = r.steps[0]
    assert first.outdoor_path == PATH
    assert first.distance_m == 500.0
    assert first.instruction == "Выйдите из Выход (~500 м по улице)"


def test_route_starting_at_an_exit_reports_real_length_without_penalty():
    r = gs.route(_world([dict(distance_m=40.0)], same_building=True), from_node=1002, to_object=201)
    assert r.steps[0].distance_m == 40.0


def test_reverse_direction_reverses_the_path():
    r = _route(_world([dict(distance_m=500.0, path=PATH)]), frm=201, to=101)
    s = next(s for s in r.steps if s.outdoor_path)
    assert s.outdoor_path == list(reversed(PATH))


def test_link_without_path_gives_no_outdoor_path_but_real_distance():
    r = _route(_world([dict(distance_m=120.0)]))
    s = next(s for s in r.steps if s.direction == "exit" and s.distance_m == 120.0)
    assert s.outdoor_path is None


def test_link_given_in_either_node_order_is_the_same_pair():
    ex = _world()
    for e in ex:
        e["outdoor_links"] = [dict(from_node_id=2002, to_node_id=1002, distance_m=77.0, blocked=False, path=None)]
    assert _route(ex).total_distance == 20 + 77.0


def test_build_graph_pure_signature_without_links_is_backward_compatible():
    nodes = [routing._Node(1, 1, 1, 0, 0, "a", "exit", "1", 1, "s", "b", lat=1.0, lon=1.0),
             routing._Node(2, 2, 2, 0, 0, "b", "exit", "1", 1, "s", "b2", lat=1.0, lon=1.001)]
    adj, _, costs, _ = routing.build_graph(nodes, [])
    assert (1, 2) in costs and adj[1][0][0] == 2


# ── клиент ORS ───────────────────────────────────────────────────────────────

def _ors_body(distance=812.4, duration=585.0, coords=((37.685, 55.765), (37.686, 55.7655), (37.687, 55.766))):
    return json.dumps({"features": [{
        "properties": {"summary": {"distance": distance, "duration": duration}},
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
    }]}).encode()


class FakeHttp:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, json.loads(body), timeout))
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return r


def _client(http, **kw):
    sleeps = []
    c = op.OrsClient(SECRET, base_url="https://ors.test", http_post=http, sleep=sleeps.append,
                     min_interval_s=kw.pop("min_interval_s", 0), **kw)
    return c, sleeps


def test_compute_pair_parses_geojson_and_swaps_to_lat_lon():
    http = FakeHttp(op.HttpResponse(200, _ors_body()))
    c, _ = _client(http)
    res = c.route((55.765, 37.685), (55.766, 37.687))
    assert res.distance_m == 812.4 and res.duration_s == 585.0
    assert res.path[0] == {"lat": 55.765, "lon": 37.685} and len(res.path) == 3
    url, headers, body, timeout = http.calls[0]
    assert url == "https://ors.test/v2/directions/foot-walking/geojson"
    assert body["coordinates"] == [[37.685, 55.765], [37.687, 55.766]]   # [lon, lat]
    assert timeout > 0


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(op.settings, "ors_api_key", "")
    with pytest.raises(op.OrsNotConfigured, match="ORS_API_KEY не задан"):
        op.OrsClient()


def test_429_and_5xx_are_retried_with_delay_then_succeed():
    http = FakeHttp(op.HttpResponse(429, b"slow down", 7.0), op.HttpResponse(503, b""), op.HttpResponse(200, _ors_body()))
    c, sleeps = _client(http)
    assert c.route((1, 1), (2, 2)).distance_m == 812.4
    assert len(http.calls) == 3
    assert sleeps[0] == 7.0 and sleeps[1] > 0   # Retry-After, затем backoff


def test_gives_up_after_retries_and_network_errors_are_masked():
    http = FakeHttp(TimeoutError(f"timed out {SECRET}"))
    c, sleeps = _client(http, retries=2)
    with pytest.raises(op.OrsError) as e:
        c.route((1, 1), (2, 2))
    assert len(http.calls) == 3 and len(sleeps) == 2
    assert SECRET not in str(e.value)


def test_4xx_is_not_retried_and_key_is_scrubbed_from_error():
    http = FakeHttp(op.HttpResponse(403, f"Access denied for {SECRET}".encode()))
    c, _ = _client(http)
    with pytest.raises(op.OrsError) as e:
        c.route((1, 1), (2, 2))
    assert len(http.calls) == 1
    assert "HTTP 403" in str(e.value) and SECRET not in str(e.value)


def test_client_repr_does_not_contain_the_key():
    c, _ = _client(FakeHttp(op.HttpResponse(200, _ors_body())))
    assert SECRET not in repr(c)


def test_throttle_spaces_requests_by_min_interval():
    now = [0.0]
    sleeps = []
    def sleep(s):
        sleeps.append(s)
        now[0] += s
    http = FakeHttp(op.HttpResponse(200, _ors_body()))
    c = op.OrsClient(SECRET, http_post=http, sleep=sleep, clock=lambda: now[0], min_interval_s=2.0)
    for _ in range(3):
        c.route((1, 1), (2, 2))
    assert sleeps == [2.0, 2.0]
    assert op.DEFAULT_MIN_INTERVAL_S * op.MAX_REQUESTS_PER_MINUTE == 60.0


def test_garbage_response_is_an_error():
    c, _ = _client(FakeHttp(op.HttpResponse(200, b'{"features": []}')))
    with pytest.raises(op.OrsError, match="неожиданный ответ"):
        c.route((1, 1), (2, 2))


# ── подбор узлов при пересоздании (save_plan_graph) ──────────────────────────

def _saved(own_keys, **kw):
    return op.SavedLink(from_node_id=min(own_keys), to_node_id=999, distance_m=10.0, duration_s=None,
                        path=None, source="ors", blocked=False, own_keys=own_keys)


def test_match_prefers_same_name_nearby_and_uses_each_new_node_once():
    saved = [_saved({1: ("Выход А", 55.0, 37.0)}), _saved({2: ("Выход Б", 55.0001, 37.0)})]
    new = [(10, "Выход А", 55.0, 37.0), (11, "Выход Б", 55.0001, 37.0)]
    assert op.match_new_nodes(saved, new) == {1: 10, 2: 11}


def test_match_renamed_exit_at_same_place_and_drops_far_ones():
    saved = [_saved({1: ("Старое", 55.0, 37.0)}), _saved({2: ("Дальний", 56.0, 37.0)})]
    new = [(10, "Новое", 55.0, 37.0), (11, "Дальний", 56.1, 37.0)]
    assert op.match_new_nodes(saved, new) == {1: 10}


# ── классы выходов: чистое ядро ──────────────────────────────────────────────

def _zone_world(za, zb, links=(), gps=True):
    a = _exit_struct(1, "Здание 1", 55.7650 if gps else None, 37.6850 if gps else None, 1000)
    b = _exit_struct(2, "Здание 2", 55.7660 if gps else None, 37.6870 if gps else None, 2000)
    a.nodes[1]["exit_zone"], b.nodes[1]["exit_zone"] = za, zb
    for kw in links:
        for s in (a, b):
            s.link(1002, 2002, **kw)
    return [a.export(), b.export()]


def test_nodes_without_exit_zone_behave_as_outside():
    assert _route(_world()).total_distance == pytest.approx(20 + _straight(), abs=0.1)


def test_cross_class_pair_has_no_edge_and_no_fallback_even_with_a_link():
    for links in ((), (dict(distance_m=10.0),)):
        with pytest.raises(ValueError, match="No route"):
            _route(_zone_world("inside", "outside", links))


def test_inside_pair_uses_manual_link_without_gps_and_falls_back_with_gps():
    assert _route(_zone_world("inside", "inside", [dict(distance_m=35.0)], gps=False)).total_distance == 55.0
    assert _route(_zone_world("inside", "inside", gps=True)).total_distance == pytest.approx(20 + _straight(), abs=0.1)
    with pytest.raises(ValueError, match="No route"):
        _route(_zone_world("inside", "inside", gps=False))


def test_inside_blocked_link_removes_the_edge():
    with pytest.raises(ValueError, match="No route"):
        _route(_zone_world("inside", "inside", [dict(distance_m=35.0, blocked=True)]))
