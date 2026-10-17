"""
Integration tests on a THROWAWAY PostgreSQL (never the live database).

Environment (all optional, defaults suit the one-off container from backend/README.md):
  VKRB_TEST_PG_ADMIN_URL  server URL with rights to create databases,
                          default postgresql+psycopg2://postgres:postgres@localhost:55432/postgres
  VKRB_TEST_BACKUP        plain-SQL pg_dump (optionally .gz) of the live DB, read only,
                          default ~/backups/vkrb/vkrb_20261016_182444.sql.gz
Requires the `psql` binary. Every test is skipped when PostgreSQL, the dump or psql is missing.
Each run creates its own databases (vkrb_it_*) and drops them at the end.
"""
import copy
import gzip
import os
import random
import shutil
import subprocess
import uuid
from collections import Counter
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.migrate import _alembic_config, run_migrations
from app.services import routing
import app.models  # noqa: F401

import importlib.util

pytestmark = pytest.mark.pg

ADMIN_URL = os.getenv("VKRB_TEST_PG_ADMIN_URL", "postgresql+psycopg2://postgres:postgres@localhost:55432/postgres")
# Дамп ДО миграций (без шахт и Alembic): тесты проверяют именно обновление старой базы, поэтому свежий дамп не годится.
# Копия лежит вне каталога ротации ~/backups/vkrb (там дампы старше 14 дней удаляются).
BACKUP = Path(os.getenv("VKRB_TEST_BACKUP", "~/backups/vkrb-fixtures/premigration_20261016.sql.gz")).expanduser()
BACKEND = Path(__file__).resolve().parent.parent


def _db_url(name: str) -> str:
    return str(make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False))


@pytest.fixture(scope="module")
def admin():
    eng = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("throwaway PostgreSQL is not reachable")
    if not BACKUP.exists():
        pytest.skip(f"backup dump not found: {BACKUP}")
    if not shutil.which("psql"):
        pytest.skip("psql binary not found")
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def make_db(admin):
    created: list[str] = []

    def factory(template: str | None = None) -> str:
        name = f"vkrb_it_{uuid.uuid4().hex[:8]}"
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"' + (f' TEMPLATE "{template}"' if template else "")))
        created.append(name)
        return name

    yield factory
    with admin.connect() as c:
        for name in created:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _restore(db_name: str) -> None:
    opener = gzip.open if BACKUP.suffix == ".gz" else open
    with opener(BACKUP, "rb") as fh:
        dump = fh.read()
    url = make_url(_db_url(db_name))
    env = {**os.environ, "PGPASSWORD": url.password or ""}
    proc = subprocess.run(
        ["psql", "-q", "-v", "ON_ERROR_STOP=1", "-h", url.host, "-p", str(url.port), "-U", url.username, "-d", db_name],
        input=dump, env=env, capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr.decode()[-2000:]


def _counts(engine) -> dict[str, int]:
    with engine.connect() as c:
        tables = [t for t in inspect(c).get_table_names() if t != "alembic_version"]
        return {t: c.execute(text(f'SELECT count(*) FROM "{t}"')).scalar() for t in sorted(tables)}


def _model_diff(engine):
    with engine.connect() as c:
        return compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)


@pytest.fixture(scope="module")
def legacy(make_db):
    """The restored backup, snapshot taken BEFORE any migration."""
    name = make_db()
    _restore(name)
    eng = create_engine(_db_url(name))
    with eng.connect() as c:
        snap = {
            "counts": _counts(eng),
            "has_content_revision": c.execute(text(
                "SELECT count(*) FROM information_schema.columns WHERE table_name='structure' AND column_name='content_revision'"
            )).scalar() == 1,
            "groups_by_structure_id": c.execute(text("""
                SELECT count(*) FROM (SELECT DISTINCT f.structure_id, n.node_type, n.name FROM nav_node n
                JOIN plan p ON p.id=n.plan_id JOIN floor f ON f.id=p.floor_id
                WHERE n.node_type IN ('stairs','elevator') AND n.name IS NOT NULL AND n.name <> '') g""")).scalar(),
            "groups_by_structure_name": c.execute(text("""
                SELECT count(*) FROM (SELECT DISTINCT s.name sname, n.node_type, n.name FROM nav_node n
                JOIN plan p ON p.id=n.plan_id JOIN floor f ON f.id=p.floor_id JOIN structure s ON s.id=f.structure_id
                WHERE n.node_type IN ('stairs','elevator') AND n.name IS NOT NULL AND n.name <> '') g""")).scalar(),
            "floors": c.execute(text("SELECT id, name FROM floor ORDER BY id")).all(),
        }
    snap["engine"], snap["name"] = eng, name
    yield snap
    eng.dispose()


@pytest.fixture(scope="module")
def migrated(legacy):
    legacy["action"] = run_migrations(legacy["engine"], attempts=2, delay=0.1)
    return legacy


# ── Alembic: baseline stamp, idempotency, schema equals models ───────────────

def test_backup_predates_content_revision_or_has_it(legacy):
    # The reconcile step in run_migrations must cope with both shapes of the live DB.
    assert isinstance(legacy["has_content_revision"], bool)


def test_existing_db_is_stamped_not_recreated(migrated):
    assert migrated["action"] == "stamped"
    with migrated["engine"].connect() as c:
        assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0006"


def test_rows_are_unchanged_in_every_table(migrated):
    after = _counts(migrated["engine"])
    before = migrated["counts"]
    assert {t: after[t] for t in before} == before
    assert set(after) - set(before) == {"shaft", "outdoor_link"}


def test_second_run_is_idempotent(migrated):
    before = _counts(migrated["engine"])
    assert run_migrations(migrated["engine"], attempts=2, delay=0.1) == "upgraded"
    assert _counts(migrated["engine"]) == before


def test_migrated_legacy_schema_matches_models(migrated):
    assert _model_diff(migrated["engine"]) == []


def test_empty_database_is_built_by_migrations(make_db):
    eng = create_engine(_db_url(make_db()))
    assert run_migrations(eng, attempts=2, delay=0.1) == "created"
    assert _model_diff(eng) == []
    assert run_migrations(eng, attempts=2, delay=0.1) == "upgraded"
    eng.dispose()


# ── Migration 0003 data ───────────────────────────────────────────────────────

def test_shafts_equal_the_number_of_name_groups(migrated):
    with migrated["engine"].connect() as c:
        n = c.execute(text("SELECT count(*) FROM shaft")).scalar()
    assert n == migrated["groups_by_structure_id"] == migrated["groups_by_structure_name"] == 26


def test_every_named_vertical_node_has_a_matching_shaft(migrated):
    with migrated["engine"].connect() as c:
        bad = c.execute(text("""
            SELECT count(*) FROM nav_node n
            LEFT JOIN shaft s ON s.id = n.shaft_id
            LEFT JOIN plan p ON p.id = n.plan_id LEFT JOIN floor f ON f.id = p.floor_id
            WHERE (n.node_type IN ('stairs','elevator') AND n.name IS NOT NULL AND n.name <> ''
                   AND (s.id IS NULL OR s.kind <> n.node_type OR s.name <> n.name OR s.structure_id <> f.structure_id))
               OR (n.shaft_id IS NOT NULL AND n.node_type NOT IN ('stairs','elevator'))""")).scalar()
        total = c.execute(text("SELECT count(*) FROM nav_node WHERE shaft_id IS NOT NULL")).scalar()
        single = c.execute(text(
            "SELECT count(*) FROM (SELECT shaft_id FROM nav_node WHERE shaft_id IS NOT NULL GROUP BY shaft_id HAVING count(*)=1) g"
        )).scalar()
    assert bad == 0
    assert total == 70   # 54 stairs + 16 elevators, all named
    assert single > 0    # single-node groups (unpaired stairs) become one-node shafts too


def test_floor_levels_parsed_from_names(migrated):
    parse = _load_migration().parse_floor_level
    with migrated["engine"].connect() as c:
        got = dict(c.execute(text("SELECT id, level FROM floor")).all())
    assert got == {fid: parse(name) for fid, name in migrated["floors"]}
    assert all(v is not None for v in got.values())


def _load_migration():
    spec = importlib.util.spec_from_file_location("mig0003", BACKEND / "alembic/versions/0003_shafts_and_floor_levels.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_data_migration_does_not_change_offline_versions(migrated):
    from app.api.mobile import _compute_versions
    from app.models import Structure

    eng = migrated["engine"]
    Session = sessionmaker(bind=eng)
    cfg = None
    with eng.connect() as conn:
        cfg = _alembic_config(conn)
        command.downgrade(cfg, "0002")
        conn.commit()
    with Session() as db:
        v2 = _compute_versions(db, db.query(Structure).order_by(Structure.id).all())
        revs2 = dict(db.query(Structure.id, Structure.content_revision).all())
    with eng.connect() as conn:
        command.upgrade(_alembic_config(conn), "head")
        conn.commit()
    with Session() as db:
        v3 = _compute_versions(db, db.query(Structure).order_by(Structure.id).all())
        revs3 = dict(db.query(Structure.id, Structure.content_revision).all())
    assert v2 == v3
    assert revs2 == revs3
    with eng.connect() as c:   # downgrade/upgrade round trip rebuilds the same shafts
        assert c.execute(text("SELECT count(*) FROM shaft")).scalar() == 26
    assert _model_diff(eng) == []


# ── Route equivalence: pre-shaft router vs shaft router on the real data ─────

def _reference_module():
    spec = importlib.util.spec_from_file_location("routing_v1", BACKEND / "tests" / "reference" / "routing_v1.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _summary(r):
    return dict(
        total=r.total_distance,
        # Тексты и иконки шагов с тех пор намеренно менялись (старт/финиш на выходе, лестницы на пути, цепочки
        # этажей); эквивалентность — это тот же МАРШРУТ: узлы, планы, типы и дистанции шагов.
        steps=[(s.node_id, s.plan_id, s.node_type, s.distance_m) for s in r.steps],
        segments=[(s.plan_id, s.floor_id, s.floor_name, s.polyline) for s in r.segments],
    )


def _same_route(want, got) -> bool:
    """
    Тот же маршрут при намеренно изменённых подсказках: одинаковые итог и сегменты; шаги нового — подпоследовательность
    старых (узлы, планы, типы), а пропавшие — только транзитные лестницы/лифты (цепочка этажей теперь один шаг до
    конечного этажа с суммарной дистанцией).
    """
    if "error" in want or "error" in got:
        return want == got
    if want["total"] != got["total"] or want["segments"] != got["segments"]:
        return False
    old, new, j = want["steps"], got["steps"], 0
    for step in old:
        if j < len(new) and step[:3] == new[j][:3]:
            j += 1
        elif step[2] not in ("stairs", "elevator"):
            return False
    return j == len(new) and abs(sum(s[3] for s in old) - sum(s[3] for s in new)) < 0.05 * max(1, len(old))


def _run(mod, graph, starts, ends, avoid):
    adjacency, nodes, costs, wps = graph
    try:
        return _summary(mod._compute_route_on_graph(
            dict(adjacency), nodes, costs, wps, starts, ends, avoid_stairs=avoid,
            plan_meta_fn=lambda ids: {i: mod._PlanMeta(None, None, None) for i in ids}))
    except ValueError as exc:
        return {"error": str(exc).split(":")[0]}


def test_routes_are_equivalent_before_and_after_migration(migrated):
    old = _reference_module()
    Session = sessionmaker(bind=migrated["engine"])
    with Session() as db:
        old_graph = old._load_graph(db)
        new_graph = routing._load_graph(db)
        entries: dict[int, list[int]] = {}
        for oid, nid in db.execute(text("SELECT object_id, nav_node_id FROM object_entry_node ORDER BY id")).all():
            entries.setdefault(oid, []).append(nid)
        meta = {oid: (sid, bid, pid) for oid, sid, bid, pid in db.execute(text("""
            SELECT o.id, s.id, s.building_id, p.id FROM object o JOIN plan p ON p.id=o.plan_id
            JOIN floor f ON f.id=p.floor_id JOIN structure s ON s.id=f.structure_id"""))}
    objs = sorted(entries)
    assert len(objs) > 400

    # the virtual graph itself must be identical edge for edge
    assert {k: sorted(v) for k, v in old_graph[0].items()} == {k: sorted(v) for k, v in new_graph[0].items()}
    assert old_graph[2] == new_graph[2]

    rng = random.Random(20261016)
    buckets: dict[str, list[tuple[int, int]]] = {"same_plan": [], "same_structure": [], "same_building": [], "other_building": []}
    attempts = 0
    while attempts < 200_000 and min(len(v) for v in buckets.values()) < 80:
        attempts += 1
        a, b = rng.choice(objs), rng.choice(objs)
        (sa, ba, pa), (sb, bb, pb) = meta[a], meta[b]
        key = ("same_plan" if pa == pb else "same_structure" if sa == sb
               else "same_building" if ba == bb else "other_building")
        if len(buckets[key]) < 80:
            buckets[key].append((a, b))
    pairs = [p for v in buckets.values() for p in v]
    assert len(pairs) >= 200

    seen = Counter()
    mismatches = []
    for a, b in pairs:
        for avoid in (False, True):
            want = _run(old, old_graph, entries[a], entries[b], avoid)
            got = _run(routing, new_graph, entries[a], entries[b], avoid)
            seen["error" if "error" in want else "route"] += 1
            if not _same_route(want, got):
                mismatches.append((a, b, avoid))

    # every pair of nodes inside each vertical group, node → node
    adjacency, nodes, _, _ = new_graph
    for group in routing.vertical_groups(nodes):
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                for avoid in (False, True):
                    want = _run(old, old_graph, [group[i]], [group[j]], avoid)
                    got = _run(routing, new_graph, [group[i]], [group[j]], avoid)
                    seen["vertical"] += 1
                    if not _same_route(want, got):
                        mismatches.append((group[i], group[j], avoid))

    print("equivalence:", dict(seen), {k: len(v) for k, v in buckets.items()})
    assert not mismatches, mismatches[:10]
    assert seen["route"] > 300 and seen["vertical"] > 100


# ── Admin API on a copy of the migrated database ─────────────────────────────

@pytest.fixture(scope="module")
def api(migrated, make_db, admin):
    from fastapi.testclient import TestClient

    from app.api.deps import get_current_admin, get_db
    from app.main import app

    migrated["engine"].dispose()
    name = make_db(template=migrated["name"])
    eng = create_engine(_db_url(name))
    Session = sessionmaker(bind=eng)

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_admin] = lambda: object()
    yield TestClient(app), Session
    app.dependency_overrides.clear()
    eng.dispose()


def _revision(Session, sid):
    with Session() as db:
        return db.execute(text("SELECT content_revision FROM structure WHERE id=:i"), {"i": sid}).scalar()


def test_api_list_shafts_matches_migration(api):
    client, _ = api
    shafts = client.get("/admin/shafts", params={"structure_id": 1}).json()
    names = {(s["kind"], s["name"]) for s in shafts}
    assert ("elevator", "Лифт-1") in names and ("stairs", "Лест-Б") in names
    lift = next(s for s in shafts if s["name"] == "Лифт-1")
    assert [n["floor_name"] for n in lift["nodes"]] and all(n["level"] is not None for n in lift["nodes"])


def test_api_create_rename_delete_shaft_bumps_revision_and_detaches_nodes(api):
    client, Session = api
    r0 = _revision(Session, 1)
    shaft = next(s for s in client.get("/admin/shafts", params={"structure_id": 1}).json() if s["name"] == "Лифт-2")
    node_ids = [n["node_id"] for n in shaft["nodes"]]

    assert client.post("/admin/shafts", json={"structure_id": 1, "kind": "elevator", "name": "Лифт-2"}).status_code == 409
    assert client.post("/admin/shafts", json={"structure_id": 1, "kind": "ladder", "name": "x"}).status_code == 422
    assert client.post("/admin/shafts", json={"structure_id": 1, "kind": "elevator", "name": " "}).status_code == 422
    assert client.post("/admin/shafts", json={"structure_id": 999, "kind": "elevator", "name": "x"}).status_code == 404
    assert _revision(Session, 1) == r0   # failed requests bump nothing

    # attach a node of the wrong kind / another structure → 422
    stairs_node = next(n["node_id"] for s in client.get("/admin/shafts", params={"structure_id": 1}).json()
                       if s["kind"] == "stairs" for n in s["nodes"])
    assert client.post("/admin/shafts", json={"structure_id": 1, "kind": "elevator", "name": "Новый", "node_ids": [stairs_node]}).status_code == 422
    other = next(n["node_id"] for s in client.get("/admin/shafts", params={"structure_id": 5}).json()
                 if s["kind"] == "elevator" for n in s["nodes"])
    assert client.post("/admin/shafts", json={"structure_id": 1, "kind": "elevator", "name": "Новый", "node_ids": [other]}).status_code == 422

    renamed = client.patch(f"/admin/shafts/{shaft['id']}", json={"name": "Лифт-2Б"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Лифт-2Б"
    assert _revision(Session, 1) == r0 + 1

    assert client.delete(f"/admin/shafts/{shaft['id']}").status_code == 204
    assert _revision(Session, 1) == r0 + 2
    with Session() as db:
        rows = db.execute(text("SELECT shaft_id FROM nav_node WHERE id = ANY(:ids)"), {"ids": node_ids}).all()
    assert len(rows) == len(node_ids) and all(r[0] is None for r in rows)   # nodes survive, detached
    assert client.delete(f"/admin/shafts/{shaft['id']}").status_code == 404

    created = client.post("/admin/shafts", json={"structure_id": 1, "kind": "elevator", "name": "Лифт-2", "node_ids": node_ids})
    assert created.status_code == 201 and sorted(n["node_id"] for n in created.json()["nodes"]) == sorted(node_ids)


def test_api_save_plan_graph_validates_and_stores_shaft_id(api):
    client, Session = api
    shafts = client.get("/admin/shafts", params={"structure_id": 1}).json()
    lift = next(s for s in shafts if s["kind"] == "elevator")
    stairs = next(s for s in shafts if s["kind"] == "stairs")
    plan_id = lift["nodes"][0]["plan_id"]
    other_struct = next(s for s in client.get("/admin/shafts", params={"structure_id": 5}).json() if s["kind"] == "elevator")

    def put(node):
        return client.put(f"/admin/plans/{plan_id}/graph", json={"nav_nodes": [node], "nav_edges": [], "object_polygons": []})

    base = {"client_id": "a", "x": 1, "y": 1, "name": "Лифт-1", "node_type": "elevator"}
    graph = client.get(f"/admin/plans/{plan_id}/graph").json()
    # Validation happens before the plan's nodes are replaced
    assert put({**base, "shaft_id": stairs["id"]}).status_code == 422      # kind mismatch
    assert put({**base, "shaft_id": other_struct["id"]}).status_code == 422   # other structure
    assert put({**base, "shaft_id": 99999}).status_code == 422
    assert len(client.get(f"/admin/plans/{plan_id}/graph").json()["nav_nodes"]) == len(graph["nav_nodes"])
    ok = put({**base, "shaft_id": lift["id"]})
    assert ok.status_code == 200 and ok.json()["nav_nodes"][0]["shaft_id"] == lift["id"]


def test_api_floor_level_roundtrip_and_export(api):
    client, Session = api
    floors = client.get("/admin/floors", params={"structure_id": 1}).json()
    assert all("level" in f for f in floors)
    f = floors[0]
    r0 = _revision(Session, 1)
    assert client.patch(f"/admin/floors/{f['id']}", json={"level": 2.1}).json()["level"] == 2.1
    assert client.patch(f"/admin/floors/{f['id']}", json={"name": f["name"]}).json()["level"] == 2.1   # name only: level kept
    assert _revision(Session, 1) == r0 + 2
    created = client.post("/admin/floors", json={"structure_id": 1, "name": "Антресоль 2", "sort_order": 99, "level": 2.1})
    assert created.status_code == 201 and created.json()["level"] == 2.1
    assert client.patch(f"/admin/floors/{f['id']}", json={"level": None}).json()["level"] is None   # explicit null clears

    export = client.get("/mobile/offline/export", params={"structure_id": 1}).json()
    by_id = {fl["id"]: fl for fl in export["floors"]}
    assert by_id[created.json()["id"]]["level"] == 2.1 and by_id[f["id"]]["level"] is None
    shafted = [n for n in export["nav_nodes"] if n["node_type"] in ("stairs", "elevator")]
    assert shafted and all(n["shaft_id"] is not None for n in shafted)
    assert all(n["shaft_id"] is None for n in export["nav_nodes"] if n["node_type"] not in ("stairs", "elevator"))


def test_api_cross_floor_edges_use_router_grouping_and_cost(api):
    client, _ = api
    edges = client.get("/admin/cross-floor-edges").json()
    virtual = [e for e in edges if e["is_virtual"]]
    lifts = [e for e in virtual if e["from_node"]["node_type"] == "elevator" and e["from_node"]["node_name"] == "Лифт-1"
             and e["to_node"]["floor_name"] in ("9 этаж", "1 этаж") and e["from_node"]["floor_name"] in ("9 этаж", "1 этаж")]
    assert any(e["cost"] == 120.0 for e in lifts)   # 1 → 9 is eight floors, not a flat 15
