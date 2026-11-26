from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import JSON, MetaData, create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.admin.location_deletion import DeleteLocationIn, delete_location, router
from app.api.deps import get_current_admin, get_current_user, get_db
from app.db.base import Base
from app.models import (Building, Campus, Floor, NavEdge, NavNode, Object, ObjectEntryNode, ObjectType,
                        OutdoorLink, Plan, Shaft, Structure)
from app.services import location_deletion as deletion


@pytest.fixture
def database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'delete.db'}")

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        clone = table.to_metadata(metadata)
        for column in clone.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
    metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Campus(id=1, name="Target", minio_object_key="campus.png"), Campus(id=2, name="Keep")])
        db.flush()
        db.add_all([Building(id=10, campus_id=1, name="Target building", minio_object_key="shared.png"),
                    Building(id=20, campus_id=2, name="Keep building", minio_object_key="shared.png")])
        db.flush()
        db.add_all([Structure(id=100, building_id=10, name="Target structure", minio_object_key="structure.png"),
                    Structure(id=200, building_id=20, name="Keep structure")])
        db.flush()
        db.add_all([Floor(id=1000, structure_id=100, name="Target floor"), Floor(id=2000, structure_id=200, name="Keep floor"),
                    Shaft(id=1, structure_id=100, name="Stairs", kind="stairs"), ObjectType(id=1, name="Room")])
        db.flush()
        db.add_all([Plan(id=10000, floor_id=1000, minio_object_key="plan.png"), Plan(id=20000, floor_id=2000)])
        db.flush()
        db.add_all([NavNode(id=1, plan_id=10000, x=0, y=0, node_type="room"),
                    NavNode(id=2, plan_id=10000, x=1, y=0, node_type="exit"),
                    NavNode(id=3, plan_id=20000, x=2, y=0, node_type="exit"),
                    NavNode(id=4, plan_id=20000, x=3, y=0, node_type="stairs", shaft_id=1)])
        db.flush()
        db.add_all([Object(id=10, plan_id=10000, object_type_id=1, name="Target room", nav_node_id=1),
                    Object(id=20, plan_id=20000, object_type_id=1, name="Keep room", nav_node_id=2),
                    NavEdge(id=1, from_node_id=1, to_node_id=2, distance=1),
                    NavEdge(id=2, from_node_id=2, to_node_id=3, distance=1),
                    OutdoorLink(id=1, from_node_id=2, to_node_id=3, distance_m=10, source="manual", blocked=False)])
        db.flush()
        db.add_all([ObjectEntryNode(id=1, object_id=10, nav_node_id=1), ObjectEntryNode(id=2, object_id=20, nav_node_id=2)])
        db.commit()
    yield engine
    engine.dispose()


@pytest.mark.parametrize("kind,target", [("campus", 1), ("building", 10), ("structure", 100), ("floor", 1000)])
def test_deletes_populated_branch_and_preserves_neighbours(database, kind, target):
    with Session(database) as db:
        preview = deletion.load_scope(db, kind, target).preview()
        assert preview["counts"]["plans"] == 1
        assert preview["counts"]["objects"] == 1
        assert preview["counts"]["edges"] == 2
        assert preview["counts"]["outdoor_links"] == 1
        assert preview["external_objects"] == 1
        deletion.delete_scope(db, kind, target, preview["confirmation_token"])
    with Session(database) as db:
        assert db.get(Plan, 10000) is None
        assert db.get(Object, 10) is None
        assert db.get(NavNode, 1) is None
        assert db.get(NavEdge, 2) is None
        assert db.get(OutdoorLink, 1) is None
        assert db.get(ObjectEntryNode, 2) is None
        assert db.get(Plan, 20000) is not None
        assert db.get(Object, 20).nav_node_id is None
        assert db.get(Structure, 200).content_revision > 0
        assert db.get(NavNode, 4).shaft_id == (1 if kind == "floor" else None)
        if kind == "floor":
            assert db.get(Structure, 100).content_revision > 0


def test_preview_does_not_mutate_data(database):
    with Session(database) as db:
        preview = deletion.load_scope(db, "campus", 1).preview()
        assert preview["counts"]["buildings"] == 1
        assert preview["counts"]["structures"] == 1
        assert db.get(Campus, 1) is not None
        assert db.get(Structure, 100).content_revision == 0


@pytest.mark.parametrize("change", ["rename", "graph", "child"])
def test_changed_content_requires_new_confirmation(database, change):
    with Session(database) as db:
        old = deletion.load_scope(db, "campus", 1).preview()["confirmation_token"]
    with Session(database) as db:
        if change == "rename":
            db.get(Campus, 1).name = "Renamed"
        elif change == "graph":
            db.get(NavNode, 1).x = 99  # even same-count/raw changes are detected
        else:
            db.add(Floor(id=1001, structure_id=100, name="New floor"))
        db.commit()
    with Session(database) as db:
        with pytest.raises(HTTPException) as error:
            delete_location("campus", 1, DeleteLocationIn(confirmation_token=old), BackgroundTasks(), db)
        assert error.value.status_code == 409
        assert error.value.detail["code"] == "deletion_changed"
        assert db.get(Campus, 1) is not None
        assert db.get(Object, 10) is not None


def test_failed_transaction_restores_rooms_and_does_not_schedule_storage_cleanup(database, monkeypatch):
    with Session(database) as db:
        token = deletion.load_scope(db, "floor", 1000).preview()["confirmation_token"]
        tasks = BackgroundTasks()
        monkeypatch.setattr(db, "commit", Mock(side_effect=IntegrityError("delete", {}, Exception("constraint"))))
        with pytest.raises(HTTPException) as error:
            delete_location("floor", 1000, DeleteLocationIn(confirmation_token=token), tasks, db)
        assert error.value.status_code == 409
        assert not tasks.tasks
    with Session(database) as db:
        assert db.get(Floor, 1000) is not None
        assert db.get(Object, 10) is not None
        assert db.get(ObjectEntryNode, 1) is not None
        assert db.get(Structure, 200).content_revision == 0


def test_storage_cleanup_happens_after_commit_and_preserves_shared_keys(database, monkeypatch):
    remove = Mock()
    monkeypatch.setattr(deletion, "delete_object", remove)
    with Session(database) as db:
        token = deletion.load_scope(db, "campus", 1).preview()["confirmation_token"]
        tasks = BackgroundTasks()
        response = delete_location("campus", 1, DeleteLocationIn(confirmation_token=token), tasks, db)
        assert response.status_code == 204
        remove.assert_not_called()
        assert len(tasks.tasks) == 1
    with Session(database) as db:
        assert db.get(Campus, 1) is None
    task = tasks.tasks[0]
    task.func(*task.args, **task.kwargs)
    assert {call.args[0] for call in remove.call_args_list} == {"campus.png", "structure.png", "plan.png"}


@pytest.fixture
def client(database, monkeypatch):
    monkeypatch.setattr(deletion, "delete_object", Mock())
    app = FastAPI()
    app.include_router(router)

    def session():
        with Session(database) as db:
            yield db

    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_admin] = lambda: SimpleNamespace(is_admin=True)
    with TestClient(app) as client:
        yield client


def test_http_requires_confirmation_token_and_returns_empty_204(client):
    preview = client.get("/admin/locations/floor/1000/deletion-preview")
    assert preview.status_code == 200
    assert client.delete("/admin/locations/floor/1000").status_code == 422
    response = client.request("DELETE", "/admin/locations/floor/1000",
                              json={"confirmation_token": preview.json()["confirmation_token"]})
    assert response.status_code == 204
    assert response.content == b""
    assert client.get("/admin/locations/floor/1000/deletion-preview").status_code == 404


@pytest.mark.parametrize("non_admin,expected", [(False, 401), (True, 403)])
def test_preview_and_deletion_require_admin(client, non_admin, expected):
    client.app.dependency_overrides.pop(get_current_admin)
    if non_admin:
        client.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(is_admin=False)
    assert client.get("/admin/locations/campus/1/deletion-preview").status_code == expected
    assert client.request("DELETE", "/admin/locations/campus/1", json={"confirmation_token": "0" * 64}).status_code == expected
