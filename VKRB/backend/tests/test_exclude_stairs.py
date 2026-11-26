import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api import mobile
from app.schemas.mobile import RouteRequest
from tools import golden_support as gs


@pytest.mark.parametrize("name", ["avoid_stairs_only_stairs_available", "avoid_stairs_uses_elevator"])
def test_strict_mode_does_not_change_subsequent_routes(name):
    case = json.loads((Path(__file__).parent / "golden" / "cases" / f"{name}.json").read_text())
    (adj, nodes, costs, waypoints), meta, entries = gs.build(case["exports"])
    from app.services.routing import _compute_route_on_graph

    kwargs = dict(avoid_stairs=False, plan_meta_fn=lambda ids: {i: meta[i] for i in ids})
    args = (adj, nodes, costs, waypoints, entries[101], entries[102])
    before = _compute_route_on_graph(*args, **kwargs)
    try:
        strict = _compute_route_on_graph(*args, exclude_stairs=True, **kwargs)
    except ValueError:
        assert name == "avoid_stairs_only_stairs_available"
    else:
        assert all(step.node_type != "stairs" for step in strict.steps)
    assert _compute_route_on_graph(*args, **kwargs) == before


def test_public_route_forwards_strict_restriction(monkeypatch):
    received = {}

    def compute(db, **kwargs):
        received.update(kwargs)
        raise ValueError("No route found between the two objects")

    monkeypatch.setattr(mobile, "compute_route", compute)
    with pytest.raises(HTTPException) as exc:
        mobile.build_route(RouteRequest(from_node_id=1, to_node_id=2, exclude_stairs=True), db=None, user=None)
    assert received["exclude_stairs"] is True
    assert received["avoid_stairs"] is False
    assert exc.value.status_code == 400


def test_old_native_binding_cannot_silently_ignore_strict_mode(monkeypatch):
    from types import SimpleNamespace
    from app.services import routing, routing_rust

    sentinel = object()
    received = {}
    monkeypatch.setenv("ROUTING_ENGINE", "rust")
    monkeypatch.setattr(routing_rust, "navcore", SimpleNamespace(ENGINE_VERSION=1))
    monkeypatch.setattr(routing, "_resolve_endpoints", lambda *a: [1])
    monkeypatch.setattr(routing, "_load_outdoor_links", lambda db: [])
    monkeypatch.setattr(routing, "_load_graph", lambda *a: ({}, {}, {}, {}))

    def python_compute(*args, **kwargs):
        received.update(kwargs)
        return sentinel

    monkeypatch.setattr(routing, "_compute_route_on_graph", python_compute)
    assert routing.compute_route(None, from_node_id=1, to_node_id=2, exclude_stairs=True) is sentinel
    assert received["exclude_stairs"] is True


@pytest.mark.parametrize("user_preference,hint,expected", [
    (None, True, True), (None, False, False), (None, None, False),
    (True, False, False), (False, True, True), (True, None, True), (False, None, False),
])
def test_explicit_route_mode_wins_and_legacy_clients_use_profile(monkeypatch, user_preference, hint, expected):
    from types import SimpleNamespace
    received = {}

    def compute(db, **kwargs):
        received.update(kwargs)
        raise ValueError("No route found between the two objects")

    monkeypatch.setattr(mobile, "compute_route", compute)
    user = None if user_preference is None else SimpleNamespace(avoid_stairs=user_preference)
    with pytest.raises(HTTPException):
        mobile.build_route(RouteRequest(from_node_id=1, to_node_id=2, avoid_stairs=hint), db=None, user=user)
    assert received["avoid_stairs"] is expected
