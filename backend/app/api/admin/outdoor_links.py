"""
Admin endpoints for outdoor links — pedestrian walks between exit nodes of different plans.

GET    /admin/outdoor-links            — all links with node/structure names
POST   /admin/outdoor-links/recompute  — compute via OpenRouteService ({force, pairs?}); 503 without ORS_API_KEY
GET    /admin/outdoor-links/pairs      — ALL valid pairs (same exit_zone, different plans), with or without a link
POST   /admin/outdoor-links            — create/update a manual link ({from_node_id, to_node_id, distance_m, duration_s?})
PATCH  /admin/outdoor-links/{id}       — manual edit ({distance_m?, blocked?}) → source = 'manual'
DELETE /admin/outdoor-links/{id}       — delete (the router falls back to the straight line)

Every change bumps Structure.content_revision of both ends (offline export). The ORS key is
never returned or logged.
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_db
from app.models import Building, Floor, NavNode, OutdoorLink, Plan, Structure
from app.schemas.outdoor import (
    OutdoorLinkCreate,
    OutdoorLinkNodeOut,
    OutdoorLinkOut,
    OutdoorPairOut,
    OutdoorLinkUpdate,
    OutdoorRecomputeIn,
    OutdoorRecomputeOut,
)
from app.services import outdoor_paths
from app.services.structure_revision import bump_for_nodes

router = APIRouter(prefix="/admin", tags=["admin-outdoor-links"], dependencies=[Depends(get_current_admin)])


def _node_infos(db: Session, node_ids: set[int]) -> dict[int, OutdoorLinkNodeOut]:
    if not node_ids:
        return {}
    rows = (
        db.query(NavNode, Structure.id, Structure.name, Building.name)
        .join(Plan, NavNode.plan_id == Plan.id)
        .join(Floor, Plan.floor_id == Floor.id)
        .join(Structure, Floor.structure_id == Structure.id)
        .join(Building, Structure.building_id == Building.id)
        .filter(NavNode.id.in_(node_ids))
        .all()
    )
    return {
        n.id: OutdoorLinkNodeOut(
            node_id=n.id, node_name=n.name, plan_id=n.plan_id, structure_id=sid, structure_name=sname,
            building_name=bname, lat=n.lat, lon=n.lon, exit_zone=n.exit_zone,
        )
        for n, sid, sname, bname in rows
    }


def _links_out(db: Session, links: list[OutdoorLink]) -> list[OutdoorLinkOut]:
    infos = _node_infos(db, {n for l in links for n in (l.from_node_id, l.to_node_id)})
    result = []
    for l in links:
        a, b = infos[l.from_node_id], infos[l.to_node_id]
        straight = None
        if None not in (a.lat, a.lon, b.lat, b.lon):
            straight = round(outdoor_paths.haversine_m(a.lat, a.lon, b.lat, b.lon), 1)
        result.append(OutdoorLinkOut(
            id=l.id, from_node=a, to_node=b, distance_m=l.distance_m, duration_s=l.duration_s,
            straight_distance_m=straight, source=l.source, blocked=l.blocked, has_path=bool(l.path), path=l.path or None,
            updated_at=l.updated_at, zone=a.exit_zone,
            needs_manual=a.exit_zone == outdoor_paths.ZONE_INSIDE and l.source != outdoor_paths.SOURCE_MANUAL,
        ))
    return result


def _get_link(db: Session, link_id: int) -> OutdoorLink:
    link = db.query(OutdoorLink).filter(OutdoorLink.id == link_id).one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Outdoor link not found")
    return link


@router.get("/outdoor-links", response_model=list[OutdoorLinkOut])
def list_outdoor_links(db: Session = Depends(get_db)):
    return _links_out(db, db.query(OutdoorLink).order_by(OutdoorLink.id).all())


@router.get("/outdoor-links/pairs", response_model=list[OutdoorPairOut])
def list_outdoor_pairs(missing_only: bool = False, db: Session = Depends(get_db)):
    """Все допустимые пары (межклассовые не входят) — редактор видит, что осталось заполнить."""
    pairs = outdoor_paths.exit_pairs(db)
    links = {(l.from_node_id, l.to_node_id): l for l in db.query(OutdoorLink).all()}
    infos = _node_infos(db, {n.id for p in pairs for n in p})
    result = []
    for a, b in pairs:
        l = links.get((a.id, b.id))
        ia, ib = infos[a.id], infos[b.id]
        straight = None
        if outdoor_paths.has_gps(a) and outdoor_paths.has_gps(b):
            straight = round(outdoor_paths.haversine_m(a.lat, a.lon, b.lat, b.lon), 1)
        inside = a.exit_zone == outdoor_paths.ZONE_INSIDE
        needs = inside and (l is None or l.source != outdoor_paths.SOURCE_MANUAL)
        if missing_only and l is not None and not needs:
            continue
        result.append(OutdoorPairOut(
            from_node=ia, to_node=ib, zone=a.exit_zone, straight_distance_m=straight,
            link_id=l.id if l else None, distance_m=l.distance_m if l else None,
            duration_s=l.duration_s if l else None, source=l.source if l else None,
            blocked=l.blocked if l else None, needs_manual=needs,
        ))
    return result


@router.post("/outdoor-links", response_model=OutdoorLinkOut)
def create_outdoor_link(payload: OutdoorLinkCreate, response: Response, db: Session = Depends(get_db)):
    """Ручное создание (или обновление существующей) ссылки: source='manual'."""
    try:
        link, created = outdoor_paths.upsert_manual_link(
            db, payload.from_node_id, payload.to_node_id, payload.distance_m, payload.duration_s, payload.blocked
        )
    except ValueError as e:
        msg = str(e)
        if msg.startswith("not found:"):
            raise HTTPException(status_code=404, detail=msg.removeprefix("not found:").strip()) from e
        raise HTTPException(status_code=422, detail=msg) from e
    db.commit()
    db.refresh(link)
    response.status_code = 201 if created else 200
    return _links_out(db, [link])[0]


@router.post("/outdoor-links/recompute", response_model=OutdoorRecomputeOut)
def recompute_outdoor_links(payload: OutdoorRecomputeIn | None = None, db: Session = Depends(get_db)):
    payload = payload or OutdoorRecomputeIn()
    try:
        summary = outdoor_paths.recompute_all(db, force=payload.force, pairs=payload.pairs)
    except outdoor_paths.OrsNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return summary.as_dict()


@router.patch("/outdoor-links/{link_id}", response_model=OutdoorLinkOut)
def update_outdoor_link(link_id: int, payload: OutdoorLinkUpdate, db: Session = Depends(get_db)):
    link = _get_link(db, link_id)
    if payload.distance_m is not None:
        link.distance_m = payload.distance_m
        link.duration_s = None   # старая длительность относилась к прежнему расстоянию
    if payload.blocked is not None:
        link.blocked = payload.blocked
    link.source = outdoor_paths.SOURCE_MANUAL
    bump_for_nodes(db, [link.from_node_id, link.to_node_id])
    db.commit()
    db.refresh(link)
    return _links_out(db, [link])[0]


@router.delete("/outdoor-links/{link_id}", status_code=204)
def delete_outdoor_link(link_id: int, db: Session = Depends(get_db)):
    link = _get_link(db, link_id)
    bump_for_nodes(db, [link.from_node_id, link.to_node_id])
    db.delete(link)
    db.commit()
