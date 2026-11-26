import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Lock
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.deps import get_routing_db
from app.services import routing_rust as rust


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'routing.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE structure (id INTEGER PRIMARY KEY, content_revision INTEGER NOT NULL)"))
        connection.execute(text("INSERT INTO structure VALUES (1, 0)"))
    builds = []
    exports = []
    lock = Lock()

    def build(db, *, include_photo_urls=True):
        assert include_photo_urls is False
        exports.append(rust._revision(db))
        return [{"revision": exports[-1]}]

    def native(data):
        with lock:
            result = SimpleNamespace(data=json.loads(data))
            builds.append(result)
            return result

    monkeypatch.setattr(rust, "navcore", SimpleNamespace(Engine=native))
    monkeypatch.setattr(rust, "build_exports", build)
    rust.clear_graph_cache()
    yield engine, builds, exports
    rust.clear_graph_cache()
    engine.dispose()


@contextmanager
def reader(engine):
    with Session(engine) as db:
        dependency = get_routing_db(db)
        try:
            yield next(dependency)
        finally:
            dependency.close()


def load(engine):
    with reader(engine) as db:
        assert db.info["routing_snapshot"]
        return rust.cached_engine(db)


def test_reuses_graph_until_content_changes(world):
    engine, builds, exports = world
    first = load(engine)
    assert load(engine) is first
    assert len(builds) == len(exports) == 1
    with engine.begin() as connection:
        connection.execute(text("UPDATE structure SET content_revision = content_revision + 1 WHERE id = 1"))
    second = load(engine)
    assert second is not first
    assert load(engine) is second
    assert len(builds) == 2


def test_structure_creation_and_deletion_invalidate_graph(world):
    engine, builds, _ = world
    first = load(engine)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO structure VALUES (2, 0)"))
    second = load(engine)
    assert second is not first
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM structure WHERE id = 2"))
    assert load(engine) is not second
    assert len(builds) == 3


def test_concurrent_requests_build_one_graph(world):
    engine, builds, _ = world
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: load(engine), range(16)))
    assert all(result is results[0] for result in results)
    assert len(builds) == 1


def test_databases_with_identical_revisions_do_not_share_graph(world, tmp_path):
    engine, builds, _ = world
    other = create_engine(f"sqlite:///{tmp_path / 'other.db'}")
    try:
        with other.begin() as connection:
            connection.execute(text("CREATE TABLE structure (id INTEGER PRIMARY KEY, content_revision INTEGER NOT NULL)"))
            connection.execute(text("INSERT INTO structure VALUES (1, 0)"))
        assert load(engine) is not load(other)
        assert len(builds) == 2
    finally:
        other.dispose()


def test_failed_rebuild_does_not_return_stale_graph(world, monkeypatch):
    engine, _, _ = world
    load(engine)
    with engine.begin() as connection:
        connection.execute(text("UPDATE structure SET content_revision = 1"))
    with monkeypatch.context() as patch:
        def broken(*a, **kw):
            raise RuntimeError("storage unavailable")
        patch.setattr(rust, "build_exports", broken)
        with pytest.raises(RuntimeError, match="storage unavailable"):
            load(engine)
    assert load(engine).data == [{"revision": [[1, 1]]}]


def test_preexisting_transaction_is_not_marked_as_cacheable(world):
    engine, _, _ = world
    with Session(engine) as db:
        db.execute(text("UPDATE structure SET content_revision = 99"))
        dependency = get_routing_db(db)
        assert next(dependency) is db
        assert not db.info.get("routing_snapshot", False)
        dependency.close()
        db.rollback()
    assert load(engine).data == [{"revision": [[1, 0]]}]


def test_cached_route_refreshes_image_links_each_time(monkeypatch):
    from app.services import routing
    graph = SimpleNamespace(route=lambda query: json.dumps({
        "total_distance": 0, "steps": [], "segments": [{
            "plan_id": 7, "floor_id": 1, "floor_name": "1", "plan_photo_url": None,
            "image_pixel_width": 10, "image_pixel_height": 10, "polyline": [], "real_width": 1,
        }],
    }))
    monkeypatch.setattr(rust, "cached_engine", lambda db: graph)
    links = iter(["https://images.example/first", "https://images.example/second"])
    monkeypatch.setattr(routing, "_plan_meta", lambda db, ids: {7: SimpleNamespace(photo_url=next(links))})
    db = SimpleNamespace(info={"routing_snapshot": True})
    first = rust.compute(db, [1], [1], False, None, None, 1, 1, cache_graph=True)
    second = rust.compute(db, [1], [1], False, None, None, 1, 1, cache_graph=True)
    assert first.segments[0].plan_photo_url.endswith("first")
    assert second.segments[0].plan_photo_url.endswith("second")


def test_http_dependency_configures_one_shared_snapshot(world, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import mobile
    from app.api.deps import get_db
    from app.services.routing import RouteData

    engine, _, _ = world
    sessions = []
    request_app = FastAPI()
    request_app.include_router(mobile.router)

    def database():
        with Session(engine) as db:
            sessions.append(db)
            yield db

    def compute(db, **kwargs):
        assert db is sessions[0]
        assert db.info["routing_snapshot"]
        assert kwargs["cache_graph"] is True
        return RouteData(from_object_id=None, to_object_id=None, from_node_id=1, to_node_id=2,
                         total_distance=0, steps=[], segments=[])

    request_app.dependency_overrides[get_db] = database
    monkeypatch.setattr(mobile, "compute_route", compute)
    with TestClient(request_app) as client:
        response = client.post("/mobile/route", json={"from_node_id": 1, "to_node_id": 2})
    assert response.status_code == 200
    assert len(sessions) == 1
    assert not sessions[0].info.get("routing_snapshot", False)


def test_http_routes_use_real_native_graph_and_rebuild_after_committed_edit(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import JSON, MetaData
    from sqlalchemy.dialects.postgresql import JSONB
    from app.api import mobile
    from app.api.deps import get_db
    from app.db.base import Base
    from app.models import Building, Campus, Floor, NavEdge, NavNode, Plan, Structure
    from app.services.structure_revision import bump_structure_revision

    if rust.navcore is None:
        pytest.skip("native module is not installed")
    engine = create_engine(f"sqlite:///{tmp_path / 'native.db'}")
    # Test-only SQLite schema: copy metadata instead of changing the product's PostgreSQL types.
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        clone = table.to_metadata(metadata)
        for column in clone.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
    metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Campus(id=1, name="C"), Building(id=1, campus_id=1, name="B"),
                    Structure(id=1, building_id=1, name="S"), Floor(id=1, structure_id=1, name="1"),
                    Plan(id=1, floor_id=1, real_width=20, real_height=10, resolution=1),
                    *[NavNode(id=i, plan_id=1, x=(i - 1) * 10, y=0, node_type="corridor") for i in [1, 2, 3]],
                    NavEdge(id=1, from_node_id=1, to_node_id=2, distance=10, weight=1),
                    NavEdge(id=2, from_node_id=2, to_node_id=3, distance=10, weight=1)])
        db.commit()
    original = rust.build_exports
    builds = []

    def build(*args, **kwargs):
        builds.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(rust, "build_exports", build)
    monkeypatch.setenv("ROUTING_ENGINE", "rust")
    request_app = FastAPI()
    request_app.include_router(mobile.router)

    def database():
        with Session(engine) as db:
            yield db

    request_app.dependency_overrides[get_db] = database
    rust.clear_graph_cache()
    try:
        with TestClient(request_app) as client:
            for _ in range(2):
                response = client.post("/mobile/route", json={"from_node_id": 1, "to_node_id": 3})
                assert response.status_code == 200, response.text
                assert response.json()["total_distance"] == 20
            assert len(builds) == 1
            with Session(engine) as db:
                db.get(NavEdge, 1).distance = 30
                bump_structure_revision(db, 1)
                db.commit()
            response = client.post("/mobile/route", json={"from_node_id": 1, "to_node_id": 3})
            assert response.status_code == 200, response.text
            assert response.json()["total_distance"] == 40
            assert len(builds) == 2
    finally:
        rust.clear_graph_cache()
        engine.dispose()
