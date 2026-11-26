"""
Rust-ядро (navcore) и Python-эталон дают один и тот же маршрут из БД: те же шаги, тексты, расстояния, сегменты,
уличные пути. Сценарий — три структуры с GPS-выходами и уличными ссылками (фикстуры test_outdoor_pg).
Модуль navcore обязателен: он часть продукта (scripts/test_all.sh собирает его из ../navcore).
"""
import dataclasses
import itertools

import pytest

from app.services import routing, routing_rust
from tests.test_outdoor_pg import env, ors  # noqa: F401  (fixtures)
from tests.test_pg_integration import admin, make_db  # noqa: F401

pytestmark = pytest.mark.pg


def test_navcore_module_is_installed():
    assert routing_rust.navcore is not None, "модуль navcore не установлен (cd ../navcore/crates/navcore-py && maturin develop)"


def _both(Session, monkeypatch, **kw):
    out = {}
    for name in ("python", "rust"):
        monkeypatch.setenv("ROUTING_ENGINE", name)
        with Session() as db:
            try:
                out[name] = dataclasses.asdict(routing.compute_route(db, **kw))
            except ValueError as e:
                out[name] = f"ValueError: {e}"
    return out


def _same(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    assert abs(a["total_distance"] - b["total_distance"]) <= 0.05
    assert len(a["steps"]) == len(b["steps"])
    for x, y in zip(a["steps"], b["steps"]):
        assert abs(x.pop("distance_m") - y.pop("distance_m")) <= 0.05
        assert x == y
    a.pop("total_distance"), b.pop("total_distance"), a.pop("steps"), b.pop("steps")
    return a == b


@pytest.mark.parametrize("avoid", [False, True])
def test_engines_agree_on_every_pair(env, ors, monkeypatch, avoid):
    client, Session, ids = env
    client.post("/admin/outdoor-links/recompute", json={})
    keys = list(ids)
    pairs = [(a, b) for a, b in itertools.permutations(keys, 2)]
    for a, b in pairs:
        for kind in ("room", "exit"):
            got = _both(Session, monkeypatch, from_node_id=ids[a][kind], to_node_id=ids[b]["room"], avoid_stairs=avoid)
            assert _same(got["python"], got["rust"]), (a, b, kind, got)
        got = _both(Session, monkeypatch, from_object_id=ids[a]["obj"], to_object_id=ids[b]["obj"], avoid_stairs=avoid)
        assert _same(got["python"], got["rust"]), (a, b, got)
        assert got["rust"]["from_object_id"] == ids[a]["obj"] and got["rust"]["from_node_id"] is None


def test_engines_agree_on_errors(env, monkeypatch):
    _, Session, ids = env
    for kw in ({"from_node_id": 10**9, "to_node_id": ids["S1"]["room"]},
               {"from_object_id": 10**9, "to_object_id": ids["S1"]["obj"]},
               {"from_node_id": ids["S1"]["room"]}):
        got = _both(Session, monkeypatch, **kw)
        assert got["python"] == got["rust"] and isinstance(got["rust"], str)
    # объекты в разных структурах без уличной ссылки и без GPS-пути: путь есть по Haversine – ошибок нет
    got = _both(Session, monkeypatch, from_node_id=ids["S1"]["room"], to_node_id=ids["S3"]["room"])
    assert _same(got["python"], got["rust"])
